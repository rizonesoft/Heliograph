#include <impossible/file.h>
#include <impossible/text.h>
#include <windows.h>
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
unsigned long plat_last_hold_error = 0; /* the Windows error of the last refused folder hold, for a test to report */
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

void *p_alloc(size_t bytes) {
#ifdef HELIO_TEST_HOOKS
    if (plat_alloc_armed && plat_fail_alloc_after && ++plat_alloc_count >= plat_fail_alloc_after) {
        oom_seen = true;
        if (!plat_fail_alloc_fired) {
            plat_fail_alloc_fired = true;
            plat_fail_alloc_in_reply = plat_alloc_in_reply;
        }
        return NULL;
    }
#endif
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

/* Milliseconds of a monotonic clock (QueryPerformanceCounter, in Tier 0), split so the product cannot overflow. */
static uint64_t ms_now(void) {
    LARGE_INTEGER count, frequency;
    QueryPerformanceCounter(&count), QueryPerformanceFrequency(&frequency);
    uint64_t c = (uint64_t)count.QuadPart, f = (uint64_t)frequency.QuadPart;
    return c / f * 1000u + c % f * 1000u / f;
}

/* A wait for a file or folder another program holds (an indexer, antivirus, or a rename in progress): sharing, lock and
   access-denied refusals are retried 4 ms apart for 2 s from the first refusal, so how long it may wait does not depend
   on how long each Sleep takes on a busy host. Each caller zeroes its own wait before its loop. */
enum { HOLD_BUDGET_MS = 2000 };
typedef struct {
    uint64_t first; /* ms_now() of the first refusal */
    unsigned long refused;
    bool once; /* a folder hold after one of the call's holds was held: a sharing or lock refusal is not waited out */
} p_wait;

static bool held_refusal(DWORD error);
static unsigned long holds_held = 0, holds_at_call = 0; /* one call at a time: Heliograph runs no threads */
static bool quiet; /* p_quiet: nothing is waited for */
static bool call_held(void) { return holds_held != holds_at_call; } /* this call has met a held file or folder already */

static bool passing_win(p_wait *wait, DWORD error) {
    if (error != ERROR_SHARING_VIOLATION && error != ERROR_ACCESS_DENIED && error != ERROR_LOCK_VIOLATION) return false;
    if (quiet || (wait->once && held_refusal(error))) return false;
    if (!wait->refused++) wait->first = ms_now();
    if (ms_now() - wait->first >= HOLD_BUDGET_MS) return false;
    Sleep(4);
    return ms_now() - wait->first < HOLD_BUDGET_MS; /* a budget that ran out while asleep gets no further try */
}

static p_result read_handle_ex(HANDLE h, p_wait *wait, size_t most, bool head_only, char **data, size_t *length) {
    char *buf = NULL;
    size_t used = 0, cap = 0;
    char part[4096];
    DWORD got = 0;
    p_result r = P_OK;
    for (;;) {
        DWORD ask = sizeof part;
        if (head_only) {
            if (used >= most) break;
            if (most - used < ask) ask = (DWORD)(most - used);
        }
        if (!ReadFile(h, part, ask, &got, NULL)) {
            DWORD error = GetLastError();
            if (error == ERROR_BROKEN_PIPE) break;
            if (error == ERROR_LOCK_VIOLATION) {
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
static void log_read_name_win(const char *path, size_t bytes) {
    plat_read_calls++;
    if (plat_read_delay_ms) Sleep(plat_read_delay_ms);
    if (!plat_read_log_path) return;
    wchar_t *wlog = im_wide(plat_read_log_path);
    if (!wlog) return;
    HANDLE h = CreateFileW(wlog, FILE_APPEND_DATA, FILE_SHARE_READ | FILE_SHARE_WRITE, NULL, OPEN_ALWAYS, FILE_ATTRIBUTE_NORMAL, NULL);
    im_free(wlog);
    if (h != INVALID_HANDLE_VALUE) {
        char nb[32];
        size_t pos = 0;
        if (bytes == 0) nb[pos++] = '0';
        else {
            char rev[32];
            size_t rl = 0;
            size_t v = bytes;
            while (v) { rev[rl++] = (char)('0' + (v % 10)); v /= 10; }
            while (rl) nb[pos++] = rev[--rl];
        }
        nb[pos++] = '\t';
        DWORD wrote = 0;
        WriteFile(h, nb, (DWORD)pos, &wrote, NULL);
        WriteFile(h, path, (DWORD)im_length(path), &wrote, NULL);
        WriteFile(h, "\n", 1, &wrote, NULL);
        CloseHandle(h);
    }
}
#endif

static p_result read_path_win(const char *path, size_t most, bool head_only, char **data, size_t *length) {
    wchar_t *wide = wide_alloc(path);
    if (!wide) return P_FAILED;
    HANDLE file;
    DWORD error = 0;
    p_wait wait = {.once = call_held()};
    for (;;) {
        file = CreateFileW(wide, GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE, NULL, OPEN_EXISTING, 0, NULL);
        if (file != INVALID_HANDLE_VALUE) break;
        error = GetLastError();
        if (!passing_win(&wait, error)) break;
    }
    im_free(wide);
    if (file == INVALID_HANDLE_VALUE) {
#ifdef HELIO_TEST_HOOKS
        log_read_name_win(path, 0);
#endif
        if (error == ERROR_FILE_NOT_FOUND || error == ERROR_PATH_NOT_FOUND) return P_MISSING;
        if (held_refusal(error)) return holds_held++, P_HELD;
        return P_FAILED;
    }
    p_result r = read_handle_ex(file, &wait, most, head_only, data, length);
    CloseHandle(file);
#ifdef HELIO_TEST_HOOKS
    log_read_name_win(path, r == P_OK ? *length : 0);
#endif
    return r;
}

p_result p_read(const char *path, size_t most, char **data, size_t *length) { return read_path_win(path, most, false, data, length); }

p_result p_read_head(const char *path, size_t most, char **data, size_t *length) { return read_path_win(path, most, true, data, length); }

/* A refusal that means another program holds the name (not a permission, which refuses as access denied too). */
static bool held_refusal(DWORD error) { return error == ERROR_SHARING_VIOLATION || error == ERROR_LOCK_VIOLATION; }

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
    wchar_t *to = wide_alloc(path), *from = wide_alloc(temp);
    HANDLE file = to && from ? CreateFileW(from, GENERIC_WRITE, 0, NULL, CREATE_NEW, FILE_ATTRIBUTE_NORMAL, NULL) : INVALID_HANDLE_VALUE;
    bool made = file != INVALID_HANDLE_VALUE, good = made;
    for (size_t done = 0; good && done < length;) {
        DWORD wrote = 0, part = length - done > 1u << 20 ? 1u << 20 : (DWORD)(length - done);
        good = WriteFile(file, data + done, part, &wrote, NULL) && wrote;
        done += wrote;
    }
    if (made) CloseHandle(file);
#ifdef HELIO_TEST_HOOKS
    if (plat_die_in_put) ExitProcess(9);
#endif
    good = good && MoveFileExW(from, to, MOVEFILE_REPLACE_EXISTING);
    if (made && !good) DeleteFileW(from);
    im_free(to), im_free(from);
    return good;
}
#ifdef HELIO_TEST_HOOKS
void p_test_note_hold(void) { holds_held++; }
#endif

#ifdef HELIO_TEST_HOOKS
/* Runs the wait against an operation refused every time with error; returns its tries, sets *ms to their time and
   *held to whether a hold given up on that error is P_HELD. */
unsigned long plat_retry_probe(unsigned long error, unsigned long *ms, bool *held) {
    *held = held_refusal((DWORD)error);
    p_wait wait = {0};
    uint64_t start = ms_now();
    unsigned long tries = 0;
    do tries++;
    while (passing_win(&wait, (DWORD)error));
    *ms = (unsigned long)(ms_now() - start);
    return tries;
}

/* What a folder hold met: its last refused error, how many opens were refused, and for how long; given_up when the
   hold failed. */
static void note_hold(DWORD error, unsigned long refused, const p_wait *wait, bool given_up) {
    plat_last_hold_error = error, plat_last_hold_tries = refused;
    plat_last_hold_ms = wait->refused ? (unsigned long)(ms_now() - wait->first) : 0;
    plat_holds_refused++;
    if (given_up) {
        plat_holds_given_up++;
        plat_given_up_error = plat_last_hold_error, plat_given_up_tries = plat_last_hold_tries, plat_given_up_ms = plat_last_hold_ms;
    }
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
    bool is_wsl = is_wsl_unc(dir_utf8);
    wchar_t *wide = im_wide(dir_utf8);
    im_free(copy);
    if (!wide) return false;
    HANDLE dir = CreateFileW(wide, GENERIC_WRITE, FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE, NULL, OPEN_EXISTING, FILE_FLAG_BACKUP_SEMANTICS, NULL);
    im_free(wide);
    if (dir == INVALID_HANDLE_VALUE) return false;
    bool ok = FlushFileBuffers(dir) != 0;
    DWORD err = ok ? 0 : GetLastError();
    CloseHandle(dir);
    /* WORKAROUND: Windows 9p redirector (\\wsl.localhost\ and \\wsl$\) does not implement IRP_MJ_FLUSH_BUFFERS on
       directory handles (returning ERROR_INVALID_FUNCTION/ERROR_NOT_SUPPORTED); local NTFS and non-WSL UNC shares
       require strict FlushFileBuffers, and CreateFileW open + file-handle FlushFileBuffers remain strict everywhere. */
    return ok || (allow_unc_enosys && is_wsl && (err == ERROR_INVALID_FUNCTION || err == ERROR_NOT_SUPPORTED));
}

static bool settle_win(const char *path) { return settle_win_ex(path, true); }

p_result p_remove(const char *path) {
    wchar_t *wide = im_wide(path);
    if (!wide) return P_FAILED;
    DWORD err = 0;
    bool deleted = false;
    for (p_wait wait = {0};;) {
        if (DeleteFileW(wide)) {
            deleted = true;
            break;
        }
        err = GetLastError();
        if (!passing_win(&wait, err)) break;
    }
    im_free(wide);
    if (!deleted) {
        if (err == ERROR_FILE_NOT_FOUND || err == ERROR_PATH_NOT_FOUND) return P_MISSING;
        return P_FAILED;
    }
    return settle_win(path) ? P_OK : P_FAILED;
}

p_result p_claim(const char *path, const char *data, size_t length, const char *unique) {
    if (!p_remote(path)) return p_write(path, data, length, false, unique);
#ifdef HELIO_TEST_HOOKS
    if (plat_fail_sync) return P_FAILED;
#endif
    wchar_t *wide = wide_alloc(path);
    if (!wide) return P_FAILED;
    HANDLE file = INVALID_HANDLE_VALUE;
    DWORD error = 0;
    for (p_wait wait = {0};;) {
        file = CreateFileW(wide, GENERIC_WRITE | DELETE, FILE_SHARE_READ, NULL, CREATE_NEW, FILE_ATTRIBUTE_NORMAL, NULL);
        if (file != INVALID_HANDLE_VALUE) break;
        error = GetLastError();
        if (!passing_win(&wait, error)) break;
    }
    if (file == INVALID_HANDLE_VALUE) {
        im_free(wide);
        if (error == ERROR_FILE_EXISTS || error == ERROR_ALREADY_EXISTS) return P_EXISTS;
        return error == ERROR_PATH_NOT_FOUND || error == ERROR_FILE_NOT_FOUND ? P_MISSING : P_FAILED;
    }
    DWORD wrote = 0;
    bool whole = WriteFile(file, data, (DWORD)length, &wrote, NULL) && wrote == length; /* in one call: nobody sees half */
    bool flushed = whole && FlushFileBuffers(file);
    CloseHandle(file);
    if (!whole) DeleteFileW(wide); /* the name is this call's own */
    im_free(wide);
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
        wchar_t *wpath = im_wide(path);
        if (!wpath) return P_FAILED;
        /* 1. Write and flush complete payload to a short same-directory .part temp file
              (keeps temp well under MAX_PATH even for maximum-length session filenames). */
        wchar_t *wtemp = NULL;
        HANDLE tf = INVALID_HANDLE_VALUE;
        for (int attempt = 0; attempt < 32; attempt++) {
            uint64_t h = (uint64_t)(uintptr_t)&tf ^ p_tick() ^ ((++excl_seq + (uint64_t)attempt) * 2654435761u);
            h ^= h >> 33;
            h *= 0xff51afd7ed558ccdULL;
            h ^= h >> 33;
            char *temp = im_alloc(slash + 24);
            if (!temp) {
                im_free(wpath);
                return P_FAILED;
            }
            size_t p = 0;
            for (size_t i = 0; i < slash; i++) temp[p++] = path[i];
            temp[p++] = '.', temp[p++] = 'e', temp[p++] = 'x';
            static const char hx[] = "0123456789abcdef";
            for (int k = 7; k >= 0; k--) temp[p++] = hx[(h >> (k * 4)) & 0xf];
            const char *psfx = ".part";
            for (size_t i = 0; i <= 5; i++) temp[p++] = psfx[i];
            wtemp = im_wide(temp);
            im_free(temp);
            if (!wtemp) {
                im_free(wpath);
                return P_FAILED;
            }
            tf = CreateFileW(wtemp, GENERIC_WRITE, 0, NULL, CREATE_NEW, 0, NULL);
            if (tf != INVALID_HANDLE_VALUE) break;
            DWORD err = GetLastError();
            im_free(wtemp);
            wtemp = NULL;
            if (err == ERROR_FILE_EXISTS || err == ERROR_ALREADY_EXISTS) continue;
            im_free(wpath);
            return (err == ERROR_PATH_NOT_FOUND || err == ERROR_FILE_NOT_FOUND) ? P_MISSING : P_FAILED;
        }
        if (tf == INVALID_HANDLE_VALUE) {
            im_free(wpath);
            return P_FAILED;
        }
        const char *at = data;
        bool good = true;
        for (size_t left = length; good && left;) {
            DWORD part = left > 0x100000 ? 0x100000 : (DWORD)left, wrote = 0;
            good = WriteFile(tf, at, part, &wrote, NULL) && wrote;
            at += wrote, left -= wrote;
        }
        good = good && FlushFileBuffers(tf);
        CloseHandle(tf);
        if (!good) {
            DeleteFileW(wtemp);
            im_free(wtemp), im_free(wpath);
            return P_FAILED;
        }
        /* 2. Atomically publish complete flushed temp without replacing an existing destination
              (same non-replacing MoveFileExW semantics as ImpossibleSDK im_write(replace=false)). */
        p_result res = P_FAILED;
        for (p_wait wait = {0};;) {
            if (MoveFileExW(wtemp, wpath, MOVEFILE_WRITE_THROUGH)) {
                res = P_OK;
                break;
            }
            DWORD merr = GetLastError();
            if (merr == ERROR_ALREADY_EXISTS || merr == ERROR_FILE_EXISTS ||
                GetFileAttributesW(wpath) != INVALID_FILE_ATTRIBUTES) {
                res = P_EXISTS;
                break;
            }
            if (merr == ERROR_PATH_NOT_FOUND || merr == ERROR_FILE_NOT_FOUND) {
                res = P_MISSING;
                break;
            }
            if (!passing_win(&wait, merr)) {
                res = P_FAILED;
                break;
            }
        }
        if (res != P_OK) {
            DeleteFileW(wtemp);
            im_free(wtemp), im_free(wpath);
            return res;
        }
        im_free(wtemp), im_free(wpath);
#ifdef HELIO_TEST_HOOKS
        if (plat_fail_write_flush) return P_UNFLUSHED;
#endif
        return settle_win(path) ? P_OK : P_UNFLUSHED;
    }
    wchar_t *wide = im_wide(path);
    if (!wide) return P_FAILED;
    HANDLE file = CreateFileW(wide, GENERIC_WRITE, FILE_SHARE_READ, NULL, CREATE_NEW, 0, NULL);
    DWORD err = file == INVALID_HANDLE_VALUE ? GetLastError() : 0;
    if (file == INVALID_HANDLE_VALUE) {
        im_free(wide);
        if (err == ERROR_FILE_EXISTS || err == ERROR_ALREADY_EXISTS) return P_EXISTS;
        if (err == ERROR_PATH_NOT_FOUND || err == ERROR_FILE_NOT_FOUND) return P_MISSING;
        return P_FAILED;
    }
    bool good = FlushFileBuffers(file) != 0;
    CloseHandle(file);
    if (!good) {
        DeleteFileW(wide);
        im_free(wide);
        return P_FAILED;
    }
    im_free(wide);
#ifdef HELIO_TEST_HOOKS
    if (plat_fail_write_flush) return P_UNFLUSHED;
#endif
    return settle_win(path) ? P_OK : P_UNFLUSHED;
}

p_result p_file_mtime(const char *path, uint64_t *mtime_us) {
    wchar_t *wide = im_wide(path);
    if (!wide) return P_FAILED;
    WIN32_FIND_DATAW fd;
    HANDLE h = FindFirstFileW(wide, &fd);
    DWORD err = h == INVALID_HANDLE_VALUE ? GetLastError() : 0;
    im_free(wide);
    if (h == INVALID_HANDLE_VALUE) {
        if (err == ERROR_FILE_NOT_FOUND || err == ERROR_PATH_NOT_FOUND) return P_MISSING;
        return P_FAILED;
    }
    FindClose(h);
    uint64_t ticks = ((uint64_t)fd.ftLastWriteTime.dwHighDateTime << 32) | (uint64_t)fd.ftLastWriteTime.dwLowDateTime;
    uint64_t us = ticks / 10ull;
    if (us < 11644473600000000ull) return P_FAILED;
    *mtime_us = us - 11644473600000000ull;
    return P_OK;
}

p_result p_claim_remove(const char *path, const char *unique, uint64_t min_us, uint64_t max_us) {
    im_text temp_t = {0};
    im_add(&temp_t, path), im_add(&temp_t, "."), im_add(&temp_t, unique), im_add(&temp_t, ".rm.part");
    wchar_t *from = im_wide(path);
    wchar_t *to = temp_t.failed ? NULL : im_wide(temp_t.data);
    im_text_free(&temp_t);
    if (!from || !to) {
        im_free(from), im_free(to);
        return P_FAILED;
    }
    DWORD err = 0;
    bool moved = false;
    uint64_t wall_start = p_now();
    for (p_wait wait = {0};;) {
        /* Refuse before the first MoveFileExW and before every retry if wall-clock time left [min_us, max_us)
           (e.g. machine sleep across UTC midnight, lease expiry, or backward clock step across midnight). */
        if (min_us || max_us) {
            uint64_t now = p_now();
            if ((min_us && now < min_us) || (max_us && now >= max_us)) {
                im_free(from), im_free(to);
                return P_EXPIRED;
            }
        }
        if (MoveFileExW(from, to, MOVEFILE_WRITE_THROUGH)) {
            moved = true;
            break;
        }
        err = GetLastError();
        if (!passing_win(&wait, err)) break;
        uint64_t wall_now = p_now();
        if (wall_now > wall_start && wall_now - wall_start >= 2000000ull) break;
    }
    im_free(from);
    if (!moved) {
        im_free(to);
        if (err == ERROR_FILE_NOT_FOUND || err == ERROR_PATH_NOT_FOUND) return P_MISSING;
        return P_FAILED;
    }
    bool deleted = false;
    for (p_wait wait = {0};;) {
        if (DeleteFileW(to)) {
            deleted = true;
            break;
        }
        err = GetLastError();
        if (!passing_win(&wait, err)) break;
    }
    im_free(to);
    if (!deleted && err != ERROR_FILE_NOT_FOUND && err != ERROR_PATH_NOT_FOUND) return P_FAILED;
    return settle_win(path) ? P_OK : P_FAILED;
}

p_result p_move_excl(const char *from, const char *to) {
    wchar_t *wf = im_wide(from);
    wchar_t *wt = im_wide(to);
    if (!wf || !wt) {
        im_free(wf), im_free(wt);
        return P_FAILED;
    }
    DWORD err = 0;
    bool moved = false;
    for (p_wait wait = {0};;) {
        if (MoveFileExW(wf, wt, MOVEFILE_WRITE_THROUGH)) {
            moved = true;
            break;
        }
        err = GetLastError();
        if (!passing_win(&wait, err)) break;
    }
    im_free(wf), im_free(wt);
    if (!moved) {
        if (err == ERROR_FILE_NOT_FOUND || err == ERROR_PATH_NOT_FOUND) return P_MISSING;
        if (err == ERROR_ALREADY_EXISTS || err == ERROR_FILE_EXISTS) return P_EXISTS;
        return P_FAILED;
    }
#ifdef HELIO_TEST_HOOKS
    if (plat_fail_write_flush) return P_UNFLUSHED;
#endif
    return settle_win(to) ? P_OK : P_UNFLUSHED;
}

static bool sync_dir_win(const char *path, bool allow_unc_enosys) {
#ifdef HELIO_TEST_HOOKS
    if (plat_fail_flush) return false;
#endif
    bool is_wsl = is_wsl_unc(path);
    wchar_t *wide = im_wide(path);
    if (!wide) return false;
    HANDLE dir = CreateFileW(wide, GENERIC_WRITE, FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE, NULL, OPEN_EXISTING, FILE_FLAG_BACKUP_SEMANTICS, NULL);
    im_free(wide);
    if (dir == INVALID_HANDLE_VALUE) return false;
    bool ok = FlushFileBuffers(dir) != 0;
    DWORD err = ok ? 0 : GetLastError();
    CloseHandle(dir);
    return ok || (allow_unc_enosys && is_wsl && (err == ERROR_INVALID_FUNCTION || err == ERROR_NOT_SUPPORTED));
}

p_result p_sync(const char *path) {
#ifdef HELIO_TEST_HOOKS
    if (plat_fail_flush || plat_fail_sync) return P_FAILED;
#endif
    wchar_t *wide = im_wide(path);
    if (!wide) return P_FAILED;
    HANDLE file = CreateFileW(wide, GENERIC_WRITE, FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE, NULL, OPEN_EXISTING, 0, NULL);
    DWORD open_err = file == INVALID_HANDLE_VALUE ? GetLastError() : 0;
    im_free(wide);
    if (file == INVALID_HANDLE_VALUE) {
        if (open_err == ERROR_FILE_NOT_FOUND || open_err == ERROR_PATH_NOT_FOUND) return P_MISSING;
        return P_FAILED;
    }
    bool ok = FlushFileBuffers(file) != 0;
    CloseHandle(file);
    return ok && settle_win(path) ? P_OK : P_FAILED;
}

p_result p_folder(const char *path) {
    p_result r = from(im_make_folder(path));
    if (r != P_OK) return r;
    wchar_t *wide = im_wide(path);
    if (!wide) return P_FAILED;
    DWORD attrs = GetFileAttributesW(wide);
    im_free(wide);
    if (attrs == INVALID_FILE_ATTRIBUTES || !(attrs & FILE_ATTRIBUTE_DIRECTORY) || (attrs & FILE_ATTRIBUTE_REPARSE_POINT))
        return P_FAILED;
    /* Flush parent and new directories strictly on local NTFS and non-WSL UNC shares; on WSL 9p shares
       (\\wsl.localhost\ and \\wsl$\), settle_win_ex and sync_dir_win allow ENOSYS on directory handles only. */
    return settle_win_ex(path, true) && sync_dir_win(path, true) ? P_OK : P_FAILED;
}

p_result p_real_dir(const char *path) {
    wchar_t *wide = wide_alloc(path);
    if (!wide) return P_FAILED;
    DWORD attrs = GetFileAttributesW(wide);
    DWORD err = attrs == INVALID_FILE_ATTRIBUTES ? GetLastError() : 0;
    im_free(wide);
    if (attrs == INVALID_FILE_ATTRIBUTES) return err == ERROR_FILE_NOT_FOUND || err == ERROR_PATH_NOT_FOUND ? P_MISSING : P_FAILED;
    return (attrs & FILE_ATTRIBUTE_DIRECTORY) && !(attrs & FILE_ATTRIBUTE_REPARSE_POINT) ? P_OK : P_FAILED;
}

p_result p_cwd(char **path_out) {
    *path_out = NULL;
    DWORD need = GetCurrentDirectoryW(0, NULL);
    if (!need) return P_FAILED;
    wchar_t *wide = p_alloc((size_t)need * sizeof *wide);
    if (!wide) return P_FAILED;
    DWORD got = GetCurrentDirectoryW(need, wide);
    if (!got || got >= need) {
        p_free(wide);
        return P_FAILED;
    }
    *path_out = utf8_alloc(wide);
    p_free(wide);
    return *path_out ? P_OK : P_FAILED;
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
    LARGE_INTEGER count;
    QueryPerformanceCounter(&count);
    void *here = im_alloc(16); /* the heap's address differs between programs */
    uint64_t mixed = (uint64_t)count.QuadPart * 0x9E3779B97F4A7C15ull ^ (uintptr_t)here >> 4;
    im_free(here);
    return mixed;
}

uint64_t p_ms(void) { return ms_now(); }
void p_sleep(unsigned ms) { Sleep(ms); }

p_result p_list_files(const char *path, bool (*each)(void *user, const char *name, uint64_t mtime_us, uint64_t size), void *user) {
    im_text pattern = {0};
    im_add(&pattern, path), im_add(&pattern, "\\*");
    if (pattern.failed) {
        oom_seen = true;
        im_text_free(&pattern);
        return P_FAILED;
    }
    wchar_t *wide = wide_alloc(pattern.data);
    im_text_free(&pattern);
    if (!wide) return P_FAILED;
    WIN32_FIND_DATAW found;
    HANDLE search = INVALID_HANDLE_VALUE;
    DWORD err = 0;
    p_wait wait = {.once = call_held()};
    for (;;) {
        search = FindFirstFileW(wide, &found);
        if (search != INVALID_HANDLE_VALUE) break;
        err = GetLastError();
        if (!passing_win(&wait, err)) break;
    }
    im_free(wide);
    if (search == INVALID_HANDLE_VALUE) {
        if (err == ERROR_FILE_NOT_FOUND || err == ERROR_PATH_NOT_FOUND) return P_MISSING;
        if (held_refusal(err)) return holds_held++, P_HELD;
        return P_FAILED;
    }
#ifdef HELIO_TEST_HOOKS
    plat_list_calls++;
    if (plat_fail_list_after && plat_list_calls == plat_fail_list_after) {
        FindClose(search);
        return P_FAILED;
    }
#endif
    p_result result = P_OK;
    bool more = true;
    while (more) {
        const wchar_t *n = found.cFileName;
        if (!(n[0] == L'.' && (!n[1] || (n[1] == L'.' && !n[2])))) {
            char *name = utf8_alloc(n);
            if (!name) {
                result = P_FAILED;
                break;
            }
            uint64_t ticks = ((uint64_t)found.ftLastWriteTime.dwHighDateTime << 32) | (uint64_t)found.ftLastWriteTime.dwLowDateTime;
            uint64_t us = ticks / 10ull;
            uint64_t mtime_us = us >= 11644473600000000ull ? us - 11644473600000000ull : 0;
#ifdef HELIO_TEST_HOOKS
            plat_list_entries++;
            if (plat_now_override && plat_list_step) plat_now_override += plat_list_step;
#endif
            bool keep = each(user, name, mtime_us, (uint64_t)found.nFileSizeHigh << 32 | found.nFileSizeLow);
            im_free(name);
            if (!keep) break;
        }
        for (;;) {
            if (FindNextFileW(search, &found)) break;
            DWORD nerr = GetLastError();
            if (nerr == ERROR_NO_MORE_FILES) {
                more = false;
                break;
            }
            if (passing_win(&wait, nerr)) continue;
            if (held_refusal(nerr)) {
                holds_held++;
                result = P_HELD;
            } else {
                result = P_FAILED;
            }
            more = false;
            break;
        }
        if (!more) break;
    }
    FindClose(search);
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

p_result p_list(const char *path, bool (*each)(void *user, const char *name), void *user) {
    im_text pattern = {0};
    im_add(&pattern, path), im_add(&pattern, "\\*");
    if (pattern.failed) {
        oom_seen = true;
        im_text_free(&pattern);
        return P_FAILED;
    }
    wchar_t *wide = wide_alloc(pattern.data);
    im_text_free(&pattern);
    if (!wide) return P_FAILED;
    WIN32_FIND_DATAW found;
    HANDLE search = INVALID_HANDLE_VALUE;
    DWORD err = 0;
    p_wait wait = {.once = call_held()};
    for (;;) {
        search = FindFirstFileW(wide, &found);
        if (search != INVALID_HANDLE_VALUE) break;
        err = GetLastError();
        if (!passing_win(&wait, err)) break;
    }
    im_free(wide);
    if (search == INVALID_HANDLE_VALUE) {
        if (err == ERROR_FILE_NOT_FOUND || err == ERROR_PATH_NOT_FOUND) return P_MISSING;
        if (held_refusal(err)) return holds_held++, P_HELD;
        return P_FAILED;
    }
#ifdef HELIO_TEST_HOOKS
    plat_list_calls++;
    if (plat_fail_list_after && plat_list_calls == plat_fail_list_after) {
        FindClose(search);
        return P_FAILED;
    }
#endif
    p_result result = P_OK;
    bool more = true;
    while (more) {
        const wchar_t *n = found.cFileName;
        if (!(n[0] == L'.' && (!n[1] || (n[1] == L'.' && !n[2])))) {
            char *name = utf8_alloc(n);
            if (!name) {
                result = P_FAILED;
                break;
            }
#ifdef HELIO_TEST_HOOKS
            plat_list_entries++;
            if (plat_now_override && plat_list_step) plat_now_override += plat_list_step;
#endif
            more = each(user, name);
            im_free(name);
            if (!more) break;
        }
        for (;;) {
            if (FindNextFileW(search, &found)) break;
            DWORD nerr = GetLastError();
            if (nerr == ERROR_NO_MORE_FILES) {
                more = false;
                break;
            }
            if (passing_win(&wait, nerr)) continue;
            if (held_refusal(nerr)) {
                holds_held++;
                result = P_HELD;
            } else {
                result = P_FAILED;
            }
            more = false;
            break;
        }
        if (!more) break;
    }
    FindClose(search);
    return result;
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
    wchar_t *wide = wide_alloc(name);
    if (!wide) return P_FAILED;
    DWORD need = GetEnvironmentVariableW(wide, NULL, 0);
    if (!need) {
        DWORD err = GetLastError();
        im_free(wide);
        return err == ERROR_ENVVAR_NOT_FOUND ? P_MISSING : P_FAILED;
    }
    wchar_t *text = p_alloc((size_t)need * sizeof *text);
    if (!text) {
        im_free(wide);
        return P_FAILED;
    }
    p_result r = P_FAILED;
    if (GetEnvironmentVariableW(wide, text, need) < need) {
        *value_out = utf8_alloc(text);
        if (*value_out) r = P_OK;
    }
    p_free(text);
    im_free(wide);
    return r;
}

char *p_env(const char *name) {
    char *value = NULL;
    return p_env_checked(name, &value) == P_OK ? value : NULL;
}

bool p_error(const char *text) {
    HANDLE out = GetStdHandle(STD_ERROR_HANDLE);
    DWORD done;
    return out && out != INVALID_HANDLE_VALUE && WriteFile(out, text, (DWORD)im_length(text), &done, NULL);
}

/* A folder held by handles on each folder of its path from the root. Each is opened as itself (never through a
   reparse point) and without FILE_SHARE_DELETE, so on NTFS none can be renamed or removed while held, and each
   is refused when it is a reparse point. Names inside are then reached through that unchangeable path; a file is
   opened as itself too and refused when it is a reparse point. Over \\wsl.localhost a Linux symlink is a reparse
   point Windows cannot traverse, so it is refused the same way. */
struct p_dir {
    char *path;
    HANDLE *held;
    int count;
    int cap;
};

static bool p_dir_add_handle(p_dir *dir, HANDLE h) {
    if (dir->count == dir->cap) {
        int next = dir->cap ? dir->cap * 2 : 8;
        HANDLE *grown = p_alloc((size_t)next * sizeof(*grown));
        if (!grown) return false;
        for (int i = 0; i < dir->count; i++) grown[i] = dir->held[i];
        p_free(dir->held);
        dir->held = grown;
        dir->cap = next;
    }
    dir->held[dir->count++] = h;
    return true;
}

/* Holds an ancestor directory (or ancestor junction) without FILE_SHARE_DELETE so it cannot be renamed, deleted,
   or retargeted while child reads resolve through its path. */
static p_result hold_ancestor(const char *path, HANDLE *out) {
    wchar_t *wide = wide_alloc(path);
    if (!wide) return P_FAILED;
    HANDLE h = INVALID_HANDLE_VALUE;
    DWORD err = 0;
    p_wait wait = {.once = call_held()};
    for (;;) {
        h = CreateFileW(wide, FILE_READ_ATTRIBUTES, FILE_SHARE_READ | FILE_SHARE_WRITE, NULL, OPEN_EXISTING,
                        FILE_FLAG_BACKUP_SEMANTICS | FILE_FLAG_OPEN_REPARSE_POINT, NULL);
        if (h != INVALID_HANDLE_VALUE) break;
        err = GetLastError();
        if (err == ERROR_FILE_NOT_FOUND || err == ERROR_PATH_NOT_FOUND) break;
        if (!passing_win(&wait, err)) break;
    }
    if (h == INVALID_HANDLE_VALUE) {
        im_free(wide);
        if (err == ERROR_FILE_NOT_FOUND || err == ERROR_PATH_NOT_FOUND) return P_MISSING;
        if (held_refusal(err)) return holds_held++, P_HELD;
        return P_FAILED;
    }
    DWORD attrs = INVALID_FILE_ATTRIBUTES;
    DWORD aerr = 0;
    for (;;) {
        attrs = GetFileAttributesW(wide);
        if (attrs != INVALID_FILE_ATTRIBUTES) break;
        aerr = GetLastError();
        if (!passing_win(&wait, aerr)) break;
    }
    im_free(wide);
    if (attrs == INVALID_FILE_ATTRIBUTES) {
        CloseHandle(h);
        if (held_refusal(aerr)) return holds_held++, P_HELD;
        return P_FAILED;
    }
    if (!(attrs & FILE_ATTRIBUTE_DIRECTORY) || (attrs & FILE_ATTRIBUTE_REPARSE_POINT)) {
        CloseHandle(h);
        return P_FAILED;
    }
    *out = h;
    return P_OK;
}

static p_result hold_folder(const char *path, HANDLE *out) {
    wchar_t *wide = wide_alloc(path);
    if (!wide) return P_FAILED;
    HANDLE h = INVALID_HANDLE_VALUE;
    DWORD err = 0;
    p_wait wait = {.once = call_held()};
    unsigned long refused = 0;
    DWORD refusal = 0; /* the last error that refused the hold, kept when the folder then goes missing */
    for (;;) {
        h = CreateFileW(wide, FILE_LIST_DIRECTORY | FILE_READ_ATTRIBUTES, FILE_SHARE_READ | FILE_SHARE_WRITE, NULL, OPEN_EXISTING,
                        FILE_FLAG_BACKUP_SEMANTICS | FILE_FLAG_OPEN_REPARSE_POINT, NULL);
        if (h != INVALID_HANDLE_VALUE) break;
        err = GetLastError();
        if (err == ERROR_FILE_NOT_FOUND || err == ERROR_PATH_NOT_FOUND) break;
        refused++, refusal = err;
        if (!passing_win(&wait, err)) break;
    }
#ifdef HELIO_TEST_HOOKS
    if (refused) note_hold(refusal, refused, &wait, h == INVALID_HANDLE_VALUE); /* refused, then held, gone or given up */
#endif
    (void)refused, (void)refusal;
    if (h == INVALID_HANDLE_VALUE) {
        im_free(wide);
        if (err == ERROR_FILE_NOT_FOUND || err == ERROR_PATH_NOT_FOUND) return P_MISSING;
        if (held_refusal(err)) return holds_held++, P_HELD; /* the wait ran out on another program's hold */
        return P_FAILED;
    }
    DWORD attrs = INVALID_FILE_ATTRIBUTES;
    DWORD aerr = 0;
    for (;;) {
        attrs = GetFileAttributesW(wide); /* the held folder: its name cannot change while h is open */
        if (attrs != INVALID_FILE_ATTRIBUTES) break;
        aerr = GetLastError();
        if (!passing_win(&wait, aerr)) break;
    }
    im_free(wide);
    if (attrs == INVALID_FILE_ATTRIBUTES) {
#ifdef HELIO_TEST_HOOKS
        note_hold(aerr, refused + 1, &wait, true);
#endif
        CloseHandle(h);
        if (held_refusal(aerr)) return holds_held++, P_HELD;
        return P_FAILED;
    }
    if (!(attrs & FILE_ATTRIBUTE_DIRECTORY) || (attrs & FILE_ATTRIBUTE_REPARSE_POINT)) {
#ifdef HELIO_TEST_HOOKS
        note_hold(0x10000u | (attrs & 0xffffu), refused + 1, &wait, true);
#endif
        CloseHandle(h);
        return P_FAILED;
    }
    *out = h;
    return P_OK;
}

void p_dir_close(p_dir *dir) {
    if (!dir) return;
    for (int i = dir->count; i-- > 0;) CloseHandle(dir->held[i]);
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
        HANDLE h = INVALID_HANDLE_VALUE;
        r = hold_folder(path.data, &h);
        if (r == P_OK && !p_dir_add_handle(dir, h)) {
            CloseHandle(h);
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
            wchar_t *wchk = wide_alloc(norm.data);
            if (!wchk) {
                nr = P_FAILED;
                break;
            }
            DWORD attrs = GetFileAttributesW(wchk);
            im_free(wchk);
            if (attrs == INVALID_FILE_ATTRIBUTES || (attrs & FILE_ATTRIBUTE_REPARSE_POINT)) {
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
    /* Hold every ancestor component above the final folder without FILE_SHARE_DELETE so no ancestor junction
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
        HANDLE h = INVALID_HANDLE_VALUE;
        if (*after) {
            /* Ancestor component: hold without FILE_SHARE_DELETE (allow ancestor junctions, just pin them). */
            r = hold_ancestor(prefix.data, &h);
        } else {
            /* Final target folder: hold AND refuse reparse points / junctions. */
            r = hold_folder(prefix.data, &h);
        }
        if (r == P_OK && !p_dir_add_handle(dir, h)) {
            CloseHandle(h);
            r = P_FAILED;
        }
        p = after;
    }
    /* Handle opening a bare drive/share root itself. */
    if (r == P_OK && dir->count == 0) {
        HANDLE h = INVALID_HANDLE_VALUE;
        r = hold_folder(prefix.data, &h);
        if (r == P_OK && !p_dir_add_handle(dir, h)) {
            CloseHandle(h);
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
    HANDLE h = INVALID_HANDLE_VALUE;
    p_result r = hold_folder(child_path, &h);
    if (r != P_OK) {
        im_free(child_path);
        p_dir_close(dir);
        return r;
    }
    if (!p_dir_add_handle(dir, h)) {
        CloseHandle(h);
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
    wchar_t *wide = wide_alloc(child_path);
    im_free(child_path);
    if (!wide) return P_FAILED;
    DWORD attrs = INVALID_FILE_ATTRIBUTES;
    DWORD err = 0;
    p_wait wait = {.once = call_held()};
    for (;;) {
        attrs = GetFileAttributesW(wide);
        if (attrs != INVALID_FILE_ATTRIBUTES) break;
        err = GetLastError();
        if (!passing_win(&wait, err)) break;
    }
    im_free(wide);
    if (attrs == INVALID_FILE_ATTRIBUTES) {
        if (err == ERROR_FILE_NOT_FOUND || err == ERROR_PATH_NOT_FOUND) return *out = P_ENTRY_MISSING, P_OK;
        if (held_refusal(err)) return holds_held++, P_HELD;
        return P_FAILED;
    }
    if (attrs & FILE_ATTRIBUTE_REPARSE_POINT) *out = P_ENTRY_LINK;
    else if (attrs & FILE_ATTRIBUTE_DIRECTORY) *out = P_ENTRY_DIR;
    else *out = P_ENTRY_FILE;
    return P_OK;
}

/* Opens a file inside a held folder as itself, without FILE_SHARE_DELETE so its name stays put while it is checked,
   and refuses a reparse point or a folder in its place. */
static p_result open_inside(const char *path, DWORD access, HANDLE *out, p_wait *wait) {
    wchar_t *wide = wide_alloc(path);
    if (!wide) return P_FAILED;
    HANDLE h = INVALID_HANDLE_VALUE;
    DWORD err = 0;
    for (;;) {
        h = CreateFileW(wide, access, FILE_SHARE_READ | FILE_SHARE_WRITE, NULL, OPEN_EXISTING, FILE_FLAG_OPEN_REPARSE_POINT, NULL);
        if (h != INVALID_HANDLE_VALUE) break;
        err = GetLastError();
        if (!passing_win(wait, err)) break;
    }
    if (h == INVALID_HANDLE_VALUE) {
        im_free(wide);
        if (err == ERROR_FILE_NOT_FOUND || err == ERROR_PATH_NOT_FOUND) return P_MISSING;
        if (held_refusal(err)) return holds_held++, P_HELD;
        return P_FAILED;
    }
    DWORD attrs = INVALID_FILE_ATTRIBUTES;
    DWORD aerr = 0;
    for (;;) {
        attrs = GetFileAttributesW(wide);
        if (attrs != INVALID_FILE_ATTRIBUTES) break;
        aerr = GetLastError();
        if (!passing_win(wait, aerr)) break;
    }
    im_free(wide);
    if (attrs == INVALID_FILE_ATTRIBUTES) {
        CloseHandle(h);
        if (held_refusal(aerr)) return holds_held++, P_HELD;
        return P_FAILED;
    }
    if (attrs & (FILE_ATTRIBUTE_DIRECTORY | FILE_ATTRIBUTE_REPARSE_POINT)) {
        CloseHandle(h);
        return P_FAILED;
    }
    *out = h;
    return P_OK;
}

static p_result dir_read_win(p_dir *dir, const char *name, size_t most, bool head_only, char **data, size_t *length) {
    char *path = inside(dir, name);
    if (!path) return P_FAILED;
    HANDLE h;
    p_wait wait = {0}; /* one wait from the open to the end of the read, as the SDK's im_read */
    p_result r = open_inside(path, GENERIC_READ, &h, &wait);
    if (r != P_OK) {
#ifdef HELIO_TEST_HOOKS
        log_read_name_win(path, 0);
#endif
        im_free(path);
        return r;
    }
    r = read_handle_ex(h, &wait, most, head_only, data, length);
    CloseHandle(h);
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

static void win_dispose_and_close(HANDLE h, const wchar_t *wtemp) {
    CloseHandle(h);
    if (wtemp) DeleteFileW(wtemp);
}

p_result p_dir_write_checked(p_dir *dir, const char *name, const char *data, size_t length,
                             bool replace, const char *unique, p_verify_fn verify, void *user) {
    if (!dir || !name || !unique || !*unique) return P_FAILED;
    char *target_path = inside(dir, name);
    if (!target_path) return P_FAILED;
    im_text temp_t = {0};
    im_add(&temp_t, target_path), im_add(&temp_t, "."), im_add(&temp_t, unique), im_add(&temp_t, ".part");
    wchar_t *wpath = wide_alloc(target_path);
    wchar_t *wtemp = temp_t.failed ? NULL : wide_alloc(temp_t.data);
    im_text_free(&temp_t);
    if (!wpath || !wtemp) {
        im_free(wpath), im_free(wtemp), im_free(target_path);
        return P_FAILED;
    }
    HANDLE h = CreateFileW(wtemp, GENERIC_WRITE | DELETE, FILE_SHARE_READ, NULL, CREATE_NEW, FILE_ATTRIBUTE_NORMAL, NULL);
    if (h == INVALID_HANDLE_VALUE) {
        DWORD err = GetLastError();
        im_free(wpath), im_free(wtemp), im_free(target_path);
        if (err == ERROR_PATH_NOT_FOUND || err == ERROR_FILE_NOT_FOUND) return P_MISSING;
        if (held_refusal(err)) return holds_held++, P_HELD;
        return P_FAILED;
    }
    size_t done = 0;
    bool good = true;
    while (good && done < length) {
        DWORD chunk = (length - done) > 0x40000000u ? 0x40000000u : (DWORD)(length - done);
        DWORD wrote = 0;
        if (!WriteFile(h, data + done, chunk, &wrote, NULL) || wrote == 0) good = false;
        else done += (size_t)wrote;
    }
#ifdef HELIO_TEST_HOOKS
    if (plat_fail_sync) good = false;
#endif
    if (good && !FlushFileBuffers(h)) good = false;
    if (!good) {
        win_dispose_and_close(h, wtemp);
        im_free(wpath), im_free(wtemp), im_free(target_path);
        return P_FAILED;
    }
    /* Keep h open with FILE_SHARE_READ (no write/delete share) across verify(user) so no process
       can modify or substitute wtemp before we publish it. */
    if (verify && !verify(user)) {
        win_dispose_and_close(h, wtemp);
        im_free(wpath), im_free(wtemp), im_free(target_path);
        return P_EXISTS;
    }
    CloseHandle(h);
    DWORD move_flags = replace ? (MOVEFILE_REPLACE_EXISTING | MOVEFILE_WRITE_THROUGH) : MOVEFILE_WRITE_THROUGH;
    p_result res = P_FAILED;
    for (p_wait wait = {.once = call_held()};;) {
        if (MoveFileExW(wtemp, wpath, move_flags)) {
            res = P_OK;
            break;
        }
        DWORD merr = GetLastError();
        if (!replace && (merr == ERROR_ALREADY_EXISTS || merr == ERROR_FILE_EXISTS ||
                         GetFileAttributesW(wpath) != INVALID_FILE_ATTRIBUTES)) {
            res = P_EXISTS;
            break;
        }
        if (merr == ERROR_PATH_NOT_FOUND || merr == ERROR_FILE_NOT_FOUND) {
            res = P_MISSING;
            break;
        }
        if (!passing_win(&wait, merr)) {
            res = held_refusal(merr) ? (holds_held++, P_HELD) : P_FAILED;
            break;
        }
    }
    if (res != P_OK) {
        DeleteFileW(wtemp);
        im_free(wpath), im_free(wtemp), im_free(target_path);
        return res;
    }
    im_free(wpath), im_free(wtemp);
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
   converting / to \, rejecting .. past the drive/UNC root). Uses only Tier 0 Win32 APIs. */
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
        DWORD attrs = GetFileAttributesW(buf);
        if (attrs != INVALID_FILE_ATTRIBUTES && (attrs & FILE_ATTRIBUTE_REPARSE_POINT)) {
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
    HANDLE h;
    p_wait wait = {0};
    p_result r = open_inside(path, GENERIC_WRITE, &h, &wait);
    if (r == P_OK) {
        bool ok = FlushFileBuffers(h) != 0;
        CloseHandle(h);
        r = ok && settle_win(path) ? P_OK : P_FAILED;
    }
    im_free(path);
    return r;
}

/* Makes a folder inside a held one and flushes it through its own handle, opened as itself and without
   FILE_SHARE_DELETE, so a junction put in its place after it was made is refused, never flushed through. */
p_result p_dir_folder(p_dir *dir, const char *name) {
    char *path = inside(dir, name);
    if (!path) return P_FAILED;
    p_result r = from(im_make_folder(path));
#ifdef HELIO_TEST_HOOKS
    if (r == P_OK && plat_pause) plat_pause("after-make-folder");
#endif
    wchar_t *wide = r == P_OK ? im_wide(path) : NULL;
    if (r == P_OK && !wide) r = P_FAILED;
    HANDLE h = INVALID_HANDLE_VALUE;
    DWORD err = 0;
    p_wait wait = {.once = call_held()};
    unsigned long refused = 0;
    while (r == P_OK) {
        h = CreateFileW(wide, GENERIC_WRITE | FILE_LIST_DIRECTORY | FILE_READ_ATTRIBUTES, FILE_SHARE_READ | FILE_SHARE_WRITE, NULL,
                        OPEN_EXISTING, FILE_FLAG_BACKUP_SEMANTICS | FILE_FLAG_OPEN_REPARSE_POINT, NULL);
        if (h != INVALID_HANDLE_VALUE) break;
        err = GetLastError();
        refused++;
        if (!passing_win(&wait, err)) r = held_refusal(err) ? (holds_held++, P_HELD) : P_FAILED;
    }
#ifdef HELIO_TEST_HOOKS
    if (refused) note_hold(err, refused, &wait, r != P_OK); /* the new folder is held as itself, so its refusals are a hold's */
#endif
    (void)refused;
    if (r == P_OK) {
        DWORD attrs = GetFileAttributesW(wide); /* the folder h holds: its name cannot change while h is open */
        if (attrs == INVALID_FILE_ATTRIBUTES || !(attrs & FILE_ATTRIBUTE_DIRECTORY) || (attrs & FILE_ATTRIBUTE_REPARSE_POINT)) r = P_FAILED;
    }
#ifdef HELIO_TEST_HOOKS
    if (r == P_OK && plat_fail_flush) r = P_FAILED;
#endif
    if (r == P_OK && !FlushFileBuffers(h)) {
        DWORD ferr = GetLastError();
        /* WORKAROUND: as in settle_win_ex, the 9p redirector has no flush for a folder handle. */
        if (!(is_wsl_unc(path) && (ferr == ERROR_INVALID_FUNCTION || ferr == ERROR_NOT_SUPPORTED))) r = P_FAILED;
    }
    if (h != INVALID_HANDLE_VALUE) CloseHandle(h);
    im_free(wide);
    if (r == P_OK && !settle_win(path)) r = P_FAILED; /* the parent: held, so its name cannot change */
    im_free(path);
    return r;
}

p_result p_dir_list(p_dir *dir, bool (*each)(void *user, const char *name), void *user) { return p_list(dir->path, each, user); }
p_result p_dir_list_times(p_dir *dir, bool (*each)(void *user, const char *name, uint64_t mtime_us), void *user) { return p_list_times(dir->path, each, user); }

const char *p_host(void) { return "windows"; }

p_result p_beside_program(const char *name, char **path_out) {
    *path_out = NULL;
    size_t room = 512, extra = im_length(name) + 1;
    for (;;) {
        wchar_t *wide = p_alloc((room + extra) * sizeof *wide);
        if (!wide) return P_FAILED;
        DWORD got = GetModuleFileNameW(NULL, wide, (DWORD)room);
        if (!got || (got == room && room >= 32768)) return p_free(wide), P_FAILED;
        if (got == room) { /* cut short */
            p_free(wide), room *= 2;
            continue;
        }
        while (got && wide[got - 1] != L'\\' && wide[got - 1] != L'/') got--;
        for (size_t i = 0; i < extra; i++) wide[got + i] = (wchar_t)(unsigned char)name[i]; /* a name of ours, in ASCII */
        *path_out = utf8_alloc(wide);
        p_free(wide);
        return *path_out ? P_OK : P_FAILED;
    }
}
