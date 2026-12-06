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

static bool kv_field(const char *data, const char *key, char *out, size_t room) {
    size_t kn = len(key);
    const char *p = data;
    while (*p) {
        const char *nl = p;
        while (*nl && *nl != '\n') nl++;
        size_t ln = (size_t)(nl - p);
        if (ln >= kn + 2 && bytes_eq(p, key, kn) && p[kn] == ':' && p[kn + 1] == ' ') {
            size_t vn = ln - (kn + 2);
            if (vn >= room) return false;
            memcpy(out, p + kn + 2, vn);
            out[vn] = 0;
            return true;
        }
        p = *nl ? nl + 1 : nl;
    }
    return false;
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
    uint64_t time_us;
    char *identity;
    char *kind;
    char *payload_json;
    bool from_live;
} feed_change;

typedef struct {
    const char *folder;
    const place *here;
    uint64_t cursor;
    uint64_t clock_now;
    feed_change *items;
    size_t count, cap;
    session_info *sessions;
    size_t session_count, session_cap;
    bool sessions_loaded;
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
    p_free(c->items);
    p_free(c->sessions);
}

static bool feed_add(feed_ctx *c, uint64_t time_us, const char *identity, const char *kind, const char *payload_json, bool from_live) {
    for (size_t i = 0; i < c->count; i++) {
        if (same(c->items[i].identity, identity)) {
            if (from_live && !c->items[i].from_live) {
                char *np = copy(payload_json, len(payload_json));
                if (!np) { c->oom = true, c->damaged = true; return false; }
                p_free(c->items[i].payload_json);
                c->items[i].payload_json = np;
                c->items[i].time_us = time_us;
                c->items[i].from_live = true;
            }
            return true;
        }
    }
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
    c->items[c->count++] = (feed_change){.time_us = time_us, .identity = id_dup, .kind = k_dup, .payload_json = p_dup, .from_live = from_live};
    return true;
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

static void ensure_sessions(feed_ctx *c) {
    if (c->sessions_loaded) return;
    c->sessions_loaded = true;
    store s = {.folder = c->folder};
    p_result r = place_each_session(&s, load_session_cb, c);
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
    ensure_sessions(c);
    for (size_t i = 0; i < c->session_count; i++) {
        if (same(c->sessions[i].lane, lane) && *c->sessions[i].session && hash32_eq(c->sessions[i].session, h32)) {
            memcpy(out, c->sessions[i].session, len(c->sessions[i].session) + 1);
            return;
        }
    }
    memcpy(out, h32, 33);
}

static uint64_t combine_event_time(uint64_t parsed_us, uint64_t mtime_us, uint64_t cursor, bool from_live) {
    if (!from_live) return parsed_us;
    if (parsed_us / 1000000ull == mtime_us / 1000000ull) return mtime_us;
    return parsed_us > cursor ? parsed_us : mtime_us;
}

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
        else feed_add(c, event_us, ident.data, "post", pay.data, from_live);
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
    if (len(data) != length) { p_free(data); feed_note_damage(c, "a step of this job is damaged"); return; }
    char what[16], by[72], session[72], when[24], end[8];
    uint64_t step_us = 0;
    bool ok = kv_field(data, "state", what, sizeof what) && kv_field(data, "by", by, sizeof by) && address_ok(by, false)
              && kv_field(data, "session", session, sizeof session) && session_ok(session)
              && kv_field(data, "time", when, sizeof when) && read_time(when, &step_us)
              && kv_field(data, "end", end, sizeof end) && same(end, "yes")
              && (same(what, "taken") || same(what, "released") || same(what, "done") || same(what, "refused"));
    p_free(data);
    if (!ok) { feed_note_damage(c, "a step of this job is damaged"); return; }
    uint64_t event_us = combine_event_time(step_us, mtime_us, c->cursor, from_live);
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
        json_object_end(&o);
        if (ident.failed || pay.failed) c->oom = true, c->damaged = true;
        else feed_add(c, event_us, ident.data, "step", pay.data, from_live);
        text_free(&ident), text_free(&pay);
    }
}

static void handle_landed(feed_ctx *c, const char *id, const char *commit, char *data, size_t length, uint64_t mtime_us, bool from_live) {
    char by[72], when[24], session[72];
    uint64_t landed_us = 0;
    bool ok = store_parse_landed_payload(data, length, commit, by, when, session) && read_time(when, &landed_us);
    p_free(data);
    if (!ok) { feed_note_damage(c, "a landed mark is damaged"); return; }
    uint64_t event_us = combine_event_time(landed_us, mtime_us, c->cursor, from_live);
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
        else feed_add(c, event_us, ident.data, "landed", pay.data, from_live);
        text_free(&ident), text_free(&pay);
    }
}

static void handle_seen(feed_ctx *c, const char *id, const char *ev, char *data, size_t length, uint64_t mtime_us, bool from_live) {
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
    else feed_add(c, mtime_us, ident.data, "seen", pay.data, from_live);
    text_free(&ident), text_free(&pay);
}

static void scan_message_entry(feed_ctx *c, const char *name, uint64_t mtime_us, bool from_live, p_dir *arch_dir) {
    if (starts(name, "key.")) return;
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
    bool is_seen = from_live && starts(ev, "seen.");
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
        if (mtime_us <= c->cursor) { p_free(id); return; }
    }

    char *data = NULL;
    size_t length = 0;
    p_result rr;
    if (from_live) {
        text p = {0};
        add(&p, c->folder), add(&p, "/messages/"), add(&p, name);
        rr = p.failed ? P_FAILED : p_read(p.data, MOST_FILE, &data, &length);
        text_free(&p);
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
    else handle_seen(c, id, ev, data, length, mtime_us, from_live);
    p_free(id);
}

static void check_taken_silence(feed_ctx *c, const char *id, char *data, size_t length) {
    if (len(data) != length) { p_free(data); feed_note_damage(c, "a feed record is damaged"); return; }
    char by[72], sess[72], repo[40] = {0}, when_s[32], end[8];
    uint64_t when_us = 0;
    bool ok = kv_field(data, "by", by, sizeof by) && address_ok(by, false)
              && kv_field(data, "session", sess, sizeof sess) && session_ok(sess)
              && kv_field(data, "when", when_s, sizeof when_s) && parse_u64_prefix(when_s, &when_us, NULL)
              && kv_field(data, "end", end, sizeof end) && same(end, "yes");
    (void)kv_field(data, "repository", repo, sizeof repo);
    p_free(data);
    if (!ok) { feed_note_damage(c, "a feed record is damaged"); return; }
    ensure_sessions(c);
    char proj[36] = {0};
    size_t pn = 0;
    while (by[pn] && by[pn] != '/' && pn + 1 < sizeof proj) proj[pn] = by[pn], pn++;
    store s = {.folder = c->folder};
    uint64_t silent_us = (uint64_t)PLACE_SILENT_DEFAULT * 60000000ull;
    if (place_silent_us(&s, c->here, proj, &silent_us) != P_OK) {
        feed_note_damage(c, "the project's silent threshold is damaged");
        return;
    }
    uint64_t last = when_us;
    for (size_t i = 0; i < c->session_count; i++) {
        const session_info *si = &c->sessions[i];
        if (!same(si->lane, by)) continue;
        if (*sess && !same(si->session, sess)) continue;
        uint64_t sw = place_session_repo_when(si, repo);
        if (sw > last) last = sw;
    }
    uint64_t silent_at = last + silent_us;
    if (silent_at > c->cursor && silent_at <= c->clock_now) {
        text ident = {0}, pay = {0}, iso = {0};
        add(&ident, "silent:"), add(&ident, id), add(&ident, ":"), add_number(&ident, silent_at, 0);
        add_time(&iso, silent_at);
        json_list o = json_object(&pay);
        json_put_text(&o, "id", id);
        json_put_text(&o, "lane", by);
        json_put_text(&o, "session", sess);
        json_put_text(&o, "time", iso.data ? iso.data : "");
        json_put_bool(&o, "target", false);
        json_object_end(&o);
        if (ident.failed || pay.failed || iso.failed) c->oom = true, c->damaged = true;
        else feed_add(c, silent_at, ident.data, "silent", pay.data, true);
        text_free(&ident), text_free(&pay), text_free(&iso);
    }
}

static void check_target_silence(feed_ctx *c, const char *id, char *data, size_t length) {
    if (len(data) != length) { p_free(data); feed_note_damage(c, "a feed record is damaged"); return; }
    char to[72], for_s[72], kind[16], time_s[32], end[8];
    uint64_t sent_us = 0;
    bool ok = kv_field(data, "to", to, sizeof to) && address_ok(to, false)
              && kv_field(data, "for", for_s, sizeof for_s) && *for_s && session_ok(for_s)
              && kv_field(data, "kind", kind, sizeof kind)
              && kv_field(data, "time", time_s, sizeof time_s) && parse_u64_prefix(time_s, &sent_us, NULL)
              && kv_field(data, "end", end, sizeof end) && same(end, "yes");
    p_free(data);
    if (!ok) { feed_note_damage(c, "a feed record is damaged"); return; }
    store s = {0};
    if (store_open(&s, c->folder) != S_OK) { store_close(&s); feed_note_damage(c, s.why); return; }
    message m = {0};
    s_result mr = store_message_live(&s, id, &m);
    if (mr == S_REFUSED) { message_free(&m); store_close(&s); return; } /* archived */
    if (mr != S_OK) { message_free(&m); store_close(&s); feed_note_damage(c, s.why); return; }
    uint64_t since = sent_us;
    bool active = true;
    if (is_job(&m)) {
        job now = {0};
        s_result jr = store_job(&s, &m, &now);
        if (jr != S_OK || now.state != OPEN) active = false;
        else if (now.links > 0) since = now.when;
    } else {
        bool target_seen = false;
        if (store_message_seen(&s, &m, (actor){.lane = to, .session = for_s}, &target_seen) != S_OK) {
            feed_note_damage(c, s.why);
            active = false;
        } else if (target_seen) active = false;
    }
    message_free(&m);
    if (active) {
        ensure_sessions(c);
        char proj[36] = {0};
        size_t pn = 0;
        while (to[pn] && to[pn] != '/' && pn + 1 < sizeof proj) proj[pn] = to[pn], pn++;
        uint64_t silent_us = (uint64_t)PLACE_SILENT_DEFAULT * 60000000ull;
        if (place_silent_us(&s, c->here, proj, &silent_us) != P_OK) {
            feed_note_damage(c, "the project's silent threshold is damaged");
        } else {
            uint64_t last = since;
            for (size_t i = 0; i < c->session_count; i++) {
                const session_info *si = &c->sessions[i];
                if (same(si->lane, to) && same(si->session, for_s)) {
                    uint64_t sw = place_session_repo_when(si, "");
                    if (sw > last) last = sw;
                }
            }
            uint64_t silent_at = last + silent_us;
            if (silent_at > c->cursor && silent_at <= c->clock_now) {
                text ident = {0}, pay = {0}, iso = {0};
                add(&ident, "silent:"), add(&ident, id), add(&ident, ":"), add_number(&ident, silent_at, 0);
                add_time(&iso, silent_at);
                json_list o = json_object(&pay);
                json_put_text(&o, "id", id);
                json_put_text(&o, "lane", to);
                json_put_text(&o, "session", for_s);
                json_put_text(&o, "time", iso.data ? iso.data : "");
                json_put_bool(&o, "target", true);
                json_object_end(&o);
                if (ident.failed || pay.failed || iso.failed) c->oom = true, c->damaged = true;
                else feed_add(c, silent_at, ident.data, "silent", pay.data, true);
                text_free(&ident), text_free(&pay), text_free(&iso);
            }
        }
    }
    store_close(&s);
}

static void scan_feed_dir(feed_ctx *c) {
    text dir = {0};
    add(&dir, c->folder), add(&dir, "/feed");
    if (dir.failed) { c->oom = true, c->damaged = true; text_free(&dir); return; }
    dir_entries de = {0};
    p_result lr = p_list_times(dir.data, dir_entries_cb, &de);
    if (lr == P_MISSING) { text_free(&dir); dir_entries_free(&de); return; }
    if (lr != P_OK || de.failed) {
        feed_note_damage(c, lr == P_HELD ? FOLDER_HELD : "the feed folder cannot be read");
        text_free(&dir); dir_entries_free(&de);
        return;
    }
    for (size_t i = 0; i < de.count && !c->oom; i++) {
        const char *nm = de.items[i].name;
        uint64_t mt = de.items[i].mtime_us;
        size_t n = len(nm);
        bool is_work = n > 8 && same(nm + n - 8, ".working");
        bool is_ov = n > 8 && same(nm + n - 8, ".overlap");
        bool is_aseen = n > 6 && same(nm + n - 6, ".aseen");
        bool is_taken = n > 6 && same(nm + n - 6, ".taken");
        bool is_target = n > 7 && same(nm + n - 7, ".target");
        if (!is_work && !is_ov && !is_aseen && !is_taken && !is_target) continue;
        if (is_work || is_ov || is_aseen) {
            uint64_t when = 0;
            bool have_w = parse_u64_prefix(nm, &when, NULL);
            if (mt <= c->cursor && (!have_w || when <= c->cursor)) continue;
        }
        text p = {0};
        add(&p, dir.data), add(&p, "/"), add(&p, nm);
        char *data = NULL;
        size_t length = 0;
        p_result rr = p.failed ? P_FAILED : p_read(p.data, MOST_FILE, &data, &length);
        text_free(&p);
        if (rr == P_MISSING) continue;
        if (rr != P_OK) { feed_note_damage(c, rr == P_HELD ? FOLDER_HELD : "a feed record cannot be read"); continue; }
        if (is_work) {
            char lane[72], when_s[32], end[8];
            text paths = {0};
            uint64_t when = 0;
            bool ok = len(data) == length && kv_field(data, "lane", lane, sizeof lane) && address_ok(lane, false)
                      && kv_field(data, "time", when_s, sizeof when_s) && parse_u64_prefix(when_s, &when, NULL)
                      && kv_field_text(data, "paths", &paths) && kv_field(data, "end", end, sizeof end) && same(end, "yes");
            p_free(data);
            if (!ok) { text_free(&paths); feed_note_damage(c, "a feed record is damaged"); continue; }
            if (when > c->cursor) {
                text ident = {0}, pay = {0}, iso = {0};
                add(&ident, "working:"), add(&ident, lane), add(&ident, ":"), add_number(&ident, when, 0);
                add_time(&iso, when);
                json_list o = json_object(&pay);
                json_put_text(&o, "lane", lane);
                json_put_text(&o, "paths", paths.data ? paths.data : "");
                json_put_text(&o, "time", iso.data ? iso.data : "");
                json_object_end(&o);
                if (ident.failed || pay.failed || iso.failed) c->oom = true, c->damaged = true;
                else feed_add(c, when, ident.data, "working", pay.data, true);
                text_free(&ident), text_free(&pay), text_free(&iso);
            }
            text_free(&paths);
        } else if (is_ov) {
            char la[72], lb[72], when_s[32], end[8];
            text paths = {0};
            uint64_t when = 0;
            bool ok = len(data) == length && kv_field(data, "lane_a", la, sizeof la) && address_ok(la, false)
                      && kv_field(data, "lane_b", lb, sizeof lb) && address_ok(lb, false)
                      && kv_field(data, "time", when_s, sizeof when_s) && parse_u64_prefix(when_s, &when, NULL)
                      && kv_field_text(data, "paths", &paths) && kv_field(data, "end", end, sizeof end) && same(end, "yes");
            p_free(data);
            if (!ok) { text_free(&paths); feed_note_damage(c, "a feed record is damaged"); continue; }
            if (when > c->cursor) {
                text ident = {0}, pay = {0}, iso = {0};
                add(&ident, "overlap:"), add(&ident, la), add(&ident, ":"), add(&ident, lb), add(&ident, ":"), add_number(&ident, when, 0);
                add_time(&iso, when);
                json_list o = json_object(&pay);
                json_key(&o, "lanes");
                json_list a = json_array(&pay);
                json_key(&a, NULL), json_text(&pay, la);
                json_key(&a, NULL), json_text(&pay, lb);
                json_array_end(&a);
                json_put_text(&o, "paths", paths.data ? paths.data : "");
                json_put_text(&o, "time", iso.data ? iso.data : "");
                json_object_end(&o);
                if (ident.failed || pay.failed || iso.failed) c->oom = true, c->damaged = true;
                else feed_add(c, when, ident.data, "overlap", pay.data, true);
                text_free(&ident), text_free(&pay), text_free(&iso);
            }
            text_free(&paths);
        } else if (is_aseen) {
            char aid[64], ev[160], when_s[32], end[8];
            uint64_t when = 0;
            bool ok = len(data) == length && kv_field(data, "id", aid, sizeof aid)
                      && kv_field(data, "event", ev, sizeof ev) && store_valid_seen_event(ev)
                      && kv_field(data, "time", when_s, sizeof when_s) && parse_u64_prefix(when_s, &when, NULL)
                      && kv_field(data, "end", end, sizeof end) && same(end, "yes");
            p_free(data);
            if (!ok) { feed_note_damage(c, "a feed record is damaged"); continue; }
            if (when > c->cursor) {
                char *seen_buf = copy("seen\n", 5);
                if (!seen_buf) { c->oom = true, c->damaged = true; break; }
                handle_seen(c, aid, ev, seen_buf, 5, when, false);
            }
        } else if (is_taken) {
            char *id = copy(nm, n - 6);
            if (!id) { p_free(data); c->oom = true, c->damaged = true; break; }
            check_taken_silence(c, id, data, length);
            p_free(id);
        } else {
            char *id = copy(nm, n - 7);
            if (!id) { p_free(data); c->oom = true, c->damaged = true; break; }
            check_target_silence(c, id, data, length);
            p_free(id);
        }
    }
    text_free(&dir);
    dir_entries_free(&de);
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
        if (len(data) == length && parse_u64_prefix(data, &when, &at) && at && *at == '\n') {
            at++;
            const char *end = at;
            while (*end && *end != '\n') end++;
            if (when > c->cursor) {
                text ident = {0}, pay = {0}, iso = {0}, paths = {0};
                add_bytes(&paths, at, (size_t)(end - at));
                add(&ident, "working:"), add(&ident, lane), add(&ident, ":"), add_number(&ident, when, 0);
                add_time(&iso, when);
                json_list o = json_object(&pay);
                json_put_text(&o, "lane", lane);
                json_put_text(&o, "paths", paths.data ? paths.data : "");
                json_put_text(&o, "time", iso.data ? iso.data : "");
                json_object_end(&o);
                if (ident.failed || pay.failed || iso.failed || paths.failed) c->oom = true, c->damaged = true;
                else feed_add(c, when, ident.data, "working", pay.data, true);
                text_free(&ident), text_free(&pay), text_free(&iso), text_free(&paths);
            }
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

static void sort_changes(feed_change *items, size_t count) {
    for (size_t i = 1; i < count; i++) {
        feed_change cur = items[i];
        size_t j = i;
        while (j > 0) {
            const feed_change *prev = &items[j - 1];
            bool after = prev->time_us > cur.time_us || (prev->time_us == cur.time_us && compare(prev->identity, cur.identity) > 0);
            if (!after) break;
            items[j] = items[j - 1];
            j--;
        }
        items[j] = cur;
    }
}

void feed_result_free(feed_result *r) {
    text_free(&r->changes_json);
    text_free(&r->text_lines);
    *r = (feed_result){0};
}

s_result feed_collect(const char *store_folder, const place *here, uint64_t cursor, uint64_t clock_now, bool json, feed_result *out) {
    *out = (feed_result){.next = cursor};
    feed_ctx c = {.folder = store_folder, .here = here, .cursor = cursor, .clock_now = clock_now};

    text msg_dir = {0};
    add(&msg_dir, store_folder), add(&msg_dir, "/messages");
    if (msg_dir.failed) { text_free(&msg_dir); out->damaged = true, out->why = "out of memory"; return S_DAMAGED; }
    dir_entries msgs = {0};
    p_result mlr = p_list_times(msg_dir.data, dir_entries_cb, &msgs);
    text_free(&msg_dir);
    if (mlr == P_MISSING) {
        dir_entries_free(&msgs);
        out->damaged = true, out->why = "this folder is not a Heliograph store";
        return S_DAMAGED;
    }
    if (mlr != P_OK || msgs.failed) {
        dir_entries_free(&msgs);
        out->damaged = true, out->why = mlr == P_HELD ? FOLDER_HELD : "the store cannot be read";
        return S_DAMAGED;
    }
    for (size_t i = 0; i < msgs.count && !c.oom; i++)
        scan_message_entry(&c, msgs.items[i].name, msgs.items[i].mtime_us, true, NULL);
    dir_entries_free(&msgs);

    if (!c.oom) scan_feed_dir(&c);
    if (!c.oom) scan_working_fallback(&c);
    if (!c.oom) scan_archive_dir(&c);

    sort_changes(c.items, c.count);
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
    /* Retry-safe cursor: never advance next on partial failure or empty read; on healthy non-empty read,
       set next = newest > 120s ? newest - 120s : 0. */
    if (c.damaged || c.oom || c.count == 0) out->next = cursor;
    else out->next = newest > FEED_OVERLAP_US ? newest - FEED_OVERLAP_US : 0;
    out->damaged = c.damaged || c.oom || out->changes_json.failed || out->text_lines.failed;
    out->why = c.oom || out->changes_json.failed || out->text_lines.failed ? "out of memory" : c.why;
    feed_ctx_free(&c);
    if (out->damaged) return S_DAMAGED;
    return out->count ? S_OK : S_NOTHING;
}
