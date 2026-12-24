#include "feed.h"
#include "archive.h"
#include "json.h"
#include "plat.h"
#include "watch.h"

enum { FEED_OVERLAP_US = 120000000ull };

static const char *nz(const char *s) { return s ? s : ""; }

static bool bytes_eq(const char *a, const char *b, size_t n) {
    for (size_t i = 0; i < n; i++)
        if (a[i] != b[i]) return false;
    return true;
}

static bool parse_u64_prefix(const char *s, uint64_t *out, const char **end_out) {
    if (!s || *s < '0' || *s > '9') return false;
    uint64_t v = 0;
    const char *p = s;
    while (*p >= '0' && *p <= '9') {
        uint64_t d = (uint64_t)(*p - '0');
        if (v > (UINT64_MAX - d) / 10ull) return false;
        v = v * 10ull + d;
        p++;
    }
    *out = v;
    if (end_out) *end_out = p;
    return true;
}

static bool parse_id_us(const char *id, uint64_t *out) {
    const char *end = NULL;
    return parse_u64_prefix(id, out, &end) && end && *end == '-';
}

static bool kv_field_text(const char *data, const char *key, text *out) {
    size_t kn = len(key);
    const char *p = data;
    while (*p) {
        const char *nl = p;
        while (*nl && *nl != '\n') nl++;
        size_t ln = (size_t)(nl - p);
        if (ln >= kn + 2 && bytes_eq(p, key, kn) && p[kn] == ':' && p[kn + 1] == ' ') {
            add_bytes(out, p + kn + 2, ln - (kn + 2));
            return !out->failed;
        }
        p = *nl ? nl + 1 : nl;
    }
    return false;
}

static void add_due_iso(text *out, uint64_t us) {
    text t = {0};
    add_time(&t, us);
    if (t.failed || t.length < 2) out->failed = true;
    else add_bytes(out, t.data, t.length - 1), add(out, "."), add_number(out, us % 1000000ull, 6), add(out, "Z");
    text_free(&t);
}

typedef struct {
    char *name;
    uint64_t mtime_us;
} dir_entry;

typedef struct {
    dir_entry *items;
    size_t count, cap;
    bool failed;
} dir_entries;

static void dir_entries_free(dir_entries *d) {
    for (size_t i = 0; i < d->count; i++) p_free(d->items[i].name);
    p_free(d->items);
    *d = (dir_entries){0};
}

static bool dir_entries_cb(void *user, const char *name, uint64_t mtime_us) {
    dir_entries *d = user;
    if (d->count == d->cap) {
        size_t next = d->cap ? d->cap * 2 : 32;
        dir_entry *grown = p_alloc(next * sizeof *grown);
        if (!grown) return d->failed = true, false;
        if (d->count) memcpy(grown, d->items, d->count * sizeof *grown);
        p_free(d->items);
        d->items = grown, d->cap = next;
    }
    char *dup = copy(name, len(name));
    if (!dup) return d->failed = true, false;
    d->items[d->count++] = (dir_entry){.name = dup, .mtime_us = mtime_us};
    return true;
}

typedef struct {
    char lane[72];
    char session[72];
    char repository[40];
    uint64_t prev_us;
    uint64_t resumed_us;
    uint64_t silent_us;
} feed_gap;

typedef struct {
    uint64_t time_us;
    char *identity;
    char *kind;
    char *payload_json;
    uint8_t priority; /* 2 = live / feed, 1 = archive */
} feed_change;

typedef struct {
    char project[36];
    uint64_t us;
    bool failed;
} feed_thresh;

typedef struct {
    char lane[72];
    char session[72];
} feed_named_key;

typedef struct {
    char *id;
    bool is_taken;
    char state[16];
    uint64_t when_us;
    unsigned links;
} feed_job_marker;

typedef struct {
    const char *folder;
    const place *here;
    uint64_t cursor;
    uint64_t clock_now;
    const dir_entry *msgs;
    size_t msg_count;
    p_dir *msg_d;
    const dir_entry *feeds;
    size_t feed_count;
    p_dir *feed_d;
    dir_entries feed_de;
    bool feed_unseeded;
    feed_change *items;
    size_t count, cap;
    feed_gap *gaps;
    size_t gap_count, gap_cap;
    char **loaded_lanes;
    size_t loaded_lane_count, loaded_lane_cap;
    feed_named_key *loaded_named;
    size_t loaded_named_count, loaded_named_cap;
    feed_thresh *thresholds;
    size_t thresh_count, thresh_cap;
    session_info *sessions;
    size_t session_count, session_cap;
    bool damaged;
    bool oom;
    const char *why;
} feed_ctx;

static void feed_note_damage(feed_ctx *c, const char *why) {
    c->damaged = true;
    if (!c->why && why) c->why = why;
    if (p_oom()) c->oom = true;
}

static void feed_ctx_free(feed_ctx *c) {
    for (size_t i = 0; i < c->count; i++) {
        p_free(c->items[i].identity);
        p_free(c->items[i].kind);
        p_free(c->items[i].payload_json);
    }
    for (size_t i = 0; i < c->loaded_lane_count; i++) p_free(c->loaded_lanes[i]);
    p_free(c->loaded_lanes);
    p_free(c->loaded_named);
    p_free(c->thresholds);
    p_free(c->gaps);
    p_free(c->items);
    p_free(c->sessions);
    dir_entries_free(&c->feed_de);
    c->feeds = NULL, c->feed_count = 0;
    if (c->msg_d) p_dir_close(c->msg_d), c->msg_d = NULL;
    if (c->feed_d) p_dir_close(c->feed_d), c->feed_d = NULL;
}

static bool ends_with(const char *s, const char *suf) {
    size_t sn = len(s), fn = len(suf);
    return sn >= fn && same(s + sn - fn, suf);
}

static bool feed_add(feed_ctx *c, uint64_t time_us, const char *identity, const char *kind, const char *payload_json, uint8_t priority) {
    if (c->count == c->cap) {
        size_t next = c->cap ? c->cap * 2 : 32;
        feed_change *grown = p_alloc(next * sizeof *grown);
        if (!grown) { c->oom = true, c->damaged = true; return false; }
        if (c->count) memcpy(grown, c->items, c->count * sizeof *grown);
        p_free(c->items);
        c->items = grown, c->cap = next;
    }
    char *id_dup = copy(identity, len(identity));
    char *k_dup = copy(kind, len(kind));
    char *p_dup = copy(payload_json, len(payload_json));
    if (!id_dup || !k_dup || !p_dup) {
        p_free(id_dup), p_free(k_dup), p_free(p_dup);
        c->oom = true, c->damaged = true;
        return false;
    }
    c->items[c->count++] = (feed_change){.time_us = time_us, .identity = id_dup, .kind = k_dup, .payload_json = p_dup, .priority = priority};
    return true;
}

static void feed_add_gap(feed_ctx *c, const feed_gap *g) {
    if (c->gap_count == c->gap_cap) {
        size_t next = c->gap_cap ? c->gap_cap * 2 : 16;
        feed_gap *grown = p_alloc(next * sizeof *grown);
        if (!grown) { c->oom = true, c->damaged = true; return; }
        if (c->gap_count) memcpy(grown, c->gaps, c->gap_count * sizeof *grown);
        p_free(c->gaps);
        c->gaps = grown, c->gap_cap = next;
    }
    c->gaps[c->gap_count++] = *g;
}

static bool find_entry(const dir_entry *arr, size_t count, const char *name, uint64_t *mtime_out) {
    size_t lo = 0, hi = count;
    while (lo < hi) {
        size_t mid = lo + (hi - lo) / 2;
        int cmp = compare(arr[mid].name, name);
        if (cmp == 0) {
            if (mtime_out) *mtime_out = arr[mid].mtime_us;
            return true;
        }
        if (cmp < 0) lo = mid + 1;
        else hi = mid;
    }
    return false;
}

static bool has_msg_name(const feed_ctx *c, const char *name) {
    return find_entry(c->msgs, c->msg_count, name, NULL);
}

static bool find_msg_entry(const feed_ctx *c, const char *name, uint64_t *mtime_out) {
    return find_entry(c->msgs, c->msg_count, name, mtime_out);
}

static bool find_feed_entry(const feed_ctx *c, const char *name, uint64_t *mtime_out) {
    return find_entry(c->feeds, c->feed_count, name, mtime_out);
}

static void sort_dir_entries(dir_entry *items, size_t count) {
    if (count < 2) return;
    for (size_t start = count / 2; start > 0; start--) {
        size_t root = start - 1;
        for (;;) {
            size_t child = root * 2 + 1;
            if (child >= count) break;
            if (child + 1 < count && compare(items[child].name, items[child + 1].name) < 0) child++;
            if (compare(items[root].name, items[child].name) >= 0) break;
            dir_entry tmp = items[root]; items[root] = items[child]; items[child] = tmp;
            root = child;
        }
    }
    for (size_t end = count - 1; end > 0; end--) {
        dir_entry tmp = items[0]; items[0] = items[end]; items[end] = tmp;
        size_t root = 0;
        for (;;) {
            size_t child = root * 2 + 1;
            if (child >= end) break;
            if (child + 1 < end && compare(items[child].name, items[child + 1].name) < 0) child++;
            if (compare(items[root].name, items[child].name) >= 0) break;
            dir_entry t2 = items[root]; items[root] = items[child]; items[child] = t2;
            root = child;
        }
    }
}

static bool load_session_cb(void *user, const session_info *info) {
    feed_ctx *c = user;
    if (c->session_count == c->session_cap) {
        size_t next = c->session_cap ? c->session_cap * 2 : 16;
        session_info *grown = p_alloc(next * sizeof *grown);
        if (!grown) return c->oom = true, c->damaged = true, false;
        if (c->session_count) memcpy(grown, c->sessions, c->session_count * sizeof *grown);
        p_free(c->sessions);
        c->sessions = grown, c->session_cap = next;
    }
    c->sessions[c->session_count++] = *info;
    return true;
}

static void ensure_lane_sessions(feed_ctx *c, const char *lane) {
    if (!lane || !*lane) return;
    for (size_t i = 0; i < c->loaded_lane_count; i++)
        if (same(c->loaded_lanes[i], lane)) return;
    if (c->loaded_lane_count == c->loaded_lane_cap) {
        size_t next = c->loaded_lane_cap ? c->loaded_lane_cap * 2 : 8;
        char **grown = p_alloc(next * sizeof *grown);
        if (!grown) { c->oom = true, c->damaged = true; return; }
        if (c->loaded_lane_count) memcpy(grown, c->loaded_lanes, c->loaded_lane_count * sizeof *grown);
        p_free(c->loaded_lanes);
        c->loaded_lanes = grown, c->loaded_lane_cap = next;
    }
    char *dup = copy(lane, len(lane));
    if (!dup) { c->oom = true, c->damaged = true; return; }
    c->loaded_lanes[c->loaded_lane_count++] = dup;
    store s = {.folder = c->folder};
    p_result r = place_lane_sessions(&s, lane, load_session_cb, c);
    if (r != P_OK && r != P_MISSING) feed_note_damage(c, "the sessions cannot be read");
}

static bool hash32_eq(const char *session, const char *h32) {
    text h = {0};
    add_sha256_hex(&h, session, len(session));
    bool ok = !h.failed && h.length >= 32 && bytes_eq(h.data, h32, 32);
    text_free(&h);
    return ok;
}

static void resolve_session_hash(feed_ctx *c, const char *lane, const char *h32, char out[72]) {
    ensure_lane_sessions(c, lane);
    for (size_t i = 0; i < c->session_count; i++) {
        if (same(c->sessions[i].lane, lane) && *c->sessions[i].session && hash32_eq(c->sessions[i].session, h32)) {
            memcpy(out, c->sessions[i].session, len(c->sessions[i].session) + 1);
            return;
        }
    }
    memcpy(out, h32, 33);
}

static bool read_feed_when(feed_ctx *c, const char *name, uint64_t *when_out, char *state_out, size_t state_room);

static void handle_post(feed_ctx *c, const char *id, char *data, size_t length, uint64_t mtime_us, bool from_live) {
    message m = {0};
    const char *why = NULL;
    s_result pr = store_parse_post(data, length, id, &m, &why);
    if (pr != S_OK) {
        feed_note_damage(c, why ? why : "a message is damaged");
        return;
    }
    uint64_t id_us = message_time(&m);
    uint64_t event_us = from_live ? (mtime_us > id_us ? mtime_us : id_us) : id_us;
    if (c->feed_count > 0) {
        text pnm = {0};
        add(&pnm, id), add(&pnm, ".pub_at");
        if (!pnm.failed && find_feed_entry(c, pnm.data, NULL)) {
            uint64_t pub_us = 0;
            if (read_feed_when(c, pnm.data, &pub_us, NULL, 0) && pub_us > id_us) event_us = pub_us;
        }
        text_free(&pnm);
    }
    if (event_us > c->cursor) {
        text ident = {0}, pay = {0};
        add(&ident, "post:"), add(&ident, id);
        json_list o = json_object(&pay);
        json_put_text(&o, "id", nz(m.id));
        json_put_text(&o, "time", nz(m.time));
        json_put_text(&o, "from", nz(m.from));
        json_put_text(&o, "to", nz(m.to));
        json_put_text(&o, "for_session", nz(m.for_session));
        json_put_text(&o, "repository", nz(m.repository));
        json_put_text(&o, "kind", nz(m.kind));
        json_put_text(&o, "about", nz(m.about));
        json_put_text(&o, "urgency", nz(m.urgency));
        json_put_text(&o, "re", nz(m.re));
        if (m.due) json_key(&o, "due"), add(&pay, "\""), add_due_iso(&pay, m.due), add(&pay, "\"");
        else json_put_null(&o, "due");
        json_put_text(&o, "subject", nz(m.subject));
        json_put_text(&o, "body", nz(m.body));
        json_object_end(&o);
        if (ident.failed || pay.failed) c->oom = true, c->damaged = true;
        else feed_add(c, event_us, ident.data, "post", pay.data, from_live ? 2 : 1);
        text_free(&ident), text_free(&pay);
    }
    message_free(&m);
}

static bool parse_link_num(const char *s, unsigned *out) {
    if (len(s) != 4) return false;
    unsigned v = 0;
    for (int i = 0; i < 4; i++) {
        if (s[i] < '0' || s[i] > '9') return false;
        v = v * 10u + (unsigned)(s[i] - '0');
    }
    *out = v;
    return true;
}

static void handle_link(feed_ctx *c, const char *id, unsigned link_n, char *data, size_t length, uint64_t mtime_us, bool from_live) {
    (void)mtime_us;
    if (len(data) != length) { p_free(data); feed_note_damage(c, "a step of this job is damaged"); return; }
    char what[16], by[72], session[72], when[24], note[MOST_NOTE + 1], end[8];
    uint64_t step_us = 0;
    bool ok = store_kv_field(data, "state", what, sizeof what) && store_kv_field(data, "by", by, sizeof by) && address_ok(by, false)
              && store_kv_field(data, "session", session, sizeof session) && session_ok(session)
              && store_kv_field(data, "time", when, sizeof when) && read_time(when, &step_us) && store_step_note(data, note)
              && store_kv_field(data, "end", end, sizeof end) && same(end, "yes")
              && (same(what, "taken") || same(what, "released") || same(what, "done") || same(what, "refused"));
    p_free(data);
    if (!ok) { feed_note_damage(c, "a step of this job is damaged"); return; }
    uint64_t event_us = step_us;
    if (event_us > c->cursor) {
        text ident = {0}, pay = {0};
        add(&ident, "step:"), add(&ident, id), add(&ident, ":"), add_number(&ident, link_n, 0);
        json_list o = json_object(&pay);
        json_put_text(&o, "id", id);
        json_put_number(&o, "link", link_n);
        json_put_text(&o, "what", what);
        json_put_text(&o, "lane", by);
        json_put_text(&o, "session", session);
        json_put_text(&o, "time", when);
        json_put_text(&o, "note", note);
        json_object_end(&o);
        if (ident.failed || pay.failed) c->oom = true, c->damaged = true;
        else feed_add(c, event_us, ident.data, "step", pay.data, from_live ? 2 : 1);
        text_free(&ident), text_free(&pay);
    }
}

static void handle_landed(feed_ctx *c, const char *id, const char *commit, char *data, size_t length, uint64_t mtime_us, bool from_live) {
    (void)mtime_us;
    char by[72], when[24], session[72];
    uint64_t landed_us = 0;
    bool ok = store_parse_landed_payload(data, length, commit, by, when, session) && read_time(when, &landed_us);
    p_free(data);
    if (!ok) { feed_note_damage(c, "a landed mark is damaged"); return; }
    uint64_t event_us = landed_us;
    if (event_us > c->cursor) {
        text ident = {0}, pay = {0};
        add(&ident, "landed:"), add(&ident, id), add(&ident, ":"), add(&ident, commit);
        json_list o = json_object(&pay);
        json_put_text(&o, "id", id);
        json_put_text(&o, "what", "landed");
        json_put_text(&o, "lane", by);
        json_put_text(&o, "session", session);
        json_put_text(&o, "time", when);
        json_put_text(&o, "commit", commit);
        json_object_end(&o);
        if (ident.failed || pay.failed) c->oom = true, c->damaged = true;
        else feed_add(c, event_us, ident.data, "landed", pay.data, from_live ? 2 : 1);
        text_free(&ident), text_free(&pay);
    }
}

static void handle_seen(feed_ctx *c, const char *id, const char *ev, char *data, size_t length, uint64_t mtime_us, bool from_live, uint8_t priority) {
    bool ok = data && length == 5 && same(data, "seen\n");
    p_free(data);
    if (!ok) { feed_note_damage(c, "a seen mark is damaged"); return; }
    if (mtime_us <= c->cursor) return;
    const char *who = ev + 5;
    size_t wn = len(who);
    size_t plus_pos[2] = {0, 0};
    int plus = 0;
    for (size_t i = 0; i < wn; i++) {
        if (who[i] == '+') {
            if (plus < 2) plus_pos[plus] = i;
            plus++;
        }
    }
    char lane[72] = {0}, h32[33] = {0}, resolved[72] = {0};
    if (plus == 1 && wn < sizeof lane) {
        for (size_t i = 0; i < wn; i++) lane[i] = who[i] == '+' ? '/' : who[i];
    } else if (plus == 2 && plus_pos[1] < sizeof lane && wn - plus_pos[1] - 1 == 32) {
        for (size_t i = 0; i < plus_pos[1]; i++) lane[i] = who[i] == '+' ? '/' : who[i];
        memcpy(h32, who + plus_pos[1] + 1, 32);
        resolve_session_hash(c, lane, h32, resolved);
    } else {
        feed_note_damage(c, "a seen mark is damaged");
        return;
    }
    (void)from_live;
    text ident = {0}, pay = {0};
    add(&ident, "seen:"), add(&ident, id), add(&ident, ":"), add(&ident, lane);
    if (*h32) add(&ident, ":"), add(&ident, h32);
    json_list o = json_object(&pay);
    json_put_text(&o, "id", id);
    json_put_text(&o, "lane", lane);
    json_put_text(&o, "session", *h32 ? resolved : "");
    json_put_text(&o, "session_key", h32);
    json_object_end(&o);
    if (ident.failed || pay.failed) c->oom = true, c->damaged = true;
    else feed_add(c, mtime_us, ident.data, "seen", pay.data, priority);
    text_free(&ident), text_free(&pay);
}

/* Reads a file of messages/. An empty step was claimed by a caller that is writing it (p_claim) and has 200 ms, as in store.c. */
static p_result read_live(feed_ctx *c, const char *name, char **data, size_t *length) {
    const char *event = name;
    while (*event && *event != '.') event++;
    p_result r = p_dir_read(c->msg_d, name, MOST_FILE, data, length);
    for (int tries = 0; r == P_OK && !*length && tries < 20 && starts(event, ".link."); tries++) {
        p_free(*data), *data = NULL;
        p_sleep(10);
        r = p_dir_read(c->msg_d, name, MOST_FILE, data, length);
    }
    return r;
}

static void scan_message_entry(feed_ctx *c, const char *name, uint64_t mtime_us, bool from_live, p_dir *arch_dir) {
    if (starts(name, "key.") || ends_with(name, ".part")) return;
    const char *dot = name;
    while (*dot && *dot != '.') dot++;
    if (!*dot) return;
    size_t id_n = (size_t)(dot - name);
    char *id = copy(name, id_n);
    if (!id) { c->oom = true, c->damaged = true; return; }
    const char *ev = dot + 1;

    bool is_post = same(ev, "post");
    unsigned link_n = 0;
    bool is_link = starts(ev, "link.") && parse_link_num(ev + 5, &link_n);
    bool is_landed = starts(ev, "landed.") && store_valid_landed_event(ev);
    bool is_seen = starts(ev, "seen.");
    if (is_seen) {
        for (const char *p = ev; *p; p++)
            if (*p == '~') { p_free(id); return; } /* exclude owner alert marks */
        if (!store_valid_seen_event(ev)) { p_free(id); feed_note_damage(c, "a seen mark is damaged"); return; }
    }
    if (!is_post && !is_link && !is_landed && !is_seen) {
        p_free(id);
        return;
    }
    /* Fast metadata filter: skip old files without opening them. */
    if (from_live) {
        if (is_post) {
            uint64_t id_us = 0;
            bool have_id = parse_id_us(id, &id_us);
            if (mtime_us <= c->cursor && (!have_id || id_us <= c->cursor)) { p_free(id); return; }
        } else if (mtime_us <= c->cursor) {
            p_free(id);
            return;
        }
    } else {
        bool pub_after = false;
        if (is_post && c->feed_count > 0) {
            text pnm = {0};
            add(&pnm, id), add(&pnm, ".pub_at");
            uint64_t pmt = 0;
            if (!pnm.failed && find_feed_entry(c, pnm.data, &pmt)) pub_after = (pmt > c->cursor || c->cursor == 0);
            text_free(&pnm);
        }
        if (mtime_us <= c->cursor && !pub_after) { p_free(id); return; }
        if (is_seen && c->cursor > 0) {
            /* Archive moves preserve live seen marks as feed/<id>.aseen.<hash16> with their original timestamp.
               If that .aseen marker exists, skip the archive copy (avoiding fake T_archive events); if absent,
               this archived receipt came from a store_seen_archived interrupted before writing .aseen, so recover it. */
            text key = {0}, h = {0}, fnm = {0};
            add(&key, id), add(&key, "\n"), add(&key, ev);
            if (!key.failed) add_sha256_hex(&h, key.data, key.length);
            add(&fnm, id), add(&fnm, ".aseen.");
            if (!h.failed && h.length >= 16) add_bytes(&fnm, h.data, 16);
            else fnm.failed = true;
            bool has_aseen = !key.failed && !h.failed && !fnm.failed && find_feed_entry(c, fnm.data, NULL);
            text_free(&key), text_free(&h), text_free(&fnm);
            if (has_aseen) { p_free(id); return; }
        }
    }

    char *data = NULL;
    size_t length = 0;
    p_result rr;
    if (from_live) {
        rr = c->msg_d ? read_live(c, name, &data, &length) : P_FAILED;
    } else {
        rr = p_dir_read(arch_dir, name, MOST_FILE, &data, &length);
    }
    if (rr == P_MISSING) { p_free(id); return; } /* concurrently archived/removed */
    if (rr != P_OK) {
        p_free(id);
        feed_note_damage(c, rr == P_HELD ? FOLDER_HELD : "a message cannot be read");
        return;
    }
    if (is_post) handle_post(c, id, data, length, mtime_us, from_live);
    else if (is_link) handle_link(c, id, link_n, data, length, mtime_us, from_live);
    else if (is_landed) handle_landed(c, id, ev + 7, data, length, mtime_us, from_live);
    else handle_seen(c, id, ev, data, length, mtime_us, from_live, from_live ? 2 : 1);
    p_free(id);
}

static void emit_one_silent(feed_ctx *c, const char *id, const char *lane, const char *session, uint64_t silent_at, bool target) {
    if (silent_at <= c->cursor || silent_at > c->clock_now) return;
    text ident = {0}, pay = {0}, iso = {0};
    add(&ident, "silent:"), add(&ident, id), add(&ident, ":"), add_number(&ident, silent_at, 0);
    add_time(&iso, silent_at);
    json_list o = json_object(&pay);
    json_put_text(&o, "id", id);
    json_put_text(&o, "lane", lane);
    json_put_text(&o, "session", session);
    json_put_text(&o, "time", iso.data ? iso.data : "");
    json_put_bool(&o, "target", target);
    json_object_end(&o);
    if (ident.failed || pay.failed || iso.failed) c->oom = true, c->damaged = true;
    else feed_add(c, silent_at, ident.data, "silent", pay.data, 2);
    text_free(&ident), text_free(&pay), text_free(&iso);
}

static bool feed_silent_us(feed_ctx *c, const char *project, uint64_t *out_us) {
    for (size_t i = 0; i < c->thresh_count; i++) {
        if (same(c->thresholds[i].project, project)) {
            if (c->thresholds[i].failed) return false;
            *out_us = c->thresholds[i].us;
            return true;
        }
    }
    store s = {.folder = c->folder};
    uint64_t us = (uint64_t)PLACE_SILENT_DEFAULT * 60000000ull;
    p_result r = place_silent_us(&s, c->here, project, &us);
    if (c->thresh_count == c->thresh_cap) {
        size_t next = c->thresh_cap ? c->thresh_cap * 2 : 8;
        feed_thresh *grown = p_alloc(next * sizeof *grown);
        if (!grown) { c->oom = true, c->damaged = true; return false; }
        if (c->thresh_count) memcpy(grown, c->thresholds, c->thresh_count * sizeof *grown);
        p_free(c->thresholds);
        c->thresholds = grown, c->thresh_cap = next;
    }
    feed_thresh *e = &c->thresholds[c->thresh_count++];
    size_t pn = 0;
    while (project[pn] && pn + 1 < sizeof e->project) e->project[pn] = project[pn], pn++;
    e->project[pn] = 0;
    e->us = us;
    e->failed = (r != P_OK);
    if (r != P_OK) {
        feed_note_damage(c, "the project's silent threshold is damaged");
        return false;
    }
    *out_us = us;
    return true;
}

static void ensure_named_session(feed_ctx *c, const char *lane, const char *session) {
    if (!lane || !*lane || !session || !*session) return;
    for (size_t i = 0; i < c->loaded_lane_count; i++)
        if (same(c->loaded_lanes[i], lane)) return;
    for (size_t i = 0; i < c->loaded_named_count; i++)
        if (same(c->loaded_named[i].lane, lane) && same(c->loaded_named[i].session, session)) return;
    if (c->loaded_named_count == c->loaded_named_cap) {
        size_t next = c->loaded_named_cap ? c->loaded_named_cap * 2 : 8;
        feed_named_key *grown = p_alloc(next * sizeof *grown);
        if (!grown) { c->oom = true, c->damaged = true; return; }
        if (c->loaded_named_count) memcpy(grown, c->loaded_named, c->loaded_named_count * sizeof *grown);
        p_free(c->loaded_named);
        c->loaded_named = grown, c->loaded_named_cap = next;
    }
    feed_named_key *k = &c->loaded_named[c->loaded_named_count++];
    *k = (feed_named_key){0};
    memcpy(k->lane, lane, len(lane) < sizeof k->lane ? len(lane) : sizeof k->lane - 1);
    memcpy(k->session, session, len(session) < sizeof k->session ? len(session) : sizeof k->session - 1);
    store s = {.folder = c->folder};
    session_info info = {0};
    s_result sr = place_session(&s, lane, session, &info);
    if (sr == S_OK) load_session_cb(c, &info);
    else if (sr == S_DAMAGED) feed_note_damage(c, s.why ? s.why : "the sessions cannot be read");
}

static void emit_silence_episodes(feed_ctx *c, const char *id, const char *lane, const char *session, const char *repo, uint64_t start_us, uint64_t end_us, uint64_t silent_us, bool target) {
    if (end_us <= c->cursor || end_us <= start_us) return;
    if (session && *session) ensure_named_session(c, lane, session);
    else ensure_lane_sessions(c, lane);
    /* 1. Historical episodes closed by a later heartbeat (.gap records) within [start_us, end_us]. */
    uint64_t last = start_us;
    for (size_t i = 0; i < c->gap_count; i++) {
        const feed_gap *g = &c->gaps[i];
        if (!same(g->lane, lane)) continue;
        if (*session && !same(g->session, session)) continue;
        if (*repo && *g->repository && !same(g->repository, repo)) continue;
        if (g->resumed_us <= start_us) continue;
        uint64_t base = g->prev_us > start_us ? g->prev_us : start_us;
        uint64_t limit = g->resumed_us < end_us ? g->resumed_us : end_us;
        uint64_t g_sil = g->silent_us ? g->silent_us : silent_us;
        if (g_sil <= UINT64_MAX - base && base + g_sil <= limit)
            emit_one_silent(c, id, lane, session, base + g_sil, target);
        if (g->resumed_us <= end_us && g->resumed_us > last) last = g->resumed_us;
    }
    /* 2. Final sub-span up to end_us against session heartbeats <= end_us.
       If a matching session heartbeated AFTER end_us on a seeded store, every silence episode
       before that heartbeat is already recorded as a .gap in Step 1, so do not emit a false
       open-tail episode from an earlier start_us. */
    bool has_later_hb = false;
    for (size_t i = 0; i < c->session_count; i++) {
        const session_info *si = &c->sessions[i];
        if (!same(si->lane, lane)) continue;
        if (*session && !same(si->session, session)) continue;
        uint64_t sw = place_session_repo_when(si, repo);
        if (sw > end_us) has_later_hb = true;
        else if (sw > last) last = sw;
    }
    if (has_later_hb && !c->feed_unseeded) return;
    if (silent_us <= UINT64_MAX - last && last + silent_us <= end_us)
        emit_one_silent(c, id, lane, session, last + silent_us, target);
}

static bool target_span_can_cross(feed_ctx *c, const char *lane, const char *session, const char *repo, uint64_t start_mt, uint64_t silent_us) {
    if (c->cursor == 0 || start_mt > c->cursor) return true;
    if (silent_us > UINT64_MAX - start_mt || start_mt + silent_us > c->cursor) return true;
    for (size_t i = 0; i < c->gap_count; i++) {
        const feed_gap *g = &c->gaps[i];
        if (!same(g->lane, lane)) continue;
        if (*session && !same(g->session, session)) continue;
        if (*repo && *g->repository && !same(g->repository, repo)) continue;
        if (g->resumed_us > c->cursor) return true;
    }
    if (session && *session) ensure_named_session(c, lane, session);
    else ensure_lane_sessions(c, lane);
    for (size_t i = 0; i < c->session_count; i++) {
        const session_info *si = &c->sessions[i];
        if (!same(si->lane, lane)) continue;
        if (*session && !same(si->session, session)) continue;
        uint64_t sw = place_session_repo_when(si, repo);
        if (sw > 0 && (silent_us > UINT64_MAX - sw || sw + silent_us > c->cursor)) return true;
    }
    return false;
}

static bool read_feed_rel(feed_ctx *c, const char *name, char **data_out, size_t *len_out) {
    p_result rr = c->feed_d ? p_dir_read(c->feed_d, name, MOST_FILE, data_out, len_out) : P_MISSING;
    if (rr == P_OK) return true;
    if (rr != P_MISSING) feed_note_damage(c, rr == P_HELD ? FOLDER_HELD : "a feed record cannot be read");
    return false;
}

static bool find_job_step_mt(feed_ctx *c, const char *id, unsigned k, bool *from_feed_out, uint64_t *mt_out) {
    if (from_feed_out) *from_feed_out = false;
    if (c->feed_unseeded && k % 2 == 0) {
        text lnm = {0};
        add(&lnm, id), add(&lnm, ".link."), add_number(&lnm, k, 4);
        bool ok_m = !lnm.failed && find_msg_entry(c, lnm.data, mt_out);
        text_free(&lnm);
        if (ok_m) return true;
    }
    {
        const char *tag = (k % 2 == 0) ? ".take." : ".end.";
        text fnm = {0};
        add(&fnm, id), add(&fnm, tag), add_number(&fnm, k, 4);
        bool ok_f = !fnm.failed && find_feed_entry(c, fnm.data, mt_out);
        text_free(&fnm);
        if (ok_f) {
            if (from_feed_out) *from_feed_out = true;
            return true;
        }
    }
    if (k == 0) {
        text e0 = {0};
        add(&e0, id), add(&e0, ".end.0000");
        bool ok_e0 = !e0.failed && find_feed_entry(c, e0.data, mt_out);
        text_free(&e0);
        if (ok_e0) {
            if (from_feed_out) *from_feed_out = true;
            return true;
        }
    }
    if (!(c->feed_unseeded && k % 2 == 0)) {
        text lnm = {0};
        add(&lnm, id), add(&lnm, ".link."), add_number(&lnm, k, 4);
        bool ok_m = !lnm.failed && find_msg_entry(c, lnm.data, mt_out);
        text_free(&lnm);
        return ok_m;
    }
    return false;
}

static bool read_msg_link_step(feed_ctx *c, const char *id, unsigned k, uint64_t *when_out, char *state_out, size_t state_room,
                               char *by_out, size_t by_room, char *sess_out, size_t sess_room, char *repo_out, size_t repo_room, bool *found_out);
static bool read_feed_when(feed_ctx *c, const char *name, uint64_t *when_out, char *state_out, size_t state_room);

static bool resolve_job_step_when(feed_ctx *c, const char *id, unsigned k, uint64_t *when_out, char *state_out, size_t state_room, bool *found_out) {
    *found_out = false;
    if (c->feed_unseeded && k % 2 == 0) {
        if (!read_msg_link_step(c, id, k, when_out, state_out, state_room, NULL, 0, NULL, 0, NULL, 0, found_out))
            return false;
        if (*found_out) return true;
    }
    {
        const char *tag = (k % 2 == 0) ? ".take." : ".end.";
        text fnm = {0};
        add(&fnm, id), add(&fnm, tag), add_number(&fnm, k, 4);
        if (!fnm.failed && find_feed_entry(c, fnm.data, NULL)) {
            bool ok = read_feed_when(c, fnm.data, when_out, (k % 2 != 0) ? state_out : NULL, (k % 2 != 0) ? state_room : 0);
            if (ok && k % 2 == 0 && state_out && state_room) {
                memcpy(state_out, "taken", state_room > 6 ? 6 : state_room - 1);
                state_out[state_room - 1] = 0;
            }
            text_free(&fnm);
            if (ok) *found_out = true;
            return ok;
        }
        text_free(&fnm);
    }
    if (k == 0) {
        text e0 = {0};
        add(&e0, id), add(&e0, ".end.0000");
        if (!e0.failed && find_feed_entry(c, e0.data, NULL)) {
            bool ok = read_feed_when(c, e0.data, when_out, state_out, state_room);
            text_free(&e0);
            if (ok) *found_out = true;
            return ok;
        }
        text_free(&e0);
    }
    if (!(c->feed_unseeded && k % 2 == 0))
        return read_msg_link_step(c, id, k, when_out, state_out, state_room, NULL, 0, NULL, 0, NULL, 0, found_out);
    return true;
}

static bool truncate_post_headers(char *data, size_t length) {
    if (len(data) != length) return false;
    for (size_t i = 0; i + 1 < length; i++) {
        if (data[i] == '\n' && data[i + 1] == '\n') {
            data[i + 1] = 0;
            return true;
        }
    }
    return false;
}

static bool archive_month_from_id(const char *id, char mon_out[8]);

static bool read_archived_link_repo(feed_ctx *c, const char *id, const char *kkkk, char *repo_out, size_t repo_room) {
    char mon[8];
    if (!archive_month_from_id(id, mon)) return true;
    text rel = {0}, lnm = {0};
    add(&rel, "archive/"), add(&rel, mon);
    add(&lnm, id), add(&lnm, ".link."), add(&lnm, kkkk);
    p_dir *mdir = NULL;
    p_result mr = (rel.failed || lnm.failed) ? P_FAILED : p_dir_open(c->folder, rel.data, &mdir);
    text_free(&rel);
    if (mr == P_MISSING) { text_free(&lnm); return true; }
    if (mr != P_OK) { text_free(&lnm); feed_note_damage(c, mr == P_HELD ? FOLDER_HELD : "the archive folder is not a real directory"); return false; }
    char *ldata = NULL;
    size_t llen = 0;
    p_result rr = p_dir_read(mdir, lnm.data, MOST_FILE, &ldata, &llen);
    text_free(&lnm);
    if (rr == P_OK) {
        char note[MOST_NOTE + 1];
        bool ok = len(ldata) == llen && store_step_note(ldata, note);
        if (ok) (void)store_kv_field(ldata, "repository", repo_out, repo_room);
        p_free(ldata);
        if (!ok) { p_dir_close(mdir); feed_note_damage(c, "a step of this job is damaged"); return false; }
    } else if (rr != P_MISSING) {
        p_dir_close(mdir);
        feed_note_damage(c, rr == P_HELD ? FOLDER_HELD : "a step of this job cannot be read");
        return false;
    }
    if (!*repo_out) {
        text pnm = {0};
        add(&pnm, id), add(&pnm, ".post");
        char *pdata = NULL;
        size_t plen = 0;
        p_result pr = pnm.failed ? P_FAILED : p_dir_read(mdir, pnm.data, MOST_FILE, &pdata, &plen);
        text_free(&pnm);
        if (pr == P_OK) {
            if (truncate_post_headers(pdata, plen)) (void)store_kv_field(pdata, "repository", repo_out, repo_room);
            p_free(pdata);
        } else if (pr != P_MISSING) {
            p_dir_close(mdir);
            feed_note_damage(c, pr == P_HELD ? FOLDER_HELD : "a message cannot be read");
            return false;
        }
    }
    p_dir_close(mdir);
    return true;
}

static void check_take_span(feed_ctx *c, const char *id, const char *kkkk, char *data, size_t length) {
    if (len(data) != length) { p_free(data); feed_note_damage(c, "a feed record is damaged"); return; }
    char by[72], sess[72], repo[40] = {0}, when_s[32], end[8];
    uint64_t when_us = 0, k_num = 0;
    bool ok = parse_u64_prefix(kkkk, &k_num, NULL)
              && store_kv_field(data, "by", by, sizeof by) && address_ok(by, false)
              && store_kv_field(data, "session", sess, sizeof sess) && session_ok(sess)
              && store_kv_field(data, "when", when_s, sizeof when_s) && parse_u64_prefix(when_s, &when_us, NULL)
              && store_kv_field(data, "end", end, sizeof end) && same(end, "yes");
    bool has_repo_key = store_kv_field(data, "repository", repo, sizeof repo);
    p_free(data);
    if (!ok) { feed_note_damage(c, "a feed record is damaged"); return; }

    uint64_t end_mt = 0, end_us = c->clock_now;
    if (find_job_step_mt(c, id, (unsigned)(k_num + 1), NULL, &end_mt)) {
        if (end_mt <= c->cursor) return;
        bool found_end = false;
        if (!resolve_job_step_when(c, id, (unsigned)(k_num + 1), &end_us, NULL, 0, &found_end)) return;
    }
    if (end_us <= c->cursor) return;

    if (!has_repo_key) {
        text pnm = {0};
        add(&pnm, id), add(&pnm, ".post");
        bool is_live = !pnm.failed && has_msg_name(c, pnm.data);
        if (is_live) {
            bool found_l = false;
            if (!read_msg_link_step(c, id, (unsigned)k_num, NULL, NULL, 0, NULL, 0, NULL, 0, repo, sizeof repo, &found_l)) {
                text_free(&pnm);
                return;
            }
            if (!*repo) {
                char *pdata = NULL;
                size_t plen = 0;
                p_result pr = c->msg_d ? p_dir_read(c->msg_d, pnm.data, MOST_FILE, &pdata, &plen) : P_MISSING;
                if (pr == P_OK) {
                    if (truncate_post_headers(pdata, plen)) (void)store_kv_field(pdata, "repository", repo, sizeof repo);
                    p_free(pdata);
                } else if (pr != P_MISSING) {
                    text_free(&pnm);
                    feed_note_damage(c, pr == P_HELD ? FOLDER_HELD : "a message cannot be read");
                    return;
                }
            }
            text_free(&pnm);
        } else {
            text_free(&pnm);
            if (!read_archived_link_repo(c, id, kkkk, repo, sizeof repo)) return;
        }
    }

    char proj[36] = {0};
    size_t pn = 0;
    while (by[pn] && by[pn] != '/' && pn + 1 < sizeof proj) proj[pn] = by[pn], pn++;
    uint64_t silent_us = 0;
    if (!feed_silent_us(c, proj, &silent_us)) return;
    emit_silence_episodes(c, id, by, sess, repo, when_us, end_us, silent_us, false);
}

static bool validate_live_seen_name(feed_ctx *c, const char *name, bool *found_out) {
    *found_out = false;
    if (!has_msg_name(c, name)) return true;
    char *data = NULL;
    size_t length = 0;
    p_result rr = c->msg_d ? p_dir_read(c->msg_d, name, MOST_FILE, &data, &length) : P_MISSING;
    if (rr == P_MISSING) return true;
    if (rr != P_OK) { feed_note_damage(c, rr == P_HELD ? FOLDER_HELD : "a seen mark cannot be read"); return false; }
    bool ok = data && length == 5 && same(data, "seen\n");
    p_free(data);
    if (!ok) { feed_note_damage(c, "a seen mark is damaged"); return false; }
    *found_out = true;
    return true;
}

static bool read_feed_when(feed_ctx *c, const char *name, uint64_t *when_out, char *state_out, size_t state_room) {
    char *data = NULL;
    size_t length = 0;
    if (!read_feed_rel(c, name, &data, &length)) return false;
    char when_s[32], end[8];
    bool ok = len(data) == length && store_kv_field(data, "when", when_s, sizeof when_s)
              && parse_u64_prefix(when_s, when_out, NULL)
              && store_kv_field(data, "end", end, sizeof end) && same(end, "yes");
    if (ok && state_out && state_room) ok = store_kv_field(data, "state", state_out, state_room);
    p_free(data);
    if (!ok) { feed_note_damage(c, "a feed record is damaged"); return false; }
    return true;
}

static bool cap_target_alert_end(feed_ctx *c, const char *id, const char *proj, unsigned links, uint64_t *end_us, bool *skip_out) {
    *skip_out = false;
    if (!*proj) return true;
    text anm = {0};
    add(&anm, id), add(&anm, ".seen."), add(&anm, proj), add(&anm, "+owner~"), add_number(&anm, links, 0);
    if (anm.failed) { text_free(&anm); c->oom = true, c->damaged = true; return false; }
    uint64_t alert_mt = 0;
    bool has = find_msg_entry(c, anm.data, &alert_mt);
    if (has) {
        if (alert_mt <= c->cursor) { text_free(&anm); *skip_out = true; return true; }
        bool acked = false;
        bool ok = validate_live_seen_name(c, anm.data, &acked);
        text_free(&anm);
        if (!ok) return false;
        if (acked && alert_mt < *end_us) *end_us = alert_mt;
        return true;
    }
    text_free(&anm);
    return true;
}

static bool read_msg_link_step(feed_ctx *c, const char *id, unsigned k, uint64_t *when_out, char *state_out, size_t state_room,
                               char *by_out, size_t by_room, char *sess_out, size_t sess_room, char *repo_out, size_t repo_room, bool *found_out) {
    if (found_out) *found_out = false;
    text lp = {0};
    add(&lp, id), add(&lp, ".link."), add_number(&lp, k, 4);
    if (lp.failed) { text_free(&lp); c->oom = true, c->damaged = true; return false; }
    if (!has_msg_name(c, lp.data)) { text_free(&lp); return true; }
    char *ldata = NULL;
    size_t llen = 0;
    p_result rr = c->msg_d ? read_live(c, lp.data, &ldata, &llen) : P_MISSING;
    text_free(&lp);
    if (rr == P_MISSING) return true;
    if (rr != P_OK) { feed_note_damage(c, rr == P_HELD ? FOLDER_HELD : "a step of this job cannot be read"); return false; }
    char what[16], by[72], sess[72], when[24], lend[8], repo[40] = {0}, note[MOST_NOTE + 1];
    uint64_t step_us = 0;
    bool ok = len(ldata) == llen && store_kv_field(ldata, "state", what, sizeof what)
              && store_kv_field(ldata, "by", by, sizeof by) && address_ok(by, false)
              && store_kv_field(ldata, "session", sess, sizeof sess) && session_ok(sess)
              && store_kv_field(ldata, "time", when, sizeof when) && read_time(when, &step_us) && store_step_note(ldata, note)
              && store_kv_field(ldata, "end", lend, sizeof lend) && same(lend, "yes");
    (void)store_kv_field(ldata, "repository", repo, sizeof repo);
    p_free(ldata);
    if (!ok) { feed_note_damage(c, "a step of this job is damaged"); return false; }
    if (when_out) *when_out = step_us;
    if (state_out && state_room) memcpy(state_out, what, len(what) < state_room ? len(what) + 1 : state_room - 1), state_out[state_room - 1] = 0;
    if (by_out && by_room) memcpy(by_out, by, len(by) < by_room ? len(by) + 1 : by_room - 1), by_out[by_room - 1] = 0;
    if (sess_out && sess_room) memcpy(sess_out, sess, len(sess) < sess_room ? len(sess) + 1 : sess_room - 1), sess_out[sess_room - 1] = 0;
    if (repo_out && repo_room) memcpy(repo_out, repo, len(repo) < repo_room ? len(repo) + 1 : repo_room - 1), repo_out[repo_room - 1] = 0;
    if (found_out) *found_out = true;
    return true;
}

static bool archive_month_from_id(const char *id, char mon_out[8]) {
    uint64_t id_us = 0;
    if (!parse_id_us(id, &id_us)) return false;
    text iso = {0};
    add_time(&iso, id_us);
    if (iso.failed || iso.length < 7) { text_free(&iso); return false; }
    memcpy(mon_out, iso.data, 7);
    mon_out[7] = 0;
    text_free(&iso);
    return true;
}

static bool check_archived_post_and_seen(feed_ctx *c, const char *id, const char *snm, bool *post_exists_out, bool *seen_found_out, uint64_t *seen_mt_out) {
    *post_exists_out = false;
    if (seen_found_out) *seen_found_out = false;
    char mon[8];
    if (!archive_month_from_id(id, mon)) return true;
    text rel = {0}, pnm = {0};
    add(&rel, "archive/"), add(&rel, mon);
    add(&pnm, id), add(&pnm, ".post");
    p_dir *mdir = NULL;
    p_result mr = (rel.failed || pnm.failed) ? P_FAILED : p_dir_open(c->folder, rel.data, &mdir);
    text_free(&rel);
    if (mr == P_MISSING) { text_free(&pnm); return true; }
    if (mr != P_OK) { text_free(&pnm); feed_note_damage(c, mr == P_HELD ? FOLDER_HELD : "the archive folder is not a real directory"); return false; }
    dir_entries files = {0};
    p_result flr = p_dir_list_times(mdir, dir_entries_cb, &files);
    if (flr != P_OK || files.failed) {
        dir_entries_free(&files);
        p_dir_close(mdir);
        text_free(&pnm);
        feed_note_damage(c, flr == P_HELD ? FOLDER_HELD : "the archive month cannot be read");
        return false;
    }
    sort_dir_entries(files.items, files.count);
    *post_exists_out = find_entry(files.items, files.count, pnm.data, NULL);
    text_free(&pnm);
    uint64_t mt = 0;
    bool has_seen = snm && find_entry(files.items, files.count, snm, &mt);
    dir_entries_free(&files);
    if (!has_seen) { p_dir_close(mdir); return true; }
    if (mt <= c->cursor) { p_dir_close(mdir); *seen_found_out = true; *seen_mt_out = mt; return true; }
    char *data = NULL;
    size_t length = 0;
    p_result rr = p_dir_read(mdir, snm, MOST_FILE, &data, &length);
    p_dir_close(mdir);
    if (rr == P_MISSING) return true;
    if (rr != P_OK) { feed_note_damage(c, rr == P_HELD ? FOLDER_HELD : "a seen mark cannot be read"); return false; }
    bool ok = data && length == 5 && same(data, "seen\n");
    p_free(data);
    if (!ok) { feed_note_damage(c, "a seen mark is damaged"); return false; }
    *seen_found_out = true;
    *seen_mt_out = mt;
    return true;
}

static void check_target_silence_fields(feed_ctx *c, const char *id, const char *to, const char *for_s,
                                        const char *repo, const char *kind, uint64_t sent_us) {
    char proj[36] = {0};
    size_t pn = 0;
    while (to[pn] && to[pn] != '/' && pn + 1 < sizeof proj) proj[pn] = to[pn], pn++;
    uint64_t silent_us = 0;
    if (!feed_silent_us(c, proj, &silent_us)) return;

    bool job_msg = same(kind, "request") || same(kind, "handoff");
    text post_nm = {0};
    add(&post_nm, id), add(&post_nm, ".post");
    bool is_live = !post_nm.failed && has_msg_name(c, post_nm.data);
    text_free(&post_nm);

    if (job_msg) {
        if (!is_live) {
            bool arch_post = false;
            if (!check_archived_post_and_seen(c, id, NULL, &arch_post, NULL, NULL) || !arch_post) return;
        }
        /* Span 0: [sent_us, step0.when or clock_now] */
        uint64_t step0_mt = 0, span0_end = c->clock_now;
        bool has_s0 = find_job_step_mt(c, id, 0, NULL, &step0_mt);
        bool follow_chain = true;
        if (has_s0) {
            if (step0_mt > c->cursor) {
                char st0[16] = {0};
                bool found0 = false;
                if (!resolve_job_step_when(c, id, 0, &span0_end, st0, sizeof st0, &found0)) return;
                if (found0) follow_chain = same(st0, "taken");
                bool skip = false;
                if (cap_target_alert_end(c, id, proj, 0, &span0_end, &skip) && !skip)
                    emit_silence_episodes(c, id, to, for_s, repo, sent_us, span0_end, silent_us, true);
            }
        } else {
            bool skip = false;
            if (cap_target_alert_end(c, id, proj, 0, &span0_end, &skip) && !skip)
                emit_silence_episodes(c, id, to, for_s, repo, sent_us, span0_end, silent_us, true);
        }
        /* Subsequent open spans: each step k with state == released up to step k+1 or clock_now. */
        for (unsigned k = 1; follow_chain && k < MOST_LINKS && !c->oom; k += 2) {
            uint64_t ek_mt = 0, nt_mt = 0;
            if (!find_job_step_mt(c, id, k, NULL, &ek_mt)) break;
            bool has_nt = find_job_step_mt(c, id, k + 1, NULL, &nt_mt);
            if (has_nt ? (nt_mt > c->cursor) : target_span_can_cross(c, to, for_s, repo, ek_mt, silent_us)) {
                char st[16] = {0};
                uint64_t rel_us = 0, sp_end = c->clock_now;
                bool found_e = false, found_nt = false;
                if (!resolve_job_step_when(c, id, k, &rel_us, st, sizeof st, &found_e)) break;
                if (found_e && same(st, "released")) {
                    if (has_nt && !resolve_job_step_when(c, id, k + 1, &sp_end, NULL, 0, &found_nt)) break;
                    bool skip = false;
                    if (cap_target_alert_end(c, id, proj, k + 1, &sp_end, &skip) && !skip)
                        emit_silence_episodes(c, id, to, for_s, repo, rel_us, sp_end, silent_us, true);
                }
            }
        }
    } else {
        uint64_t end_us = c->clock_now;
        text h = {0}, snm = {0};
        add_sha256_hex(&h, for_s, len(for_s));
        add(&snm, id), add(&snm, ".seen.");
        for (const char *p = to; *p; p++) add_bytes(&snm, *p == '/' ? "+" : p, 1);
        add(&snm, "+");
        if (!h.failed && h.length >= 32) add_bytes(&snm, h.data, 32);
        else snm.failed = true;
        text_free(&h);
        if (snm.failed) { text_free(&snm); c->oom = true, c->damaged = true; return; }
        uint64_t seen_mt = 0;
        if (is_live) {
            if (find_msg_entry(c, snm.data, &seen_mt)) {
                if (seen_mt <= c->cursor) { text_free(&snm); return; }
                bool seen = false;
                bool ok_seen = validate_live_seen_name(c, snm.data, &seen);
                text_free(&snm);
                if (!ok_seen) return;
                if (seen && seen_mt < end_us) end_us = seen_mt;
            } else {
                text_free(&snm);
            }
        } else {
            text sanm = {0};
            add(&sanm, id), add(&sanm, ".seen_at");
            uint64_t sa_when = 0;
            bool has_sa = !sanm.failed && find_feed_entry(c, sanm.data, NULL);
            if (has_sa) {
                bool ok_sa = read_feed_when(c, sanm.data, &sa_when, NULL, 0);
                text_free(&sanm);
                if (!ok_sa) { text_free(&snm); return; }
                bool arch_post = false;
                bool ok_post = check_archived_post_and_seen(c, id, NULL, &arch_post, NULL, NULL);
                text_free(&snm);
                if (!ok_post || !arch_post) return;
                if (sa_when <= c->cursor) return;
                if (sa_when < end_us) end_us = sa_when;
            } else {
                text_free(&sanm);
                bool arch_post = false, arch_seen = false;
                uint64_t arch_mt = 0;
                bool ok_arch = check_archived_post_and_seen(c, id, snm.data, &arch_post, &arch_seen, &arch_mt);
                text_free(&snm);
                if (!ok_arch || !arch_post) return;
                if (arch_seen) {
                    if (arch_mt <= c->cursor) return;
                    if (arch_mt < end_us) end_us = arch_mt;
                }
            }
        }
        bool skip = false;
        if (!cap_target_alert_end(c, id, proj, 0, &end_us, &skip) || skip) return;
        emit_silence_episodes(c, id, to, for_s, repo, sent_us, end_us, silent_us, true);
    }
}

static void check_target_silence(feed_ctx *c, const char *id, char *data, size_t length) {
    if (len(data) != length) { p_free(data); feed_note_damage(c, "a feed record is damaged"); return; }
    char to[72], for_s[72], repo[40] = {0}, kind[16], time_s[32], end[8];
    uint64_t sent_us = 0;
    bool ok = store_kv_field(data, "to", to, sizeof to) && address_ok(to, false)
              && store_kv_field(data, "for", for_s, sizeof for_s) && *for_s && session_ok(for_s)
              && store_kv_field(data, "kind", kind, sizeof kind)
              && store_kv_field(data, "time", time_s, sizeof time_s) && parse_u64_prefix(time_s, &sent_us, NULL)
              && store_kv_field(data, "end", end, sizeof end) && same(end, "yes");
    (void)store_kv_field(data, "repository", repo, sizeof repo);
    p_free(data);
    if (!ok) { feed_note_damage(c, "a feed record is damaged"); return; }
    check_target_silence_fields(c, id, to, for_s, repo, kind, sent_us);
}

static void check_pending_target(feed_ctx *c, const char *id) {
    text pnm = {0};
    add(&pnm, id), add(&pnm, ".post");
    if (pnm.failed) { text_free(&pnm); c->oom = true, c->damaged = true; return; }
    char *data = NULL;
    size_t length = 0;
    p_result rr = P_MISSING;
    if (has_msg_name(c, pnm.data) && c->msg_d) {
        rr = p_dir_read(c->msg_d, pnm.data, MOST_FILE, &data, &length);
    }
    if (rr == P_MISSING) {
        char mon[8];
        if (archive_month_from_id(id, mon)) {
            text rel = {0};
            add(&rel, "archive/"), add(&rel, mon);
            p_dir *mdir = NULL;
            p_result mr = rel.failed ? P_FAILED : p_dir_open(c->folder, rel.data, &mdir);
            text_free(&rel);
            if (mr == P_OK) {
                rr = p_dir_read(mdir, pnm.data, MOST_FILE, &data, &length);
                p_dir_close(mdir);
            } else if (mr != P_MISSING) {
                text_free(&pnm);
                feed_note_damage(c, mr == P_HELD ? FOLDER_HELD : "the archive folder is not a real directory");
                return;
            }
        }
    }
    text_free(&pnm);
    if (rr == P_MISSING) return;
    if (rr != P_OK) {
        feed_note_damage(c, rr == P_HELD ? FOLDER_HELD : "a message cannot be read");
        return;
    }
    char to[72] = {0}, for_s[72] = {0}, repo[40] = {0}, kind[16] = {0}, time_s[32] = {0};
    uint64_t sent_us = 0;
    bool hdr_ok = truncate_post_headers(data, length);
    bool has_for = hdr_ok && store_kv_field(data, "for", for_s, sizeof for_s);
    bool has_to = hdr_ok && store_kv_field(data, "to", to, sizeof to);
    bool has_kind = hdr_ok && store_kv_field(data, "kind", kind, sizeof kind);
    bool has_time = hdr_ok && store_kv_field(data, "time", time_s, sizeof time_s);
    if (hdr_ok) (void)store_kv_field(data, "repository", repo, sizeof repo);
    p_free(data);
    if (!hdr_ok) { feed_note_damage(c, "a message is damaged"); return; }
    if (!has_for || !*for_s) return;
    if (!parse_id_us(id, &sent_us)) {
        if (!has_time || !read_time(time_s, &sent_us)) sent_us = 0;
    }
    if (!has_to || !address_ok(to, false) || !session_ok(for_s) || !has_kind || !*kind || !sent_us) {
        feed_note_damage(c, "a message is damaged");
        return;
    }
    check_target_silence_fields(c, id, to, for_s, repo, kind, sent_us);
}

static bool scan_preupgrade_sil_bounds(feed_ctx *c, uint64_t *min_out, uint64_t *max_out);
static bool any_session_in_silence_window(feed_ctx *c, uint64_t min_sil, uint64_t max_sil);

static bool any_gap_can_cross(feed_ctx *c, uint64_t max_sil) {
    for (size_t i = 0; i < c->gap_count; i++) {
        uint64_t g_sil = c->gaps[i].silent_us ? c->gaps[i].silent_us : max_sil;
        if (c->gaps[i].prev_us > 0 && (g_sil > UINT64_MAX - c->gaps[i].prev_us || c->gaps[i].prev_us + g_sil > c->cursor))
            return true;
    }
    return false;
}

static bool has_active_job_link(feed_ctx *c, const char *id, uint64_t max_sil) {
    for (unsigned k = 0; k < MOST_LINKS; k++) {
        uint64_t lmt = 0;
        if (!find_job_step_mt(c, id, k, NULL, &lmt)) break;
        if (max_sil > UINT64_MAX - lmt || lmt + max_sil > c->cursor) return true;
    }
    return false;
}

static void open_feed_dir(feed_ctx *c) {
    p_dir *fd = NULL;
    p_result lr = p_dir_open(c->folder, "feed", &fd);
    if (lr == P_MISSING) { c->feed_unseeded = true; return; }
    if (lr != P_OK) {
        feed_note_damage(c, lr == P_HELD ? FOLDER_HELD : "the feed folder cannot be read");
        return;
    }
    dir_entries de = {0};
    lr = p_dir_list_times(fd, dir_entries_cb, &de);
    if (lr != P_OK || de.failed) {
        p_dir_close(fd);
        dir_entries_free(&de);
        feed_note_damage(c, lr == P_HELD ? FOLDER_HELD : "the feed folder cannot be read");
        return;
    }
    sort_dir_entries(de.items, de.count);
    c->feed_d = fd;
    c->feed_de = de;
    c->feeds = c->feed_de.items;
    c->feed_count = c->feed_de.count;
    if (!find_feed_entry(c, ".seeded2", NULL)) c->feed_unseeded = true;
}

static void scan_feed_dir(feed_ctx *c) {
    if (!c->feed_d) return;
    dir_entries de = c->feed_de;
    /* Pass 1: .working, .overlap, .aseen, .silent, and .gap records. */
    for (size_t i = 0; i < de.count && !c->oom; i++) {
        const char *nm = de.items[i].name;
        if (ends_with(nm, ".part") || same(nm, ".seeded") || same(nm, ".seeded2")) continue;
        uint64_t mt = de.items[i].mtime_us;
        size_t n = len(nm);
        bool is_work = n > 8 && same(nm + n - 8, ".working");
        bool is_ov = n > 8 && same(nm + n - 8, ".overlap");
        const char *fdot = nm;
        while (*fdot && *fdot != '.') fdot++;
        bool is_aseen = (n > 6 && same(nm + n - 6, ".aseen")) || (*fdot == '.' && starts(fdot + 1, "aseen.") && len(fdot + 7) == 16);
        bool is_gap = n > 4 && same(nm + n - 4, ".gap");
        bool is_silent = n > 7 && same(nm + n - 7, ".silent");
        if (!is_work && !is_ov && !is_aseen && !is_gap && !is_silent) continue;
        if (is_aseen && *fdot == '.' && starts(fdot + 1, "aseen.")) {
            if (mt <= c->cursor) continue;
        } else {
            uint64_t when = 0;
            bool have_w = parse_u64_prefix(nm, &when, NULL);
            if (mt <= c->cursor && (!have_w || when <= c->cursor)) continue;
        }
        char *data = NULL;
        size_t length = 0;
        p_result rr = p_dir_read(c->feed_d, nm, MOST_FILE, &data, &length);
        if (rr == P_MISSING) continue;
        if (rr != P_OK) { feed_note_damage(c, rr == P_HELD ? FOLDER_HELD : "a feed record cannot be read"); continue; }
        if (is_work) {
            char lane[72], when_s[32], end[8];
            text paths = {0};
            uint64_t when = 0;
            bool ok = len(data) == length && store_kv_field(data, "lane", lane, sizeof lane) && address_ok(lane, false)
                      && store_kv_field(data, "time", when_s, sizeof when_s) && parse_u64_prefix(when_s, &when, NULL)
                      && kv_field_text(data, "paths", &paths) && store_kv_field(data, "end", end, sizeof end) && same(end, "yes");
            p_free(data);
            if (!ok) { text_free(&paths); feed_note_damage(c, "a feed record is damaged"); continue; }
            if (when > c->cursor) {
                text ident = {0}, pay = {0}, iso = {0}, ph = {0};
                const char *ps = paths.data ? paths.data : "";
                add_sha256_hex(&ph, ps, len(ps));
                add(&ident, "working:"), add(&ident, lane), add(&ident, ":"), add_number(&ident, when, 0), add(&ident, ":");
                if (!ph.failed && ph.length >= 8) add_bytes(&ident, ph.data, 8);
                else ident.failed = true;
                add_time(&iso, when);
                json_list o = json_object(&pay);
                json_put_text(&o, "lane", lane);
                json_put_text(&o, "paths", ps);
                json_put_text(&o, "time", iso.data ? iso.data : "");
                json_object_end(&o);
                if (ident.failed || pay.failed || iso.failed || ph.failed) c->oom = true, c->damaged = true;
                else feed_add(c, when, ident.data, "working", pay.data, 2);
                text_free(&ident), text_free(&pay), text_free(&iso), text_free(&ph);
            }
            text_free(&paths);
        } else if (is_ov) {
            char la[72], lb[72], when_s[32], end[8];
            text paths = {0};
            uint64_t when = 0;
            bool ok = len(data) == length && store_kv_field(data, "lane_a", la, sizeof la) && address_ok(la, false)
                      && store_kv_field(data, "lane_b", lb, sizeof lb) && address_ok(lb, false)
                      && store_kv_field(data, "time", when_s, sizeof when_s) && parse_u64_prefix(when_s, &when, NULL)
                      && kv_field_text(data, "paths", &paths) && store_kv_field(data, "end", end, sizeof end) && same(end, "yes");
            p_free(data);
            if (!ok) { text_free(&paths); feed_note_damage(c, "a feed record is damaged"); continue; }
            if (when > c->cursor) {
                text ident = {0}, pay = {0}, iso = {0}, ph = {0};
                const char *ps = paths.data ? paths.data : "";
                add_sha256_hex(&ph, ps, len(ps));
                add(&ident, "overlap:"), add(&ident, la), add(&ident, ":"), add(&ident, lb), add(&ident, ":"), add_number(&ident, when, 0), add(&ident, ":");
                if (!ph.failed && ph.length >= 8) add_bytes(&ident, ph.data, 8);
                else ident.failed = true;
                add_time(&iso, when);
                json_list o = json_object(&pay);
                json_key(&o, "lanes");
                json_list a = json_array(&pay);
                json_key(&a, NULL), json_text(&pay, la);
                json_key(&a, NULL), json_text(&pay, lb);
                json_array_end(&a);
                json_put_text(&o, "paths", ps);
                json_put_text(&o, "time", iso.data ? iso.data : "");
                json_object_end(&o);
                if (ident.failed || pay.failed || iso.failed || ph.failed) c->oom = true, c->damaged = true;
                else feed_add(c, when, ident.data, "overlap", pay.data, 2);
                text_free(&ident), text_free(&pay), text_free(&iso), text_free(&ph);
            }
            text_free(&paths);
        } else if (is_aseen) {
            char aid[64], ev[160], when_s[32], end[8];
            uint64_t when = 0;
            bool ok = len(data) == length && store_kv_field(data, "id", aid, sizeof aid)
                      && store_kv_field(data, "event", ev, sizeof ev) && store_valid_seen_event(ev)
                      && store_kv_field(data, "time", when_s, sizeof when_s) && parse_u64_prefix(when_s, &when, NULL)
                      && store_kv_field(data, "end", end, sizeof end) && same(end, "yes");
            p_free(data);
            if (!ok) { feed_note_damage(c, "a feed record is damaged"); continue; }
            bool is_alert = false;
            for (const char *ap = ev; *ap; ap++) if (*ap == '~') { is_alert = true; break; }
            if (!is_alert && when > c->cursor) {
                char *seen_buf = copy("seen\n", 5);
                if (!seen_buf) { c->oom = true, c->damaged = true; break; }
                handle_seen(c, aid, ev, seen_buf, 5, when, false, 2);
            }
        } else if (is_gap) {
            feed_gap g = {0};
            char prev_s[32], res_s[32], sil_s[32] = {0}, end[8];
            bool ok = len(data) == length && store_kv_field(data, "lane", g.lane, sizeof g.lane) && address_ok(g.lane, false)
                      && store_kv_field(data, "session", g.session, sizeof g.session) && session_ok(g.session)
                      && store_kv_field(data, "prev", prev_s, sizeof prev_s) && parse_u64_prefix(prev_s, &g.prev_us, NULL)
                      && store_kv_field(data, "resumed", res_s, sizeof res_s) && parse_u64_prefix(res_s, &g.resumed_us, NULL)
                      && store_kv_field(data, "end", end, sizeof end) && same(end, "yes");
            (void)store_kv_field(data, "repository", g.repository, sizeof g.repository);
            if (store_kv_field(data, "silent_us", sil_s, sizeof sil_s)) (void)parse_u64_prefix(sil_s, &g.silent_us, NULL);
            p_free(data);
            if (!ok) { feed_note_damage(c, "a feed record is damaged"); continue; }
            feed_add_gap(c, &g);
        } else if (is_silent) {
            char sid[64], lane[72], sess[72], time_s[32], targ_s[4], end[8];
            uint64_t when = 0;
            bool ok = len(data) == length && store_kv_field(data, "id", sid, sizeof sid)
                      && store_kv_field(data, "lane", lane, sizeof lane) && address_ok(lane, false)
                      && store_kv_field(data, "session", sess, sizeof sess) && session_ok(sess)
                      && store_kv_field(data, "time", time_s, sizeof time_s) && parse_u64_prefix(time_s, &when, NULL)
                      && store_kv_field(data, "target", targ_s, sizeof targ_s) && (same(targ_s, "0") || same(targ_s, "1"))
                      && store_kv_field(data, "end", end, sizeof end) && same(end, "yes");
            p_free(data);
            if (!ok) { feed_note_damage(c, "a feed record is damaged"); continue; }
            emit_one_silent(c, sid, lane, sess, when, same(targ_s, "1"));
        }
    }
    /* Pass 2: .take.<kkkk>, .target, and .pending silence evaluation (now that .gap records and feed_entries are loaded). */
    bool pend_checked = false, pend_bounds_ok = false, pend_any_sess = true;
    uint64_t pend_min_sil = 0, pend_max_sil = 0;
    for (size_t i = 0; i < de.count && !c->oom; i++) {
        const char *nm = de.items[i].name;
        if (ends_with(nm, ".part") || same(nm, ".seeded") || same(nm, ".seeded2")) continue;
        size_t n = len(nm);
        bool is_target = n > 7 && same(nm + n - 7, ".target");
        bool is_pending = n > 8 && same(nm + n - 8, ".pending");
        const char *dot = nm;
        while (*dot && *dot != '.') dot++;
        bool is_take = *dot == '.' && starts(dot + 1, "take.") && len(dot + 6) == 4;
        if (!is_take && !is_target && !is_pending) continue;
        if (is_take) {
            char *id = copy(nm, (size_t)(dot - nm));
            const char *kkkk = dot + 6;
            uint64_t k_num = 0;
            if (!id) { c->oom = true, c->damaged = true; break; }
            if (c->feed_unseeded) {
                text post_nm = {0};
                add(&post_nm, id), add(&post_nm, ".post");
                bool is_live = !post_nm.failed && has_msg_name(c, post_nm.data);
                text_free(&post_nm);
                if (is_live) { p_free(id); continue; }
            }
            if (parse_u64_prefix(kkkk, &k_num, NULL)) {
                uint64_t end_mt = 0;
                if (find_job_step_mt(c, id, (unsigned)(k_num + 1), NULL, &end_mt) && end_mt <= c->cursor) {
                    p_free(id);
                    continue;
                }
            }
            char *data = NULL;
            size_t length = 0;
            if (read_feed_rel(c, nm, &data, &length))
                check_take_span(c, id, kkkk, data, length);
            p_free(id);
        } else if (is_pending) {
            char *id = copy(nm, n - 8);
            if (!id) { c->oom = true, c->damaged = true; break; }
            text tnm = {0}, e0_nm = {0};
            add(&tnm, id), add(&tnm, ".target");
            add(&e0_nm, id), add(&e0_nm, ".end.0000");
            uint64_t e0_mt = 0;
            bool has_target = !tnm.failed && find_feed_entry(c, tnm.data, NULL);
            bool skip_early = !e0_nm.failed && find_feed_entry(c, e0_nm.data, &e0_mt) && e0_mt <= c->cursor;
            text_free(&tnm), text_free(&e0_nm);
            if (!has_target && !skip_early) {
                bool skip_old = false;
                uint64_t id_us = 0;
                if (c->cursor > 0 && parse_id_us(id, &id_us) && id_us > 0) {
                    if (!pend_checked) {
                        pend_checked = true;
                        pend_bounds_ok = scan_preupgrade_sil_bounds(c, &pend_min_sil, &pend_max_sil);
                        pend_any_sess = !pend_bounds_ok || any_session_in_silence_window(c, pend_min_sil, pend_max_sil);
                    }
                    bool past_cur = (pend_max_sil <= UINT64_MAX - id_us && id_us + pend_max_sil <= c->cursor);
                    bool before_sil = (pend_min_sil > UINT64_MAX - id_us || id_us + pend_min_sil > c->clock_now);
                    if (pend_bounds_ok && !pend_any_sess && !any_gap_can_cross(c, pend_max_sil)
                        && (past_cur || before_sil) && !has_active_job_link(c, id, pend_max_sil))
                        skip_old = true;
                }
                if (!skip_old) check_pending_target(c, id);
            }
            p_free(id);
        } else {
            char *id = copy(nm, n - 7);
            if (!id) { c->oom = true, c->damaged = true; break; }
            uint64_t e0_mt = 0, sa_mt = 0;
            text e0_nm = {0}, sa_nm = {0}, l0_nm = {0};
            add(&e0_nm, id), add(&e0_nm, ".end.0000");
            add(&sa_nm, id), add(&sa_nm, ".seen_at");
            add(&l0_nm, id), add(&l0_nm, ".link.0000");
            bool skip_early = !e0_nm.failed && find_feed_entry(c, e0_nm.data, &e0_mt) && e0_mt <= c->cursor;
            if (!skip_early && !sa_nm.failed && find_feed_entry(c, sa_nm.data, &sa_mt) && sa_mt <= c->cursor
                && !l0_nm.failed && !has_msg_name(c, l0_nm.data))
                skip_early = true;
            text_free(&e0_nm), text_free(&sa_nm), text_free(&l0_nm);
            if (!skip_early && c->cursor > 0) {
                uint64_t id_us = 0;
                if (parse_id_us(id, &id_us) && id_us > 0) {
                    if (!pend_checked) {
                        pend_checked = true;
                        pend_bounds_ok = scan_preupgrade_sil_bounds(c, &pend_min_sil, &pend_max_sil);
                        pend_any_sess = !pend_bounds_ok || any_session_in_silence_window(c, pend_min_sil, pend_max_sil);
                    }
                    bool past_cur = (pend_max_sil <= UINT64_MAX - id_us && id_us + pend_max_sil <= c->cursor);
                    bool before_sil = (pend_min_sil > UINT64_MAX - id_us || id_us + pend_min_sil > c->clock_now);
                    if (pend_bounds_ok && !pend_any_sess && !any_gap_can_cross(c, pend_max_sil)
                        && (past_cur || before_sil) && !has_active_job_link(c, id, pend_max_sil))
                        skip_early = true;
                }
            }
            if (skip_early) { p_free(id); continue; }
            char *data = NULL;
            size_t length = 0;
            if (read_feed_rel(c, nm, &data, &length))
                check_target_silence(c, id, data, length);
            p_free(id);
        }
    }
}

/* Gap 9: recover taken-job links in a seeded store if change_job was interrupted at after-write
   before writing feed/<id>.take.<kkkk>. Normal links already have .take or .end in feed/ (0 reads). */
static void scan_unindexed_links(feed_ctx *c) {
    if (c->feed_unseeded) return;
    for (size_t i = 0; i < c->msg_count && !c->oom; i++) {
        const char *nm = c->msgs[i].name;
        const char *dot = nm;
        while (*dot && *dot != '.') dot++;
        if (*dot != '.' || !starts(dot + 1, "link.") || len(dot + 6) != 4) continue;
        char *id = copy(nm, (size_t)(dot - nm));
        const char *kkkk = dot + 6;
        uint64_t k_num = 0;
        if (!id || !parse_u64_prefix(kkkk, &k_num, NULL)) { p_free(id); continue; }
        text tk_nm = {0}, en_nm = {0};
        add(&tk_nm, id), add(&tk_nm, ".take."), add(&tk_nm, kkkk);
        add(&en_nm, id), add(&en_nm, ".end."), add(&en_nm, kkkk);
        bool indexed = (!tk_nm.failed && find_feed_entry(c, tk_nm.data, NULL))
                       || (!en_nm.failed && find_feed_entry(c, en_nm.data, NULL));
        text_free(&tk_nm), text_free(&en_nm);
        if (indexed) { p_free(id); continue; }
        char what[16] = {0}, by[72] = {0}, sess[72] = {0}, repo[40] = {0};
        uint64_t step_us = 0;
        bool found = false;
        if (read_msg_link_step(c, id, (unsigned)k_num, &step_us, what, sizeof what, by, sizeof by, sess, sizeof sess, repo, sizeof repo, &found)
            && found && same(what, "taken")) {
            uint64_t end_us = c->clock_now;
            text next_en = {0};
            add(&next_en, id), add(&next_en, ".end."), add_number(&next_en, k_num + 1, 4);
            uint64_t end_mt = 0;
            bool skip = false;
            if (!next_en.failed && find_feed_entry(c, next_en.data, &end_mt)) {
                if (end_mt <= c->cursor) skip = true;
                else if (!read_feed_when(c, next_en.data, &end_us, NULL, 0)) skip = true;
            } else {
                bool has_nl = false;
                uint64_t nl_us = 0;
                if (!read_msg_link_step(c, id, (unsigned)(k_num + 1), &nl_us, NULL, 0, NULL, 0, NULL, 0, NULL, 0, &has_nl)) skip = true;
                else if (has_nl) end_us = nl_us;
            }
            text_free(&next_en);
            if (!skip && end_us > c->cursor) {
                char proj[36] = {0};
                size_t pn = 0;
                while (by[pn] && by[pn] != '/' && pn + 1 < sizeof proj) proj[pn] = by[pn], pn++;
                uint64_t silent_us = 0;
                if (feed_silent_us(c, proj, &silent_us))
                    emit_silence_episodes(c, id, by, sess, repo, step_us, end_us, silent_us, false);
            }
        }
        p_free(id);
    }
}

/* Pre-upgrade compatibility: only when feed/ is unseeded, check taken jobs and targeted posts. */
static void scan_preupgrade_taken(feed_ctx *c) {
    if (!c->feed_unseeded) return;
    for (size_t i = 0; i < c->msg_count && !c->oom; i++) {
        const char *nm = c->msgs[i].name;
        const char *dot = nm;
        while (*dot && *dot != '.') dot++;
        if (!*dot || !same(dot + 1, "link.0000")) continue;
        size_t id_n = (size_t)(dot - nm);
        char *id = copy(nm, id_n);
        if (!id) { c->oom = true, c->damaged = true; break; }
        text post_nm = {0};
        add(&post_nm, id), add(&post_nm, ".post");
        bool live = !post_nm.failed && has_msg_name(c, post_nm.data);
        text_free(&post_nm);
        if (!live) { p_free(id); continue; }
        unsigned max_k = 0;
        while (max_k + 1 < MOST_LINKS) {
            text nxt = {0};
            add(&nxt, id), add(&nxt, ".link."), add_number(&nxt, max_k + 1, 4);
            bool has = !nxt.failed && has_msg_name(c, nxt.data);
            text_free(&nxt);
            if (!has) break;
            max_k++;
        }
        for (unsigned k = 0; k <= max_k && !c->oom; k += 2) {
            uint64_t end_mt = 0;
            bool has_end = false;
            text enm = {0};
            add(&enm, id), add(&enm, ".link."), add_number(&enm, k + 1, 4);
            has_end = !enm.failed && find_msg_entry(c, enm.data, &end_mt);
            text_free(&enm);
            if (has_end && end_mt <= c->cursor) continue;
            char what[16] = {0}, by[72] = {0}, sess[72] = {0}, repo[40] = {0};
            uint64_t step_us = 0, end_us = c->clock_now;
            bool found = false;
            if (read_msg_link_step(c, id, k, &step_us, what, sizeof what, by, sizeof by, sess, sizeof sess, repo, sizeof repo, &found)
                && found && same(what, "taken")) {
                if (has_end) {
                    bool found_e = false;
                    if (!read_msg_link_step(c, id, k + 1, &end_us, NULL, 0, NULL, 0, NULL, 0, NULL, 0, &found_e)) break;
                }
                if (end_us > c->cursor) {
                    char proj[36] = {0};
                    size_t pn = 0;
                    while (by[pn] && by[pn] != '/' && pn + 1 < sizeof proj) proj[pn] = by[pn], pn++;
                    uint64_t silent_us = 0;
                    if (feed_silent_us(c, proj, &silent_us))
                        emit_silence_episodes(c, id, by, sess, repo, step_us, end_us, silent_us, false);
                }
            }
        }
        p_free(id);
    }
}

static bool scan_preupgrade_sil_bounds(feed_ctx *c, uint64_t *min_out, uint64_t *max_out) {
    uint64_t def_sil = (uint64_t)PLACE_SILENT_DEFAULT * 60000000ull;
    *min_out = def_sil, *max_out = def_sil;
    if (c->here && c->here->found) {
        uint64_t hsil = c->here->silent_minutes * 60000000ull;
        if (hsil < *min_out) *min_out = hsil;
        if (hsil > *max_out) *max_out = hsil;
    }
    text sdir = {0};
    add(&sdir, c->folder), add(&sdir, "/silent");
    if (sdir.failed) { text_free(&sdir); c->oom = true, c->damaged = true; return false; }
    dir_entries sde = {0};
    p_result lr = p_list_times(sdir.data, dir_entries_cb, &sde);
    text_free(&sdir);
    if (lr == P_MISSING) { dir_entries_free(&sde); return true; }
    if (lr != P_OK || sde.failed) {
        dir_entries_free(&sde);
        feed_note_damage(c, lr == P_HELD ? FOLDER_HELD : "the silent settings cannot be read");
        return false;
    }
    bool ok = true;
    for (size_t i = 0; i < sde.count; i++) {
        const char *fn = sde.items[i].name;
        if (ends_with(fn, ".part")) continue;
        size_t plen = len(fn);
        if (plen == 0 || plen >= 36) continue;
        uint64_t sil = 0;
        if (!feed_silent_us(c, fn, &sil)) { ok = false; break; }
        if (sil < *min_out) *min_out = sil;
        if (sil > *max_out) *max_out = sil;
    }
    dir_entries_free(&sde);
    return ok;
}

static bool any_session_in_silence_window(feed_ctx *c, uint64_t min_sil, uint64_t max_sil) {
    if (c->cursor == 0) return true;
    text sdir = {0};
    add(&sdir, c->folder), add(&sdir, "/sessions");
    dir_entries sde = {0};
    p_result lr = sdir.failed ? P_FAILED : p_list_times(sdir.data, dir_entries_cb, &sde);
    text_free(&sdir);
    if (lr == P_MISSING) { dir_entries_free(&sde); return false; }
    if (lr != P_OK || sde.failed) { dir_entries_free(&sde); return true; }
    bool any = false;
    uint64_t win_max = (max_sil <= UINT64_MAX - FEED_OVERLAP_US) ? max_sil + FEED_OVERLAP_US : UINT64_MAX;
    for (size_t i = 0; i < sde.count; i++) {
        uint64_t mt = sde.items[i].mtime_us;
        bool above_cur = (win_max > UINT64_MAX - mt) || (mt + win_max > c->cursor);
        bool below_now = (min_sil <= UINT64_MAX - mt) && (mt + min_sil <= c->clock_now + (c->clock_now <= UINT64_MAX - FEED_OVERLAP_US ? FEED_OVERLAP_US : 0));
        if (above_cur && below_now) { any = true; break; }
    }
    dir_entries_free(&sde);
    return any;
}

enum { FEED_HEADER_BYTES = 4096 };

/* Pre-upgrade and mixed-writer compatibility: scan only unindexed live .post files (lacking both
   feed/<id>.target and feed/<id>.nt) using a bounded header-only read (<= 4096 bytes), skipping old
   posts when cursor > 0 and outside the threshold window. On a fully seeded store, 0 posts are unindexed. */
static void scan_preupgrade_targets(feed_ctx *c) {
    bool bounds_checked = false, bounds_ok = false, any_sess = true;
    uint64_t min_sil = 0, max_sil = 0;
    for (size_t i = 0; i < c->msg_count && !c->oom; i++) {
        const char *nm = c->msgs[i].name;
        size_t n = len(nm);
        if (n <= 5 || !same(nm + n - 5, ".post")) continue;
        char *id = copy(nm, n - 5);
        if (!id) { c->oom = true, c->damaged = true; break; }
        if (c->feed_count > 0) {
            text tnm = {0}, ntnm = {0};
            add(&tnm, id), add(&tnm, ".target");
            add(&ntnm, id), add(&ntnm, ".nt");
            bool already = (!tnm.failed && find_feed_entry(c, tnm.data, NULL))
                           || (!ntnm.failed && find_feed_entry(c, ntnm.data, NULL));
            text_free(&tnm), text_free(&ntnm);
            if (already) { p_free(id); continue; }
        }
        if (!bounds_checked) {
            bounds_checked = true;
            bounds_ok = scan_preupgrade_sil_bounds(c, &min_sil, &max_sil);
            any_sess = bounds_ok ? any_session_in_silence_window(c, min_sil, max_sil) : true;
        }
        if (bounds_ok && c->cursor > 0 && c->msgs[i].mtime_us <= c->cursor && !any_sess && !any_gap_can_cross(c, max_sil)) {
            uint64_t id_us = 0;
            if (parse_id_us(id, &id_us) && max_sil <= UINT64_MAX - id_us && id_us + max_sil <= c->cursor) {
                bool link_active = false;
                for (unsigned k = 0; k < MOST_LINKS; k++) {
                    text lnm = {0};
                    add(&lnm, id), add(&lnm, ".link."), add_number(&lnm, k, 4);
                    uint64_t lmt = 0;
                    bool has = !lnm.failed && find_msg_entry(c, lnm.data, &lmt);
                    text_free(&lnm);
                    if (!has) break;
                    if (max_sil > UINT64_MAX - lmt || lmt + max_sil > c->cursor) { link_active = true; break; }
                }
                if (!link_active) { p_free(id); continue; }
            }
        }
        char *data = NULL;
        size_t length = 0;
        p_result rr = c->msg_d ? p_dir_read_head(c->msg_d, nm, FEED_HEADER_BYTES, &data, &length) : P_MISSING;
        if (rr == P_MISSING) { p_free(id); continue; }
        if (rr != P_OK) { p_free(id); feed_note_damage(c, rr == P_HELD ? FOLDER_HELD : "a message cannot be read"); continue; }
        char to[72] = {0}, for_s[72] = {0}, repo[40] = {0}, kind[16] = {0}, time_s[32] = {0};
        uint64_t sent_us = 0;
        bool hdr_ok = truncate_post_headers(data, length);
        bool has_for = hdr_ok && store_kv_field(data, "for", for_s, sizeof for_s);
        bool has_to = hdr_ok && store_kv_field(data, "to", to, sizeof to);
        bool has_kind = hdr_ok && store_kv_field(data, "kind", kind, sizeof kind);
        bool has_time = hdr_ok && store_kv_field(data, "time", time_s, sizeof time_s);
        if (hdr_ok) (void)store_kv_field(data, "repository", repo, sizeof repo);
        p_free(data);
        if (!hdr_ok) { p_free(id); feed_note_damage(c, "a message is damaged"); continue; }
        if (has_for && *for_s && has_to && address_ok(to, false) && session_ok(for_s) && has_kind && *kind) {
            if (!parse_id_us(id, &sent_us)) {
                if (!has_time || !read_time(time_s, &sent_us)) sent_us = 0;
            }
            if (sent_us) check_target_silence_fields(c, id, to, for_s, repo, kind, sent_us);
        }
        p_free(id);
    }
}

static void scan_working_fallback(feed_ctx *c) {
    text dir = {0};
    add(&dir, c->folder), add(&dir, "/working");
    if (dir.failed) { c->oom = true, c->damaged = true; text_free(&dir); return; }
    dir_entries de = {0};
    p_result lr = p_list_times(dir.data, dir_entries_cb, &de);
    if (lr == P_MISSING) { text_free(&dir); dir_entries_free(&de); return; }
    if (lr != P_OK || de.failed) {
        feed_note_damage(c, lr == P_HELD ? FOLDER_HELD : "the working folder cannot be read");
        text_free(&dir); dir_entries_free(&de);
        return;
    }
    for (size_t i = 0; i < de.count && !c->oom; i++) {
        if (de.items[i].mtime_us <= c->cursor) continue;
        const char *nm = de.items[i].name;
        if (ends_with(nm, ".part")) continue;
        char lane[72] = {0};
        size_t n = len(nm);
        if (n >= sizeof lane) continue;
        for (size_t k = 0; k < n; k++) lane[k] = nm[k] == '+' ? '/' : nm[k];
        if (!address_ok(lane, false)) continue;
        text p = {0};
        add(&p, dir.data), add(&p, "/"), add(&p, nm);
        char *data = NULL;
        size_t length = 0;
        p_result rr = p.failed ? P_FAILED : p_read(p.data, MOST_FILE, &data, &length);
        text_free(&p);
        if (rr == P_MISSING) continue;
        if (rr != P_OK) { feed_note_damage(c, rr == P_HELD ? FOLDER_HELD : "a working record cannot be read"); continue; }
        uint64_t when = 0;
        const char *at = NULL;
        bool valid_w = len(data) == length && parse_u64_prefix(data, &when, &at) && at && *at == '\n';
        const char *end = NULL;
        if (valid_w) {
            at++;
            end = at;
            while (*end && *end != '\n') end++;
            if (*end != '\n' || end[1] != '\0') valid_w = false;
        }
        if (valid_w) {
            if (when > c->cursor) {
                text ident = {0}, pay = {0}, iso = {0}, paths = {0}, ph = {0};
                add_bytes(&paths, at, (size_t)(end - at));
                const char *ps = paths.data ? paths.data : "";
                add_sha256_hex(&ph, ps, len(ps));
                add(&ident, "working:"), add(&ident, lane), add(&ident, ":"), add_number(&ident, when, 0), add(&ident, ":");
                if (!ph.failed && ph.length >= 8) add_bytes(&ident, ph.data, 8);
                else ident.failed = true;
                add_time(&iso, when);
                json_list o = json_object(&pay);
                json_put_text(&o, "lane", lane);
                json_put_text(&o, "paths", ps);
                json_put_text(&o, "time", iso.data ? iso.data : "");
                json_object_end(&o);
                if (ident.failed || pay.failed || iso.failed || paths.failed || ph.failed) c->oom = true, c->damaged = true;
                else feed_add(c, when, ident.data, "working", pay.data, 2);
                text_free(&ident), text_free(&pay), text_free(&iso), text_free(&paths), text_free(&ph);
            }
        } else {
            feed_note_damage(c, "a working record is damaged");
        }
        p_free(data);
    }
    text_free(&dir);
    dir_entries_free(&de);
}

static bool valid_month(const char *s) {
    if (len(s) != 7 || s[4] != '-') return false;
    for (int i = 0; i < 7; i++)
        if (i != 4 && (s[i] < '0' || s[i] > '9')) return false;
    int m = (s[5] - '0') * 10 + (s[6] - '0');
    return m >= 1 && m <= 12;
}

static void scan_archive_dir(feed_ctx *c) {
    p_dir *root = NULL;
    p_result ar = p_dir_open(c->folder, "archive", &root);
    if (ar == P_MISSING) return;
    if (ar != P_OK) {
        feed_note_damage(c, ar == P_HELD ? FOLDER_HELD : "the archive folder is not a real directory");
        return;
    }
    dir_entries months = {0};
    p_result mlr = p_dir_list_times(root, dir_entries_cb, &months);
    p_dir_close(root);
    if (mlr != P_OK || months.failed) {
        feed_note_damage(c, mlr == P_HELD ? FOLDER_HELD : "the archive folder cannot be read");
        dir_entries_free(&months);
        return;
    }
    for (size_t mi = 0; mi < months.count && !c->oom; mi++) {
        const char *mon = months.items[mi].name;
        if (!valid_month(mon)) continue;
        text rel = {0};
        add(&rel, "archive/"), add(&rel, mon);
        p_dir *mdir = NULL;
        p_result mr = rel.failed ? P_FAILED : p_dir_open(c->folder, rel.data, &mdir);
        text_free(&rel);
        if (mr == P_MISSING) continue;
        if (mr != P_OK) {
            feed_note_damage(c, mr == P_HELD ? FOLDER_HELD : "the archive folder is not a real directory");
            continue;
        }
        dir_entries files = {0};
        p_result flr = p_dir_list_times(mdir, dir_entries_cb, &files);
        if (flr != P_OK || files.failed) {
            feed_note_damage(c, flr == P_HELD ? FOLDER_HELD : "the archive month cannot be read");
        } else {
            for (size_t fi = 0; fi < files.count && !c->oom; fi++)
                scan_message_entry(c, files.items[fi].name, files.items[fi].mtime_us, false, mdir);
        }
        dir_entries_free(&files);
        p_dir_close(mdir);
    }
    dir_entries_free(&months);
}

static bool cmp_by_id(const feed_change *a, const feed_change *b) {
    int cmp = compare(a->identity, b->identity);
    if (cmp != 0) return cmp < 0;
    if (a->priority != b->priority) return a->priority > b->priority;
    return a->time_us < b->time_us;
}

static bool cmp_by_time(const feed_change *a, const feed_change *b) {
    if (a->time_us != b->time_us) return a->time_us < b->time_us;
    return compare(a->identity, b->identity) < 0;
}

static void heapsort_changes(feed_change *items, size_t count, bool (*lt)(const feed_change *, const feed_change *)) {
    if (count < 2) return;
    for (size_t start = count / 2; start > 0; start--) {
        size_t root = start - 1;
        for (;;) {
            size_t child = root * 2 + 1;
            if (child >= count) break;
            if (child + 1 < count && lt(&items[child], &items[child + 1])) child++;
            if (!lt(&items[root], &items[child])) break;
            feed_change tmp = items[root]; items[root] = items[child]; items[child] = tmp;
            root = child;
        }
    }
    for (size_t end = count - 1; end > 0; end--) {
        feed_change tmp = items[0]; items[0] = items[end]; items[end] = tmp;
        size_t root = 0;
        for (;;) {
            size_t child = root * 2 + 1;
            if (child >= end) break;
            if (child + 1 < end && lt(&items[child], &items[child + 1])) child++;
            if (!lt(&items[root], &items[child])) break;
            feed_change t2 = items[root]; items[root] = items[child]; items[child] = t2;
            root = child;
        }
    }
}

static void dedup_and_sort_changes(feed_ctx *c) {
    if (c->count > 1) {
        heapsort_changes(c->items, c->count, cmp_by_id);
        size_t out = 1;
        for (size_t i = 1; i < c->count; i++) {
            if (same(c->items[i].identity, c->items[out - 1].identity)) {
                p_free(c->items[i].identity);
                p_free(c->items[i].kind);
                p_free(c->items[i].payload_json);
            } else {
                c->items[out++] = c->items[i];
            }
        }
        c->count = out;
    }
    heapsort_changes(c->items, c->count, cmp_by_time);
}

void feed_result_free(feed_result *r) {
    text_free(&r->changes_json);
    text_free(&r->text_lines);
    *r = (feed_result){0};
}

#ifdef HELIO_TEST_HOOKS
static void (*feed_pause_fn)(void *, const char *);
static void *feed_pause_user;

void feed_pauses(void (*pause)(void *, const char *), void *user) {
    feed_pause_fn = pause;
    feed_pause_user = user;
}
#endif

s_result feed_collect(const char *store_folder, const place *here, uint64_t cursor, uint64_t clock_now, bool json, feed_result *out) {
    *out = (feed_result){.next = cursor};
    feed_ctx c = {.folder = store_folder, .here = here, .cursor = cursor, .clock_now = clock_now};

    p_dir *msg_d = NULL;
    p_result mlr = p_dir_open(store_folder, "messages", &msg_d);
    if (mlr == P_MISSING) {
        out->damaged = true, out->why = "this folder is not a Heliograph store";
        return S_DAMAGED;
    }
    dir_entries msgs = {0};
    if (mlr == P_OK) {
        mlr = p_dir_list_times(msg_d, dir_entries_cb, &msgs);
    }
    if (mlr != P_OK || msgs.failed) {
        if (msg_d) p_dir_close(msg_d), msg_d = NULL;
        dir_entries_free(&msgs);
        feed_note_damage(&c, mlr == P_HELD ? FOLDER_HELD : "the store cannot be read");
    } else {
        c.msg_d = msg_d;
        sort_dir_entries(msgs.items, msgs.count);
        c.msgs = msgs.items;
        c.msg_count = msgs.count;
    }
    open_feed_dir(&c);
    if (c.msg_d) {
#ifdef HELIO_TEST_HOOKS
        if (feed_pause_fn) feed_pause_fn(feed_pause_user, "after-feed-list");
#endif
        for (size_t i = 0; i < msgs.count && !c.oom; i++)
            scan_message_entry(&c, msgs.items[i].name, msgs.items[i].mtime_us, true, NULL);
    }

    if (!c.oom) scan_feed_dir(&c);
    if (!c.oom) scan_unindexed_links(&c);
    if (!c.oom) scan_preupgrade_taken(&c);
    if (!c.oom) scan_preupgrade_targets(&c);
    if (!c.oom) scan_working_fallback(&c);
    if (!c.oom) scan_archive_dir(&c);
    dir_entries_free(&msgs);
    c.msgs = NULL, c.msg_count = 0;

    dedup_and_sort_changes(&c);
    uint64_t newest = 0;
    for (size_t i = 0; i < c.count; i++) {
        const feed_change *ch = &c.items[i];
        if (ch->time_us > newest) newest = ch->time_us;
        if (json) {
            if (out->changes_json.length) add(&out->changes_json, ",");
            json_list o = json_object(&out->changes_json);
            json_put_text(&o, "identity", ch->identity);
            json_put_text(&o, "kind", ch->kind);
            json_put_number(&o, "time", ch->time_us);
            json_key(&o, "payload"), add(&out->changes_json, ch->payload_json);
            json_object_end(&o);
        } else {
            text iso = {0};
            add_time(&iso, ch->time_us);
            add(&out->text_lines, iso.data ? iso.data : ""), add(&out->text_lines, "  ");
            add(&out->text_lines, ch->kind), add(&out->text_lines, "  "), add(&out->text_lines, ch->identity), add(&out->text_lines, "\n");
            if (iso.failed) c.oom = true;
            text_free(&iso);
        }
    }
    out->count = c.count;
    out->damaged = c.damaged || c.oom || out->changes_json.failed || out->text_lines.failed;
    out->why = c.oom || out->changes_json.failed || out->text_lines.failed ? "out of memory" : c.why;
    /* Retry-safe cursor: never advance next on partial failure or empty read; on healthy non-empty read,
       set next = newest > 120s ? newest - 120s : 0. */
    if (out->damaged || c.count == 0) out->next = cursor;
    else out->next = newest > FEED_OVERLAP_US ? newest - FEED_OVERLAP_US : 0;
    feed_ctx_free(&c);
    if (out->damaged) return S_DAMAGED;
    return out->count ? S_OK : S_NOTHING;
}
