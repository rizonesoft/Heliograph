#include <impossible/file.h>
#include <impossible/text.h>
#include <impossible/thread.h>
#include "plat.h"

static p_result from(im_result result) {
    return (p_result)result;
}
_Static_assert((int)IM_FAILED == (int)P_FAILED && (int)IM_EXISTS == (int)P_EXISTS && (int)IM_TOO_LARGE == (int)P_TOO_LARGE, "the same order");

#ifdef HELIO_TEST_HOOKS
bool plat_fail_flush = false;
const char *plat_fail_env = NULL;
bool plat_fail_write_flush = false;
bool plat_fail_sync = false;
uint64_t plat_now_override = 0;
uint64_t plat_now_step = 0; /* when set, each reading of the clock moves it on by this much, for a test that crosses midnight */
uint64_t plat_list_step = 0; /* when set, each directory entry callback moves the clock on by this much, for slow-enumeration tests */
size_t plat_list_calls = 0;
size_t plat_list_entries = 0;
size_t plat_fail_list_after = 0;
void (*plat_pause)(const char *stage) = NULL; /* called between steps of a platform call, for a test to act */
unsigned long plat_last_hold_error = 0; /* the reason of the last refused folder hold, for a test to report: Windows' own number for it */
unsigned long plat_last_hold_tries = 0; /* how many opens of that hold were refused */
unsigned long plat_last_hold_ms = 0;    /* and for how long, from its first refusal */
/* Kept across calls, for a test to tell a refused folder hold from any other failure in a run of many calls: how many
   holds met a refusal, how many gave up, and what the last one that gave up met. p_dir_open never clears them. */
unsigned long plat_holds_refused = 0, plat_holds_given_up = 0;
unsigned long plat_given_up_error = 0, plat_given_up_tries = 0, plat_given_up_ms = 0;
#endif

static bool oom_seen;
#ifdef HELIO_TEST_HOOKS
size_t plat_fail_alloc_after;
bool plat_fail_alloc_fired;
bool plat_alloc_in_reply;
bool plat_fail_alloc_in_reply;
static size_t plat_alloc_count;
static bool plat_alloc_armed;
#endif

void p_clear_oom(void) {
    oom_seen = false;
#ifdef HELIO_TEST_HOOKS
    plat_alloc_count = 0;
    plat_alloc_armed = true;
    plat_fail_alloc_fired = false;
    plat_alloc_in_reply = false;
    plat_fail_alloc_in_reply = false;
#endif
}

bool p_oom(void) { return oom_seen; }

/* Says that memory ran out where a test plants that, for the calls of the SDK that take their own memory too. */
static bool planted_oom(void) {
#ifdef HELIO_TEST_HOOKS
    if (plat_alloc_armed && plat_fail_alloc_after && ++plat_alloc_count >= plat_fail_alloc_after) {
        oom_seen = true;
        if (!plat_fail_alloc_fired) {
            plat_fail_alloc_fired = true;
            plat_fail_alloc_in_reply = plat_alloc_in_reply;
        }
        return true;
    }
#endif
    return false;
}

void *p_alloc(size_t bytes) {
    if (planted_oom()) return NULL;
    void *p = im_alloc(bytes);
    if (!p) oom_seen = true;
    return p;
}
void p_free(void *memory) { im_free(memory); }

static wchar_t *wide_alloc(const char *s) {
    wchar_t *w = im_wide(s);
    if (!w) oom_seen = true;
    return w;
}

static char *utf8_alloc(const wchar_t *w) {
    char *s = im_utf8(w);
    if (!s) oom_seen = true;
    return s;
}

/* Remembers that a call of the SDK had no memory, for the calls whose answer says so. */
static im_result noted(im_result r) {
    if (r == IM_NO_MEMORY) oom_seen = true;
    return r;
}

enum { SHARE_NAME = IM_SHARE_READ | IM_SHARE_WRITE, /* the name stays: nobody renames or deletes it meanwhile */
       SHARE_ALL = SHARE_NAME | IM_SHARE_DELETE, ITSELF = IM_OPEN_FOLDER | IM_OPEN_LINK };

/* Writes all of it, in parts of at most most bytes. */
static bool write_all(im_file *file, const char *data, size_t length, size_t most) {
    for (size_t done = 0; done < length;) {
        size_t wrote = 0, part = length - done > most ? most : length - done;
        if (im_file_write(file, data + done, part, &wrote) != IM_OK) return false;
        done += wrote;
    }
    return true;
}

p_result p_write(const char *path, const char *data, size_t length, bool replace, const char *unique) {
#ifdef HELIO_TEST_HOOKS
    if (plat_fail_sync) return P_FAILED;
#endif
    p_result r = from(im_write(path, data, length, replace, unique));
#ifdef HELIO_TEST_HOOKS
    if (r == P_OK && plat_fail_write_flush) return P_UNFLUSHED;
#endif
    return r;
}

/* Milliseconds of a clock that only goes forward. */
static uint64_t ms_now(void) { return (uint64_t)im_clock_monotonic_ns() / 1000000u; }

/* A wait for a file or folder another program holds (an indexer, antivirus, or a rename in progress): sharing, lock and
   access-denied refusals are retried 4 ms apart for 2 s from the first refusal, so how long it may wait does not depend
   on how long each sleep takes on a busy host. Each caller zeroes its own wait before its loop. */
enum { HOLD_BUDGET_MS = 2000 };
typedef struct {
    uint64_t first; /* ms_now() of the first refusal */
    unsigned long refused;
    bool once; /* a folder hold after one of the call's holds was held: a sharing or lock refusal is not waited out */
} p_wait;

static bool held_refusal(im_result error);
static unsigned long holds_held = 0, holds_at_call = 0; /* one call at a time: Heliograph runs no threads */
static bool quiet; /* p_quiet: nothing is waited for */
static bool call_held(void) { return holds_held != holds_at_call; } /* this call has met a held file or folder already */

static bool passing_win(p_wait *wait, im_result error) {
    if (error != IM_SHARING_VIOLATION && error != IM_ACCESS_DENIED && error != IM_LOCKED) return false;
    if (quiet || (wait->once && held_refusal(error))) return false;
    if (!wait->refused++) wait->first = ms_now();
    if (ms_now() - wait->first >= HOLD_BUDGET_MS) return false;
    im_thread_sleep_ms(4);
    return ms_now() - wait->first < HOLD_BUDGET_MS; /* a budget that ran out while asleep gets no further try */
}

static p_result read_handle_ex(im_file *h, p_wait *wait, size_t most, bool head_only, char **data, size_t *length) {
    char *buf = NULL;
    size_t used = 0, cap = 0;
    char part[4096];
    size_t got = 0;
    p_result r = P_OK;
    for (;;) {
        size_t ask = sizeof part;
        if (head_only) {
            if (used >= most) break;
            if (most - used < ask) ask = most - used;
        }
        im_result error = im_file_read(h, part, ask, &got);
        if (error != IM_OK) {
            if (error == IM_LOCKED) {
                if (passing_win(wait, error)) continue;
                holds_held++;
                r = P_HELD;
                break;
            }
            r = P_FAILED;
            break;
        }
        if (!got) break;
        if (!head_only && got > most - used) {
            r = P_TOO_LARGE;
            break;
        }
        if (used + got + 1 > cap) {
            size_t next = cap ? cap * 2 : 256;
            while (next < used + got + 1) next *= 2;
            char *grown = p_alloc(next);
            if (!grown) {
                r = P_FAILED;
                break;
            }
            if (used) memcpy(grown, buf, used);
            p_free(buf);
            buf = grown, cap = next;
        }
        memcpy(buf + used, part, got);
        used += got;
    }
    if (r == P_OK && !buf) {
        buf = p_alloc(1);
        if (!buf) r = P_FAILED;
    }
    if (r != P_OK) {
        p_free(buf);
        return r;
    }
    buf[used] = 0;
    *data = buf, *length = used;
    return P_OK;
}

#ifdef HELIO_TEST_HOOKS
size_t plat_read_calls = 0;
const char *plat_read_log_path = NULL;
unsigned plat_read_delay_ms = 0; /* each read takes this much longer, as over a slow share */
static void log_line_win(const char *first, const char *path, const char *last) {
    if (!plat_read_log_path) return;
    im_file *h = NULL;
    if (im_file_open(plat_read_log_path, IM_ACCESS_APPEND, SHARE_NAME, IM_OPEN_ALWAYS, 0, &h) == IM_OK) {
        size_t wrote = 0;
        im_text line = {0};
        im_add(&line, first), im_add(&line, "\t"), im_add(&line, path), im_add(&line, last), im_add(&line, "\n");
        if (!line.failed) im_file_write(h, line.data, line.length, &wrote);
        im_text_free(&line);
        im_file_close(h);
    }
}
static void count_read_win(const char *path, size_t bytes) {
    plat_read_calls++;
    char first[32];
    size_t at = sizeof first;
    first[--at] = 0;
    do first[--at] = (char)('0' + bytes % 10);
    while (bytes /= 10);
    log_line_win(first + at, path, "");
}
static void log_read_name_win(const char *path, size_t bytes) {
    if (plat_read_delay_ms) im_thread_sleep_ms(plat_read_delay_ms);
    count_read_win(path, bytes);
}
const char *plat_fail_list_of = NULL; /* the listing number plat_fail_list_nth of the folder whose path ends so fails */
size_t plat_fail_list_nth = 0;
/* Counts one listing, writes "-", a tab and the folder with "/" behind it into the read log, and says whether it fails. */
static bool listing_fails_win(const char *path) {
    static size_t of_folder;
    log_line_win("-", path, "/");
    size_t n = im_length(path), end = plat_fail_list_of ? im_length(plat_fail_list_of) : 0;
    bool same = end && n >= end;
    for (size_t i = 0; same && i < end; i++) same = path[n - end + i] == plat_fail_list_of[i];
    if (same && ++of_folder == plat_fail_list_nth) return true;
    return ++plat_list_calls == plat_fail_list_after;
}
const char *plat_missing_file = NULL; /* a file whose path ends so is gone when it is opened: a session that has just moved on */
static bool gone_now(const char *path) {
    size_t n = im_length(path), end = plat_missing_file ? im_length(plat_missing_file) : 0;
    if (!end || n < end) return false;
    for (size_t i = 0; i < end; i++)
        if (path[n - end + i] != plat_missing_file[i]) return false;
    return true;
}
#endif

static p_result read_path_win(const char *path, size_t most, bool head_only, char **data, size_t *length) {
    im_file *file = NULL;
    im_result error;
#ifdef HELIO_TEST_HOOKS
    if (gone_now(path)) return log_read_name_win(path, 0), P_MISSING;
#endif
    p_wait wait = {.once = call_held()};
    do error = noted(im_file_open(path, IM_ACCESS_READ, SHARE_ALL, IM_OPEN_EXISTING, 0, &file));
    while (error != IM_OK && passing_win(&wait, error));
    if (error != IM_OK) {
#ifdef HELIO_TEST_HOOKS
        log_read_name_win(path, 0);
#endif
        if (error == IM_MISSING) return P_MISSING;
        if (held_refusal(error)) return holds_held++, P_HELD;
        return P_FAILED;
    }
    p_result r = read_handle_ex(file, &wait, most, head_only, data, length);
    im_file_close(file);
#ifdef HELIO_TEST_HOOKS
    log_read_name_win(path, r == P_OK ? *length : 0);
#endif
    return r;
}

enum { READERS = 4 }; /* over \\wsl.localhost four take a third of the time of one, and more take as long as four */
typedef struct {
    const char *folder;
    const char *const *names;
    size_t count, most, next;
    void (*each)(void *user, size_t index, const char *data, size_t length);
    void *user;
    im_mutex lock; /* of next, and of a call of each */
} read_many;

static void read_some(IM_CONTEXT void *context) {
    read_many *m = context;
    char *data = im_alloc(m->most + 1);
    while (data) {
        im_mutex_lock(&m->lock);
        size_t i = m->next < m->count ? m->next++ : m->count;
        im_mutex_unlock(&m->lock);
        if (i == m->count) break;
        im_text path = {0};
        im_add(&path, m->folder), im_add(&path, "/"), im_add(&path, m->names[i]);
        im_file *file = NULL;
        bool good = !path.failed;
#ifdef HELIO_TEST_HOOKS
        good = good && !gone_now(path.data);
#endif
        good = good && im_file_open(path.data, IM_ACCESS_READ, SHARE_ALL, IM_OPEN_EXISTING, 0, &file) == IM_OK;
        size_t length = 0;
        for (size_t got = 1; good && got; length += got) good = length <= m->most && im_file_read(file, data + length, m->most + 1 - length, &got) == IM_OK;
        good = good && length <= m->most;
        if (file) im_file_close(file);
        if (good) data[length] = 0;
#ifdef HELIO_TEST_HOOKS
        if (plat_read_delay_ms) im_thread_sleep_ms(plat_read_delay_ms);
#endif
        im_mutex_lock(&m->lock);
#ifdef HELIO_TEST_HOOKS
        if (!path.failed) count_read_win(path.data, good ? length : 0);
#endif
        if (good) m->each(m->user, i, data, length);
        im_mutex_unlock(&m->lock);
        im_text_free(&path);
    }
    im_free(data);
}

void p_read_many(const char *folder, const char *const *names, size_t count, size_t most, void (*each)(void *user, size_t index, const char *data, size_t length), void *user) {
    if (!count) return;
    read_many m = {.folder = folder, .names = names, .count = count, .most = most, .each = each, .user = user, .lock = IM_MUTEX_INIT};
    im_thread *others[READERS - 1] = {0};
    for (int i = 0; i < READERS - 1 && (size_t)i + 1 < count; i++)
        if (im_thread_start(&others[i], read_some, &m) != IM_STATUS_OK) break; /* fewer readers do the same */
    read_some(&m);
    for (int i = 0; i < READERS - 1; i++)
        while (others[i] && im_thread_join(&others[i]) != IM_STATUS_OK) im_thread_sleep_ms(1); /* they use m */
    im_mutex_destroy(&m.lock);
}

p_result p_read(const char *path, size_t most, char **data, size_t *length) { return read_path_win(path, most, false, data, length); }

p_result p_read_head(const char *path, size_t most, char **data, size_t *length) { return read_path_win(path, most, true, data, length); }

/* A refusal that means another program holds the name (not a permission, which refuses as access denied too). */
static bool held_refusal(im_result error) { return error == IM_SHARING_VIOLATION || error == IM_LOCKED; }

unsigned long p_holds_held(void) { return holds_held; }
void p_holds_call(void) { holds_at_call = holds_held; }

void p_quiet(bool on) {
    static bool oom_before;
    static unsigned long held_before;
    if (on) oom_before = oom_seen, held_before = holds_held;
    else oom_seen = oom_before, holds_held = held_before;
    quiet = on;
}

static bool any_slash(char c) { return c == '\\' || c == '/'; }

static bool network_path(const char *path) {
    if (!any_slash(path[0]) || !any_slash(path[1])) return false;
    if ((path[2] != '?' && path[2] != '.') || !any_slash(path[3])) return path[2] && !any_slash(path[2]);
    const char *u = path + 4; /* \\?\UNC\server\share; any other \\?\ or \\.\ is this computer's */
    return (u[0] == 'U' || u[0] == 'u') && (u[1] == 'N' || u[1] == 'n') && (u[2] == 'C' || u[2] == 'c') && any_slash(u[3]);
}

/* What judge says of the place of a path: a path without a drive or a server is the current folder's. */
static bool place_is(const char *path, bool (*judge)(const char *), bool unknown) {
    if ((any_slash(path[0]) && any_slash(path[1])) || (path[0] && path[1] == ':')) return judge(path);
    char *here = NULL;
    bool is = p_cwd(&here) == P_OK ? judge(here) : unknown;
    p_free(here);
    return is;
}

bool p_remote(const char *path) { return place_is(path, network_path, true); }

#ifdef HELIO_TEST_HOOKS
bool plat_die_in_put;
#endif

bool p_put(const char *path, const char *temp, const char *data, size_t length) {
    im_file *file = NULL;
    bool made = noted(im_file_open(temp, IM_ACCESS_WRITE, 0, IM_OPEN_NEW, 0, &file)) == IM_OK;
    bool good = made && write_all(file, data, length, 1u << 20);
    im_file_close(file);
#ifdef HELIO_TEST_HOOKS
    if (plat_die_in_put) im_exit(9);
#endif
    good = good && noted(im_file_move(temp, path, IM_MOVE_REPLACE)) == IM_OK;
    if (made && !good) im_file_delete(temp);
    return good;
}
#ifdef HELIO_TEST_HOOKS
void p_test_note_hold(void) { holds_held++; }
#endif

#ifdef HELIO_TEST_HOOKS
/* The refusals a test names and reads by Windows' own numbers. */
static const struct { unsigned long number; im_result reason; } refusals[] = {{2, IM_MISSING}, {5, IM_ACCESS_DENIED}, {32, IM_SHARING_VIOLATION}, {33, IM_LOCKED}};

/* Runs the wait against an operation refused every time with the Windows error number; returns its tries, sets *ms to
   their time and *held to whether a hold given up on that error is P_HELD. */
unsigned long plat_retry_probe(unsigned long number, unsigned long *ms, bool *held) {
    im_result error = IM_FAILED;
    for (size_t i = 0; i < sizeof refusals / sizeof *refusals; i++)
        if (refusals[i].number == number) error = refusals[i].reason;
    *held = held_refusal(error);
    p_wait wait = {0};
    uint64_t start = ms_now();
    unsigned long tries = 0;
    do tries++;
    while (passing_win(&wait, error));
    *ms = (unsigned long)(ms_now() - start);
    return tries;
}

/* What a folder hold met: its last refused error, how many opens were refused, and for how long; given_up when the
   hold failed. */
static void note_hold_number(unsigned long number, unsigned long refused, const p_wait *wait, bool given_up) {
    plat_last_hold_error = number, plat_last_hold_tries = refused;
    plat_last_hold_ms = wait->refused ? (unsigned long)(ms_now() - wait->first) : 0;
    plat_holds_refused++;
    if (given_up) {
        plat_holds_given_up++;
        plat_given_up_error = plat_last_hold_error, plat_given_up_tries = plat_last_hold_tries, plat_given_up_ms = plat_last_hold_ms;
    }
}
static void note_hold(im_result error, unsigned long refused, const p_wait *wait, bool given_up) {
    unsigned long number = 0x20000u | (unsigned long)error; /* a reason without a number here */
    for (size_t i = 0; i < sizeof refusals / sizeof *refusals; i++)
        if (refusals[i].reason == error) number = refusals[i].number;
    note_hold_number(number, refused, wait, given_up);
}
#endif
static bool wsl_path(const char *path) {
    static const char p1[] = "\\\\wsl.localhost\\";
    static const char p2[] = "\\\\wsl$\\";
    const char *prefixes[] = {p1, p2};
    for (size_t k = 0; k < 2; k++) {
        size_t i = 0;
        for (; prefixes[k][i]; i++) {
            char a = path[i], b = prefixes[k][i];
            if (a >= 'A' && a <= 'Z') a = (char)(a - 'A' + 'a');
            if (a != b) break;
        }
        if (!prefixes[k][i]) return true;
    }
    return false;
}

static bool is_wsl_unc(const char *path) { return place_is(path, wsl_path, false); }

static bool sync_dir_win(const char *path, bool allow_unc_enosys) {
#ifdef HELIO_TEST_HOOKS
    if (plat_fail_flush) return false;
#endif
    bool is_wsl = is_wsl_unc(path);
    im_file *dir = NULL;
    if (im_file_open(path, IM_ACCESS_WRITE, SHARE_ALL, IM_OPEN_EXISTING, IM_OPEN_FOLDER, &dir) != IM_OK) return false;
    im_result flushed = im_file_flush(dir);
    im_file_close(dir);
    /* WORKAROUND: Windows 9p redirector (\\wsl.localhost\ and \\wsl$\) has no flush for a folder's handle
       (IM_UNSUPPORTED); local NTFS and non-WSL UNC shares require a strict flush, and opening the folder and the flush
       of a file's handle remain strict everywhere. */
    return flushed == IM_OK || (allow_unc_enosys && is_wsl && flushed == IM_UNSUPPORTED);
}

static bool settle_win_ex(const char *path, bool allow_unc_enosys) {
#ifdef HELIO_TEST_HOOKS
    if (plat_fail_flush) return false;
#endif
    size_t n = im_length(path);
    size_t slash = n;
    while (slash > 0 && path[slash - 1] != '/' && path[slash - 1] != '\\') slash--;
    const char *dir_utf8 = ".";
    char *copy = NULL;
    if (slash > 0) {
        size_t dlen = slash;
        if (dlen > 1 && !(dlen == 3 && path[1] == ':')) dlen--;
        copy = im_alloc(dlen + 1);
        if (!copy) return false;
        for (size_t i = 0; i < dlen; i++) copy[i] = path[i];
        copy[dlen] = 0;
        dir_utf8 = copy;
    }
    bool settled = sync_dir_win(dir_utf8, allow_unc_enosys);
    im_free(copy);
    return settled;
}

static bool settle_win(const char *path) { return settle_win_ex(path, true); }

p_result p_remove(const char *path) {
    im_result error;
    p_wait wait = {0};
    do error = im_file_delete(path);
    while (error != IM_OK && passing_win(&wait, error));
    if (error != IM_OK) return error == IM_MISSING ? P_MISSING : P_FAILED;
    return settle_win(path) ? P_OK : P_FAILED;
}

p_result p_claim(const char *path, const char *data, size_t length, const char *unique) {
    if (!p_remote(path)) return p_write(path, data, length, false, unique);
#ifdef HELIO_TEST_HOOKS
    if (plat_fail_sync) return P_FAILED;
#endif
    im_file *file = NULL;
    im_result error;
    p_wait wait = {0};
    do error = noted(im_file_open(path, IM_ACCESS_WRITE | IM_ACCESS_DELETE, IM_SHARE_READ, IM_OPEN_NEW, 0, &file));
    while (error != IM_OK && passing_win(&wait, error));
    if (error != IM_OK) return error == IM_EXISTS ? P_EXISTS : error == IM_MISSING ? P_MISSING : P_FAILED;
    size_t wrote = 0;
    bool whole = im_file_write(file, data, length, &wrote) == IM_OK && wrote == length; /* in one call: nobody sees half */
    bool flushed = whole && im_file_flush(file) == IM_OK;
    im_file_close(file);
    if (!whole) im_file_delete(path); /* the name is this call's own */
    if (!whole) return P_FAILED;
#ifdef HELIO_TEST_HOOKS
    if (plat_fail_write_flush) return P_UNFLUSHED;
#endif
    return flushed && settle_win(path) ? P_OK : P_UNFLUSHED;
}

p_result p_create_excl(const char *path, const char *data, size_t length) {
#ifdef HELIO_TEST_HOOKS
    if (plat_fail_sync) return P_FAILED;
#endif
    if (length > 0) {
        static uint64_t excl_seq = 0;
        size_t plen = im_length(path);
        size_t slash = plen;
        while (slash > 0 && path[slash - 1] != '/' && path[slash - 1] != '\\') slash--;
        /* 1. Write and flush complete payload to a short same-directory .part temp file
              (keeps temp well under MAX_PATH even for maximum-length session filenames). */
        char *temp = NULL;
        im_file *tf = NULL;
        for (int attempt = 0; attempt < 32; attempt++) {
            uint64_t h = (uint64_t)(uintptr_t)&tf ^ p_tick() ^ ((++excl_seq + (uint64_t)attempt) * 2654435761u);
            h ^= h >> 33;
            h *= 0xff51afd7ed558ccdULL;
            h ^= h >> 33;
            temp = im_alloc(slash + 24);
            if (!temp) return P_FAILED;
            size_t p = 0;
            for (size_t i = 0; i < slash; i++) temp[p++] = path[i];
            temp[p++] = '.', temp[p++] = 'e', temp[p++] = 'x';
            static const char hx[] = "0123456789abcdef";
            for (int k = 7; k >= 0; k--) temp[p++] = hx[(h >> (k * 4)) & 0xf];
            const char *psfx = ".part";
            for (size_t i = 0; i <= 5; i++) temp[p++] = psfx[i];
            im_result error = im_file_open(temp, IM_ACCESS_WRITE, 0, IM_OPEN_NEW, 0, &tf);
            if (error == IM_OK) break;
            im_free(temp);
            temp = NULL;
            if (error == IM_EXISTS) continue;
            return error == IM_MISSING ? P_MISSING : P_FAILED;
        }
        if (!tf) return P_FAILED;
        bool good = write_all(tf, data, length, 1u << 20) && im_file_flush(tf) == IM_OK;
        im_file_close(tf);
        if (!good) {
            im_file_delete(temp);
            im_free(temp);
            return P_FAILED;
        }
        /* 2. Atomically publish complete flushed temp without replacing an existing destination
              (the same move as the SDK's im_write(replace=false)). */
        p_result res = P_FAILED;
        for (p_wait wait = {0};;) {
            im_result error = im_file_move(temp, path, IM_MOVE_THROUGH);
            uint32_t kind;
            if (error == IM_OK) res = P_OK;
            else if (error == IM_EXISTS || im_file_look(path, &kind) == IM_OK) res = P_EXISTS;
            else if (error == IM_MISSING) res = P_MISSING;
            else if (passing_win(&wait, error)) continue;
            break;
        }
        if (res != P_OK) {
            im_file_delete(temp);
            im_free(temp);
            return res;
        }
        im_free(temp);
#ifdef HELIO_TEST_HOOKS
        if (plat_fail_write_flush) return P_UNFLUSHED;
#endif
        return settle_win(path) ? P_OK : P_UNFLUSHED;
    }
    im_file *file = NULL;
    im_result error = im_file_open(path, IM_ACCESS_WRITE, IM_SHARE_READ, IM_OPEN_NEW, 0, &file);
    if (error != IM_OK) return error == IM_EXISTS ? P_EXISTS : error == IM_MISSING ? P_MISSING : P_FAILED;
    bool good = im_file_flush(file) == IM_OK;
    im_file_close(file);
    if (!good) {
        im_file_delete(path);
        return P_FAILED;
    }
#ifdef HELIO_TEST_HOOKS
    if (plat_fail_write_flush) return P_UNFLUSHED;
#endif
    return settle_win(path) ? P_OK : P_UNFLUSHED;
}

p_result p_file_mtime(const char *path, uint64_t *mtime_us) {
    /* The SDK gives 0 for the first moment of 1970 and for anything before it: both are read as that moment. */
    im_result error = im_file_modified(path, mtime_us);
    return error == IM_OK ? P_OK : error == IM_MISSING ? P_MISSING : P_FAILED;
}

p_result p_claim_remove(const char *path, const char *unique, uint64_t min_us, uint64_t max_us) {
    im_text to = {0};
    im_add(&to, path), im_add(&to, "."), im_add(&to, unique), im_add(&to, ".rm.part");
    if (to.failed) return im_text_free(&to), P_FAILED;
    im_result error;
    uint64_t wall_start = p_now();
    for (p_wait wait = {0};;) {
        /* Refuse before the first move and before every retry if wall-clock time left [min_us, max_us)
           (e.g. machine sleep across UTC midnight, lease expiry, or backward clock step across midnight). */
        if (min_us || max_us) {
            uint64_t now = p_now();
            if ((min_us && now < min_us) || (max_us && now >= max_us)) return im_text_free(&to), P_EXPIRED;
        }
        error = im_file_move(path, to.data, IM_MOVE_THROUGH);
        if (error == IM_OK || !passing_win(&wait, error)) break;
        uint64_t wall_now = p_now();
        if (wall_now > wall_start && wall_now - wall_start >= 2000000ull) break;
    }
    if (error != IM_OK) return im_text_free(&to), error == IM_MISSING ? P_MISSING : P_FAILED;
    p_wait wait = {0};
    do error = im_file_delete(to.data);
    while (error != IM_OK && passing_win(&wait, error));
    im_text_free(&to);
    if (error != IM_OK && error != IM_MISSING) return P_FAILED;
    return settle_win(path) ? P_OK : P_FAILED;
}

p_result p_move_excl(const char *from, const char *to) {
    im_result error;
    p_wait wait = {0};
    do error = im_file_move(from, to, IM_MOVE_THROUGH);
    while (error != IM_OK && passing_win(&wait, error));
    if (error != IM_OK) return error == IM_MISSING ? P_MISSING : error == IM_EXISTS ? P_EXISTS : P_FAILED;
#ifdef HELIO_TEST_HOOKS
    if (plat_fail_write_flush) return P_UNFLUSHED;
#endif
    return settle_win(to) ? P_OK : P_UNFLUSHED;
}

p_result p_sync(const char *path) {
#ifdef HELIO_TEST_HOOKS
    if (plat_fail_flush || plat_fail_sync) return P_FAILED;
#endif
    im_file *file = NULL;
    im_result error = im_file_open(path, IM_ACCESS_WRITE, SHARE_ALL, IM_OPEN_EXISTING, 0, &file);
    if (error != IM_OK) return error == IM_MISSING ? P_MISSING : P_FAILED;
    bool ok = im_file_flush(file) == IM_OK;
    im_file_close(file);
    return ok && settle_win(path) ? P_OK : P_FAILED;
}

p_result p_folder(const char *path) {
    p_result r = from(im_make_folder(path));
    if (r != P_OK) return r;
    uint32_t kind;
    if (im_file_look(path, &kind) != IM_OK || kind != IM_FILE_FOLDER) return P_FAILED;
    /* Flush parent and new directories strictly on local NTFS and non-WSL UNC shares; on WSL 9p shares
       (\\wsl.localhost\ and \\wsl$\), settle_win_ex and sync_dir_win allow ENOSYS on directory handles only. */
    return settle_win_ex(path, true) && sync_dir_win(path, true) ? P_OK : P_FAILED;
}

p_result p_real_dir(const char *path) {
    uint32_t kind;
    im_result error = noted(im_file_look(path, &kind));
    if (error != IM_OK) return error == IM_MISSING ? P_MISSING : P_FAILED;
    return kind == IM_FILE_FOLDER ? P_OK : P_FAILED;
}

p_result p_cwd(char **path_out) {
    *path_out = NULL;
    return !planted_oom() && noted(im_current_folder(path_out)) == IM_OK ? P_OK : P_FAILED;
}
p_result p_input(size_t most, char **data, size_t *length) { return from(im_read_input(most, data, length)); }
uint64_t p_now(void) {
#ifdef HELIO_TEST_HOOKS
    if (plat_now_override) {
        uint64_t reading = plat_now_override;
        plat_now_override += plat_now_step;
        return reading;
    }
#endif
    return im_now();
}
bool p_print(const char *text) { return im_print(text); }

uint64_t p_tick(void) {
    void *here = im_alloc(16); /* the heap's address differs between programs */
    uint64_t mixed = (uint64_t)im_clock_monotonic_ns() * 0x9E3779B97F4A7C15ull ^ (uintptr_t)here >> 4;
    im_free(here);
    return mixed;
}

uint64_t p_ms(void) { return ms_now(); }
void p_sleep(unsigned ms) { im_thread_sleep_ms(ms); }

p_result p_list_files(const char *path, bool (*each)(void *user, const char *name, uint64_t mtime_us, uint64_t size), void *user) {
    im_listing *listing = NULL;
    im_result error;
    p_wait wait = {.once = call_held()};
    do error = noted(im_listing_open(path, &listing));
    while (error != IM_OK && passing_win(&wait, error));
    if (error != IM_OK) {
        if (error == IM_MISSING) return P_MISSING;
        if (held_refusal(error)) return holds_held++, P_HELD;
        return P_FAILED;
    }
#ifdef HELIO_TEST_HOOKS
    if (listing_fails_win(path)) {
        im_listing_close(listing);
        return P_FAILED;
    }
#endif
    p_result result = P_OK;
    for (;;) {
        im_entry entry;
        do error = noted(im_listing_next(listing, &entry));
        while (error != IM_OK && passing_win(&wait, error));
        if (error == IM_END) break;
        if (error == IM_INVALID) continue; /* no spelling in UTF-8, so no name of ours: every name of the store is ASCII */
        if (error != IM_OK) {
            result = held_refusal(error) ? (holds_held++, P_HELD) : P_FAILED;
            break;
        }
#ifdef HELIO_TEST_HOOKS
        plat_list_entries++;
        if (plat_now_override && plat_list_step) plat_now_override += plat_list_step;
#endif
        if (!each(user, entry.name, entry.modified_us, entry.size)) break;
    }
    im_listing_close(listing);
    return result;
}

typedef struct {
    bool (*each)(void *user, const char *name, uint64_t mtime_us);
    void *user;
} times_only;

static bool without_size(void *user, const char *name, uint64_t mtime_us, uint64_t size) {
    const times_only *t = user;
    (void)size;
    return t->each(t->user, name, mtime_us);
}

p_result p_list_times(const char *path, bool (*each)(void *user, const char *name, uint64_t mtime_us), void *user) {
    return p_list_files(path, without_size, &(times_only){each, user});
}

typedef struct {
    bool (*each)(void *user, const char *name);
    void *user;
} names_only;

static bool without_details(void *user, const char *name, uint64_t mtime_us, uint64_t size) {
    const names_only *n = user;
    (void)mtime_us, (void)size;
    return n->each(n->user, name);
}

p_result p_list(const char *path, bool (*each)(void *user, const char *name), void *user) {
    return p_list_files(path, without_details, &(names_only){each, user});
}

p_result p_env_checked(const char *name, char **value_out) {
    *value_out = NULL;
#ifdef HELIO_TEST_HOOKS
    if (plat_fail_env) {
        const char *a = name, *b = plat_fail_env;
        while (*a && *a == *b) a++, b++;
        if (!*a && !*b) return P_FAILED;
    }
#endif
    if (planted_oom()) return P_FAILED;
    im_result error = noted(im_environment(name, value_out));
    return error == IM_OK ? P_OK : error == IM_MISSING ? P_MISSING : P_FAILED;
}

char *p_env(const char *name) {
    char *value = NULL;
    return p_env_checked(name, &value) == P_OK ? value : NULL;
}

bool p_error(const char *text) { return im_print_error(text); }

/* A folder held by handles on each folder of its path from the root. Each is opened as itself (never through a
   reparse point) and without sharing its deletion, so on NTFS none can be renamed or removed while held, and each
   is refused when it is a reparse point. Names inside are then reached through that unchangeable path; a file is
   opened as itself too and refused when it is a reparse point. Over \\wsl.localhost a Linux symlink is a reparse
   point Windows cannot traverse, so it is refused the same way. */
struct p_dir {
    char *path;
    im_file **held;
    int count;
    int cap;
};

static bool p_dir_add_handle(p_dir *dir, im_file *h) {
    if (dir->count == dir->cap) {
        int next = dir->cap ? dir->cap * 2 : 8;
        im_file **grown = p_alloc((size_t)next * sizeof(*grown));
        if (!grown) return false;
        for (int i = 0; i < dir->count; i++) grown[i] = dir->held[i];
        p_free(dir->held);
        dir->held = grown;
        dir->cap = next;
    }
    dir->held[dir->count++] = h;
    return true;
}

/* Holds an ancestor directory (or ancestor junction) without sharing its deletion so it cannot be renamed, deleted,
   or retargeted while child reads resolve through its path. */
static p_result hold_ancestor(const char *path, im_file **out) {
    im_file *h = NULL;
    im_result error;
    p_wait wait = {.once = call_held()};
    do error = noted(im_file_open(path, IM_ACCESS_HOLD, SHARE_NAME, IM_OPEN_EXISTING, ITSELF, &h));
    while (error != IM_OK && passing_win(&wait, error));
    if (error == IM_MISSING) return P_MISSING;
    uint32_t kind = 0;
    if (error == IM_OK) {
        do error = noted(im_file_look(path, &kind));
        while (error != IM_OK && passing_win(&wait, error));
    }
    if (error == IM_OK && kind == IM_FILE_FOLDER) return *out = h, P_OK;
    im_file_close(h);
    if (held_refusal(error)) return holds_held++, P_HELD;
    return P_FAILED;
}

static p_result hold_folder(const char *path, im_file **out) {
    im_file *h = NULL;
    im_result error;
    p_wait wait = {.once = call_held()};
    unsigned long refused = 0;
    im_result refusal = IM_OK; /* the last reason that refused the hold, kept when the folder then goes missing */
    for (;;) {
        error = noted(im_file_open(path, IM_ACCESS_LIST | IM_ACCESS_ATTRIBUTES, SHARE_NAME, IM_OPEN_EXISTING, ITSELF, &h));
        if (error == IM_OK || error == IM_MISSING) break;
        refused++, refusal = error;
        if (!passing_win(&wait, error)) break;
    }
#ifdef HELIO_TEST_HOOKS
    if (refused) note_hold(refusal, refused, &wait, error != IM_OK); /* refused, then held, gone or given up */
#endif
    (void)refused, (void)refusal;
    if (error == IM_MISSING) return P_MISSING;
    if (held_refusal(error)) return holds_held++, P_HELD; /* the wait ran out on another program's hold */
    if (error != IM_OK) return P_FAILED;
    uint32_t kind = 0;
    do error = noted(im_file_look(path, &kind)); /* the held folder: its name cannot change while h is open */
    while (error != IM_OK && passing_win(&wait, error));
    if (error == IM_OK && kind == IM_FILE_FOLDER) return *out = h, P_OK;
#ifdef HELIO_TEST_HOOKS
    if (error != IM_OK) note_hold(error, refused + 1, &wait, true);
    else note_hold_number(0x10000u | kind, refused + 1, &wait, true);
#endif
    im_file_close(h);
    if (held_refusal(error)) return holds_held++, P_HELD;
    return P_FAILED;
}

void p_dir_close(p_dir *dir) {
    if (!dir) return;
    for (int i = dir->count; i-- > 0;) im_file_close(dir->held[i]);
    p_free(dir->held);
    im_free(dir->path);
    im_free(dir);
}

p_result p_dir_open(const char *root, const char *rel, p_dir **out) {
    *out = NULL;
#ifdef HELIO_TEST_HOOKS
    plat_last_hold_error = 0, plat_last_hold_tries = 0, plat_last_hold_ms = 0;
#endif
    p_dir *dir = p_alloc(sizeof *dir);
    if (!dir) return P_FAILED;
    im_text path = {0};
    im_add(&path, root);
    p_result r = P_OK;
    if (path.failed) oom_seen = true, r = P_FAILED;
    for (const char *p = rel; r == P_OK && *p;) {
        size_t n = 0;
        while (p[n] && p[n] != '/' && p[n] != '\\') n++;
        if (!n || (n == 1 && p[0] == '.') || (n == 2 && p[0] == '.' && p[1] == '.')) {
            r = P_FAILED;
            break;
        }
        im_add(&path, "/"), im_add_bytes(&path, p, n);
        if (path.failed) {
            oom_seen = true;
            r = P_FAILED;
            break;
        }
        im_file *h = NULL;
        r = hold_folder(path.data, &h);
        if (r == P_OK && !p_dir_add_handle(dir, h)) {
            im_file_close(h);
            r = P_FAILED;
        }
        p += n;
        if (*p) p++;
    }
    if (r != P_OK) {
        im_text_free(&path);
        p_dir_close(dir);
        return r;
    }
    dir->path = path.data;
    *out = dir;
    return P_OK;
}

static bool plain_name(const char *name) {
    if (!*name || (name[0] == '.' && (!name[1] || (name[1] == '.' && !name[2])))) return false;
    for (const char *p = name; *p; p++)
        if (*p == '/' || *p == '\\' || *p == ':') return false;
    return true;
}

static char *inside(const p_dir *dir, const char *name) {
    if (!plain_name(name)) return NULL;
    im_text t = {0};
    im_add(&t, dir->path), im_add(&t, "/"), im_add(&t, name);
    if (t.failed) {
        oom_seen = true;
        im_text_free(&t);
        return NULL;
    }
    return t.data;
}

static size_t win_root_prefix(const char *p) {
    /* Drive root "C:\" or "C:/" (drive-relative "C:foo" returns 0 and is rejected by caller). */
    if (((p[0] >= 'A' && p[0] <= 'Z') || (p[0] >= 'a' && p[0] <= 'z')) && p[1] == ':' &&
        (p[2] == '\\' || p[2] == '/')) {
        return 3;
    }
    /* UNC root "\\server\share\" */
    if ((p[0] == '\\' || p[0] == '/') && (p[1] == '\\' || p[1] == '/')) {
        size_t i = 2;
        while (p[i] && p[i] != '\\' && p[i] != '/') i++;
        if (p[i] == '\\' || p[i] == '/') i++;
        while (p[i] && p[i] != '\\' && p[i] != '/') i++;
        if (p[i] == '\\' || p[i] == '/') i++;
        return i;
    }
    return 0;
}

static bool win_is_drive_relative(const char *p) {
    return ((p[0] >= 'A' && p[0] <= 'Z') || (p[0] >= 'a' && p[0] <= 'z')) && p[1] == ':' &&
           p[2] != '\\' && p[2] != '/';
}

p_result p_dir_open_root(const char *folder, p_dir **out) {
    *out = NULL;
    if (!folder || !*folder) return P_FAILED;
    if (win_is_drive_relative(folder)) return P_FAILED;
    p_dir *dir = p_alloc(sizeof *dir);
    if (!dir) return P_FAILED;
    im_text full = {0};
    size_t rlen = win_root_prefix(folder);
    if (rlen == 0) {
        char *cwd = NULL;
        if (p_cwd(&cwd) != P_OK || !cwd) {
            p_dir_close(dir);
            return P_FAILED;
        }
        im_add(&full, cwd);
        p_free(cwd);
        if (full.length > 0 && full.data[full.length - 1] != '\\' && full.data[full.length - 1] != '/')
            im_add(&full, "\\");
        im_add(&full, folder);
    } else {
        im_add(&full, folder);
    }
    if (full.failed) {
        oom_seen = true;
        im_text_free(&full);
        p_dir_close(dir);
        return P_FAILED;
    }
    rlen = win_root_prefix(full.data);
    /* Normalize "." and ".." lexically (refusing ".." past the drive/UNC root or across a reparse point)
       so ordinary parent-relative paths like "..\sibling" resolve cleanly to one canonical path before holding. */
    im_text norm = {0};
    im_add_bytes(&norm, full.data, rlen);
    p_result nr = norm.failed ? (oom_seen = true, P_FAILED) : P_OK;
    const char *scan = full.data + rlen;
    while (nr == P_OK && *scan) {
        while (*scan == '\\' || *scan == '/') scan++;
        if (!*scan) break;
        size_t n = 0;
        while (scan[n] && scan[n] != '\\' && scan[n] != '/') n++;
        if (n == 1 && scan[0] == '.') {
            scan += n;
            continue;
        }
        if (n == 2 && scan[0] == '.' && scan[1] == '.') {
            if (norm.length <= rlen) {
                nr = P_FAILED;
                break;
            }
            /* Refuse popping across a reparse point/junction so ".." cannot escape through a link. */
            uint32_t kind;
            if (noted(im_file_look(norm.data, &kind)) != IM_OK || (kind & IM_FILE_LINK)) {
                nr = P_FAILED;
                break;
            }
            while (norm.length > rlen && norm.data[norm.length - 1] != '\\' && norm.data[norm.length - 1] != '/')
                norm.length--;
            if (norm.length > rlen && (norm.data[norm.length - 1] == '\\' || norm.data[norm.length - 1] == '/'))
                norm.length--;
            norm.data[norm.length] = '\0';
            scan += n;
            continue;
        }
        if (norm.length > 0 && norm.data[norm.length - 1] != '\\' && norm.data[norm.length - 1] != '/')
            im_add(&norm, "\\");
        im_add_bytes(&norm, scan, n);
        if (norm.failed) {
            oom_seen = true;
            nr = P_FAILED;
            break;
        }
        scan += n;
    }
    im_text_free(&full);
    if (nr != P_OK) {
        im_text_free(&norm);
        p_dir_close(dir);
        return nr;
    }
    /* Hold every ancestor component above the final folder without sharing its deletion so no ancestor junction
       or directory can be renamed or retargeted while child reads resolve through dir->path. */
    im_text prefix = {0};
    im_add_bytes(&prefix, norm.data, rlen);
    p_result r = prefix.failed ? (oom_seen = true, P_FAILED) : P_OK;
    const char *p = norm.data + rlen;
    while (r == P_OK && *p) {
        while (*p == '\\' || *p == '/') p++;
        if (!*p) break;
        size_t n = 0;
        while (p[n] && p[n] != '\\' && p[n] != '/') n++;
        const char *after = p + n;
        while (*after == '\\' || *after == '/') after++;
        if (prefix.length > 0 && prefix.data[prefix.length - 1] != '\\' && prefix.data[prefix.length - 1] != '/')
            im_add(&prefix, "\\");
        im_add_bytes(&prefix, p, n);
        if (prefix.failed) {
            oom_seen = true;
            r = P_FAILED;
            break;
        }
        im_file *h = NULL;
        if (*after) {
            /* Ancestor component: hold without sharing its deletion (allow ancestor junctions, just pin them). */
            r = hold_ancestor(prefix.data, &h);
        } else {
            /* Final target folder: hold AND refuse reparse points / junctions. */
#ifdef HELIO_TEST_HOOKS
            if (plat_pause) plat_pause("ancestors-held");
#endif
            r = hold_folder(prefix.data, &h);
        }
        if (r == P_OK && !p_dir_add_handle(dir, h)) {
            im_file_close(h);
            r = P_FAILED;
        }
        p = after;
    }
    /* Handle opening a bare drive/share root itself. */
    if (r == P_OK && dir->count == 0) {
        im_file *h = NULL;
        r = hold_folder(prefix.data, &h);
        if (r == P_OK && !p_dir_add_handle(dir, h)) {
            im_file_close(h);
            r = P_FAILED;
        }
    }
    im_text_free(&norm);
    if (r != P_OK) {
        im_text_free(&prefix);
        p_dir_close(dir);
        return r;
    }
    dir->path = prefix.data;
    *out = dir;
    return P_OK;
}

p_result p_dir_open_child(p_dir *parent, const char *name, p_dir **out) {
    *out = NULL;
    if (!parent || !name) return P_FAILED;
    char *child_path = inside(parent, name);
    if (!child_path) return P_FAILED;
    p_dir *dir = p_alloc(sizeof *dir);
    if (!dir) {
        im_free(child_path);
        return P_FAILED;
    }
    im_file *h = NULL;
    p_result r = hold_folder(child_path, &h);
    if (r != P_OK) {
        im_free(child_path);
        p_dir_close(dir);
        return r;
    }
    if (!p_dir_add_handle(dir, h)) {
        im_file_close(h);
        im_free(child_path);
        p_dir_close(dir);
        return P_FAILED;
    }
    dir->path = child_path;
    *out = dir;
    return P_OK;
}

p_result p_dir_entry_kind(p_dir *dir, const char *name, p_entry_kind *out) {
    *out = P_ENTRY_MISSING;
    if (!dir || !name) return P_FAILED;
    char *child_path = inside(dir, name);
    if (!child_path) return P_FAILED;
    uint32_t kind;
    im_result error;
    p_wait wait = {.once = call_held()};
    do error = noted(im_file_look(child_path, &kind));
    while (error != IM_OK && passing_win(&wait, error));
    im_free(child_path);
    if (error == IM_MISSING) return P_OK; /* *out says so */
    if (held_refusal(error)) return holds_held++, P_HELD;
    if (error != IM_OK) return P_FAILED;
    *out = kind & IM_FILE_LINK ? P_ENTRY_LINK : kind & IM_FILE_FOLDER ? P_ENTRY_DIR : P_ENTRY_FILE;
    return P_OK;
}

/* Opens a file inside a held folder as itself, without sharing its deletion so its name stays put while it is checked,
   and refuses a reparse point or a folder in its place. */
static p_result open_inside(const char *path, uint32_t access, im_file **out, p_wait *wait) {
    im_file *h = NULL;
    im_result error;
    do error = noted(im_file_open(path, access, SHARE_NAME, IM_OPEN_EXISTING, IM_OPEN_LINK, &h));
    while (error != IM_OK && passing_win(wait, error));
    if (error == IM_MISSING) return P_MISSING;
    uint32_t kind = 0;
    if (error == IM_OK) {
        do error = noted(im_file_look(path, &kind));
        while (error != IM_OK && passing_win(wait, error));
    }
    if (error == IM_OK && !kind) return *out = h, P_OK;
    im_file_close(h);
    if (held_refusal(error)) return holds_held++, P_HELD;
    return P_FAILED;
}

static p_result dir_read_win(p_dir *dir, const char *name, size_t most, bool head_only, char **data, size_t *length) {
    char *path = inside(dir, name);
    if (!path) return P_FAILED;
    im_file *h = NULL;
    p_wait wait = {0}; /* one wait from the open to the end of the read, as the SDK's im_read */
    p_result r = open_inside(path, IM_ACCESS_READ, &h, &wait);
    if (r != P_OK) {
#ifdef HELIO_TEST_HOOKS
        log_read_name_win(path, 0);
#endif
        im_free(path);
        return r;
    }
    r = read_handle_ex(h, &wait, most, head_only, data, length);
    im_file_close(h);
#ifdef HELIO_TEST_HOOKS
    log_read_name_win(path, r == P_OK ? *length : 0);
#endif
    im_free(path);
    return r;
}

p_result p_dir_read(p_dir *dir, const char *name, size_t most, char **data, size_t *length) { return dir_read_win(dir, name, most, false, data, length); }

p_result p_dir_read_head(p_dir *dir, const char *name, size_t most, char **data, size_t *length) { return dir_read_win(dir, name, most, true, data, length); }

p_result p_dir_write(p_dir *dir, const char *name, const char *data, size_t length, bool replace, const char *unique) {
    char *path = inside(dir, name);
    if (!path) return P_FAILED;
    p_result r = p_write(path, data, length, replace, unique); /* a new temporary file moved onto the name: never through a link */
    im_free(path);
    return r;
}

p_result p_dir_write_checked(p_dir *dir, const char *name, const char *data, size_t length,
                             bool replace, const char *unique, p_verify_fn verify, void *user) {
    if (!dir || !name || !unique || !*unique) return P_FAILED;
    char *target_path = inside(dir, name);
    if (!target_path) return P_FAILED;
    im_text temp = {0};
    im_add(&temp, target_path), im_add(&temp, "."), im_add(&temp, unique), im_add(&temp, ".part");
    im_file *h = NULL;
    im_result error = temp.failed ? IM_FAILED
                                  : noted(im_file_open(temp.data, IM_ACCESS_WRITE | IM_ACCESS_DELETE, IM_SHARE_READ, IM_OPEN_NEW, 0, &h));
    if (error != IM_OK) {
        im_text_free(&temp), im_free(target_path);
        if (error == IM_MISSING) return P_MISSING;
        if (held_refusal(error)) return holds_held++, P_HELD;
        return P_FAILED;
    }
    bool good = write_all(h, data, length, SIZE_MAX);
#ifdef HELIO_TEST_HOOKS
    if (plat_fail_sync) good = false;
#endif
    good = good && im_file_flush(h) == IM_OK;
    /* Keep h open, sharing neither writing nor deleting, across verify(user) so no process
       can modify or substitute the temporary file before we publish it. */
    bool stands = good && (!verify || verify(user));
    im_file_close(h);
    p_result res = !good ? P_FAILED : P_EXISTS;
    for (p_wait wait = {.once = call_held()}; stands;) {
        error = noted(im_file_move(temp.data, target_path, IM_MOVE_THROUGH | (replace ? IM_MOVE_REPLACE : 0)));
        uint32_t kind;
        if (error == IM_OK) res = P_OK;
        else if (!replace && (error == IM_EXISTS || im_file_look(target_path, &kind) == IM_OK)) res = P_EXISTS;
        else if (error == IM_MISSING) res = P_MISSING;
        else if (passing_win(&wait, error)) {
            stands = !verify || verify(user); /* who held the target may have changed it since the last look */
            continue;
        } else res = held_refusal(error) ? (holds_held++, P_HELD) : P_FAILED;
        break;
    }
    if (res != P_OK) im_file_delete(temp.data);
    im_text_free(&temp);
    if (res != P_OK) {
        im_free(target_path);
        return res;
    }
#ifdef HELIO_TEST_HOOKS
    if (plat_fail_write_flush) {
        im_free(target_path);
        return P_UNFLUSHED;
    }
#endif
    bool settled = settle_win(target_path);
    im_free(target_path);
    return settled ? P_OK : P_UNFLUSHED;
}

static size_t win_cstr_len(const char *s) {
    size_t n = 0;
    while (s && s[n]) n++;
    return n;
}

static bool win_cstr_eq(const char *a, const char *b) {
    size_t i = 0;
    while (a[i] && b[i] && a[i] == b[i]) i++;
    return a[i] == b[i];
}

static bool win_cstr_starts_n(const char *s, const char *prefix, size_t n) {
    for (size_t i = 0; i < n; i++)
        if (s[i] != prefix[i]) return false;
    return true;
}

static size_t win_wlen(const wchar_t *w) {
    size_t n = 0;
    while (w && w[n]) n++;
    return n;
}

bool p_dir_same_child(p_dir *root, const char *rel_dir, p_dir *held) {
    if (!root || !held || !root->path || !held->path) return false;
    if (!rel_dir || !*rel_dir) return win_cstr_eq(root->path, held->path);
    size_t rlen = win_cstr_len(root->path);
    if (!win_cstr_starts_n(held->path, root->path, rlen)) return false;
    return rlen > 0 && (root->path[rlen - 1] == '\\' || root->path[rlen - 1] == '/' ||
                        held->path[rlen] == '\\' || held->path[rlen] == '/');
}

static size_t win_wide_root_len(const wchar_t *w) {
    if (!w || !*w) return 0;
    if (w[0] == L'\\' && w[1] == L'\\') {
        size_t i = 2;
        if ((w[2] == L'?' || w[2] == L'.') && w[3] == L'\\') {
            i = 4;
            if ((w[4] == L'U' || w[4] == L'u') && (w[5] == L'N' || w[5] == L'n') &&
                (w[6] == L'C' || w[6] == L'c') && w[7] == L'\\') {
                i = 8;
                while (w[i] && w[i] != L'\\') i++;
                if (w[i] == L'\\') { i++; while (w[i] && w[i] != L'\\') i++; }
                return i;
            }
            if (((w[4] >= L'A' && w[4] <= L'Z') || (w[4] >= L'a' && w[4] <= L'z')) && w[5] == L':')
                return w[6] == L'\\' ? 7 : 6;
        }
        while (w[i] && w[i] != L'\\' && w[i] != L'/') i++;
        if (w[i] == L'\\' || w[i] == L'/') {
            i++;
            while (w[i] && w[i] != L'\\' && w[i] != L'/') i++;
        }
        return i;
    }
    if (((w[0] >= L'A' && w[0] <= L'Z') || (w[0] >= L'a' && w[0] <= L'z')) && w[1] == L':')
        return (w[2] == L'\\' || w[2] == L'/') ? 3 : 2;
    return (w[0] == L'\\' || w[0] == L'/') ? 1 : 0;
}

static wchar_t win_wlower(wchar_t c) {
    return (c >= L'A' && c <= L'Z') ? (wchar_t)(c - L'A' + L'a') : c;
}

static bool win_weq_ci_n(const wchar_t *a, const wchar_t *b, size_t n) {
    for (size_t i = 0; i < n; i++)
        if (win_wlower(a[i]) != win_wlower(b[i])) return false;
    return true;
}

/* Normalizes a UTF-8 Windows path against CWD into a canonical absolute wide path (resolving . and ..,
   converting / to \, rejecting .. past the drive/UNC root). */
static bool win_norm_abs_wide(const char *path, wchar_t **out, size_t *root_len_out) {
    *out = NULL;
    if (root_len_out) *root_len_out = 0;
    if (!path || !*path) return false;
    im_text full = {0};
    bool is_abs = (path[0] == '\\' || path[0] == '/' ||
                   (((path[0] >= 'A' && path[0] <= 'Z') || (path[0] >= 'a' && path[0] <= 'z')) && path[1] == ':'));
    if (!is_abs) {
        char *cwd = NULL;
        if (p_cwd(&cwd) != P_OK || !cwd) return false;
        im_add(&full, cwd);
        p_free(cwd);
        if (full.length > 0 && full.data[full.length - 1] != '\\' && full.data[full.length - 1] != '/')
            im_add(&full, "\\");
        im_add(&full, path);
    } else {
        im_add(&full, path);
    }
    if (full.failed || !full.data) { im_text_free(&full); return false; }

    /* Normalize slashes and resolve . and .. lexically. */
    wchar_t *raw = wide_alloc(full.data);
    im_text_free(&full);
    if (!raw) return false;
    size_t rlen = win_wide_root_len(raw);
    if (rlen == 0) { im_free(raw); return false; }
    size_t raw_len = win_wlen(raw);
    wchar_t *norm = p_alloc((raw_len + 2) * sizeof(wchar_t));
    if (!norm) { im_free(raw); return false; }
    size_t out_len = 0;
    for (size_t i = 0; i < rlen; i++) norm[out_len++] = (raw[i] == L'/') ? L'\\' : raw[i];
    size_t scan = rlen;
    bool ok = true;
    while (scan < raw_len) {
        while (scan < raw_len && (raw[scan] == L'\\' || raw[scan] == L'/')) scan++;
        if (scan >= raw_len) break;
        size_t start = scan;
        while (scan < raw_len && raw[scan] != L'\\' && raw[scan] != L'/') scan++;
        size_t n = scan - start;
        if (n == 1 && raw[start] == L'.') continue;
        if (n == 2 && raw[start] == L'.' && raw[start + 1] == L'.') {
            if (out_len <= rlen) { ok = false; break; }
            while (out_len > rlen && norm[out_len - 1] != L'\\') out_len--;
            if (out_len > rlen && norm[out_len - 1] == L'\\') out_len--;
            continue;
        }
        if (out_len > 0 && norm[out_len - 1] != L'\\') norm[out_len++] = L'\\';
        for (size_t k = 0; k < n; k++) norm[out_len++] = raw[start + k];
    }
    im_free(raw);
    if (!ok) { p_free(norm); return false; }
    while (out_len > rlen && norm[out_len - 1] == L'\\') out_len--;
    norm[out_len] = L'\0';
    *out = norm;
    if (root_len_out) *root_len_out = rlen;
    return true;
}

static bool win_prefix_has_reparse(const wchar_t *wpath) {
    size_t n = win_wlen(wpath);
    wchar_t *buf = p_alloc((n + 1) * sizeof(wchar_t));
    if (!buf) return true;
    for (size_t k = 0; k <= n; k++) buf[k] = wpath[k];
    size_t i = win_wide_root_len(buf);
    while (i < n) {
        while (i < n && (buf[i] == L'\\' || buf[i] == L'/')) i++;
        if (i >= n) break;
        size_t start = i;
        while (i < n && buf[i] != L'\\' && buf[i] != L'/') i++;
        size_t seg_len = i - start;
        if (seg_len == 2 && buf[start] == L'.' && buf[start + 1] == L'.') continue;
        wchar_t saved = buf[i];
        buf[i] = L'\0';
        char *part = utf8_alloc(buf);
        uint32_t kind = 0;
        bool link = !part || noted(im_file_look(part, &kind)) == IM_NO_MEMORY || (kind & IM_FILE_LINK);
        im_free(part);
        if (link) {
            p_free(buf);
            return true;
        }
        buf[i] = saved;
    }
    p_free(buf);
    return false;
}

bool p_inside(const char *outer, const char *inner) {
    wchar_t *raw = wide_alloc(inner), *o = NULL, *i = NULL;
    size_t o_root = 0, i_root = 0;
    bool in = !raw || win_prefix_has_reparse(raw) || !win_norm_abs_wide(outer, &o, &o_root) || !win_norm_abs_wide(inner, &i, &i_root)
        || win_prefix_has_reparse(o) || win_prefix_has_reparse(i); /* a link may lead anywhere */
    if (!in) {
        size_t on = win_wlen(o), n = win_wlen(i);
        while (on && o[on - 1] == L'\\') on--;
        in = n >= on && win_weq_ci_n(i, o, on) && (n == on || i[on] == L'\\');
    }
    im_free(raw), p_free(o), p_free(i);
    return in;
}

bool p_contained(const char *folder, const char *path) {
    if (!folder || !*folder || !path || !*path) return false;
    p_dir *root = NULL;
    if (p_dir_open_root(folder, &root) != P_OK) return false;
    p_dir_close(root);
    wchar_t *rf = NULL, *rp = NULL;
    size_t rf_root = 0, rp_root = 0;
    if (!win_norm_abs_wide(folder, &rf, &rf_root)) return false;
    if (!win_norm_abs_wide(path, &rp, &rp_root)) { p_free(rf); return false; }

    /* Reject any reparse point (junction/symlink) along folder or along path (including leaf). */
    bool ok = false;
    if (!win_prefix_has_reparse(rf) && !win_prefix_has_reparse(rp)) {
        /* Also check the raw un-normalized path for any reparse point before .. could hide it. */
        wchar_t *raw_p = wide_alloc(path);
        bool raw_reparse = !raw_p || win_prefix_has_reparse(raw_p);
        im_free(raw_p);
        if (!raw_reparse) {
            size_t flen = win_wlen(rf);
            size_t plen = win_wlen(rp);
            if (plen >= flen &&
                win_weq_ci_n(rp, rf, flen) &&
                (plen == flen || (flen > 0 && rf[flen - 1] == L'\\') || rp[flen] == L'\\')) {
                ok = true;
            }
        }
    }
    p_free(rf);
    p_free(rp);
    return ok;
}

p_result p_dir_remove(p_dir *dir, const char *name) {
    char *path = inside(dir, name);
    if (!path) return P_FAILED;
    p_result r = p_remove(path); /* removes a link in its place, never its target */
    im_free(path);
    return r;
}

p_result p_dir_mtime(p_dir *dir, const char *name, uint64_t *mtime_us) {
    char *path = inside(dir, name);
    if (!path) return P_FAILED;
    p_result r = p_file_mtime(path, mtime_us);
    im_free(path);
    return r;
}

p_result p_dir_sync(p_dir *dir, const char *name) {
#ifdef HELIO_TEST_HOOKS
    if (plat_fail_flush || plat_fail_sync) return P_FAILED;
#endif
    char *path = inside(dir, name);
    if (!path) return P_FAILED;
    im_file *h = NULL;
    p_wait wait = {0};
    p_result r = open_inside(path, IM_ACCESS_WRITE, &h, &wait);
    if (r == P_OK) {
        bool ok = im_file_flush(h) == IM_OK;
        im_file_close(h);
        r = ok && settle_win(path) ? P_OK : P_FAILED;
    }
    im_free(path);
    return r;
}

/* Makes a folder inside a held one and flushes it through its own handle, opened as itself and without
   sharing its deletion, so a junction put in its place after it was made is refused, never flushed through. */
p_result p_dir_folder(p_dir *dir, const char *name) {
    char *path = inside(dir, name);
    if (!path) return P_FAILED;
    p_result r = from(im_make_folder(path));
#ifdef HELIO_TEST_HOOKS
    if (r == P_OK && plat_pause) plat_pause("after-make-folder");
#endif
    im_file *h = NULL;
    im_result error = IM_OK, refusal = IM_OK;
    p_wait wait = {.once = call_held()};
    unsigned long refused = 0;
    while (r == P_OK) {
        error = im_file_open(path, IM_ACCESS_WRITE | IM_ACCESS_LIST | IM_ACCESS_ATTRIBUTES, SHARE_NAME, IM_OPEN_EXISTING, ITSELF, &h);
        if (error == IM_OK) break;
        refused++, refusal = error;
        if (!passing_win(&wait, error)) r = held_refusal(error) ? (holds_held++, P_HELD) : P_FAILED;
    }
#ifdef HELIO_TEST_HOOKS
    if (refused) note_hold(refusal, refused, &wait, r != P_OK); /* the new folder is held as itself, so its refusals are a hold's */
#endif
    (void)refused, (void)refusal;
    if (r == P_OK) { /* the folder h holds: its name cannot change while h is open */
        uint32_t kind;
        if (im_file_look(path, &kind) != IM_OK || kind != IM_FILE_FOLDER) r = P_FAILED;
    }
#ifdef HELIO_TEST_HOOKS
    if (r == P_OK && plat_fail_flush) r = P_FAILED;
#endif
    if (r == P_OK) {
        error = im_file_flush(h);
        /* WORKAROUND: as in sync_dir_win, the 9p redirector has no flush for a folder handle. */
        if (error != IM_OK && !(error == IM_UNSUPPORTED && is_wsl_unc(path))) r = P_FAILED;
    }
    im_file_close(h);
    if (r == P_OK && !settle_win(path)) r = P_FAILED; /* the parent: held, so its name cannot change */
    im_free(path);
    return r;
}

p_result p_dir_list(p_dir *dir, bool (*each)(void *user, const char *name), void *user) { return p_list(dir->path, each, user); }
p_result p_dir_list_times(p_dir *dir, bool (*each)(void *user, const char *name, uint64_t mtime_us), void *user) { return p_list_times(dir->path, each, user); }

const char *p_host(void) { return "windows"; }

p_result p_beside_program(const char *name, char **path_out) {
    *path_out = NULL;
    char *program = NULL;
    if (planted_oom() || noted(im_program_path(&program)) != IM_OK) return P_FAILED;
    size_t folder = im_length(program);
    while (folder && program[folder - 1] != '\\' && program[folder - 1] != '/') folder--;
    im_text path = {0};
    im_add_bytes(&path, program, folder), im_add(&path, name);
    im_free(program);
    if (path.failed) return oom_seen = true, im_text_free(&path), P_FAILED;
    *path_out = path.data;
    return P_OK;
}
