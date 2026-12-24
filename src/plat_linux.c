#define _GNU_SOURCE
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/file.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>
#include "plat.h"

static bool oom_seen;
#ifdef HELIO_TEST_HOOKS
uint64_t plat_list_step;
size_t plat_list_calls;
size_t plat_list_entries;
size_t plat_fail_list_after;
size_t plat_fail_alloc_after;
bool plat_fail_alloc_fired;
bool plat_alloc_in_reply;
bool plat_fail_alloc_in_reply;
static size_t plat_alloc_count;
static bool plat_alloc_armed;
#endif

static p_result why(void) {
    if (errno == ENOMEM) oom_seen = true;
    return errno == ENOENT ? P_MISSING : errno == EEXIST ? P_EXISTS : P_FAILED;
}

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
    void *p = calloc(1, bytes ? bytes : 1);
    if (!p) oom_seen = true;
    return p;
}
void p_free(void *memory) { free(memory); }

static p_result all_ex(int file, size_t most, bool head_only, char **data, size_t *length) {
    char *buffer = malloc(most + 2);
    size_t have = 0;
    if (!buffer) { oom_seen = true; return P_FAILED; }
    for (;;) {
        size_t want = head_only ? (most - have) : (most + 1 - have);
        if (head_only && want == 0) break;
        ssize_t got = read(file, buffer + have, want);
        if (got < 0 && errno == EINTR) continue;
        if (got < 0 || (!head_only && (have += (size_t)got) > most)) {
            free(buffer);
            return got < 0 ? P_FAILED : P_TOO_LARGE;
        }
        if (head_only) have += (size_t)got;
        if (!got) break;
    }
    buffer[have] = 0;
    *data = buffer, *length = have;
    return P_OK;
}

static p_result all(int file, size_t most, char **data, size_t *length) { return all_ex(file, most, false, data, length); }

static bool quiet; /* p_quiet: nothing is waited for */

static bool passing_linux(int attempt, int err) {
    if (quiet || attempt >= 8 || (err != EACCES && err != EBUSY && err != EPERM && err != ESTALE && err != EIO)) return false;
    struct timespec ts = {0, (long)(1000000u << attempt)};
    nanosleep(&ts, NULL);
    return true;
}

#ifdef HELIO_TEST_HOOKS
size_t plat_read_calls = 0;
const char *plat_read_log_path = NULL;
unsigned plat_read_delay_ms = 0; /* each read takes this much longer, as over a slow share */
static void log_line(const char *first, const char *path, const char *last) {
    if (!plat_read_log_path) return;
    int fd = open(plat_read_log_path, O_WRONLY | O_CREAT | O_APPEND | O_CLOEXEC, 0600);
    if (fd >= 0) {
        dprintf(fd, "%s\t%s%s\n", first, path, last);
        close(fd);
    }
}
static void log_read_name(const char *path, size_t bytes) {
    plat_read_calls++;
    if (plat_read_delay_ms) p_sleep(plat_read_delay_ms);
    char first[32];
    snprintf(first, sizeof first, "%zu", bytes);
    log_line(first, path, "");
}
const char *plat_fail_list_of = NULL; /* the listing number plat_fail_list_nth of the folder whose path ends so fails */
size_t plat_fail_list_nth = 0;
/* Counts one listing, writes "-", a tab and the folder with "/" behind it into the read log, and says whether it fails. */
static bool listing_fails(int fd) {
    static size_t of_folder;
    char at[64], path[4096];
    snprintf(at, sizeof at, "/proc/self/fd/%d", fd);
    ssize_t n = readlink(at, path, sizeof path - 1);
    if (n < 0) n = 0;
    path[n] = 0;
    log_line("-", path, "/");
    size_t end = plat_fail_list_of ? strlen(plat_fail_list_of) : 0;
    if (end && (size_t)n >= end && !strcmp(path + n - end, plat_fail_list_of) && ++of_folder == plat_fail_list_nth) return true;
    return ++plat_list_calls == plat_fail_list_after;
}
const char *plat_missing_file = NULL; /* a file whose path ends so is gone when it is opened: a session that has just moved on */
static bool gone_now(const char *path) {
    size_t n = strlen(path), end = plat_missing_file ? strlen(plat_missing_file) : 0;
    if (!end || n < end) return false;
    for (size_t i = 0; i < end; i++)
        if (path[n - end + i] != plat_missing_file[i]) return false;
    return true;
}
#endif

static p_result read_at_ex(int dir, const char *path, size_t most, bool head_only, char **data, size_t *length) {
    struct stat info;
#ifdef HELIO_TEST_HOOKS
    if (gone_now(path)) return log_read_name(path, 0), P_MISSING;
#endif
    for (int attempt = 0;; attempt++) {
        int file = openat(dir, path, O_RDONLY | O_CLOEXEC | O_NOFOLLOW | O_NONBLOCK); /* never a pipe, a link or a device */
        if (file < 0) {
            if (passing_linux(attempt, errno)) continue;
#ifdef HELIO_TEST_HOOKS
            log_read_name(path, 0);
#endif
            return why();
        }
        p_result result = fstat(file, &info) || !S_ISREG(info.st_mode) ? P_FAILED : all_ex(file, most, head_only, data, length);
        int err = errno;
        close(file);
        if (result == P_FAILED && passing_linux(attempt, err)) continue;
        if (result == P_FAILED && err == ENOMEM) oom_seen = true;
#ifdef HELIO_TEST_HOOKS
        log_read_name(path, result == P_OK ? *length : 0);
#endif
        return result;
    }
}

static p_result read_at(int dir, const char *path, size_t most, char **data, size_t *length) { return read_at_ex(dir, path, most, false, data, length); }

p_result p_read(const char *path, size_t most, char **data, size_t *length) { return read_at_ex(AT_FDCWD, path, most, false, data, length); }

void p_read_many(const char *folder, const char *const *names, size_t count, size_t most, void (*each)(void *user, size_t index, const char *data, size_t length), void *user) {
    for (size_t i = 0; i < count; i++) {
        char path[4096], *data = NULL;
        size_t length = 0;
        int n = snprintf(path, sizeof path, "%s/%s", folder, names[i]);
        if (n > 0 && (size_t)n < sizeof path && p_read(path, most, &data, &length) == P_OK) each(user, i, data, length);
        p_free(data);
    }
}

p_result p_read_head(const char *path, size_t most, char **data, size_t *length) { return read_at_ex(AT_FDCWD, path, most, true, data, length); }

p_result p_input(size_t most, char **data, size_t *length) { return all(0, most, data, length); }

/* The name is on the disk too, not only the bytes. */
#ifdef HELIO_TEST_HOOKS
bool plat_fail_flush = false;
const char *plat_fail_env = NULL;
bool plat_fail_write_flush = false;
bool plat_fail_sync = false;
uint64_t plat_now_override = 0;
uint64_t plat_now_step = 0; /* when set, each reading of the clock moves it on by this much, for a test that crosses midnight */
void (*plat_pause)(const char *stage) = NULL; /* called between steps of a platform call, for a test to act */
unsigned long plat_last_hold_error = 0; /* the errno of the last refused folder hold, for a test to report */
unsigned long plat_last_hold_tries = 0; /* 1 when refused: Linux has no sharing modes, so a hold is never retried */
unsigned long plat_last_hold_ms = 0;    /* always 0, for the same reason */
/* Kept across calls (p_dir_open never clears them): holds refused and given up, which on Linux are the same, and the
   last one given up. */
unsigned long plat_holds_refused = 0, plat_holds_given_up = 0;
unsigned long plat_given_up_error = 0, plat_given_up_tries = 0, plat_given_up_ms = 0;

static void note_refused_hold(int err) {
    plat_last_hold_error = (unsigned long)err, plat_last_hold_tries = 1, plat_last_hold_ms = 0;
    plat_holds_refused++, plat_holds_given_up++;
    plat_given_up_error = (unsigned long)err, plat_given_up_tries = 1, plat_given_up_ms = 0;
}
#endif
/* Flushes the folder that holds path: the held folder itself when dir is one, else path's parent. */
static bool settle_at(int dir, const char *path) {
#ifdef HELIO_TEST_HOOKS
    if (plat_fail_flush) return false;
#endif
    if (dir != AT_FDCWD) return !fsync(dir);
    char folder[4096];
    const char *slash = strrchr(path, '/');
    if (slash == path) {
        folder[0] = '/', folder[1] = 0;
    } else {
        size_t n = slash ? (size_t)(slash - path) : 0;
        if (n >= sizeof folder) return false;
        memcpy(folder, n ? path : ".", n ? n : 1);
        folder[n ? n : 1] = 0;
    }
    int file = open(folder, O_RDONLY | O_DIRECTORY | O_CLOEXEC);
    if (file < 0) return false;
    bool good = !fsync(file);
    close(file);
    return good;
}

static p_result write_at(int dir, const char *path, const char *data, size_t length, bool replace, const char *unique) {
    char temp[4096];
    if ((size_t)snprintf(temp, sizeof temp, "%s.%s.part", path, unique) >= sizeof temp) return P_FAILED;
    int file = openat(dir, temp, O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC | O_NOFOLLOW, 0600);
    if (file < 0) return errno == ENOENT ? P_MISSING : P_FAILED; /* a taken temporary name says nothing about path */
    size_t done = 0;
    bool good = true;
    while (good && done < length) {
        ssize_t wrote = write(file, data + done, length - done);
        if (wrote < 0 && errno == EINTR) continue;
        good = wrote > 0;
        if (good) done += (size_t)wrote;
    }
#ifdef HELIO_TEST_HOOKS
    if (plat_fail_sync) good = false;
#endif
    good = good && !fsync(file);
#ifdef HELIO_TEST_HOOKS
    if (good && plat_now_override) {
        struct timespec ts[2] = {
            {(time_t)(plat_now_override / 1000000ull), (long)((plat_now_override % 1000000ull) * 1000ull)},
            {(time_t)(plat_now_override / 1000000ull), (long)((plat_now_override % 1000000ull) * 1000ull)},
        };
        (void)futimens(file, ts);
    }
#endif
    good = !close(file) && good;
    p_result result = P_FAILED;
    if (good && replace) result = renameat(dir, temp, dir, path) ? why() : P_OK;
    else if (good) result = linkat(dir, temp, dir, path, 0) ? why() : P_OK; /* fails when the name is taken, on D: too */
    if (!(good && replace && result == P_OK)) unlinkat(dir, temp, 0);
#ifdef HELIO_TEST_HOOKS
    if (result == P_OK && plat_fail_write_flush) return P_UNFLUSHED;
#endif
    if (result == P_OK && !settle_at(dir, path)) result = P_UNFLUSHED;
    return result;
}

p_result p_write(const char *path, const char *data, size_t length, bool replace, const char *unique) {
    return write_at(AT_FDCWD, path, data, length, replace, unique);
}

p_result p_claim(const char *path, const char *data, size_t length, const char *unique) { return p_write(path, data, length, false, unique); }

p_result p_create_excl(const char *path, const char *data, size_t length) {
    const int dir = AT_FDCWD;
#ifdef HELIO_TEST_HOOKS
    if (plat_fail_sync) return P_FAILED;
#endif
    if (length > 0) {
        static unsigned long long excl_seq = 0;
        char temp[4096];
        const char *slash = strrchr(path, '/');
        size_t dirlen = slash ? (size_t)(slash - path + 1) : 0;
        unsigned long long tick = (unsigned long long)p_tick();
        unsigned long pid = (unsigned long)getpid();
        unsigned long long seq = ++excl_seq;
        if ((size_t)snprintf(temp, sizeof temp, "%.*s.ex%lu-%llu-%llu.part", (int)dirlen, path, pid, tick, seq) >= sizeof temp) return P_FAILED;
        int tf = open(temp, O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC, 0600);
        if (tf < 0) return errno == ENOENT ? P_MISSING : P_FAILED;
        size_t done = 0;
        bool good = true;
        while (good && done < length) {
            ssize_t wrote = write(tf, data + done, length - done);
            if (wrote < 0 && errno == EINTR) continue;
            good = wrote > 0;
            if (good) done += (size_t)wrote;
        }
        good = good && !fsync(tf);
        good = !close(tf) && good;
        if (!good) {
            unlink(temp);
            return P_FAILED;
        }
        /* Atomically publish the complete flushed file without replacing an existing destination. */
        p_result lr = link(temp, path) ? why() : P_OK;
        unlink(temp);
        if (lr != P_OK) return lr;
#ifdef HELIO_TEST_HOOKS
        if (plat_fail_write_flush) return P_UNFLUSHED;
#endif
        return settle_at(dir, path) ? P_OK : P_UNFLUSHED;
    }
    int file = open(path, O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC, 0600);
    if (file < 0) return why();
    bool good = !fsync(file);
    good = !close(file) && good;
    if (!good) {
        unlink(path);
        return P_FAILED;
    }
#ifdef HELIO_TEST_HOOKS
    if (plat_fail_write_flush) return P_UNFLUSHED;
#endif
    return settle_at(dir, path) ? P_OK : P_UNFLUSHED;
}

p_result p_file_mtime(const char *path, uint64_t *mtime_us) {
    struct stat st;
    if (lstat(path, &st) < 0) return why();
    if (st.st_mtim.tv_sec < 0) return P_FAILED;
    *mtime_us = (uint64_t)st.st_mtim.tv_sec * 1000000ull + (uint64_t)st.st_mtim.tv_nsec / 1000ull;
    return P_OK;
}

p_result p_claim_remove(const char *path, const char *unique, uint64_t min_us, uint64_t max_us) {
    const int dir = AT_FDCWD;
    char temp[4096];
    if ((size_t)snprintf(temp, sizeof temp, "%s.%s.rm.part", path, unique) >= sizeof temp) return P_FAILED;
    for (int attempt = 0;; attempt++) {
        if (min_us || max_us) {
            uint64_t now = p_now();
            if ((min_us && now < min_us) || (max_us && now >= max_us)) return P_EXPIRED;
        }
        if (!rename(path, temp)) break;
        if (!passing_linux(attempt, errno)) return why();
    }
    for (int attempt = 0;; attempt++) {
        if (!unlink(temp)) break;
        if (!passing_linux(attempt, errno)) return errno == ENOENT ? (settle_at(dir, path) ? P_OK : P_FAILED) : P_FAILED;
    }
    return settle_at(dir, path) ? P_OK : P_FAILED;
}

p_result p_move_excl(const char *from, const char *to) {
    p_result lr = P_FAILED;
    for (int attempt = 0;; attempt++) {
        if (!link(from, to)) {
            lr = P_OK;
            break;
        }
        if (!passing_linux(attempt, errno)) {
            lr = why();
            break;
        }
    }
    if (lr != P_OK) return lr;
    bool unlinked = false;
    for (int attempt = 0;; attempt++) {
        if (!unlink(from) || errno == ENOENT) {
            unlinked = true;
            break;
        }
        if (!passing_linux(attempt, errno)) break;
    }
#ifdef HELIO_TEST_HOOKS
    if (plat_fail_write_flush) return P_UNFLUSHED;
#endif
    bool settled = settle_at(AT_FDCWD, to);
    return (unlinked && settled) ? P_OK : P_UNFLUSHED;
}

static p_result remove_at(int dir, const char *path) {
    for (int attempt = 0;; attempt++) {
        if (!unlinkat(dir, path, 0)) break;
        if (!passing_linux(attempt, errno)) return why();
    }
    return settle_at(dir, path) ? P_OK : P_FAILED;
}

p_result p_remove(const char *path) { return remove_at(AT_FDCWD, path); }

static p_result sync_at(int dir, const char *path) {
#ifdef HELIO_TEST_HOOKS
    if (plat_fail_flush || plat_fail_sync) return P_FAILED;
#endif
    int file = -1;
    for (int attempt = 0;; attempt++) {
        file = openat(dir, path, O_RDONLY | O_CLOEXEC | O_NOFOLLOW | O_NONBLOCK); /* never waits on a pipe put in its place */
        if (file >= 0 || !passing_linux(attempt, errno)) break;
    }
    if (file < 0) return why();
    struct stat info;
    bool good = !fstat(file, &info) && S_ISREG(info.st_mode) && !fsync(file);
    close(file);
    return good && settle_at(dir, path) ? P_OK : P_FAILED;
}

p_result p_sync(const char *path) { return sync_at(AT_FDCWD, path); }

static bool sync_dir(int dir, const char *path) {
#ifdef HELIO_TEST_HOOKS
    if (plat_fail_flush) return false;
#endif
    int file = openat(dir, path, O_RDONLY | O_DIRECTORY | O_CLOEXEC | O_NOFOLLOW);
    if (file < 0) return false;
    bool good = !fsync(file);
    close(file);
    return good;
}

static p_result folder_at(int dir, const char *path) {
    struct stat info;
    if (!mkdirat(dir, path, 0700)) return settle_at(dir, path) && sync_dir(dir, path) ? P_OK : P_FAILED;
    if (errno == EEXIST && !fstatat(dir, path, &info, AT_SYMLINK_NOFOLLOW) && S_ISDIR(info.st_mode))
        return settle_at(dir, path) && sync_dir(dir, path) ? P_OK : P_FAILED;
    return errno == EEXIST ? P_FAILED : why();
}

p_result p_folder(const char *path) { return folder_at(AT_FDCWD, path); }

p_result p_real_dir(const char *path) {
    struct stat info;
    if (lstat(path, &info)) return why();
    return S_ISDIR(info.st_mode) ? P_OK : P_FAILED;
}

p_result p_cwd(char **path_out) {
    *path_out = NULL;
    char *buf = getcwd(NULL, 0);
    if (!buf) return why();
    *path_out = buf;
    return P_OK;
}

static p_result list_at(int dir, const char *path, bool (*each)(void *user, const char *name), void *user) {
    int fd = openat(dir, path, O_RDONLY | O_DIRECTORY | O_CLOEXEC | O_NOFOLLOW);
    if (fd < 0) return why();
    DIR *folder = fdopendir(fd);
    if (!folder) {
        int saved = errno;
        close(fd);
        errno = saved;
        return why();
    }
#ifdef HELIO_TEST_HOOKS
    if (listing_fails(fd)) {
        closedir(folder);
        return P_FAILED;
    }
#endif
    errno = 0;
    for (struct dirent *entry; (entry = readdir(folder)); errno = 0) {
        if (!strcmp(entry->d_name, ".") || !strcmp(entry->d_name, "..")) continue;
#ifdef HELIO_TEST_HOOKS
        plat_list_entries++;
        if (plat_now_override && plat_list_step) plat_now_override += plat_list_step;
#endif
        if (!each(user, entry->d_name)) break;
    }
    p_result result = errno ? why() : P_OK;
    closedir(folder);
    return result;
}

p_result p_list(const char *path, bool (*each)(void *user, const char *name), void *user) { return list_at(AT_FDCWD, path, each, user); }

static p_result list_files_at(int dir, const char *path, bool (*each)(void *user, const char *name, uint64_t mtime_us, uint64_t size), void *user) {
    int fd = openat(dir, path, O_RDONLY | O_DIRECTORY | O_CLOEXEC | O_NOFOLLOW);
    if (fd < 0) return why();
    DIR *folder = fdopendir(fd);
    if (!folder) {
        int saved = errno;
        close(fd);
        errno = saved;
        return why();
    }
#ifdef HELIO_TEST_HOOKS
    if (listing_fails(fd)) {
        closedir(folder);
        return P_FAILED;
    }
#endif
    int dfd = dirfd(folder);
    errno = 0;
    for (struct dirent *entry; (entry = readdir(folder)); errno = 0) {
        if (!strcmp(entry->d_name, ".") || !strcmp(entry->d_name, "..")) continue;
        struct stat st;
        if (fstatat(dfd, entry->d_name, &st, AT_SYMLINK_NOFOLLOW) < 0) {
            if (errno == ENOENT) { errno = 0; continue; }
            p_result err = why();
            closedir(folder);
            return err;
        }
        uint64_t mtime_us = st.st_mtim.tv_sec >= 0 ? (uint64_t)st.st_mtim.tv_sec * 1000000ull + (uint64_t)st.st_mtim.tv_nsec / 1000ull : 0;
#ifdef HELIO_TEST_HOOKS
        plat_list_entries++;
        if (plat_now_override && plat_list_step) plat_now_override += plat_list_step;
#endif
        if (!each(user, entry->d_name, mtime_us, (uint64_t)st.st_size)) break;
    }
    p_result result = errno ? why() : P_OK;
    closedir(folder);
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

static p_result list_times_at(int dir, const char *path, bool (*each)(void *user, const char *name, uint64_t mtime_us), void *user) {
    return list_files_at(dir, path, without_size, &(times_only){each, user});
}

p_result p_list_times(const char *path, bool (*each)(void *user, const char *name, uint64_t mtime_us), void *user) {
    return list_times_at(AT_FDCWD, path, each, user);
}

p_result p_list_files(const char *path, bool (*each)(void *user, const char *name, uint64_t mtime_us, uint64_t size), void *user) {
    return list_files_at(AT_FDCWD, path, each, user);
}

static bool oom_before;
void p_quiet(bool on) {
    if (on) oom_before = oom_seen;
    else oom_seen = oom_before;
    quiet = on;
}

bool p_remote(const char *path) { return (void)path, false; }

bool p_inside(const char *outer, const char *inner) {
    char *o = realpath(outer, NULL), *i = realpath(inner, NULL);
    bool in = true;
    if (o && i) {
        size_t n = strlen(o);
        in = !strncmp(o, i, n) && (!i[n] || i[n] == '/' || (n && o[n - 1] == '/'));
    }
    free(o), free(i);
    return in;
}

#ifdef HELIO_TEST_HOOKS
bool plat_die_in_put;
#endif

bool p_put(const char *path, const char *temp, const char *data, size_t length) {
    int file = open(temp, O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC | O_NOFOLLOW, 0600);
    if (file < 0) return false;
    size_t done = 0;
    for (ssize_t wrote; done < length; done += (size_t)wrote) {
        wrote = write(file, data + done, length - done);
        if (wrote < 0 && errno == EINTR) wrote = 0;
        else if (wrote <= 0) break;
    }
    bool good = !close(file) && done == length;
#ifdef HELIO_TEST_HOOKS
    if (plat_die_in_put) _exit(9);
#endif
    good = good && !rename(temp, path);
    if (!good) unlink(temp);
    return good;
}

/* A folder held by its descriptor. Each folder of rel is opened from the one before with O_NOFOLLOW, so
   a symlink anywhere below root is refused, and every name inside is then reached through the held
   descriptor, never through a path that could be swapped meanwhile. */
struct p_dir {
    int fd;
};

#ifdef HELIO_TEST_HOOKS
static unsigned long test_holds_held = 0;
unsigned long p_holds_held(void) { return test_holds_held; }
void p_test_note_hold(void) { test_holds_held++; }
#else
unsigned long p_holds_held(void) { return 0; } /* no sharing modes: a Linux folder is never held against an open */
#endif
void p_holds_call(void) {}

p_result p_dir_open(const char *root, const char *rel, p_dir **out) {
    *out = NULL;
#ifdef HELIO_TEST_HOOKS
    plat_last_hold_error = 0, plat_last_hold_tries = 0, plat_last_hold_ms = 0;
#endif
    int at = open(root, O_RDONLY | O_DIRECTORY | O_CLOEXEC);
    if (at < 0) {
#ifdef HELIO_TEST_HOOKS
        if (errno != ENOENT) note_refused_hold(errno); /* the root refused is a refused hold too */
#endif
        return why();
    }
    char part[256];
    for (const char *p = rel; *p;) {
        size_t n = 0;
        while (p[n] && p[n] != '/') n++;
        if (!n || n >= sizeof part || (n == 1 && p[0] == '.') || (n == 2 && p[0] == '.' && p[1] == '.')) {
            close(at);
            return P_FAILED;
        }
        memcpy(part, p, n), part[n] = 0;
        int next = openat(at, part, O_RDONLY | O_DIRECTORY | O_CLOEXEC | O_NOFOLLOW);
        int err = errno;
        close(at);
        if (next < 0) {
#ifdef HELIO_TEST_HOOKS
            if (err != ENOENT) note_refused_hold(err);
#endif
            errno = err;
            return why(); /* ELOOP or ENOTDIR: a link or not a folder */
        }
        at = next;
        p += n;
        if (*p == '/') p++;
    }
    p_dir *dir = p_alloc(sizeof *dir);
    if (!dir) {
        close(at);
        return P_FAILED;
    }
    dir->fd = at;
    *out = dir;
    return P_OK;
}

void p_dir_close(p_dir *dir) {
    if (!dir) return;
    close(dir->fd);
    p_free(dir);
}

static bool plain_name(const char *name) { return *name && !strchr(name, '/') && strcmp(name, ".") && strcmp(name, ".."); }

p_result p_dir_open_root(const char *folder, p_dir **out) {
    *out = NULL;
    if (!folder || !*folder) return P_FAILED;
    size_t n = strlen(folder);
    while (n > 1) {
        if (folder[n - 1] == '/') {
            n--;
        } else if (n >= 2 && folder[n - 2] == '/' && folder[n - 1] == '.') {
            n -= 2;
            if (n == 0) {
                n = 1;
                break;
            }
        } else {
            break;
        }
    }
    char *trimmed = p_alloc(n + 1);
    if (!trimmed) return P_FAILED;
    memcpy(trimmed, folder, n);
    trimmed[n] = '\0';
    bool is_abs = (trimmed[0] == '/');
    char *p = trimmed;
    while (*p == '/') p++;
    /* Open base with O_PATH when components follow so search-only (0111) ancestors work; open final directly with O_RDONLY. */
    int base_flags = (*p ? O_PATH : O_RDONLY) | O_DIRECTORY | O_CLOEXEC;
    int cur = open(is_abs ? "/" : ".", base_flags);
    if (cur < 0) {
        int err = errno;
        p_free(trimmed);
        errno = err;
        return why();
    }
    bool have_readable = !*p;
    while (*p) {
        char *slash = strchr(p, '/');
        if (slash) *slash = '\0';
        char *rest = slash ? slash + 1 : NULL;
        while (rest && *rest == '/') rest++;
        bool is_last = !rest || !*rest;
        if (*p && strcmp(p, ".") != 0) {
            int flags = (is_last ? O_RDONLY : O_PATH) | O_DIRECTORY | O_CLOEXEC | O_NOFOLLOW;
            int next = openat(cur, p, flags);
            if (next < 0) {
                int err = errno;
                close(cur);
                p_free(trimmed);
                errno = err;
                return why();
            }
            close(cur);
            cur = next;
            if (is_last) have_readable = true;
        }
        if (is_last) break;
        p = rest;
    }
    p_free(trimmed);
    if (!have_readable) {
        int rd = openat(cur, ".", O_RDONLY | O_DIRECTORY | O_CLOEXEC);
        if (rd < 0) {
            int err = errno;
            close(cur);
            errno = err;
            return why();
        }
        close(cur);
        cur = rd;
    }
    p_dir *dir = p_alloc(sizeof *dir);
    if (!dir) {
        close(cur);
        return P_FAILED;
    }
    dir->fd = cur;
    *out = dir;
    return P_OK;
}

p_result p_dir_open_child(p_dir *parent, const char *name, p_dir **out) {
    *out = NULL;
    if (!parent || !name || !plain_name(name)) return P_FAILED;
    int fd = openat(parent->fd, name, O_RDONLY | O_DIRECTORY | O_CLOEXEC | O_NOFOLLOW);
    if (fd < 0) return why();
    p_dir *dir = p_alloc(sizeof *dir);
    if (!dir) {
        close(fd);
        return P_FAILED;
    }
    dir->fd = fd;
    *out = dir;
    return P_OK;
}

p_result p_dir_entry_kind(p_dir *dir, const char *name, p_entry_kind *out) {
    *out = P_ENTRY_MISSING;
    if (!dir || !name || !plain_name(name)) return P_FAILED;
    struct stat st;
    if (fstatat(dir->fd, name, &st, AT_SYMLINK_NOFOLLOW) < 0) {
        if (errno == ENOENT) return *out = P_ENTRY_MISSING, P_OK;
        return why();
    }
    if (S_ISLNK(st.st_mode)) *out = P_ENTRY_LINK;
    else if (S_ISDIR(st.st_mode)) *out = P_ENTRY_DIR;
    else if (S_ISREG(st.st_mode)) *out = P_ENTRY_FILE;
    else *out = P_ENTRY_OTHER;
    return P_OK;
}

p_result p_dir_read(p_dir *dir, const char *name, size_t most, char **data, size_t *length) {
    return plain_name(name) ? read_at(dir->fd, name, most, data, length) : P_FAILED;
}
p_result p_dir_read_head(p_dir *dir, const char *name, size_t most, char **data, size_t *length) {
    return plain_name(name) ? read_at_ex(dir->fd, name, most, true, data, length) : P_FAILED;
}
p_result p_dir_write(p_dir *dir, const char *name, const char *data, size_t length, bool replace, const char *unique) {
    return plain_name(name) ? write_at(dir->fd, name, data, length, replace, unique) : P_FAILED;
}

static void safe_unlink_temp(int dir_fd, const char *temp, const struct stat *expected) {
    struct stat cur;
    if (fstatat(dir_fd, temp, &cur, AT_SYMLINK_NOFOLLOW) == 0 &&
        cur.st_dev == expected->st_dev && cur.st_ino == expected->st_ino) {
        unlinkat(dir_fd, temp, 0);
    }
}

p_result p_dir_write_checked(p_dir *dir, const char *name, const char *data, size_t length,
                             bool replace, const char *unique, p_verify_fn verify, void *user) {
    if (!dir || !name || !plain_name(name) || !unique || !*unique) return P_FAILED;
    char temp[4096];
    if ((size_t)snprintf(temp, sizeof temp, "%s.%s.part", name, unique) >= sizeof temp) return P_FAILED;
    int file = openat(dir->fd, temp, O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC | O_NOFOLLOW, 0600);
    if (file < 0) return errno == ENOENT ? P_MISSING : P_FAILED;
    struct stat st_tmp;
    bool have_st = (fstat(file, &st_tmp) == 0);
    size_t done = 0;
    bool good = have_st;
    while (good && done < length) {
        ssize_t wrote = write(file, data + done, length - done);
        if (wrote < 0 && errno == EINTR) continue;
        good = wrote > 0;
        if (good) done += (size_t)wrote;
    }
#ifdef HELIO_TEST_HOOKS
    if (plat_fail_sync) good = false;
#endif
    good = good && !fsync(file);
    good = !close(file) && good;
    if (!good) {
        if (have_st) safe_unlink_temp(dir->fd, temp, &st_tmp);
        return P_FAILED;
    }
    int locked = -1;
    do {
        locked = flock(dir->fd, LOCK_EX);
    } while (locked < 0 && errno == EINTR);
    if (verify && !verify(user)) {
        if (locked == 0) flock(dir->fd, LOCK_UN);
        safe_unlink_temp(dir->fd, temp, &st_tmp);
        return P_EXISTS;
    }
    struct stat st_now;
    if (fstatat(dir->fd, temp, &st_now, AT_SYMLINK_NOFOLLOW) != 0 ||
        st_now.st_dev != st_tmp.st_dev || st_now.st_ino != st_tmp.st_ino) {
        if (locked == 0) flock(dir->fd, LOCK_UN);
        return P_FAILED;
    }
    p_result result = P_FAILED;
    if (replace) result = renameat(dir->fd, temp, dir->fd, name) ? why() : P_OK;
    else result = linkat(dir->fd, temp, dir->fd, name, 0) ? why() : P_OK;
    if (locked == 0) flock(dir->fd, LOCK_UN);
    if (!replace || result != P_OK) safe_unlink_temp(dir->fd, temp, &st_tmp);
#ifdef HELIO_TEST_HOOKS
    if (result == P_OK && plat_fail_write_flush) return P_UNFLUSHED;
#endif
    if (result == P_OK && !settle_at(dir->fd, name)) result = P_UNFLUSHED;
    return result;
}

bool p_dir_same_child(p_dir *root, const char *rel_dir, p_dir *held) {
    if (!root || !held) return false;
    struct stat st_held;
    if (fstat(held->fd, &st_held) != 0) return false;
    if (!rel_dir || !*rel_dir) {
        struct stat st_root;
        return fstat(root->fd, &st_root) == 0 &&
               st_root.st_dev == st_held.st_dev && st_root.st_ino == st_held.st_ino;
    }
    int cur = dup(root->fd);
    if (cur < 0) return false;
    const char *p = rel_dir;
    while (*p) {
        while (*p == '/') p++;
        if (!*p) break;
        const char *slash = strchr(p, '/');
        size_t n = slash ? (size_t)(slash - p) : strlen(p);
        if (n == 0 || n >= 256) { close(cur); return false; }
        char seg[256];
        memcpy(seg, p, n);
        seg[n] = '\0';
        if (!plain_name(seg)) { close(cur); return false; }
        int next = openat(cur, seg, O_RDONLY | O_DIRECTORY | O_CLOEXEC | O_NOFOLLOW);
        close(cur);
        if (next < 0) return false;
        cur = next;
        p = slash ? slash + 1 : p + n;
    }
    struct stat st_cur;
    bool ok = (fstat(cur, &st_cur) == 0 &&
               st_cur.st_dev == st_held.st_dev && st_cur.st_ino == st_held.st_ino);
    close(cur);
    return ok;
}

static bool linux_prefix_has_symlink(const char *path) {
    size_t n = strlen(path);
    char *buf = p_alloc(n + 1);
    if (!buf) return true;
    memcpy(buf, path, n + 1);
    size_t i = (buf[0] == '/') ? 1 : 0;
    while (i < n) {
        while (i < n && buf[i] == '/') i++;
        if (i >= n) break;
        size_t start = i;
        while (i < n && buf[i] != '/') i++;
        size_t seg_len = i - start;
        if (seg_len == 2 && buf[start] == '.' && buf[start + 1] == '.') continue;
        char saved = buf[i];
        buf[i] = '\0';
        struct stat st;
        if (lstat(buf, &st) == 0 && S_ISLNK(st.st_mode)) {
            p_free(buf);
            return true;
        }
        buf[i] = saved;
    }
    p_free(buf);
    return false;
}

bool p_contained(const char *folder, const char *path) {
    if (!folder || !*folder || !path || !*path) return false;
    p_dir *root = NULL;
    if (p_dir_open_root(folder, &root) != P_OK) return false;
    p_dir_close(root);
    char *rf = realpath(folder, NULL);
    if (!rf) return false;

    size_t plen = strlen(path);
    while (plen > 1 && path[plen - 1] == '/') plen--;
    char *probe = p_alloc(plen + 1);
    if (!probe) { free(rf); return false; }
    memcpy(probe, path, plen);
    probe[plen] = '\0';

    /* Walk up to the deepest existing ancestor; reject any ".." in non-existent tail components
       and reject any symlink (including broken symlinks) at or above the deepest existing ancestor. */
    bool ok = false;
    for (;;) {
        struct stat st;
        if (lstat(probe, &st) == 0) {
            if (S_ISLNK(st.st_mode)) break;
            if (linux_prefix_has_symlink(probe)) break;
            char *ra = realpath(probe, NULL);
            if (ra) {
                size_t flen = strlen(rf);
                ok = (strcmp(ra, rf) == 0) ||
                     (strncmp(ra, rf, flen) == 0 && (rf[flen - 1] == '/' || ra[flen] == '/'));
                free(ra);
            }
            break;
        }
        if (errno != ENOENT && errno != ENOTDIR) break;
        char *slash = strrchr(probe, '/');
        const char *seg = slash ? slash + 1 : probe;
        if (strcmp(seg, "..") == 0) break;
        if (!slash) {
            /* Relative path with no remaining slash: deepest existing ancestor is ".". */
            probe[0] = '.';
            probe[1] = '\0';
        } else if (slash == probe) {
            probe[1] = '\0';
        } else {
            while (slash > probe && *slash == '/') slash--;
            slash[1] = '\0';
        }
    }
    p_free(probe);
    free(rf);
    return ok;
}
p_result p_dir_remove(p_dir *dir, const char *name) { return plain_name(name) ? remove_at(dir->fd, name) : P_FAILED; }
p_result p_dir_mtime(p_dir *dir, const char *name, uint64_t *mtime_us) {
    if (!plain_name(name)) return P_FAILED;
    struct stat st;
    if (fstatat(dir->fd, name, &st, AT_SYMLINK_NOFOLLOW) < 0) return why();
    if (st.st_mtim.tv_sec < 0) return P_FAILED;
    *mtime_us = (uint64_t)st.st_mtim.tv_sec * 1000000ull + (uint64_t)st.st_mtim.tv_nsec / 1000ull;
    return P_OK;
}
p_result p_dir_sync(p_dir *dir, const char *name) { return plain_name(name) ? sync_at(dir->fd, name) : P_FAILED; }
p_result p_dir_folder(p_dir *dir, const char *name) { return plain_name(name) ? folder_at(dir->fd, name) : P_FAILED; }
p_result p_dir_list(p_dir *dir, bool (*each)(void *user, const char *name), void *user) { return list_at(dir->fd, ".", each, user); }
p_result p_dir_list_times(p_dir *dir, bool (*each)(void *user, const char *name, uint64_t mtime_us), void *user) { return list_times_at(dir->fd, ".", each, user); }

uint64_t p_now(void) {
#ifdef HELIO_TEST_HOOKS
    if (plat_now_override) {
        uint64_t reading = plat_now_override;
        plat_now_override += plat_now_step;
        return reading;
    }
#endif
    struct timespec t;
    clock_gettime(CLOCK_REALTIME, &t);
    return (uint64_t)t.tv_sec * 1000000 + (uint64_t)t.tv_nsec / 1000;
}

uint64_t p_tick(void) {
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return ((uint64_t)t.tv_nsec ^ (uint64_t)getpid() << 32) * 0x9E3779B97F4A7C15ull;
}

uint64_t p_ms(void) {
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return (uint64_t)t.tv_sec * 1000 + (uint64_t)t.tv_nsec / 1000000;
}

void p_sleep(unsigned ms) {
    struct timespec left = {(time_t)(ms / 1000), (long)(ms % 1000) * 1000000};
    while (nanosleep(&left, &left) < 0 && errno == EINTR) {}
}

char *p_env(const char *name) {
    const char *value = getenv(name);
    if (!value) return NULL;
    size_t n = strlen(value);
    char *copy = p_alloc(n + 1);
    if (copy) memcpy(copy, value, n + 1);
    return copy;
}

p_result p_env_checked(const char *name, char **value_out) {
    *value_out = NULL;
#ifdef HELIO_TEST_HOOKS
    if (plat_fail_env && strcmp(name, plat_fail_env) == 0) return P_FAILED;
#endif
    const char *value = getenv(name);
    if (!value) return P_MISSING;
    size_t n = strlen(value);
    char *copy = p_alloc(n + 1);
    if (!copy) return P_FAILED;
    memcpy(copy, value, n + 1);
    *value_out = copy;
    return P_OK;
}

bool p_print(const char *text) { return fputs(text, stdout) >= 0 && !fflush(stdout); }
bool p_error(const char *text) { return fputs(text, stderr) >= 0; }
const char *p_host(void) { return "linux"; }
p_result p_beside_program(const char *name, char **path_out) { return (void)name, *path_out = NULL, P_MISSING; }
