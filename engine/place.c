#include "place.h"

enum { MOST_SESSION_FILE = 2048, MOST_CAS_ATTEMPTS = 64 };

static bool take_word(char *to, size_t room, const char **at) {
    while (**at == ' ') ++*at;
    size_t n = 0;
    while (**at && **at != ' ' && **at != '\n' && **at != '\r') {
        if (n + 1 >= room) return false;
        to[n++] = *(*at)++;
    }
    to[n] = 0;
    return n > 0;
}

static bool line_end(const char *at) {
    while (*at == ' ' || *at == '\r') at++;
    return !*at || *at == '\n';
}

static const char *next_line(const char *at) {
    while (*at && *at != '\n') at++;
    return *at ? at + 1 : at;
}

bool place_pair_ok(const char *project, const char *lane) {
    if (!project || !*project || !lane || !*lane) return false;
    text whole = {0};
    add(&whole, project), add(&whole, "/"), add(&whole, lane);
    bool good = !whole.failed && address_ok(whole.data, false);
    text_free(&whole);
    return good;
}

static bool pair_ok(const char *project, const char *lane) {
    return place_pair_ok(project, lane);
}

static void copy_str(char *to, size_t room, const char *from) {
    if (!room) return;
    size_t i = 0;
    if (from)
        while (i + 1 < room && from[i]) to[i] = from[i], i++;
    to[i] = 0;
}

static const uint64_t MAX_SILENT_MINUTES = (~(uint64_t)0) / 60000000ull;

#if !defined(HELIO_WIRING)
#error "the build defines HELIO_WIRING"
#endif

static bool parse_u64(const char *s, size_t n, uint64_t *out) {
    if (!n) return false;
    uint64_t v = 0;
    for (size_t i = 0; i < n; i++) {
        if (s[i] < '0' || s[i] > '9') return false;
        uint64_t d = (uint64_t)(s[i] - '0');
        if (v > (UINT64_MAX - d) / 10) return false;
        v = v * 10 + d;
    }
    *out = v;
    return true;
}

static bool parse_wiring(const char *s, size_t n, uint64_t *out) {
    uint64_t v = 0;
    if (!s || !parse_u64(s, n, &v) || v < 1 || v > (uint64_t)HELIO_WIRING) return false;
    *out = v;
    return true;
}

static bool parse_silent_minutes(const char *word, uint64_t *out) {
    if (!word || !*word) return false;
    uint64_t v = 0;
    for (const char *c = word; *c; c++) {
        if (*c < '0' || *c > '9') return false;
        uint64_t d = (uint64_t)(*c - '0');
        if (v > MAX_SILENT_MINUTES / 10 || (v == MAX_SILENT_MINUTES / 10 && d > MAX_SILENT_MINUTES % 10)) return false;
        v = v * 10 + d;
    }
    if (v == 0) return false;
    *out = v;
    return true;
}

static void format_line_error(char *buf, size_t room, size_t lineno, const char *detail) {
    text t = {0};
    add(&t, "helio.conf line "), add_number(&t, (uint64_t)lineno, 0), add(&t, ": "), add(&t, detail);
    copy_str(buf, room, t.failed ? detail : t.data);
    text_free(&t);
}

static bool is_win_path(const char *path) {
    if (!path || !*path) return false;
    if (path[0] == '\\') return true;
    if (((path[0] >= 'A' && path[0] <= 'Z') || (path[0] >= 'a' && path[0] <= 'z')) && path[1] == ':') return true;
    return false;
}

static bool is_sep_for(char c, bool win) { return win ? (c == '\\' || c == '/') : (c == '/'); }

static bool ascii_eq_ci(char a, char b) {
    if (a >= 'A' && a <= 'Z') a = (char)(a - 'A' + 'a');
    if (b >= 'A' && b <= 'Z') b = (char)(b - 'A' + 'a');
    return a == b;
}

size_t place_path_root_len(const char *path, bool *win_out) {
    bool win = is_win_path(path);
    if (win_out) *win_out = win;
    if (!path || !*path) return 0;
    if (!win) return path[0] == '/' ? 1 : 0;
    if (((path[0] >= 'A' && path[0] <= 'Z') || (path[0] >= 'a' && path[0] <= 'z')) && path[1] == ':')
        return is_sep_for(path[2], true) ? 3 : 2;
    if (path[0] == '\\' && path[1] == '\\' && (path[2] == '?' || path[2] == '.') && path[3] == '\\') {
        if (ascii_eq_ci(path[4], 'u') && ascii_eq_ci(path[5], 'n') && ascii_eq_ci(path[6], 'c') && path[7] == '\\') {
            size_t i = 8;
            while (path[i] && path[i] != '\\') i++;
            if (path[i] == '\\') {
                i++;
                while (path[i] && path[i] != '\\') i++;
            }
            return i;
        }
        if (((path[4] >= 'A' && path[4] <= 'Z') || (path[4] >= 'a' && path[4] <= 'z')) && path[5] == ':')
            return path[6] == '\\' ? 7 : 6;
        size_t i = 4;
        while (path[i] && path[i] != '\\') i++;
        return path[i] == '\\' ? i + 1 : i;
    }
    if (path[0] == '\\' && path[1] == '\\') {
        size_t i = 2;
        while (path[i] && !is_sep_for(path[i], true)) i++;
        if (is_sep_for(path[i], true)) {
            i++;
            while (path[i] && !is_sep_for(path[i], true)) i++;
        }
        return i;
    }
    return 1;
}

s_result place_open(place *p, const char **why) {
    *p = (place){0};
    p->silent_minutes = PLACE_SILENT_DEFAULT;
    char *cwd = NULL;
    if (p_cwd(&cwd) != P_OK || !cwd || !*cwd) {
        p_free(cwd);
        return *why = "helio.conf cannot be read", S_DAMAGED;
    }
    bool win = false;
    size_t root = place_path_root_len(cwd, &win);
    if (root == 0) {
        p_free(cwd);
        return *why = "helio.conf cannot be read", S_DAMAGED;
    }
    size_t dir_len = len(cwd);
    while (dir_len > root && is_sep_for(cwd[dir_len - 1], win)) dir_len--;
    size_t file_len = 0;
    for (;;) {
        text file = {0};
        add_bytes(&file, cwd, dir_len);
        if (dir_len && !is_sep_for(cwd[dir_len - 1], win)) add(&file, win ? "\\" : "/");
        add(&file, "helio.conf");
        file_len = 0;
        p_result result = file.failed ? P_FAILED : p_read(file.data, 65536, &p->file, &file_len);
        text_free(&file);
        if (result != P_OK && result != P_MISSING) {
            p_free(cwd);
            return *why = "helio.conf cannot be read", S_DAMAGED;
        }
        if (p->file || dir_len <= root) break;
        while (dir_len > root && !is_sep_for(cwd[dir_len - 1], win)) dir_len--;
        while (dir_len > root && is_sep_for(cwd[dir_len - 1], win)) dir_len--;
    }
    p_free(cwd);
    if (!p->file) return S_OK;
    return place_parse_conf(p, p->file, file_len, why);
}

s_result place_parse_conf(place *p, const char *data, size_t file_len, const char **why) {
    if (!p || (!data && file_len > 0)) return *why = "helio.conf cannot be read", S_DAMAGED;
    size_t nul_line = 1;
    for (size_t i = 0; i < file_len; i++) {
        if (data[i] == '\0') {
            format_line_error(p->why, sizeof p->why, nul_line, "unexpected NUL byte");
            return *why = p->why, S_DAMAGED;
        }
        if (data[i] == '\n') nul_line++;
    }
    char *buf = copy(data ? data : "", file_len);
    if (!buf) return *why = "out of memory", S_DAMAGED;
    size_t lineno = 1;
    for (const char *line = buf; *line; line = next_line(line), lineno++) {
        const char *value = line;
        bool good = true;
        char path[512], lane[36], word[32];
        if (starts(line, "project:")) value += 8, good = take_word(p->project, sizeof p->project, &value) && line_end(value);
        else if (starts(line, "lane:")) value += 5, good = take_word(p->lane, sizeof p->lane, &value) && line_end(value);
        else if (starts(line, "repository:")) value += 11, good = take_word(p->repository, sizeof p->repository, &value) && repo_ok(p->repository) && line_end(value);
        else if (starts(line, "silent:")) {
            value += 7;
            uint64_t mins = 0;
            if (!take_word(word, sizeof word, &value) || !parse_silent_minutes(word, &mins) || !line_end(value)) {
                p_free(buf);
                format_line_error(p->why, sizeof p->why, lineno, "silent must be a positive number of minutes");
                return *why = p->why, S_DAMAGED;
            }
            p->silent_minutes = mins;
        }
        else if (starts(line, "wiring:")) {
            value += 7;
            while (*value == ' ') value++;
            const char *tok = value;
            while (*value && *value != ' ' && *value != '\n' && *value != '\r') value++;
            size_t tok_len = (size_t)(value - tok);
            uint64_t wiring = 0;
            if (!parse_wiring(tok, tok_len, &wiring) || !line_end(value)) {
                p_free(buf);
                text detail = {0};
                add(&detail, "wiring must be a whole number from 1 to "), add_number(&detail, (uint64_t)HELIO_WIRING, 0);
                format_line_error(p->why, sizeof p->why, lineno, detail.failed ? "wiring must be a valid version" : detail.data);
                text_free(&detail);
                return *why = p->why, S_DAMAGED;
            }
            if (p->wiring != 0 && p->wiring != wiring) p->wiring_conflict = true;
            p->wiring = wiring;
        }
        else if (starts(line, "path:")) value += 5, good = take_word(path, sizeof path, &value) && take_word(lane, sizeof lane, &value) && pair_ok("x", lane) && line_end(value);
        else if (*line != '\n' && *line != '\r' && *line != '#') good = false;
        if (!good) {
            p_free(buf);
            format_line_error(p->why, sizeof p->why, lineno, "expected project, lane, repository, silent, wiring or path");
            return *why = p->why, S_DAMAGED;
        }
    }
    p_free(buf);
    if (!pair_ok(p->project, *p->lane ? p->lane : "x")) return *why = "helio.conf names no project, or a bad lane", S_DAMAGED;
    p->found = true;
    return S_OK;
}

p_result place_record_silent(store *s, const place *here) {
    if (!s || !s->folder || !here || !here->found || !*here->project) return P_OK;
    text folder = {0}, path = {0}, data = {0}, unique = {0};
    add(&folder, s->folder), add(&folder, "/silent");
    add(&path, folder.data ? folder.data : ""), add(&path, "/"), add(&path, here->project);
    if (folder.failed || path.failed) {
        text_free(&folder), text_free(&path);
        return P_FAILED;
    }
    /* Skip durable write when the stored threshold already matches helio.conf. */
    char *existing = NULL;
    size_t elen = 0;
    p_result er = p_read(path.data, 64, &existing, &elen);
    if (er == P_OK) {
        const char *at = existing;
        char word[32];
        uint64_t cur = 0;
        bool same_val = take_word(word, sizeof word, &at) && parse_silent_minutes(word, &cur) && line_end(at) && cur == here->silent_minutes;
        p_free(existing);
        if (same_val) {
            text_free(&folder), text_free(&path);
            return P_OK;
        }
    }
    add_number(&data, here->silent_minutes, 0), add(&data, "\n");
    add_number(&unique, p_tick(), 0);
    p_result wr = P_FAILED;
    if (!data.failed && !unique.failed && p_folder(folder.data) == P_OK)
        wr = p_write(path.data, data.data, data.length, true, unique.data);
    text_free(&folder), text_free(&path), text_free(&data), text_free(&unique);
    return wr;
}

p_result place_silent_us(const store *s, const place *here, const char *project, uint64_t *out_us) {
    *out_us = (uint64_t)PLACE_SILENT_DEFAULT * 60000000ull;
    if (here && here->found && project && same(here->project, project)) {
        *out_us = here->silent_minutes * 60000000ull;
        return P_OK;
    }
    if (!s || !s->folder || !project || !*project || !pair_ok(project, "x")) return P_OK;
    text path = {0};
    add(&path, s->folder), add(&path, "/silent/"), add(&path, project);
    if (path.failed) {
        text_free(&path);
        return P_FAILED;
    }
    char *data = NULL;
    size_t length = 0;
    p_result r = p_read(path.data, 64, &data, &length);
    text_free(&path);
    if (r == P_MISSING) return P_OK;
    if (r != P_OK) return P_FAILED;
    const char *at = data;
    char word[32];
    uint64_t mins = 0;
    bool ok = take_word(word, sizeof word, &at) && parse_silent_minutes(word, &mins) && line_end(at);
    p_free(data);
    if (!ok) return P_FAILED;
    *out_us = mins * 60000000ull;
    return P_OK;
}

void place_close(place *p) {
    p_free(p->file);
    *p = (place){0};
}

void place_owner(const place *p, const char *path, text *to) {
    size_t best = 0;
    char winner[36] = "";
    if (starts(path, "./")) path += 2;
    for (const char *line = p->found ? p->file : ""; *line; line = next_line(line)) {
        if (!starts(line, "path:")) continue;
        char owned[512], lane[36];
        const char *value = line + 5;
        if (!take_word(owned, sizeof owned, &value) || !take_word(lane, sizeof lane, &value)) continue;
        size_t n = len(owned);
        bool under = starts(path, owned) && (owned[n - 1] == '/' || !path[n] || path[n] == '/');
        if (under && n > best) {
            best = n;
            copy_str(winner, sizeof winner, lane);
        }
    }
    if (*winner) add(to, p->project), add(to, "/"), add(to, winner);
}

static void add_hex(text *out, const char *s) {
    static const char hex[] = "0123456789abcdef";
    for (const unsigned char *p = (const unsigned char *)s; *p; p++) {
        char pair[2] = {hex[*p >> 4], hex[*p & 15]};
        add_bytes(out, pair, 2);
    }
}

/* `<lane>+r<32-hex>+<repo>` for a named session in a repository, `<lane>+o<32-hex>` for one outside
   any, `<lane>++<repo>` or `<lane>` for a sessionless lane. 'r' and 'o' are not hex digits, so neither
   meets the `<lane>+<hex>` key older builds wrote for a named session, which this build only reads. */
static void session_base(text *out, const char *lane, const char *session, const char *repository) {
    for (; *lane; lane++) add_bytes(out, *lane == '/' ? "+" : lane, 1);
    if (session && *session) {
        text digest = {0};
        add_sha256_hex(&digest, session, len(session));
        if (digest.failed || digest.length < 32) {
            out->failed = true;
        } else if (repository && *repository) {
            add(out, "+r"), add_bytes(out, digest.data, 32), add(out, "+"), add(out, repository);
        } else {
            add(out, "+o"), add_bytes(out, digest.data, 32);
        }
        text_free(&digest);
    } else if (repository && *repository) {
        add(out, "++"), add(out, repository);
    }
}

/* The key older builds wrote for a named session (`<lane>+<hex of the session>`), read and never written. */
static void legacy_session_base(text *out, const char *lane, const char *session) {
    for (; *lane; lane++) add_bytes(out, *lane == '/' ? "+" : lane, 1);
    add(out, "+"), add_hex(out, session);
}

static void session_seq_path(const store *s, text *out, const char *base, uint64_t seq) {
    add(out, s->folder), add(out, "/sessions/"), add(out, base);
    if (seq > 0) add(out, "~"), add_number(out, seq, 0);
}

static void copy_slice(char *to, size_t room, const char *from, size_t n) {
    if (!room) return;
    size_t take = n < room - 1 ? n : room - 1;
    for (size_t i = 0; i < take; i++) to[i] = from[i];
    to[take] = 0;
}

static uint8_t host_bit_slice(const char *s, size_t n) {
    if (n == 5 && starts(s, "linux")) return PLACE_HOST_LINUX;
    if (n == 7 && starts(s, "windows")) return PLACE_HOST_WINDOWS;
    return 0;
}

static uint8_t host_bit(const char *s) {
    return s ? host_bit_slice(s, len(s)) : 0;
}

bool place_parse_session(const char *data, size_t length, session_info *out) {
    *out = (session_info){0};
    if (!data || !length) return false;
    if (data[0] >= '0' && data[0] <= '9') {
        size_t i = 0;
        while (i < length && data[i] >= '0' && data[i] <= '9') i++;
        if (i < length && data[i] != '\n' && data[i] != '\r') return false;
        size_t tail = i;
        if (tail < length && data[tail] == '\r') tail++;
        if (tail < length && data[tail] == '\n') tail++;
        if (tail != length) return false;
        if (!parse_u64(data, i, &out->when)) return false;
        out->legacy = true;
        return true;
    }
    bool have_time = false, have_agent = false, have_repo = false, have_session = false, have_end = false, legacy_agent_found = false, have_found_time = false;
    size_t pos = 0;
    while (pos < length) {
        size_t end = pos;
        while (end < length && data[end] != '\n') end++;
        size_t line_len = end - pos;
        if (line_len && data[pos + line_len - 1] == '\r') line_len--;
        const char *line = data + pos;
        if (line_len >= 6 && starts(line, "time: ")) {
            if (!parse_u64(line + 6, line_len - 6, &out->when)) return false;
            have_time = true;
        } else if (line_len >= 7 && starts(line, "order: ")) {
            if (!parse_u64(line + 7, line_len - 7, &out->order)) return false;
        } else if (line_len >= 12 && starts(line, "agent-time: ")) {
            if (!parse_u64(line + 12, line_len - 12, &out->agent_when)) return false;
        } else if (line_len >= 13 && starts(line, "agent-order: ")) {
            if (!parse_u64(line + 13, line_len - 13, &out->agent_order)) return false;
        } else if (line_len >= 13 && starts(line, "found-agent: ")) {
            copy_slice(out->found_agent, sizeof out->found_agent, line + 13, line_len - 13);
        } else if (line_len >= 18 && starts(line, "found-agent-time: ")) {
            if (!parse_u64(line + 18, line_len - 18, &out->found_agent_when)) return false;
            have_found_time = true;
        } else if (line_len == 16 && starts(line, "agent-found: yes")) {
            legacy_agent_found = true;
        } else if (line_len >= 7 && starts(line, "agent: ")) {
            copy_slice(out->agent, sizeof out->agent, line + 7, line_len - 7);
            have_agent = true;
        } else if (line_len >= 12 && starts(line, "repository: ")) {
            copy_slice(out->repository, sizeof out->repository, line + 12, line_len - 12);
            have_repo = true;
        } else if (line_len >= 9 && starts(line, "session: ")) {
            copy_slice(out->session, sizeof out->session, line + 9, line_len - 9);
            have_session = true;
        } else if (line_len >= 11 && starts(line, "repo-time: ")) {
            /* Legacy 6a2b21a inline per-repo heartbeat line: preserved for upgrade compatibility. */
            size_t sep = 11;
            while (sep < line_len && line[sep] != ' ') sep++;
            if (sep == 11 || sep + 1 >= line_len) return false;
            char rname[36];
            size_t rlen = sep - 11;
            if (rlen >= sizeof rname) return false;
            copy_slice(rname, sizeof rname, line + 11, rlen);
            uint64_t rt = 0;
            if (!repo_ok(rname) || !parse_u64(line + sep + 1, line_len - sep - 1, &rt)) return false;
            if (out->legacy_repo_count < PLACE_LEGACY_REPOS) {
                copy_str(out->legacy_repos[out->legacy_repo_count].name, sizeof out->legacy_repos[0].name, rname);
                out->legacy_repos[out->legacy_repo_count].when = rt;
                out->legacy_repo_count++;
            }
        } else if (line_len >= 5 && starts(line, "host:")) {
            if (line_len < 6 || line[5] != ' ') return false;
            uint8_t bit = host_bit_slice(line + 6, line_len - 6);
            if (!bit) return false;
            out->hosts |= bit;
        } else if (line_len >= 10 && starts(line, "silent-us:")) {
            if (line_len < 11 || line[10] != ' ') return false;
            if (!parse_u64(line + 11, line_len - 11, &out->silent_us)) return false;
        } else if (line_len == 8 && starts(line, "end: yes")) {
            have_end = true;
        }
        pos = end < length ? end + 1 : length;
    }
    bool whole = have_time && (have_end || (have_agent && have_repo && have_session && data[length - 1] == '\n'));
    /* Translate the un-shipped intermediate `agent-found: yes` format with found_agent_when = 0: that writer
       overwrote agent-time on refresh, so the original inference time cannot be recovered and translating it
       to zero can let another repository's inferred agent win when merging records for the same session. */
    if (whole && legacy_agent_found && *out->agent) {
        if (!*out->found_agent) copy_str(out->found_agent, sizeof out->found_agent, out->agent);
        out->found_agent_when = 0, have_found_time = true;
        out->agent[0] = 0, out->agent_order = 0, out->agent_when = 0;
    }
    if (whole && *out->found_agent && !have_found_time) out->found_agent_when = out->when;
    if (whole && *out->agent && !out->agent_when) out->agent_when = out->when;
    return whole;
}

static void format_session(text *out, uint64_t when, uint64_t order, const char *agent, uint64_t agent_order, uint64_t agent_when, const char *found_agent, uint64_t found_agent_when, const char *repository, const char *session, uint8_t hosts, uint64_t silent_us) {
    add(out, "time: "), add_number(out, when, 0), add(out, "\n");
    add(out, "order: "), add_number(out, order, 0), add(out, "\n");
    add(out, "agent: "), add(out, agent ? agent : ""), add(out, "\n");
    if (agent && *agent) {
        add(out, "agent-order: "), add_number(out, agent_order, 0), add(out, "\n");
        add(out, "agent-time: "), add_number(out, agent_when, 0), add(out, "\n");
    } else if (found_agent && *found_agent) {
        add(out, "found-agent: "), add(out, found_agent), add(out, "\n");
        add(out, "found-agent-time: "), add_number(out, found_agent_when, 0), add(out, "\n");
    }
    add(out, "repository: "), add(out, repository ? repository : ""), add(out, "\n");
    add(out, "session: "), add(out, session ? session : ""), add(out, "\n");
    if (hosts & PLACE_HOST_LINUX) add(out, "host: linux\n");
    if (hosts & PLACE_HOST_WINDOWS) add(out, "host: windows\n");
    if (silent_us) add(out, "silent-us: "), add_number(out, silent_us, 0), add(out, "\n");
    add(out, "end: yes\n");
}

static p_result read_session_file(const char *path, session_info *out, bool *parsed, bool *empty_file) {
    char *data = NULL;
    size_t length = 0;
    if (empty_file) *empty_file = false;
    p_result r = p_read(path, MOST_SESSION_FILE, &data, &length);
    if (r == P_OK) {
        if (empty_file && length == 0) *empty_file = true;
        *parsed = place_parse_session(data, length, out);
        p_free(data);
    } else {
        *parsed = false;
        *out = (session_info){0};
    }
    return r;
}

/* Validates `<project>+<lane>[+<even-hex>|++<repo>|+r<32-hex>+<repo>|+o<32-hex>][~<seq>]`. Sets base_len, lane, seq, and is_named_repo. */
static bool parse_session_filename(const char *name, size_t *base_len, char *lane, size_t lane_room, uint64_t *seq, bool *is_named_repo) {
    if (is_named_repo) *is_named_repo = false;
    size_t n = len(name);
    if (n > 5 && same(name + n - 5, ".part")) return false;
    size_t tilde = 0;
    while (name[tilde] && name[tilde] != '~') tilde++;
    uint64_t s = 0;
    if (name[tilde] == '~') {
        const char *digits = name + tilde + 1;
        size_t dlen = n - tilde - 1;
        if (!dlen || digits[0] == '0' || !parse_u64(digits, dlen, &s) || s == 0) return false;
    }
    size_t blen = tilde;
    size_t plus1 = 0;
    while (plus1 < blen && name[plus1] != '+') plus1++;
    if (plus1 >= blen) return false;
    size_t plus2 = plus1 + 1;
    while (plus2 < blen && name[plus2] != '+') plus2++;
    if (plus2 == plus1 + 1 || plus2 >= lane_room) return false;
    for (size_t i = 0; i < plus2; i++) lane[i] = i == plus1 ? '/' : name[i];
    lane[plus2] = 0;
    if (!address_ok(lane, false)) return false;
    if (plus2 < blen) {
        if (plus2 + 1 < blen && name[plus2 + 1] == '+') {
            size_t rlen = blen - plus2 - 2;
            char repo[40];
            if (!rlen || rlen >= sizeof repo) return false;
            copy_slice(repo, sizeof repo, name + plus2 + 2, rlen);
            if (!repo_ok(repo)) return false;
        } else if (plus2 + 1 < blen && name[plus2 + 1] == 'r') {
            if (plus2 + 35 > blen || name[plus2 + 34] != '+') return false;
            for (size_t i = plus2 + 2; i < plus2 + 34; i++) {
                char c = name[i];
                if (!((c >= '0' && c <= '9') || (c >= 'a' && c <= 'f'))) return false;
            }
            size_t rlen = blen - (plus2 + 35);
            char repo[40];
            if (!rlen || rlen >= sizeof repo) return false;
            copy_slice(repo, sizeof repo, name + plus2 + 35, rlen);
            if (!repo_ok(repo)) return false;
            if (is_named_repo) *is_named_repo = true;
        } else if (plus2 + 1 < blen && name[plus2 + 1] == 'o') {
            if (blen != plus2 + 34) return false;
            for (size_t i = plus2 + 2; i < blen; i++) {
                char c = name[i];
                if (!((c >= '0' && c <= '9') || (c >= 'a' && c <= 'f'))) return false;
            }
        } else {
            size_t hlen = blen - plus2 - 1;
            if (hlen < 2 || hlen > 128 || (hlen & 1u)) return false;
            for (size_t i = plus2 + 1; i < blen; i++) {
                char c = name[i];
                if (!((c >= '0' && c <= '9') || (c >= 'a' && c <= 'f'))) return false;
            }
        }
    }
    *base_len = blen;
    *seq = s;
    return true;
}

typedef struct {
    const char *base;
    size_t base_len;
    uint64_t *seqs;
    size_t count, cap;
    bool failed;
} seq_list;

static bool collect_base_seqs_cb(void *user, const char *name) {
    seq_list *sl = user;
    size_t blen = 0;
    char lane[72];
    uint64_t seq = 0;
    if (!parse_session_filename(name, &blen, lane, sizeof lane, &seq, NULL)) return true;
    if (blen != sl->base_len) return true;
    for (size_t i = 0; i < blen; i++)
        if (name[i] != sl->base[i]) return true;
    if (sl->count == sl->cap) {
        size_t next = sl->cap ? sl->cap * 2 : 8;
        uint64_t *grown = p_alloc(next * sizeof *grown);
        if (!grown) { sl->failed = true; return false; }
        for (size_t i = 0; i < sl->count; i++) grown[i] = sl->seqs[i];
        p_free(sl->seqs);
        sl->seqs = grown, sl->cap = next;
    }
    sl->seqs[sl->count++] = seq;
    return true;
}

/* Reads the highest published generation for base. Because p_create_excl publishes
   complete flushed payloads atomically via temp + link (Linux) or MoveFileExW without
   replace (Windows), no current writer ever creates a 0-byte visible generation.
   A 0-byte generation file can therefore only be a dead leftover from an interrupted
   older Windows writer; we skip past 0-byte leftovers to recover an intact predecessor
   (or report only_empty so place_hello can self-heal), while NEVER falling back past
   an I/O read error or a non-empty corrupt/truncated file. */
static p_result read_best_generation(const store *s, const char *base, bool *any_found, uint64_t *max_seq,
                                     bool *valid_found, uint64_t *valid_seq, bool *only_empty, bool verifying, session_info *out) {
    *any_found = false, *max_seq = 0, *valid_found = false, *valid_seq = 0;
    if (only_empty) *only_empty = false;
    *out = (session_info){0};
    text folder = {0};
    add(&folder, s->folder), add(&folder, "/sessions");
    if (folder.failed) {
        text_free(&folder);
        return P_FAILED;
    }
    seq_list sl = {base, len(base), NULL, 0, 0, false};
    p_result lr = p_list(folder.data, collect_base_seqs_cb, &sl);
    text_free(&folder);
    if (lr == P_MISSING) {
        p_free(sl.seqs);
        return P_OK;
    }
    if (lr != P_OK || sl.failed) {
        p_free(sl.seqs);
        return lr != P_OK ? lr : P_FAILED;
    }
    if (!sl.count) {
        p_free(sl.seqs);
        return P_OK;
    }
    for (size_t i = 0; i < sl.count; i++)
        for (size_t j = i + 1; j < sl.count; j++)
            if (sl.seqs[j] > sl.seqs[i]) {
                uint64_t tmp = sl.seqs[i];
                sl.seqs[i] = sl.seqs[j], sl.seqs[j] = tmp;
            }
    *any_found = true;
    *max_seq = sl.seqs[0];
    if (verifying && s->pause) s->pause(s->pause_user, "hello-verify-read");
    bool saw_empty = false;
    for (size_t i = 0; i < sl.count; i++) {
        text path = {0};
        session_seq_path(s, &path, base, sl.seqs[i]);
        if (path.failed) {
            text_free(&path);
            p_free(sl.seqs);
            return P_FAILED;
        }
        bool parsed = false, is_empty = false;
        p_result rr = read_session_file(path.data, out, &parsed, &is_empty);
        text_free(&path);
        if (rr == P_MISSING) {
            /* A listed generation disappeared (swept by a newer publication): force a fresh scan
               instead of falling back to a stale predecessor. */
            p_free(sl.seqs);
            return P_MISSING;
        }
        if (rr != P_OK) {
            p_free(sl.seqs);
            return P_FAILED;
        }
        if (parsed) {
            *valid_found = true;
            *valid_seq = sl.seqs[i];
            p_free(sl.seqs);
            return P_OK;
        }
        if (is_empty) {
            saw_empty = true;
            continue;
        }
        /* Non-empty corrupt/truncated file: refuse without falling back. */
        p_free(sl.seqs);
        return P_OK;
    }
    p_free(sl.seqs);
    if (saw_empty) {
        if (only_empty) *only_empty = true;
        return P_OK;
    }
    return P_OK;
}

/* One key holds one heartbeat: a lane, its session name and the one repository it ran in
   (`<lane>+r<32-hex>+<repo>`), a named session outside any repository (`<lane>+o<32-hex>`), or a
   sessionless lane with or without a repository (`<lane>++<repo>`, `<lane>`). A refresh writes
   only its own key and never copies, moves or supersedes another key, so a heartbeat that is on
   disk when a reader starts looking stays under its own name: there is no hand-over between keys
   for a reader to fall into. Records older builds wrote under the session's name (`<lane>+<hex>`,
   with `repository:` and legacy `repo-time:` lines) are read where they lie and never written.

   Which record is the session's latest is a logical order, never the clock, which can step back:
   a named session's write reads only the order of its other keys and records `order:` one past the
   highest, and a call that explicitly names the agent records `agent:`, `agent-order:` as that order
   (>= 1) and `agent-time:` as when it was named, clearing any `found-agent:`. A call that names none
   keeps an existing explicit `agent:` (with its `agent-order` and `agent-time` unchanged) or keeps an
   existing `found-agent:` (with its `found-agent-time` unchanged) or fills `found-agent:` and
   `found-agent-time:` from `found` while leaving `agent:` empty. Older binaries that refresh an
   inferred key see empty `agent:`, drop unknown `found-agent:` lines, and can never forge a competing
   explicit agent. Readers take the latest repository by order, any explicit `agent:` first (by agent
   order then agent time then repository), falling back to `found-agent:` (by `found-agent-time` then
   repository) only when no key has an explicit `agent:`, and the liveness time as the newest time of
   any key.

   Within one key, each update atomically creates `<base>` (seq 0) or `<base>~<seq+1>` via
   p_create_excl. On P_EXISTS another writer won that slot, so we re-read the latest generation,
   merge monotonically, and retry. After publishing, the superseded generation is removed
   best-effort. */
static s_result publish_session_key(store *s, const char *lane, const char *base, const char *ag, const char *fd, uint64_t order_floor, const char *rp, const char *ss, session_info *written) {
    if (s->pause) s->pause(s->pause_user, "hello-write");

    for (int attempt = 0; attempt < MOST_CAS_ATTEMPTS; attempt++) {
        bool any_found = false, have_existing = false, only_empty = false;
        uint64_t max_seq = 0, valid_seq = 0;
        session_info existing = {0};
        p_result br = read_best_generation(s, base, &any_found, &max_seq, &have_existing, &valid_seq, &only_empty, false, &existing);
        if (br == P_MISSING) continue; /* Concurrent writer swept all seen generations; retry. */
        if (br != P_OK || (any_found && !have_existing && !only_empty))
            return s->why = "the existing session cannot be read", S_DAMAGED;

        uint64_t next_seq = any_found ? max_seq + 1 : 0;
        uint64_t now = p_now();
        if (have_existing && now <= existing.when) now = existing.when + 1;
        uint64_t own = have_existing ? existing.order : 0;
        uint64_t order = (own > order_floor ? own : order_floor) + 1;
        const char *use_agent = "";
        uint64_t agent_order = 0, agent_when = 0;
        const char *use_found = "";
        uint64_t found_when = 0;
        if (*ag) {
            use_agent = ag, agent_order = order, agent_when = now;
        } else if (have_existing && *existing.agent) {
            use_agent = existing.agent, agent_order = existing.agent_order, agent_when = existing.agent_when;
        } else if (have_existing && *existing.found_agent) {
            use_found = existing.found_agent, found_when = existing.found_agent_when;
        } else if (*fd) {
            use_found = fd, found_when = now;
        }

        uint8_t hosts = (have_existing ? existing.hosts : 0) | host_bit(p_host());

        uint64_t cur_silent_us = (uint64_t)PLACE_SILENT_DEFAULT * 60000000ull;
        if (lane && *lane) {
            char proj[36] = {0};
            size_t pn = 0;
            while (lane[pn] && lane[pn] != '/' && pn + 1 < sizeof proj) proj[pn] = lane[pn], pn++;
            p_result sr = place_silent_us(s, NULL, proj, &cur_silent_us);
            if (sr != P_OK)
                return s->why = "the project's silent threshold cannot be read", S_DAMAGED;
        }

        text next_path = {0}, data = {0};
        session_seq_path(s, &next_path, base, next_seq);
        format_session(&data, now, order, use_agent, agent_order, agent_when, use_found, found_when, rp, ss, hosts, cur_silent_us);
        if (next_path.failed || data.failed) {
            text_free(&next_path), text_free(&data);
            return s->why = "out of memory", S_DAMAGED;
        }

        if (s->pause) s->pause(s->pause_user, "hello-create");

        p_result cr = p_create_excl(next_path.data, data.data, data.length);
        text_free(&data);
        if (cr == P_EXISTS) {
            text_free(&next_path);
            if (s->pause) s->pause(s->pause_user, "hello-retry");
            continue;
        }
        if (cr == P_OK || cr == P_UNFLUSHED) {
            bool chk_any = false, chk_valid = false;
            uint64_t chk_max = 0, chk_vseq = 0;
            session_info chk_info = {0};
            p_result chkr = P_MISSING;
            for (int v = 0; v < 8; v++) {
                chkr = read_best_generation(s, base, &chk_any, &chk_max, &chk_valid, &chk_vseq, NULL, v == 0, &chk_info);
                if (chkr != P_MISSING) break;
            }
            if (chkr != P_OK || !chk_any || !chk_valid || chk_vseq < next_seq) {
                text_free(&next_path);
                return s->why = "the session was written, but could not be verified", S_DAMAGED;
            }
            if (chk_vseq > next_seq) {
                p_remove(next_path.data);
                text_free(&next_path);
                if (s->pause) s->pause(s->pause_user, "hello-retry");
                continue;
            }
            if (lane && *lane) {
                uint64_t prev_sil = (have_existing && existing.silent_us) ? existing.silent_us : cur_silent_us;
                bool gap = !have_existing || (now > existing.when && (now - existing.when) >= prev_sil);
                if (gap) {
                    text fdir = {0}, fp = {0}, fb = {0}, fu = {0};
                    add(&fdir, s->folder), add(&fdir, "/feed");
                    uint64_t tk = p_tick();
                    add(&fp, fdir.data ? fdir.data : ""), add(&fp, "/"), add_number(&fp, now, 0), add(&fp, "-"), add_number(&fp, tk, 0), add(&fp, ".gap");
                    add(&fb, "lane: "), add(&fb, lane), add(&fb, "\nsession: "), add(&fb, ss ? ss : "");
                    if (rp && *rp) add(&fb, "\nrepository: "), add(&fb, rp);
                    add(&fb, "\nprev: "), add_number(&fb, have_existing ? existing.when : 0, 0);
                    add(&fb, "\nresumed: "), add_number(&fb, now, 0);
                    add(&fb, "\nsilent_us: "), add_number(&fb, prev_sil, 0), add(&fb, "\nend: yes\n");
                    add_number(&fu, tk, 0);
                    p_result fr = (fdir.failed || fp.failed || fb.failed || fu.failed || p_folder(fdir.data) != P_OK)
                                      ? P_FAILED
                                      : p_write(fp.data, fb.data, fb.length, false, fu.data);
                    text_free(&fdir), text_free(&fp), text_free(&fb), text_free(&fu);
                    if (fr != P_OK && fr != P_EXISTS) {
                        p_remove(next_path.data);
                        text_free(&next_path);
                        return s->why = "the feed history cannot be written", S_DAMAGED;
                    }
                }
            }
            if (have_existing) {
                text sweep = {0};
                session_seq_path(s, &sweep, base, valid_seq);
                if (!sweep.failed) p_remove(sweep.data);
                text_free(&sweep);
            }
            if (any_found && (!have_existing || max_seq != valid_seq)) {
                text empty_sweep = {0};
                session_seq_path(s, &empty_sweep, base, max_seq);
                if (!empty_sweep.failed) p_remove(empty_sweep.data);
                text_free(&empty_sweep);
            }
            text_free(&next_path);
            if (written) *written = chk_info; /* the generation this call wrote, as the verification read it back */
            if (cr == P_UNFLUSHED) return s->why = "the session was written, but its folder could not be flushed", S_DAMAGED;
            return S_OK;
        }
        text_free(&next_path);
        return s->why = "the session cannot be announced", S_DAMAGED;
    }

    return s->why = "the session cannot be announced", S_DAMAGED;
}

s_result place_hello(store *s, const char *lane, const char *agent, const char *found, const char *repository, const char *session, session_info *written) {
    if (written) *written = (session_info){0};
    if (!lane || !address_ok(lane, false)) return s->why = "say who you are: --as project/lane or HELIO_AS", S_REFUSED;
    if (!session_ok(session)) return s->why = "the session name is invalid or too long", S_REFUSED;
    if (repository && *repository && !repo_ok(repository)) return s->why = "the repository name is invalid or too long", S_REFUSED;
    const char *ag = agent ? agent : "";
    const char *fd = found ? found : "";
    const char *rp = repository ? repository : "";
    const char *ss = session ? session : "";

    text folder = {0}, base = {0};
    add(&folder, s->folder), add(&folder, "/sessions");
    session_base(&base, lane, ss, rp);
    if (folder.failed || base.failed) {
        text_free(&folder), text_free(&base);
        return s->why = "out of memory", S_DAMAGED;
    }
    if (p_folder(folder.data) != P_OK) {
        text_free(&folder), text_free(&base);
        return s->why = "the session cannot be announced", S_DAMAGED;
    }
    text_free(&folder);
    /* A named session's write follows every order its keys already hold. A call that names the agent
       must not guess, so it refuses when the session cannot be read; a refresh that names none falls
       back to its own key's order, which only weakens which repository reads as latest. */
    uint64_t order_floor = 0;
    if (*ss) {
        session_info named = {0};
        s_result nr = place_session(s, lane, ss, &named);
        if (nr == S_DAMAGED && *ag) {
            text_free(&base);
            return s->why = "the session cannot be read, so its agent is not changed", S_DAMAGED;
        }
        if (nr == S_OK) order_floor = named.order;
    }
    s_result r = publish_session_key(s, lane, base.data, ag, fd, order_floor, rp, ss, written);
    if (written && r == S_OK) copy_str(written->lane, sizeof written->lane, lane);
    text_free(&base);
    return r;
}

/* empty_is_nothing: a key whose only generations are 0-byte leftovers of an interrupted older writer
   counts as absent, as publish_session_key heals it, so the session-wide read does not refuse it. */
static s_result read_session_key(store *s, const char *lane, const char *base, session_info *out, bool empty_is_nothing) {
    for (int attempt = 0; attempt < 8; attempt++) {
        bool any_found = false, valid_found = false, only_empty = false;
        uint64_t max_seq = 0, valid_seq = 0;
        p_result br = read_best_generation(s, base, &any_found, &max_seq, &valid_found, &valid_seq, &only_empty, false, out);
        if (br == P_MISSING) continue;
        if (br == P_OK && !any_found) return S_NOTHING;
        if (br == P_OK && !valid_found && only_empty && empty_is_nothing) return *out = (session_info){0}, S_NOTHING;
        if (br != P_OK || !valid_found) return s->why = "the session cannot be read", S_DAMAGED;
        copy_str(out->lane, sizeof out->lane, lane);
        return S_OK;
    }
    return s->why = "the session cannot be read", S_DAMAGED;
}

static s_result read_session_by_base(store *s, const char *lane, const char *base, session_info *out) {
    return read_session_key(s, lane, base, out, false);
}

typedef struct {
    const char *prefix;
    size_t prefix_len;
    char **bases;
    size_t count, cap;
    bool failed;
} base_list;

/* Collects the distinct keys of one named session in every repository (`<lane>+r<32-hex>+`). */
static bool collect_repo_keys_cb(void *user, const char *name) {
    base_list *bl = user;
    size_t blen = 0;
    char lane[72];
    uint64_t seq = 0;
    bool is_named_repo = false;
    if (!parse_session_filename(name, &blen, lane, sizeof lane, &seq, &is_named_repo) || !is_named_repo) return true;
    if (blen <= bl->prefix_len) return true;
    for (size_t i = 0; i < bl->prefix_len; i++)
        if (name[i] != bl->prefix[i]) return true;
    for (size_t i = 0; i < bl->count; i++)
        if (len(bl->bases[i]) == blen) {
            bool eq = true;
            for (size_t j = 0; j < blen && eq; j++) eq = bl->bases[i][j] == name[j];
            if (eq) return true;
        }
    if (bl->count == bl->cap) {
        size_t next = bl->cap ? bl->cap * 2 : 8;
        char **grown = p_alloc(next * sizeof *grown);
        if (!grown) { bl->failed = true; return false; }
        for (size_t i = 0; i < bl->count; i++) grown[i] = bl->bases[i];
        p_free(bl->bases);
        bl->bases = grown, bl->cap = next;
    }
    char *bcopy = copy(name, blen);
    if (!bcopy) { bl->failed = true; return false; }
    bl->bases[bl->count++] = bcopy;
    return true;
}

typedef struct {
    session_info latest; /* the record with the highest (order, time) */
    uint64_t newest;     /* the newest time of any record */
    char agent[16], agent_repo[36];
    uint64_t agent_order, agent_when;
    char found_agent[16], found_repo[36];
    uint64_t found_when;
    uint8_t hosts;
    bool have;
} session_merge;

/* Orders two names byte by byte: the last tie-break, so no choice ever depends on listing order. */
static int name_order(const char *a, const char *b) {
    for (; *a && *a == *b; a++, b++) {}
    return (unsigned char)*a - (unsigned char)*b;
}

static void merge_record(session_merge *m, const session_info *r) {
    if (!m->have || r->order > m->latest.order ||
        (r->order == m->latest.order && (r->when > m->latest.when ||
                                          (r->when == m->latest.when && name_order(r->repository, m->latest.repository) > 0))))
        m->latest = *r;
    if (!m->have || r->when > m->newest) m->newest = r->when;
    if (*r->agent && (!*m->agent || r->agent_order > m->agent_order ||
                      (r->agent_order == m->agent_order && (r->agent_when > m->agent_when ||
                                                            (r->agent_when == m->agent_when && name_order(r->repository, m->agent_repo) > 0))))) {
        copy_str(m->agent, sizeof m->agent, r->agent);
        copy_str(m->agent_repo, sizeof m->agent_repo, r->repository);
        m->agent_order = r->agent_order, m->agent_when = r->agent_when;
    }
    if (*r->found_agent && (!*m->found_agent || r->found_agent_when > m->found_when ||
                            (r->found_agent_when == m->found_when && name_order(r->repository, m->found_repo) > 0))) {
        copy_str(m->found_agent, sizeof m->found_agent, r->found_agent);
        copy_str(m->found_repo, sizeof m->found_repo, r->repository);
        m->found_when = r->found_agent_when;
    }
    m->hosts |= r->hosts;
    m->have = true;
}

/* A session across its keys (outside a repository, the record an older build wrote under its name,
   and each repository): the record it wrote last by order (with that record's own time), the agent
   it named last by agent order, and in `newest` the newest time of any key for unscoped liveness. */
s_result place_session(store *s, const char *lane, const char *session, session_info *out) {
    *out = (session_info){0};
    if (!lane || !address_ok(lane, false) || !session_ok(session)) return s->why = "invalid lane or session", S_REFUSED;
    const char *ss = session ? session : "";
    text base = {0};
    session_base(&base, lane, ss, "");
    if (base.failed) {
        text_free(&base);
        return s->why = "out of memory", S_DAMAGED;
    }
    s_result r = read_session_key(s, lane, base.data, out, true);
    text_free(&base);
    if (r == S_DAMAGED || !*ss) {
        if (r == S_OK && !*out->agent && *out->found_agent) copy_str(out->agent, sizeof out->agent, out->found_agent);
        return r;
    }
    session_merge m = {0};
    if (r == S_OK) merge_record(&m, out);

    text old = {0};
    legacy_session_base(&old, lane, ss);
    session_info oi = {0};
    s_result orr = old.failed ? (s->why = "out of memory", S_DAMAGED) : read_session_key(s, lane, old.data, &oi, true);
    text_free(&old);
    if (orr == S_DAMAGED) return S_DAMAGED;
    if (orr == S_OK) merge_record(&m, &oi);

    text prefix = {0}, folder = {0};
    session_base(&prefix, lane, ss, "x");
    add(&folder, s->folder), add(&folder, "/sessions");
    if (prefix.failed || folder.failed || !prefix.length) {
        text_free(&prefix), text_free(&folder);
        return s->why = "out of memory", S_DAMAGED;
    }
    base_list bl = {prefix.data, prefix.length - 1, NULL, 0, 0, false};
    p_result lr = p_list(folder.data, collect_repo_keys_cb, &bl);
    text_free(&folder);
    s_result result = S_OK;
    if ((lr != P_OK && lr != P_MISSING) || bl.failed) result = (s->why = "the sessions folder cannot be read", S_DAMAGED);
    for (size_t i = 0; i < bl.count && result != S_DAMAGED; i++) {
        session_info ri = {0};
        s_result rr = read_session_key(s, lane, bl.bases[i], &ri, true);
        if (rr == S_DAMAGED) result = S_DAMAGED;
        else if (rr == S_OK) merge_record(&m, &ri);
    }
    for (size_t i = 0; i < bl.count; i++) p_free(bl.bases[i]);
    p_free(bl.bases);
    text_free(&prefix);
    if (result == S_DAMAGED) return S_DAMAGED;
    if (!m.have) return S_NOTHING;
    /* The latest record keeps its own time, so a repository is never paired with another key's time;
       the newest time of any key is `newest`, read by unscoped liveness alone. */
    *out = m.latest;
    out->newest = m.newest;
    out->hosts = m.hosts;
    if (*m.agent) {
        copy_str(out->agent, sizeof out->agent, m.agent);
        out->agent_order = m.agent_order, out->agent_when = m.agent_when;
    } else if (*m.found_agent) {
        copy_str(out->agent, sizeof out->agent, m.found_agent);
        out->agent_order = 0, out->agent_when = 0;
    } else {
        out->agent[0] = 0;
        out->agent_order = 0, out->agent_when = 0;
    }
    copy_str(out->found_agent, sizeof out->found_agent, m.found_agent);
    out->found_agent_when = m.found_when;
    return S_OK;
}

uint64_t place_session_repo_when(const session_info *info, const char *repository) {
    if (!info) return 0;
    if (!repository || !*repository) return info->newest > info->when ? info->newest : info->when;
    uint64_t best = same(info->repository, repository) ? info->when : 0;
    for (size_t i = 0; i < info->legacy_repo_count; i++) {
        if (same(info->legacy_repos[i].name, repository) && info->legacy_repos[i].when > best)
            best = info->legacy_repos[i].when;
    }
    return best;
}

/* The session's newest heartbeat in one repository: its key there, or what an older build recorded
   for that repository under the session's key outside a repository. */
s_result place_session_repo(store *s, const char *lane, const char *session, const char *repository, session_info *out) {
    *out = (session_info){0};
    if (!lane || !address_ok(lane, false) || !session_ok(session)) return s->why = "invalid lane or session", S_REFUSED;
    if (!repository || !*repository) return place_session(s, lane, session, out);
    if (!repo_ok(repository)) return s->why = "invalid repository", S_REFUSED;
    const char *ss = session ? session : "";
    text cbase = {0}, rbase = {0};
    legacy_session_base(&cbase, lane, ss);
    session_base(&rbase, lane, ss, repository);
    if (cbase.failed || rbase.failed) {
        text_free(&cbase), text_free(&rbase);
        return s->why = "out of memory", S_DAMAGED;
    }
    session_info canon_info = {0}, repo_info = {0};
    s_result cr = read_session_by_base(s, lane, cbase.data, &canon_info);
    s_result rr = cr == S_DAMAGED ? S_DAMAGED : read_session_by_base(s, lane, rbase.data, &repo_info);
    text_free(&cbase), text_free(&rbase);
    if (cr == S_DAMAGED || rr == S_DAMAGED) return S_DAMAGED;

    uint64_t best_when = 0;
    uint8_t merged_hosts = 0;
    bool have = false;
    if (cr == S_OK) {
        uint64_t ct = place_session_repo_when(&canon_info, repository);
        if (ct) {
            *out = canon_info;
            copy_str(out->repository, sizeof out->repository, repository);
            out->when = ct;
            best_when = ct;
            if (same(canon_info.repository, repository)) merged_hosts |= canon_info.hosts;
            have = true;
        }
    }
    if (rr == S_OK && same(repo_info.repository, repository)) {
        merged_hosts |= repo_info.hosts;
        if (!have || repo_info.when > best_when) {
            *out = repo_info;
            have = true;
        }
    }
    if (have) out->hosts = merged_hosts;
    return have ? S_OK : S_NOTHING;
}

typedef struct {
    char *base;
    char lane[72];
    uint64_t seq;
    bool is_named_repo;
} latest_entry;

typedef struct {
    latest_entry *items;
    size_t count, cap;
    const char *only_lane;
    bool failed;
} latest_map;

static bool collect_latest_cb(void *user, const char *name) {
    latest_map *m = user;
    size_t blen = 0;
    char lane[72];
    uint64_t seq = 0;
    bool is_named_repo = false;
    if (!parse_session_filename(name, &blen, lane, sizeof lane, &seq, &is_named_repo)) return true;
    if (m->only_lane && !same(lane, m->only_lane)) return true;
    for (size_t i = 0; i < m->count; i++) {
        if (len(m->items[i].base) == blen) {
            bool eq = true;
            for (size_t j = 0; j < blen && eq; j++) eq = m->items[i].base[j] == name[j];
            if (eq) {
                if (seq > m->items[i].seq) m->items[i].seq = seq;
                return true;
            }
        }
    }
    if (m->count == m->cap) {
        size_t next = m->cap ? m->cap * 2 : 32;
        latest_entry *grown = p_alloc(next * sizeof *grown);
        if (!grown) { m->failed = true; return false; }
        for (size_t i = 0; i < m->count; i++) grown[i] = m->items[i];
        p_free(m->items);
        m->items = grown, m->cap = next;
    }
    char *bcopy = copy(name, blen);
    if (!bcopy) { m->failed = true; return false; }
    m->items[m->count].base = bcopy;
    copy_str(m->items[m->count].lane, sizeof m->items[m->count].lane, lane);
    m->items[m->count].seq = seq;
    m->items[m->count].is_named_repo = is_named_repo;
    m->count++;
    return true;
}

/* Gives every key once, each as the heartbeat it holds. Keys never hand a heartbeat to each other,
   so consumers take the newest across the keys they care about. */
static p_result each_session_filtered(store *s, const char *only_lane, const char *target_repo, bool (*each)(void *user, const session_info *info), void *user) {
    text folder = {0};
    add(&folder, s->folder), add(&folder, "/sessions");
    if (folder.failed) {
        text_free(&folder);
        return P_FAILED;
    }
    latest_map map = {.only_lane = only_lane};
    p_result r = p_list(folder.data, collect_latest_cb, &map);
    text_free(&folder);
    if (r != P_OK || map.failed) {
        for (size_t i = 0; i < map.count; i++) p_free(map.items[i].base);
        p_free(map.items);
        return r != P_OK ? r : P_FAILED;
    }
    if (s->pause) s->pause(s->pause_user, "sessions-after-list");
    bool had_error = false, keep = true;
    for (size_t i = 0; i < map.count && keep; i++) {
        session_info info = {0};
        bool ok = false, gone = false, rescan = false;
        text fast = {0};
        session_seq_path(s, &fast, map.items[i].base, map.items[i].seq);
        if (fast.failed) {
            text_free(&fast);
            had_error = true;
            continue;
        }
        bool parsed = false, is_empty = false;
        p_result rr = read_session_file(fast.data, &info, &parsed, &is_empty);
        text_free(&fast);
        if (rr == P_OK && parsed) {
            copy_str(info.lane, sizeof info.lane, map.items[i].lane);
            ok = true;
        } else if (rr == P_MISSING || (rr == P_OK && is_empty)) {
            rescan = true;
        } else {
            had_error = true;
        }
        if (rescan) {
            for (int attempt = 0; attempt < 8; attempt++) {
                bool any_found = false, valid_found = false;
                uint64_t max_seq = 0, valid_seq = 0;
                p_result br = read_best_generation(s, map.items[i].base, &any_found, &max_seq, &valid_found, &valid_seq, NULL, false, &info);
                if (br == P_MISSING) continue;
                if (br == P_OK && !any_found) {
                    gone = true;
                    break;
                }
                if (br == P_OK && valid_found) {
                    copy_str(info.lane, sizeof info.lane, map.items[i].lane);
                    ok = true;
                } else {
                    had_error = true;
                }
                break;
            }
            if (!ok && !gone) had_error = true;
        }
        if (ok && target_repo && *target_repo && *info.session && repo_ok(target_repo) && !map.items[i].is_named_repo) {
            /* A session found by its key outside a repository also gives its key in target_repo, read
               directly, so a generation of that key rolling over during the listing is still seen. */
            text rbase = {0};
            session_base(&rbase, info.lane, info.session, target_repo);
            if (rbase.failed) {
                had_error = true;
            } else {
                session_info rinfo = {0};
                s_result rsr = read_session_by_base(s, info.lane, rbase.data, &rinfo);
                if (rsr == S_DAMAGED) had_error = true;
                else if (rsr == S_OK && same(rinfo.repository, target_repo)) keep = each(user, &rinfo);
            }
            text_free(&rbase);
        }
        if (ok && keep) keep = each(user, &info);
    }
    for (size_t i = 0; i < map.count; i++) p_free(map.items[i].base);
    p_free(map.items);
    return had_error ? P_FAILED : P_OK;
}

typedef struct {
    store *s;
    bool (*each)(void *user, const session_info *info);
    void *user;
    char **seen;
    size_t count, cap;
    bool failed;
} one_row;

/* A named session has a key in each repository it worked in; the full listing gives it once, merged. */
static bool one_row_cb(void *user, const session_info *info) {
    one_row *o = user;
    if (!*info->session) return o->each(o->user, info);
    text id = {0};
    add(&id, info->lane), add(&id, "\n"), add(&id, info->session);
    if (id.failed) {
        text_free(&id);
        o->failed = true;
        return false;
    }
    for (size_t i = 0; i < o->count; i++)
        if (same(o->seen[i], id.data)) {
            text_free(&id);
            return true;
        }
    if (o->count == o->cap) {
        size_t next = o->cap ? o->cap * 2 : 16;
        char **grown = p_alloc(next * sizeof *grown);
        if (!grown) {
            text_free(&id);
            o->failed = true;
            return false;
        }
        for (size_t i = 0; i < o->count; i++) grown[i] = o->seen[i];
        p_free(o->seen);
        o->seen = grown, o->cap = next;
    }
    o->seen[o->count] = copy(id.data, id.length);
    text_free(&id);
    if (!o->seen[o->count]) {
        o->failed = true;
        return false;
    }
    o->count++;
    session_info merged = {0};
    s_result r = place_session(o->s, info->lane, info->session, &merged);
    if (r == S_DAMAGED) o->failed = true;
    return r == S_OK ? o->each(o->user, &merged) : true;
}

p_result place_each_session(store *s, bool (*each)(void *user, const session_info *info), void *user) {
    one_row o = {s, each, user, NULL, 0, 0, false};
    p_result r = each_session_filtered(s, NULL, NULL, one_row_cb, &o);
    for (size_t i = 0; i < o.count; i++) p_free(o.seen[i]);
    p_free(o.seen);
    return r == P_OK && o.failed ? P_FAILED : r;
}

p_result place_lane_sessions(store *s, const char *lane, bool (*each)(void *user, const session_info *info), void *user) {
    return each_session_filtered(s, lane, NULL, each, user);
}

p_result place_lane_sessions_repo(store *s, const char *lane, const char *repository, bool (*each)(void *user, const session_info *info), void *user) {
    return each_session_filtered(s, lane, repository, each, user);
}

typedef struct { const char *project, *repository, *me; uint64_t since; bool busy; } look;

static bool busy_each(void *user, const session_info *info) {
    look *l = user;
    size_t n = len(l->project);
    if (!starts(info->lane, l->project) || info->lane[n] != '/') return true;
    if (same(info->lane, l->me)) return true;
    if (place_session_repo_when(info, l->repository) >= l->since) l->busy = true;
    return !l->busy;
}
s_result place_busy(store *s, const char *project, const char *repository, const char *me, uint64_t within, bool *busy) {
    *busy = false;
    uint64_t now = p_now();
    look l = {project, repository, me, now > within ? now - within : 0, false};
    p_result r = each_session_filtered(s, NULL, repository, busy_each, &l);
    if (r == P_MISSING) return S_OK;
    if (r != P_OK) return s->why = "the sessions folder cannot be read", S_DAMAGED;
    *busy = l.busy;
    return S_OK;
}

/* The folder as an absolute path from the working folder cwd, by the rules of the system cwd belongs to (a drive or a
   share says Windows). Linux: only a leading "/" is rooted. Windows: "D:\x" and "\\srv\share" are rooted; "\x" takes the
   drive (or share) of cwd; "D:x" is resolved against the working folder of drive D, which is known only when cwd is
   on D, and is otherwise refused (S_REFUSED, why says so) rather than turned into a path that opens elsewhere. */
s_result place_absolute(text *out, const char *cwd, const char *folder, const char **why) {
    bool win = false;
    size_t root = place_path_root_len(cwd, &win);
    if (!root) return *why = "the working folder is not an absolute path", S_DAMAGED;
    const char sep = win ? '\\' : '/';
    bool letter = win && ((folder[0] >= 'A' && folder[0] <= 'Z') || (folder[0] >= 'a' && folder[0] <= 'z')) && folder[1] == ':';
    bool rooted = win ? (letter && is_sep_for(folder[2], true)) || (is_sep_for(folder[0], true) && is_sep_for(folder[1], true)) : folder[0] == '/';
    if (rooted) add(out, folder);
    else if (win && letter) {
        bool here = ((cwd[0] >= 'A' && cwd[0] <= 'Z') || (cwd[0] >= 'a' && cwd[0] <= 'z')) && cwd[1] == ':' && ascii_eq_ci(cwd[0], folder[0]);
        if (!here) return *why = "that folder is relative to the working folder of another drive: give its full path", S_REFUSED;
        add(out, cwd);
        if (!is_sep_for(cwd[len(cwd) - 1], win)) add_bytes(out, &sep, 1);
        add(out, folder + 2);
    } else if (win && is_sep_for(folder[0], true)) {
        size_t keep = root;
        while (keep > 2 && is_sep_for(cwd[keep - 1], true)) keep--; /* "C:" or "\\srv\share" */
        add_bytes(out, cwd, keep), add(out, folder);
    } else {
        add(out, cwd);
        if (!is_sep_for(cwd[len(cwd) - 1], win)) add_bytes(out, &sep, 1);
        for (const char *c = folder; *c == '.' && is_sep_for(c[1], win);) folder = c += 2; /* a leading ./ adds nothing */
        if (!same(folder, ".")) add(out, folder);
    }
    size_t floor = place_path_root_len(out->data ? out->data : "", NULL);
    for (;;) { /* no trailing separator and no trailing "." step, never cutting into the root */
        size_t n = out->length;
        if (n > floor && is_sep_for(out->data[n - 1], win)) out->data[--out->length] = 0;
        else if (n > floor + 1 && out->data[n - 1] == '.' && is_sep_for(out->data[n - 2], win)) out->length -= 2, out->data[out->length] = 0;
        else break;
    }
    return out->failed ? (*why = "out of memory", S_DAMAGED) : S_OK;
}
