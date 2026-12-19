#include "given.h"

static const char FOLDER[] = "given", END[] = "end: yes\n";

static s_result bad(store *s, const char *why) {
    s->why = why;
    return S_DAMAGED;
}

unsigned given_opening(const job *now) {
    if (!now) return 0;
    return now->state == OPEN || !now->links ? now->links : (now->links - 1) & ~1u;
}

bool given_was_open(const job *now, uint64_t opening) { return !(opening & 1) && opening <= given_opening(now); }

bool given_has(const given_set *set, const char *id, unsigned opening) {
    for (size_t i = 0; i < set->count; i++)
        if (set->items[i].opening == opening && same(set->items[i].id, id)) return true;
    return false;
}

bool given_add(given_set *set, const char *id, unsigned opening) {
    if (set->count == set->capacity) {
        size_t capacity = set->capacity ? set->capacity * 2 : 64;
        given_item *next = p_alloc(capacity * sizeof *next);
        if (!next) return false;
        if (set->count) memcpy(next, set->items, set->count * sizeof *next);
        p_free(set->items);
        set->items = next, set->capacity = capacity;
    }
    char *kept = copy(id, len(id));
    if (!kept) return false;
    set->items[set->count++] = (given_item){kept, opening};
    return true;
}

void given_free(given_set *set) {
    for (size_t i = 0; i < set->count; i++) p_free(set->items[i].id);
    p_free(set->items);
    *set = (given_set){0};
}

/* "<project>+<lane>+<32 hex>.": what the names of a reader's records begin with. */
static bool reader_name(text *out, actor me) {
    text event = {0};
    bool ok = store_seen_event_name(&event, me) && event.length > 5;
    if (ok) add(out, event.data + 5), add(out, ".");
    text_free(&event);
    return ok && !out->failed;
}

static bool digits(const char *at, size_t n, uint64_t *out) {
    if (!n || n > 19) return false;
    uint64_t v = 0;
    for (size_t i = 0; i < n; i++) {
        if (at[i] < '0' || at[i] > '9') return false;
        v = v * 10 + (uint64_t)(at[i] - '0');
    }
    *out = v;
    return true;
}

/* The time in a record's name, after its reader: "<microseconds>-<tick>". */
static bool name_time(const char *stamp, uint64_t *when) {
    size_t n = 0;
    while (stamp[n] && stamp[n] != '-') n++;
    if (!stamp[n] || !digits(stamp, n, when)) return false;
    size_t m = len(stamp + n + 1);
    if (!m || m > 20) return false;
    for (const char *p = stamp + n + 1; *p; p++)
        if (*p < '0' || *p > '9') return false;
    return true;
}

/* Where the stamp of a whole record name begins, or NULL for a name no reader has. */
static const char *stamp_of(const char *name) {
    size_t dot = 0;
    while (name[dot] && name[dot] != '.') dot++;
    if (!name[dot]) return NULL;
    text event = {0};
    add(&event, "seen."), add_bytes(&event, name, dot);
    size_t plus = 0;
    for (size_t i = 0; i < dot; i++) plus += name[i] == '+';
    bool ok = !event.failed && plus == 2 && store_valid_seen_event(event.data);
    text_free(&event);
    return ok ? name + dot + 1 : NULL;
}

static bool expired(uint64_t when, uint64_t now) { return now > when && now - when > GIVEN_AGE_US; }

static bool is_part(const char *name) { /* being written, or left by a writer that died */
    size_t n = len(name);
    return n > 5 && same(name + n - 5, ".part");
}

typedef struct {
    char **names;
    size_t count, capacity;
    const char *prefix; /* only these names, or every name */
    bool failed;
} name_list;

static bool gather(void *user, const char *name) {
    name_list *l = user;
    if (is_part(name) || (l->prefix && !starts(name, l->prefix))) return true;
    if (l->count == l->capacity) {
        size_t capacity = l->capacity ? l->capacity * 2 : 32;
        char **names = p_alloc(capacity * sizeof *names);
        if (!names) return !(l->failed = true);
        if (l->count) memcpy(names, l->names, l->count * sizeof *names);
        p_free(l->names);
        l->names = names, l->capacity = capacity;
    }
    if (!(l->names[l->count] = copy(name, len(name)))) return !(l->failed = true);
    l->count++;
    return true;
}

static void names_free(name_list *l) {
    for (size_t i = 0; i < l->count; i++) p_free(l->names[i]);
    p_free(l->names);
}

/* Reads one record into set (or only checks it, when set is NULL), all of it or nothing. P_FAILED for anything but a
   whole record of ids and openings, GIVEN_MOST at most. */
static p_result read_record(p_dir *dir, const char *name, given_set *set) {
    char *data = NULL;
    size_t length = 0;
    p_result r = p_dir_read(dir, name, MOST_FILE, &data, &length);
    if (r != P_OK) return r == P_TOO_LARGE ? P_FAILED : r;
    size_t end = sizeof END - 1, at = 0, had = set ? set->count : 0, lines = 0;
    bool ok = length > end && same(data + length - end, END) && len(data) == length;
    while (ok && at < length - end) {
        size_t n = at, mark = 0;
        while (data[n] != '\n') {
            if (data[n] == '@' && !mark) mark = n;
            n++;
        }
        uint64_t opening = 0;
        ok = n <= length - end && mark > at && digits(data + mark + 1, n - mark - 1, &opening) && opening <= MOST_LINKS && ++lines <= GIVEN_MOST;
        if (!ok) break;
        data[mark] = 0;
        if (!store_id_ok(data + at)) ok = false;
        else if (set && !given_add(set, data + at, (unsigned)opening)) ok = false;
        at = n + 1;
    }
    p_free(data);
    while (!ok && set && set->count > had) p_free(set->items[--set->count].id);
    return ok ? P_OK : P_FAILED;
}

s_result given_load(store *s, actor me, uint64_t now, given_set *out) {
    *out = (given_set){0};
    text prefix = {0};
    if (!reader_name(&prefix, me)) return text_free(&prefix), bad(s, "out of memory");
    p_dir *dir = NULL;
    p_result r = p_dir_open(s->folder, FOLDER, &dir);
    if (r == P_MISSING) return text_free(&prefix), S_OK;
    name_list l = {.prefix = prefix.data};
    if (r == P_OK) r = p_dir_list(dir, gather, &l);
    if (r == P_OK && l.failed) r = P_FAILED;
    for (size_t i = 0; i < l.count; i++) {
        uint64_t when;
        p_result one = P_FAILED;
        if (name_time(l.names[i] + prefix.length, &when)) one = expired(when, now) ? P_OK : read_record(dir, l.names[i], out);
        if (one != P_OK && one != P_MISSING) r = one; /* a missing one was removed by a peer since it was listed */
    }
    p_dir_close(dir), names_free(&l), text_free(&prefix);
    if (r == P_OK) return S_OK;
    return bad(s, p_oom() ? "out of memory" : "a record of given messages is damaged");
}

/* The held folder given/, made when it is not there. */
static p_result hold(const char *folder, p_dir **out) {
    p_result r = p_dir_open(folder, FOLDER, out);
    if (r != P_MISSING) return r;
    p_dir *root = NULL;
    r = p_dir_open(folder, "", &root);
    if (r == P_OK) r = p_dir_folder(root, FOLDER);
    p_dir_close(root);
    return r == P_OK || r == P_EXISTS ? p_dir_open(folder, FOLDER, out) : r;
}

s_result given_write(store *s, actor me, uint64_t now, const given_set *fresh, bool *left) {
    *left = false;
    if (!fresh->count) return S_OK;
    text prefix = {0}, body = {0};
    bool named = reader_name(&prefix, me);
    for (size_t i = 0; i < fresh->count; i++)
        add(&body, fresh->items[i].id), add(&body, "@"), add_number(&body, fresh->items[i].opening, 0), add(&body, "\n");
    add(&body, END);
    p_dir *dir = NULL;
    p_result r = !named || body.failed || body.length > MOST_FILE ? P_FAILED : hold(s->folder, &dir);
    for (int attempt = 0; r == P_OK; attempt++) {
        text name = {0}, unique = {0};
        add_number(&unique, p_tick(), 0);
        add(&name, prefix.data), add_number(&name, now, 0), add(&name, "-"), add(&name, unique.data ? unique.data : "");
        r = name.failed || unique.failed ? P_FAILED : p_dir_write(dir, name.data, body.data, body.length, false, unique.data);
        if (r == P_UNFLUSHED) p_dir_remove(dir, name.data); /* it may not last, so it does not count */
        text_free(&name), text_free(&unique);
        if (r != P_EXISTS) break;
        r = attempt < 8 ? P_OK : P_FAILED;
    }
    if (r == P_OK) { /* records that no longer count; the next write tries again for one that stays */
        name_list l = {0};
        *left = p_dir_list(dir, gather, &l) != P_OK || l.failed;
        for (size_t i = 0; i < l.count; i++) {
            const char *stamp = stamp_of(l.names[i]);
            uint64_t when;
            if (!stamp || !name_time(stamp, &when) || !expired(when, now)) continue;
            p_result gone = p_dir_remove(dir, l.names[i]);
            if (gone != P_OK && gone != P_MISSING) *left = true;
        }
        names_free(&l);
    }
    p_dir_close(dir), text_free(&prefix), text_free(&body);
    return r == P_OK ? S_OK : bad(s, "what was given cannot be recorded");
}

s_result given_check(store *s, text *report) {
    p_dir *dir = NULL;
    p_result r = p_dir_open(s->folder, FOLDER, &dir);
    if (r == P_MISSING) return S_OK;
    name_list l = {0};
    if (r == P_OK) r = p_dir_list(dir, gather, &l);
    s_result all = S_OK;
    if (r != P_OK || l.failed) add(report, "given: the folder cannot be read\n"), all = S_DAMAGED;
    for (size_t i = 0; i < l.count; i++) {
        const char *stamp = stamp_of(l.names[i]);
        uint64_t when;
        p_result one = stamp && name_time(stamp, &when) ? read_record(dir, l.names[i], NULL) : P_FAILED;
        if (one == P_OK || one == P_MISSING) continue;
        add(report, "given/"), clean(report, l.names[i], true), add(report, ": a record of given messages is damaged\n");
        all = S_DAMAGED;
    }
    p_dir_close(dir), names_free(&l);
    return all == S_OK ? S_OK : bad(s, "the store has damage");
}
