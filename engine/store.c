#include "archive.h"
#include "cache.h"
#include "json.h"
#include "store.h"
#include "unicode_word.h"

#ifdef HELIO_TEST_HOOKS
size_t store_max_names = MOST_NAMES;
bool store_fail_seen_oom;
bool store_fail_landed_oom;
#else
#define store_max_names MOST_NAMES
#endif

typedef enum { TAKE, RELEASE, FINISH, REFUSE, WITHDRAW, REPLACE } change; /* a withdrawal is stored as a refusal (job.withdrawn), a takeover as a release with instead-of, then a take */

static const char *nz(const char *s) { return s ? s : ""; }

static s_result say(store *s, s_result result, const char *why) {
    s->why = why;
    return result;
}

static bool word(const char *s, size_t length) {
    if (!length || length > 32) return false;
    for (size_t i = 0; i < length; i++)
        if (!((s[i] >= 'a' && s[i] <= 'z') || (s[i] >= '0' && s[i] <= '9') || (s[i] == '-' && i))) return false;
    return true;
}

bool address_ok(const char *a, bool may_be_all) {
    size_t slash = 0;
    while (a[slash] && a[slash] != '/') slash++;
    if (!a[slash] || !word(a, slash) || !word(a + slash + 1, len(a + slash + 1))) return false;
    return may_be_all || !same(a + slash + 1, "all");
}

bool repo_ok(const char *repo) {
    return repo && word(repo, len(repo)) && !same(repo, "all");
}

bool session_ok(const char *s) {
    if (!s || !*s) return true;
    size_t n = len(s);
    if (n > 64) return false;
    text cleaned = {0};
    clean(&cleaned, s, true);
    bool good = !cleaned.failed && cleaned.length == n && same(cleaned.data ? cleaned.data : "", s);
    text_free(&cleaned);
    return good;
}

bool store_id_ok(const char *id) {
    size_t n = len(id);
    if (n < 8 || n > 40) return false;
    for (size_t i = 0; i < n; i++)
        if (!((id[i] >= '0' && id[i] <= '9') || (id[i] >= 'a' && id[i] <= 'f') || (id[i] == '-' && i))) return false;
    return true;
}

static bool time_ok(const char *t) {
    uint64_t when;
    return read_time(t, &when);
}

static void path(const store *s, text *out, const char *id, const char *event) {
    add(out, s->folder), add(out, "/messages/"), add(out, id), add(out, "."), add(out, event);
}

static bool being_written(const char *name) { /* or left by a crash */
    size_t n = len(name);
    return n > 5 && same(name + n - 5, ".part");
}

static bool gather(void *user, const char *name) {
    store *s = user;
    if (being_written(name)) return true;
    if (s->count >= store_max_names) {
        s->failed = true;
        return false;
    }
    if (s->count == s->capacity) {
        size_t capacity = s->capacity ? s->capacity * 2 : 256;
        char **names = p_alloc(capacity * sizeof *names);
        if (!names) {
            s->failed = true;
            return false;
        }
        if (s->count) memcpy(names, s->names, s->count * sizeof *names);
        p_free(s->names);
        s->names = names, s->capacity = capacity;
    }
    if (!(s->names[s->count] = copy(name, len(name)))) {
        s->failed = true;
        return false;
    }
    s->count++;
    return true;
}

static s_result open_store(store *s);

static void sift(char **a, size_t i, size_t n) {
    for (size_t child; (child = 2 * i + 1) < n; i = child) {
        if (child + 1 < n && compare(a[child], a[child + 1]) < 0) child++;
        if (compare(a[i], a[child]) >= 0) return;
        char *swap = a[i];
        a[i] = a[child], a[child] = swap;
    }
}

static bool gather_file(void *user, const char *name, uint64_t mtime_us, uint64_t size) {
    store *s = user;
    /* The record of a key is read by the sender who gives the key again, and by none who reads from the copy. */
    if (!being_written(name) && !starts(name, "key.")) cache_listed(s->cache, name, mtime_us, size);
    return gather(user, name);
}

s_result store_open_cached(store *s, const char *folder) {
    *s = (store){.folder = folder, .cache = cache_open(folder, "")};
    return open_store(s);
}

struct session_files {
    struct cache *cache;
    char **names;
    size_t count, capacity;
    bool listed, failed;
    bool moved; /* a file that the listing names is gone */
};

s_result store_open_fixed(store *s, const char *folder) {
    s_result opened = store_open_cached(s, folder);
    if (opened != S_OK || !s->cache) return opened;
    if (!(s->sessions = p_alloc(sizeof *s->sessions))) return say(s, S_DAMAGED, "out of memory");
    s->sessions->cache = cache_open(folder, "/sessions");
    s->fixed = s->read_snapshot = true;
    return S_OK;
}

static void fetch(const store *s, struct cache *c, const char *part, size_t most) {
    text folder = {0};
    add(&folder, s->folder), add(&folder, part);
    if (!folder.failed) cache_fill(c, folder.data, most);
    text_free(&folder);
}

void store_fetch(store *s) {
    if (s->fixed) fetch(s, s->cache, "/messages", MOST_FILE);
}

static void forget_sessions(struct session_files *f) {
    for (size_t i = 0; i < f->count; i++) p_free(f->names[i]);
    p_free(f->names);
    f->names = NULL, f->count = f->capacity = 0, f->listed = f->failed = false;
}

static bool gather_session(void *user, const char *name, uint64_t mtime_us, uint64_t size) {
    struct session_files *f = user;
    if (being_written(name)) return true;
    if (f->count == f->capacity) {
        size_t capacity = f->capacity ? f->capacity * 2 : 256;
        char **names = p_alloc(capacity * sizeof *names);
        if (!names) return f->failed = true, false;
        if (f->count) memcpy(names, f->names, f->count * sizeof *names);
        p_free(f->names);
        f->names = names, f->capacity = capacity;
    }
    if (!(f->names[f->count] = copy(name, len(name)))) return f->failed = true, false;
    f->count++;
    cache_listed(f->cache, name, mtime_us, size);
    return true;
}

p_result store_each_session_file(const store *s, bool (*each)(void *user, const char *name), void *user) {
    struct session_files *f = s->sessions;
    if (!f || !f->listed) {
        text folder = {0};
        add(&folder, s->folder), add(&folder, "/sessions");
        p_result r = P_FAILED;
        if (!folder.failed && !f) r = p_list(folder.data, each, user);
        else if (!folder.failed) {
            forget_sessions(f), cache_listing_begin(f->cache);
            r = p_list_files(folder.data, gather_session, f);
            if (r == P_OK && f->failed) r = P_FAILED;
        }
        text_free(&folder);
        if (!f || r != P_OK) return r;
        cache_listing_done(f->cache);
        f->listed = true;
        if (s->pause) s->pause(s->pause_user, "sessions-listed");
        fetch(s, f->cache, "/sessions", MOST_SESSION_FILE);
    }
    for (size_t i = 0; i < f->count; i++)
        if (!each(user, f->names[i])) break;
    return P_OK;
}

p_result store_read_session_file(const store *s, const char *name, size_t most, char **data, size_t *length) {
    struct session_files *f = s->sessions;
    if (f && cache_get(f->cache, name, data, length)) return P_OK;
    text at = {0};
    add(&at, s->folder), add(&at, "/sessions/"), add(&at, name);
    p_result r = at.failed ? P_FAILED : p_read(at.data, most, data, length);
    text_free(&at);
    if (f && r == P_OK && *length) cache_put(f->cache, name, *data, *length);
    if (f && r == P_MISSING) f->listed = false, f->moved = true; /* the session has moved on to its next file */
    return r;
}

s_result store_open(store *s, const char *folder) {
    *s = (store){.folder = folder};
    return open_store(s);
}

static s_result open_store(store *s) {
    const char *folder = s->folder;
    text at = {0};
    add(&at, folder), add(&at, "/messages");
    if (at.failed) return say(s, S_DAMAGED, "out of memory");
    p_result result = s->cache ? p_list_files(at.data, gather_file, s) : p_list(at.data, gather, s);
    text_free(&at);
    if (result == P_OK && !s->failed) cache_listing_done(s->cache);
    if (result == P_MISSING) return say(s, S_DAMAGED, "there is no store here: run helio init");
    if (result != P_OK || s->failed) return say(s, S_DAMAGED, s->count >= store_max_names ? "the store is too full: archive it" : "the store cannot be read");
    for (size_t i = s->count / 2; i-- > 0;) sift(s->names, i, s->count);
    for (size_t n = s->count; n > 1;) {
        char *swap = s->names[0];
        s->names[0] = s->names[--n], s->names[n] = swap;
        sift(s->names, 0, n);
    }
    return S_OK;
}

void store_close(store *s) {
    for (size_t i = 0; i < s->count; i++) p_free(s->names[i]);
    p_free(s->names);
    s->names = NULL, s->count = s->capacity = 0;
    cache_close(s->cache), s->cache = NULL;
    archive_months_free(s);
    if (s->sessions) forget_sessions(s->sessions), cache_close(s->sessions->cache), p_free(s->sessions), s->sessions = NULL;
}

void message_free(message *m) {
    p_free(m->file);
    *m = (message){0};
}

/* The value of a "name: value" line, cut off in place; "" when it is not there. */
static const char *field(char *head, const char *name) {
    for (char *line = head; *line;) {
        char *end = line;
        while (*end && *end != '\n') end++;
        if (starts(line, name) && line[len(name)] == ':' && line[len(name) + 1] == ' ') {
            char *value = line + len(name) + 2;
            return value <= end ? value : "";
        }
        line = *end ? end + 1 : end;
    }
    return "";
}

static void cut(const char *value) {
    char *at = (char *)value;
    while (*at && *at != '\n') at++;
    if (*at) *at = 0;
}

static const char *const kinds[] = {"request", "handoff", "answer", "finding", "headsup", NULL};
static const char *const urgencies[] = {"now", "next", "whenever", NULL};

static bool one_of(const char *value, const char *const *list) {
    for (; *list; list++) if (same(value, *list)) return true;
    return false;
}

s_result store_parse_post(char *data, size_t length, const char *id, message *out, const char **why) {
    if (len(data) != length) {
        p_free(data);
        if (why) *why = "the message cannot be read";
        return S_DAMAGED;
    }
    size_t split = 0;
    while (data[split] && !(data[split] == '\n' && data[split + 1] == '\n')) split++;
    if (!data[split]) {
        p_free(data);
        if (why) *why = "the message has no body";
        return S_DAMAGED;
    }
    data[split + 1] = 0;
    uint64_t body = 0;
    for (const char *d = field(data, "length"); *d >= '0' && *d <= '9' && body < MOST_FILE; d++) body = body * 10 + (uint64_t)(*d - '0');
    *out = (message){
        .file = data,
        .id = field(data, "id"),
        .time = field(data, "time"),
        .from = field(data, "from"),
        .to = field(data, "to"),
        .for_session = field(data, "for"),
        .repository = field(data, "repository"),
        .kind = field(data, "kind"),
        .about = field(data, "about"),
        .urgency = field(data, "urgency"),
        .re = field(data, "re"),
        .subject = field(data, "subject"),
        .body = data + split + 2,
        .due = 0,
        .archived = false,
    };
    const char *due = field(data, "due");
    for (int digits = 0; *due >= '0' && *due <= '9' && digits < 17; digits++) out->due = out->due * 10 + (uint64_t)(*due++ - '0');
    bool due_ok = !*due || *due == '\n';
    const char *all[] = {out->id, out->time, out->from, out->to, out->for_session, out->repository, out->kind, out->about, out->urgency, out->re, out->subject};
    for (size_t i = 0; i < sizeof all / sizeof *all; i++) if (*all[i]) cut(all[i]);
    if (!same(out->id, id) || !address_ok(out->from, false) || !address_ok(out->to, true)
        || !session_ok(out->for_session) || (*out->for_session && !address_ok(out->to, false))
        || (*out->repository && (!repo_ok(out->repository) || address_ok(out->to, false) || *out->for_session))
        || !*out->subject || !due_ok || !time_ok(out->time) || (*out->re && !store_id_ok(out->re))
        || !one_of(out->kind, kinds) || !one_of(out->urgency, urgencies) || !*out->body || len(out->body) != body) {
        message_free(out);
        if (why) *why = "the message is not what its name says";
        return S_DAMAGED;
    }
    return S_OK;
}

/* A file of messages/, from the cache when that has it. A landed mark only in a fixed read: elsewhere, that it is gone is
   how a reader learns that the job was archived meanwhile, and there are few. */
static p_result read_file(store *s, const char *id, const char *event, char **data, size_t *length) {
    text at = {0};
    path(s, &at, id, event);
    p_result result = P_FAILED;
    if (!at.failed) {
        const char *name = at.data + at.length - len(id) - 1 - len(event);
        struct cache *kept = starts(event, "landed.") && !s->fixed ? NULL : s->cache;
        if (cache_get(kept, name, data, length)) result = P_OK;
        else if ((result = p_read(at.data, MOST_FILE, data, length)) == P_OK && *length) cache_put(kept, name, *data, *length); /* an empty one is being written */
    }
    text_free(&at);
    if (s->fixed && result == P_MISSING) s->moved = true;
    return result;
}

s_result store_message_live(store *s, const char *id, message *out) {
    *out = (message){0};
    if (!store_id_ok(id)) return say(s, S_REFUSED, "that is not a message id");
    char *data = NULL;
    size_t length = 0;
    p_result result = read_file(s, id, "post", &data, &length);
    if (result == P_MISSING) return say(s, S_REFUSED, "there is no such message");
    if (result != P_OK) return say(s, S_DAMAGED, "the message cannot be read");
    return store_parse_post(data, length, id, out, &s->why);
}

s_result store_message(store *s, const char *id, message *out) {
    s_result result = store_message_live(s, id, out);
    if (result == S_REFUSED && same(s->why, "there is no such message")) {
        s_result ar = archive_read_message(s, id, out);
        if (ar == S_OK) return S_OK;
        if (ar == S_DAMAGED) return S_DAMAGED;
        return say(s, S_REFUSED, "there is no such message");
    }
    return result;
}

bool is_job(const message *m) { return same(m->kind, "request") || same(m->kind, "handoff"); }

uint64_t message_time(const message *m) {
    uint64_t us = 0;
    const char *p = m->id;
    while (*p >= '0' && *p <= '9') us = us * 10 + (uint64_t)(*p++ - '0');
    if (*p == '-' && us) return us;
    read_time(m->time, &us);
    return us;
}

bool lane_is_for(const message *m, const char *lane) {
    size_t n = len(m->to);
    if (same(m->to, lane)) return true;
    if (n <= 4 || !same(m->to + n - 4, "/all") || same(m->from, lane)) return false;
    for (size_t i = 0; i < n - 3; i++) /* the project and its slash */
        if (lane[i] != m->to[i]) return false;
    return true;
}

bool is_for(const message *m, actor me) {
    if (!lane_is_for(m, nz(me.lane))) return false;
    const char *for_s = nz(m->for_session);
    if (*for_s && !same(for_s, nz(me.session))) return false;
    const char *repo = nz(m->repository);
    return !*repo || same(repo, nz(me.repository));
}

static bool same_project(const char *a, const char *b) {
    size_t i = 0;
    while (a[i] && a[i] != '/' && a[i] == b[i]) i++;
    return i > 0 && a[i] == '/' && b[i] == '/';
}

bool may_see(const message *m, const char *lane) {
    if (!m || !lane || !address_ok(lane, false)) return false;
    return same(m->to, lane) || same_project(m->from, lane) || same_project(m->to, lane);
}

static bool is_hex_lower(char c) {
    return (c >= '0' && c <= '9') || (c >= 'a' && c <= 'f');
}

bool store_valid_seen_event(const char *ev) {
    if (!ev || !starts(ev, "seen.")) return false;
    const char *who = ev + 5;
    size_t n = len(who);
    if (!n) return false;
    size_t tilde = n;
    for (size_t i = 0; i < n; i++) {
        if (who[i] == '/') return false;
        if (who[i] == '~') {
            if (tilde != n) return false;
            tilde = i;
        }
    }
    if (tilde < n) {
        const char *suf = who + tilde;
        if (!starts(suf, "~alert")) return false;
        const char *rest = suf + 6;
        if (*rest) {
            if (len(rest) != 4) return false;
            bool nonzero = false;
            for (int i = 0; i < 4; i++) {
                if (rest[i] < '0' || rest[i] > '9') return false;
                if (rest[i] != '0') nonzero = true;
            }
            if (!nonzero) return false;
        }
        if (tilde >= 72) return false;
        char addr[72];
        int plus = 0;
        for (size_t i = 0; i < tilde; i++) {
            if (who[i] == '+') plus++, addr[i] = '/';
            else addr[i] = who[i];
        }
        addr[tilde] = 0;
        return plus == 1 && address_ok(addr, false) && tilde > 6 && same(addr + tilde - 6, "/owner");
    }
    size_t plus_pos[2] = {0, 0};
    int plus = 0;
    for (size_t i = 0; i < n; i++) {
        if (who[i] == '+') {
            if (plus < 2) plus_pos[plus] = i;
            plus++;
        }
    }
    if (plus == 1) {
        if (n >= 72) return false;
        char addr[72];
        for (size_t i = 0; i < n; i++) addr[i] = who[i] == '+' ? '/' : who[i];
        addr[n] = 0;
        return address_ok(addr, false);
    }
    if (plus == 2) {
        size_t lane_n = plus_pos[1];
        if (lane_n >= 72 || n - lane_n - 1 != 32) return false;
        char addr[72];
        for (size_t i = 0; i < lane_n; i++) addr[i] = who[i] == '+' ? '/' : who[i];
        addr[lane_n] = 0;
        if (!address_ok(addr, false)) return false;
        for (size_t i = lane_n + 1; i < n; i++)
            if (!is_hex_lower(who[i])) return false;
        return true;
    }
    return false;
}

static void seen_name_ex(text *out, actor me, bool alert, unsigned alert_links) {
    add(out, "seen.");
    for (const char *p = nz(me.lane); *p; p++) add_bytes(out, *p == '/' ? "+" : p, 1);
    if (alert) {
        add(out, "~alert");
        if (alert_links > 0) add_number(out, alert_links, 4);
    } else if (*nz(me.session)) {
        text h = {0};
        add_sha256_hex(&h, me.session, len(me.session));
        if (h.failed || h.length < 32) out->failed = true;
        else add(out, "+"), add_bytes(out, h.data, 32);
        text_free(&h);
    }
}

bool store_seen_event_name(text *out, actor me) {
    seen_name_ex(out, me, false, 0);
    return !out->failed;
}

static s_result event_of_len(store *s, const char *id, const char *event, char **data, size_t *length_out);
static s_result event_of(store *s, const char *id, const char *event, char **data);
static const char SEEN[] = "seen\n";

static bool valid_seen_payload(const char *data, size_t length) {
    return data && length == len(SEEN) && same(data, SEEN);
}

s_result store_was_seen(store *s, const char *id, actor me, bool alert, unsigned alert_links, bool *seen_out) {
    if (seen_out) *seen_out = false;
#ifdef HELIO_TEST_HOOKS
    if (store_fail_seen_oom && me.session && *me.session) return say(s, S_DAMAGED, "out of memory");
#endif
    if (!address_ok(nz(me.lane), false) || (!alert && !session_ok(me.session)))
        return say(s, S_DAMAGED, "invalid seen actor");
    text event = {0};
    seen_name_ex(&event, me, alert, alert_links);
    if (event.failed) return text_free(&event), say(s, S_DAMAGED, "out of memory");
    char *data = NULL;
    size_t length = 0;
    s_result er = event_of_len(s, id, event.data, &data, &length);
    text_free(&event);
    if (er == S_NOTHING) return S_OK;
    if (er != S_OK) {
        p_free(data);
        return er;
    }
    bool ok = valid_seen_payload(data, length);
    p_free(data);
    if (!ok) return say(s, S_DAMAGED, "a seen mark is damaged");
    if (seen_out) *seen_out = true;
    return S_OK;
}

static s_result make_ex(store *s, const char *id, const char *event, const char *data, bool *published) {
    if (published) *published = false;
    text at = {0}, unique = {0};
    path(s, &at, id, event);
    add_number(&unique, p_tick(), 0);
    bool contended = starts(event, "link.") || starts(event, "key."); /* several callers may make this very name */
    p_result result = at.failed || unique.failed ? P_FAILED
                      : contended ? p_claim(at.data, data, len(data), unique.data) : p_write(at.data, data, len(data), false, unique.data);
    text_free(&at);
    text_free(&unique);
    if (result == P_OK) {
        if (published) *published = true;
        return S_OK;
    }
    if (result == P_UNFLUSHED) {
        if (published) *published = true;
        return say(s, S_DAMAGED, "the store cannot be flushed");
    }
    if (result == P_EXISTS) return say(s, S_NOTHING, "it is already there");
    return say(s, S_DAMAGED, "the store cannot be written");
}

static s_result make(store *s, const char *id, const char *event, const char *data) {
    return make_ex(s, id, event, data, NULL);
}

/* Read from the disk and not from the listing, because others write meanwhile. */
static bool snapshot_has_event(const store *s, const char *id, const char *event) {
    if (!s->count) return false;
    size_t id_len = len(id), ev_len = len(event);
    size_t lo = 0, hi = s->count;
    while (lo < hi) {
        size_t mid = lo + (hi - lo) / 2;
        const char *name = s->names[mid];
        int cmp = 0;
        size_t i = 0;
        for (; i < id_len && name[i]; i++) {
            if ((unsigned char)name[i] != (unsigned char)id[i]) {
                cmp = (unsigned char)name[i] < (unsigned char)id[i] ? -1 : 1;
                break;
            }
        }
        if (cmp == 0) {
            if (i < id_len) cmp = -1;
            else if (name[i] != '.') cmp = (unsigned char)name[i] < (unsigned char)'.' ? -1 : 1;
            else cmp = compare(name + id_len + 1, event);
        }
        if (cmp == 0 && len(name) == id_len + 1 + ev_len) return true;
        if (cmp < 0) lo = mid + 1;
        else hi = mid;
    }
    return false;
}

static s_result event_of_len(store *s, const char *id, const char *event, char **data, size_t *length_out) {
    if (s->read_snapshot && !snapshot_has_event(s, id, event)) {
        if (length_out) *length_out = 0;
        return S_NOTHING;
    }
    size_t length = 0;
    p_result result = read_file(s, id, event, data, &length);
    /* An empty step or key was claimed by a caller that is writing it (p_claim): it has 200 ms, and is damage after that. */
    for (int tries = 0; result == P_OK && !length && tries < 20 && (starts(event, "link.") || starts(event, "key.")); tries++) {
        p_free(*data), *data = NULL;
        p_sleep(10);
        result = read_file(s, id, event, data, &length);
    }
    if (length_out) *length_out = length;
    return result == P_OK ? S_OK : result == P_MISSING ? S_NOTHING : say(s, S_DAMAGED, result == P_HELD ? FOLDER_HELD : "an event cannot be read");
}

static s_result event_of(store *s, const char *id, const char *event, char **data) {
    return event_of_len(s, id, event, data, NULL);
}

s_result store_look_again(store *s) {
    if (!s->fixed) return S_OK;
    if (s->pause) s->pause(s->pause_user, "look-again");
    if (s->moved || s->sessions->moved) return say(s, S_REFUSED, "a file is gone");
    store now;
    s_result result = store_open(&now, s->folder);
    if (result != S_OK) s->why = now.why;
    for (size_t i = 0; i < s->count && result == S_OK; i++) {
        size_t n = len(s->names[i]);
        if (n <= 5 || !same(s->names[i] + n - 5, ".post")) continue;
        s->names[i][n - 5] = 0;
        if (!snapshot_has_event(&now, s->names[i], "post")) result = say(s, S_REFUSED, "it was archived");
        s->names[i][n - 5] = '.';
    }
    store_close(&now);
    return result;
}

/* Asks the store itself, never the cache: a copy cannot tell that the message was archived meanwhile. In a fixed read
   store_look_again tells that of every message at once. */
static s_result live_post(store *s, const char *id) {
    if (s->fixed) return S_OK;
    char *data = NULL;
    struct cache *kept = s->cache;
    s->cache = NULL;
    s_result result = event_of(s, id, "post", &data);
    s->cache = kept;
    p_free(data);
    if (result == S_OK) return S_OK;
    if (result == S_NOTHING) return say(s, S_REFUSED, "it was archived");
    return say(s, S_DAMAGED, "the message cannot be read");
}

static s_result remove_event(store *s, const char *id, const char *event) {
    text at = {0};
    path(s, &at, id, event);
    p_result result = at.failed ? P_FAILED : p_remove(at.data);
    text_free(&at);
    if (result == P_OK || result == P_MISSING) return S_OK;
    return say(s, S_DAMAGED, "an archived step could not be removed");
}

typedef enum { FIELD_MISSING, FIELD_OK, FIELD_OVERFLOW } field_state;

static field_state keep_opt(char *to, size_t room, char *data, const char *name) {
    for (char *line = data; *line;) {
        char *end = line;
        while (*end && *end != '\n') end++;
        size_t skip = len(name) + 2;
        if (*end && starts(line, name) && line[skip - 2] == ':' && line[skip - 1] == ' ') {
            size_t n = (size_t)(end - line) - skip;
            if (n >= room) return FIELD_OVERFLOW;
            memcpy(to, line + skip, n);
            to[n] = 0;
            return FIELD_OK;
        }
        line = *end ? end + 1 : end;
    }
    return FIELD_MISSING;
}

/* Whether a step names this field twice, which no program writes. */
static bool twice(const char *data, const char *name) {
    unsigned found = 0;
    for (const char *line = data; *line;) {
        if (starts(line, name) && line[len(name)] == ':') found++;
        while (*line && *line != '\n') line++;
        if (*line) line++;
    }
    return found > 1;
}

/* The value of a field that must be there. */
static bool keep(char *to, size_t room, char *data, const char *name) {
    return keep_opt(to, room, data, name) == FIELD_OK;
}

static void copy_to(char *to, const char *from) { memcpy(to, from, len(from) + 1); }

static void link_name(text *out, unsigned n) { add(out, "link."), add_number(out, n, 4); }

static const char *objection(const message *m, const job *now, actor me, change what, const char *instead);

/* A later step on the disk means that the one after the last we read is lost. */
static bool gap(const store *s, const char *id, unsigned links) {
    text first = {0}, next = {0};
    add(&first, id), add(&first, "."), link_name(&first, links);
    add(&next, id), add(&next, "."), link_name(&next, links + 1);
    size_t low = 0, high = s->count, n = len(id) + 6;
    while (!first.failed && low < high) {
        size_t mid = low + (high - low) / 2;
        if (compare(s->names[mid], first.data) <= 0) low = mid + 1;
        else high = mid;
    }
    bool found = first.failed || next.failed;
    if (!found && low < s->count) {
        found = true;
        for (size_t i = 0; i < n && found; i++) found = s->names[low][i] == first.data[i];
    }
    text_free(&first), text_free(&next);
    return found;
}

bool store_step_note(const char *data, char note[MOST_NOTE + 1]) { return store_kv_field(data, "note", note, MOST_NOTE + 1); }

bool store_apply_step_info(const message *m, job *now, char *data, char what_out[16], char by_out[72], char session_out[72], char when_out[24], char note_out[MOST_NOTE + 1]) {
    static const char *const states[] = {"taken", "released", "done", "refused"};
    static const job_state after[] = {TAKEN, OPEN, DONE, REFUSED};
    char what[16], by[72], session[72], repo[40] = {0}, end[8], when[24], instead[72] = {0}, note[MOST_NOTE + 1];
    field_state rs = keep_opt(repo, sizeof repo, data, "repository"), is = keep_opt(instead, sizeof instead, data, "instead-of");
    bool repo_valid = rs == FIELD_MISSING || (rs == FIELD_OK && (!*repo || repo_ok(repo)));
    bool good = keep(what, sizeof what, data, "state") && keep(by, sizeof by, data, "by") && address_ok(by, false)
                && keep(session, sizeof session, data, "session") && repo_valid && keep(when, sizeof when, data, "time")
                && read_time(when, &now->when) && store_step_note(data, note) && keep(end, sizeof end, data, "end") && same(end, "yes")
                && (is == FIELD_MISSING || (is == FIELD_OK && *instead && !twice(data, "instead-of") && session_ok(session) && (same(what, "taken") || same(what, "released"))));
    int step = 0;
    while (good && step < 4 && !same(what, states[step])) step++;
    if (!good || step == 4) return false;
    actor who = {.lane = by, .session = session, .repository = repo};
    bool withdrawn = step == REFUSE && !objection(m, now, who, WITHDRAW, NULL);
    bool replaced = step == RELEASE && is == FIELD_OK;
    if (!withdrawn && objection(m, now, who, replaced ? REPLACE : (change)step, is == FIELD_OK ? instead : NULL)) return false;
    if (!replaced && now->when > now->since) now->since = now->when; /* the clock may have been set back */
    now->withdrawn = withdrawn;
    now->state = after[step];
    if (step == 0) copy_to(now->taker, by), copy_to(now->taker_session, session);
    else if (step == 1) copy_to(now->taker, ""), copy_to(now->taker_session, "");
    else copy_to(now->closer, by);
    bool open = now->state == OPEN;
    copy_to(now->by, open ? "" : by), copy_to(now->session, open ? "" : session);
    copy_to(now->repository, open ? "" : nz(m->repository));
    if (what_out) copy_to(what_out, what);
    if (by_out) copy_to(by_out, by);
    if (session_out) copy_to(session_out, session);
    if (when_out) copy_to(when_out, when);
    if (note_out) copy_to(note_out, note);
    return true;
}

uint64_t job_since(const message *m, const job *now) {
    uint64_t sent = message_time(m);
    return now->since > sent ? now->since : sent;
}

bool store_apply_step(const message *m, job *now, char *data) {
    return store_apply_step_info(m, now, data, NULL, NULL, NULL, NULL, NULL);
}

/* Replays the chain from the disk, because others write meanwhile. A step counts
   only if its actor was allowed to make it: the rules are those of a new step. */
s_result store_job(store *s, const message *m, job *out) {
    if (m->archived) {
        s_result ar = archive_read_job(s, m, out);
        if (ar == S_OK) out->from_archive = true;
        return ar;
    }
    *out = (job){.state = OPEN};
    if (s->pause) s->pause(s->pause_user, "before-read");
    for (; out->links < MOST_LINKS; out->links++) {
        text name = {0};
        link_name(&name, out->links);
        char *data = NULL;
        s_result result = name.failed ? say(s, S_DAMAGED, "out of memory") : event_of(s, m->id, name.data, &data);
        text_free(&name);
        if (result == S_NOTHING) {
            if (s->pause) s->pause(s->pause_user, "read");
            s_result live = live_post(s, m->id);
            if (live != S_OK) return live;
            if (gap(s, m->id, out->links)) return say(s, S_DAMAGED, "a step of this job is missing");
            if (out->links == 0 && archive_may_hold(s, m->id, "post")) {
                /* A killed keyed retry can leave a live .post with 0 live steps alongside a completed archived job:
                   surface the true archived terminal state rather than reporting a closed job as open. */
                s_result ar = archive_has_terminal_job(s->folder, m->id, NULL);
                if (ar == S_OK) {
                    s_result r = archive_read_job(s, m, out);
                    if (r == S_OK) out->from_archive = true;
                    return r;
                }
                if (ar == S_DAMAGED) return say(s, S_DAMAGED, "an archived job cannot be read");
            }
            return S_OK;
        }
        if (result != S_OK) return result;
        bool ok = store_apply_step(m, out, data);
        p_free(data);
        if (!ok) return say(s, S_DAMAGED, "a step of this job is damaged");
    }
    if (s->pause) s->pause(s->pause_user, "read");
    return live_post(s, m->id);
}

static bool secret_word_char(char c) {
    return (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9') || c == '_' || c == '-';
}

static bool secret_prev_word_char(const char *start, const char *at) {
    if (at <= start) return false;
    unsigned char last = (unsigned char)at[-1];
    if (last < 0x80) return secret_word_char((char)last);
    /* Decode the UTF-8 codepoint ending at at[-1] (walk back over continuation bytes 10xxxxxx). */
    const unsigned char *p = (const unsigned char *)at - 1;
    const unsigned char *begin = (const unsigned char *)start;
    size_t cont = 0;
    while (p > begin && (*p & 0xC0) == 0x80 && cont < 3) p--, cont++;
    uint32_t cp = 0;
    size_t width = 0;
    if ((p[0] & 0xE0) == 0xC0 && cont == 1) {
        cp = ((uint32_t)(p[0] & 0x1F) << 6) | (uint32_t)(p[1] & 0x3F);
        width = cp >= 0x80 ? 2 : 0;
    } else if ((p[0] & 0xF0) == 0xE0 && cont == 2) {
        cp = ((uint32_t)(p[0] & 0x0F) << 12) | ((uint32_t)(p[1] & 0x3F) << 6) | (uint32_t)(p[2] & 0x3F);
        width = (cp >= 0x800 && !(cp >= 0xD800 && cp <= 0xDFFF)) ? 3 : 0;
    } else if ((p[0] & 0xF8) == 0xF0 && cont == 3) {
        cp = ((uint32_t)(p[0] & 0x07) << 18) | ((uint32_t)(p[1] & 0x3F) << 12) | ((uint32_t)(p[2] & 0x3F) << 6) | (uint32_t)(p[3] & 0x3F);
        width = (cp >= 0x10000 && cp <= 0x10FFFF) ? 4 : 0;
    }
    if (!width) return false;
    /* Binary search exact Unicode General Category L*, M*, N* ranges (excludes Z*, P*, S*, C*). */
    size_t lo = 0, hi = sizeof UNICODE_WORD_RANGES / sizeof *UNICODE_WORD_RANGES;
    while (lo < hi) {
        size_t mid = lo + (hi - lo) / 2;
        if (cp < UNICODE_WORD_RANGES[mid].lo) hi = mid;
        else if (cp > UNICODE_WORD_RANGES[mid].hi) lo = mid + 1;
        else return true;
    }
    return false;
}

static bool secret(const char *t) {
    static const char *const marks[] = {"-----BEGIN ", "ghp_", "gho_", "ghs_", "ghr_", "ghu_", "github_pat_", "sk-", "ops_", "AKIA", "xoxb-", "xoxp-"};
    static const int tail[] = {12, 30, 30, 30, 30, 30, 30, 24, 30, 16, 20, 20};
    for (const char *at = t; *at; at++)
        for (size_t i = 0; i < sizeof marks / sizeof *marks; i++) {
            if (!starts(at, marks[i])) continue;
            if (!i) {
                const char *p = at + len(marks[0]);
                while (*p && *p != '\n' && !starts(p, "PRIVATE KEY")) p++;
                if (starts(p, "PRIVATE KEY")) return true;
                continue;
            }
            if (secret_prev_word_char(t, at)) continue;
            int n = 0;
            for (const char *p = at + len(marks[i]); secret_word_char(*p); p++) n++;
            if (n >= tail[i]) return true;
        }
    return false;
}

/* Without control characters or marks that turn text around, so a message
   cannot drive a terminal. A line stays one line when one_line is set. */
void clean(text *out, const char *in, bool one_line) {
    for (const unsigned char *at = (const unsigned char *)in; *at;) {
        if (*at == '\n' || *at == '\t') {
            add(out, one_line ? " " : *at == '\n' ? "\n" : "\t");
            at++;
        } else if (*at < 0x20 || *at == 0x7F) {
            at++;
        } else if (at[0] == 0xC2 && at[1] >= 0x80 && at[1] <= 0x9F) {
            at += 2;
        } else if (at[0] == 0xE2 && ((at[1] == 0x80 && ((at[2] >= 0xAA && at[2] <= 0xAE) || at[2] == 0xA8 || at[2] == 0xA9)) || (at[1] == 0x81 && at[2] >= 0xA6 && at[2] <= 0xA9))) {
            at += 3;
        } else {
            add_bytes(out, (const char *)at++, 1);
        }
    }
}

static void fresh(text *id, uint64_t now) {
    uint64_t mixed = p_tick();
    add_number(id, now, 16), add(id, "-");
    for (int shift = 20; shift >= 0; shift -= 4) add_bytes(id, &"0123456789abcdef"[mixed >> (shift + 24) & 15], 1);
}

/* The id that this sender's key stands for: made once, so a retry finds it. */
static s_result reserve(store *s, const message *m, const char *key, text *id) {
    if (len(key) > 100) return say(s, S_REFUSED, "the key is too long");
    text whole = {0}, name = {0}, line = {0};
    clean(&line, key, true);
    add(&whole, m->from), add(&whole, " "), add(&whole, m->to), add(&whole, " "), add(&whole, line.data ? line.data : "");
    uint64_t hash = 14695981039346656037ull;
    for (const char *at = whole.data ? whole.data : ""; *at; at++) hash = (hash ^ (unsigned char)*at) * 1099511628211ull;
    add(&name, "key."), add_number(&name, hash, 20);
    add(&whole, "\n"), add(&whole, id->data);
    s_result result = S_DAMAGED;
    char *data = NULL;
    if (whole.failed || name.failed || line.failed) result = say(s, S_DAMAGED, "out of memory");
    else if ((result = make(s, "key", name.data, whole.data)) == S_NOTHING && (result = event_of(s, "key", name.data, &data)) == S_OK) {
        size_t n = 0;
        while (data[n] && data[n] != '\n') n++;
        bool mine = data[n] && store_id_ok(data + n + 1);
        for (size_t i = 0; mine && i <= n; i++) mine = data[i] == whole.data[i];
        if (mine) {
            text_free(id);
            add(id, data + n + 1);
            result = id->failed ? say(s, S_DAMAGED, "out of memory") : S_OK;
        } else {
            result = say(s, S_REFUSED, "that key is in use: choose another");
        }
    }
    p_free(data), text_free(&whole), text_free(&name), text_free(&line);
    return result;
}

static bool same_post_content(const message *there, const message *m, const char *about, const char *subject, const char *body) {
    return same(there->from, m->from) && same(there->to, m->to)
           && same(nz(there->for_session), nz(m->for_session))
           && same(nz(there->repository), nz(m->repository))
           && same(there->kind, m->kind)
           && same(there->about, about ? about : "") && same(there->urgency, m->urgency)
           && same(there->re, m->re) && same(there->subject, subject) && same(there->body, body);
}

/* Read-only lookup of an existing key reservation (without creating one). */
static s_result find_reserved(store *s, const message *m, const char *key, text *id) {
    if (len(key) > 100) return say(s, S_REFUSED, "the key is too long");
    text whole = {0}, name = {0}, line = {0};
    clean(&line, key, true);
    add(&whole, m->from), add(&whole, " "), add(&whole, m->to), add(&whole, " "), add(&whole, line.data ? line.data : "");
    uint64_t hash = 14695981039346656037ull;
    for (const char *at = whole.data ? whole.data : ""; *at; at++) hash = (hash ^ (unsigned char)*at) * 1099511628211ull;
    add(&name, "key."), add_number(&name, hash, 20);
    s_result result = S_DAMAGED;
    char *data = NULL;
    if (whole.failed || name.failed || line.failed) result = say(s, S_DAMAGED, "out of memory");
    else if ((result = event_of(s, "key", name.data, &data)) == S_OK) {
        size_t n = 0;
        while (data[n] && data[n] != '\n') n++;
        bool mine = data[n] && n == whole.length && store_id_ok(data + n + 1);
        for (size_t i = 0; mine && i < n; i++) mine = data[i] == whole.data[i];
        if (mine) {
            text_free(id);
            add(id, data + n + 1);
            result = id->failed ? say(s, S_DAMAGED, "out of memory") : S_OK;
        } else {
            result = say(s, S_REFUSED, "that key is in use: choose another");
        }
    }
    p_free(data), text_free(&whole), text_free(&name), text_free(&line);
    return result;
}

typedef struct {
    char **items;
    size_t count, cap;
    bool failed;
} seed_vec;

static void seed_vec_free(seed_vec *v) {
    for (size_t i = 0; i < v->count; i++) p_free(v->items[i]);
    p_free(v->items);
    *v = (seed_vec){0};
}

static bool seed_collect_cb(void *user, const char *name) {
    seed_vec *v = user;
    if (v->count == v->cap) {
        size_t next = v->cap ? v->cap * 2 : 16;
        char **grown = p_alloc(next * sizeof *grown);
        if (!grown) return v->failed = true, false;
        if (v->count) memcpy(grown, v->items, v->count * sizeof *grown);
        p_free(v->items);
        v->items = grown, v->cap = next;
    }
    char *dup = copy(name, len(name));
    if (!dup) return v->failed = true, false;
    v->items[v->count++] = dup;
    return true;
}

bool store_kv_field(const char *data, const char *key, char *out, size_t room) {
    size_t kn = len(key);
    const char *p = data;
    while (*p) {
        const char *nl = p;
        while (*nl && *nl != '\n') nl++;
        if (!*nl) return false; /* a line that is cut short: what it says is not all of it */
        size_t ln = (size_t)(nl - p);
        if (ln >= kn + 2) {
            bool match = true;
            for (size_t i = 0; i < kn; i++)
                if (p[i] != key[i]) { match = false; break; }
            if (match && p[kn] == ':' && p[kn + 1] == ' ') {
                size_t vn = ln - (kn + 2);
                if (vn >= room) return false;
                memcpy(out, p + kn + 2, vn);
                out[vn] = 0;
                return true;
            }
        }
        p = nl + 1;
    }
    return false;
}

static s_result write_feed_file(store *s, const char *name, const char *body, size_t body_len, bool replace) {
    text fdir = {0}, fp = {0}, fu = {0};
    add(&fdir, s->folder), add(&fdir, "/feed");
    add(&fp, fdir.data ? fdir.data : ""), add(&fp, "/"), add(&fp, name);
    add_number(&fu, p_tick(), 0);
    p_result r = (fdir.failed || fp.failed || fu.failed || p_folder(fdir.data) != P_OK)
                     ? P_FAILED
                     : p_write(fp.data, body, body_len, replace, fu.data);
    text_free(&fdir), text_free(&fp), text_free(&fu);
    if (r == P_OK || r == P_EXISTS) return S_OK;
    if (r == P_UNFLUSHED) return say(s, S_DAMAGED, "the store cannot be flushed");
    return say(s, S_DAMAGED, "the feed history cannot be written");
}

static s_result write_feed_imm(store *s, const char *name, const char *body, size_t body_len) {
    return write_feed_file(s, name, body, body_len, false);
}

/* Seeds feed/ from existing live messages/ links and targeted posts the first time feed/ is created
   (or when upgrading from .seeded to .seeded2), so a store never loses existing silence spans or repo tags. */
s_result store_ensure_feed_seeded(store *s) {
    text fdir = {0}, sp = {0}, mdir = {0};
    add(&fdir, s->folder), add(&fdir, "/feed");
    add(&sp, fdir.data ? fdir.data : ""), add(&sp, "/.seeded2");
    add(&mdir, s->folder), add(&mdir, "/messages");
    if (fdir.failed || sp.failed || mdir.failed) {
        text_free(&fdir), text_free(&sp), text_free(&mdir);
        return say(s, S_DAMAGED, "out of memory");
    }
    if (p_folder(fdir.data) != P_OK) {
        text_free(&fdir), text_free(&sp), text_free(&mdir);
        return say(s, S_DAMAGED, "the feed history cannot be written");
    }
    char *sdata = NULL;
    size_t slen = 0;
    p_result sr = p_read(sp.data, 64, &sdata, &slen);
    p_free(sdata);
    if (sr == P_OK) {
        text_free(&fdir), text_free(&sp), text_free(&mdir);
        return S_OK;
    }
    if (sr != P_MISSING) {
        text_free(&fdir), text_free(&sp), text_free(&mdir);
        return say(s, S_DAMAGED, "the feed history cannot be read");
    }

    seed_vec names = {0};
    p_result lr = p_list(mdir.data, seed_collect_cb, &names);
    if (lr != P_OK && lr != P_MISSING) {
        seed_vec_free(&names);
        text_free(&fdir), text_free(&sp), text_free(&mdir);
        return say(s, S_DAMAGED, "the store cannot be read");
    }
    if (names.failed) {
        seed_vec_free(&names);
        text_free(&fdir), text_free(&sp), text_free(&mdir);
        return say(s, S_DAMAGED, "out of memory");
    }
    s_result res = S_OK;
    bool complete = true;
    for (size_t i = 0; i < names.count && res == S_OK; i++) {
        const char *nm = names.items[i];
        size_t n = len(nm);
        if (n > 5 && same(nm + n - 5, ".post")) {
            char *id = copy(nm, n - 5);
            if (!id) { res = say(s, S_DAMAGED, "out of memory"); break; }
            text p = {0};
            add(&p, mdir.data), add(&p, "/"), add(&p, nm);
            char *data = NULL;
            size_t length = 0;
            p_result rr = p.failed ? P_FAILED : p_read(p.data, MOST_FILE, &data, &length);
            text_free(&p);
            if (rr == P_OK) {
                message m = {0};
                const char *why = NULL;
                if (store_parse_post(data, length, id, &m, &why) == S_OK) {
                    if (*nz(m.for_session)) {
                        text fnm = {0}, fbody = {0};
                        add(&fnm, id), add(&fnm, ".target");
                        add(&fbody, "to: "), add(&fbody, nz(m.to)), add(&fbody, "\nfor: "), add(&fbody, m.for_session);
                        if (*nz(m.repository)) add(&fbody, "\nrepository: "), add(&fbody, m.repository);
                        add(&fbody, "\nkind: "), add(&fbody, nz(m.kind)), add(&fbody, "\ntime: "), add_number(&fbody, message_time(&m), 0);
                        add(&fbody, "\nend: yes\n");
                        if (fnm.failed || fbody.failed) res = say(s, S_DAMAGED, "out of memory");
                        else res = write_feed_imm(s, fnm.data, fbody.data, fbody.length);
                        text_free(&fnm), text_free(&fbody);
                    } else {
                        text fnm = {0};
                        add(&fnm, id), add(&fnm, ".nt");
                        if (fnm.failed) res = say(s, S_DAMAGED, "out of memory");
                        else res = write_feed_imm(s, fnm.data, "n\n", 2);
                        text_free(&fnm);
                    }
                    message_free(&m);
                }
            } else if (rr != P_MISSING) {
                complete = false;
            }
            p_free(id);
        } else {
            const char *dot = nm;
            while (*dot && *dot != '.') dot++;
            if (*dot == '.' && starts(dot + 1, "link.") && len(dot + 6) == 4) {
                char *id = copy(nm, (size_t)(dot - nm));
                const char *kkkk = dot + 6;
                text p = {0};
                add(&p, mdir.data), add(&p, "/"), add(&p, nm);
                char *data = NULL;
                size_t length = 0;
                p_result rr = (!id || p.failed) ? P_FAILED : p_read(p.data, MOST_FILE, &data, &length);
                text_free(&p);
                if (rr == P_OK) {
                    char st[16], by[72], sess[72], repo[40] = {0}, when[24], note[MOST_NOTE + 1], end[8];
                    uint64_t step_us = 0;
                    if (len(data) == length && store_kv_field(data, "state", st, sizeof st)
                        && store_kv_field(data, "by", by, sizeof by)
                        && store_kv_field(data, "session", sess, sizeof sess)
                        && store_kv_field(data, "time", when, sizeof when) && read_time(when, &step_us) && store_step_note(data, note)
                        && store_kv_field(data, "end", end, sizeof end) && same(end, "yes")) {
                        (void)store_kv_field(data, "repository", repo, sizeof repo);
                        text fnm = {0}, fbody = {0};
                        if (same(st, "taken")) {
                            add(&fnm, id), add(&fnm, ".take."), add(&fnm, kkkk);
                            add(&fbody, "by: "), add(&fbody, by), add(&fbody, "\nsession: "), add(&fbody, sess);
                            add(&fbody, "\nrepository: "), add(&fbody, repo);
                            add(&fbody, "\nwhen: "), add_number(&fbody, step_us, 0), add(&fbody, "\nend: yes\n");
                        } else {
                            add(&fnm, id), add(&fnm, ".end."), add(&fnm, kkkk);
                            add(&fbody, "state: "), add(&fbody, st), add(&fbody, "\nwhen: "), add_number(&fbody, step_us, 0);
                            add(&fbody, "\nend: yes\n");
                        }
                        if (fnm.failed || fbody.failed) res = say(s, S_DAMAGED, "out of memory");
                        else res = write_feed_file(s, fnm.data, fbody.data, fbody.length, same(st, "taken"));
                        text_free(&fnm), text_free(&fbody);
                    }
                    p_free(data);
                } else if (rr != P_MISSING) {
                    complete = false;
                }
                p_free(id);
            }
        }
    }
    seed_vec_free(&names);
    if (res == S_OK && complete) res = write_feed_imm(s, ".seeded2", "seeded\n", 7);
    text_free(&fdir), text_free(&sp), text_free(&mdir);
    return res;
}

static s_result write_target_marker(store *s, const char *id, const message *m, uint64_t stamp) {
    s_result res = store_ensure_feed_seeded(s);
    if (res != S_OK) return res;
    text fnm = {0}, fbody = {0};
    add(&fnm, id), add(&fnm, ".target");
    add(&fbody, "to: "), add(&fbody, m->to), add(&fbody, "\nfor: "), add(&fbody, m->for_session);
    if (*nz(m->repository)) add(&fbody, "\nrepository: "), add(&fbody, m->repository);
    add(&fbody, "\nkind: "), add(&fbody, m->kind), add(&fbody, "\ntime: "), add_number(&fbody, stamp, 0), add(&fbody, "\nend: yes\n");
    if (fnm.failed || fbody.failed) res = say(s, S_DAMAGED, "out of memory");
    else res = write_feed_imm(s, fnm.data, fbody.data, fbody.length);
    text_free(&fnm), text_free(&fbody);
    return res;
}

static s_result write_nontarget_marker(store *s, const char *id) {
    s_result res = store_ensure_feed_seeded(s);
    if (res != S_OK) return res;
    text fnm = {0};
    add(&fnm, id), add(&fnm, ".nt");
    if (fnm.failed) res = say(s, S_DAMAGED, "out of memory");
    else res = write_feed_imm(s, fnm.data, "n\n", 2);
    text_free(&fnm);
    return res;
}

static s_result write_pub_at_marker(store *s, const char *id, uint64_t pub_us) {
    s_result res = store_ensure_feed_seeded(s);
    if (res != S_OK) return res;
    text fnm = {0}, body = {0};
    add(&fnm, id), add(&fnm, ".pub_at");
    add(&body, "when: "), add_number(&body, pub_us, 0), add(&body, "\nend: yes\n");
    if (fnm.failed || body.failed) res = say(s, S_DAMAGED, "out of memory");
    else res = write_feed_imm(s, fnm.data, body.data, body.length);
    text_free(&fnm), text_free(&body);
    return res;
}

static s_result write_pending_target(store *s, const char *id) {
    s_result res = store_ensure_feed_seeded(s);
    if (res != S_OK) return res;
    text fnm = {0};
    add(&fnm, id), add(&fnm, ".pending");
    if (fnm.failed) res = say(s, S_DAMAGED, "out of memory");
    else res = write_feed_imm(s, fnm.data, "pending\n", 8);
    text_free(&fnm);
    return res;
}

static void remove_pending_target(store *s, const char *id) {
    text tfp = {0};
    add(&tfp, s->folder), add(&tfp, "/feed/"), add(&tfp, id), add(&tfp, ".pending");
    if (!tfp.failed) (void)p_remove(tfp.data);
    text_free(&tfp);
}

s_result store_post(store *s, const message *m, const char *key, text *id) {
    const char *for_s = nz(m->for_session);
    const char *repo = nz(m->repository);
    if (!address_ok(m->from, false)) return say(s, S_REFUSED, "say who you are: --as project/lane");
    if (!address_ok(m->to, true)) return say(s, S_REFUSED, "the reader is project/lane, or project/all");
    if (!session_ok(for_s)) return say(s, S_REFUSED, "the target session name is invalid or too long");
    if (*for_s && !address_ok(m->to, false)) return say(s, S_REFUSED, "a message for one session must name a lane, not /all");
    if (*repo && (!repo_ok(repo) || address_ok(m->to, false) || *for_s)) return say(s, S_REFUSED, "the repository name is invalid");
    if (!one_of(m->kind, kinds)) return say(s, S_REFUSED, "the kind is request, handoff, answer, finding or headsup");
    if (!one_of(m->urgency, urgencies)) return say(s, S_REFUSED, "the urgency is now, next or whenever");
    if (len(m->subject) > 120) return say(s, S_REFUSED, "the subject is over 120 bytes");
    if (len(m->about) > 1000) return say(s, S_REFUSED, "the --about list is over 1000 bytes");
    if (len(m->body) > MOST_BODY) return say(s, S_REFUSED, "the body is over 16384 bytes");
    if (*m->re) {
        message other;
        s_result result = store_message(s, m->re, &other);
        message_free(&other);
        if (result != S_OK) return result;
    }
    text subject = {0}, about = {0}, body = {0}, out = {0};
    clean(&subject, m->subject, true), clean(&about, m->about, true), clean(&body, m->body, false);
    s_result result = S_REFUSED;
    bool blank = true;
    for (const char *p = subject.data ? subject.data : ""; *p; p++) blank = blank && *p == ' ';
    if (subject.failed || about.failed || body.failed) {
        result = say(s, S_DAMAGED, "out of memory");
    } else if (blank || !body.length) {
        s->why = "a message needs a subject and a body";
    } else if (secret(subject.data) || secret(body.data) || secret(about.data ? about.data : "") || secret(for_s)) {
        s->why = "this looks like it contains a secret, so it was not sent";
    } else {
        /* At live admission capacity, still allow an exact retry of an already-reserved key (live or archived)
           without creating files, while refusing conflicting retries and genuinely new sends. */
        if (s->count >= store_max_names / 2) {
            if (*key) {
                s_result fr = find_reserved(s, m, key, id);
                if (fr == S_OK) {
                    message there = {0};
                    s_result mr = store_message(s, id->data, &there);
                    if (mr == S_OK) {
                        bool match = same_post_content(&there, m, about.data, subject.data, body.data);
                        message_free(&there);
                        text_free(&subject), text_free(&about), text_free(&body), text_free(&out);
                        return match ? S_OK : say(s, S_REFUSED, "that key stands for another message");
                    }
                    message_free(&there);
                    if (mr == S_DAMAGED) {
                        text_free(&subject), text_free(&about), text_free(&body), text_free(&out);
                        return S_DAMAGED;
                    }
                    text_free(id);
                } else if (fr != S_NOTHING) {
                    text_free(&subject), text_free(&about), text_free(&body), text_free(&out);
                    return fr;
                }
            }
            text_free(&subject), text_free(&about), text_free(&body), text_free(&out);
            return say(s, S_REFUSED, "the store is full: archive it first");
        }
        uint64_t now = p_now();
        fresh(id, now);
        result = id->failed ? say(s, S_DAMAGED, "out of memory") : *key ? reserve(s, m, key, id) : S_OK;
        if (result == S_OK && *key) {
            message arch = {0};
            s_result ar = archive_read_message(s, id->data, &arch);
            if (ar == S_OK) {
                if (!same_post_content(&arch, m, about.data, subject.data, body.data))
                    result = say(s, S_REFUSED, "that key stands for another message");
                message_free(&arch);
                text_free(&subject), text_free(&about), text_free(&body), text_free(&out);
                return result;
            }
            message_free(&arch);
            if (ar == S_DAMAGED) {
                text_free(&subject), text_free(&about), text_free(&body), text_free(&out);
                return S_DAMAGED;
            }
        }
        if (result == S_OK) {
            uint64_t stamp = now;
            if (*key && id->data) {
                uint64_t parsed = 0;
                const char *p = id->data;
                while (*p >= '0' && *p <= '9') parsed = parsed * 10 + (uint64_t)(*p++ - '0');
                if (*p == '-' && parsed) stamp = parsed;
            }
            add(&out, "id: "), add(&out, id->data), add(&out, "\ntime: "), add_time(&out, stamp);
            add(&out, "\nfrom: "), add(&out, m->from), add(&out, "\nto: "), add(&out, m->to);
            if (*for_s) add(&out, "\nfor: "), add(&out, for_s);
            if (*repo) add(&out, "\nrepository: "), add(&out, repo);
            add(&out, "\nkind: "), add(&out, m->kind);
            add(&out, "\nabout: "), add(&out, about.data ? about.data : ""), add(&out, "\nurgency: "), add(&out, m->urgency);
            add(&out, "\nre: "), add(&out, m->re), add(&out, "\ndue: ");
            if (m->due) add_number(&out, m->due, 0);
            add(&out, "\nlength: "), add_number(&out, body.length, 0);
            add(&out, "\nsubject: "), add(&out, subject.data), add(&out, "\n\n"), add(&out, body.data);
            if (*key && s->pause) s->pause(s->pause_user, "post-write");
            bool published = false, pre_wrote_pending = false;
            if (out.failed) {
                result = say(s, S_DAMAGED, "out of memory");
            } else {
                if (*for_s && !*key) {
                    result = write_target_marker(s, id->data, m, stamp);
                } else if (*for_s && *key) {
                    s_result lp = live_post(s, id->data);
                    if (lp == S_REFUSED) {
                        message pre_arch = {0};
                        s_result par = archive_read_message(s, id->data, &pre_arch);
                        message_free(&pre_arch);
                        if (par == S_NOTHING) {
                            result = write_pending_target(s, id->data);
                            if (result == S_OK) pre_wrote_pending = true;
                        } else if (par == S_DAMAGED) {
                            result = S_DAMAGED;
                        }
                    } else if (lp != S_OK) {
                        result = lp;
                    }
                }
                if (result == S_OK) result = make_ex(s, id->data, "post", out.data, &published);
                if (published && !*for_s && !*key) {
                    s_result nt_r = write_nontarget_marker(s, id->data);
                    if (result == S_OK) result = nt_r;
                }
            }
            if (published && *key) {
                if (s->pause) s->pause(s->pause_user, "after-post-write");
                /* Second look after publication: if the keyed message was archived while we raced, remove our
                   late live post so the closed job can never reopen as open. */
                message arch = {0};
                const char *write_why = s->why;
                s_result ar = archive_read_message(s, id->data, &arch);
                if (ar == S_OK) {
                    s_result rm = remove_event(s, id->data, "post");
                    bool match = same_post_content(&arch, m, about.data, subject.data, body.data);
                    message_free(&arch);
                    if (pre_wrote_pending) remove_pending_target(s, id->data);
                    if (rm != S_OK) result = rm;
                    else if (!match) result = say(s, S_REFUSED, "that key stands for another message");
                    else if (result != S_OK) s->why = write_why;
                } else {
                    message_free(&arch);
                    if (ar == S_DAMAGED) result = S_DAMAGED;
                    else if (ar == S_NOTHING) {
                        if (result == S_OK) {
                            if (*for_s) result = write_target_marker(s, id->data, m, stamp);
                            else result = write_nontarget_marker(s, id->data);
                            if (result == S_OK && now > stamp) result = write_pub_at_marker(s, id->data, now);
                        }
                        if (result == S_OK) remove_pending_target(s, id->data);
                        else s->why = write_why;
                    } else if (result != S_OK) s->why = write_why;
                }
            } else if (result == S_NOTHING && *key) {
                if (s->pause) s->pause(s->pause_user, "post-collision");
                message there = {0};
                result = store_message(s, id->data, &there);
                if (result == S_REFUSED && same(s->why, "there is no such message")) {
                    /* Live post was archived between create collision and read: check archive! */
                    s_result ar = archive_read_message(s, id->data, &there);
                    result = ar == S_OK ? S_OK : ar == S_NOTHING ? say(s, S_REFUSED, "there is no such message") : S_DAMAGED;
                }
                if (result == S_OK && !same_post_content(&there, m, about.data, subject.data, body.data)) {
                    if (pre_wrote_pending && !*nz(there.for_session)) remove_pending_target(s, id->data);
                    result = say(s, S_REFUSED, "that key stands for another message");
                }
                if (result == S_OK && *for_s && !there.archived) {
                    result = store_ensure_feed_seeded(s);
                    if (result == S_OK) {
                        uint64_t ts = message_time(&there);
                        text fnm = {0}, fbody = {0};
                        add(&fnm, id->data), add(&fnm, ".target");
                        add(&fbody, "to: "), add(&fbody, there.to), add(&fbody, "\nfor: "), add(&fbody, for_s);
                        if (*nz(there.repository)) add(&fbody, "\nrepository: "), add(&fbody, there.repository);
                        add(&fbody, "\nkind: "), add(&fbody, there.kind), add(&fbody, "\ntime: "), add_number(&fbody, ts ? ts : stamp, 0), add(&fbody, "\nend: yes\n");
                        if (fnm.failed || fbody.failed) result = say(s, S_DAMAGED, "out of memory");
                        else result = write_feed_imm(s, fnm.data, fbody.data, fbody.length);
                        text_free(&fnm), text_free(&fbody);
                        if (result == S_OK) remove_pending_target(s, id->data);
                    }
                }
                message_free(&there);
            } else if (result == S_NOTHING) {
                result = say(s, S_DAMAGED, "two messages got one id: send it again");
            }
        }
    }
    text_free(&subject), text_free(&about), text_free(&body), text_free(&out);
    return result;
}

/* Adds one link. S_NOTHING when someone else made that link first. */
/* Writes the next step. With after, the job as that very step leaves it: the written text applied by store_apply_step,
   the replay's own rules, never a second copy of them. */
static s_result add_link(store *s, const char *id, const job *now, actor me, const char *state, const char *note, const char *instead, bool *published) {
    if (published) *published = false;
    if (now->links >= MOST_LINKS - 2 && !same(state, "done") && !same(state, "refused")) return say(s, S_REFUSED, "this job changed hands too often: close it and ask again");
    if (!session_ok(me.session)) return say(s, S_REFUSED, "the session name is invalid or too long");
    const char *repo = nz(me.repository);
    if (*repo && !repo_ok(repo)) return say(s, S_REFUSED, "the repository name is invalid");
    text out = {0}, line = {0}, name = {0};
    clean(&line, note, true), link_name(&name, now->links);
    s_result result;
    if (line.length > MOST_NOTE) result = say(s, S_REFUSED, "the note or the session name is too long");
    else if (secret(line.data ? line.data : "")) result = say(s, S_REFUSED, "the note looks like it contains a secret");
    else {
        add(&out, "by: "), add(&out, me.lane), add(&out, "\ntime: "), add_time(&out, p_now()), add(&out, "\nsession: "), add(&out, me.session ? me.session : "");
        if (*repo) add(&out, "\nrepository: "), add(&out, repo);
        if (instead) add(&out, "\ninstead-of: "), add(&out, instead);
        add(&out, "\nstate: "), add(&out, state), add(&out, "\nnote: "), add(&out, line.data ? line.data : ""), add(&out, "\nend: yes\n");
        bool full = out.failed || line.failed || name.failed;
        result = full ? say(s, S_DAMAGED, "out of memory") : make_ex(s, id, name.data, out.data, published);
    }
    text_free(&out), text_free(&line), text_free(&name);
    return result;
}

bool dest_owns(const char *lane, const message *m) {
    size_t n = len(lane);
    if (n <= 6 || !same(lane + n - 6, "/owner")) return false;
    for (size_t i = 0; i <= n - 6; i++)
        if (lane[i] != m->to[i]) return false;
    return true;
}

bool owns(const char *lane, const message *m) {
    size_t n = len(lane);
    if (n <= 6 || !same(lane + n - 6, "/owner")) return false;
    const char *sides[] = {m->to, m->from};
    for (int side = 0; side < 2; side++) {
        bool equal = true;
        for (size_t i = 0; i <= n - 6 && equal; i++) equal = lane[i] == sides[side][i];
        if (equal) return true;
    }
    return false;
}

bool may_replace(const message *m, actor me) {
    const char *for_s = nz(m->for_session), *my_s = nz(me.session);
    return is_job(m) && *for_s && *my_s && !same(for_s, my_s) && same(m->to, nz(me.lane));
}

/* Why me may not make this change, or NULL. instead is the session that a take or a takeover's release names as ended, and
   NULL for one that names none: whether it had ended was decided when the step was written, and is not asked of a replay. */
static const char *objection(const message *m, const job *now, actor me, change what, const char *instead) {
    const char *for_s = nz(m->for_session);
    const char *my_s = nz(me.session);
    const char *m_repo = nz(m->repository);
    bool wrong_repo = *m_repo && !same(m_repo, nz(me.repository));
    bool taker = now->state == TAKEN && same(now->by, me.lane) && (!*now->session || same(now->session, my_s)) && !wrong_repo;
    bool wrong_dest_session = *for_s && same(m->to, me.lane) && !same(for_s, my_s);
    if (now->state == DONE || now->state == REFUSED) return "it is already closed";
    switch (what) {
    case TAKE: return now->state == TAKEN ? "it is already taken"
                      : (instead ? may_replace(m, me) && same(instead, m->for_session) : is_for(m, me)) ? NULL : "it is not for you";
    case RELEASE: return now->state != TAKEN ? "it is not taken" : taker || owns(me.lane, m) ? NULL : "someone else took it";
    case FINISH: return now->state != TAKEN ? "take it first" : taker ? NULL : "someone else took it";
    case WITHDRAW: return !same(m->from, me.lane) ? "only its sender withdraws a job" : now->state != OPEN ? "it is taken: only an open job can be withdrawn" : NULL;
    case REPLACE:
        return now->state != TAKEN ? "it is not taken: helio take takes an open job" : !same(now->by, me.lane) ? "another lane took it"
               : wrong_repo ? "it is for another repository" : !*now->session ? "its taker named no session: any session of the lane may finish it"
               : !*my_s ? "say which session you are: --session" : same(now->session, my_s) ? "this session took it"
               : !instead || !same(instead, now->session) ? "it names another session than the taker's" : NULL;
    default:
        if (taker || (now->state == OPEN && is_for(m, me))) return NULL;
        if (!wrong_dest_session && (same(m->from, me.lane) || owns(me.lane, m))) return NULL;
        return "it is not yours to refuse";
    }
}

/* The job after the step this call published: that step is read back from its file and applied as a replay applies
   it, so the reply describes what the store holds and not what was meant to be written. */
static s_result read_back_step(store *s, const message *m, const job *now, job_change *jc) {
    text name = {0};
    link_name(&name, now->links);
    char *data = NULL;
    s_result r = name.failed ? say(s, S_DAMAGED, "out of memory") : event_of(s, m->id, name.data, &data);
    text_free(&name);
    if (r == S_NOTHING) {
        s_result live = live_post(s, m->id);
        return live == S_REFUSED ? say(s, S_REFUSED, "it was archived") : live != S_OK ? live : say(s, S_DAMAGED, "the step written cannot be found");
    }
    if (r != S_OK) {
        p_free(data);
        return r;
    }
    job after = *now;
    bool ok = store_apply_step(m, &after, data);
    p_free(data);
    if (!ok) return say(s, S_DAMAGED, "the step written cannot be read back");
    after.links = now->links + 1; /* the replay counts the steps it applies */
    jc->has_job = true, jc->now = after;
    return S_OK;
}

/* ended, when given, says whether the session that an open job names has ended, or for REPLACE the one that took it, as S_OK;
   S_NOTHING when it has not. It is asked of each state of the chain, so a release meanwhile counts. */
static s_result change_job(store *s, const char *id, actor me, change what, const char *note, session_ended ended, void *user, job_change *jc) {
    static const char *const states[] = {"taken", "released", "done", "refused", "refused", "released"};
    if (jc) *jc = (job_change){0};
    if (s->pause) s->pause(s->pause_user, "change"); /* test pause: an attempt to change a job is being made */
    if (!address_ok(me.lane, false)) return say(s, S_REFUSED, "say who you are: --as project/lane");
    message m;
    s_result result = store_message(s, id, &m);
    if (result != S_OK) return result;
    if (!may_see(&m, me.lane)) {
        message_free(&m);
        return say(s, S_REFUSED, "there is no such message");
    }
    if (m.archived) {
        result = say(s, S_REFUSED, "it was archived");
        job archived = {0};
        const char *why = s->why;
        s_result jr = is_job(&m) ? store_job(s, &m, &archived) : S_NOTHING;
        if (jr == S_DAMAGED) result = jr; /* an archived chain that cannot be read is damage, not a refusal */
        else {
            if (jr == S_OK && jc) jc->has_job = true, jc->now = archived;
            s->why = why;
        }
    } else if (!is_job(&m)) result = say(s, S_REFUSED, "only a request or a handoff can be taken");
    if (result == S_OK) {
        /* Refuse if an archived terminal copy already exists; fail closed on archive I/O or parse errors (S_DAMAGED);
           allow ordinary in-progress archival (S_REFUSED = valid archived post without terminal links yet) to proceed. */
        s_result ar = archive_has_terminal_job(s->folder, id, NULL);
        if (ar == S_OK) {
            result = say(s, S_REFUSED, "it was archived");
            job closed = {0};
            const char *why = s->why;
            s_result jr = store_job(s, &m, &closed);
            if (jr == S_DAMAGED) result = jr;
            else {
                if (jr == S_OK && jc) jc->has_job = true, jc->now = closed;
                s->why = why;
            }
        } else if (ar == S_DAMAGED) result = say(s, S_DAMAGED, "an archived job cannot be read");
    }
    unsigned before = MOST_LINKS + 1;
    while (result == S_OK) {
        job now;
        if ((result = store_job(s, &m, &now)) != S_OK) break;
        if (now.links == before) {
            result = say(s, S_DAMAGED, "the next step of this job is there but cannot be read");
            break;
        }
        before = now.links;
        const char *named = what == REPLACE ? now.session : what == TAKE ? m.for_session : NULL, *instead = NULL;
        const char *why = objection(&m, &now, me, what, what == REPLACE ? named : NULL);
        if (what == REPLACE ? !why : why && what == TAKE && ended && !objection(&m, &now, me, what, named)) {
            s->why = NULL;
            s_result gone = ended(s, &m, &now, user);
            if (gone == S_DAMAGED) {
                result = say(s, S_DAMAGED, what == REPLACE ? "whether the session that took it has ended cannot be read" : "whether the session it names has ended cannot be read");
                if (jc) jc->has_job = true, jc->now = now;
                break;
            }
            if (gone == S_OK) why = NULL, instead = named;
            else if (jc) jc->waits = true;
            if (gone != S_OK) why = s->why ? s->why : what == REPLACE ? "the session that took it is not silent yet" : "it is for another session, which is not silent yet";
        }
        if (why) {
            result = say(s, S_REFUSED, why);
            if (jc) jc->has_job = true, jc->now = now;
        } else {
            if (s->pause) s->pause(s->pause_user, "write");
            bool published = false;
            result = add_link(s, id, &now, me, states[what], note, instead, &published);
            if (!published && result == S_REFUSED && jc) jc->has_job = true, jc->now = now; /* refused before the write: as it stands */
            if (published && jc) jc->published = true;
            if (published) {
                if (s->pause) s->pause(s->pause_user, "after-write");
                const char *write_why = s->why;
                s_result live = live_post(s, id);
                s_result ar = live == S_OK ? archive_has_terminal_job(s->folder, id, NULL) : S_NOTHING;
                if (live == S_REFUSED || ar == S_OK || ar == S_DAMAGED) {
                    text name = {0};
                    link_name(&name, now.links);
                    s_result rm = name.failed ? say(s, S_DAMAGED, "out of memory") : remove_event(s, id, name.data);
                    text_free(&name);
                    if (result == S_OK) {
                        if (ar == S_DAMAGED) result = rm == S_OK ? say(s, S_DAMAGED, "an archived job cannot be read") : rm;
                        else result = rm == S_OK ? say(s, S_REFUSED, "it was archived") : rm;
                    } else if (rm == S_OK) {
                        s->why = write_why;
                    }
                } else if (live != S_OK) {
                    result = live;
                } else if (result != S_OK) {
                    s->why = write_why;
                }
            }
            if (result == S_OK && jc) result = read_back_step(s, &m, &now, jc);
            if (result == S_OK && published) {
                result = store_ensure_feed_seeded(s);
                if (result == S_OK) {
                    uint64_t step_us = (jc && jc->has_job) ? jc->now.when : p_now();
                    text fnm = {0}, fbody = {0};
                    if (what == TAKE) {
                        const char *trepo = *nz(me.repository) ? me.repository : nz(m.repository);
                        add(&fnm, id), add(&fnm, ".take."), add_number(&fnm, now.links, 4);
                        add(&fbody, "by: "), add(&fbody, me.lane), add(&fbody, "\nsession: "), add(&fbody, nz(me.session));
                        add(&fbody, "\nrepository: "), add(&fbody, trepo);
                        add(&fbody, "\nwhen: "), add_number(&fbody, step_us, 0), add(&fbody, "\nend: yes\n");
                    } else {
                        add(&fnm, id), add(&fnm, ".end."), add_number(&fnm, now.links, 4);
                        add(&fbody, "state: "), add(&fbody, states[what]), add(&fbody, "\nwhen: "), add_number(&fbody, step_us, 0), add(&fbody, "\nend: yes\n");
                    }
                    if (fnm.failed || fbody.failed) result = say(s, S_DAMAGED, "out of memory");
                    else result = write_feed_imm(s, fnm.data, fbody.data, fbody.length);
                    text_free(&fnm), text_free(&fbody);
                }
            }
        }
        if (result != S_NOTHING) break;
        result = S_OK; /* the chain grew: decide again from the new end */
    }
    if (result == S_REFUSED && jc && !jc->has_job && is_job(&m)) {
        /* Archived by a peer after this call's step was written: the state the archived chain holds. */
        message arch = {0};
        const char *why = s->why;
        job held = {0};
        s_result ar = archive_read_message(s, id, &arch);
        s_result jr = ar == S_OK ? store_job(s, &arch, &held) : ar;
        message_free(&arch);
        if (jr == S_OK) jc->has_job = true, jc->now = held, s->why = why;
        else if (jr == S_DAMAGED) result = S_DAMAGED; /* an archived chain that cannot be read is damage, as on the branch above */
        else s->why = why;
    }
    message_free(&m);
    return result;
}

s_result store_take(store *s, const char *id, actor me, job_change *jc) { return change_job(s, id, me, TAKE, "", NULL, NULL, jc); }
s_result store_take_ended(store *s, const char *id, actor me, session_ended ended, void *user, job_change *jc) {
    return change_job(s, id, me, TAKE, "", ended, user, jc);
}
/* A takeover keeps which session it found ended, for its second step. */
typedef struct {
    session_ended taker_gone, ended;
    void *user;
    char gone[72];
    unsigned links; /* the steps up to its own release */
} takeover;

static s_result over_taker(store *s, const message *m, const job *now, void *user) {
    takeover *over = user;
    copy_to(over->gone, now->session);
    return over->taker_gone(s, m, now, over->user);
}

static s_result over_target(store *s, const message *m, const job *now, void *user) {
    takeover *over = user;
    if (now->links == over->links && same(m->for_session, over->gone)) return S_OK;
    return over->ended(s, m, now, over->user);
}

s_result store_take_over(store *s, const char *id, actor me, session_ended taker_gone, session_ended ended, void *user, job_change *jc) {
    job_change released = {0};
    takeover over = {.taker_gone = taker_gone, .ended = ended, .user = user};
    s_result r = change_job(s, id, me, REPLACE, "", over_taker, &over, &released);
    if (r == S_OK) over.links = released.now.links, r = change_job(s, id, me, TAKE, "", over_target, &over, jc);
    else if (jc) *jc = released;
    return r;
}
s_result store_withdraw(store *s, const char *id, actor me, const char *note, job_change *jc) { return change_job(s, id, me, WITHDRAW, note, NULL, NULL, jc); }
s_result store_release(store *s, const char *id, actor me, job_change *jc) { return change_job(s, id, me, RELEASE, "", NULL, NULL, jc); }
s_result store_end(store *s, const char *id, actor me, bool done, const char *note, job_change *jc) {
    return change_job(s, id, me, done ? FINISH : REFUSE, note, NULL, NULL, jc);
}

bool store_normalize_commit(const char *in, char out[65]) {
    if (!in || !out) return false;
    size_t n = 0;
    for (const char *p = in; *p; p++) {
        char c = *p;
        if (c >= 'A' && c <= 'F') c = (char)(c - 'A' + 'a');
        if (!((c >= '0' && c <= '9') || (c >= 'a' && c <= 'f'))) return false;
        if (n >= 64) return false;
        out[n++] = c;
    }
    if (n < 7) return false;
    out[n] = 0;
    return true;
}

bool store_valid_landed_event(const char *ev) {
    if (!ev || !starts(ev, "landed.")) return false;
    const char *c = ev + 7;
    size_t n = 0;
    for (; *c; c++) {
        if (!((*c >= '0' && *c <= '9') || (*c >= 'a' && *c <= 'f'))) return false;
        if (++n > 64) return false;
    }
    return n >= 7;
}

bool store_parse_landed_payload(const char *data, size_t length, const char *commit, char by_out[72], char when_out[24], char session_out[72]) {
    if (!data || !commit || length == 0 || length > MOST_FILE) return false;
    for (size_t i = 0; i < length; i++)
        if (data[i] == 0) return false;
    char *buf = copy(data, length);
    if (!buf) return false;
    char by[72], when[24], session[72], cval[72], end[8];
    uint64_t t = 0;
    bool good = keep(by, sizeof by, buf, "by") && address_ok(by, false)
                && keep(when, sizeof when, buf, "time") && read_time(when, &t)
                && keep(session, sizeof session, buf, "session") && session_ok(session)
                && keep(cval, sizeof cval, buf, "commit") && same(cval, commit)
                && keep(end, sizeof end, buf, "end") && same(end, "yes");
    p_free(buf);
    if (!good) return false;
    text expect = {0};
    add(&expect, "by: "), add(&expect, by), add(&expect, "\ntime: "), add(&expect, when);
    add(&expect, "\nsession: "), add(&expect, session), add(&expect, "\ncommit: "), add(&expect, commit);
    add(&expect, "\nend: yes\n");
    bool exact = !expect.failed && expect.length == length;
    for (size_t i = 0; exact && i < length; i++) exact = expect.data[i] == data[i];
    text_free(&expect);
    if (!exact) return false;
    if (by_out) copy_to(by_out, by);
    if (when_out) copy_to(when_out, when);
    if (session_out) copy_to(session_out, session);
    return true;
}

bool store_valid_landed_payload(const char *data, size_t length, const char *commit) {
    return store_parse_landed_payload(data, length, commit, NULL, NULL, NULL);
}

static const char *landed_objection(const message *m, const job *now, actor me) {
    const char *for_s = nz(m->for_session);
    const char *my_s = nz(me.session);
    const char *m_repo = nz(m->repository);
    bool wrong_repo = *m_repo && !same(m_repo, nz(me.repository));
    bool wrong_dest_session = *for_s && same(m->to, me.lane) && !same(for_s, my_s);
    bool taker = (now->state == TAKEN || now->state == DONE) && same(now->by, me.lane)
                 && (!*now->session || same(now->session, my_s)) && !wrong_repo;
    if (now->state == REFUSED) return "a refused job cannot be marked landed";
    if (taker) return NULL;
    if (!wrong_dest_session && (same(m->from, me.lane) || owns(me.lane, m))) return NULL;
    return "only the taker, sender, or owner can mark it landed";
}

static s_result settle_archived_landed(store *s, const char *id, const char *norm,
                                       s_result write_res, const char *write_why, s_result ar) {
    if (write_res != S_OK) {
        s->why = write_why;
        return write_res;
    }
    if (ar == S_DAMAGED) return say(s, S_DAMAGED, "an archived job cannot be read");
    const char *pwhy = NULL;
    s_result pr = archive_promote_landed(s->folder, id, norm, &pwhy);
    return pr == S_OK ? S_OK : say(s, S_DAMAGED, pwhy ? pwhy : "an archived landed mark cannot be preserved");
}

static p_result sync_live_event(const store *s, const char *id, const char *event) {
    text at = {0};
    path(s, &at, id, event);
    p_result r = at.failed ? P_FAILED : p_sync(at.data);
    text_free(&at);
    return r;
}

s_result store_landed(store *s, const char *id, const char *commit, actor me) {
    if (!address_ok(nz(me.lane), false)) return say(s, S_REFUSED, "say who you are: --as project/lane");
    if (!session_ok(me.session)) return say(s, S_REFUSED, "the session name is invalid or too long");
    char norm[65];
    if (!store_normalize_commit(commit, norm)) return say(s, S_REFUSED, "a commit must be 7 to 64 hexadecimal digits");
    message m = {0};
    s_result result = store_message(s, id, &m);
    if (result != S_OK) return result;
    if (!may_see(&m, me.lane)) {
        message_free(&m);
        return say(s, S_REFUSED, "there is no such message");
    }
    if (m.archived) result = say(s, S_REFUSED, "it was archived");
    else if (!is_job(&m)) result = say(s, S_REFUSED, "only a request or a handoff can be marked landed");
    bool arch_terminal = false;
    if (result == S_OK) {
        s_result ar = archive_has_terminal_job(s->folder, id, NULL);
        if (ar == S_OK) arch_terminal = true;
        else if (ar == S_DAMAGED) result = say(s, S_DAMAGED, "an archived job cannot be read");
    }
    job now = {0};
    if (result == S_OK) {
        result = store_job(s, &m, &now);
        if (result == S_OK && now.from_archive) arch_terminal = true;
    }
    if (result == S_OK) {
        const char *why = landed_objection(&m, &now, me);
        if (why) result = say(s, S_REFUSED, why);
    }
    if (result == S_OK && arch_terminal) {
        text ev = {0};
        add(&ev, "landed."), add(&ev, norm);
        char *existing = NULL;
        size_t elen = 0;
        s_result er = ev.failed ? say(s, S_DAMAGED, "out of memory") : event_of_len(s, id, ev.data, &existing, &elen);
        text_free(&ev);
        if (er == S_OK) {
            bool ok = store_valid_landed_payload(existing, elen, norm);
            p_free(existing);
            result = ok ? settle_archived_landed(s, id, norm, S_OK, NULL, S_OK)
                        : say(s, S_DAMAGED, "a landed mark is damaged");
        } else if (er == S_NOTHING) {
            p_free(existing);
            s_result al = archive_read_landed_one(s->folder, id, norm);
            result = al == S_OK ? S_OK
                   : al == S_DAMAGED ? say(s, S_DAMAGED, "an archived landed mark is damaged")
                   : say(s, S_REFUSED, "it was archived");
        } else {
            p_free(existing);
            result = er;
        }
        message_free(&m);
        return result;
    }
    if (result != S_OK) {
        message_free(&m);
        return result;
    }
    text event = {0}, out = {0};
    add(&event, "landed."), add(&event, norm);
    add(&out, "by: "), add(&out, me.lane), add(&out, "\ntime: "), add_time(&out, p_now());
    add(&out, "\nsession: "), add(&out, nz(me.session)), add(&out, "\ncommit: "), add(&out, norm), add(&out, "\nend: yes\n");
    if (event.failed || out.failed) {
        text_free(&event), text_free(&out), message_free(&m);
        return say(s, S_DAMAGED, "out of memory");
    }
    if (s->pause) s->pause(s->pause_user, "landed");
    bool published = false;
    result = make_ex(s, id, event.data, out.data, &published);
    if (published) {
        if (s->pause) s->pause(s->pause_user, "after-landed");
        const char *write_why = s->why;
        s_result live = live_post(s, id);
        s_result ar = live == S_OK ? archive_has_terminal_job(s->folder, id, NULL) : S_NOTHING;
        if (live == S_REFUSED || ar == S_OK || ar == S_DAMAGED) {
            result = settle_archived_landed(s, id, norm, result, write_why, ar);
        } else if (live != S_OK) {
            if (result == S_OK) result = live;
            else s->why = write_why;
        } else if (result != S_OK) {
            s->why = write_why;
        }
    } else if (result == S_NOTHING) {
        char *existing = NULL;
        size_t elen = 0;
        s_result er = event_of_len(s, id, event.data, &existing, &elen);
        if (er == S_OK) {
            bool ok = store_valid_landed_payload(existing, elen, norm);
            p_free(existing);
            if (!ok) {
                result = say(s, S_DAMAGED, "a landed mark is damaged");
            } else {
                p_result sy = sync_live_event(s, id, event.data);
                if (sy == P_MISSING) {
                    s_result al = archive_read_landed_one(s->folder, id, norm);
                    result = al == S_OK ? S_OK
                           : al == S_DAMAGED ? say(s, S_DAMAGED, "an archived landed mark is damaged")
                           : say(s, S_REFUSED, "it was archived");
                } else if (sy != P_OK) {
                    result = say(s, S_DAMAGED, "a landed mark cannot be flushed");
                } else {
                    s_result live = live_post(s, id);
                    s_result ar = live == S_OK ? archive_has_terminal_job(s->folder, id, NULL) : S_NOTHING;
                    if (live == S_REFUSED || ar == S_OK || ar == S_DAMAGED) {
                        result = settle_archived_landed(s, id, norm, S_OK, NULL, ar);
                    } else if (live != S_OK) {
                        result = live;
                    } else {
                        result = S_OK;
                    }
                }
            }
        } else if (er == S_NOTHING) {
            p_free(existing);
            s_result al = archive_read_landed_one(s->folder, id, norm);
            if (al == S_OK) result = S_OK;
            else if (al == S_DAMAGED) result = say(s, S_DAMAGED, "an archived landed mark is damaged");
            else {
                s_result live = live_post(s, id);
                result = live == S_REFUSED ? say(s, S_REFUSED, "it was archived")
                       : live == S_OK ? say(s, S_DAMAGED, "a landed mark vanished")
                       : live;
            }
        } else {
            p_free(existing);
            result = er;
        }
    }
    text_free(&event), text_free(&out), message_free(&m);
    return result;
}

typedef struct {
    char **items;
    size_t count, cap;
    bool failed;
} commit_vec;

static void commit_vec_free(commit_vec *v) {
    for (size_t i = 0; i < v->count; i++) p_free(v->items[i]);
    p_free(v->items);
    *v = (commit_vec){0};
}

static bool commit_vec_add(commit_vec *v, const char *commit) {
    size_t pos = v->count;
    if (v->count > 0) {
        int last_cmp = compare(v->items[v->count - 1], commit);
        if (last_cmp == 0) return true;
        if (last_cmp > 0) {
            size_t low = 0, high = v->count;
            while (low < high) {
                size_t mid = low + (high - low) / 2;
                int cmp = compare(v->items[mid], commit);
                if (cmp == 0) return true;
                if (cmp < 0) low = mid + 1;
                else high = mid;
            }
            pos = low;
        }
    }
    if (v->count == v->cap) {
        size_t next = v->cap ? v->cap * 2 : 8;
        char **grown = p_alloc(next * sizeof *grown);
        if (!grown) return v->failed = true, false;
        if (v->count) memcpy(grown, v->items, v->count * sizeof *grown);
        p_free(v->items);
        v->items = grown, v->cap = next;
    }
    char *dup = copy(commit, len(commit));
    if (!dup) return v->failed = true, false;
    for (size_t i = v->count; i > pos; i--) v->items[i] = v->items[i - 1];
    v->items[pos] = dup;
    v->count++;
    return true;
}

static bool collect_arch_commit(void *user, const char *commit) {
    return commit_vec_add((commit_vec *)user, commit);
}

static void format_commit_vec(const commit_vec *v, bool compact, text *out) {
    size_t show = (compact && v->count > 2) ? 2 : v->count;
    for (size_t i = 0; i < show; i++) {
        if (i) add(out, ",");
        add(out, v->items[i]);
    }
    if (compact && v->count > 2) {
        add(out, " (+"), add_number(out, (uint64_t)(v->count - 2), 0), add(out, " more)");
    }
}

static s_result landed_collect(store *s, const message *m, const job *now, bool compact, bool array, text *out) {
    if (!m || !is_job(m)) {
        if (array) add(out, "[]");
        return S_OK;
    }
    commit_vec v = {0};
    s_result res = S_OK;
    if (array && s->pause) s->pause(s->pause_user, "landed-array"); /* test pause: after the text path's read */
    bool read_arch = m->archived || (now && now->from_archive);
    if (read_arch) {
        const char *why = NULL;
        s_result ar = archive_each_landed(s->folder, m->id, collect_arch_commit, &v, &why);
        if (ar == S_DAMAGED) {
            commit_vec_free(&v);
            return say(s, S_DAMAGED, why ? why : "a landed mark is damaged");
        }
    }
    if (!v.failed) {
        text prefix = {0}, bare = {0};
        add(&prefix, m->id), add(&prefix, ".landed.");
        add(&bare, m->id), add(&bare, ".landed");
        if (prefix.failed || bare.failed) {
            text_free(&prefix), text_free(&bare), commit_vec_free(&v);
            return say(s, S_DAMAGED, "out of memory");
        }
        size_t plen = prefix.length;
        size_t low = 0, high = s->count;
        while (low < high) {
            size_t mid = low + (high - low) / 2;
            if (compare(s->names[mid], bare.data) < 0) low = mid + 1;
            else high = mid;
        }
        for (size_t i = low; i < s->count; i++) {
            if (same(s->names[i], bare.data)) {
                res = say(s, S_DAMAGED, "a landed mark is damaged");
                break;
            }
            if (!starts(s->names[i], prefix.data)) {
                if (compare(s->names[i], prefix.data) > 0) break;
                continue;
            }
            const char *ev = s->names[i] + len(m->id) + 1;
            if (!store_valid_landed_event(ev)) {
                res = say(s, S_DAMAGED, "a landed mark is damaged");
                break;
            }
            const char *c = s->names[i] + plen;
            char *data = NULL;
            size_t dlen = 0;
            s_result er = event_of_len(s, m->id, ev, &data, &dlen);
            if (er == S_OK) {
                bool ok = store_valid_landed_payload(data, dlen, c);
                p_free(data);
                if (!ok) {
                    res = say(s, S_DAMAGED, "a landed mark is damaged");
                    break;
                }
                if (!commit_vec_add(&v, c)) break;
            } else if (er == S_NOTHING) {
                p_free(data);
                if (read_arch) {
                    s_result al = archive_read_landed_one(s->folder, m->id, c);
                    if (al == S_OK) {
                        if (!commit_vec_add(&v, c)) break;
                    } else if (al == S_DAMAGED) {
                        res = say(s, S_DAMAGED, "an archived landed mark is damaged");
                        break;
                    }
                } else {
                    s_result lp = live_post(s, m->id);
                    if (lp == S_REFUSED) {
                        res = S_REFUSED;
                        break;
                    }
                    if (lp != S_OK) {
                        res = lp;
                        break;
                    }
                }
            } else {
                p_free(data);
                res = er;
                break;
            }
        }
        text_free(&prefix), text_free(&bare);
    }
#ifdef HELIO_TEST_HOOKS
    if (store_fail_landed_oom) v.failed = true;
#endif
    if (v.failed) res = say(s, S_DAMAGED, "out of memory");
    if (res == S_OK && array) {
        add(out, "[");
        for (size_t i = 0; i < v.count; i++) {
            if (i) add(out, ",");
            add(out, "\""), add(out, v.items[i]), add(out, "\"");
        }
        add(out, "]");
        if (out->failed) res = say(s, S_DAMAGED, "out of memory");
    } else if (res == S_OK && v.count > 0) {
        format_commit_vec(&v, compact, out);
        if (out->failed) res = say(s, S_DAMAGED, "out of memory");
    }
    commit_vec_free(&v);
    return res;
}

s_result store_landed_commits(store *s, const message *m, const job *now, bool compact, text *out) {
    return landed_collect(s, m, now, compact, false, out);
}

s_result store_landed_array(store *s, const message *m, const job *now, text *out) {
    return landed_collect(s, m, now, false, true, out);
}

typedef struct {
    char what[16];
    char lane[72];
    char session[72];
    char time_iso[24];
    char commit[65];
    uint64_t time_us;
    size_t note, note_length; /* in the notes of its step_vec */
} job_step;

typedef struct {
    job_step *items;
    size_t count, cap;
    text notes; /* one behind the other: a job can have 1000 steps, and few have a note */
    bool failed;
} step_vec;

static void step_vec_free(step_vec *v) {
    p_free(v->items), text_free(&v->notes);
    *v = (step_vec){0};
}

static bool step_vec_push(step_vec *v, const char *what, const char *lane, const char *session, const char *time_iso, const char *commit, const char *note) {
    if (v->count == v->cap) {
        size_t next = v->cap ? v->cap * 2 : 8;
        job_step *grown = p_alloc(next * sizeof *grown);
        if (!grown) return v->failed = true, false;
        if (v->count) memcpy(grown, v->items, v->count * sizeof *grown);
        p_free(v->items);
        v->items = grown, v->cap = next;
    }
    job_step *st = &v->items[v->count++];
    *st = (job_step){0};
    copy_to(st->what, nz(what));
    copy_to(st->lane, nz(lane));
    copy_to(st->session, nz(session));
    copy_to(st->time_iso, nz(time_iso));
    copy_to(st->commit, nz(commit));
    read_time(st->time_iso, &st->time_us);
    st->note = v->notes.length, st->note_length = len(note);
    add(&v->notes, note);
    if (v->notes.failed) v->failed = true;
    return !v->failed;
}

static bool collect_arch_step_cb(void *user, const char *what, const char *lane, const char *session, const char *time_iso, const char *note) {
    return step_vec_push((step_vec *)user, what, lane, session, time_iso, "", note);
}

static bool step_vec_has_commit(const step_vec *v, const char *commit) {
    for (size_t i = 0; i < v->count; i++)
        if (same(v->items[i].commit, commit)) return true;
    return false;
}

static bool collect_arch_landed_step_cb(void *user, const char *lane, const char *session, const char *time_iso, const char *commit) {
    step_vec *v = user;
    if (step_vec_has_commit(v, commit)) return true;
    return step_vec_push(v, "landed", lane, session, time_iso, commit, "");
}

static void sort_landed_steps(step_vec *v) {
    for (size_t i = 1; i < v->count; i++) {
        job_step cur = v->items[i];
        size_t j = i;
        while (j > 0) {
            const job_step *prev = &v->items[j - 1];
            bool after = prev->time_us > cur.time_us || (prev->time_us == cur.time_us && compare(prev->commit, cur.commit) > 0);
            if (!after) break;
            v->items[j] = v->items[j - 1];
            j--;
        }
        v->items[j] = cur;
    }
}

static void emit_step_json(json_list *arr, size_t n, const char *what, const char *lane, const char *session, const char *time_iso, const char *commit, const char *note, size_t note_length, text *step_actors) {
    json_key(arr, NULL);
    json_list o = json_object(arr->out);
    json_put_number(&o, "n", (uint64_t)n);
    json_put_text(&o, "what", nz(what));
    json_put_text(&o, "lane", nz(lane));
    json_put_text(&o, "session", nz(session));
    json_put_text(&o, "time", nz(time_iso));
    json_put_text(&o, "commit", nz(commit));
    json_put_bytes(&o, "note", note, note_length);
    json_object_end(&o);
    if (step_actors && *nz(session)) add(step_actors, nz(lane)), add(step_actors, "\t"), add(step_actors, session), add(step_actors, "\n");
}

s_result store_job_steps(store *s, const message *m, const job *now, text *out, text *step_actors) {
    if (!m || !is_job(m)) return S_OK;
    step_vec chain = {0}, landed = {0};
    s_result res = S_OK;
    bool read_arch = m->archived || (now && now->from_archive);
    if (read_arch) {
        res = archive_each_step(s, m, collect_arch_step_cb, &chain);
    } else {
        /* Replay only the exact links already validated in now (when provided), so steps never
           describes a newer revision than state/taker/unread_targets on the same row. */
        unsigned max_links = now ? now->links : MOST_LINKS;
        job cur = {.state = OPEN};
        for (; cur.links < max_links; cur.links++) {
            text name = {0};
            link_name(&name, cur.links);
            char *data = NULL;
            s_result r = name.failed ? say(s, S_DAMAGED, "out of memory") : event_of(s, m->id, name.data, &data);
            text_free(&name);
            if (r == S_NOTHING) {
                s_result live = live_post(s, m->id);
                if (live != S_OK) { res = live; break; }
                if (now) { res = say(s, S_DAMAGED, "a step of this job is missing"); break; }
                if (gap(s, m->id, cur.links)) { res = say(s, S_DAMAGED, "a step of this job is missing"); break; }
                break;
            }
            if (r != S_OK) { res = r; break; }
            char what[16], by[72], session[72], when[24], note[MOST_NOTE + 1];
            bool ok = store_apply_step_info(m, &cur, data, what, by, session, when, note);
            p_free(data);
            if (!ok) { res = say(s, S_DAMAGED, "a step of this job is damaged"); break; }
            if (!step_vec_push(&chain, what, by, session, when, "", note)) { res = say(s, S_DAMAGED, "out of memory"); break; }
        }
        if (res == S_OK && cur.links == MOST_LINKS) res = live_post(s, m->id);
    }
    if (res == S_OK && read_arch) {
        const char *why = NULL;
        s_result ar = archive_each_landed_info(s->folder, m->id, collect_arch_landed_step_cb, &landed, &why);
        if (ar != S_OK) res = say(s, ar, why ? why : "a landed mark is damaged");
    }
    if (res == S_OK) {
        text prefix = {0}, bare = {0};
        add(&prefix, m->id), add(&prefix, ".landed.");
        add(&bare, m->id), add(&bare, ".landed");
        if (prefix.failed || bare.failed) {
            res = say(s, S_DAMAGED, "out of memory");
        } else {
            size_t id_n = len(m->id);
            size_t lo = 0, hi = s->count;
            while (lo < hi) {
                size_t mid = lo + (hi - lo) / 2;
                if (compare(s->names[mid], bare.data) < 0) lo = mid + 1;
                else hi = mid;
            }
            for (size_t i = lo; i < s->count; i++) {
                const char *nm = s->names[i];
                if (same(nm, bare.data)) { res = say(s, S_DAMAGED, "a landed mark is damaged"); break; }
                if (!starts(nm, prefix.data)) break;
                const char *ev = nm + id_n + 1;
                if (!store_valid_landed_event(ev)) { res = say(s, S_DAMAGED, "a landed mark is damaged"); break; }
                char *data = NULL;
                size_t length = 0;
                s_result er = event_of_len(s, m->id, ev, &data, &length);
                if (er == S_NOTHING) {
                    p_free(data);
                    if (!read_arch) {
                        s_result live = live_post(s, m->id);
                        if (live == S_REFUSED) { res = S_REFUSED; break; }
                        if (live != S_OK) { res = live; break; }
                    }
                    continue;
                }
                if (er != S_OK) { p_free(data); res = er; break; }
                char by[72], when[24], session[72];
                bool ok = store_parse_landed_payload(data, length, ev + 7, by, when, session);
                p_free(data);
                if (!ok) { res = say(s, S_DAMAGED, "a landed mark is damaged"); break; }
                if (!collect_arch_landed_step_cb(&landed, by, session, when, ev + 7)) {
                    res = say(s, S_DAMAGED, "out of memory");
                    break;
                }
            }
        }
        text_free(&prefix), text_free(&bare);
    }
    if (res != S_OK || chain.failed || landed.failed) {
        step_vec_free(&chain), step_vec_free(&landed);
        return res != S_OK ? res : say(s, S_DAMAGED, "out of memory");
    }
    sort_landed_steps(&landed);
    /* Determine insertion slot (0..chain.count) for each landed mark:
       slot k means "after chain[k-1] and before chain[k]" (slot 0 = right after sent).
       Chain link order 0..chain.count-1 is never reordered, and landed marks never move past
       terminal (done/refused) links even under backwards clocks. */
    size_t *slots = landed.count ? p_alloc(landed.count * sizeof *slots) : NULL;
    if (landed.count && !slots) {
        step_vec_free(&chain), step_vec_free(&landed);
        return say(s, S_DAMAGED, "out of memory");
    }
    for (size_t li = 0; li < landed.count; li++) {
        uint64_t lt = landed.items[li].time_us;
        size_t pos = 0;
        for (size_t ci = 0; ci < chain.count; ci++) {
            bool term = same(chain.items[ci].what, "done") || same(chain.items[ci].what, "refused");
            if (!term && chain.items[ci].time_us <= lt) pos = ci + 1;
        }
        slots[li] = pos;
    }
    json_list arr = json_array(out);
    size_t seq = 0;
    emit_step_json(&arr, seq++, "sent", m->from, "", m->time, "", "", 0, step_actors);
    for (size_t li = 0; li < landed.count; li++) {
        if (slots[li] == 0) {
            const job_step *ls = &landed.items[li];
            emit_step_json(&arr, seq++, "landed", ls->lane, ls->session, ls->time_iso, ls->commit, "", 0, step_actors);
        }
    }
    for (size_t ci = 0; ci < chain.count; ci++) {
        const job_step *cs = &chain.items[ci];
        emit_step_json(&arr, seq++, cs->what, cs->lane, cs->session, cs->time_iso, "", chain.notes.data ? chain.notes.data + cs->note : "", cs->note_length, step_actors);
        for (size_t li = 0; li < landed.count; li++) {
            if (slots[li] == ci + 1) {
                const job_step *ls = &landed.items[li];
                emit_step_json(&arr, seq++, "landed", ls->lane, ls->session, ls->time_iso, ls->commit, "", 0, step_actors);
            }
        }
    }
    json_array_end(&arr);
    p_free(slots);
    step_vec_free(&chain), step_vec_free(&landed);
    if (out->failed || (step_actors && step_actors->failed)) return say(s, S_DAMAGED, "out of memory");
    return S_OK;
}

static s_result write_seen_ex(store *s, const char *id, actor me, bool alert, unsigned alert_links) {
    if (!address_ok(nz(me.lane), false)) return say(s, S_REFUSED, "say who you are: --as project/lane");
    if (alert) {
        size_t n = len(me.lane);
        if (n <= 6 || !same(me.lane + n - 6, "/owner")) return say(s, S_REFUSED, "only an owner lane can acknowledge an alert");
    } else if (!session_ok(me.session)) {
        return say(s, S_REFUSED, "the session name is invalid or too long");
    }
    text event = {0};
    seen_name_ex(&event, me, alert, alert_links);
    if (event.failed) return text_free(&event), say(s, S_DAMAGED, "out of memory");
    if (s->pause) s->pause(s->pause_user, "seen");
    bool published = false;
    s_result result = make_ex(s, id, event.data, SEEN, &published);
    if (published) {
        if (s->pause) s->pause(s->pause_user, "after-seen");
        const char *write_why = s->why;
        s_result live = live_post(s, id);
        if (live == S_REFUSED) {
            s_result rm = remove_event(s, id, event.data);
            if (result == S_OK) result = rm == S_OK ? say(s, S_REFUSED, "it was archived") : rm;
            else if (rm == S_OK) s->why = write_why;
        } else if (live != S_OK) {
            result = live;
        } else if (result != S_OK) {
            s->why = write_why;
        }
    } else if (result == S_NOTHING) {
        char *existing = NULL;
        size_t elen = 0;
        s_result er = event_of_len(s, id, event.data, &existing, &elen);
        if (er == S_OK) {
            bool ok = valid_seen_payload(existing, elen);
            p_free(existing);
            result = ok ? live_post(s, id) : say(s, S_DAMAGED, "a seen mark is damaged");
        } else if (er == S_NOTHING) {
            p_free(existing);
            result = live_post(s, id);
        } else {
            p_free(existing);
            result = er;
        }
    }
    text_free(&event);
    return result;
}

s_result store_seen(store *s, const char *id, actor me) { return write_seen_ex(s, id, me, false, 0); }

s_result store_message_seen(store *s, const message *m, actor me, bool *seen_out) {
    s_result r = store_was_seen(s, m->id, me, false, 0, seen_out);
    if (r != S_OK || *seen_out || s->no_archive) return r; /* the live mark is absent: the archive may hold it (moved meanwhile, or recovered) */
    text event = {0};
    seen_name_ex(&event, me, false, 0);
    if (event.failed) return text_free(&event), say(s, S_DAMAGED, "out of memory");
    r = archive_was_seen(s, m->id, event.data, seen_out);
    text_free(&event);
    return r;
}

s_result store_lane_any_seen(store *s, const message *m, const char *lane, bool *seen_out) {
    if (seen_out) *seen_out = false;
    if (!address_ok(nz(lane), false)) return say(s, S_DAMAGED, "invalid seen actor");
    bool seen = false;
    s_result r = store_message_seen(s, m, (actor){.lane = lane, .session = ""}, &seen);
    if (r != S_OK || seen) {
        if (seen_out) *seen_out = seen;
        return r;
    }
    text pfx = {0};
    add(&pfx, m->id), add(&pfx, ".seen.");
    for (const char *p = lane; *p; p++) add_bytes(&pfx, *p == '/' ? "+" : p, 1);
    add(&pfx, "+");
    if (pfx.failed) return text_free(&pfx), say(s, S_DAMAGED, "out of memory");
    size_t lo = 0, hi = s->count;
    while (lo < hi) {
        size_t mid = lo + (hi - lo) / 2;
        if (compare(s->names[mid], pfx.data) < 0) lo = mid + 1;
        else hi = mid;
    }
    size_t id_len = len(m->id);
    for (size_t i = lo; i < s->count && starts(s->names[i], pfx.data); i++) {
        const char *ev = s->names[i] + id_len + 1;
        if (!store_valid_seen_event(ev)) continue;
        char *data = NULL;
        size_t length = 0;
        s_result er = event_of_len(s, m->id, ev, &data, &length);
        if (er == S_NOTHING) { p_free(data); continue; }
        if (er != S_OK) { p_free(data); text_free(&pfx); return er; }
        bool ok = valid_seen_payload(data, length);
        p_free(data);
        if (!ok) { text_free(&pfx); return say(s, S_DAMAGED, "a seen mark is damaged"); }
        text_free(&pfx);
        if (seen_out) *seen_out = true;
        return S_OK;
    }
    text_free(&pfx);
    if (s->no_archive) return S_OK;
    return archive_lane_any_seen(s, m->id, lane, seen_out);
}

static bool collect_seen_mark_cb(void *user, const char *event) {
    return commit_vec_add((commit_vec *)user, event);
}

s_result store_seen_marks(store *s, const char *id, text *marks) {
    if (!store_id_ok(nz(id))) return say(s, S_DAMAGED, "that is not a message id");
    commit_vec v = {0};
    text pfx = {0}, bare = {0};
    add(&pfx, id), add(&pfx, ".seen.");
    add(&bare, id), add(&bare, ".seen");
    if (pfx.failed || bare.failed) {
        text_free(&pfx), text_free(&bare);
        return say(s, S_DAMAGED, "out of memory");
    }
    s_result res = S_OK;
    size_t id_n = len(id);
    size_t lo = 0, hi = s->count;
    while (lo < hi) {
        size_t mid = lo + (hi - lo) / 2;
        if (compare(s->names[mid], bare.data) < 0) lo = mid + 1;
        else hi = mid;
    }
    for (size_t i = lo; i < s->count; i++) {
        const char *nm = s->names[i];
        if (same(nm, bare.data)) { res = say(s, S_DAMAGED, "a seen mark is damaged"); break; }
        if (!starts(nm, pfx.data)) break;
        const char *ev = nm + id_n + 1;
        if (!store_valid_seen_event(ev)) { res = say(s, S_DAMAGED, "a seen mark is damaged"); break; }
        bool is_alert = false;
        for (const char *p = ev; *p; p++)
            if (*p == '~') { is_alert = true; break; }
        if (is_alert) continue;
        char *data = NULL;
        size_t length = 0;
        s_result er = event_of_len(s, id, ev, &data, &length);
        if (er == S_NOTHING) { p_free(data); continue; }
        if (er != S_OK) { p_free(data); res = er; break; }
        bool ok = valid_seen_payload(data, length);
        p_free(data);
        if (!ok) { res = say(s, S_DAMAGED, "a seen mark is damaged"); break; }
        if (!commit_vec_add(&v, ev)) { res = say(s, S_DAMAGED, "out of memory"); break; }
    }
    text_free(&pfx), text_free(&bare);
    if (res == S_OK) {
        const char *why = NULL;
        s_result ar = archive_may_hold(s, id, "post") ? archive_each_seen_mark(s->folder, id, collect_seen_mark_cb, &v, &why) : S_OK;
        if (ar != S_OK) res = say(s, ar, why ? why : "a seen mark is damaged");
    }
    if (res == S_OK && !v.failed) {
        for (size_t i = 0; i < v.count; i++) add(marks, v.items[i]), add(marks, "\n");
        if (marks->failed) res = say(s, S_DAMAGED, "out of memory");
    } else if (res == S_OK && v.failed) {
        res = say(s, S_DAMAGED, "out of memory");
    }
    commit_vec_free(&v);
    return res;
}

s_result store_seen_archived(store *s, const char *id, actor me) {
    if (!address_ok(nz(me.lane), false)) return say(s, S_REFUSED, "say who you are: --as project/lane");
    if (!session_ok(me.session)) return say(s, S_REFUSED, "the session name is invalid or too long");
    text event = {0};
    seen_name_ex(&event, me, false, 0);
    if (event.failed) return text_free(&event), say(s, S_DAMAGED, "out of memory");
    bool created = false;
    s_result result = archive_write_seen(s, id, event.data, &created);
    if (result == S_OK && created) {
        text fdir = {0}, key = {0}, h = {0}, fp = {0}, fb = {0}, fu = {0};
        add(&fdir, s->folder), add(&fdir, "/feed");
        uint64_t when = p_now(), tk = p_tick();
        add(&key, id), add(&key, "\n"), add(&key, event.data);
        if (!key.failed) add_sha256_hex(&h, key.data, key.length);
        add(&fp, fdir.data ? fdir.data : ""), add(&fp, "/"), add(&fp, id), add(&fp, ".aseen.");
        if (!h.failed && h.length >= 16) add_bytes(&fp, h.data, 16);
        else fp.failed = true;
        add(&fb, "id: "), add(&fb, id), add(&fb, "\nevent: "), add(&fb, event.data);
        add(&fb, "\ntime: "), add_number(&fb, when, 0), add(&fb, "\nend: yes\n");
        add_number(&fu, tk, 0);
        p_result fr = (fdir.failed || key.failed || h.failed || fp.failed || fb.failed || fu.failed || p_folder(fdir.data) != P_OK)
                          ? P_FAILED
                          : p_write(fp.data, fb.data, fb.length, false, fu.data);
        text_free(&fdir), text_free(&key), text_free(&h), text_free(&fp), text_free(&fb), text_free(&fu);
        if (fr != P_OK && fr != P_EXISTS)
            result = say(s, S_DAMAGED, "the feed history cannot be written");
    }
    text_free(&event);
    return result;
}

s_result store_seen_alert(store *s, const char *id, const char *owner_lane, unsigned alert_links) {
    return write_seen_ex(s, id, (actor){.lane = owner_lane, .session = ""}, true, alert_links);
}

s_result store_check(store *s, text *report) {
    s_result all = S_OK;
    for (size_t i = 0; i < s->count; i++) {
        const char *name = s->names[i], *dot = name;
        while (*dot && *dot != '.') dot++;
        char *id = copy(name, (size_t)(dot - name));
        const char *why = NULL;
        message m = {0};
        job now;
        if (!id) return say(s, S_DAMAGED, "out of memory");
        if (same(id, "key")) {}
        else {
            s_result mr = store_message_live(s, id, &m);
            if (mr == S_REFUSED && same(s->why, "there is no such message")) {
                if (!same(dot, ".post")) {
                    char *probe = NULL;
                    size_t plen = 0;
                    text evp = {0};
                    if (*dot) path(s, &evp, id, dot + 1);
                    p_result pr = !*dot || evp.failed ? P_FAILED : p_read(evp.data, MOST_FILE, &probe, &plen);
                    text_free(&evp);
                    if (pr == P_OK) {
                        if (!archive_is_clean_remnant(s->folder, id, dot + 1, probe, plen)) why = "there is no such message";
                        p_free(probe);
                    } else if (pr != P_MISSING) {
                        why = "an event cannot be read";
                    }
                }
            } else if (mr != S_OK) {
                why = s->why;
            } else if (same(dot, ".post") && is_job(&m)) {
                s_result jr = store_job(s, &m, &now);
                if (jr != S_OK && jr != S_REFUSED) why = s->why;
            } else if (starts(dot, ".seen.")) {
                if (s->pause) s->pause(s->pause_user, "check-seen");
                if (!store_valid_seen_event(dot + 1)) {
                    why = "a seen mark is damaged";
                } else {
                    char *data = NULL;
                    size_t dlen = 0;
                    s_result er = event_of_len(s, id, dot + 1, &data, &dlen);
                    if (er == S_NOTHING) {
                        s_result lp = live_post(s, id);
                        if (lp == S_OK) why = "a seen mark is damaged";
                        else if (lp != S_REFUSED) why = s->why;
                    } else if (er != S_OK || !valid_seen_payload(data, dlen)) {
                        why = "a seen mark is damaged";
                    }
                    p_free(data);
                }
            } else if (same(dot, ".landed") || starts(dot, ".landed.")) {
                if (!is_job(&m) || !store_valid_landed_event(dot + 1)) {
                    why = "a landed mark is damaged";
                } else {
                    char *data = NULL;
                    size_t dlen = 0;
                    s_result er = event_of_len(s, id, dot + 1, &data, &dlen);
                    if (er == S_NOTHING) {
                        s_result lp = live_post(s, id);
                        if (lp == S_OK) why = "a landed mark is damaged";
                        else if (lp != S_REFUSED) why = s->why;
                    } else if (er != S_OK || !store_valid_landed_payload(data, dlen, dot + 8)) {
                        why = "a landed mark is damaged";
                    }
                    p_free(data);
                }
            }
        }
        if (why) {
            text line = {0};
            clean(&line, name, true);
            add(report, line.data ? line.data : "?"), add(report, ": "), add(report, why), add(report, "\n");
            text_free(&line);
            all = say(s, S_DAMAGED, "the store has damage");
        }
        message_free(&m);
        p_free(id);
    }
    if (archive_check(s, report) != S_OK) all = say(s, S_DAMAGED, "the store has damage");
    return report->failed ? say(s, S_DAMAGED, "out of memory") : all;
}
