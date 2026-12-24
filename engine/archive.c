#include "archive.h"
#include "place.h"

static const uint64_t ARCHIVE_AGE_US = 30ull * 86400ull * 1000000ull;
static const char ARCHIVE_SEEN[] = "seen\n";
#ifdef HELIO_TEST_HOOKS
size_t archive_batch_size = 2048;
bool archive_fail_batch_oom;
bool archive_fail_batch_oom_persist;
bool archive_fail_sync_oom;
bool archive_fail_daily_hold;
bool archive_fail_slot_remove;
bool archive_fail_pub_remove;
bool archive_fail_pub_list;
bool archive_fail_pub_read;
int archive_fail_slot_done;
bool archive_fail_slot_claim_unflushed;
bool archive_fail_unlink_ambiguous;
bool archive_fail_slot_beat;
size_t archive_fail_slot_beat_after;
size_t archive_emitted_cmps;
size_t archive_month_cache_cmps;
extern size_t plat_fail_alloc_after;
#endif

static void set_fail_kind(archive_fail_kind *out, archive_fail_kind k) {
    if (!out || k == ARCHIVE_FAIL_NONE) return;
    if (k != ARCHIVE_FAIL_HELD && p_oom()) k = ARCHIVE_FAIL_OOM;
    if (k == ARCHIVE_FAIL_HELD || *out == ARCHIVE_FAIL_NONE || (k == ARCHIVE_FAIL_OOM && *out != ARCHIVE_FAIL_HELD))
        *out = k;
}

static void set_fail_kind_cleanup(archive_fail_kind *out, archive_fail_kind k) {
    if (!out || k == ARCHIVE_FAIL_NONE) return;
    if (p_oom()) k = ARCHIVE_FAIL_OOM;
    if (*out != ARCHIVE_FAIL_HELD && *out != ARCHIVE_FAIL_OOM) *out = k;
}

bool archive_month(const char *id, char out[8]) {
    if (!id || !*id) return false;
    uint64_t us = 0;
    size_t digits = 0;
    for (const char *p = id; *p && *p != '-'; p++) {
        if (*p < '0' || *p > '9' || digits >= 20) return false;
        uint64_t d = (uint64_t)(*p - '0');
        if (us > (UINT64_MAX - d) / 10) return false;
        us = us * 10 + d;
        digits++;
    }
    if (digits < 1) return false;
    text stamp = {0};
    add_time(&stamp, us);
    if (stamp.failed || stamp.length < 7) {
        text_free(&stamp);
        return false;
    }
    memcpy(out, stamp.data, 7);
    out[7] = 0;
    text_free(&stamp);
    return true;
}

static bool valid_id(const char *id) {
    size_t n = len(id);
    if (n < 8 || n > 40) return false;
    for (size_t i = 0; i < n; i++)
        if (!((id[i] >= '0' && id[i] <= '9') || (id[i] >= 'a' && id[i] <= 'f') || (id[i] == '-' && i))) return false;
    return true;
}

/* The lane a seen mark names ("seen.<proj>+<lane>" then nothing, "+<hash>" or "~alert..."), and what follows it. */
static bool seen_mark_lane(const char *ev, char lane[72], const char **rest) {
    if (!starts(ev, "seen.")) return false;
    const char *p = ev + 5;
    size_t n = 0;
    bool project_done = false;
    for (; *p; p++) {
        char c = *p;
        if (c == '+' && !project_done) c = '/', project_done = true;
        else if (c == '+' || c == '~') break;
        if (n + 1 >= 72) return false;
        lane[n++] = c;
    }
    lane[n] = 0;
    *rest = p;
    return project_done;
}

/* True when the lane is one a message for project/all reaches: in its project, and not its sender. */
static bool all_reaches(const message *m, const char *lane) {
    size_t n = len(m->to);
    if (n <= 4 || same(m->from, lane)) return false;
    for (size_t i = 0; i < n - 3; i++) /* the project and its slash */
        if (lane[i] != m->to[i]) return false;
    return lane[n - 3] != 0;
}

expiry archive_expiry(const message *m, char *const *seen, size_t seen_count, const expiry_life *life, size_t life_count, uint64_t now) {
    uint64_t sent = message_time(m);
    if (is_job(m) || now < sent || now - sent < ARCHIVE_AGE_US) return EXPIRY_NOT_YET;
    size_t to_n = len(m->to);
    bool to_all = to_n > 4 && same(m->to + to_n - 4, "/all");
    const char *for_s = m->for_session ? m->for_session : "";
    bool any = false;
    for (size_t i = 0; i < seen_count; i++) {
        char lane[72];
        const char *rest = NULL;
        if (!seen_mark_lane(seen[i], lane, &rest) || *rest == '~') continue; /* an owner's alert is not the reader */
        if (to_all ? !all_reaches(m, lane) : !same(lane, m->to)) continue;
        if (*for_s) {
            text want = {0};
            bool match = store_seen_event_name(&want, (actor){.lane = lane, .session = for_s}) && same(want.data, seen[i]);
            text_free(&want);
            if (!match) continue;
        }
        any = true;
        if (!to_all || *for_s) return EXPIRY_READY;
    }
    if (!any) return EXPIRY_HELD;
    for (size_t k = 0; k < life_count; k++) {
        if (life[k].when < sent || !all_reaches(m, life[k].lane)) continue;
        bool read = false;
        for (size_t i = 0; i < seen_count && !read; i++) {
            char lane[72];
            const char *rest = NULL;
            read = seen_mark_lane(seen[i], lane, &rest) && *rest != '~' && same(lane, life[k].lane);
        }
        if (!read) return EXPIRY_HELD;
    }
    return EXPIRY_READY;
}

static void live_path(const char *folder, text *out, const char *id, const char *event) {
    add(out, folder), add(out, "/messages/"), add(out, id), add(out, "."), add(out, event);
}

/* The test pause for archive folder operations, set by archive_pauses; NULL in production. */
static void (*arch_pause_fn)(void *user, const char *stage);
static void *arch_pause_user;

void archive_pauses(void (*pause)(void *user, const char *stage), void *user) { arch_pause_fn = pause, arch_pause_user = user; }

static void arch_pause(const char *stage) {
    if (arch_pause_fn && stage) arch_pause_fn(arch_pause_user, stage);
}

/* A file under archive/<month>/ (or, with no month, under archive/), named inside its folder rather than by a
   full path: every operation holds the folder through p_dir_open, which refuses a symlink or junction in place of
   archive/ or the month folder, and acts on the name inside the held folder. */
typedef struct {
    const char *folder;
    const char *month;
    text name;
} arch_at;

static void arch_at_of(arch_at *a, const char *folder, const char *month, const char *id, const char *event) {
    a->folder = folder, a->month = month, a->name = (text){0};
    add(&a->name, id), add(&a->name, "."), add(&a->name, event);
}

static void arch_at_free(arch_at *a) { text_free(&a->name); }

/* Holds archive/ (month NULL) or archive/<month>/ under the store folder. */
static p_result arch_hold(const char *folder, const char *month, p_dir **out) {
    text rel = {0};
    add(&rel, "archive");
    if (month) add(&rel, "/"), add(&rel, month);
    p_result r = rel.failed ? P_FAILED : p_dir_open(folder, rel.data, out);
    text_free(&rel);
    return r;
}

static p_result arch_read_at(const arch_at *a, size_t most, char **data, size_t *length, const char *stage) {
    p_dir *d = NULL;
    p_result r = a->name.failed ? P_FAILED : arch_hold(a->folder, a->month, &d);
    if (r != P_OK) return r;
    arch_pause(stage);
    r = p_dir_read(d, a->name.data, most, data, length);
    p_dir_close(d);
    return r;
}

static p_result arch_read(const arch_at *a, size_t most, char **data, size_t *length) { return arch_read_at(a, most, data, length, NULL); }

static p_result arch_write(const arch_at *a, const char *data, size_t length, bool replace, const char *unique, const char *stage) {
    p_dir *d = NULL;
    p_result r = a->name.failed ? P_FAILED : arch_hold(a->folder, a->month, &d);
    if (r != P_OK) return r;
    arch_pause(stage);
    r = p_dir_write(d, a->name.data, data, length, replace, unique);
    p_dir_close(d);
    return r;
}

static p_result arch_sync(const arch_at *a) {
    p_dir *d = NULL;
    p_result r = a->name.failed ? P_FAILED : arch_hold(a->folder, a->month, &d);
    if (r != P_OK) return r;
    r = p_dir_sync(d, a->name.data);
    p_dir_close(d);
    return r;
}

/* Lists archive/ (month NULL) or archive/<month>/ through the held folder. */
static p_result arch_list(const char *folder, const char *month, bool (*each)(void *user, const char *name), void *user, const char *stage) {
    p_dir *d = NULL;
    p_result r = arch_hold(folder, month, &d);
    if (r != P_OK) return r;
    arch_pause(stage);
    r = p_dir_list(d, each, user);
    p_dir_close(d);
    return r;
}

static void link_suffix(text *out, unsigned n) {
    add(out, "link."), add_number(out, n, 4);
}

static bool parse_link_index(const char *ev, unsigned *out) {
    if (!starts(ev, "link.")) return false;
    const char *p = ev + 5;
    if (!*p) return false;
    unsigned v = 0;
    for (; *p; p++) {
        if (*p < '0' || *p > '9' || v > 100000) return false;
        v = v * 10 + (unsigned)(*p - '0');
    }
    *out = v;
    return true;
}

/* Holds archive/<month>/ once to learn whether it is there: S_OK (a real folder below a real archive/), S_NOTHING
   (either is absent) or S_DAMAGED (a symlink, a junction or not a folder). */
static p_result arch_dirs(const char *folder, const char *month) {
    p_dir *d = NULL;
    p_result r = arch_hold(folder, month, &d);
    p_dir_close(d);
    return r;
}
static s_result check_arch_dirs(const char *folder, const char *month) {
    p_result r = arch_dirs(folder, month);
    return r == P_OK ? S_OK : r == P_MISSING ? S_NOTHING : S_DAMAGED;
}

s_result archive_read_message(store *s, const char *id, message *out) {
    *out = (message){0};
    char month[8];
    if (!valid_id(id) || !archive_month(id, month)) return S_NOTHING;
    p_dir *d = NULL;
    p_result hr = arch_hold(s->folder, month, &d);
    if (hr == P_MISSING) return S_NOTHING;
    if (hr != P_OK) {
        s->why = hr == P_HELD ? FOLDER_HELD : "the archive folder is not a real directory";
        return S_DAMAGED;
    }
    text name = {0};
    add(&name, id), add(&name, ".post");
    char *data = NULL;
    size_t length = 0;
    arch_pause("arch-held");
    p_result r = name.failed ? P_FAILED : p_dir_read(d, name.data, MOST_FILE, &data, &length);
    text_free(&name);
    p_dir_close(d);
    if (r == P_MISSING) return S_NOTHING;
    if (r != P_OK) {
        s->why = "an archived message cannot be read";
        return S_DAMAGED;
    }
    s_result pr = store_parse_post(data, length, id, out, &s->why);
    if (pr == S_OK) out->archived = true;
    return pr;
}

s_result archive_has_terminal_job(const char *folder, const char *id, unsigned *links_out) {
    if (links_out) *links_out = 0;
    char month[8];
    if (!valid_id(id) || !archive_month(id, month)) return S_NOTHING;
    store tmp = {.folder = folder};
    message m = {0};
    s_result mr = archive_read_message(&tmp, id, &m);
    if (mr != S_OK) {
        message_free(&m);
        return mr;
    }
    if (!is_job(&m)) {
        message_free(&m);
        return S_DAMAGED;
    }
    job now = {.state = OPEN};
    bool ok = true;
    for (; now.links < MOST_LINKS; now.links++) {
        text ev = {0};
        arch_at at = {0};
        link_suffix(&ev, now.links);
        if (!ev.failed) arch_at_of(&at, folder, month, id, ev.data);
        char *data = NULL;
        size_t length = 0;
        p_result r = ev.failed || at.name.failed ? P_FAILED : arch_read(&at, MOST_FILE, &data, &length);
        text_free(&ev), arch_at_free(&at);
        if (r == P_MISSING) break;
        if (r != P_OK || len(data) != length) {
            if (r == P_OK) p_free(data);
            ok = false;
            break;
        }
        bool good = store_apply_step(&m, &now, data);
        p_free(data);
        if (!good) {
            ok = false;
            break;
        }
    }
    message_free(&m);
    if (!ok) return S_DAMAGED;
    if (now.state != DONE && now.state != REFUSED) return S_REFUSED;
    if (links_out) *links_out = now.links;
    return S_OK;
}

s_result archive_has_closed(const char *folder, const char *id, unsigned *links_out, bool *non_job) {
    if (links_out) *links_out = 0;
    if (non_job) *non_job = false;
    store tmp = {.folder = folder};
    message m = {0};
    s_result mr = archive_read_message(&tmp, id, &m);
    bool job = mr == S_OK && is_job(&m);
    message_free(&m);
    if (mr != S_OK) return mr;
    if (job) return archive_has_terminal_job(folder, id, links_out);
    if (non_job) *non_job = true;
    return S_OK;
}

bool archive_is_clean_remnant(const char *folder, const char *id, const char *event, const char *data, size_t length) {
    unsigned arch_links = 0;
    bool non_job = false;
    if (archive_has_closed(folder, id, &arch_links, &non_job) != S_OK) return false;
    if (starts(event, "seen.")) return store_valid_seen_event(event) && length == len(ARCHIVE_SEEN) && same(data, ARCHIVE_SEEN);
    if (non_job) return false; /* a step or landed mark is never part of a message that is not a job */
    if (starts(event, "landed.")) {
        if (!store_valid_landed_event(event) || !store_valid_landed_payload(data, length, event + 7)) return false;
        char month[8];
        if (!archive_month(id, month)) return false;
        arch_at dst = {0};
        arch_at_of(&dst, folder, month, id, event);
        char *adata = NULL;
        size_t alen = 0;
        p_result r = dst.name.failed ? P_FAILED : arch_read(&dst, MOST_FILE, &adata, &alen);
        arch_at_free(&dst);
        bool equal = r == P_OK && alen == length;
        for (size_t i = 0; equal && i < length; i++) equal = adata[i] == data[i];
        p_free(adata);
        return equal;
    }
    unsigned idx = 0;
    if (!parse_link_index(event, &idx)) return false;
    if (idx >= arch_links) return true; /* late step from a writer that raced post removal */
    char month[8];
    if (!archive_month(id, month)) return false;
    arch_at dst = {0};
    arch_at_of(&dst, folder, month, id, event);
    char *adata = NULL;
    size_t alen = 0;
    p_result r = dst.name.failed ? P_FAILED : arch_read(&dst, MOST_FILE, &adata, &alen);
    arch_at_free(&dst);
    bool equal = r == P_OK && alen == length;
    for (size_t i = 0; equal && i < length; i++) equal = adata[i] == data[i];
    p_free(adata);
    return equal;
}

static p_result arch_sync_copy(const arch_at *dst) {
#ifdef HELIO_TEST_HOOKS
    if (archive_fail_sync_oom) {
        archive_fail_sync_oom = false;
        p_clear_oom();
        plat_fail_alloc_after = 1;
        p_result r = arch_sync(dst);
        plat_fail_alloc_after = 0;
        return r;
    }
#endif
    return arch_sync(dst);
}

static s_result copy_durable_ex(const char *src, const arch_at *dst, const char **why, bool *created,
                                archive_fail_kind *kind_out,
                                void (*pause)(void *user, const char *stage), void *pause_user, const char *after_read_stage,
                                const char *write_stage) {
    if (created) *created = false;
    char *data = NULL;
    size_t length = 0;
    p_result r = p_read(src, MOST_FILE, &data, &length);
    if (r == P_MISSING) {
        char *there = NULL;
        size_t tlen = 0;
        p_result dr = arch_read(dst, MOST_FILE, &there, &tlen);
        p_free(there);
        if (dr == P_OK) {
            if (arch_sync_copy(dst) == P_OK) return S_NOTHING;
            *why = p_oom() ? "out of memory" : "an archive copy cannot be flushed";
            set_fail_kind(kind_out, p_oom() ? ARCHIVE_FAIL_OOM : ARCHIVE_FAIL_WRITE);
            return S_DAMAGED;
        }
        *why = "a live file vanished before its archive copy was present";
        set_fail_kind(kind_out, p_oom() ? ARCHIVE_FAIL_OOM : dr == P_MISSING ? ARCHIVE_FAIL_DAMAGED : ARCHIVE_FAIL_READ);
        return S_DAMAGED;
    }
    if (r != P_OK) {
        *why = "a live file cannot be read";
        set_fail_kind(kind_out, p_oom() ? ARCHIVE_FAIL_OOM : ARCHIVE_FAIL_READ);
        return S_DAMAGED;
    }
    if (pause && after_read_stage) pause(pause_user, after_read_stage);
    text unique = {0};
    add_number(&unique, p_tick(), 0);
    bool ufail = unique.failed;
    p_result w = ufail ? P_FAILED : arch_write(dst, data, length, false, unique.data, write_stage);
    text_free(&unique);
    if (w == P_OK) {
        p_free(data);
        if (arch_sync_copy(dst) != P_OK) {
            *why = p_oom() ? "out of memory" : "an archive copy cannot be flushed";
            set_fail_kind(kind_out, p_oom() ? ARCHIVE_FAIL_OOM : ARCHIVE_FAIL_WRITE);
            return S_DAMAGED;
        }
        if (created) *created = true;
        return S_OK;
    }
    if (w == P_EXISTS) {
        char *there = NULL;
        size_t tlen = 0;
        arch_pause("arch-exists");
        p_result dr = arch_read(dst, MOST_FILE, &there, &tlen);
        if (dr != P_OK) { /* unread is not different: the copy may be whole */
            p_free(there), p_free(data);
            *why = "an archive copy cannot be read";
            set_fail_kind(kind_out, p_oom() ? ARCHIVE_FAIL_OOM : ARCHIVE_FAIL_READ);
            return S_DAMAGED;
        }
        bool equal = tlen == length;
        for (size_t i = 0; equal && i < length; i++) equal = there[i] == data[i];
        p_free(there);
        p_free(data);
        if (!equal) {
            *why = "archive copy differs from live file";
            set_fail_kind(kind_out, ARCHIVE_FAIL_DAMAGED);
            return S_DAMAGED;
        }
        if (arch_sync_copy(dst) != P_OK) {
            *why = p_oom() ? "out of memory" : "an archive copy cannot be flushed";
            set_fail_kind(kind_out, p_oom() ? ARCHIVE_FAIL_OOM : ARCHIVE_FAIL_WRITE);
            return S_DAMAGED;
        }
        return S_OK;
    }
    p_free(data);
    *why = w == P_UNFLUSHED ? "an archive copy cannot be flushed" : "an archive copy cannot be written";
    set_fail_kind(kind_out, (ufail || p_oom()) ? ARCHIVE_FAIL_OOM : ARCHIVE_FAIL_WRITE);
    return S_DAMAGED;
}

static s_result copy_durable(const char *src, const arch_at *dst, const char **why, archive_fail_kind *kind_out) {
    return copy_durable_ex(src, dst, why, NULL, kind_out, NULL, NULL, NULL, "before-arch-copy");
}

static s_result copy_durable_paused(const char *src, const arch_at *dst, const char **why, archive_fail_kind *kind_out,
                                    void (*pause)(void *user, const char *stage), void *pause_user, const char *after_read_stage) {
    return copy_durable_ex(src, dst, why, NULL, kind_out, pause, pause_user, after_read_stage, "before-arch-copy");
}

typedef struct {
    char **items;
    size_t count, capacity, cap_limit;
    bool failed;
} str_list;

static void list_free(str_list *l) {
    for (size_t i = 0; i < l->count; i++) p_free(l->items[i]);
    p_free(l->items);
    *l = (str_list){0};
}

static bool list_push(str_list *l, const char *s, size_t n) {
    if (l->cap_limit && l->count >= l->cap_limit) return false;
    if (l->count == l->capacity) {
        size_t cap = l->capacity ? l->capacity * 2 : 16;
        if (l->cap_limit && cap > l->cap_limit) cap = l->cap_limit;
        char **next = p_alloc(cap * sizeof *next);
        if (!next) return l->failed = true, false;
        if (l->count) memcpy(next, l->items, l->count * sizeof *next);
        p_free(l->items);
        l->items = next, l->capacity = cap;
    }
    if (!(l->items[l->count] = copy(s, n))) return l->failed = true, false;
    l->count++;
    return true;
}

static void sift_str(char **a, size_t i, size_t n) {
    for (size_t child; (child = 2 * i + 1) < n; i = child) {
        if (child + 1 < n && compare(a[child], a[child + 1]) < 0) child++;
        if (compare(a[i], a[child]) >= 0) return;
        char *swap = a[i];
        a[i] = a[child], a[child] = swap;
    }
}

static void sort_list(str_list *l) {
    for (size_t i = l->count / 2; i-- > 0;) sift_str(l->items, i, l->count);
    for (size_t n = l->count; n > 1;) {
        char *swap = l->items[0];
        l->items[0] = l->items[--n], l->items[n] = swap;
        sift_str(l->items, 0, n);
    }
}

typedef struct {
    char *buf;
    size_t buf_len, buf_cap;
    size_t *offs;
    size_t count, cap;
    bool failed;
} dir_snap;

static void dir_snap_free(dir_snap *s) {
    p_free(s->buf);
    p_free(s->offs);
    s->buf = NULL, s->buf_len = 0, s->buf_cap = 0;
    s->offs = NULL, s->count = 0, s->cap = 0, s->failed = false;
}

static bool dir_snap_push(dir_snap *s, const char *name) {
    size_t n = len(name);
    if (n >= (size_t)-1 - s->buf_len) return s->failed = true, false;
    size_t need = s->buf_len + n + 1;
    if (need > s->buf_cap) {
        size_t cap = s->buf_cap ? s->buf_cap : 4096;
        while (cap < need) {
            if (cap > ((size_t)-1) / 2) return s->failed = true, false;
            cap *= 2;
        }
        char *nb = p_alloc(cap);
        if (!nb) return s->failed = true, false;
        for (size_t i = 0; i < s->buf_len; i++) nb[i] = s->buf[i];
        p_free(s->buf);
        s->buf = nb, s->buf_cap = cap;
    }
    if (s->count == s->cap) {
        size_t cap = s->cap ? s->cap * 2 : 256;
        if (cap < s->cap || cap > ((size_t)-1) / sizeof *s->offs) return s->failed = true, false;
        size_t *no = p_alloc(cap * sizeof *no);
        if (!no) return s->failed = true, false;
        for (size_t i = 0; i < s->count; i++) no[i] = s->offs[i];
        p_free(s->offs);
        s->offs = no, s->cap = cap;
    }
    size_t off = s->buf_len;
    for (size_t i = 0; i <= n; i++) s->buf[off + i] = name[i];
    s->buf_len = need;
    s->offs[s->count++] = off;
    return true;
}

/* Compare two `<id>.<event>` names by `(id, event)` so all events for one ID sort contiguously in ascending ID order. */
static int snap_cmp(const char *a, const char *b) {
    const char *da = a, *db = b;
    while (*da && *da != '.') da++;
    while (*db && *db != '.') db++;
    size_t la = (size_t)(da - a), lb = (size_t)(db - b);
    size_t m = la < lb ? la : lb;
    for (size_t i = 0; i < m; i++)
        if (a[i] != b[i]) return (unsigned char)a[i] < (unsigned char)b[i] ? -1 : 1;
    if (la != lb) return la < lb ? -1 : 1;
    return compare(da, db);
}

static void sift_snap(const char *buf, size_t *offs, size_t root, size_t count) {
    while (root * 2 + 1 < count) {
        size_t child = root * 2 + 1;
        if (child + 1 < count && snap_cmp(buf + offs[child], buf + offs[child + 1]) < 0) child++;
        if (snap_cmp(buf + offs[root], buf + offs[child]) >= 0) return;
        size_t swap = offs[root];
        offs[root] = offs[child], offs[child] = swap;
        root = child;
    }
}

/* In-engine heapsort (O(N log N) worst-case, O(1) extra space, no libc qsort). */
static void dir_snap_sort(dir_snap *s) {
    for (size_t i = s->count / 2; i-- > 0;) sift_snap(s->buf, s->offs, i, s->count);
    for (size_t n = s->count; n > 1;) {
        size_t swap = s->offs[0];
        s->offs[0] = s->offs[--n], s->offs[n] = swap;
        sift_snap(s->buf, s->offs, 0, n);
    }
}

typedef struct {
    dir_snap snap;
    size_t cursor;
    bool loaded;
} msg_snap_state;

typedef struct {
    char *id;
    char month[8];
    unsigned arch_links;
    bool non_job;
} moved_rec;

typedef struct {
    moved_rec *items;
    size_t count, cap;
    bool failed;
} moved_list;

static void moved_list_free(moved_list *ml) {
    for (size_t i = 0; i < ml->count; i++) p_free(ml->items[i].id);
    p_free(ml->items);
    ml->items = NULL, ml->count = 0, ml->cap = 0, ml->failed = false;
}

static bool moved_list_push(moved_list *ml, const char *id, const char month[8], unsigned arch_links, bool non_job) {
    if (ml->count == ml->cap) {
        size_t cap = ml->cap ? ml->cap * 2 : 64;
        if (cap < ml->cap || cap > ((size_t)-1) / sizeof *ml->items) return ml->failed = true, false;
        moved_rec *ni = p_alloc(cap * sizeof *ni);
        if (!ni) return ml->failed = true, false;
        for (size_t i = 0; i < ml->count; i++) ni[i] = ml->items[i];
        p_free(ml->items);
        ml->items = ni, ml->cap = cap;
    }
    char *cid = copy(id, len(id));
    if (!cid) return ml->failed = true, false;
    moved_rec *r = &ml->items[ml->count++];
    r->id = cid;
    for (size_t i = 0; i < 8; i++) r->month[i] = month[i];
    r->arch_links = arch_links;
    r->non_job = non_job;
    return true;
}

typedef struct {
    char *id;
    char month[8];
    str_list seen;
    str_list landed;
    str_list links;
    str_list rm_parts;
    size_t snap_end;
    unsigned arch_links;
    bool post_removed;
    bool did_unlink;
    bool peer_moved;
    bool non_job; /* a heads-up, finding or answer: it has no steps and no landed marks */
} batch_item;

struct archive_slot_ctl;
static bool slot_ctl_beat(struct archive_slot_ctl *ctl);

typedef struct {
    batch_item *items;
    size_t count;
    bool failed;
    struct archive_slot_ctl *ctl;
} batch_events;

static int find_moved_id(const moved_list *ml, const char *id, size_t id_len) {
    size_t low = 0, high = ml->count;
    while (low < high) {
        size_t mid = low + (high - low) / 2;
        const char *cand = ml->items[mid].id;
        int ord = 0;
        for (size_t i = 0; i < id_len && !ord; i++) ord = (unsigned char)cand[i] - (unsigned char)id[i];
        if (!ord) ord = (unsigned char)cand[id_len];
        if (!ord) return (int)mid;
        if (ord < 0) low = mid + 1;
        else high = mid;
    }
    return -1;
}

static bool is_rm_part(const char *name, size_t n) {
    return n > 8 && same(name + n - 8, ".rm.part");
}

static bool is_post_part_ev(const char *ev, size_t n) {
    return n > 10 && starts(ev, "post.") && same(ev + n - 5, ".part");
}

static bool is_post_part_name(const char *name, size_t n) {
    if (n <= 10 || !same(name + n - 5, ".part")) return false;
    const char *dot = name;
    while (*dot && *dot != '.') dot++;
    if (!*dot) return false;
    return starts(dot + 1, "post.");
}

static bool id_same(const char *a, size_t la, const char *b, size_t lb) {
    if (la != lb) return false;
    for (size_t i = 0; i < la; i++)
        if (a[i] != b[i]) return false;
    return true;
}

static size_t name_id_len(const char *name) {
    const char *dot = name;
    while (*dot && *dot != '.') dot++;
    return (size_t)(dot - name);
}

/* Slice up to `batch_cap` distinct IDs from a sorted `dir_snap` starting at `cursor`.
   When `require_post` is true, skips IDs without a `.post` entry.
   When `record_post_flag` is true, sets `post_removed = true` on items that have a `.post` entry (used by archive_check).
   Returns false on allocation failure; sets `*next_cursor_out` to the snap index after the last sliced ID. */
static bool slice_snap_batch(const dir_snap *snap, size_t cursor, size_t batch_cap,
                             bool require_post, bool record_post_flag,
                             batch_events *be_out, size_t *next_cursor_out) {
    be_out->items = NULL, be_out->count = 0, be_out->failed = false;
    *next_cursor_out = cursor;
    /* Pass 1: count distinct qualifying IDs up to batch_cap. */
    size_t pos = cursor, n_ids = 0;
    while (pos < snap->count && n_ids < batch_cap) {
        const char *first = snap->buf + snap->offs[pos];
        size_t flen = name_id_len(first);
        bool has_post = false;
        size_t end = pos;
        while (end < snap->count) {
            const char *cur = snap->buf + snap->offs[end];
            size_t clen = name_id_len(cur);
            if (!id_same(first, flen, cur, clen)) break;
            if (cur[clen] == '.' && same(cur + clen + 1, "post")) has_post = true;
            end++;
        }
        pos = end;
        if (!require_post || has_post) n_ids++;
    }
    *next_cursor_out = pos;
    if (n_ids == 0) return true;
#ifdef HELIO_TEST_HOOKS
    if (archive_fail_batch_oom && archive_fail_batch_oom_persist) plat_fail_alloc_after = 1;
    be_out->items = archive_fail_batch_oom ? NULL : p_alloc(n_ids * sizeof *be_out->items);
#else
    be_out->items = p_alloc(n_ids * sizeof *be_out->items);
#endif
    if (!be_out->items) return be_out->failed = true, false;
    be_out->count = n_ids;
    /* Pass 2: populate each item's id and already-sorted event lists directly from the contiguous slice. */
    pos = cursor;
    size_t idx = 0;
    while (pos < *next_cursor_out && idx < n_ids) {
        const char *first = snap->buf + snap->offs[pos];
        size_t flen = name_id_len(first);
        bool has_post = false;
        size_t end = pos;
        while (end < *next_cursor_out) {
            const char *cur = snap->buf + snap->offs[end];
            size_t clen = name_id_len(cur);
            if (!id_same(first, flen, cur, clen)) break;
            if (cur[clen] == '.' && same(cur + clen + 1, "post")) has_post = true;
            end++;
        }
        if (require_post && !has_post) {
            pos = end;
            continue;
        }
        batch_item *it = &be_out->items[idx++];
        it->id = copy(first, flen);
        it->snap_end = end;
        if (!it->id) return be_out->failed = true, false;
        for (size_t k = pos; k < end; k++) {
            const char *cur = snap->buf + snap->offs[k];
            const char *ev = cur + flen + 1;
            if (same(ev, "post")) {
                if (record_post_flag) it->post_removed = true;
                continue;
            }
            if (starts(ev, "seen.")) list_push(&it->seen, ev, len(ev));
            else if (same(ev, "landed") || starts(ev, "landed.")) list_push(&it->landed, ev, len(ev));
            else if (starts(ev, "link.")) list_push(&it->links, ev, len(ev));
            else if (is_post_part_ev(ev, len(ev))) list_push(&it->rm_parts, ev, len(ev));
            if (it->seen.failed || it->landed.failed || it->links.failed || it->rm_parts.failed)
                return be_out->failed = true, false;
        }
        pos = end;
    }
    return true;
}

static void free_batch_events(batch_events *be) {
    if (!be->items) return;
    for (size_t i = 0; i < be->count; i++) {
        p_free(be->items[i].id);
        list_free(&be->items[i].seen);
        list_free(&be->items[i].landed);
        list_free(&be->items[i].links);
        list_free(&be->items[i].rm_parts);
    }
    p_free(be->items);
    be->items = NULL, be->count = 0;
}

static void add_report(text *report, const char *id, const char *why) {
    if (!report) return;
    text clean_id = {0};
    clean(&clean_id, id, true);
    add(report, clean_id.data ? clean_id.data : "?"), add(report, ": "), add(report, why ? why : "damaged"), add(report, "\n");
    text_free(&clean_id);
}

/* Makes archive/ in the store folder, then the month folder inside the held archive/, so a swap of archive/ for a
   link between the two is refused rather than followed. */
static bool ensure_archive_month(const char *folder, const char *month) {
    p_dir *store_dir = NULL, *d = NULL;
    bool ok = p_dir_open(folder, "", &store_dir) == P_OK && p_dir_folder(store_dir, "archive") == P_OK;
    p_dir_close(store_dir);
    if (!ok) return false;
    arch_pause("before-make-month");
    ok = arch_hold(folder, NULL, &d) == P_OK && p_dir_folder(d, month) == P_OK;
    p_dir_close(d);
    return ok;
}

typedef struct archive_slot_ctl {
    const char *slot_path;
    const char *mark_path;
    const char *unique;
    uint64_t last_beat;
    uint64_t day_start;
    uint64_t day_end;
    uint64_t seq;
    size_t beat_writes;
    bool spent;
    bool ambiguous_unlink;
    bool expired;
    bool beat_failed;
    archive_fail_kind *kind_out;
    void (*pause)(void *user, const char *stage);
    void *pause_user;
} archive_slot_ctl;
static bool slot_ctl_beat(archive_slot_ctl *ctl);

static bool archive_write_feed_imm(const char *folder, const char *name, const char *body, size_t body_len) {
    text fdir = {0}, fp = {0}, fu = {0};
    add(&fdir, folder), add(&fdir, "/feed");
    add(&fp, fdir.data ? fdir.data : ""), add(&fp, "/"), add(&fp, name);
    add_number(&fu, p_tick(), 0);
    p_result r = (fdir.failed || fp.failed || fu.failed || p_folder(fdir.data) != P_OK)
                     ? P_FAILED
                     : p_write(fp.data, body, body_len, false, fu.data);
    text_free(&fdir), text_free(&fp), text_free(&fu);
    return r == P_OK || r == P_EXISTS;
}

static bool archive_preserve_feed_link(const char *folder, const char *id, const char *kkkk, const char *ldata, size_t llen) {
    char st[16], by[72], sess[72], repo[40] = {0}, when[24], note[MOST_NOTE + 1], end[8];
    uint64_t step_us = 0;
    if (len(ldata) != llen || !store_kv_field(ldata, "state", st, sizeof st)
        || !store_kv_field(ldata, "by", by, sizeof by) || !store_kv_field(ldata, "session", sess, sizeof sess)
        || !store_kv_field(ldata, "time", when, sizeof when) || !read_time(when, &step_us) || !store_step_note(ldata, note)
        || !store_kv_field(ldata, "end", end, sizeof end) || !same(end, "yes"))
        return true;
    (void)store_kv_field(ldata, "repository", repo, sizeof repo);
    text fnm = {0}, fbody = {0};
    if (same(st, "taken")) {
        add(&fnm, id), add(&fnm, ".take."), add(&fnm, kkkk);
        add(&fbody, "by: "), add(&fbody, by), add(&fbody, "\nsession: "), add(&fbody, sess);
        add(&fbody, "\nrepository: "), add(&fbody, repo);
        add(&fbody, "\nwhen: "), add_number(&fbody, step_us, 0), add(&fbody, "\nend: yes\n");
    } else {
        add(&fnm, id), add(&fnm, ".end."), add(&fnm, kkkk);
        add(&fbody, "state: "), add(&fbody, st), add(&fbody, "\nwhen: "), add_number(&fbody, step_us, 0), add(&fbody, "\nend: yes\n");
    }
    bool ok = !fnm.failed && !fbody.failed && archive_write_feed_imm(folder, fnm.data, fbody.data, fbody.length);
    text_free(&fnm), text_free(&fbody);
    return ok;
}

static bool archive_preserve_seen_time(const char *folder, const char *id, const char *src_path) {
    uint64_t mt = 0;
    p_result mr = p_file_mtime(src_path, &mt);
    if (mr == P_MISSING) return true;
    if (mr != P_OK) return false;
    text fnm = {0}, fbody = {0};
    add(&fnm, id), add(&fnm, ".seen_at");
    add(&fbody, "when: "), add_number(&fbody, mt, 0), add(&fbody, "\nend: yes\n");
    bool ok = !fnm.failed && !fbody.failed && archive_write_feed_imm(folder, fnm.data, fbody.data, fbody.length);
    text_free(&fnm), text_free(&fbody);
    return ok;
}

static bool archive_preserve_seen_event(const char *folder, const char *id, const char *event_name, const char *src_path) {
    for (const char *p = event_name; *p; p++)
        if (*p == '~') return true; /* exclude owner alert acknowledgements */
    uint64_t mt = 0;
    p_result mr = p_file_mtime(src_path, &mt);
    if (mr == P_MISSING) return true;
    if (mr != P_OK) return false;
    text key = {0}, h = {0}, fnm = {0}, fbody = {0};
    add(&key, id), add(&key, "\n"), add(&key, event_name);
    if (!key.failed) add_sha256_hex(&h, key.data, key.length);
    add(&fnm, id), add(&fnm, ".aseen.");
    if (!h.failed && h.length >= 16) add_bytes(&fnm, h.data, 16);
    else fnm.failed = true;
    add(&fbody, "id: "), add(&fbody, id), add(&fbody, "\nevent: "), add(&fbody, event_name);
    add(&fbody, "\ntime: "), add_number(&fbody, mt, 0), add(&fbody, "\nend: yes\n");
    bool ok = !key.failed && !h.failed && !fnm.failed && !fbody.failed && archive_write_feed_imm(folder, fnm.data, fbody.data, fbody.length);
    text_free(&key), text_free(&h), text_free(&fnm), text_free(&fbody);
    return ok;
}

/* Verifies and removes live .seen.* (copying valid late marks first) and live .link.* (last-to-first,
   verifying byte-equality against archive copies before removing). */
static s_result sweep_item_tail(const char *folder, const batch_item *it, archive_slot_ctl *ctl,
                                void (*pause)(void *user, const char *stage), void *pause_user,
                                const char **why, archive_fail_kind *kind_out) {
    s_result res = S_OK;
    if (it->non_job && (it->links.count > 0 || it->landed.count > 0)) {
        *why = "a message that is not a job has steps or landed marks";
        set_fail_kind(kind_out, ARCHIVE_FAIL_DAMAGED);
        return S_DAMAGED;
    }
    for (size_t i = 0; res == S_OK && i < it->seen.count; i++) {
        text src = {0};
        arch_at dst = {0};
        live_path(folder, &src, it->id, it->seen.items[i]);
        arch_at_of(&dst, folder, it->month, it->id, it->seen.items[i]);
        char *data = NULL;
        size_t length = 0;
        p_result sr = src.failed || dst.name.failed ? P_FAILED : p_read(src.data, MOST_FILE, &data, &length);
        if (sr == P_OK) {
            bool valid_seen = store_valid_seen_event(it->seen.items[i]) && length == len(ARCHIVE_SEEN) && same(data, ARCHIVE_SEEN);
            p_free(data);
            if (!valid_seen) {
                *why = "a seen mark is damaged";
                set_fail_kind(kind_out, ARCHIVE_FAIL_DAMAGED);
                res = S_DAMAGED;
            } else {
                if (!archive_preserve_seen_event(folder, it->id, it->seen.items[i], src.data)) {
                    *why = "the feed history cannot be written";
                    set_fail_kind(kind_out, ARCHIVE_FAIL_WRITE);
                    res = S_DAMAGED;
                    text_free(&src), arch_at_free(&dst);
                    break;
                }
                s_result cr = copy_durable(src.data, &dst, why, kind_out);
                if (cr == S_DAMAGED) {
                    res = S_DAMAGED;
                } else {
                    if (pause) pause(pause_user, "before-remove-seen");
                    if (!slot_ctl_beat(ctl)) {
                        if (ctl && ctl->beat_failed) { *why = "slot heartbeat failed"; res = S_DAMAGED; }
                        text_free(&src), arch_at_free(&dst);
                        return res;
                    }
                    p_result rm = p_remove(src.data);
                    if (rm != P_OK && rm != P_MISSING) {
                        *why = "a seen mark could not be removed";
                        set_fail_kind(kind_out, ARCHIVE_FAIL_WRITE);
                        res = S_DAMAGED;
                    }
                }
            }
        } else if (sr != P_MISSING) {
            *why = "a seen mark cannot be read";
            set_fail_kind(kind_out, (src.failed || dst.name.failed || p_oom()) ? ARCHIVE_FAIL_OOM : ARCHIVE_FAIL_READ);
            res = S_DAMAGED;
        }
        text_free(&src), arch_at_free(&dst);
    }
    if (res == S_OK && pause) pause(pause_user, "after-remove-seen");
    for (size_t i = 0; res == S_OK && i < it->landed.count; i++) {
        const char *ev = it->landed.items[i];
        text src = {0};
        arch_at dst = {0};
        live_path(folder, &src, it->id, ev);
        arch_at_of(&dst, folder, it->month, it->id, ev);
        char *data = NULL;
        size_t length = 0;
        p_result sr = src.failed || dst.name.failed ? P_FAILED : p_read(src.data, MOST_FILE, &data, &length);
        if (sr == P_OK) {
            bool valid_landed = store_valid_landed_event(ev) && store_valid_landed_payload(data, length, ev + 7);
            p_free(data);
            if (!valid_landed) {
                *why = "a landed mark is damaged";
                set_fail_kind(kind_out, ARCHIVE_FAIL_DAMAGED);
                res = S_DAMAGED;
            } else {
                s_result cr = copy_durable_paused(src.data, &dst, why, kind_out, pause, pause_user, "after-read-landed");
                if (cr == S_DAMAGED) {
                    res = S_DAMAGED;
                } else {
                    if (pause) pause(pause_user, "before-remove-landed");
                    if (!slot_ctl_beat(ctl)) {
                        if (ctl && ctl->beat_failed) { *why = "slot heartbeat failed"; res = S_DAMAGED; }
                        text_free(&src), arch_at_free(&dst);
                        return res;
                    }
                    p_result rm = p_remove(src.data);
                    if (rm != P_OK && rm != P_MISSING) {
                        *why = "a landed mark could not be removed";
                        set_fail_kind(kind_out, ARCHIVE_FAIL_WRITE);
                        res = S_DAMAGED;
                    }
                }
            }
        } else if (sr != P_MISSING) {
            *why = "a landed mark cannot be read";
            set_fail_kind(kind_out, (src.failed || dst.name.failed || p_oom()) ? ARCHIVE_FAIL_OOM : ARCHIVE_FAIL_READ);
            res = S_DAMAGED;
        }
        text_free(&src), arch_at_free(&dst);
    }
    for (size_t i = it->links.count; res == S_OK && i-- > 0;) {
        const char *ev = it->links.items[i];
        text src = {0};
        arch_at dst = {0};
        live_path(folder, &src, it->id, ev);
        arch_at_of(&dst, folder, it->month, it->id, ev);
        char *ldata = NULL;
        size_t llen = 0;
        p_result lr = src.failed || dst.name.failed ? P_FAILED : p_read(src.data, MOST_FILE, &ldata, &llen);
        if (lr == P_MISSING) {
            text_free(&src), arch_at_free(&dst);
            continue;
        }
        if (lr != P_OK) {
            *why = "a live step cannot be read";
            set_fail_kind(kind_out, (src.failed || dst.name.failed || p_oom()) ? ARCHIVE_FAIL_OOM : ARCHIVE_FAIL_READ);
            res = S_DAMAGED;
            text_free(&src), arch_at_free(&dst);
            break;
        }
        unsigned idx = 0;
        bool known_idx = parse_link_index(ev, &idx);
        if (!known_idx) {
            p_free(ldata);
            *why = "a step name is damaged";
            set_fail_kind(kind_out, ARCHIVE_FAIL_DAMAGED);
            res = S_DAMAGED;
            text_free(&src), arch_at_free(&dst);
            break;
        }
        if (idx < it->arch_links) {
            char *adata = NULL;
            size_t alen = 0;
            p_result ar = arch_read(&dst, MOST_FILE, &adata, &alen);
            bool equal = ar == P_OK && alen == llen;
            for (size_t k = 0; equal && k < llen; k++) equal = adata[k] == ldata[k];
            p_free(adata);
            if (!equal) {
                p_free(ldata);
                *why = "archive copy differs from live step";
                set_fail_kind(kind_out, ARCHIVE_FAIL_DAMAGED);
                res = S_DAMAGED;
                text_free(&src), arch_at_free(&dst);
                break;
            }
            if (arch_sync(&dst) != P_OK) {
                p_free(ldata);
                *why = "an archive copy cannot be flushed";
                set_fail_kind(kind_out, ARCHIVE_FAIL_WRITE);
                res = S_DAMAGED;
                text_free(&src), arch_at_free(&dst);
                break;
            }
        }
        bool preserved = archive_preserve_feed_link(folder, it->id, ev + 5, ldata, llen);
        p_free(ldata);
        if (!preserved) {
            *why = "the feed history cannot be written";
            set_fail_kind(kind_out, ARCHIVE_FAIL_WRITE);
            res = S_DAMAGED;
            text_free(&src), arch_at_free(&dst);
            break;
        }
        if (pause) pause(pause_user, "before-remove-link");
        if (!slot_ctl_beat(ctl)) {
            if (ctl && ctl->beat_failed) { *why = "slot heartbeat failed"; res = S_DAMAGED; }
            text_free(&src), arch_at_free(&dst);
            return res;
        }
        p_result rm = p_remove(src.data);
        text_free(&src), arch_at_free(&dst);
        if (rm != P_OK && rm != P_MISSING) {
            *why = "a step could not be removed";
            set_fail_kind(kind_out, ARCHIVE_FAIL_WRITE);
            res = S_DAMAGED;
        }
    }
    for (size_t i = 0; res == S_OK && i < it->rm_parts.count; i++) {
        if (!slot_ctl_beat(ctl)) {
            if (ctl && ctl->beat_failed) { *why = "slot heartbeat failed"; res = S_DAMAGED; }
            return res;
        }
        text src = {0};
        live_path(folder, &src, it->id, it->rm_parts.items[i]);
        p_result rm = src.failed ? P_FAILED : p_remove(src.data);
        text_free(&src);
        if (rm != P_OK && rm != P_MISSING) {
            *why = "an interrupted removal could not be cleaned up";
            set_fail_kind(kind_out, (src.failed || p_oom()) ? ARCHIVE_FAIL_OOM : ARCHIVE_FAIL_WRITE);
            res = S_DAMAGED;
        }
    }
    return res;
}

typedef struct {
    dir_snap *snap;
    archive_slot_ctl *ctl;
    size_t entries;
} msg_gather_ctx;

static bool gather_msg_snap(void *user, const char *name) {
    msg_gather_ctx *mg = user;
    if (mg->ctl && !slot_ctl_beat(mg->ctl)) return false;
    if (mg->ctl && mg->ctl->pause && ++mg->entries == 32) {
        mg->ctl->pause(mg->ctl->pause_user, "during-gather-batch");
    }
    size_t n = len(name);
    if (n > 5 && same(name + n - 5, ".part") && !is_post_part_name(name, n)) return true;
    const char *dot = name;
    while (*dot && *dot != '.') dot++;
    if (!*dot) return true;
    size_t id_len = (size_t)(dot - name);
    if (id_len == 3 && starts(name, "key")) return true;
    return dir_snap_push(mg->snap, name);
}

typedef struct {
    const moved_list *moved;
    dir_snap snap;
    archive_slot_ctl *ctl;
} late_gather_ctx;

static bool gather_late_snap(void *user, const char *name) {
    late_gather_ctx *lc = user;
    if (lc->ctl && !slot_ctl_beat(lc->ctl)) return false;
    size_t n = len(name);
    if (n > 5 && same(name + n - 5, ".part") && !is_post_part_name(name, n)) return true;
    const char *dot = name;
    while (*dot && *dot != '.') dot++;
    if (!*dot) return true;
    size_t id_len = (size_t)(dot - name);
    const char *ev = dot + 1;
    if (same(ev, "post")) return true;
    if (find_moved_id(lc->moved, name, id_len) < 0) return true;
    return dir_snap_push(&lc->snap, name);
}

/* One post-unlink scan of messages/ reconciles any late seen, landed, link, or post-part files written after the
   initial snapshot for IDs moved in this run, matched in O(log M) via binary search on sorted moved IDs and swept
   in bounded batch_cap chunks (zero batch_item allocation when no late files remain). */
static s_result sweep_late_tails(const char *folder, const moved_list *moved, archive_slot_ctl *ctl,
                                 void (*pause)(void *user, const char *stage), void *pause_user,
                                 text *report, archive_fail_kind *kind_out) {
    if (!moved || moved->count == 0) return S_OK;
    if (!slot_ctl_beat(ctl)) {
        if (ctl && ctl->beat_failed) return S_DAMAGED;
        return S_OK;
    }
    late_gather_ctx lc = {.moved = moved, .ctl = ctl};
    text dir = {0};
    add(&dir, folder), add(&dir, "/messages");
    p_result lr = dir.failed ? P_FAILED : p_list(dir.data, gather_late_snap, &lc);
    text_free(&dir);
    s_result res = S_OK;
    if (ctl && (ctl->expired || ctl->beat_failed)) {
        if (ctl->beat_failed) res = S_DAMAGED;
        dir_snap_free(&lc.snap);
        return res;
    }
    if (lr != P_OK || lc.snap.failed) {
        bool oom = lc.snap.failed || p_oom();
        set_fail_kind(kind_out, oom ? ARCHIVE_FAIL_OOM : ARCHIVE_FAIL_READ);
        if (report) add(report, oom ? "out of memory\n" : "the store cannot be read\n");
        dir_snap_free(&lc.snap);
        return S_DAMAGED;
    }
    if (lc.snap.count == 0) {
        dir_snap_free(&lc.snap);
        return S_OK;
    }
    dir_snap_sort(&lc.snap);
    size_t cursor = 0;
    while (cursor < lc.snap.count) {
        if (!slot_ctl_beat(ctl)) {
            if (ctl && ctl->beat_failed) res = S_DAMAGED;
            break;
        }
#ifdef HELIO_TEST_HOOKS
        size_t batch_cap = archive_batch_size ? archive_batch_size : 2048;
#else
        size_t batch_cap = 2048;
#endif
        batch_events be = {.ctl = ctl};
        size_t next_cursor = cursor;
        if (!slice_snap_batch(&lc.snap, cursor, batch_cap, false, false, &be, &next_cursor)) {
            free_batch_events(&be);
            set_fail_kind(kind_out, ARCHIVE_FAIL_OOM);
            if (report) add(report, "out of memory\n");
            res = S_DAMAGED;
            break;
        }
        cursor = next_cursor;
        for (size_t i = 0; i < be.count; i++) {
            batch_item *it = &be.items[i];
            if (!it->seen.count && !it->landed.count && !it->links.count && !it->rm_parts.count) continue;
            int mi = find_moved_id(moved, it->id, len(it->id));
            if (mi < 0) continue;
            for (size_t j = 0; j < 8; j++) it->month[j] = moved->items[mi].month[j];
            it->arch_links = moved->items[mi].arch_links;
            it->non_job = moved->items[mi].non_job;
            it->post_removed = true;
            if (!slot_ctl_beat(ctl)) {
                if (ctl && ctl->beat_failed) res = S_DAMAGED;
                break;
            }
            const char *why = NULL;
            s_result sw = sweep_item_tail(folder, it, ctl, pause, pause_user, &why, kind_out);
            if (sw != S_OK) {
                add_report(report, it->id, why);
                res = S_DAMAGED;
            }
            if (ctl && (ctl->expired || ctl->beat_failed)) break;
        }
        free_batch_events(&be);
        if (ctl && (ctl->expired || ctl->beat_failed)) break;
    }
    dir_snap_free(&lc.snap);
    return res;
}

static p_result remove_post_exclusive(const char *path, uint64_t min_us, uint64_t max_us) {
    text uniq = {0};
    add_number(&uniq, p_tick(), 0);
    p_result r = uniq.failed ? P_FAILED : p_claim_remove(path, uniq.data, min_us, max_us);
    text_free(&uniq);
    return r;
}

typedef struct {
    expiry_life *items;
    char **sessions;
    size_t count, cap;
    const char *repository;
    bool failed;
} life_list;

static void life_list_free(life_list *l) {
    for (size_t i = 0; i < l->count; i++) p_free(l->sessions[i]);
    p_free(l->sessions);
    p_free(l->items);
    l->items = NULL, l->sessions = NULL, l->count = 0, l->cap = 0;
}

static bool life_each(void *user, const session_info *info) {
    life_list *l = user;
    if (l->count == l->cap) {
        size_t cap = l->cap ? l->cap * 2 : 16;
        expiry_life *next = p_alloc(cap * sizeof *next);
        char **next_s = next ? p_alloc(cap * sizeof *next_s) : NULL;
        if (!next || !next_s) {
            p_free(next), p_free(next_s);
            return l->failed = true, false;
        }
        for (size_t i = 0; i < l->count; i++) next[i] = l->items[i], next_s[i] = l->sessions[i];
        p_free(l->items), p_free(l->sessions);
        l->items = next, l->sessions = next_s, l->cap = cap;
    }
    char *sname = info->session[0] ? copy(info->session, len(info->session)) : NULL;
    if (info->session[0] && !sname) return l->failed = true, false;
    expiry_life *e = &l->items[l->count];
    l->sessions[l->count++] = sname;
    size_t n = 0;
    for (; info->lane[n] && n + 1 < sizeof e->lane; n++) e->lane[n] = info->lane[n];
    e->lane[n] = 0;
    e->when = place_session_repo_when(info, l->repository);
    return true;
}

typedef struct {
    const char *id;
    size_t id_n;
    str_list marks;
} arch_marks;

static bool collect_arch_mark(void *user, const char *name) {
    arch_marks *a = user;
    for (size_t i = 0; i < a->id_n; i++)
        if (name[i] != a->id[i]) return true;
    if (name[a->id_n] != '.' || !starts(name + a->id_n + 1, "seen.")) return true;
    const char *ev = name + a->id_n + 1;
    return list_push(&a->marks, ev, len(ev)) || (a->marks.failed = true, false);
}

/* The seen marks already in the archive for a message whose post was copied there: an unfinished move, a finished
   one whose post a killed keyed retry put back, or one moved while a summary read it. Each is read and checked. */
static s_result archived_marks(const char *folder, const char *id, str_list *out) {
    char month[8];
    if (!archive_month(id, month)) return S_DAMAGED;
    store tmp = {.folder = folder};
    message am = {0};
    s_result mr = archive_read_message(&tmp, id, &am);
    message_free(&am);
    if (mr != S_OK) return mr;
    arch_marks a = {.id = id, .id_n = len(id)};
    p_result lr = arch_list(folder, month, collect_arch_mark, &a, NULL);
    bool ok = lr == P_OK && !a.marks.failed;
    for (size_t i = 0; ok && i < a.marks.count; i++) {
        arch_at at = {0};
        arch_at_of(&at, folder, month, id, a.marks.items[i]);
        char *data = NULL;
        size_t length = 0;
        p_result rr = at.name.failed ? P_FAILED : arch_read(&at, MOST_FILE, &data, &length);
        arch_at_free(&at);
        ok = rr == P_OK && store_valid_seen_event(a.marks.items[i]) && length == len(ARCHIVE_SEEN) && same(data, ARCHIVE_SEEN);
        p_free(data);
        if (ok) ok = list_push(out, a.marks.items[i], len(a.marks.items[i]));
    }
    list_free(&a.marks);
    return ok ? S_OK : S_DAMAGED;
}

/* The ids that have a post in the archive, listed once: a set of copies, open addressing. */
struct archive_posts {
    char **slots;
    size_t cap, count;
    bool failed;
};

static size_t post_slot(const archive_posts *a, const char *id, size_t n) {
    uint64_t h = 14695981039346656037ull;
    for (size_t i = 0; i < n; i++) h = (h ^ (unsigned char)id[i]) * 1099511628211ull;
    size_t at = (size_t)(h % a->cap);
    while (a->slots[at] && !(len(a->slots[at]) == n && starts(a->slots[at], id))) at = (at + 1) % a->cap;
    return at;
}

static bool posts_add(archive_posts *a, const char *id, size_t n) {
    if (a->count * 2 >= a->cap) {
        archive_posts bigger = {.cap = a->cap ? a->cap * 2 : 1024};
        bigger.slots = p_alloc(bigger.cap * sizeof *bigger.slots);
        if (!bigger.slots) return a->failed = true, false;
        for (size_t i = 0; i < a->cap; i++)
            if (a->slots[i]) bigger.slots[post_slot(&bigger, a->slots[i], len(a->slots[i]))] = a->slots[i];
        p_free(a->slots);
        a->slots = bigger.slots, a->cap = bigger.cap;
    }
    size_t at = post_slot(a, id, n);
    if (a->slots[at]) return true;
    if (!(a->slots[at] = copy(id, n))) return a->failed = true, false;
    a->count++;
    return true;
}

static bool collect_archived_post(void *user, const char *name) {
    size_t n = len(name);
    if (n > 5 && same(name + n - 5, ".post")) return posts_add(user, name, n - 5);
    return true;
}

typedef struct {
    str_list months;
} month_names;

static bool collect_month(void *user, const char *name) {
    month_names *m = user;
    return list_push(&m->months, name, len(name)) || (m->months.failed = true, false);
}

s_result archive_posts_load(const char *folder, archive_posts **out) {
    *out = NULL;
    archive_posts *a = p_alloc(sizeof *a);
    if (!a) return S_DAMAGED;
    month_names mn = {0};
    p_dir *d = NULL;
    p_result r = arch_hold(folder, NULL, &d);
    if (r == P_OK) {
        r = p_dir_list(d, collect_month, &mn);
        p_dir_close(d);
    }
    bool ok = (r == P_OK || r == P_MISSING) && !mn.months.failed;
    for (size_t i = 0; ok && i < mn.months.count; i++) {
        p_result lr = arch_list(folder, mn.months.items[i], collect_archived_post, a, NULL);
        ok = (lr == P_OK || lr == P_MISSING) && !a->failed;
    }
    list_free(&mn.months);
    if (!ok) return archive_posts_free(a), S_DAMAGED;
    *out = a;
    return S_OK;
}

bool archive_posts_has(const archive_posts *a, const char *id) {
    return a->cap && a->slots[post_slot(a, id, len(id))];
}

void archive_posts_free(archive_posts *a) {
    if (!a) return;
    for (size_t i = 0; i < a->cap; i++) p_free(a->slots[i]);
    p_free(a->slots);
    p_free(a);
}

s_result archive_expiry_of(store *s, const message *m, char *const *seen_live, size_t live_count, uint64_t now, expiry *out) {
    return archive_expiry_known(s, m, seen_live, live_count, now, NULL, out);
}

typedef struct {
    char month[8];
    dir_snap snap;
} arch_month_entry;

typedef struct {
    arch_month_entry *items;
    size_t count, cap;
} arch_seen_cache;

static void arch_seen_cache_free(arch_seen_cache *c) {
    for (size_t i = 0; i < c->cap; i++)
        if (c->items[i].month[0]) dir_snap_free(&c->items[i].snap);
    p_free(c->items);
    c->items = NULL, c->count = 0, c->cap = 0;
}

static size_t arch_month_hash(const char month[8]) {
    uint64_t h = 14695981039346656037ull;
    for (size_t i = 0; i < 7 && month[i]; i++) h = (h ^ (unsigned char)month[i]) * 1099511628211ull;
    h ^= h >> 33;
    h *= 0xff51afd7ed558ccdull;
    h ^= h >> 33;
    return (size_t)h;
}

typedef struct {
    dir_snap *snap;
    archive_slot_ctl *ctl;
} arch_seen_gather_ctx;

static bool gather_arch_seen_snap(void *user, const char *name) {
    arch_seen_gather_ctx *ctx = user;
    if (ctx->ctl && !slot_ctl_beat(ctx->ctl)) return false;
    size_t n = len(name);
    if (n > 5 && same(name + n - 5, ".part")) return true;
    const char *dot = name;
    while (*dot && *dot != '.') dot++;
    if (!*dot || !starts(dot + 1, "seen.")) return true;
    return dir_snap_push(ctx->snap, name);
}

/* Cached per-month lookup of archived .seen.* marks for one message: stores months in an O(1) amortized
   open-addressed hash table (<= 50% load factor), lists each archive month at most once per run (renewing `ctl`
   during enumeration and surfacing any vanished/unreadable month as S_DAMAGED), and finds the target ID's marks
   in O(log N) via binary search on the heapsorted month snapshot. */
static s_result arch_seen_cache_marks(arch_seen_cache *c, const char *folder, const char *id,
                                      archive_slot_ctl *ctl,
                                      void (*pause)(void *user, const char *stage), void *pause_user,
                                      str_list *out) {
    char month[8];
    if (!archive_month(id, month)) return S_DAMAGED;
    store tmp = {.folder = folder};
    message am = {0};
    s_result mr = archive_read_message(&tmp, id, &am);
    message_free(&am);
    if (mr != S_OK) return mr;
    arch_month_entry *ent = NULL;
    size_t mh = arch_month_hash(month);
    size_t miss_idx = 0;
    if (c->cap > 0) {
        size_t mask = c->cap - 1;
        for (size_t idx = mh & mask;; idx = (idx + 1) & mask) {
#ifdef HELIO_TEST_HOOKS
            archive_month_cache_cmps++;
#endif
            if (!c->items[idx].month[0]) {
                miss_idx = idx;
                break;
            }
            if (same(c->items[idx].month, month)) {
                ent = &c->items[idx];
                break;
            }
        }
    }
    if (!ent) {
        dir_snap fresh = {0};
        if (pause) pause(pause_user, "before-arch-cache-list");
        arch_seen_gather_ctx gctx = {.snap = &fresh, .ctl = ctl};
        p_result lr = arch_list(folder, month, gather_arch_seen_snap, &gctx, NULL);
        if (ctl && (ctl->expired || ctl->beat_failed)) {
            dir_snap_free(&fresh);
            return ctl->beat_failed ? S_DAMAGED : S_NOTHING;
        }
        if (lr != P_OK || fresh.failed) {
            dir_snap_free(&fresh);
            return S_DAMAGED;
        }
        dir_snap_sort(&fresh);
        bool grew = false;
        if ((c->count + 1) * 2 > c->cap) {
            size_t ncap = c->cap ? c->cap * 2 : 8;
            arch_month_entry *ni = p_alloc(ncap * sizeof *ni);
            if (!ni) {
                dir_snap_free(&fresh);
                return S_DAMAGED;
            }
            for (size_t i = 0; i < ncap; i++) ni[i] = (arch_month_entry){0};
            size_t nmask = ncap - 1;
            for (size_t i = 0; i < c->cap; i++) {
                if (!c->items[i].month[0]) continue;
                size_t idx = arch_month_hash(c->items[i].month) & nmask;
                for (;;) {
#ifdef HELIO_TEST_HOOKS
                    archive_month_cache_cmps++;
#endif
                    if (!ni[idx].month[0]) break;
                    idx = (idx + 1) & nmask;
                }
                ni[idx] = c->items[i];
            }
            p_free(c->items);
            c->items = ni, c->cap = ncap;
            grew = true;
        }
        size_t idx = miss_idx;
        if (grew) {
            size_t mask = c->cap - 1;
            idx = mh & mask;
            for (;;) {
#ifdef HELIO_TEST_HOOKS
                archive_month_cache_cmps++;
#endif
                if (!c->items[idx].month[0]) break;
                idx = (idx + 1) & mask;
            }
        }
        ent = &c->items[idx];
        for (size_t i = 0; i < 8; i++) ent->month[i] = month[i];
        ent->snap = fresh;
        c->count++;
    }
    size_t id_n = len(id);
    size_t low = 0, high = ent->snap.count;
    while (low < high) {
        size_t mid = low + (high - low) / 2;
        const char *cand = ent->snap.buf + ent->snap.offs[mid];
        size_t clen = name_id_len(cand);
        size_t m = clen < id_n ? clen : id_n;
        int ord = 0;
        for (size_t i = 0; i < m && !ord; i++) ord = (unsigned char)cand[i] - (unsigned char)id[i];
        if (!ord && clen != id_n) ord = clen < id_n ? -1 : 1;
        if (ord < 0) low = mid + 1;
        else high = mid;
    }
    for (size_t i = low; i < ent->snap.count; i++) {
        const char *cand = ent->snap.buf + ent->snap.offs[i];
        size_t clen = name_id_len(cand);
        if (!id_same(cand, clen, id, id_n)) break;
        const char *ev = cand + clen + 1;
        arch_at ap = {0};
        arch_at_of(&ap, folder, month, id, ev);
        char *sd = NULL;
        size_t sl = 0;
        p_result sr = ap.name.failed ? P_FAILED : arch_read(&ap, MOST_FILE, &sd, &sl);
        arch_at_free(&ap);
        bool ok = sr == P_OK && store_valid_seen_event(ev) && sl == len(ARCHIVE_SEEN) && same(sd, ARCHIVE_SEEN);
        p_free(sd);
        if (!ok || !list_push(out, ev, len(ev))) return S_DAMAGED;
    }
    return S_OK;
}

static bool arch_post_exists(const char *folder, const char *id) {
    char month[8];
    if (!archive_month(id, month)) return false;
    arch_at ap = {0};
    arch_at_of(&ap, folder, month, id, "post");
    char *data = NULL;
    size_t length = 0;
    p_result r = ap.name.failed ? P_FAILED : arch_read(&ap, MOST_FILE, &data, &length);
    p_free(data);
    arch_at_free(&ap);
    return r != P_MISSING;
}

static s_result archive_expiry_ex(store *s, const message *m, char *const *seen_live, size_t live_count, uint64_t now,
                                  const archive_posts *known, arch_seen_cache *acache, archive_slot_ctl *ctl,
                                  void (*cache_pause)(void *user, const char *stage), void *cache_pause_user,
                                  expiry *out) {
    *out = EXPIRY_NOT_YET;
    if (archive_expiry(m, seen_live, live_count, NULL, 0, now) == EXPIRY_NOT_YET) return S_OK;
    size_t to_n = len(m->to);
    bool to_all = to_n > 4 && same(m->to + to_n - 4, "/all");
    life_list l = {.repository = m->repository ? m->repository : ""};
    if (to_all) { /* read even when nobody has seen it, so an unreadable audience is always damage */
        /* A message for one repository is waited for by the heartbeats in that repository, never the merged row. */
        p_result r = *l.repository ? place_lane_sessions_repo(s, NULL, l.repository, life_each, &l) : place_each_session(s, life_each, &l);
        if (r == P_MISSING) l.count = 0;
        else if (r != P_OK || l.failed) {
            life_list_free(&l);
            s->why = "the sessions cannot be read, so who should see it is not known";
            return S_DAMAGED;
        }
    }
    expiry live_e = archive_expiry(m, seen_live, live_count, l.items, l.count, now);
    if (live_e == EXPIRY_READY) {
        *out = EXPIRY_READY;
        life_list_free(&l);
        return S_OK;
    }
    /* Only check archived marks when live marks did not already satisfy expiry AND an archive copy of the post exists. */
    if ((known && !archive_posts_has(known, m->id)) || (!known && !arch_post_exists(s->folder, m->id))) {
        *out = live_e;
        life_list_free(&l);
        return S_OK;
    }
    str_list all = {0};
    for (size_t i = 0; i < live_count; i++) list_push(&all, seen_live[i], len(seen_live[i]));
    s_result ar = all.failed ? S_DAMAGED
        : (acache ? arch_seen_cache_marks(acache, s->folder, m->id, ctl, cache_pause, cache_pause_user, &all)
                  : archived_marks(s->folder, m->id, &all));
    if (ar == S_DAMAGED) {
        life_list_free(&l);
        list_free(&all);
        s->why = "a seen mark in the archive cannot be read";
        return S_DAMAGED;
    }
    if (ctl && ctl->expired) {
        *out = EXPIRY_HELD;
        life_list_free(&l);
        list_free(&all);
        return S_OK;
    }
    *out = archive_expiry(m, all.items, all.count, l.items, l.count, now);
    life_list_free(&l);
    list_free(&all);
    return S_OK;
}

s_result archive_expiry_known(store *s, const message *m, char *const *seen_live, size_t live_count, uint64_t now,
                              const archive_posts *known, expiry *out) {
    return archive_expiry_ex(s, m, seen_live, live_count, now, known, NULL, NULL, NULL, NULL, out);
}

static bool marks_cover_lane(const str_list *marks, const char *lane, const char *for_s) {
    for (size_t i = 0; i < marks->count; i++) {
        char mlane[72];
        const char *rest = NULL;
        if (!seen_mark_lane(marks->items[i], mlane, &rest) || *rest == '~' || !same(mlane, lane)) continue;
        if (!*for_s) return true;
        text want = {0};
        bool match = store_seen_event_name(&want, (actor){.lane = lane, .session = for_s}) && same(want.data, marks->items[i]);
        text_free(&want);
        if (match) return true;
    }
    return false;
}

/* Direct O(1) probe of one seen mark (live then archive), avoiding full directory listings per broadcast. */
static s_result probe_seen_mark(const char *folder, const char *id, const char *month, bool has_month,
                                const char *ev, str_list *out, bool *found_out) {
    *found_out = false;
    text lp = {0};
    live_path(folder, &lp, id, ev);
    char *sd = NULL;
    size_t sl = 0;
    p_result sr = lp.failed ? P_FAILED : p_read(lp.data, MOST_FILE, &sd, &sl);
    text_free(&lp);
    if (sr == P_OK) {
        bool ok = store_valid_seen_event(ev) && sl == len(ARCHIVE_SEEN) && same(sd, ARCHIVE_SEEN);
        p_free(sd);
        if (!ok || !list_push(out, ev, len(ev))) return S_DAMAGED;
        *found_out = true;
        return S_OK;
    }
    p_free(sd);
    if (sr != P_MISSING) return S_DAMAGED;
    if (!has_month) return S_OK;
    arch_at ap = {0};
    arch_at_of(&ap, folder, month, id, ev);
    sd = NULL, sl = 0;
    sr = ap.name.failed ? P_FAILED : arch_read(&ap, MOST_FILE, &sd, &sl);
    arch_at_free(&ap);
    if (sr == P_OK) {
        bool ok = store_valid_seen_event(ev) && sl == len(ARCHIVE_SEEN) && same(sd, ARCHIVE_SEEN);
        p_free(sd);
        if (!ok || !list_push(out, ev, len(ev))) return S_DAMAGED;
        *found_out = true;
        return S_OK;
    }
    p_free(sd);
    return sr == P_MISSING ? S_OK : S_DAMAGED;
}

/* The decision just before the removal. For a broadcast the heartbeats are listed first and any uncovered lane's
   seen mark is probed directly (live then archived) in O(1), with no per-broadcast directory scan. A lane
   message has no listing; its marks only grow, so the marks read first still hold. */
static s_result last_decision(store *s, const message *m, const str_list *first, uint64_t now,
                              arch_seen_cache *acache, archive_slot_ctl *ctl, expiry *out) {
    size_t to_n = len(m->to);
    if (!(to_n > 4 && same(m->to + to_n - 4, "/all")))
        return archive_expiry_ex(s, m, first->items, first->count, now, NULL, acache, ctl, s->pause, s->pause_user, out);
    life_list l = {.repository = m->repository ? m->repository : ""};
    p_result lr = *l.repository ? place_lane_sessions_repo(s, NULL, l.repository, life_each, &l) : place_each_session(s, life_each, &l);
    if (lr == P_MISSING) l.count = 0;
    else if (lr != P_OK || l.failed) {
        life_list_free(&l);
        s->why = "the sessions cannot be read, so who should see it is not known";
        return S_DAMAGED;
    }
    str_list marks = {0};
    s_result r = S_OK;
    for (size_t i = 0; r == S_OK && i < first->count; i++)
        if (!list_push(&marks, first->items[i], len(first->items[i]))) r = S_DAMAGED;
    uint64_t sent = message_time(m);
    const char *for_s = m->for_session ? m->for_session : "";
    char month[8];
    bool has_month = archive_month(m->id, month);
    for (size_t k = 0; r == S_OK && k < l.count; k++) {
        if (l.items[k].when < sent || !all_reaches(m, l.items[k].lane)) continue;
        if (marks_cover_lane(&marks, l.items[k].lane, for_s)) continue;
        bool found = false;
        if (!*for_s) {
            text ev = {0};
            if (!store_seen_event_name(&ev, (actor){.lane = l.items[k].lane, .session = ""})) r = S_DAMAGED;
            else r = probe_seen_mark(s->folder, m->id, month, has_month, ev.data, &marks, &found);
            text_free(&ev);
        }
        const char *sess = *for_s ? for_s : (l.sessions[k] ? l.sessions[k] : "");
        if (r == S_OK && !found && *sess) {
            text ev = {0};
            if (!store_seen_event_name(&ev, (actor){.lane = l.items[k].lane, .session = sess})) r = S_DAMAGED;
            else r = probe_seen_mark(s->folder, m->id, month, has_month, ev.data, &marks, &found);
            text_free(&ev);
        }
    }
    if (r == S_OK) {
        expiry e = archive_expiry(m, marks.items, marks.count, l.items, l.count, now);
        /* Recovery case (killed keyed retry restored a live duplicate of an already-archived broadcast whose only
           qualifying seen mark lives in archive/<month>/ with no qualifying current heartbeat): load archived marks. */
        if (e == EXPIRY_HELD && arch_post_exists(s->folder, m->id)) {
            s_result ar = acache ? arch_seen_cache_marks(acache, s->folder, m->id, ctl, s->pause, s->pause_user, &marks)
                                 : archived_marks(s->folder, m->id, &marks);
            if (ar == S_DAMAGED) r = S_DAMAGED;
            else if (ctl && ctl->expired) e = EXPIRY_HELD;
            else e = archive_expiry(m, marks.items, marks.count, l.items, l.count, now);
        }
        if (r == S_OK) *out = e;
    }
    if (r != S_OK) s->why = "a seen mark cannot be read";
    list_free(&marks);
    life_list_free(&l);
    return r;
}

static const uint64_t SLOT_STALE_US = 60ull * 1000000ull;
static const uint64_t SLOT_BEAT_US = 15ull * 1000000ull;

static void add_slot_gen(text *out, const char *sdir, const char *day, const char *kind, unsigned slot, unsigned gen) {
    add(out, sdir), add(out, "/"), add(out, day), add(out, kind), add_number(out, slot, 0);
    if (gen > 0) add(out, "."), add_number(out, gen, 0);
}

static bool slot_ctl_write(archive_slot_ctl *ctl, uint64_t now) {
    uint64_t prev_beat = ctl->last_beat;
    text body = {0}, u = {0};
    add_number(&body, now, 0), add(&body, "\n");
    add(&u, ctl->unique), add(&u, "."), add_number(&u, ctl->seq++, 0);
    bool fail = body.failed || u.failed;
    p_result wr = fail ? P_FAILED : P_OK;
    if (!fail) {
        ctl->beat_writes++;
#ifdef HELIO_TEST_HOOKS
        if (archive_fail_slot_beat || (archive_fail_slot_beat_after && ctl->beat_writes >= archive_fail_slot_beat_after))
            wr = P_FAILED;
        else
            wr = p_write(ctl->slot_path, body.data, body.length, true, u.data);
#else
        wr = p_write(ctl->slot_path, body.data, body.length, true, u.data);
#endif
    }
    text_free(&body), text_free(&u);
    if (wr != P_OK) {
        ctl->beat_failed = true;
        set_fail_kind(ctl->kind_out, (fail || p_oom()) ? ARCHIVE_FAIL_OOM : ARCHIVE_FAIL_WRITE);
        return false;
    }
    if (ctl->pause) ctl->pause(ctl->pause_user, "during-slot-beat");
    uint64_t after = p_now();
    /* A renewal is only valid if it completes within [day_start, day_end) and before the previous lease deadline. */
    if (after < ctl->day_start || after >= ctl->day_end || (after > prev_beat && after - prev_beat >= SLOT_STALE_US)) {
        ctl->expired = true;
        return false;
    }
    ctl->last_beat = now;
    return true;
}

static bool slot_ctl_beat(archive_slot_ctl *ctl) {
    if (!ctl) return true;
    if (ctl->expired || ctl->beat_failed) return false;
    uint64_t now = p_now();
    if (now < ctl->day_start || now >= ctl->day_end || (now > ctl->last_beat && now - ctl->last_beat >= SLOT_STALE_US)) {
        ctl->expired = true;
        return false;
    }
    if (ctl->mark_path) {
        uint64_t mt = 0;
        p_result mr = p_file_mtime(ctl->mark_path, &mt);
        if (mr == P_OK) {
            p_result sr = p_sync(ctl->mark_path);
            if (sr == P_OK) {
                ctl->expired = true;
                return false;
            }
            if (sr != P_MISSING) {
                ctl->beat_failed = true;
                set_fail_kind(ctl->kind_out, p_oom() ? ARCHIVE_FAIL_OOM : ARCHIVE_FAIL_WRITE);
                return false;
            }
        } else if (mr != P_MISSING) {
            ctl->beat_failed = true;
            set_fail_kind(ctl->kind_out, p_oom() ? ARCHIVE_FAIL_OOM : ARCHIVE_FAIL_READ);
            return false;
        }
    }
    if (now > ctl->last_beat && now - ctl->last_beat >= SLOT_BEAT_US) {
        return slot_ctl_write(ctl, now);
    }
    return true;
}

static uint64_t slot_unlink_deadline(const archive_slot_ctl *ctl) {
    if (!ctl) return 0;
    uint64_t d = ctl->day_end;
    uint64_t lease = ctl->last_beat + SLOT_STALE_US;
    return lease < d ? lease : d;
}

static bool slot_ctl_before_unlink(archive_slot_ctl *ctl) {
    if (!ctl) return true;
    if (!slot_ctl_beat(ctl)) return false;
    ctl->spent = true;
    return true;
}

static bool parse_slot_file(const char *sd, size_t sl, uint64_t *ts_out) {
    *ts_out = 0;
    if (!sd || sl < 2 || sd[sl - 1] != '\n') return false;
    uint64_t sts = 0;
    size_t i = 0;
    while (i < sl && sd[i] >= '0' && sd[i] <= '9') {
        uint64_t d = (uint64_t)(sd[i] - '0');
        if (sts > (UINT64_MAX - d) / 10) return false;
        sts = sts * 10 + d;
        i++;
    }
    if (i == 0 || sts == 0) return false;
    if (i + 1 == sl && sd[i] == '\n') {
        *ts_out = sts;
        return true;
    }
    if (i + 3 == sl && sd[i] == ' ' && (sd[i + 1] == '0' || sd[i + 1] == '1') && sd[i + 2] == '\n') {
        *ts_out = sts;
        return true;
    }
    return false;
}

/* Moves a heads-up, finding or answer that is ready: its seen marks are read and checked, who should see it is
   decided again from them and the heartbeats on every attempt, then the post and the marks are copied before the
   post is removed. An archived copy beside the live post is an unfinished move and stays while it is held. */
static s_result move_non_job(const char *folder, batch_item *it, const message *m, const char *post_path, uint64_t now,
                             text *report, archive_fail_kind *kind_out, archive_slot_ctl *ctl,
                             arch_seen_cache *acache,
                             void (*pause)(void *user, const char *stage), void *pause_user) {
    const char *why = NULL;
    /* A young message is decided by its age alone: its marks are not read, so their damage is check's to name. */
    if (archive_expiry(m, NULL, 0, NULL, 0, now) == EXPIRY_NOT_YET) return S_NOTHING;
    if (it->links.count > 0 || it->landed.count > 0) {
        add_report(report, it->id, "a message that is not a job has steps or landed marks");
        set_fail_kind(kind_out, ARCHIVE_FAIL_DAMAGED);
        return S_DAMAGED;
    }
    str_list present = {0};
    for (size_t i = 0; i < it->seen.count; i++) {
        text sp = {0};
        live_path(folder, &sp, it->id, it->seen.items[i]);
        char *sd = NULL;
        size_t sl = 0;
        p_result sr = sp.failed ? P_FAILED : p_read(sp.data, MOST_FILE, &sd, &sl);
        bool sp_failed = sp.failed;
        text_free(&sp);
        if (sr == P_MISSING) continue;
        bool ok_seen = sr == P_OK && store_valid_seen_event(it->seen.items[i]) && sl == len(ARCHIVE_SEEN) && same(sd, ARCHIVE_SEEN);
        p_free(sd);
        if (!ok_seen || !list_push(&present, it->seen.items[i], len(it->seen.items[i]))) {
            list_free(&present);
            bool oom = ok_seen || sp_failed || p_oom();
            add_report(report, it->id, ok_seen ? "out of memory" : sr == P_OK ? "a seen mark is damaged" : "a seen mark cannot be read");
            set_fail_kind(kind_out, oom ? ARCHIVE_FAIL_OOM : sr == P_OK ? ARCHIVE_FAIL_DAMAGED : ARCHIVE_FAIL_READ);
            return S_DAMAGED;
        }
    }
    store tmp = {.folder = folder};
    expiry e = EXPIRY_NOT_YET;
    s_result er = archive_expiry_ex(&tmp, m, present.items, present.count, now, NULL, acache, ctl, pause, pause_user, &e);
    if (er != S_OK || e != EXPIRY_READY) {
        list_free(&present);
        if (er == S_OK) return S_NOTHING;
        add_report(report, it->id, tmp.why);
        set_fail_kind(kind_out, p_oom() ? ARCHIVE_FAIL_OOM : ARCHIVE_FAIL_READ);
        return S_DAMAGED;
    }
    if (!ensure_archive_month(folder, it->month)) {
        list_free(&present);
        add_report(report, it->id, "archive folder cannot be created");
        set_fail_kind(kind_out, p_oom() ? ARCHIVE_FAIL_OOM : ARCHIVE_FAIL_WRITE);
        return S_DAMAGED;
    }
    arch_at dst_post = {0};
    arch_at_of(&dst_post, folder, it->month, it->id, "post");
    if (pause) pause(pause_user, "before-copy-post");
    bool oom_post = dst_post.name.failed;
    s_result cr = oom_post ? (why = "out of memory", set_fail_kind(kind_out, ARCHIVE_FAIL_OOM), S_DAMAGED)
                           : copy_durable(post_path, &dst_post, &why, kind_out);
    arch_at_free(&dst_post);
    if (cr == S_DAMAGED) {
        list_free(&present);
        add_report(report, it->id, why);
        return S_DAMAGED;
    }
    if (pause) pause(pause_user, "after-copy-post");
    text target_seen = {0};
    bool has_target_seen = m->for_session && *m->for_session && !is_job(m) && store_seen_event_name(&target_seen, (actor){.lane = m->to, .session = m->for_session});
    for (size_t i = 0; i < present.count; i++) {
        text ssrc = {0};
        arch_at sdst = {0};
        live_path(folder, &ssrc, it->id, present.items[i]);
        arch_at_of(&sdst, folder, it->month, it->id, present.items[i]);
        if (ssrc.failed || !archive_preserve_seen_event(folder, it->id, present.items[i], ssrc.data)
            || (has_target_seen && same(present.items[i], target_seen.data)
                && !archive_preserve_seen_time(folder, it->id, ssrc.data))) {
            text_free(&ssrc), arch_at_free(&sdst), text_free(&target_seen);
            list_free(&present);
            add_report(report, it->id, "the feed history cannot be written");
            set_fail_kind(kind_out, ARCHIVE_FAIL_WRITE);
            return S_DAMAGED;
        }
        if (pause) pause(pause_user, "before-copy-seen");
        /* A mark that vanished meanwhile was moved by a peer archiver: copy_durable finds its copy (S_NOTHING). */
        bool oom_seen = ssrc.failed || sdst.name.failed;
        s_result sr = oom_seen ? (why = "out of memory", set_fail_kind(kind_out, ARCHIVE_FAIL_OOM), S_DAMAGED)
                               : copy_durable(ssrc.data, &sdst, &why, kind_out);
        text_free(&ssrc), arch_at_free(&sdst);
        if (sr == S_DAMAGED) {
            text_free(&target_seen);
            list_free(&present);
            add_report(report, it->id, why);
            return S_DAMAGED;
        }
    }
    text_free(&target_seen);
    if (pause) pause(pause_user, "before-remove-post");
    /* Who should see it is taken here, from this last listing of sessions/ before the removal: a lane whose record
       is not in it is after the cutoff (D01 T01 §12), and nothing is put back after the removal. The copy beside a
       live post is an unfinished move, decided again by the next run. */
    store last = {.folder = folder, .pause = pause, .pause_user = pause_user}; /* its listing pauses at sessions-after-list */
    er = last_decision(&last, m, &present, now, acache, ctl, &e);
    tmp.why = last.why;
    if (er != S_OK || e != EXPIRY_READY) {
        list_free(&present);
        if (er == S_OK) return S_NOTHING;
        add_report(report, it->id, tmp.why);
        set_fail_kind(kind_out, p_oom() ? ARCHIVE_FAIL_OOM : ARCHIVE_FAIL_READ);
        return S_DAMAGED;
    }
    if (pause) pause(pause_user, "before-unlink-post");
    bool was_spent = ctl ? ctl->spent : false;
    if (!slot_ctl_before_unlink(ctl)) {
        list_free(&present);
        return ctl && ctl->expired ? S_NOTHING : S_DAMAGED;
    }
    p_result rm_post = remove_post_exclusive(post_path, ctl ? ctl->day_start : 0, slot_unlink_deadline(ctl));
    if (rm_post == P_EXPIRED) {
        list_free(&present);
        if (ctl) {
            ctl->spent = was_spent;
            ctl->expired = true;
        }
        return S_NOTHING;
    }
    if (rm_post == P_MISSING && ctl) ctl->spent = was_spent;
    if (rm_post != P_OK && rm_post != P_MISSING) {
        if (ctl) ctl->ambiguous_unlink = true;
        list_free(&present);
        add_report(report, it->id, "the post could not be removed");
        set_fail_kind(kind_out, ARCHIVE_FAIL_WRITE);
        return S_DAMAGED;
    }
    list_free(&present);
    if (pause) pause(pause_user, "after-remove-post");
    it->arch_links = 0;
    it->non_job = true;
    it->post_removed = true;
    it->did_unlink = (rm_post == P_OK);
    it->peer_moved = (rm_post == P_MISSING);
    return S_OK;
}

/* Prepares and copies one item (and removes its live .post). Leaves live tail sweep for the single batch pass! */
static s_result copy_and_unlink_post(const char *folder, batch_item *it, uint64_t now,
                                     text *report, archive_fail_kind *kind_out, archive_slot_ctl *ctl,
                                     arch_seen_cache *acache,
                                     void (*pause)(void *user, const char *stage), void *pause_user) {
    const char *why = NULL;
    if (!valid_id(it->id)) {
        add_report(report, it->id, "that is not a message id");
        set_fail_kind(kind_out, ARCHIVE_FAIL_DAMAGED);
        return S_DAMAGED;
    }
    if (!archive_month(it->id, it->month)) {
        add_report(report, it->id, "the message id has no valid date");
        set_fail_kind(kind_out, ARCHIVE_FAIL_DAMAGED);
        return S_DAMAGED;
    }
    text post_p = {0};
    live_path(folder, &post_p, it->id, "post");
    char *pdata = NULL;
    size_t plen = 0;
    p_result pr = post_p.failed ? P_FAILED : p_read(post_p.data, MOST_FILE, &pdata, &plen);
    if (pr == P_MISSING) {
        text_free(&post_p);
        unsigned alinks = 0;
        bool non_job = false;
        s_result tr = archive_has_closed(folder, it->id, &alinks, &non_job);
        if (tr != S_OK) {
            /* Live link/seen/rm.part without live post and without a validated archived terminal job is genuine damage!
               An ordinary <id>.post.<u >.part without an archived job is a live store_post in flight and is ignored. */
            bool has_rm_part = false;
            for (size_t i = 0; i < it->rm_parts.count; i++)
                if (is_rm_part(it->rm_parts.items[i], len(it->rm_parts.items[i]))) has_rm_part = true;
            if (tr == S_DAMAGED || it->links.count > 0 || it->seen.count > 0 || it->landed.count > 0 || has_rm_part) {
                add_report(report, it->id, tr == S_DAMAGED ? "archived terminal chain is damaged or incomplete" : "orphan event without post");
                set_fail_kind(kind_out, p_oom() ? ARCHIVE_FAIL_OOM : ARCHIVE_FAIL_DAMAGED);
                return S_DAMAGED;
            }
            return S_NOTHING;
        }
        if (!ensure_archive_month(folder, it->month)) {
            add_report(report, it->id, "archive folder cannot be created");
            set_fail_kind(kind_out, p_oom() ? ARCHIVE_FAIL_OOM : ARCHIVE_FAIL_WRITE);
            return S_DAMAGED;
        }
        it->arch_links = alinks;
        it->non_job = non_job;
        it->peer_moved = true;
        it->post_removed = true;
        return S_OK;
    }
    if (pr != P_OK) {
        bool pf = post_p.failed;
        text_free(&post_p);
        add_report(report, it->id, "the message cannot be read");
        set_fail_kind(kind_out, (pf || p_oom()) ? ARCHIVE_FAIL_OOM : ARCHIVE_FAIL_READ);
        return S_DAMAGED;
    }
    /* If an archived terminal copy ALREADY exists (e.g. a killed keyed retry left a duplicate live post,
       or an earlier archive run stopped after publishing terminal links), verify and flush the archived post,
       every live step, and every live seen mark BEFORE removing the live post. */
    unsigned existing_links = 0;
    if (archive_has_terminal_job(folder, it->id, &existing_links) == S_OK) {
        if (!ensure_archive_month(folder, it->month)) {
            p_free(pdata);
            text_free(&post_p);
            add_report(report, it->id, "archive folder cannot be created");
            set_fail_kind(kind_out, p_oom() ? ARCHIVE_FAIL_OOM : ARCHIVE_FAIL_WRITE);
            return S_DAMAGED;
        }
        arch_at dst_post = {0};
        arch_at_of(&dst_post, folder, it->month, it->id, "post");
        char *adata = NULL;
        size_t alen = 0;
        p_result ar = dst_post.name.failed ? P_FAILED : arch_read(&dst_post, MOST_FILE, &adata, &alen);
        bool equal = ar == P_OK && alen == plen;
        for (size_t k = 0; equal && k < plen; k++) equal = adata[k] == pdata[k];
        p_free(adata);
        p_free(pdata);
        if (!equal) {
            bool df = dst_post.name.failed;
            arch_at_free(&dst_post), text_free(&post_p);
            add_report(report, it->id, "archive copy differs from live file");
            set_fail_kind(kind_out, (df || p_oom()) ? ARCHIVE_FAIL_OOM : ARCHIVE_FAIL_DAMAGED);
            return S_DAMAGED;
        }
        if (arch_sync(&dst_post) != P_OK) {
            arch_at_free(&dst_post), text_free(&post_p);
            add_report(report, it->id, "an archive copy cannot be flushed");
            set_fail_kind(kind_out, ARCHIVE_FAIL_WRITE);
            return S_DAMAGED;
        }
        arch_at_free(&dst_post);
        /* Verify, copy, and flush every remaining live step BEFORE unlinking the live post. */
        for (size_t i = 0; i < it->links.count; i++) {
            text src = {0};
            arch_at dst = {0};
            live_path(folder, &src, it->id, it->links.items[i]);
            arch_at_of(&dst, folder, it->month, it->id, it->links.items[i]);
            bool oom_s = src.failed || dst.name.failed;
            s_result cr = oom_s ? (set_fail_kind(kind_out, ARCHIVE_FAIL_OOM), S_DAMAGED)
                                : copy_durable(src.data, &dst, &why, kind_out);
            text_free(&src), arch_at_free(&dst);
            if (cr == S_DAMAGED) {
                text_free(&post_p);
                add_report(report, it->id, why ? why : "an archive step cannot be preserved");
                return S_DAMAGED;
            }
        }
        /* Validate, copy, and flush every remaining live seen mark BEFORE unlinking the live post. */
        for (size_t i = 0; i < it->seen.count; i++) {
            text src = {0};
            arch_at dst = {0};
            live_path(folder, &src, it->id, it->seen.items[i]);
            char *sd = NULL;
            size_t sl = 0;
            p_result sr = src.failed ? P_FAILED : p_read(src.data, MOST_FILE, &sd, &sl);
            if (sr == P_MISSING) {
                text_free(&src);
                continue;
            }
            bool ok_seen = sr == P_OK && store_valid_seen_event(it->seen.items[i]) && sl == len(ARCHIVE_SEEN) && same(sd, ARCHIVE_SEEN);
            p_free(sd);
            if (!ok_seen) {
                bool sf = src.failed;
                text_free(&src), text_free(&post_p);
                add_report(report, it->id, "a seen mark is damaged");
                set_fail_kind(kind_out, (sf || p_oom()) ? ARCHIVE_FAIL_OOM : sr == P_OK ? ARCHIVE_FAIL_DAMAGED : ARCHIVE_FAIL_READ);
                return S_DAMAGED;
            }
            arch_at_of(&dst, folder, it->month, it->id, it->seen.items[i]);
            bool oom_d = dst.name.failed;
            s_result cr = oom_d ? (set_fail_kind(kind_out, ARCHIVE_FAIL_OOM), S_DAMAGED)
                                : copy_durable(src.data, &dst, &why, kind_out);
            text_free(&src), arch_at_free(&dst);
            if (cr == S_DAMAGED) {
                text_free(&post_p);
                add_report(report, it->id, why ? why : "a seen mark cannot be preserved");
                return S_DAMAGED;
            }
        }
        /* Validate, copy, and flush every remaining live landed mark BEFORE unlinking the live post. */
        for (size_t i = 0; i < it->landed.count; i++) {
            const char *ev = it->landed.items[i];
            text src = {0};
            arch_at dst = {0};
            live_path(folder, &src, it->id, ev);
            char *ld = NULL;
            size_t ll = 0;
            p_result lr = src.failed ? P_FAILED : p_read(src.data, MOST_FILE, &ld, &ll);
            if (lr == P_MISSING) {
                text_free(&src);
                continue;
            }
            bool ok_landed = lr == P_OK && store_valid_landed_event(ev) && store_valid_landed_payload(ld, ll, ev + 7);
            p_free(ld);
            if (!ok_landed) {
                bool sf = src.failed;
                text_free(&src), text_free(&post_p);
                add_report(report, it->id, "a landed mark is damaged");
                set_fail_kind(kind_out, (sf || p_oom()) ? ARCHIVE_FAIL_OOM : lr == P_OK ? ARCHIVE_FAIL_DAMAGED : ARCHIVE_FAIL_READ);
                return S_DAMAGED;
            }
            arch_at_of(&dst, folder, it->month, it->id, ev);
            bool oom_d = dst.name.failed;
            s_result cr = oom_d ? (set_fail_kind(kind_out, ARCHIVE_FAIL_OOM), S_DAMAGED)
                                : copy_durable(src.data, &dst, &why, kind_out);
            text_free(&src), arch_at_free(&dst);
            if (cr == S_DAMAGED) {
                text_free(&post_p);
                add_report(report, it->id, why ? why : "a landed mark cannot be preserved");
                return S_DAMAGED;
            }
        }
        bool was_spent = ctl ? ctl->spent : false;
        if (!slot_ctl_before_unlink(ctl)) {
            text_free(&post_p);
            return ctl && ctl->expired ? S_NOTHING : S_DAMAGED;
        }
        p_result rm_post = remove_post_exclusive(post_p.data, ctl ? ctl->day_start : 0, slot_unlink_deadline(ctl));
        text_free(&post_p);
        if (rm_post == P_EXPIRED) {
            if (ctl) {
                ctl->spent = was_spent;
                ctl->expired = true;
            }
            return S_NOTHING;
        }
        if (rm_post == P_MISSING && ctl) ctl->spent = was_spent;
        if (rm_post != P_OK && rm_post != P_MISSING) {
            if (ctl) ctl->ambiguous_unlink = true;
            add_report(report, it->id, "the post could not be removed");
            set_fail_kind(kind_out, ARCHIVE_FAIL_WRITE);
            return S_DAMAGED;
        }
        it->peer_moved = (rm_post == P_MISSING);
        it->arch_links = existing_links;
        it->post_removed = true;
        it->did_unlink = (rm_post == P_OK);
        return S_OK;
    }
    message m = {0};
    if (store_parse_post(pdata, plen, it->id, &m, &why) != S_OK) {
        text_free(&post_p);
        add_report(report, it->id, why);
        set_fail_kind(kind_out, p_oom() ? ARCHIVE_FAIL_OOM : ARCHIVE_FAIL_DAMAGED);
        return S_DAMAGED;
    }
    if (!is_job(&m)) {
        s_result nr = move_non_job(folder, it, &m, post_p.data, now, report, kind_out, ctl, acache, pause, pause_user);
        message_free(&m);
        text_free(&post_p);
        return nr;
    }

    /* Build mini.names from the single batch scan (zero extra p_list calls!). */
    str_list link_names = {0};
    for (size_t i = 0; i < it->links.count; i++) {
        text full = {0};
        add(&full, it->id), add(&full, "."), add(&full, it->links.items[i]);
        if (full.failed || !list_push(&link_names, full.data, full.length)) link_names.failed = true;
        text_free(&full);
    }
    if (link_names.failed) {
        list_free(&link_names);
        message_free(&m);
        text_free(&post_p);
        add_report(report, it->id, "out of memory");
        set_fail_kind(kind_out, ARCHIVE_FAIL_OOM);
        return S_DAMAGED;
    }
    sort_list(&link_names);
    store mini = {.folder = folder, .names = link_names.items, .count = link_names.count};
    job j = {0};
    s_result jr = store_job(&mini, &m, &j);
    list_free(&link_names);
    if (jr == S_REFUSED) {
        message_free(&m);
        text_free(&post_p);
        it->peer_moved = true;
        return S_OK;
    }
    if (jr != S_OK) {
        message_free(&m);
        text_free(&post_p);
        add_report(report, it->id, mini.why ? mini.why : "a step of this job is damaged");
        set_fail_kind(kind_out, p_oom() ? ARCHIVE_FAIL_OOM : ARCHIVE_FAIL_DAMAGED);
        return S_DAMAGED;
    }
    if ((j.state != DONE && j.state != REFUSED) || j.when > now || now - j.when < ARCHIVE_AGE_US) {
        message_free(&m);
        text_free(&post_p);
        return S_NOTHING;
    }

    /* Validate all live seen marks before copying anything. */
    for (size_t i = 0; i < it->seen.count; i++) {
        text sp = {0};
        live_path(folder, &sp, it->id, it->seen.items[i]);
        char *sd = NULL;
        size_t sl = 0;
        p_result sr = sp.failed ? P_FAILED : p_read(sp.data, MOST_FILE, &sd, &sl);
        bool sf = sp.failed;
        text_free(&sp);
        if (sr == P_MISSING) continue;
        bool ok_seen = sr == P_OK && store_valid_seen_event(it->seen.items[i]) && sl == len(ARCHIVE_SEEN) && same(sd, ARCHIVE_SEEN);
        p_free(sd);
        if (!ok_seen) {
            message_free(&m);
            text_free(&post_p);
            add_report(report, it->id, "a seen mark is damaged");
            set_fail_kind(kind_out, (sf || p_oom()) ? ARCHIVE_FAIL_OOM : sr == P_OK ? ARCHIVE_FAIL_DAMAGED : ARCHIVE_FAIL_READ);
            return S_DAMAGED;
        }
    }
    /* Validate all live landed marks before copying anything. */
    for (size_t i = 0; i < it->landed.count; i++) {
        const char *ev = it->landed.items[i];
        text lp = {0};
        live_path(folder, &lp, it->id, ev);
        char *ld = NULL;
        size_t ll = 0;
        p_result lr = lp.failed ? P_FAILED : p_read(lp.data, MOST_FILE, &ld, &ll);
        bool lf = lp.failed;
        text_free(&lp);
        if (lr == P_MISSING) continue;
        bool ok_landed = lr == P_OK && store_valid_landed_event(ev) && store_valid_landed_payload(ld, ll, ev + 7);
        p_free(ld);
        if (!ok_landed) {
            message_free(&m);
            text_free(&post_p);
            add_report(report, it->id, "a landed mark is damaged");
            set_fail_kind(kind_out, (lf || p_oom()) ? ARCHIVE_FAIL_OOM : lr == P_OK ? ARCHIVE_FAIL_DAMAGED : ARCHIVE_FAIL_READ);
            return S_DAMAGED;
        }
    }

    if (!ensure_archive_month(folder, it->month)) {
        message_free(&m);
        text_free(&post_p);
        add_report(report, it->id, "archive folder cannot be created");
        set_fail_kind(kind_out, p_oom() ? ARCHIVE_FAIL_OOM : ARCHIVE_FAIL_WRITE);
        return S_DAMAGED;
    }

    /* Copy post, steps, and seen marks to archive/<YYYY-MM>/ before removing anything. */
    arch_at dst_post = {0};
    arch_at_of(&dst_post, folder, it->month, it->id, "post");
    if (pause) pause(pause_user, "before-copy-post");
    bool oom_dp = dst_post.name.failed;
    s_result cr = oom_dp ? (why = "out of memory", set_fail_kind(kind_out, ARCHIVE_FAIL_OOM), S_DAMAGED)
                         : copy_durable(post_p.data, &dst_post, &why, kind_out);
    arch_at_free(&dst_post);
    if (cr == S_DAMAGED) {
        message_free(&m);
        text_free(&post_p);
        add_report(report, it->id, why);
        return S_DAMAGED;
    }
    if (pause) pause(pause_user, "after-copy-post");

    for (unsigned k = 0; k < j.links; k++) {
        text lnm = {0}, lsrc = {0};
        arch_at ldst = {0};
        link_suffix(&lnm, k);
        if (!lnm.failed) {
            live_path(folder, &lsrc, it->id, lnm.data);
            arch_at_of(&ldst, folder, it->month, it->id, lnm.data);
        }
        if (pause) pause(pause_user, "before-copy-link");
        bool oom_l = lnm.failed || lsrc.failed || ldst.name.failed;
        s_result lr = oom_l ? (why = "out of memory", set_fail_kind(kind_out, ARCHIVE_FAIL_OOM), S_DAMAGED)
                            : copy_durable(lsrc.data, &ldst, &why, kind_out);
        text_free(&lnm), text_free(&lsrc), arch_at_free(&ldst);
        if (lr == S_DAMAGED) {
            message_free(&m);
            text_free(&post_p);
            add_report(report, it->id, why);
            return S_DAMAGED;
        }
    }
    if (pause) pause(pause_user, "after-copy-links");

    for (size_t i = 0; i < it->seen.count; i++) {
        text ssrc = {0};
        arch_at sdst = {0};
        live_path(folder, &ssrc, it->id, it->seen.items[i]);
        arch_at_of(&sdst, folder, it->month, it->id, it->seen.items[i]);
        if (ssrc.failed || !archive_preserve_seen_event(folder, it->id, it->seen.items[i], ssrc.data)) {
            text_free(&ssrc), arch_at_free(&sdst);
            message_free(&m);
            text_free(&post_p);
            add_report(report, it->id, "the feed history cannot be written");
            set_fail_kind(kind_out, ARCHIVE_FAIL_WRITE);
            return S_DAMAGED;
        }
        if (pause) pause(pause_user, "before-copy-seen");
        bool oom_s = ssrc.failed || sdst.name.failed;
        s_result sr = oom_s ? (why = "out of memory", set_fail_kind(kind_out, ARCHIVE_FAIL_OOM), S_DAMAGED)
                            : copy_durable(ssrc.data, &sdst, &why, kind_out);
        text_free(&ssrc), arch_at_free(&sdst);
        if (sr == S_DAMAGED) {
            message_free(&m);
            text_free(&post_p);
            add_report(report, it->id, why);
            return S_DAMAGED;
        }
    }
    for (size_t i = 0; i < it->landed.count; i++) {
        text lsrc = {0};
        arch_at ldst = {0};
        live_path(folder, &lsrc, it->id, it->landed.items[i]);
        arch_at_of(&ldst, folder, it->month, it->id, it->landed.items[i]);
        if (pause) pause(pause_user, "before-copy-landed");
        bool oom_l = lsrc.failed || ldst.name.failed;
        s_result lr = oom_l ? (why = "out of memory", set_fail_kind(kind_out, ARCHIVE_FAIL_OOM), S_DAMAGED)
                            : copy_durable_paused(lsrc.data, &ldst, &why, kind_out, pause, pause_user, "after-read-landed");
        text_free(&lsrc), arch_at_free(&ldst);
        if (lr == S_DAMAGED) {
            message_free(&m);
            text_free(&post_p);
            add_report(report, it->id, why);
            return S_DAMAGED;
        }
    }
    message_free(&m);

    if (pause) pause(pause_user, "before-remove-post");
    bool was_spent = ctl ? ctl->spent : false;
    if (!slot_ctl_before_unlink(ctl)) {
        text_free(&post_p);
        return ctl && ctl->expired ? S_NOTHING : S_DAMAGED;
    }
    if (pause) pause(pause_user, "before-claim-remove");
    p_result rm_post = remove_post_exclusive(post_p.data, ctl ? ctl->day_start : 0, slot_unlink_deadline(ctl));
#ifdef HELIO_TEST_HOOKS
    if (archive_fail_unlink_ambiguous && rm_post == P_OK) {
        archive_fail_unlink_ambiguous = false;
        rm_post = P_FAILED;
    }
#endif
    text_free(&post_p);
    if (rm_post == P_EXPIRED) {
        if (ctl) {
            ctl->spent = was_spent;
            ctl->expired = true;
        }
        return S_NOTHING;
    }
    if (rm_post == P_MISSING && ctl) ctl->spent = was_spent;
    if (rm_post != P_OK && rm_post != P_MISSING) {
        if (ctl) ctl->ambiguous_unlink = true;
        add_report(report, it->id, "the post could not be removed");
        set_fail_kind(kind_out, ARCHIVE_FAIL_WRITE);
        return S_DAMAGED;
    }
    if (pause) pause(pause_user, "after-remove-post");

    it->arch_links = j.links;
    it->post_removed = true;
    it->did_unlink = (rm_post == P_OK);
    it->peer_moved = (rm_post == P_MISSING);
    return S_OK;
}

static s_result archive_store_ex(const char *folder, size_t limit, size_t *moved, text *report,
                                 archive_fail_kind *kind_out, archive_slot_ctl *ctl,
                                 msg_snap_state *shared_snap, moved_list *shared_moved, arch_seen_cache *shared_acache,
                                 void (*pause)(void *user, const char *stage), void *pause_user) {
    if (moved) *moved = 0;
    size_t total_moved = 0, total_peer = 0, total_removed = 0;
    bool had_damage = false;
    text msg_dir = {0};
    add(&msg_dir, folder), add(&msg_dir, "/messages");
    if (msg_dir.failed) {
        set_fail_kind(kind_out, ARCHIVE_FAIL_OOM);
        return S_DAMAGED;
    }

    msg_snap_state local_snap = {0};
    msg_snap_state *snap_state = shared_snap ? shared_snap : &local_snap;
    moved_list local_moved = {0};
    moved_list *moved_out = shared_moved ? shared_moved : &local_moved;
    arch_seen_cache local_acache = {0};
    arch_seen_cache *acache = shared_acache ? shared_acache : &local_acache;

    uint64_t now = p_now();
    if (!snap_state->loaded) {
        if (!slot_ctl_beat(ctl)) {
            if (ctl && ctl->beat_failed) had_damage = true;
            text_free(&msg_dir);
            return had_damage ? S_DAMAGED : S_NOTHING;
        }
        msg_gather_ctx mg = {.snap = &snap_state->snap, .ctl = ctl};
        p_result lr = p_list(msg_dir.data, gather_msg_snap, &mg);
        if (ctl && (ctl->expired || ctl->beat_failed)) {
            dir_snap_free(&snap_state->snap);
            text_free(&msg_dir);
            return ctl->beat_failed ? S_DAMAGED : S_NOTHING;
        }
        if (lr == P_MISSING) {
            dir_snap_free(&snap_state->snap);
            text_free(&msg_dir);
            if (report) add(report, "there is no store here: run helio init\n");
            set_fail_kind(kind_out, ARCHIVE_FAIL_READ);
            return S_DAMAGED;
        }
        if (lr != P_OK || snap_state->snap.failed) {
            bool oom = snap_state->snap.failed || p_oom();
            dir_snap_free(&snap_state->snap);
            text_free(&msg_dir);
            if (report) add(report, oom ? "out of memory\n" : "the store cannot be read\n");
            set_fail_kind(kind_out, oom ? ARCHIVE_FAIL_OOM : ARCHIVE_FAIL_READ);
            return S_DAMAGED;
        }
        dir_snap_sort(&snap_state->snap);
        snap_state->cursor = 0;
        snap_state->loaded = true;
    }

    while (snap_state->cursor < snap_state->snap.count) {
        if (!slot_ctl_beat(ctl)) {
            if (ctl && ctl->beat_failed) had_damage = true;
            break;
        }
#ifdef HELIO_TEST_HOOKS
        size_t batch_cap = archive_batch_size ? archive_batch_size : 2048;
#else
        size_t batch_cap = 2048;
#endif
        batch_events be = {.ctl = ctl};
        size_t batch_end = snap_state->cursor;
        if (!slice_snap_batch(&snap_state->snap, snap_state->cursor, batch_cap, false, false, &be, &batch_end)) {
            free_batch_events(&be);
            set_fail_kind(kind_out, ARCHIVE_FAIL_OOM);
            if (report) add(report, "out of memory\n");
            had_damage = true;
            break;
        }
        if (be.count == 0) {
            free_batch_events(&be);
            snap_state->cursor = batch_end;
            break;
        }
        size_t batch_post_removed = 0;
        for (size_t i = 0; i < be.count; i++) {
            if (!slot_ctl_beat(ctl)) {
                if (ctl && ctl->beat_failed) had_damage = true;
                break;
            }
            s_result r = copy_and_unlink_post(folder, &be.items[i], now, report, kind_out, ctl, acache, pause, pause_user);
            if (r == S_DAMAGED) had_damage = true;
            if (ctl && ctl->ambiguous_unlink) {
                total_removed++;
                snap_state->cursor = be.items[i].snap_end;
                break;
            }
            if (ctl && (ctl->expired || ctl->beat_failed)) {
                if (ctl->beat_failed) had_damage = true;
                break;
            }
            snap_state->cursor = be.items[i].snap_end;
            if (be.items[i].post_removed) {
                batch_post_removed++;
                if (!moved_list_push(moved_out, be.items[i].id, be.items[i].month, be.items[i].arch_links, be.items[i].non_job)) {
                    set_fail_kind(kind_out, ARCHIVE_FAIL_OOM);
                    if (report) add(report, "out of memory\n");
                    had_damage = true;
                }
                if (!be.items[i].peer_moved) {
                    total_moved++;
                    total_removed++;
                } else {
                    total_peer++;
                    if (be.items[i].did_unlink) total_removed++;
                }
            } else if (be.items[i].peer_moved) {
                total_peer++;
            }
            if (limit && (total_moved >= limit || total_removed >= limit)) break;
        }
        /* Immediately sweep known tails (links, seen, landed, rm_parts from the initial snapshot) per batch. */
        if (batch_post_removed > 0 && slot_ctl_beat(ctl)) {
            for (size_t i = 0; i < be.count; i++) {
                if (!be.items[i].post_removed) continue;
                if (!slot_ctl_beat(ctl)) {
                    if (ctl && ctl->beat_failed) had_damage = true;
                    break;
                }
                const char *why = NULL;
                s_result sw = sweep_item_tail(folder, &be.items[i], ctl, pause, pause_user, &why, kind_out);
                if (sw != S_OK) {
                    add_report(report, be.items[i].id, why);
                    had_damage = true;
                }
                if (ctl && (ctl->expired || ctl->beat_failed)) break;
            }
        } else if (batch_post_removed > 0 && ctl && ctl->beat_failed) {
            had_damage = true;
        }
        free_batch_events(&be);

        if ((ctl && (ctl->expired || ctl->beat_failed || ctl->ambiguous_unlink)) || (limit && (total_moved >= limit || total_removed >= limit))) {
            break;
        }
    }
    if (!shared_moved && local_moved.count > 0 && !(ctl && (ctl->expired || ctl->beat_failed || ctl->ambiguous_unlink))) {
        if (sweep_late_tails(folder, &local_moved, ctl, pause, pause_user, report, kind_out) != S_OK)
            had_damage = true;
    }
    if (!shared_snap) dir_snap_free(&local_snap.snap);
    if (!shared_moved) moved_list_free(&local_moved);
    if (!shared_acache) arch_seen_cache_free(&local_acache);
    text_free(&msg_dir);
    if (moved) *moved = total_moved;
    if (had_damage) return S_DAMAGED;
    return (total_moved > 0 || total_peer > 0) ? S_OK : S_NOTHING;
}

s_result archive_store(const char *folder, size_t limit, size_t *moved, text *report,
                       void (*pause)(void *user, const char *stage), void *pause_user) {
    return archive_store_ex(folder, limit, moved, report, NULL, NULL, NULL, NULL, NULL, pause, pause_user);
}

/* Count incomplete slots from yesterday (UTC day - 1) in O(1): probe only slots 0..9 directly without
   listing summary/. A slot counts if its active generation has .slot.<k> with no .done.<k> and no .void.<k>. */
static s_result count_yesterday_incomplete(const char *sdir, const char *yesterday, size_t *count_out,
                                           archive_fail_kind *kind_out) {
    *count_out = 0;
    if (!yesterday || len(yesterday) != 10) return S_OK;
    for (unsigned slot = 0; slot < 10; slot++) {
        for (unsigned gen = 0;; gen++) {
            text vp = {0};
            add_slot_gen(&vp, sdir, yesterday, ".void.", slot, gen);
            if (vp.failed) {
                text_free(&vp);
                set_fail_kind(kind_out, ARCHIVE_FAIL_OOM);
                return S_DAMAGED;
            }
            uint64_t mt = 0;
            p_result vr = p_file_mtime(vp.data, &mt);
            text_free(&vp);
            if (vr == P_OK) {
                if (gen == ~0u) break;
                continue;
            }
            if (vr != P_MISSING) {
                set_fail_kind(kind_out, p_oom() ? ARCHIVE_FAIL_OOM : ARCHIVE_FAIL_READ);
                return S_DAMAGED;
            }
            text fp = {0};
            add_slot_gen(&fp, sdir, yesterday, ".debit.", slot, gen);
            if (fp.failed) {
                text_free(&fp);
                set_fail_kind(kind_out, ARCHIVE_FAIL_OOM);
                return S_DAMAGED;
            }
            char *fd = NULL;
            size_t fl = 0;
            p_result fr = p_read(fp.data, 32, &fd, &fl);
            text_free(&fp);
            if (fr == P_OK) {
                bool is_void = (fl == 5 && same(fd, "void\n"));
                p_free(fd);
                if (is_void) {
                    if (gen == ~0u) break;
                    continue;
                }
            } else {
                p_free(fd);
                if (fr != P_MISSING) {
                    set_fail_kind(kind_out, p_oom() ? ARCHIVE_FAIL_OOM : ARCHIVE_FAIL_READ);
                    return S_DAMAGED;
                }
            }
            text dp = {0};
            add_slot_gen(&dp, sdir, yesterday, ".done.", slot, gen);
            if (dp.failed) {
                text_free(&dp);
                set_fail_kind(kind_out, ARCHIVE_FAIL_OOM);
                return S_DAMAGED;
            }
            p_result dr = p_file_mtime(dp.data, &mt);
            text_free(&dp);
            if (dr == P_OK) break;
            if (dr != P_MISSING) {
                set_fail_kind(kind_out, p_oom() ? ARCHIVE_FAIL_OOM : ARCHIVE_FAIL_READ);
                return S_DAMAGED;
            }
            text sp = {0};
            add_slot_gen(&sp, sdir, yesterday, ".slot.", slot, gen);
            if (sp.failed) {
                text_free(&sp);
                set_fail_kind(kind_out, ARCHIVE_FAIL_OOM);
                return S_DAMAGED;
            }
            p_result sr = p_file_mtime(sp.data, &mt);
            text_free(&sp);
            if (sr == P_OK) (*count_out)++;
            else if (sr != P_MISSING) {
                set_fail_kind(kind_out, p_oom() ? ARCHIVE_FAIL_OOM : ARCHIVE_FAIL_READ);
                return S_DAMAGED;
            }
            break;
        }
    }
    return S_OK;
}

static void add_closing_gen(text *out, const char *sdir, const char *day, unsigned gen, const char *suffix) {
    add(out, sdir), add(out, "/"), add(out, day), add(out, ".closing."), add_number(out, gen, 0);
    if (suffix && *suffix) add(out, suffix);
}

static void add_pub_path(text *out, const char *sdir, const char *day, const char *token) {
    add(out, sdir), add(out, "/"), add(out, day), add(out, ".pub."), add(out, token);
}

/* Parse `<ts>\n` or `<ts> <pub_token>\n` from a closing barrier file. */
static bool parse_closing_file(const char *data, size_t n, uint64_t *ts_out, text *tok_out) {
    *ts_out = 0;
    if (n == 0) return false;
    size_t i = 0;
    uint64_t v = 0;
    while (i < n && data[i] >= '0' && data[i] <= '9') {
        uint64_t d = (uint64_t)(data[i++] - '0');
        if (v > (~0ull - d) / 10ull) return false;
        v = v * 10ull + d;
    }
    if (i == 0 || v == 0) return false;
    size_t tok_start = 0, tok_len = 0;
    if (i < n && data[i] == ' ') {
        i++;
        tok_start = i;
        while (i < n && ((data[i] >= '0' && data[i] <= '9') || (data[i] >= 'a' && data[i] <= 'z') ||
                         (data[i] >= 'A' && data[i] <= 'Z') || data[i] == '-' || data[i] == '_'))
            i++;
        if (i == tok_start) return false;
        tok_len = i - tok_start;
    }
    if (i >= n || data[i] != '\n' || i + 1 != n) return false;
    if (tok_out && tok_len) add_bytes(tok_out, data + tok_start, tok_len);
    *ts_out = v;
    return true;
}

static s_result retire_closing_pub(const char *sdir, const char *day, const char *cp_path, archive_fail_kind *kind_out) {
    char *cd = NULL;
    size_t cl = 0;
    p_result cr = p_read(cp_path, 128, &cd, &cl);
    if (cr == P_MISSING) {
        p_free(cd);
        return S_OK;
    }
    if (cr != P_OK) {
        p_free(cd);
        set_fail_kind(kind_out, p_oom() ? ARCHIVE_FAIL_OOM : ARCHIVE_FAIL_READ);
        return S_DAMAGED;
    }
    uint64_t cts = 0;
    text tok = {0};
    bool parsed = parse_closing_file(cd, cl, &cts, &tok);
    p_free(cd);
    if (tok.failed) {
        text_free(&tok);
        set_fail_kind(kind_out, ARCHIVE_FAIL_OOM);
        return S_DAMAGED;
    }
    if (parsed && tok.length > 0) {
        text pub = {0};
        add_pub_path(&pub, sdir, day, tok.data);
        if (pub.failed) {
            text_free(&pub), text_free(&tok);
            set_fail_kind(kind_out, ARCHIVE_FAIL_OOM);
            return S_DAMAGED;
        }
        p_result prm = p_remove(pub.data);
        text_free(&pub);
        if (prm != P_OK && prm != P_MISSING) {
            text_free(&tok);
            set_fail_kind_cleanup(kind_out, ARCHIVE_FAIL_WRITE);
            return S_DAMAGED;
        }
    }
    text_free(&tok);
    p_result rm = p_remove(cp_path);
    if (rm != P_OK && rm != P_MISSING) {
        set_fail_kind_cleanup(kind_out, ARCHIVE_FAIL_WRITE);
        return S_DAMAGED;
    }
    return S_OK;
}

/* Probe monotonic closing barriers (summary/<day>.closing.<gen> / .closing.<gen>.void).
   A stale barrier (>= SLOT_STALE_US) is retired by writing .closing.<gen>.void, then unlinking the
   publisher's unique .pub.<token> source file (so a suspended publisher's p_move_excl(.pub.<token>, .archived)
   atomically fails with P_MISSING even if a peer later touches .closing.<gen>), then unlinking .closing.<gen>. */
static s_result closing_probe(const char *sdir, const char *day, uint64_t now, const char *unique,
                              bool *active_out, unsigned *gen_out, archive_fail_kind *kind_out) {
    *active_out = false;
    if (gen_out) *gen_out = 0;
    for (unsigned gen = 0;; gen++) {
        text vp = {0}, cp = {0};
        add_closing_gen(&vp, sdir, day, gen, ".void");
        add_closing_gen(&cp, sdir, day, gen, NULL);
        if (vp.failed || cp.failed) {
            text_free(&vp), text_free(&cp);
            set_fail_kind(kind_out, ARCHIVE_FAIL_OOM);
            return S_DAMAGED;
        }
        uint64_t vmt = 0;
        p_result vr = p_file_mtime(vp.data, &vmt);
        if (vr == P_OK) {
            /* Always unlink any surviving .pub.<token> and .closing.<gen> before skipping a retired generation. */
            s_result rr = retire_closing_pub(sdir, day, cp.data, kind_out);
            text_free(&vp), text_free(&cp);
            if (rr != S_OK) return rr;
            if (gen == ~0u) {
                set_fail_kind(kind_out, ARCHIVE_FAIL_WRITE);
                return S_DAMAGED;
            }
            continue;
        }
        if (vr != P_MISSING) {
            text_free(&vp), text_free(&cp);
            set_fail_kind(kind_out, p_oom() ? ARCHIVE_FAIL_OOM : ARCHIVE_FAIL_READ);
            return S_DAMAGED;
        }
        char *cd = NULL;
        size_t cl = 0;
        p_result cr = p_read(cp.data, 128, &cd, &cl);
        if (cr == P_MISSING) {
            p_free(cd);
            text_free(&vp), text_free(&cp);
            if (gen_out) *gen_out = gen;
            return S_OK;
        }
        if (cr != P_OK) {
            p_free(cd);
            text_free(&vp), text_free(&cp);
            set_fail_kind(kind_out, p_oom() ? ARCHIVE_FAIL_OOM : ARCHIVE_FAIL_READ);
            return S_DAMAGED;
        }
        uint64_t cts = 0;
        text tok = {0};
        bool parsed = parse_closing_file(cd, cl, &cts, &tok);
        p_free(cd);
        if (tok.failed) {
            text_free(&tok), text_free(&vp), text_free(&cp);
            set_fail_kind(kind_out, ARCHIVE_FAIL_OOM);
            return S_DAMAGED;
        }
        if (!parsed) {
            uint64_t mt = 0;
            p_result mr = p_file_mtime(cp.data, &mt);
            if (mr == P_OK) cts = mt;
            else if (mr == P_MISSING) {
                text_free(&tok), text_free(&vp), text_free(&cp);
                if (gen_out) *gen_out = gen;
                return S_OK;
            } else {
                text_free(&tok), text_free(&vp), text_free(&cp);
                set_fail_kind(kind_out, p_oom() ? ARCHIVE_FAIL_OOM : ARCHIVE_FAIL_READ);
                return S_DAMAGED;
            }
        }
        if (cts > 0 && now > cts && now - cts >= SLOT_STALE_US) {
            p_result vw = p_write(vp.data, "void\n", 5, false, unique);
            if (vw != P_OK && vw != P_EXISTS) {
                if (vw == P_UNFLUSHED) p_remove(vp.data);
                text_free(&tok), text_free(&vp), text_free(&cp);
                set_fail_kind(kind_out, p_oom() ? ARCHIVE_FAIL_OOM : ARCHIVE_FAIL_WRITE);
                return S_DAMAGED;
            }
            if (tok.length > 0) {
                text pub = {0};
                add_pub_path(&pub, sdir, day, tok.data);
                p_result prm = pub.failed ? P_FAILED : p_remove(pub.data);
                text_free(&pub);
                if (prm != P_OK && prm != P_MISSING) {
                    text_free(&tok), text_free(&vp), text_free(&cp);
                    set_fail_kind_cleanup(kind_out, ARCHIVE_FAIL_WRITE);
                    return S_DAMAGED;
                }
            }
            p_result rm = p_remove(cp.data);
            text_free(&tok), text_free(&vp), text_free(&cp);
            if (rm != P_OK && rm != P_MISSING) {
                set_fail_kind_cleanup(kind_out, ARCHIVE_FAIL_WRITE);
                return S_DAMAGED;
            }
            if (gen == ~0u) {
                set_fail_kind(kind_out, ARCHIVE_FAIL_WRITE);
                return S_DAMAGED;
            }
            continue;
        }
        text_free(&tok), text_free(&vp), text_free(&cp);
        *active_out = true;
        if (gen_out) *gen_out = gen;
        return S_OK;
    }
}

static s_result slots_all_finished(const char *sdir, const char *day, unsigned start_slot, unsigned end_slot,
                                   bool exhausted, uint64_t check_now, bool *all_finished_out,
                                   archive_fail_kind *kind_out) {
    bool all_finished = true;
    s_result res = S_OK;
    for (unsigned slot = start_slot; slot < 10 && all_finished; slot++) {
        for (unsigned gen = 0;; gen++) {
            text vp = {0};
            add_slot_gen(&vp, sdir, day, ".void.", slot, gen);
            if (vp.failed) {
                text_free(&vp);
                set_fail_kind(kind_out, ARCHIVE_FAIL_OOM);
                res = S_DAMAGED;
                all_finished = false;
                break;
            }
            char *vd = NULL;
            size_t vl = 0;
            p_result vr = p_read(vp.data, 32, &vd, &vl);
            p_free(vd);
            text_free(&vp);
            if (vr == P_OK) {
                if (gen == ~0u) { all_finished = false; break; }
                continue;
            }
            if (vr != P_MISSING) {
                set_fail_kind(kind_out, p_oom() ? ARCHIVE_FAIL_OOM : ARCHIVE_FAIL_READ);
                res = S_DAMAGED;
                all_finished = false;
                break;
            }
            text fp = {0};
            add_slot_gen(&fp, sdir, day, ".debit.", slot, gen);
            if (fp.failed) {
                text_free(&fp);
                set_fail_kind(kind_out, ARCHIVE_FAIL_OOM);
                res = S_DAMAGED;
                all_finished = false;
                break;
            }
            char *fd = NULL;
            size_t fl = 0;
            p_result fr = p_read(fp.data, 32, &fd, &fl);
            text_free(&fp);
            if (fr == P_OK) {
                bool is_void = (fl == 5 && same(fd, "void\n"));
                p_free(fd);
                if (is_void) {
                    if (gen == ~0u) { all_finished = false; break; }
                    continue;
                }
            } else {
                p_free(fd);
                if (fr != P_MISSING) {
                    set_fail_kind(kind_out, p_oom() ? ARCHIVE_FAIL_OOM : ARCHIVE_FAIL_READ);
                    res = S_DAMAGED;
                    all_finished = false;
                    break;
                }
            }
            text dp = {0};
            add_slot_gen(&dp, sdir, day, ".done.", slot, gen);
            if (dp.failed) {
                text_free(&dp);
                set_fail_kind(kind_out, ARCHIVE_FAIL_OOM);
                res = S_DAMAGED;
                all_finished = false;
                break;
            }
            char *dd = NULL;
            size_t dl = 0;
            p_result dr = p_read(dp.data, 32, &dd, &dl);
            p_free(dd);
            text_free(&dp);
            if (dr == P_OK) break;
            if (dr != P_MISSING) {
                set_fail_kind(kind_out, p_oom() ? ARCHIVE_FAIL_OOM : ARCHIVE_FAIL_READ);
                res = S_DAMAGED;
                all_finished = false;
                break;
            }
            text sp = {0};
            add_slot_gen(&sp, sdir, day, ".slot.", slot, gen);
            if (sp.failed) {
                text_free(&sp);
                set_fail_kind(kind_out, ARCHIVE_FAIL_OOM);
                res = S_DAMAGED;
                all_finished = false;
                break;
            }
            char *sd = NULL;
            size_t sl = 0;
            p_result sr = p_read(sp.data, 64, &sd, &sl);
            if (sr == P_MISSING) {
                p_free(sd);
                text_free(&sp);
                if (!exhausted && slot < end_slot) all_finished = false;
                break;
            }
            if (sr != P_OK) {
                p_free(sd);
                text_free(&sp);
                set_fail_kind(kind_out, p_oom() ? ARCHIVE_FAIL_OOM : ARCHIVE_FAIL_READ);
                res = S_DAMAGED;
                all_finished = false;
                break;
            }
            uint64_t sts = 0;
            bool parsed = parse_slot_file(sd, sl, &sts);
            p_free(sd);
            if (!parsed) {
                uint64_t mt = 0;
                p_result mr = p_file_mtime(sp.data, &mt);
                if (mr == P_OK) sts = mt;
                else if (mr != P_MISSING) {
                    text_free(&sp);
                    set_fail_kind(kind_out, p_oom() ? ARCHIVE_FAIL_OOM : ARCHIVE_FAIL_READ);
                    res = S_DAMAGED;
                    all_finished = false;
                    break;
                } else {
                    text_free(&sp);
                    if (!exhausted && slot < end_slot) all_finished = false;
                    break;
                }
            }
            text_free(&sp);
            if (!(sts > 0 && check_now > sts && check_now - sts >= SLOT_STALE_US)) all_finished = false;
            break;
        }
    }
    *all_finished_out = all_finished;
    return res;
}

/* Attempt to exclusively claim one daily slot `slot` (with Dekker barrier verification against .closing.<g> and
   .archived). Returns true when claimed (caller owns sp/dp); returns false if already claimed/done (skip) or if
   *owner_expired or *res != S_OK (caller must stop). */
static bool try_claim_daily_slot(const char *sdir, const char *day, unsigned slot,
                                 uint64_t day_start, uint64_t day_end,
                                 const char *unique, const char *mark_path,
                                 archive_fail_kind *kind_out,
                                 text *sp_out, text *dp_out, uint64_t *claim_now_out,
                                 bool *owner_expired, s_result *res) {
    uint64_t claim_now = p_now();
    if (claim_now < day_start || claim_now >= day_end) {
        *owner_expired = true;
        return false;
    }
    bool cls_live = false;
    s_result cls_r = closing_probe(sdir, day, claim_now, unique, &cls_live, NULL, kind_out);
    if (cls_r != S_OK) {
        *res = cls_r;
        return false;
    }
    if (cls_live) {
        *owner_expired = true;
        return false;
    }
    text sp = {0}, dp = {0}, sbody = {0};
    add_slot_gen(&sp, sdir, day, ".slot.", slot, 0);
    add_slot_gen(&dp, sdir, day, ".done.", slot, 0);
    add_number(&sbody, claim_now, 0), add(&sbody, "\n");
    if (sp.failed || dp.failed || sbody.failed) {
        text_free(&sp), text_free(&dp), text_free(&sbody);
        set_fail_kind(kind_out, ARCHIVE_FAIL_OOM);
        *res = S_DAMAGED;
        return false;
    }
    uint64_t dmt = 0;
    p_result dchk = p_file_mtime(dp.data, &dmt);
    if (dchk == P_OK) {
        text_free(&sp), text_free(&dp), text_free(&sbody);
        return false;
    }
    if (dchk != P_MISSING) {
        text_free(&sp), text_free(&dp), text_free(&sbody);
        set_fail_kind(kind_out, p_oom() ? ARCHIVE_FAIL_OOM : ARCHIVE_FAIL_READ);
        *res = S_DAMAGED;
        return false;
    }
    p_result sw = p_create_excl(sp.data, sbody.data, sbody.length);
#ifdef HELIO_TEST_HOOKS
    if (archive_fail_slot_claim_unflushed && sw == P_OK) {
        archive_fail_slot_claim_unflushed = false;
        sw = P_UNFLUSHED;
    }
#endif
    text_free(&sbody);
    if (sw == P_EXISTS) {
        text_free(&sp), text_free(&dp);
        return false;
    }
    if (sw != P_OK) {
        if (sw == P_UNFLUSHED) {
            p_result rm = p_remove(sp.data);
            if (rm != P_OK && rm != P_MISSING) set_fail_kind_cleanup(kind_out, ARCHIVE_FAIL_WRITE);
        }
        text_free(&sp), text_free(&dp);
        set_fail_kind(kind_out, p_oom() ? ARCHIVE_FAIL_OOM : ARCHIVE_FAIL_WRITE);
        *res = S_DAMAGED;
        return false;
    }
    /* Dekker barrier post-claim check (reverse of publisher's p_move_excl(.pub.<u'>, .archived)):
       check closing.<g> FIRST, then .archived SECOND. */
    bool cls_live2 = false;
    s_result cls_r2 = closing_probe(sdir, day, p_now(), unique, &cls_live2, NULL, kind_out);
    if (cls_r2 != S_OK || cls_live2) {
        p_result rm = p_remove(sp.data);
        text_free(&sp), text_free(&dp);
        if (cls_r2 != S_OK) {
            if (rm != P_OK && rm != P_MISSING) set_fail_kind_cleanup(kind_out, ARCHIVE_FAIL_WRITE);
            *res = cls_r2;
        } else if (rm != P_OK && rm != P_MISSING) {
            set_fail_kind_cleanup(kind_out, ARCHIVE_FAIL_WRITE);
            *res = S_DAMAGED;
        } else {
            *owner_expired = true;
        }
        return false;
    }
    uint64_t mmt = 0;
    p_result mchk = p_file_mtime(mark_path, &mmt);
    if (mchk != P_MISSING) {
        p_result rm = p_remove(sp.data);
        text_free(&sp), text_free(&dp);
        if (mchk == P_OK) {
            p_result msr = p_sync(mark_path);
            if (rm != P_OK && rm != P_MISSING) {
                set_fail_kind_cleanup(kind_out, ARCHIVE_FAIL_WRITE);
                *res = S_DAMAGED;
            } else if (msr != P_OK && msr != P_MISSING) {
                set_fail_kind(kind_out, p_oom() ? ARCHIVE_FAIL_OOM : ARCHIVE_FAIL_WRITE);
                *res = S_DAMAGED;
            } else {
                *owner_expired = true;
            }
        } else {
            set_fail_kind(kind_out, p_oom() ? ARCHIVE_FAIL_OOM : ARCHIVE_FAIL_READ);
            if (rm != P_OK && rm != P_MISSING) set_fail_kind_cleanup(kind_out, ARCHIVE_FAIL_WRITE);
            *res = S_DAMAGED;
        }
        return false;
    }
    *sp_out = sp;
    *dp_out = dp;
    *claim_now_out = claim_now;
    return true;
}

static void cleanup_aborted_daily_slot(const archive_slot_ctl *ctl, const char *sp, const char *mark,
                                       archive_fail_kind *kind_out, bool *owner_expired, s_result *res) {
    if (ctl->beat_failed || *res != S_OK) {
        if (!ctl->spent) {
#ifdef HELIO_TEST_HOOKS
            p_result rm = archive_fail_slot_remove ? P_FAILED : p_remove(sp);
#else
            p_result rm = p_remove(sp);
#endif
            if (rm != P_OK && rm != P_MISSING)
                set_fail_kind_cleanup(kind_out, ARCHIVE_FAIL_WRITE);
        }
        *res = S_DAMAGED;
    } else {
        if (!ctl->spent) {
            uint64_t mt = 0;
            p_result mr = p_file_mtime(mark, &mt);
            if (mr == P_MISSING) {
#ifdef HELIO_TEST_HOOKS
                p_result rm = archive_fail_slot_remove ? P_FAILED : p_remove(sp);
#else
                p_result rm = p_remove(sp);
#endif
                if (rm != P_OK && rm != P_MISSING) {
                    set_fail_kind_cleanup(kind_out, ARCHIVE_FAIL_WRITE);
                    *res = S_DAMAGED;
                }
            } else if (mr == P_OK) {
                p_result msr = p_sync(mark);
                if (msr != P_OK && msr != P_MISSING) {
                    set_fail_kind(kind_out, p_oom() ? ARCHIVE_FAIL_OOM : ARCHIVE_FAIL_WRITE);
                    *res = S_DAMAGED;
                }
            } else {
                set_fail_kind(kind_out, p_oom() ? ARCHIVE_FAIL_OOM : ARCHIVE_FAIL_READ);
                *res = S_DAMAGED;
            }
        }
        *owner_expired = true;
    }
}

static bool is_day_prefix(const char *s) {
    for (int i = 0; i < 10; i++) {
        if (i == 4 || i == 7) {
            if (s[i] != '-') return false;
        } else if (s[i] < '0' || s[i] > '9') return false;
    }
    return true;
}

typedef struct {
    str_list pubs;
    str_list closings;
    bool oom;
} orphan_pub_scan;

static bool gather_orphan_pub_cb(void *user, const char *name) {
    orphan_pub_scan *sc = user;
    size_t n = len(name);
    if (n < 16 || !is_day_prefix(name)) return true;
    if (starts(name + 10, ".pub.") && name[15]) {
        if (!list_push(&sc->pubs, name, n)) { sc->oom = true; return false; }
    } else if (starts(name + 10, ".closing.") && name[19]) {
        bool all_digits = true;
        for (size_t i = 19; i < n; i++)
            if (name[i] < '0' || name[i] > '9') { all_digits = false; break; }
        if (all_digits && !list_push(&sc->closings, name, n)) { sc->oom = true; return false; }
    }
    return true;
}

/* Sweep orphan summary/<day>.pub.<unique> files across all days through a single held p_dir on summary/:
   - If <day>.archived exists: remove immediately (no age delay), preserving <day>.archived.
   - Probe <day>.closing.<gen> (gen = 0..) directly through the same held p_dir so a concurrent publisher
     that created .closing.<gen> and .pub.<unique> during enumeration is never missed.
   - If an unrevoked <day>.closing.<gen> names <unique>: preserve on today (or while < 60s old); for a
     prior day whose barrier is stale (>= 60s), retire .closing.<gen> (.void + .pub unlink + .closing unlink).
   - Also finish any interrupted prior-day .closing.<gen> retirement (whether .void already exists with .pub
     gone or .closing.<gen> is stale >= 60s) through the same held p_dir, preserving .void.
   - Otherwise (unowned): parse stored close_ts with parse_closing_file (falling back to p_dir_mtime through
     the same held p_dir if unparseable) and remove via p_dir_remove when now > ts && now - ts >= 60s.
   - Concurrent disappearance (P_MISSING) succeeds; read/list/unlink faults surface as S_DAMAGED. */
static s_result sweep_orphan_pubs(const char *folder, const char *today, uint64_t now,
                                  const char *unique, archive_fail_kind *kind_out,
                                  void (*pause)(void *user, const char *stage), void *pause_user) {
    p_dir *sd = NULL;
    p_result odr = p_dir_open(folder, "summary", &sd);
    if (odr == P_MISSING) return S_OK;
    if (odr != P_OK) {
        set_fail_kind(kind_out, odr == P_HELD ? ARCHIVE_FAIL_HELD : (p_oom() ? ARCHIVE_FAIL_OOM : ARCHIVE_FAIL_READ));
        return S_DAMAGED;
    }
    orphan_pub_scan sc = {0};
#ifdef HELIO_TEST_HOOKS
    p_result lr = archive_fail_pub_list ? P_FAILED : p_dir_list(sd, gather_orphan_pub_cb, &sc);
#else
    p_result lr = p_dir_list(sd, gather_orphan_pub_cb, &sc);
#endif
    if (sc.oom) {
        list_free(&sc.pubs), list_free(&sc.closings), p_dir_close(sd);
        set_fail_kind(kind_out, ARCHIVE_FAIL_OOM);
        return S_DAMAGED;
    }
    if (lr != P_OK) {
        list_free(&sc.pubs), list_free(&sc.closings), p_dir_close(sd);
        set_fail_kind(kind_out, p_oom() ? ARCHIVE_FAIL_OOM : ARCHIVE_FAIL_READ);
        return S_DAMAGED;
    }
    s_result res = S_OK;
    for (size_t i = 0; i < sc.pubs.count && res == S_OK; i++) {
        const char *pname = sc.pubs.items[i];
        char cand_day[11];
        for (int k = 0; k < 10; k++) cand_day[k] = pname[k];
        cand_day[10] = 0;
        const char *tok = pname + 15;
        if (pause) pause(pause_user, "before-pub-sweep-read");
        text amark_name = {0};
        add(&amark_name, cand_day), add(&amark_name, ".archived");
        if (amark_name.failed) {
            text_free(&amark_name);
            set_fail_kind(kind_out, ARCHIVE_FAIL_OOM);
            res = S_DAMAGED;
            break;
        }
        char *ad = NULL;
        size_t al = 0;
        p_result ar = p_dir_read(sd, amark_name.data, 64, &ad, &al);
        p_free(ad), text_free(&amark_name);
        if (ar == P_OK) {
#ifdef HELIO_TEST_HOOKS
            p_result rm = archive_fail_pub_remove ? P_FAILED : p_dir_remove(sd, pname);
#else
            p_result rm = p_dir_remove(sd, pname);
#endif
            if (rm != P_OK && rm != P_MISSING) {
                set_fail_kind_cleanup(kind_out, ARCHIVE_FAIL_WRITE);
                res = S_DAMAGED;
            }
            continue;
        }
        if (ar != P_MISSING) {
            set_fail_kind(kind_out, p_oom() ? ARCHIVE_FAIL_OOM : ARCHIVE_FAIL_READ);
            res = S_DAMAGED;
            break;
        }
        bool owned = false, handled = false;
        bool prior_day = !same(cand_day, today);
        for (unsigned gen = 0; res == S_OK && !owned && !handled; gen++) {
            text cname = {0}, vname = {0};
            add(&cname, cand_day), add(&cname, ".closing."), add_number(&cname, gen, 0);
            add(&vname, cand_day), add(&vname, ".closing."), add_number(&vname, gen, 0), add(&vname, ".void");
            if (cname.failed || vname.failed) {
                text_free(&cname), text_free(&vname);
                set_fail_kind(kind_out, ARCHIVE_FAIL_OOM);
                res = S_DAMAGED;
                break;
            }
            char *vd = NULL;
            size_t vl = 0;
            p_result vr = p_dir_read(sd, vname.data, 16, &vd, &vl);
            p_free(vd);
            if (vr == P_OK) {
                text_free(&cname), text_free(&vname);
                if (gen == ~0u) break;
                continue;
            }
            if (vr != P_MISSING) {
                text_free(&cname), text_free(&vname);
                set_fail_kind(kind_out, p_oom() ? ARCHIVE_FAIL_OOM : ARCHIVE_FAIL_READ);
                res = S_DAMAGED;
                break;
            }
            char *cd = NULL;
            size_t cl = 0;
            p_result cr = p_dir_read(sd, cname.data, 128, &cd, &cl);
            if (cr == P_MISSING) {
                p_free(cd), text_free(&cname), text_free(&vname);
                break;
            }
            if (cr != P_OK) {
                p_free(cd), text_free(&cname), text_free(&vname);
                set_fail_kind(kind_out, p_oom() ? ARCHIVE_FAIL_OOM : ARCHIVE_FAIL_READ);
                res = S_DAMAGED;
                break;
            }
            uint64_t cts = 0;
            text ctok = {0};
            bool parsed = parse_closing_file(cd, cl, &cts, &ctok);
            p_free(cd);
            if (ctok.failed) {
                text_free(&ctok), text_free(&cname), text_free(&vname);
                set_fail_kind(kind_out, ARCHIVE_FAIL_OOM);
                res = S_DAMAGED;
                break;
            }
            if (parsed && ctok.length > 0 && same(ctok.data, tok)) {
                if (prior_day && cts > 0 && now > cts && now - cts >= SLOT_STALE_US) {
                    p_result vw = p_dir_write(sd, vname.data, "void\n", 5, false, unique);
                    if (vw != P_OK && vw != P_EXISTS) {
                        if (vw == P_UNFLUSHED) p_dir_remove(sd, vname.data);
                        set_fail_kind(kind_out, p_oom() ? ARCHIVE_FAIL_OOM : ARCHIVE_FAIL_WRITE);
                        res = S_DAMAGED;
                    } else {
#ifdef HELIO_TEST_HOOKS
                        p_result prm = archive_fail_pub_remove ? P_FAILED : p_dir_remove(sd, pname);
#else
                        p_result prm = p_dir_remove(sd, pname);
#endif
                        if (prm != P_OK && prm != P_MISSING) {
                            set_fail_kind_cleanup(kind_out, ARCHIVE_FAIL_WRITE);
                            res = S_DAMAGED;
                        } else {
                            p_result crm = p_dir_remove(sd, cname.data);
                            if (crm != P_OK && crm != P_MISSING) {
                                set_fail_kind_cleanup(kind_out, ARCHIVE_FAIL_WRITE);
                                res = S_DAMAGED;
                            }
                        }
                    }
                    handled = true;
                } else {
                    owned = true;
                }
            }
            text_free(&ctok), text_free(&cname), text_free(&vname);
            if (gen == ~0u) break;
        }
        if (res != S_OK || owned || handled) continue;
        char *pd = NULL;
        size_t pl = 0;
#ifdef HELIO_TEST_HOOKS
        p_result pr = archive_fail_pub_read ? P_FAILED : p_dir_read(sd, pname, 64, &pd, &pl);
#else
        p_result pr = p_dir_read(sd, pname, 64, &pd, &pl);
#endif
        if (pr == P_MISSING) {
            p_free(pd);
            continue;
        }
        if (pr != P_OK) {
            p_free(pd);
            set_fail_kind(kind_out, p_oom() ? ARCHIVE_FAIL_OOM : ARCHIVE_FAIL_READ);
            res = S_DAMAGED;
            break;
        }
        uint64_t ts = 0;
        bool ts_ok = parse_closing_file(pd, pl, &ts, NULL);
        p_free(pd);
        if (!ts_ok) {
            uint64_t mt = 0;
            p_result mr = p_dir_mtime(sd, pname, &mt);
            if (mr == P_MISSING) continue;
            if (mr != P_OK) {
                set_fail_kind(kind_out, p_oom() ? ARCHIVE_FAIL_OOM : ARCHIVE_FAIL_READ);
                res = S_DAMAGED;
                break;
            }
            ts = mt;
        }
        if (ts > 0 && now > ts && now - ts >= SLOT_STALE_US) {
#ifdef HELIO_TEST_HOOKS
            p_result rm = archive_fail_pub_remove ? P_FAILED : p_dir_remove(sd, pname);
#else
            p_result rm = p_dir_remove(sd, pname);
#endif
            if (rm != P_OK && rm != P_MISSING) {
                set_fail_kind_cleanup(kind_out, ARCHIVE_FAIL_WRITE);
                res = S_DAMAGED;
            }
        }
    }
    /* Finish any prior-day .closing.<gen> whose retirement was interrupted after .pub unlink (or whose .closing
       survived without a .pub), always preserving its .void revocation marker. */
    for (size_t i = 0; i < sc.closings.count && res == S_OK; i++) {
        const char *cname = sc.closings.items[i];
        char cand_day[11];
        for (int k = 0; k < 10; k++) cand_day[k] = cname[k];
        cand_day[10] = 0;
        if (same(cand_day, today)) continue;
        text vname = {0};
        add(&vname, cname), add(&vname, ".void");
        if (vname.failed) {
            text_free(&vname);
            set_fail_kind(kind_out, ARCHIVE_FAIL_OOM);
            res = S_DAMAGED;
            break;
        }
        char *vd = NULL;
        size_t vl = 0;
        p_result vr = p_dir_read(sd, vname.data, 16, &vd, &vl);
        p_free(vd);
        if (vr == P_OK) {
            p_result crm = p_dir_remove(sd, cname);
            if (crm != P_OK && crm != P_MISSING) {
                set_fail_kind_cleanup(kind_out, ARCHIVE_FAIL_WRITE);
                res = S_DAMAGED;
            }
            text_free(&vname);
            continue;
        }
        if (vr != P_MISSING) {
            text_free(&vname);
            set_fail_kind(kind_out, p_oom() ? ARCHIVE_FAIL_OOM : ARCHIVE_FAIL_READ);
            res = S_DAMAGED;
            break;
        }
        char *cd = NULL;
        size_t cl = 0;
        p_result cr = p_dir_read(sd, cname, 128, &cd, &cl);
        if (cr == P_MISSING) {
            p_free(cd), text_free(&vname);
            continue;
        }
        if (cr != P_OK) {
            p_free(cd), text_free(&vname);
            set_fail_kind(kind_out, p_oom() ? ARCHIVE_FAIL_OOM : ARCHIVE_FAIL_READ);
            res = S_DAMAGED;
            break;
        }
        uint64_t cts = 0;
        text ctok = {0};
        bool parsed = parse_closing_file(cd, cl, &cts, &ctok);
        p_free(cd);
        if (ctok.failed) {
            text_free(&ctok), text_free(&vname);
            set_fail_kind(kind_out, ARCHIVE_FAIL_OOM);
            res = S_DAMAGED;
            break;
        }
        if (!parsed) {
            uint64_t mt = 0;
            p_result mr = p_dir_mtime(sd, cname, &mt);
            if (mr == P_OK) cts = mt;
            else if (mr != P_MISSING) {
                text_free(&ctok), text_free(&vname);
                set_fail_kind(kind_out, p_oom() ? ARCHIVE_FAIL_OOM : ARCHIVE_FAIL_READ);
                res = S_DAMAGED;
                break;
            }
        }
        if (cts > 0 && now > cts && now - cts >= SLOT_STALE_US) {
            p_result vw = p_dir_write(sd, vname.data, "void\n", 5, false, unique);
            if (vw != P_OK && vw != P_EXISTS) {
                if (vw == P_UNFLUSHED) p_dir_remove(sd, vname.data);
                set_fail_kind(kind_out, p_oom() ? ARCHIVE_FAIL_OOM : ARCHIVE_FAIL_WRITE);
                res = S_DAMAGED;
            } else {
                bool pub_ok = true;
                if (ctok.length > 0) {
                    text pname = {0};
                    add(&pname, cand_day), add(&pname, ".pub."), add(&pname, ctok.data);
                    if (pname.failed) {
                        set_fail_kind(kind_out, ARCHIVE_FAIL_OOM);
                        res = S_DAMAGED;
                        pub_ok = false;
                    } else {
#ifdef HELIO_TEST_HOOKS
                        p_result prm = archive_fail_pub_remove ? P_FAILED : p_dir_remove(sd, pname.data);
#else
                        p_result prm = p_dir_remove(sd, pname.data);
#endif
                        if (prm != P_OK && prm != P_MISSING) {
                            set_fail_kind_cleanup(kind_out, ARCHIVE_FAIL_WRITE);
                            res = S_DAMAGED;
                            pub_ok = false;
                        }
                    }
                    text_free(&pname);
                }
                if (pub_ok) {
                    p_result crm = p_dir_remove(sd, cname);
                    if (crm != P_OK && crm != P_MISSING) {
                        set_fail_kind_cleanup(kind_out, ARCHIVE_FAIL_WRITE);
                        res = S_DAMAGED;
                    }
                }
            }
        }
        text_free(&ctok), text_free(&vname);
    }
    list_free(&sc.pubs), list_free(&sc.closings), p_dir_close(sd);
    return res;
}

s_result archive_daily_ex(const char *folder, text *report, archive_fail_kind *kind_out,
                          void (*pause)(void *user, const char *stage), void *pause_user) {
    if (kind_out) *kind_out = ARCHIVE_FAIL_NONE;
    uint64_t now = p_now();
    text day = {0}, sdir = {0}, mark = {0}, unique = {0};
    add_time(&day, now);
    if (day.data) day.data[day.length = 10] = 0;
    add(&sdir, folder), add(&sdir, "/summary");
    add(&mark, sdir.data ? sdir.data : ""), add(&mark, "/"), add(&mark, day.data ? day.data : ""), add(&mark, ".archived");
    add_number(&unique, p_tick(), 0);
    bool full = day.failed || sdir.failed || mark.failed || unique.failed;
    if (full) {
        set_fail_kind(kind_out, ARCHIVE_FAIL_OOM);
        text_free(&day), text_free(&sdir), text_free(&mark), text_free(&unique);
        return S_DAMAGED;
    }
    char *there = NULL;
    size_t tlen = 0;
    p_result got = p_read(mark.data, 64, &there, &tlen);
    p_free(there);
    if (got == P_OK) {
        p_result sr = p_sync(mark.data);
        if (sr == P_OK) {
            s_result sw = sweep_orphan_pubs(folder, day.data, now, unique.data, kind_out, pause, pause_user);
            text_free(&day), text_free(&sdir), text_free(&mark), text_free(&unique);
            return sw;
        }
        if (sr != P_MISSING) {
            set_fail_kind(kind_out, p_oom() ? ARCHIVE_FAIL_OOM : ARCHIVE_FAIL_WRITE);
            text_free(&day), text_free(&sdir), text_free(&mark), text_free(&unique);
            return S_DAMAGED;
        }
    } else if (got != P_MISSING) {
        set_fail_kind(kind_out, p_oom() ? ARCHIVE_FAIL_OOM : ARCHIVE_FAIL_READ);
        text_free(&day), text_free(&sdir), text_free(&mark), text_free(&unique);
        return S_DAMAGED;
    }
    if (p_folder(sdir.data) != P_OK) {
        set_fail_kind(kind_out, p_oom() ? ARCHIVE_FAIL_OOM : ARCHIVE_FAIL_WRITE);
        text_free(&day), text_free(&sdir), text_free(&mark), text_free(&unique);
        return S_DAMAGED;
    }

    /* Partition today's 200-job budget into 10 immutable exclusive-create slots of 20 jobs each
       (summary/<YYYY-MM-DD>.slot.0 .. slot.9). Honor any legacy .claiming debit left by an interrupted
       predecessor binary on the same UTC date by skipping already-debited slots. */
    if (pause) pause(pause_user, "before-daily-claim");
    unsigned start_slot = 0;
    text legacy = {0};
    add(&legacy, sdir.data), add(&legacy, "/"), add(&legacy, day.data), add(&legacy, ".claiming");
    if (legacy.failed) {
        text_free(&legacy);
        set_fail_kind(kind_out, ARCHIVE_FAIL_OOM);
        text_free(&day), text_free(&sdir), text_free(&mark), text_free(&unique);
        return S_DAMAGED;
    }
    char *ldata = NULL;
    size_t llen = 0;
    p_result lgot = p_read(legacy.data, 128, &ldata, &llen);
    text_free(&legacy);
    if (lgot == P_OK) {
        const char *p = ldata;
        while (*p >= '0' && *p <= '9') p++;
        size_t prior = 200;
        if (*p == ' ' && p[1] >= '0' && p[1] <= '9') {
            prior = 0;
            for (p++; *p >= '0' && *p <= '9' && prior < 200; p++) prior = prior * 10 + (size_t)(*p - '0');
        }
        p_free(ldata);
        start_slot = (unsigned)((prior + 19) / 20);
        if (start_slot > 10) start_slot = 10;
    } else if (lgot != P_MISSING) {
        p_free(ldata);
        set_fail_kind(kind_out, p_oom() ? ARCHIVE_FAIL_OOM : ARCHIVE_FAIL_READ);
        text_free(&day), text_free(&sdir), text_free(&mark), text_free(&unique);
        return S_DAMAGED;
    }

    /* Account for any incomplete slots from yesterday (UTC day - 1, no .done and not voided): a thread suspended
       between p_now() and rename/MoveFileExW across UTC midnight can remove at most 1 live post on the new day,
       so reserve 1 post per incomplete yesterday slot (at most 10, leaving daily_budget in [190..200]). */
    text yday = {0};
    if (now >= 86400ull * 1000000ull) {
        add_time(&yday, now - 86400ull * 1000000ull);
        if (yday.data) yday.data[yday.length = 10] = 0;
    }
    if (yday.failed) {
        text_free(&yday);
        set_fail_kind(kind_out, ARCHIVE_FAIL_OOM);
        text_free(&day), text_free(&sdir), text_free(&mark), text_free(&unique);
        return S_DAMAGED;
    }
    size_t y_incomplete = 0;
    s_result yres = yday.length == 10 ? count_yesterday_incomplete(sdir.data, yday.data, &y_incomplete, kind_out) : S_OK;
    text_free(&yday);
    if (yres != S_OK) {
        text_free(&day), text_free(&sdir), text_free(&mark), text_free(&unique);
        return yres;
    }
    size_t daily_budget = y_incomplete >= 10 ? 190 : 200 - y_incomplete;
    unsigned end_slot = (unsigned)((daily_budget + 19) / 20);
    if (end_slot > 10) end_slot = 10;

    uint64_t day_start = (now / (86400ull * 1000000ull)) * (86400ull * 1000000ull);
    uint64_t day_end = day_start + 86400ull * 1000000ull;
    s_result res = S_OK;
    bool exhausted = false;
    bool owner_expired = false;
    msg_snap_state daily_snap = {0};
    moved_list daily_moved = {0};
    arch_seen_cache daily_acache = {0};
    bool have_held = false;
    unsigned held_slot = 0;
    text held_sp = {0}, held_dp = {0};
    uint64_t held_claim_now = 0;
    unsigned next_scan = start_slot;
    for (;;) {
        unsigned slot = 0;
        text sp = {0}, dp = {0};
        uint64_t claim_now = 0;
        if (have_held) {
            slot = held_slot, sp = held_sp, dp = held_dp, claim_now = held_claim_now;
            have_held = false, held_sp = (text){0}, held_dp = (text){0};
        } else {
            bool claimed = false;
            while (next_scan < end_slot) {
                unsigned cand = next_scan++;
                if (try_claim_daily_slot(sdir.data, day.data, cand, day_start, day_end, unique.data, mark.data,
                                         kind_out, &sp, &dp, &claim_now, &owner_expired, &res)) {
                    slot = cand;
                    claimed = true;
                    break;
                }
                if (owner_expired || res != S_OK) break;
            }
            if (!claimed) break;
        }
        if (pause) pause(pause_user, "after-slot-claim");
        /* This process exclusively owns slot `slot` for at most slot_cap (<= 20) jobs; run its batch with
           heartbeat/deadline control and write .done.<slot> only on non-damaged, non-expired completion. */
        size_t slot_cap = daily_budget - (size_t)slot * 20;
        if (slot_cap > 20) slot_cap = 20;
        size_t moved = 0;
        unsigned long holds_before = p_holds_held();
        archive_slot_ctl ctl = {
            .slot_path = sp.data,
            .mark_path = mark.data,
            .unique = unique.data,
            .last_beat = claim_now,
            .day_start = day_start,
            .day_end = day_end,
            .kind_out = kind_out,
            .pause = pause,
            .pause_user = pause_user,
        };
#ifdef HELIO_TEST_HOOKS
        s_result ar;
        if (archive_fail_daily_hold) {
            p_test_note_hold();
            ar = S_DAMAGED;
        } else {
            ar = archive_store_ex(folder, slot_cap, &moved, report, kind_out, &ctl, &daily_snap, &daily_moved, &daily_acache, pause, pause_user);
        }
#else
        s_result ar = archive_store_ex(folder, slot_cap, &moved, report, kind_out, &ctl, &daily_snap, &daily_moved, &daily_acache, pause, pause_user);
#endif
        if (ar == S_DAMAGED) {
            if (p_holds_held() != holds_before) set_fail_kind(kind_out, ARCHIVE_FAIL_HELD);
            if (!ctl.spent) {
#ifdef HELIO_TEST_HOOKS
                p_result rm = archive_fail_slot_remove ? P_FAILED : p_remove(sp.data);
#else
                p_result rm = p_remove(sp.data);
#endif
                if (rm != P_OK && rm != P_MISSING)
                    set_fail_kind_cleanup(kind_out, ARCHIVE_FAIL_WRITE);
            }
            text_free(&sp), text_free(&dp);
            res = S_DAMAGED;
            break;
        }
        if (ctl.expired || !slot_ctl_beat(&ctl)) {
            cleanup_aborted_daily_slot(&ctl, sp.data, mark.data, kind_out, &owner_expired, &res);
            text_free(&sp), text_free(&dp);
            break;
        }
        /* Pre-claim the next free slot BEFORE deferring sweep_late_tails and writing .done.<slot>. If no later slot
           is won, we still hold `slot` live and fenced, so we sweep all daily_moved right now before writing .done.<slot>. */
        bool snap_done = (ar == S_NOTHING) || (daily_snap.loaded && daily_snap.cursor >= daily_snap.snap.count);
        if (daily_moved.count > 0 && !snap_done) {
            if (pause) pause(pause_user, "before-next-slot-claim");
            while (next_scan < end_slot) {
                unsigned cand = next_scan++;
                if (try_claim_daily_slot(sdir.data, day.data, cand, day_start, day_end, unique.data, mark.data,
                                         kind_out, &held_sp, &held_dp, &held_claim_now, &owner_expired, &res)) {
                    held_slot = cand;
                    have_held = true;
                    break;
                }
                if (owner_expired || res != S_OK) break;
            }
            if (owner_expired || res != S_OK) {
                cleanup_aborted_daily_slot(&ctl, sp.data, mark.data, kind_out, &owner_expired, &res);
                text_free(&sp), text_free(&dp);
                break;
            }
        }
        if (daily_moved.count > 0 && !have_held) {
            s_result sr = sweep_late_tails(folder, &daily_moved, &ctl, pause, pause_user, report, kind_out);
            moved_list_free(&daily_moved);
            if (ctl.expired || ctl.beat_failed || sr != S_OK) {
                if (sr != S_OK) res = S_DAMAGED;
                cleanup_aborted_daily_slot(&ctl, sp.data, mark.data, kind_out, &owner_expired, &res);
                text_free(&sp), text_free(&dp);
                break;
            }
        }
        if (pause) pause(pause_user, "before-slot-done");
        if (!slot_ctl_beat(&ctl)) {
            cleanup_aborted_daily_slot(&ctl, sp.data, mark.data, kind_out, &owner_expired, &res);
            text_free(&sp), text_free(&dp);
            break;
        }
#ifdef HELIO_TEST_HOOKS
        p_result dw;
        if (archive_fail_slot_done == 1) dw = P_FAILED;
        else {
            dw = p_write(dp.data, "done\n", 5, false, unique.data);
            if (archive_fail_slot_done == 2 && dw == P_OK) dw = P_UNFLUSHED;
        }
#else
        p_result dw = p_write(dp.data, "done\n", 5, false, unique.data);
#endif
        if (dw != P_OK && dw != P_EXISTS) {
            set_fail_kind(kind_out, p_oom() ? ARCHIVE_FAIL_OOM : ARCHIVE_FAIL_WRITE);
            if (!ctl.spent) {
                bool done_gone = true;
                if (dw == P_UNFLUSHED) {
                    p_result drm = p_remove(dp.data);
                    done_gone = (drm == P_OK || drm == P_MISSING);
                }
                if (done_gone) {
                    p_result rm = p_remove(sp.data);
                    if (rm != P_OK && rm != P_MISSING)
                        set_fail_kind_cleanup(kind_out, ARCHIVE_FAIL_WRITE);
                }
            }
            text_free(&sp), text_free(&dp);
            res = S_DAMAGED;
            break;
        }
        text_free(&sp), text_free(&dp);
        if (snap_done) {
            exhausted = true;
            break;
        }
    }
    if (have_held) {
#ifdef HELIO_TEST_HOOKS
        p_result rm = archive_fail_slot_remove ? P_FAILED : p_remove(held_sp.data);
#else
        p_result rm = p_remove(held_sp.data);
#endif
        if (rm != P_OK && rm != P_MISSING) {
            set_fail_kind_cleanup(kind_out, ARCHIVE_FAIL_WRITE);
            res = S_DAMAGED;
        }
        text_free(&held_sp), text_free(&held_dp);
    }
    dir_snap_free(&daily_snap.snap);
    moved_list_free(&daily_moved);
    arch_seen_cache_free(&daily_acache);
    uint64_t fin_now = p_now();
    if (res == S_OK && !owner_expired && fin_now >= day_start && fin_now < day_end) {
        /* Publish .archived through a monotonic .closing.<gen> barrier/revocation record and a per-publisher
           .pub.<unique> p_move_excl source: (1) pre-check slots, (2) acquire .closing.<gen> exclusively
           (storing `<close_ts> <unique>\n`), (3) check .closing.<gen>.void, (4) create .pub.<unique>
           (storing `<close_ts>\n`), (5) re-check .closing.<gen>.void in case retirement raced creation,
           (6) re-verify all slots [start_slot..10), (7) kernel-atomically move .pub.<unique> -> .archived
           via p_move_excl, and (8) release .closing.<gen>. Stale barriers are retired via .void + .pub unlink
           + .closing unlink, and sweep_orphan_pubs recovers any post-retirement orphan .pub.<unique> left if
           the publisher died between (4) and (5) or across UTC rollover. */
        bool all_finished = false;
        res = slots_all_finished(sdir.data, day.data, start_slot, end_slot, exhausted, fin_now, &all_finished, kind_out);
        if (res == S_OK && all_finished) {
            bool cls_live = false;
            unsigned cgen = 0;
            uint64_t close_ts = p_now();
            res = closing_probe(sdir.data, day.data, close_ts, unique.data, &cls_live, &cgen, kind_out);
            if (res == S_OK && !cls_live) {
                text cg = {0}, cv = {0}, pub = {0}, pbody = {0}, cbody = {0};
                add_closing_gen(&cg, sdir.data, day.data, cgen, NULL);
                add_closing_gen(&cv, sdir.data, day.data, cgen, ".void");
                add_pub_path(&pub, sdir.data, day.data, unique.data);
                add_number(&pbody, close_ts, 0), add(&pbody, "\n");
                add_number(&cbody, close_ts, 0), add(&cbody, " "), add(&cbody, unique.data), add(&cbody, "\n");
                bool oom = cg.failed || cv.failed || pub.failed || pbody.failed || cbody.failed;
                /* Acquire .closing.<gen> (naming <unique>) before creating .pub.<unique> so normal retirement
                   discovers and unlinks .pub.<unique> through .closing.<gen>; any post-retirement orphan created
                   by a publisher that dies between .pub.<unique> creation and its second .void check is cleaned
                   up by sweep_orphan_pubs once stale (>= 60s) or once .archived exists. */
                p_result cw = oom ? P_FAILED : p_create_excl(cg.data, cbody.data, cbody.length);
                text_free(&cbody);
                if (cw == P_OK) {
                    if (pause) pause(pause_user, "after-closing-claim");
                    /* Verify generation cgen was not retired before our exclusive create landed. */
                    uint64_t vmt = 0;
                    p_result vr = p_file_mtime(cv.data, &vmt);
                    bool retired = (vr == P_OK);
                    if (vr != P_OK && vr != P_MISSING) {
                        set_fail_kind(kind_out, p_oom() ? ARCHIVE_FAIL_OOM : ARCHIVE_FAIL_READ);
                        res = S_DAMAGED;
                    }
                    bool pub_created = false;
                    bool pub_gone = false;
                    bool published = false;
                    bool expired_by_peer = false;
                    if (res == S_OK && !retired) {
                        if (pause) pause(pause_user, "before-pub-create");
                        p_result pw = p_create_excl(pub.data, pbody.data, pbody.length);
                        if (pw == P_OK) {
                            pub_created = true;
                            if (pause) pause(pause_user, "after-pub-create");
                            /* Re-check .void in case retirement raced .pub.<unique> creation. */
                            p_result vr2 = p_file_mtime(cv.data, &vmt);
                            if (vr2 == P_OK) retired = true;
                            else if (vr2 != P_MISSING) {
                                set_fail_kind(kind_out, p_oom() ? ARCHIVE_FAIL_OOM : ARCHIVE_FAIL_READ);
                                res = S_DAMAGED;
                            }
                        } else {
                            if (pw == P_UNFLUSHED) {
                                p_result prm = p_remove(pub.data);
                                if (prm != P_OK && prm != P_MISSING) {
                                    pub_created = true;
                                    set_fail_kind_cleanup(kind_out, ARCHIVE_FAIL_WRITE);
                                }
                            }
                            set_fail_kind(kind_out, p_oom() ? ARCHIVE_FAIL_OOM : ARCHIVE_FAIL_WRITE);
                            res = S_DAMAGED;
                        }
                    }
                    bool verified = false;
                    if (res == S_OK && !retired && pub_created) {
                        res = slots_all_finished(sdir.data, day.data, start_slot, end_slot, exhausted, p_now(),
                                                 &verified, kind_out);
                    }
                    uint64_t pub_now = p_now();
                    if (res == S_OK && !retired && pub_created && verified && pub_now >= day_start && pub_now < day_end) {
                        /* Kernel-atomic publication: p_move_excl(pub, mark) fails with P_MISSING if
                           retirement unlinked this publisher's unique .pub.<unique> while suspended. */
                        p_result wr = p_move_excl(pub.data, mark.data);
                        if (wr == P_OK) {
                            published = true;
                            pub_gone = true;
                        } else if (wr == P_MISSING) {
                            pub_gone = true;
                            expired_by_peer = true;
                        } else if (wr == P_EXISTS) {
                            p_result msr = p_sync(mark.data);
                            if (msr == P_OK) {
                                published = true;
                            } else {
                                set_fail_kind(kind_out, p_oom() ? ARCHIVE_FAIL_OOM : ARCHIVE_FAIL_WRITE);
                                res = S_DAMAGED;
                            }
                        } else {
                            if (wr == P_UNFLUSHED) {
                                p_result mrm = p_remove(mark.data);
                                if (mrm != P_OK && mrm != P_MISSING)
                                    set_fail_kind_cleanup(kind_out, ARCHIVE_FAIL_WRITE);
                            }
                            set_fail_kind(kind_out, p_oom() ? ARCHIVE_FAIL_OOM : ARCHIVE_FAIL_WRITE);
                            res = S_DAMAGED;
                        }
                    }
                    if (pub_created && !pub_gone) {
                        p_result prm = p_remove(pub.data);
                        if (prm == P_OK || prm == P_MISSING) {
                            pub_gone = true;
                        } else if (!published || res == S_DAMAGED) {
                            set_fail_kind_cleanup(kind_out, ARCHIVE_FAIL_WRITE);
                            res = S_DAMAGED;
                        }
                    }
                    if (!expired_by_peer && (!pub_created || pub_gone)) {
                        p_result crm = p_remove(cg.data);
                        if (crm != P_OK && crm != P_MISSING && (!published || res == S_DAMAGED)) {
                            set_fail_kind_cleanup(kind_out, ARCHIVE_FAIL_WRITE);
                            res = S_DAMAGED;
                        }
                    }
                } else if (cw != P_EXISTS) {
                    if (cw == P_UNFLUSHED && !cg.failed) {
                        p_result crm = p_remove(cg.data);
                        if (crm != P_OK && crm != P_MISSING) set_fail_kind_cleanup(kind_out, ARCHIVE_FAIL_WRITE);
                    }
                    set_fail_kind(kind_out, (oom || p_oom()) ? ARCHIVE_FAIL_OOM : ARCHIVE_FAIL_WRITE);
                    res = S_DAMAGED;
                }
                text_free(&pbody);
                text_free(&cg), text_free(&cv), text_free(&pub);
            }
        }
    }
    if (res == S_OK) res = sweep_orphan_pubs(folder, day.data, p_now(), unique.data, kind_out, pause, pause_user);
    text_free(&day), text_free(&sdir), text_free(&mark), text_free(&unique);
    return res;
}

s_result archive_daily(const char *folder, text *report, void (*pause)(void *user, const char *stage), void *pause_user) {
    return archive_daily_ex(folder, report, NULL, pause, pause_user);
}

typedef struct {
    const char *id;
    size_t id_len;
    unsigned min_link;
    bool has_higher;
} arch_gap_ctx;

static bool scan_arch_gap(void *user, const char *name) {
    arch_gap_ctx *g = user;
    size_t n = len(name);
    if (n <= g->id_len + 6) return true;
    for (size_t i = 0; i < g->id_len; i++)
        if (name[i] != g->id[i]) return true;
    if (name[g->id_len] != '.') return true;
    unsigned idx = 0;
    if (parse_link_index(name + g->id_len + 1, &idx) && idx > g->min_link) {
        g->has_higher = true;
        return false;
    }
    return true;
}

static s_result archive_read_job_ex(store *s, const message *m, const str_list *known_links, job *out) {
    *out = (job){.state = OPEN};
    char month[8];
    if (!valid_id(m->id) || !archive_month(m->id, month)) {
        s->why = "that is not a message id";
        return S_DAMAGED;
    }
    if (check_arch_dirs(s->folder, month) != S_OK) {
        s->why = "the archive folder is not a real directory";
        return S_DAMAGED;
    }
    for (; out->links < MOST_LINKS; out->links++) {
        text ev = {0};
        arch_at at = {0};
        link_suffix(&ev, out->links);
        if (!ev.failed) arch_at_of(&at, s->folder, month, m->id, ev.data);
        char *data = NULL;
        size_t length = 0;
        p_result r = ev.failed || at.name.failed ? P_FAILED : arch_read(&at, MOST_FILE, &data, &length);
        text_free(&ev), arch_at_free(&at);
        if (r == P_MISSING) {
            if (known_links) {
                if (known_links->count != out->links) {
                    s->why = "a step of this job is missing";
                    return S_DAMAGED;
                }
            } else {
                arch_gap_ctx g = {.id = m->id, .id_len = len(m->id), .min_link = out->links, .has_higher = false};
                p_result lr = arch_list(s->folder, month, scan_arch_gap, &g, NULL);
                if (lr != P_OK) {
                    s->why = "the archive cannot be read";
                    return S_DAMAGED;
                }
                if (g.has_higher) {
                    s->why = "a step of this job is missing";
                    return S_DAMAGED;
                }
            }
            if (out->state != DONE && out->state != REFUSED) {
                s->why = "an archived job is incomplete";
                return S_DAMAGED;
            }
            return S_OK;
        }
        if (r != P_OK || len(data) != length) {
            if (r == P_OK) p_free(data);
            s->why = "a step of this job cannot be read";
            return S_DAMAGED;
        }
        bool ok = store_apply_step(m, out, data);
        p_free(data);
        if (!ok) {
            s->why = "a step of this job is damaged";
            return S_DAMAGED;
        }
    }
    if (known_links && known_links->count != out->links) {
        s->why = "a step of this job is missing";
        return S_DAMAGED;
    }
    if (out->state != DONE && out->state != REFUSED) {
        s->why = "an archived job is incomplete";
        return S_DAMAGED;
    }
    return S_OK;
}

s_result archive_read_job(store *s, const message *m, job *out) {
    return archive_read_job_ex(s, m, NULL, out);
}

static const dir_snap *active_every_snap;
static const char *active_every_folder;
static char active_every_month[8];

static bool snap_matches(const char *folder, const char *month) {
    return active_every_snap && active_every_folder && same(active_every_folder, folder) && same(active_every_month, month);
}

static void snap_scan_prefix(const dir_snap *snap, const char *prefix, bool (*each)(void *user, const char *name), void *user) {
    size_t lo = 0, hi = snap->count;
    while (lo < hi) {
        size_t mid = lo + (hi - lo) / 2;
        if (compare(snap->buf + snap->offs[mid], prefix) < 0) lo = mid + 1;
        else hi = mid;
    }
    for (size_t i = lo; i < snap->count; i++) {
        const char *name = snap->buf + snap->offs[i];
        if (!starts(name, prefix)) break;
        if (!each(user, name)) break;
    }
}

s_result archive_each_step(store *s, const message *m,
                           bool (*each)(void *user, const char *what, const char *lane, const char *session, const char *time_iso, const char *note),
                           void *user) {
    job cur = {.state = OPEN};
    char month[8];
    if (!valid_id(m->id) || !archive_month(m->id, month)) {
        s->why = "that is not a message id";
        return S_DAMAGED;
    }
    if (check_arch_dirs(s->folder, month) != S_OK) {
        s->why = "the archive folder is not a real directory";
        return S_DAMAGED;
    }
    for (; cur.links < MOST_LINKS; cur.links++) {
        text ev = {0};
        arch_at at = {0};
        link_suffix(&ev, cur.links);
        if (!ev.failed) arch_at_of(&at, s->folder, month, m->id, ev.data);
        char *data = NULL;
        size_t length = 0;
        p_result r = ev.failed || at.name.failed ? P_FAILED : arch_read(&at, MOST_FILE, &data, &length);
        text_free(&ev), arch_at_free(&at);
        if (r == P_MISSING) {
            arch_gap_ctx g = {.id = m->id, .id_len = len(m->id), .min_link = cur.links, .has_higher = false};
            p_result lr = P_OK;
            if (snap_matches(s->folder, month)) {
                text lpfx = {0};
                add(&lpfx, m->id), add(&lpfx, ".link.");
                if (lpfx.failed) lr = P_FAILED;
                else snap_scan_prefix(active_every_snap, lpfx.data, scan_arch_gap, &g);
                text_free(&lpfx);
            } else {
                lr = arch_list(s->folder, month, scan_arch_gap, &g, NULL);
            }
            if (lr != P_OK) {
                s->why = lr == P_HELD ? FOLDER_HELD : "the archive cannot be read";
                return S_DAMAGED;
            }
            if (g.has_higher) {
                s->why = "a step of this job is missing";
                return S_DAMAGED;
            }
            if (cur.state != DONE && cur.state != REFUSED) {
                s->why = "an archived job is incomplete";
                return S_DAMAGED;
            }
            return S_OK;
        }
        if (r != P_OK || len(data) != length) {
            if (r == P_OK) p_free(data);
            s->why = r == P_HELD ? FOLDER_HELD : "a step of this job cannot be read";
            return S_DAMAGED;
        }
        char what[16], by[72], session[72], when[24], note[MOST_NOTE + 1];
        bool ok = store_apply_step_info(m, &cur, data, what, by, session, when, note);
        p_free(data);
        if (!ok) {
            s->why = "a step of this job is damaged";
            return S_DAMAGED;
        }
        if (!each(user, what, by, session, when, note)) {
            s->why = "out of memory";
            return S_DAMAGED;
        }
    }
    if (cur.state != DONE && cur.state != REFUSED) {
        s->why = "an archived job is incomplete";
        return S_DAMAGED;
    }
    return S_OK;
}

s_result archive_write_seen(store *s, const char *id, const char *seen_event, bool *created_out) {
    if (created_out) *created_out = false;
    char month[8];
    if (!valid_id(id) || !archive_month(id, month)) {
        s->why = "that is not a message id";
        return S_REFUSED;
    }
    if (check_arch_dirs(s->folder, month) != S_OK) {
        s->why = "the archive folder is not a real directory";
        return S_DAMAGED;
    }
    text unique = {0};
    arch_at at = {0};
    arch_at_of(&at, s->folder, month, id, seen_event);
    add_number(&unique, p_tick(), 0);
    p_result r = at.name.failed || unique.failed ? P_FAILED : arch_write(&at, ARCHIVE_SEEN, len(ARCHIVE_SEEN), false, unique.data, "before-arch-seen");
    text_free(&unique);
    if (r == P_OK) {
        arch_at_free(&at);
        if (created_out) *created_out = true;
        return S_OK;
    }
    if (r == P_EXISTS) {
        char *data = NULL;
        size_t length = 0;
        p_result rr = arch_read(&at, MOST_FILE, &data, &length);
        arch_at_free(&at);
        bool ok = rr == P_OK && length == len(ARCHIVE_SEEN) && same(data, ARCHIVE_SEEN);
        p_free(data);
        if (ok) return S_OK;
        s->why = "a seen mark is damaged";
        return S_DAMAGED;
    }
    arch_at_free(&at);
    s->why = r == P_UNFLUSHED ? "the store cannot be flushed" : "the archive cannot be written";
    return S_DAMAGED;
}

struct archive_month_names {
    struct archive_month_names *next;
    char month[8];
    str_list names;
    bool known;
};

static bool push_name(void *user, const char *name) { return list_push(user, name, len(name)); }

bool archive_may_hold(store *s, const char *id, const char *event) {
    char month[8];
    if (!s->fixed || !valid_id(id) || !archive_month(id, month)) return true;
    struct archive_month_names *m = s->months;
    while (m && !same(m->month, month)) m = m->next;
    if (!m) {
        if (!(m = p_alloc(sizeof *m))) return true;
        memcpy(m->month, month, sizeof month);
        m->next = s->months, s->months = m;
        s_result dirs = check_arch_dirs(s->folder, month);
        m->known = dirs == S_NOTHING || (dirs == S_OK && arch_list(s->folder, month, push_name, &m->names, NULL) == P_OK && !m->names.failed);
        sort_list(&m->names);
    }
    if (!m->known) return true;
    text name = {0};
    add(&name, id), add(&name, "."), add(&name, event);
    size_t low = 0, high = name.failed ? 0 : m->names.count;
    while (low < high) {
        size_t mid = low + (high - low) / 2;
        if (compare(m->names.items[mid], name.data) < 0) low = mid + 1;
        else high = mid;
    }
    bool may = name.failed || (low < m->names.count && same(m->names.items[low], name.data));
    text_free(&name);
    return may;
}

void archive_months_free(store *s) {
    while (s->months) {
        struct archive_month_names *m = s->months;
        s->months = m->next;
        list_free(&m->names), p_free(m);
    }
}

s_result archive_was_seen(store *s, const char *id, const char *seen_event, bool *seen_out) {
    *seen_out = false;
    if (!archive_may_hold(s, id, seen_event)) return S_OK;
    char month[8];
    if (!valid_id(id) || !archive_month(id, month)) return S_OK;
    s_result dirs = check_arch_dirs(s->folder, month);
    if (dirs == S_NOTHING) return S_OK;
    if (dirs != S_OK) {
        s->why = "the archive folder is not a real directory";
        return S_DAMAGED;
    }
    arch_at at = {0};
    arch_at_of(&at, s->folder, month, id, seen_event);
    char *data = NULL;
    size_t length = 0;
    p_result r = at.name.failed ? P_FAILED : arch_read(&at, MOST_FILE, &data, &length);
    arch_at_free(&at);
    if (r == P_MISSING) return S_OK;
    bool ok = r == P_OK && length == len(ARCHIVE_SEEN) && same(data, ARCHIVE_SEEN);
    p_free(data);
    if (!ok) {
        s->why = "a seen mark is damaged";
        return S_DAMAGED;
    }
    *seen_out = true;
    return S_OK;
}

typedef struct {
    const char *pfx;
    size_t id_n;
    str_list marks;
} arch_lane_marks;

static bool collect_arch_lane_mark(void *user, const char *name) {
    arch_lane_marks *a = user;
    if (!starts(name, a->pfx)) return true;
    const char *ev = name + a->id_n + 1;
    if (!store_valid_seen_event(ev)) return true;
    return list_push(&a->marks, ev, len(ev));
}

s_result archive_lane_any_seen(store *s, const char *id, const char *lane, bool *seen_out) {
    *seen_out = false;
    if (!archive_may_hold(s, id, "post")) return S_OK;
    char month[8];
    if (!valid_id(id) || !archive_month(id, month)) return S_OK;
    s_result dirs = check_arch_dirs(s->folder, month);
    if (dirs == S_NOTHING) return S_OK;
    if (dirs != S_OK) {
        s->why = "the archive folder is not a real directory";
        return S_DAMAGED;
    }
    if (!arch_post_exists(s->folder, id)) return S_OK;
    text pfx = {0};
    add(&pfx, id), add(&pfx, ".seen.");
    for (const char *p = lane; *p; p++) add_bytes(&pfx, *p == '/' ? "+" : p, 1);
    add(&pfx, "+");
    if (pfx.failed) return text_free(&pfx), s->why = "out of memory", S_DAMAGED;
    arch_lane_marks a = {.pfx = pfx.data, .id_n = len(id)};
    p_result lr = arch_list(s->folder, month, collect_arch_lane_mark, &a, NULL);
    text_free(&pfx);
    if (lr != P_OK || a.marks.failed) {
        list_free(&a.marks);
        s->why = a.marks.failed ? "out of memory" : "the archive folder cannot be read";
        return S_DAMAGED;
    }
    for (size_t i = 0; i < a.marks.count; i++) {
        arch_at at = {0};
        arch_at_of(&at, s->folder, month, id, a.marks.items[i]);
        char *data = NULL;
        size_t length = 0;
        p_result rr = at.name.failed ? P_FAILED : arch_read(&at, MOST_FILE, &data, &length);
        arch_at_free(&at);
        if (rr == P_MISSING) continue;
        bool ok = rr == P_OK && length == len(ARCHIVE_SEEN) && same(data, ARCHIVE_SEEN);
        p_free(data);
        if (!ok) {
            list_free(&a.marks);
            s->why = "a seen mark is damaged";
            return S_DAMAGED;
        }
        list_free(&a.marks);
        *seen_out = true;
        return S_OK;
    }
    list_free(&a.marks);
    return S_OK;
}

typedef struct {
    const char *pfx;
    const char *bare;
    size_t id_n;
    str_list marks;
    bool bad;
} arch_all_seen_ctx;

static bool collect_arch_all_seen(void *user, const char *name) {
    arch_all_seen_ctx *a = user;
    if (same(name, a->bare)) return a->bad = true, true;
    if (!starts(name, a->pfx)) return true;
    const char *ev = name + a->id_n + 1;
    if (!store_valid_seen_event(ev)) return a->bad = true, true;
    for (const char *p = ev; *p; p++)
        if (*p == '~') return true; /* exclude owner alert marks */
    return list_push(&a->marks, ev, len(ev));
}

s_result archive_each_seen_mark(const char *folder, const char *id,
                                bool (*each)(void *user, const char *event), void *user, const char **why) {
    char month[8];
    if (!valid_id(id) || !archive_month(id, month)) return S_OK;
    s_result dirs = check_arch_dirs(folder, month);
    if (dirs == S_NOTHING) return S_OK;
    if (dirs != S_OK) {
        if (why) *why = "the archive folder is not a real directory";
        return S_DAMAGED;
    }
    if (!arch_post_exists(folder, id)) return S_OK;
    text pfx = {0}, bare = {0};
    add(&pfx, id), add(&pfx, ".seen.");
    add(&bare, id), add(&bare, ".seen");
    if (pfx.failed || bare.failed) {
        text_free(&pfx), text_free(&bare);
        if (why) *why = "out of memory";
        return S_DAMAGED;
    }
    arch_all_seen_ctx a = {.pfx = pfx.data, .bare = bare.data, .id_n = len(id)};
    p_result lr = P_OK;
    if (snap_matches(folder, month)) snap_scan_prefix(active_every_snap, bare.data, collect_arch_all_seen, &a);
    else lr = arch_list(folder, month, collect_arch_all_seen, &a, NULL);
    text_free(&pfx), text_free(&bare);
    bool oom = a.marks.failed;
    if (lr != P_OK || oom || a.bad) {
        list_free(&a.marks);
        if (why) *why = oom ? "out of memory" : a.bad ? "a seen mark is damaged" : lr == P_HELD ? FOLDER_HELD : "the archive folder cannot be read";
        return S_DAMAGED;
    }
    sort_list(&a.marks);
    for (size_t i = 0; i < a.marks.count; i++) {
        arch_at at = {0};
        arch_at_of(&at, folder, month, id, a.marks.items[i]);
        char *data = NULL;
        size_t length = 0;
        p_result rr = at.name.failed ? P_FAILED : arch_read(&at, MOST_FILE, &data, &length);
        arch_at_free(&at);
        if (rr == P_MISSING) continue;
        bool ok = rr == P_OK && length == len(ARCHIVE_SEEN) && same(data, ARCHIVE_SEEN);
        p_free(data);
        if (!ok) {
            list_free(&a.marks);
            if (why) *why = rr == P_HELD ? FOLDER_HELD : "a seen mark is damaged";
            return S_DAMAGED;
        }
        if (!each(user, a.marks.items[i])) {
            list_free(&a.marks);
            if (why) *why = "out of memory";
            return S_DAMAGED;
        }
    }
    list_free(&a.marks);
    return S_OK;
}

static bool valid_month_name(const char *name) {
    if (len(name) != 7 || name[4] != '-') return false;
    for (int i = 0; i < 7; i++)
        if (i != 4 && (name[i] < '0' || name[i] > '9')) return false;
    int mon = (name[5] - '0') * 10 + (name[6] - '0');
    return mon >= 1 && mon <= 12;
}

typedef struct {
    str_list months;
    str_list bad;
    bool failed;
} month_list_ctx;

static bool gather_months(void *user, const char *name) {
    month_list_ctx *m = user;
    if (valid_month_name(name)) {
        if (!list_push(&m->months, name, len(name))) return m->failed = true, false;
    } else {
        if (!list_push(&m->bad, name, len(name))) return m->failed = true, false;
    }
    return true;
}

static void sift_cstr(const char **items, size_t root, size_t count) {
    while (root * 2 + 1 < count) {
        size_t child = root * 2 + 1;
        if (child + 1 < count && compare(items[child], items[child + 1]) < 0) child++;
        if (compare(items[root], items[child]) >= 0) return;
        const char *swap = items[root];
        items[root] = items[child], items[child] = swap;
        root = child;
    }
}

static void sort_cstrs(const char **items, size_t count) {
    for (size_t i = count / 2; i-- > 0;) sift_cstr(items, i, count);
    for (size_t n = count; n > 1;) {
        const char *swap = items[0];
        items[0] = items[--n], items[n] = swap;
        sift_cstr(items, 0, n);
    }
}

static bool was_emitted_sorted(const char *const *sorted, size_t count, const char *id) {
    size_t low = 0, high = count;
    while (low < high) {
        size_t mid = low + (high - low) / 2;
#ifdef HELIO_TEST_HOOKS
        archive_emitted_cmps++;
#endif
        int ord = compare(sorted[mid], id);
        if (!ord) return true;
        if (ord < 0) low = mid + 1;
        else high = mid;
    }
    return false;
}

static bool gather_arch_snap(void *user, const char *name) {
    dir_snap *snap = user;
    size_t n = len(name);
    if (n > 5 && same(name + n - 5, ".part")) return true;
    const char *dot = name;
    while (*dot && *dot != '.') dot++;
    if (!*dot) return true;
    return dir_snap_push(snap, name);
}

s_result archive_read_landed_one(const char *folder, const char *id, const char *commit) {
    char month[8];
    if (!valid_id(id) || !archive_month(id, month)) return S_NOTHING;
    text ev = {0};
    arch_at ap = {0};
    add(&ev, "landed."), add(&ev, commit);
    if (ev.failed || !store_valid_landed_event(ev.data)) {
        text_free(&ev);
        return S_DAMAGED;
    }
    arch_at_of(&ap, folder, month, id, ev.data);
    text_free(&ev);
    char *data = NULL;
    size_t length = 0;
    p_result r = ap.name.failed ? P_FAILED : arch_read(&ap, MOST_FILE, &data, &length);
    arch_at_free(&ap);
    if (r == P_MISSING) return S_NOTHING;
    if (r != P_OK) return S_DAMAGED;
    bool ok = store_valid_landed_payload(data, length, commit);
    p_free(data);
    return ok ? S_OK : S_DAMAGED;
}

s_result archive_promote_landed(const char *folder, const char *id, const char *commit, const char **why) {
    char month[8];
    if (!valid_id(id) || !archive_month(id, month)) {
        if (why) *why = "the message id has no valid date";
        return S_DAMAGED;
    }
    if (!ensure_archive_month(folder, month)) {
        if (why) *why = "archive folder cannot be created";
        return S_DAMAGED;
    }
    text ev = {0}, src = {0};
    arch_at dst = {0};
    add(&ev, "landed."), add(&ev, commit);
    if (ev.failed || !store_valid_landed_event(ev.data)) {
        text_free(&ev);
        if (why) *why = "a landed mark is damaged";
        return S_DAMAGED;
    }
    live_path(folder, &src, id, ev.data);
    arch_at_of(&dst, folder, month, id, ev.data);
    text_free(&ev);
    const char *cwhy = NULL;
    s_result cr = (src.failed || dst.name.failed) ? (cwhy = "out of memory", S_DAMAGED) : copy_durable_ex(src.data, &dst, &cwhy, NULL, NULL, NULL, NULL, NULL, "before-landed-promote");
    if (cr == S_DAMAGED) {
        text_free(&src), arch_at_free(&dst);
        if (why) *why = cwhy ? cwhy : "an archive copy cannot be written";
        return S_DAMAGED;
    }
    p_result rm = p_remove(src.data);
    text_free(&src), arch_at_free(&dst);
    if (rm != P_OK && rm != P_MISSING) {
        if (why) *why = "a landed mark could not be removed";
        return S_DAMAGED;
    }
    return S_OK;
}

typedef struct {
    const char *prefix;
    size_t prefix_len;
    const char *bare;
    str_list events;
    bool bad;
} arch_landed_ctx;

static bool gather_arch_landed(void *user, const char *name) {
    arch_landed_ctx *c = user;
    if (same(name, c->bare)) {
        c->bad = true;
        return true;
    }
    if (!starts(name, c->prefix)) return true;
    size_t n = len(name);
    if (n > 5 && same(name + n - 5, ".part")) return true;
    const char *ev = name + (c->prefix_len - 7); /* "landed.<commit>" */
    if (!store_valid_landed_event(ev)) {
        c->bad = true;
        return true;
    }
    return list_push(&c->events, ev, len(ev));
}

static s_result format_arch_landed_events(const store *s, const char *month, const char *id,
                                          str_list *events, text *out, const char **why) {
    /* Also include any un-swept live <id>.landed.* marks from s->names (interrupted archive recovery). */
    text prefix = {0}, bare = {0};
    add(&prefix, id), add(&prefix, ".landed.");
    add(&bare, id), add(&bare, ".landed");
    if (prefix.failed || bare.failed) {
        text_free(&prefix), text_free(&bare);
        if (why) *why = "out of memory";
        return S_DAMAGED;
    }
    str_list live_extra = {0};
    size_t low = 0, high = s->count;
    while (low < high) {
        size_t mid = low + (high - low) / 2;
        if (compare(s->names[mid], bare.data) < 0) low = mid + 1;
        else high = mid;
    }
    for (size_t i = low; i < s->count; i++) {
        if (same(s->names[i], bare.data)) {
            list_free(&live_extra), text_free(&prefix), text_free(&bare);
            if (why) *why = "a landed mark is damaged";
            return S_DAMAGED;
        }
        if (!starts(s->names[i], prefix.data)) {
            if (compare(s->names[i], prefix.data) > 0) break;
            continue;
        }
        const char *ev = s->names[i] + len(id) + 1;
        if (!store_valid_landed_event(ev)) {
            list_free(&live_extra), text_free(&prefix), text_free(&bare);
            if (why) *why = "a landed mark is damaged";
            return S_DAMAGED;
        }
        text lp = {0};
        live_path(s->folder, &lp, id, ev);
        char *ld = NULL;
        size_t ll = 0;
        p_result lr = lp.failed ? P_FAILED : p_read(lp.data, MOST_FILE, &ld, &ll);
        text_free(&lp);
        if (lr == P_MISSING) {
            s_result al = archive_read_landed_one(s->folder, id, ev + 7);
            if (al == S_OK) {
                if (!list_push(&live_extra, ev, len(ev))) {
                    list_free(&live_extra), text_free(&prefix), text_free(&bare);
                    if (why) *why = "out of memory";
                    return S_DAMAGED;
                }
            } else if (al == S_DAMAGED) {
                list_free(&live_extra), text_free(&prefix), text_free(&bare);
                if (why) *why = "an archived landed mark is damaged";
                return S_DAMAGED;
            }
            continue;
        }
        bool ok = lr == P_OK && store_valid_landed_payload(ld, ll, ev + 7);
        p_free(ld);
        if (!ok || !list_push(&live_extra, ev, len(ev))) {
            list_free(&live_extra), text_free(&prefix), text_free(&bare);
            if (why) *why = ok ? "out of memory" : "a landed mark is damaged";
            return S_DAMAGED;
        }
    }
    text_free(&prefix), text_free(&bare);

    sort_list(events);
    sort_list(&live_extra);
    size_t ai = 0, li = 0, shown = 0;
    while (ai < events->count || li < live_extra.count) {
        const char *ev = NULL;
        bool from_arch = false;
        if (ai < events->count && li < live_extra.count) {
            int cmp = compare(events->items[ai], live_extra.items[li]);
            if (cmp < 0) ev = events->items[ai++], from_arch = true;
            else if (cmp > 0) ev = live_extra.items[li++];
            else ev = events->items[ai++], li++, from_arch = true;
        } else if (ai < events->count) {
            ev = events->items[ai++], from_arch = true;
        } else {
            ev = live_extra.items[li++];
        }
        if (from_arch) {
            if (!store_valid_landed_event(ev)) {
                list_free(&live_extra);
                if (why) *why = "a landed mark is damaged";
                return S_DAMAGED;
            }
            arch_at ap = {0};
            arch_at_of(&ap, s->folder, month, id, ev);
            char *data = NULL;
            size_t length = 0;
            p_result r = ap.name.failed ? P_FAILED : arch_read(&ap, MOST_FILE, &data, &length);
            arch_at_free(&ap);
            bool ok = r == P_OK && store_valid_landed_payload(data, length, ev + 7);
            p_free(data);
            if (!ok) {
                list_free(&live_extra);
                if (why) *why = "a landed mark is damaged";
                return S_DAMAGED;
            }
        }
        if (shown) add(out, ",");
        add(out, ev + 7);
        shown++;
    }
    list_free(&live_extra);
    if (out->failed) {
        if (why) *why = "out of memory";
        return S_DAMAGED;
    }
    return S_OK;
}

s_result archive_each_landed(const char *folder, const char *id, bool (*each)(void *user, const char *commit), void *user, const char **why) {
    char month[8];
    if (!valid_id(id) || !archive_month(id, month)) return S_OK;
    text prefix = {0}, bare = {0};
    add(&prefix, id), add(&prefix, ".landed.");
    add(&bare, id), add(&bare, ".landed");
    if (prefix.failed || bare.failed) {
        text_free(&prefix), text_free(&bare);
        if (why) *why = "out of memory";
        return S_DAMAGED;
    }
    arch_landed_ctx ctx = {.prefix = prefix.data, .prefix_len = prefix.length, .bare = bare.data};
    p_result lr = arch_list(folder, month, gather_arch_landed, &ctx, NULL);
    text_free(&prefix), text_free(&bare);
    if (lr == P_MISSING) {
        list_free(&ctx.events);
        return S_OK;
    }
    if (lr != P_OK || ctx.events.failed || ctx.bad) {
        list_free(&ctx.events);
        if (why) *why = ctx.bad ? "a landed mark is damaged" : "the archive month cannot be read";
        return S_DAMAGED;
    }
    sort_list(&ctx.events);
    for (size_t i = 0; i < ctx.events.count; i++) {
        const char *ev = ctx.events.items[i];
        arch_at ap = {0};
        arch_at_of(&ap, folder, month, id, ev);
        char *data = NULL;
        size_t length = 0;
        p_result r = ap.name.failed ? P_FAILED : arch_read(&ap, MOST_FILE, &data, &length);
        arch_at_free(&ap);
        bool ok = r == P_OK && store_valid_landed_payload(data, length, ev + 7);
        p_free(data);
        if (!ok) {
            list_free(&ctx.events);
            if (why) *why = "a landed mark is damaged";
            return S_DAMAGED;
        }
        if (!each(user, ev + 7)) {
            list_free(&ctx.events);
            if (why) *why = "out of memory";
            return S_DAMAGED;
        }
    }
    list_free(&ctx.events);
    return S_OK;
}

s_result archive_each_landed_info(const char *folder, const char *id,
                                  bool (*each)(void *user, const char *lane, const char *session, const char *time_iso, const char *commit),
                                  void *user, const char **why) {
    char month[8];
    if (!valid_id(id) || !archive_month(id, month)) return S_OK;
    text prefix = {0}, bare = {0};
    add(&prefix, id), add(&prefix, ".landed.");
    add(&bare, id), add(&bare, ".landed");
    if (prefix.failed || bare.failed) {
        text_free(&prefix), text_free(&bare);
        if (why) *why = "out of memory";
        return S_DAMAGED;
    }
    arch_landed_ctx ctx = {.prefix = prefix.data, .prefix_len = prefix.length, .bare = bare.data};
    p_result lr = P_OK;
    if (snap_matches(folder, month)) snap_scan_prefix(active_every_snap, bare.data, gather_arch_landed, &ctx);
    else lr = arch_list(folder, month, gather_arch_landed, &ctx, NULL);
    text_free(&prefix), text_free(&bare);
    if (lr == P_MISSING) {
        list_free(&ctx.events);
        return S_OK;
    }
    bool oom = ctx.events.failed;
    if (lr != P_OK || oom || ctx.bad) {
        list_free(&ctx.events);
        if (why) *why = oom ? "out of memory" : ctx.bad ? "a landed mark is damaged" : lr == P_HELD ? FOLDER_HELD : "the archive month cannot be read";
        return S_DAMAGED;
    }
    sort_list(&ctx.events);
    for (size_t i = 0; i < ctx.events.count; i++) {
        const char *ev = ctx.events.items[i];
        arch_at ap = {0};
        arch_at_of(&ap, folder, month, id, ev);
        char *data = NULL;
        size_t length = 0;
        p_result r = ap.name.failed ? P_FAILED : arch_read(&ap, MOST_FILE, &data, &length);
        arch_at_free(&ap);
        char by[72], when[24], session[72];
        bool ok = r == P_OK && store_parse_landed_payload(data, length, ev + 7, by, when, session);
        p_free(data);
        if (!ok) {
            list_free(&ctx.events);
            if (why) *why = r == P_HELD ? FOLDER_HELD : "a landed mark is damaged";
            return S_DAMAGED;
        }
        if (!each(user, by, session, when, ev + 7)) {
            list_free(&ctx.events);
            if (why) *why = "out of memory";
            return S_DAMAGED;
        }
    }
    list_free(&ctx.events);
    return S_OK;
}

size_t archive_every(store *s, char *const *emitted, size_t emitted_count,
                     bool (*visible)(const message *m, void *user),
                     bool (*each)(store *s, const message *m, const job *known, const char *landed, void *user), void *user) {
    month_list_ctx ml = {0};
    p_result r = arch_list(s->folder, NULL, gather_months, &ml, "arch-root-held");
    if (r == P_MISSING) {
        list_free(&ml.months), list_free(&ml.bad);
        return 0;
    }
    if (r != P_OK || ml.failed) {
        list_free(&ml.months), list_free(&ml.bad);
        return 1;
    }
    size_t damaged = ml.bad.count;
    sort_list(&ml.months);
    const char **sorted_emitted = NULL;
    if (emitted_count > 0) {
        sorted_emitted = p_alloc(emitted_count * sizeof *sorted_emitted);
        if (!sorted_emitted) {
            list_free(&ml.months), list_free(&ml.bad);
            return damaged + 1;
        }
        for (size_t i = 0; i < emitted_count; i++) sorted_emitted[i] = emitted[i];
        sort_cstrs(sorted_emitted, emitted_count);
    }
    /* Iterate newest month first (descending YYYY-MM). */
    for (size_t mi = ml.months.count; mi-- > 0;) {
        const char *month = ml.months.items[mi];
        if (check_arch_dirs(s->folder, month) != S_OK) {
            damaged++;
            continue;
        }
        dir_snap msnap = {0};
        p_result lr = arch_list(s->folder, month, gather_arch_snap, &msnap, NULL);
        if (lr != P_OK || msnap.failed) {
            damaged++;
            active_every_snap = NULL;
        active_every_folder = NULL;
        active_every_month[0] = 0;
        dir_snap_free(&msnap);
            continue;
        }
        dir_snap_sort(&msnap);
        active_every_snap = &msnap;
        active_every_folder = s->folder;
        memcpy(active_every_month, month, 8);
        size_t cursor = 0;
        bool keep_going = true;
        while (keep_going && cursor < msnap.count) {
#ifdef HELIO_TEST_HOOKS
            size_t batch_cap = archive_batch_size ? archive_batch_size : 2048;
#else
            size_t batch_cap = 2048;
#endif
            batch_events be = {0};
            size_t next_cursor = cursor;
            if (!slice_snap_batch(&msnap, cursor, batch_cap, true, false, &be, &next_cursor)) {
                free_batch_events(&be);
                damaged++;
                break;
            }
            cursor = next_cursor;
            for (size_t i = 0; keep_going && i < be.count; i++) {
                const char *id = be.items[i].id;
                char derived[8];
                if (!valid_id(id) || !archive_month(id, derived) || !same(derived, month)) {
                    damaged++;
                    continue;
                }
                if (sorted_emitted && was_emitted_sorted(sorted_emitted, emitted_count, id)) continue;
                message m = {0};
                s_result mr = archive_read_message(s, id, &m);
                if (mr == S_OK) {
                    if (visible && !visible(&m, user)) {
                        message_free(&m);
                        continue;
                    }
                    if (is_job(&m)) {
                        job known = {0};
                        s_result jr = archive_read_job_ex(s, &m, &be.items[i].links, &known);
                        text landed_t = {0};
                        const char *lwhy = NULL;
                        s_result lr2 = jr == S_OK ? format_arch_landed_events(s, month, id, &be.items[i].landed, &landed_t, &lwhy) : S_OK;
                        if (jr == S_OK) {
                            if (lr2 != S_OK) damaged++;
                            keep_going = each(s, &m, &known, lr2 == S_OK ? (landed_t.data ? landed_t.data : "") : NULL, user);
                        } else {
                            keep_going = each(s, &m, NULL, NULL, user);
                            damaged++;
                        }
                        text_free(&landed_t);
                    } else {
                        keep_going = each(s, &m, NULL, NULL, user);
                    }
                } else if (mr != S_NOTHING) {
                    damaged++;
                }
                message_free(&m);
            }
            free_batch_events(&be);
        }
        active_every_snap = NULL;
        active_every_folder = NULL;
        active_every_month[0] = 0;
        dir_snap_free(&msnap);
    }
    p_free(sorted_emitted);
    list_free(&ml.months), list_free(&ml.bad);
    return damaged;
}

typedef struct {
    const char *month;
    text *report;
    dir_snap snap;
    bool had_bad;
} arch_check_ctx;

static bool valid_arch_event(const char *ev) {
    if (same(ev, "post")) return true;
    if (starts(ev, "seen.")) return store_valid_seen_event(ev);
    if (starts(ev, "landed.")) return store_valid_landed_event(ev);
    unsigned idx = 0;
    return len(ev) == 9 && starts(ev, "link.") && parse_link_index(ev, &idx);
}

static void report_arch(text *report, const char *month, const char *name, const char *why) {
    if (!report) return;
    text clean_m = {0}, clean_n = {0};
    clean(&clean_m, month, true);
    clean(&clean_n, name, true);
    add(report, "archive/"), add(report, clean_m.data ? clean_m.data : "?");
    if (name && *name) add(report, "/"), add(report, clean_n.data ? clean_n.data : "?");
    add(report, ": "), add(report, why ? why : "damaged"), add(report, "\n");
    text_free(&clean_m), text_free(&clean_n);
}

static bool gather_arch_check_snap(void *user, const char *name) {
    arch_check_ctx *c = user;
    size_t n = len(name);
    if (n > 5 && same(name + n - 5, ".part")) return true;
    const char *dot = name;
    while (*dot && *dot != '.') dot++;
    if (!*dot) {
        report_arch(c->report, c->month, name, "unexpected file in archive");
        c->had_bad = true;
        return true;
    }
    size_t id_len = (size_t)(dot - name);
    char *id = copy(name, id_len);
    if (!id) return c->snap.failed = true, false;
    bool ok = valid_id(id) && valid_arch_event(dot + 1);
    if (!ok) {
        report_arch(c->report, c->month, name, !valid_id(id) ? "that is not a message id" : "unexpected file in archive");
        c->had_bad = true;
        p_free(id);
        return true;
    }
    p_free(id);
    return dir_snap_push(&c->snap, name);
}

/* Returns S_OK if equal, S_NOTHING if live file b vanished concurrently, S_DAMAGED if mismatched or unreadable. */
static s_result compare_arch_live(const arch_at *a, const char *b) {
    char *da = NULL, *db = NULL;
    size_t la = 0, lb = 0;
    p_result ra = arch_read(a, MOST_FILE, &da, &la);
    p_result rb = p_read(b, MOST_FILE, &db, &lb);
    if (rb == P_MISSING) {
        p_free(da), p_free(db);
        return S_NOTHING;
    }
    bool eq = ra == P_OK && rb == P_OK && la == lb;
    for (size_t i = 0; eq && i < la; i++) eq = da[i] == db[i];
    p_free(da), p_free(db);
    return eq ? S_OK : S_DAMAGED;
}

static void report_arch_file(text *report, const char *month, const char *id, const char *ev, const char *why) {
    text full = {0};
    add(&full, id), add(&full, "."), add(&full, ev);
    report_arch(report, month, full.failed ? id : full.data, why);
    text_free(&full);
}

s_result archive_check(store *s, text *report) {
    month_list_ctx ml = {0};
    p_result r = arch_list(s->folder, NULL, gather_months, &ml, "arch-root-held");
    if (r == P_MISSING) {
        list_free(&ml.months), list_free(&ml.bad);
        return S_OK;
    }
    if (r != P_OK || ml.failed) {
        add_report(report, "archive", r == P_HELD ? FOLDER_HELD : "the archive cannot be read");
        list_free(&ml.months), list_free(&ml.bad);
        return S_DAMAGED;
    }
    s_result all = S_OK;
    for (size_t i = 0; i < ml.bad.count; i++) {
        report_arch(report, ml.bad.items[i], "", "unexpected entry in archive");
        all = S_DAMAGED;
    }
    sort_list(&ml.months);
    for (size_t mi = 0; mi < ml.months.count; mi++) {
        const char *month = ml.months.items[mi];
        p_result dirs = arch_dirs(s->folder, month);
        if (dirs != P_OK) { /* a held month is whole: say so, never that it is not a directory */
            report_arch(report, month, "", dirs == P_HELD ? FOLDER_HELD : "archive month is not a real directory");
            all = S_DAMAGED;
            continue;
        }
        arch_check_ctx ac = {.month = month, .report = report};
        p_result lr = arch_list(s->folder, month, gather_arch_check_snap, &ac, NULL);
        if (ac.had_bad) all = S_DAMAGED;
        if (lr != P_OK || ac.snap.failed) {
            report_arch(report, month, "", "the archive month cannot be read");
            all = S_DAMAGED;
            dir_snap_free(&ac.snap);
            continue;
        }
        dir_snap_sort(&ac.snap);
        size_t cursor = 0;
        while (cursor < ac.snap.count) {
#ifdef HELIO_TEST_HOOKS
            size_t batch_cap = archive_batch_size ? archive_batch_size : 2048;
#else
            size_t batch_cap = 2048;
#endif
            batch_events be = {0};
            size_t next_cursor = cursor;
            if (!slice_snap_batch(&ac.snap, cursor, batch_cap, false, true, &be, &next_cursor)) {
                free_batch_events(&be);
                all = S_DAMAGED;
                break;
            }
            cursor = next_cursor;
            if (true) {
                for (size_t i = 0; i < be.count; i++) {
                    batch_item *it = &be.items[i];
                    char derived[8];
                    bool month_ok = archive_month(it->id, derived) && same(derived, month);
                    if (!month_ok) {
                        report_arch(report, month, it->id, "archived message is in the wrong month folder");
                        all = S_DAMAGED;
                        continue;
                    }
                    text lpost = {0};
                    live_path(s->folder, &lpost, it->id, "post");
                    char *lprobe = NULL;
                    size_t lplen = 0;
                    p_result lpr = lpost.failed ? P_FAILED : p_read(lpost.data, MOST_FILE, &lprobe, &lplen);
                    p_free(lprobe);
                    text_free(&lpost);
                    if (lpr == P_OK) {
                        /* Interrupted move in progress: every archived file must match its live counterpart byte-for-byte.
                           If a live file disappears concurrently as the archiver completes, fall through to archive-only check. */
                        bool vanished = false;
                        if (it->post_removed) {
                            text lp = {0};
                            arch_at ap = {0};
                            arch_at_of(&ap, s->folder, month, it->id, "post");
                            live_path(s->folder, &lp, it->id, "post");
                            s_result eq = ap.name.failed || lp.failed ? S_DAMAGED : compare_arch_live(&ap, lp.data);
                            arch_at_free(&ap), text_free(&lp);
                            if (eq == S_NOTHING) vanished = true;
                            else if (eq != S_OK) {
                                report_arch_file(report, month, it->id, "post", "archived post conflicts with live post");
                                all = S_DAMAGED;
                            }
                        }
                        for (size_t k = 0; !vanished && k < it->links.count; k++) {
                            text lp = {0};
                            arch_at ap = {0};
                            arch_at_of(&ap, s->folder, month, it->id, it->links.items[k]);
                            live_path(s->folder, &lp, it->id, it->links.items[k]);
                            s_result eq = ap.name.failed || lp.failed ? S_DAMAGED : compare_arch_live(&ap, lp.data);
                            arch_at_free(&ap), text_free(&lp);
                            if (eq == S_NOTHING) vanished = true;
                            else if (eq != S_OK) {
                                report_arch_file(report, month, it->id, it->links.items[k], "archived step conflicts with live step");
                                all = S_DAMAGED;
                            }
                        }
                        for (size_t k = 0; !vanished && k < it->seen.count; k++) {
                            text lp = {0};
                            arch_at ap = {0};
                            arch_at_of(&ap, s->folder, month, it->id, it->seen.items[k]);
                            live_path(s->folder, &lp, it->id, it->seen.items[k]);
                            s_result eq = ap.name.failed || lp.failed ? S_DAMAGED : compare_arch_live(&ap, lp.data);
                            arch_at_free(&ap), text_free(&lp);
                            if (eq == S_NOTHING) vanished = true;
                            else if (eq != S_OK) {
                                report_arch_file(report, month, it->id, it->seen.items[k], "archived seen mark conflicts with live seen mark");
                                all = S_DAMAGED;
                            }
                        }
                        for (size_t k = 0; !vanished && k < it->landed.count; k++) {
                            text lp = {0};
                            arch_at ap = {0};
                            arch_at_of(&ap, s->folder, month, it->id, it->landed.items[k]);
                            live_path(s->folder, &lp, it->id, it->landed.items[k]);
                            s_result eq = ap.name.failed || lp.failed ? S_DAMAGED : compare_arch_live(&ap, lp.data);
                            arch_at_free(&ap), text_free(&lp);
                            if (eq == S_NOTHING) vanished = true;
                            else if (eq != S_OK) {
                                report_arch_file(report, month, it->id, it->landed.items[k], "archived landed mark conflicts with live landed mark");
                                all = S_DAMAGED;
                            }
                        }
                        if (!vanished) continue;
                    }
                    if (lpr != P_MISSING && lpr != P_OK) {
                        report_arch(report, month, it->id, "the live message cannot be read");
                        all = S_DAMAGED;
                        continue;
                    }
                    /* Archive-only message: must have valid .post, complete terminal job chain (if job), and valid seen marks. */
                    if (!it->post_removed) {
                        report_arch(report, month, it->id, "archived events without post");
                        all = S_DAMAGED;
                        continue;
                    }
                    message m = {0};
                    s_result mr = archive_read_message(s, it->id, &m);
                    if (mr != S_OK) {
                        report_arch_file(report, month, it->id, "post", s->why ? s->why : "archived message is damaged");
                        all = S_DAMAGED;
                        message_free(&m);
                        continue;
                    }
                    if (is_job(&m)) {
                        job now = {0};
                        s_result jr = archive_read_job_ex(s, &m, &it->links, &now);
                        if (jr != S_OK) {
                            report_arch(report, month, it->id, s->why ? s->why : "archived job is damaged");
                            all = S_DAMAGED;
                        }
                    } else if (it->links.count > 0 || it->landed.count > 0) {
                        report_arch(report, month, it->id, it->links.count > 0 ? "non-job archived message has step files" : "non-job archived message has landed marks");
                        all = S_DAMAGED;
                    }
                    bool was_job = is_job(&m);
                    message_free(&m);
                    for (size_t k = 0; k < it->seen.count; k++) {
                        arch_at ap = {0};
                        arch_at_of(&ap, s->folder, month, it->id, it->seen.items[k]);
                        char *sd = NULL;
                        size_t sl = 0;
                        p_result sr = ap.name.failed ? P_FAILED : arch_read(&ap, MOST_FILE, &sd, &sl);
                        arch_at_free(&ap);
                        bool ok_seen = sr == P_OK && store_valid_seen_event(it->seen.items[k]) && sl == len(ARCHIVE_SEEN) && same(sd, ARCHIVE_SEEN);
                        p_free(sd);
                        if (!ok_seen) {
                            report_arch_file(report, month, it->id, it->seen.items[k], "a seen mark is damaged");
                            all = S_DAMAGED;
                        }
                    }
                    if (was_job) {
                        for (size_t k = 0; k < it->landed.count; k++) {
                            const char *ev = it->landed.items[k];
                            arch_at ap = {0};
                            arch_at_of(&ap, s->folder, month, it->id, ev);
                            char *ld = NULL;
                            size_t ll = 0;
                            p_result lr = ap.name.failed ? P_FAILED : arch_read(&ap, MOST_FILE, &ld, &ll);
                            arch_at_free(&ap);
                            bool ok_landed = lr == P_OK && store_valid_landed_event(ev) && store_valid_landed_payload(ld, ll, ev + 7);
                            p_free(ld);
                            if (!ok_landed) {
                                report_arch_file(report, month, it->id, ev, "a landed mark is damaged");
                                all = S_DAMAGED;
                            }
                        }
                    }
                }
            }
            free_batch_events(&be);
        }
        dir_snap_free(&ac.snap);
    }
    list_free(&ml.months), list_free(&ml.bad);
    return all;
}
