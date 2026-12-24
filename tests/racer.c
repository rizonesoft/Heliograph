/* racer <store> <lane> <ids...>: waits for the file "go" in the store, then
   tries to take every job at full speed. The exit code is the number won.
   racer --remove <path>: calls p_remove(path) and exits with p_result.
   racer --pause <job|take|seen> <stages> <store> <lane> <id>: pauses at each
   named store stage (writing paused.<stage> and waiting for resume.<stage>),
   prints s.why to stderr on non-OK, and exits with s_result.
   racer --pause-cli <stages> <store> <helio-args...>: runs helio_paused. */
#include "archive.h"
#include "cache.h"
#include "helio.h"
#include "place.h"
#include "store.h"
#include "watch.h"
#include "wiring.h"
#include "json.h"

#ifdef HELIO_TEST_HOOKS
extern const char *helio_cwd_override;
extern bool plat_fail_flush;
extern const char *plat_fail_env;
extern bool plat_fail_write_flush;
extern bool plat_fail_sync;
extern uint64_t plat_now_override;
extern uint64_t plat_now_step;
extern uint64_t plat_list_step;
extern size_t plat_list_calls;
extern size_t plat_list_entries;
extern size_t plat_fail_list_after;
extern void (*plat_pause)(const char *stage);
extern unsigned long plat_last_hold_error;
extern unsigned long plat_last_hold_tries;
extern unsigned long plat_last_hold_ms;
extern unsigned long plat_holds_refused, plat_holds_given_up;
extern unsigned long plat_given_up_error, plat_given_up_tries, plat_given_up_ms;
extern size_t store_max_names;
extern bool store_fail_seen_oom;
extern bool store_fail_landed_oom;
extern bool archive_fail_batch_oom;
extern bool archive_fail_batch_oom_persist;
extern bool archive_fail_sync_oom;
extern bool archive_fail_daily_hold;
extern bool archive_fail_slot_remove;
extern bool archive_fail_pub_remove;
extern bool archive_fail_pub_list;
extern bool archive_fail_pub_read;
extern int archive_fail_slot_done;
extern bool archive_fail_slot_claim_unflushed;
extern bool archive_fail_unlink_ambiguous;
extern bool archive_fail_slot_beat;
extern size_t archive_fail_slot_beat_after;
extern size_t archive_emitted_cmps;
extern size_t archive_month_cache_cmps;
extern bool helio_fail_snapshot_hold;
extern bool watch_fail_session_oom;
extern size_t plat_fail_alloc_after;
extern bool plat_fail_alloc_fired;
extern bool plat_fail_alloc_in_reply;
extern size_t helio_inbox_budget_override;
extern size_t helio_fail_inbox_append_at;
extern bool helio_fail_hook_out;
extern unsigned helio_wait_look_ms, helio_wait_read_ms;
extern size_t plat_read_calls;
extern const char *plat_read_log_path;
extern const char *plat_fail_list_of;
extern const char *plat_missing_file;
extern size_t plat_fail_list_nth;
extern unsigned plat_read_delay_ms;
extern bool plat_die_in_put;
#endif

typedef struct {
    const char *folder;
    const char *stages;
    bool timed_out; /* a pause released by its own limit, not by the test: the run proves nothing */
} pause_ctx;

enum { PAUSE_TIMED_OUT = 105, PAUSE_LIMIT_US = 240000000 }; /* a peer may archive 200 jobs on a slow disk meanwhile: ARCHIVE_GUARD of the tests */

static bool want_stage(const char *stages, const char *stage) {
    size_t n = len(stage);
    for (const char *at = stages; at && *at;) {
        const char *end = at;
        while (*end && *end != ',') end++;
        if ((size_t)(end - at) == n) {
            bool eq = true;
            for (size_t i = 0; i < n && eq; i++) eq = at[i] == stage[i];
            if (eq) return true;
        }
        at = *end ? end + 1 : end;
    }
    return false;
}

static void on_pause_only(pause_ctx *ctx, const char *stage) {
    text paused = {0}, resume = {0};
    add(&paused, ctx->folder), add(&paused, "/paused."), add(&paused, stage);
    add(&resume, ctx->folder), add(&resume, "/resume."), add(&resume, stage);
    if (!paused.failed && !resume.failed) {
        uint64_t saved_now = plat_now_override, saved_step = plat_now_step, saved_list_step = plat_list_step;
        plat_now_override = 0, plat_now_step = 0, plat_list_step = 0;
        p_write(paused.data, "x", 1, true, "p");
        for (uint64_t until = p_now() + PAUSE_LIMIT_US;;) {
            if (p_now() > until) {
                ctx->timed_out = true;
                break;
            }
            char *data = NULL;
            size_t length = 0;
            if (p_read(resume.data, 32, &data, &length) == P_OK) {
                if (length == 0) {
                    p_free(data);
                    continue;
                }
                if (saved_now > 0 && data[0] >= '0' && data[0] <= '9') {
                    if (data[length - 1] != '\n') {
                        p_free(data);
                        continue;
                    }
                    uint64_t adv = 0;
                    for (size_t i = 0; i < length && data[i] >= '0' && data[i] <= '9'; i++)
                        adv = adv * 10 + (uint64_t)(data[i] - '0');
                    saved_now += adv;
                }
                p_free(data);
                break;
            }
        }
        plat_now_override = saved_now, plat_now_step = saved_step, plat_list_step = saved_list_step;
    }
    text_free(&paused);
    text_free(&resume);
}

static void on_pause(void *user, const char *stage) {
    pause_ctx *ctx = user;
    if (!want_stage(ctx->stages, stage)) return;
    on_pause_only(ctx, stage);
    /* The file fail.<stage>, read when the stage goes on: from there on a write is not flushed ("flush") or fails ("write"). */
    text at = {0};
    char *how = NULL;
    size_t n = 0;
    add(&at, ctx->folder), add(&at, "/fail."), add(&at, stage);
    if (!at.failed && p_read(at.data, 16, &how, &n) == P_OK && n) {
        if (how[0] == 'f') plat_fail_write_flush = true;
        else plat_fail_sync = true;
    }
    p_free(how);
    text_free(&at);
}

#ifdef HELIO_TEST_HOOKS
static pause_ctx *plat_ctx;
static void plat_on_pause(const char *stage) { on_pause(plat_ctx, stage); }

/* --dir <folder|sync|read|root> <root> <rel> <name> <stages>: one held-folder call on <name> inside <root>/<rel>
   (root: opens <root>/<rel> itself, with every folder above it held),
   pausing at <stages> inside the platform (paused.<stage> and resume.<stage> in <root>); exits with its p_result. */
static int run_dir(int count, char **args) {
    if (count < 7) return 104;
    const char *op = args[2], *root = args[3], *rel = args[4], *name = args[5];
    pause_ctx ctx = {root, count > 6 ? args[6] : "", false};
    plat_ctx = &ctx, plat_pause = plat_on_pause;
    p_dir *d = NULL;
    p_result r;
    if (same(op, "root")) {
        text at = {0};
        add(&at, root), add(&at, "/"), add(&at, rel);
        r = at.failed ? P_FAILED : p_dir_open_root(at.data, &d);
        text_free(&at);
    } else {
        r = p_dir_open(root, rel, &d);
    }
    if (r == P_OK && !same(op, "root")) {
        char *data = NULL;
        size_t length = 0;
        if (same(op, "folder")) r = p_dir_folder(d, name);
        else if (same(op, "sync")) r = p_dir_sync(d, name);
        else if (same(op, "read")) r = p_dir_read(d, name, 1 << 20, &data, &length), p_free(data);
        else r = P_FAILED;
    }
    p_dir_close(d);
    plat_pause = NULL;
    return ctx.timed_out ? PAUSE_TIMED_OUT : (int)r;
}

/* --pause-lifetime <store> <id> <reader>: shows <id> as <reader> through helio_paused with a counting pause, then
   reads it from the archive directly; exits 0 when the pause was never called after helio_paused returned. */
static int lifetime_calls;
static void count_pause(void *user, const char *stage) { (void)user, (void)stage, lifetime_calls++; }
static int run_pause_lifetime(int count, char **args) {
    if (count < 5) return 104;
    char *show[] = {"helio", "show", args[3], "--store", args[2], "--as", args[4]};
    int code = helio_paused(7, show, count_pause, NULL);
    if (code != 0) return 100 + code;
    int during = lifetime_calls;
    store s = {.folder = args[2]};
    message m = {0};
    s_result r = archive_read_message(&s, args[3], &m);
    message_free(&m);
    if (r != S_OK) return 90;
    return during > 0 && lifetime_calls == during ? 0 : 91;
}
#endif

static int run_pause(int count, char **args) {
    if (count < 7) return 104;
    const char *op = args[2], *stages = args[3], *folder = args[4], *lane = args[5], *id = args[6];
    store s = {0};
    s_result r = store_open(&s, folder);
    if (r != S_OK) {
        if (s.why) p_error(s.why), p_error("\n");
        return (int)r;
    }
    pause_ctx ctx = {folder, stages, false};
    s.pause = on_pause;
    s.pause_user = &ctx;
    if (same(op, "job")) {
        message m = {0};
        job now = {0};
        r = store_message(&s, id, &m);
        if (r == S_OK) r = store_job(&s, &m, &now);
        message_free(&m);
    } else if (same(op, "take")) {
        r = store_take(&s, id, (actor){.lane = lane, .session = ""}, NULL);
    } else if (same(op, "seen")) {
        r = store_seen(&s, id, (actor){.lane = lane, .session = ""});
    } else {
        r = S_DAMAGED;
        s.why = "unknown op";
    }
    if (r != S_OK && s.why) p_error(s.why), p_error("\n");
    store_close(&s);
    if (ctx.timed_out) return p_error("racer: a pause timed out before the test resumed it\n"), PAUSE_TIMED_OUT;
    return (int)r;
}

typedef struct { char **names; size_t count, cap; } name_vec;

static void name_vec_free(name_vec *v) {
    for (size_t i = 0; i < v->count; i++) p_free(v->names[i]);
    p_free(v->names);
    *v = (name_vec){0};
}

static bool collect_post_names(void *user, const char *name) {
    name_vec *dst = user;
    size_t n = len(name);
    if (n < 6 || !same(name + n - 5, ".post")) return true;
    if (dst->count >= dst->cap) {
        size_t next = dst->cap ? dst->cap * 2 : 128;
        char **grown = p_alloc(next * sizeof(char *));
        if (!grown) return false;
        for (size_t i = 0; i < dst->count; i++) grown[i] = dst->names[i];
        p_free(dst->names);
        dst->names = grown;
        dst->cap = next;
    }
    char *dup = copy(name, n);
    if (!dup) return false;
    dst->names[dst->count++] = dup;
    return true;
}

static bool has_sorted_name(char *const *names, size_t count, const char *target) {
    size_t lo = 0, hi = count;
    while (lo < hi) {
        size_t mid = lo + (hi - lo) / 2;
        const char *a = names[mid], *b = target;
        while (*a && *a == *b) a++, b++;
        int cmp = (unsigned char)*a - (unsigned char)*b;
        if (cmp == 0) return true;
        if (cmp < 0) lo = mid + 1;
        else hi = mid;
    }
    return false;
}

static void sort_names_simple(char **names, size_t count) {
    for (size_t gap = count / 2; gap > 0; gap /= 2) {
        for (size_t i = gap; i < count; i++) {
            char *tmp = names[i];
            size_t j = i;
            for (; j >= gap; j -= gap) {
                const char *a = names[j - gap], *b = tmp;
                while (*a && *a == *b) a++, b++;
                if ((unsigned char)*a <= (unsigned char)*b) break;
                names[j] = names[j - gap];
            }
            names[j] = tmp;
        }
    }
}

static bool print_one_session(void *user, const session_info *info) {
    (void)user;
    text out = {0};
    add(&out, "lane="), add(&out, info->lane);
    add(&out, "\twhen="), add_number(&out, info->when, 0);
    add(&out, "\tnewest="), add_number(&out, info->newest > info->when ? info->newest : info->when, 0);
    add(&out, "\tagent="), add(&out, info->agent);
    add(&out, "\trepository="), add(&out, info->repository);
    add(&out, "\tsession="), add(&out, info->session);
    add(&out, "\tlegacy="), add(&out, info->legacy ? "1" : "0");
    add(&out, "\thosts=");
    if (info->hosts & PLACE_HOST_LINUX) add(&out, "linux");
    if ((info->hosts & (PLACE_HOST_LINUX | PLACE_HOST_WINDOWS)) == (PLACE_HOST_LINUX | PLACE_HOST_WINDOWS)) add(&out, ",");
    if (info->hosts & PLACE_HOST_WINDOWS) add(&out, "windows");
    add(&out, "\n");
    if (!out.failed) p_print(out.data);
    text_free(&out);
    return true;
}

static bool any_taken_step(void *user, const char *name) {
    size_t n = len(name);
    if (n > 10 && same(name + n - 10, ".link.0000")) *(bool *)user = true;
    return true;
}

/* "error E after T refused tries over M ms": what a folder hold met, from the platform's test hooks. */
static void add_hold_of(text *t, unsigned long error, unsigned long tries, unsigned long ms) {
    add(t, "error "), add_number(t, error, 0), add(t, " after "), add_number(t, tries, 0);
    add(t, " refused tries over "), add_number(t, ms, 0), add(t, " ms");
}
static void add_hold(text *t) { add_hold_of(t, plat_last_hold_error, plat_last_hold_tries, plat_last_hold_ms); }

/* "R holds refused, G given up (last given up: error E after T refused tries over M ms)", counted since they were zeroed. */
static void add_hold_counts(text *t) {
    add_number(t, plat_holds_refused, 0), add(t, " holds refused, "), add_number(t, plat_holds_given_up, 0), add(t, " given up, ");
    add_number(t, p_holds_held(), 0), add(t, " held");
    if (plat_holds_given_up) add(t, " (last given up: "), add_hold_of(t, plat_given_up_error, plat_given_up_tries, plat_given_up_ms), add(t, ")");
}

typedef struct {
    pause_ctx base;
    const char *stage;
    int target_hit;
    int seen;
} setup_pause_ctx;

static void on_setup_pause_nth(void *user, const char *stage) {
    setup_pause_ctx *ctx = (setup_pause_ctx *)user;
    if (!ctx->stage || !same(stage, ctx->stage)) return;
    ctx->seen++;
    if (ctx->target_hit <= 1 || ctx->seen == ctx->target_hit) on_pause(&ctx->base, stage);
}

static int parse_small_int(const char *s) {
    int v = 0;
    if (!s) return 0;
    while (*s >= '0' && *s <= '9') v = v * 10 + (*s++ - '0');
    return v;
}

static size_t parse_size(const char *s) {
    size_t v = 0;
    while (*s >= '0' && *s <= '9') v = v * 10 + (size_t)(*s++ - '0');
    return v;
}

int racer(int count, char **args);

#ifdef HELIO_TEST_HOOKS
typedef struct {
    pause_ctx base;
    const char *leak;
    uint64_t looks;
} look_ctx;

/* Counts each look of helio wait that read the store, keeps what it is told to keep, and pauses at the stage look-<n>. */
static void on_look(void *user, const char *stage) {
    look_ctx *ctx = user;
    if (!same(stage, "after-pass")) return;
    ctx->looks++;
    if (same(ctx->leak, "handle")) {
        p_dir *kept = NULL;
        p_dir_open_root(ctx->base.folder, &kept);
    } else if (same(ctx->leak, "memory")) {
        volatile char *kept = p_alloc(4096);
        for (size_t i = 0; kept && i < 4096; i += 512) kept[i] = 1;
    }
    text name = {0};
    add(&name, "look-"), add_number(&name, ctx->looks, 0);
    if (!name.failed) on_pause(&ctx->base, name.data);
    text_free(&name);
}
#endif

/* The rest of a call: more options of this program, or the helio call. */
static int rest(int count, char **args) {
    static const char *const more[] = {"--log-reads", "--now", "--pause-cli", "--read-delay", "--cache-limits", "--fail-cache-alloc", "--fail-cache-write", "--die-in-put", "--fail-list", "--missing", "--count-reads", "--plant"};
    for (size_t i = 0; count >= 2 && i < sizeof more / sizeof *more; i++)
        if (same(args[1], more[i])) return racer(count, args);
    return helio(count, args);
}

/* --cache-probe remote <path>: whether a path is a network path, as the exit code (1: it is).
   --cache-probe path <store> [<part>]: prints the file the cache of that part of the store is in; exit 1 when it has none.
   --cache-probe put|get <store> <name> <time> <text>: one file put and saved, or got and compared (exit 0: the same
   bytes, 1: not answered, 2: other bytes). */
static int cache_probe(int count, char **args) {
    if (count == 4 && same(args[2], "remote")) return p_remote(args[3]);
    if ((count == 4 || count == 5) && same(args[2], "path")) {
        text at = {0};
        bool has = cache_path(args[3], count == 5 ? args[4] : "", &at);
        if (has) add(&at, "\n"), p_print(at.data);
        text_free(&at);
        return !has;
    }
    if (count != 7) return 99;
    uint64_t when = parse_size(args[5]);
    size_t n = len(args[6]), got = 0;
    cache *c = cache_open(args[3], "");
    cache_listed(c, args[4], when, n);
    cache_listing_done(c);
    int code = 1;
    if (same(args[2], "put")) cache_put(c, args[4], args[6], n), code = !c;
    else {
        char *data = NULL;
        if (cache_get(c, args[4], &data, &got)) code = got == n && same(data, args[6]) ? 0 : 2;
        p_free(data);
    }
    cache_close(c);
    return code;
}

int racer(int count, char **args) {
    if (count >= 3 && same(args[1], "--cache-probe")) return cache_probe(count, args);
    if (count >= 4 && same(args[1], "--read-delay")) return plat_read_delay_ms = (unsigned)parse_size(args[2]), rest(count - 2, args + 2);
    if (count >= 5 && same(args[1], "--cache-limits")) return cache_most_bytes = parse_size(args[2]), cache_most_files = parse_size(args[3]), rest(count - 3, args + 3);
    /* --fail-list <folder> <n>: the n-th listing of the folder whose path ends so fails, as a folder that cannot be read. */
    if (count >= 5 && same(args[1], "--fail-list")) return plat_fail_list_of = args[2], plat_fail_list_nth = parse_size(args[3]), rest(count - 3, args + 3);
    /* --missing <name>: every file whose path ends so is gone when it is opened, though its folder lists it. */
    if (count >= 4 && same(args[1], "--missing")) return plat_missing_file = args[2], rest(count - 2, args + 2);
    if (count >= 3 && same(args[1], "--fail-cache-alloc")) return cache_fail_alloc = true, rest(count - 1, args + 1);
    if (count >= 3 && same(args[1], "--die-in-put")) return plat_die_in_put = true, rest(count - 1, args + 1);
    if (count >= 3 && same(args[1], "--fail-cache-write")) return cache_fail_write = true, rest(count - 1, args + 1);
    if (count >= 3 && same(args[1], "--remove")) return (int)p_remove(args[2]);
    /* --hold-probe <root> <rel>...: one p_dir_open of each <rel> under <root>, in one process; prints
       "<p_result> <error> <tries> <ms>" for each call on its own line and exits with the last p_result. */
    if (count >= 4 && same(args[1], "--hold-probe")) {
        p_result r = P_FAILED;
        for (int i = 3; i < count; i++) {
            p_dir *dir = NULL;
            r = p_dir_open(args[2], args[i], &dir);
            p_dir_close(dir);
            text out = {0};
            add_number(&out, (uint64_t)r, 0), add(&out, " "), add_number(&out, plat_last_hold_error, 0), add(&out, " ");
            add_number(&out, plat_last_hold_tries, 0), add(&out, " "), add_number(&out, plat_last_hold_ms, 0), add(&out, "\n");
            if (!out.failed) p_print(out.data);
            text_free(&out);
        }
        return (int)r;
    }
    /* --hold-calls <n> <helio words>: the same helio call n times in one process, with "racer: call K exit C" for each on
       standard error, so a test sees each call start its own wait (p_holds_call); exits with the last call's code. */
    if (count >= 4 && same(args[1], "--hold-calls")) {
        int n = 0, code = 0;
        for (const char *p = args[2]; *p >= '0' && *p <= '9'; p++) n = n * 10 + (*p - '0');
        for (int k = 1; k <= n; k++) {
            code = helio(count - 2, args + 2);
            text out = {0};
            add(&out, "racer: call "), add_number(&out, (uint64_t)k, 0), add(&out, " exit "), add_number(&out, (uint64_t)code, 0), add(&out, "\n");
            if (!out.failed) p_error(out.data);
            text_free(&out);
        }
        return code;
    }
    /* --hold-count <helio words>: one helio call, then "racer: R holds refused, G given up ..." on standard error, so a
       test knows the call met a held folder; exits with the call's code. */
    if (count >= 3 && same(args[1], "--hold-count")) {
        plat_holds_refused = plat_holds_given_up = 0;
        int code = helio(count - 1, args + 1);
        text out = {0};
        add(&out, "racer: "), add_hold_counts(&out), add(&out, "\n");
        if (!out.failed) p_error(out.data);
        text_free(&out);
        return code;
    }
    /* --terminal-loop <store> <id> <rounds> <folder>: asks whether <id> has an archived terminal copy <rounds>
       times; exit 9 the first time the answer is damage, 8 the first time it is anything but nothing (the
       fixture archives nothing), 0 when it is always nothing, printing how many times it found
       <folder> present and absent, so a test knows the folder really came and went while it looked. */
    if (count >= 6 && same(args[1], "--terminal-loop")) {
        unsigned long rounds = 0;
        const char *p = args[4];
        for (; *p >= '0' && *p <= '9'; p++) rounds = rounds * 10 + (unsigned long)(*p - '0');
        if (*p || !rounds) return 104;
        uint64_t present = 0, absent = 0;
        for (unsigned long i = 0; i < rounds; i++) {
            p_result seen = p_real_dir(args[5]);
            present += seen == P_OK, absent += seen == P_MISSING;
            s_result got = archive_has_terminal_job(args[2], args[3], NULL);
            if (got == S_DAMAGED) {
                text why = {0};
                add(&why, "racer: damage in round "), add_number(&why, i, 0), add(&why, ", last hold "), add_hold(&why), add(&why, "\n");
                if (!why.failed) p_error(why.data);
                text_free(&why);
                return 9;
            }
            if (got != S_NOTHING) return 8;
        }
        text out = {0};
        add_number(&out, present, 0), add(&out, " "), add_number(&out, absent, 0), add(&out, "\n");
        if (!out.failed) p_print(out.data);
        text_free(&out);
        return 0;
    }
    /* --json-escape-many: stdin holds records of a 4-byte big-endian length and that many bytes; prints the JSON string
       of each on its own line. */
    if (count >= 2 && same(args[1], "--json-escape-many")) {
        char *in = NULL;
        size_t n = 0;
        if (p_input(64u << 20, &in, &n) != P_OK) return 100;
        text out = {0};
        for (size_t at = 0; at + 4 <= n;) {
            const unsigned char *h = (const unsigned char *)in + at;
            size_t k = ((size_t)h[0] << 24) | ((size_t)h[1] << 16) | ((size_t)h[2] << 8) | h[3];
            at += 4;
            if (k > n - at) break;
            json_string(&out, in + at, k), add(&out, "\n");
            at += k;
        }
        p_free(in);
        bool good = !out.failed && (!out.data || p_print(out.data));
        text_free(&out);
        return good ? 0 : 3;
    }
    /* --cwd <working folder> <helio words>: init resolves its folder against that working folder. */
    if (count >= 4 && same(args[1], "--cwd")) {
        helio_cwd_override = args[2];
        return helio(count - 2, args + 2);
    }
    /* --absolute <working folder> <folder>: the folder as an absolute path from that working folder (exit 2, and the
       reason on standard error, when it cannot be resolved), so Windows rules are tested on any host. */
    if (count >= 4 && same(args[1], "--absolute")) {
        text out = {0};
        const char *why = NULL;
        s_result r = place_absolute(&out, args[2], args[3], &why);
        if (r != S_OK) {
            p_error(why ? why : "failed");
            p_error("\n");
            text_free(&out);
            return r == S_REFUSED ? 2 : 3;
        }
        add(&out, "\n");
        bool good = !out.failed && p_print(out.data);
        text_free(&out);
        return good ? 0 : 3;
    }
    /* --json-escape: the JSON string of the bytes on stdin, and a newline. */
    if (count >= 2 && same(args[1], "--json-escape")) {
        char *in = NULL;
        size_t n = 0;
        if (p_input(1 << 20, &in, &n) != P_OK) return 100;
        text out = {0};
        json_string(&out, in, n);
        add(&out, "\n");
        p_free(in);
        bool good = !out.failed && p_print(out.data);
        text_free(&out);
        return good ? 0 : 3;
    }
    if (count >= 4 && same(args[1], "--read-session")) {
        store s = {.folder = args[2]};
        const char *lane = args[3];
        const char *sess = count >= 5 ? args[4] : "";
        session_info info = {0};
        s_result r = place_session(&s, lane, sess, &info);
        if (r == S_OK) print_one_session(NULL, &info);
        else if (s.why) p_error(s.why), p_error("\n");
        return (int)r;
    }
    if (count >= 6 && same(args[1], "--read-session-repo")) {
        store s = {.folder = args[2]};
        session_info info = {0};
        s_result r = place_session_repo(&s, args[3], args[4], args[5], &info);
        if (r == S_OK) print_one_session(NULL, &info);
        else if (s.why) p_error(s.why), p_error("\n");
        return (int)r;
    }
    if (count >= 3 && same(args[1], "--list-sessions")) {
        store s = {.folder = args[2]};
        p_result r = place_each_session(&s, print_one_session, NULL);
        return r == P_OK ? 0 : (int)r;
    }
    if (count >= 5 && same(args[1], "--check-stale")) {
        store s = {.folder = args[2]};
        uint64_t clock_now = 0;
        for (const char *p = args[4]; *p >= '0' && *p <= '9'; p++) clock_now = clock_now * 10 + (uint64_t)(*p - '0');
        message m = {0};
        s_result mr = store_message(&s, args[3], &m);
        if (mr != S_OK) {
            if (s.why) p_error(s.why), p_error("\n");
            return (int)mr;
        }
        job now = {0};
        bool ok = true;
        if (is_job(&m)) ok = store_job(&s, &m, &now) == S_OK;
        bool stale = ok && watch_classify_stale(&m, is_job(&m) ? &now : NULL, clock_now);
        p_print(stale ? "stale=1\n" : "stale=0\n");
        message_free(&m);
        return ok ? 0 : 3;
    }
#ifdef HELIO_TEST_HOOKS
    if (count >= 7 && same(args[1], "--dir")) return run_dir(count, args);
    if (count >= 5 && same(args[1], "--pause-lifetime")) return run_pause_lifetime(count, args);
    if (count >= 3 && same(args[1], "--remove-fail-flush")) {
        plat_fail_flush = true;
        return (int)p_remove(args[2]);
    }
    if (count >= 3 && same(args[1], "--fail-flush-cli")) {
        plat_fail_flush = true;
        return helio(count - 1, args + 1);
    }
    if (count >= 3 && same(args[1], "--fail-write-flush-cli")) {
        plat_fail_write_flush = true;
        return helio(count - 1, args + 1);
    }
    if (count >= 3 && same(args[1], "--fail-sync-cli")) {
        plat_fail_sync = true;
        return helio(count - 1, args + 1);
    }
    if (count >= 4 && same(args[1], "--log-reads")) {
        plat_read_log_path = args[2];
        plat_read_calls = 0;
        if (same(args[3], "--now") || same(args[3], "--pause-cli") || same(args[3], "--wiring-classify")) return racer(count - 2, args + 2);
        return rest(count - 2, args + 2);
    }
    /* --count-reads <words>: the call, then "racer: N reads" on standard error, counted in memory: a read log that could
       not be written is shorter, so a test does not take it for a cheap call. */
    if (count >= 3 && same(args[1], "--count-reads")) {
        int code = rest(count - 1, args + 1);
        text out = {0};
        add(&out, "racer: "), add_number(&out, plat_read_calls, 0), add(&out, " reads\n");
        if (!out.failed) p_error(out.data);
        text_free(&out);
        return code;
    }
    /* --wait-times <look ms> <read ms> <stages> <folder> <none|handle|memory> <helio words>: helio wait with those times in
       place of its own, paused at its looks look-<n>, each of which keeps nothing, an open folder or 4 KB.
       Then "racer: N looks" on standard error. */
    if (count >= 8 && same(args[1], "--wait-times")) {
        helio_wait_look_ms = (unsigned)parse_size(args[2]), helio_wait_read_ms = (unsigned)parse_size(args[3]);
        look_ctx ctx = {.base = {args[5], args[4], false}, .leak = args[6]};
        int code = helio_paused(count - 6, args + 6, on_look, &ctx);
        text out = {0};
        add(&out, "racer: "), add_number(&out, ctx.looks, 0), add(&out, " looks\n");
        if (!out.failed) p_error(out.data);
        text_free(&out);
        return ctx.base.timed_out ? PAUSE_TIMED_OUT : code;
    }
    /* --plant compute <millions> <helio words>, --plant reads <store> <helio words>: the call, after that many million steps of
       arithmetic, whose time the caller measures, or
       after a log that reads that whole store. */
    if (count >= 4 && same(args[1], "--plant")) {
        if (count >= 5 && same(args[2], "compute")) {
            uint64_t x = 1;
            for (uint64_t i = parse_size(args[3]) * 1000000ull; i; i--) x = (x ^ (x >> 7)) * 6364136223846793005ull + 1;
            volatile uint64_t kept = x;
            (void)kept;
            return helio(count - 3, args + 3);
        } else if (count >= 5 && same(args[2], "reads")) {
            char *log[] = {args[0], "log", "--all", "--store", args[3]};
            helio(5, log);
            return helio(count - 3, args + 3);
        }
        return 104;
    }
    if (count >= 4 && (same(args[1], "--fail-env") || same(args[1], "--fail-env-cli"))) {
        plat_fail_env = args[2];
        return helio(count - 2, args + 2);
    }
    if (count >= 4 && same(args[1], "--inbox-budget-cli")) {
        size_t v = 0;
        for (const char *p = args[2]; *p >= '0' && *p <= '9'; p++) v = v * 10 + (size_t)(*p - '0');
        helio_inbox_budget_override = v;
        return helio(count - 2, args + 2);
    }
    if (count >= 4 && same(args[1], "--fail-inbox-append-cli")) {
        size_t v = 0;
        for (const char *p = args[2]; *p >= '0' && *p <= '9'; p++) v = v * 10 + (size_t)(*p - '0');
        helio_fail_inbox_append_at = v;
        return helio(count - 2, args + 2);
    }
    if (count >= 3 && same(args[1], "--fail-hook-out-cli")) {
        helio_fail_hook_out = true;
        return helio(count - 1, args + 1);
    }
    if (count >= 3 && same(args[1], "--fail-seen-oom-cli")) {
        store_fail_seen_oom = true;
        return helio(count - 1, args + 1);
    }
    if (count >= 3 && same(args[1], "--fail-session-oom-cli")) {
        watch_fail_session_oom = true;
        return helio(count - 1, args + 1);
    }
    if (count >= 3 && same(args[1], "--fail-landed-oom-cli")) {
        store_fail_landed_oom = true;
        return helio(count - 1, args + 1);
    }
    if (count >= 3 && same(args[1], "--fail-ref-list-cli")) {
        wiring_fail_ref_list = 1;
        return helio(count - 1, args + 1);
    }
    if (count >= 3 && same(args[1], "--fail-archive-oom-cli")) {
        archive_fail_batch_oom = true;
        return helio(count - 1, args + 1);
    }
    if (count >= 3 && same(args[1], "--fail-archive-oom-persist-cli")) {
        archive_fail_batch_oom = true;
        archive_fail_batch_oom_persist = true;
        int rc = helio(count - 1, args + 1);
        plat_fail_alloc_after = 0;
        return rc;
    }
    if (count >= 3 && same(args[1], "--fail-archive-sync-oom-cli")) {
        archive_fail_sync_oom = true;
        int rc = helio(count - 1, args + 1);
        plat_fail_alloc_after = 0;
        return rc;
    }
    if (count >= 3 && same(args[1], "--fail-archive-hold-cli")) {
        archive_fail_daily_hold = true;
        return helio(count - 1, args + 1);
    }
    if (count >= 3 && same(args[1], "--fail-slot-remove-cli")) {
        archive_fail_slot_remove = true;
        if (same(args[2], "--pause-cli") || same(args[2], "--batch-size") || same(args[2], "--now"))
            return racer(count - 1, args + 1);
        return helio(count - 1, args + 1);
    }
    if (count >= 3 && same(args[1], "--fail-pub-remove-cli")) {
        archive_fail_pub_remove = true;
        if (same(args[2], "--pause-cli") || same(args[2], "--batch-size") || same(args[2], "--now"))
            return racer(count - 1, args + 1);
        return helio(count - 1, args + 1);
    }
    if (count >= 3 && same(args[1], "--fail-pub-list-cli")) {
        archive_fail_pub_list = true;
        if (same(args[2], "--pause-cli") || same(args[2], "--batch-size") || same(args[2], "--now"))
            return racer(count - 1, args + 1);
        return helio(count - 1, args + 1);
    }
    if (count >= 3 && same(args[1], "--fail-pub-read-cli")) {
        archive_fail_pub_read = true;
        if (same(args[2], "--pause-cli") || same(args[2], "--batch-size") || same(args[2], "--now"))
            return racer(count - 1, args + 1);
        return helio(count - 1, args + 1);
    }
    if (count >= 3 && same(args[1], "--fail-slot-done-cli")) {
        archive_fail_slot_done = 1;
        return helio(count - 1, args + 1);
    }
    if (count >= 3 && same(args[1], "--fail-slot-done-unflushed-cli")) {
        archive_fail_slot_done = 2;
        return helio(count - 1, args + 1);
    }
    if (count >= 3 && same(args[1], "--fail-slot-claim-unflushed-cli")) {
        archive_fail_slot_claim_unflushed = true;
        return helio(count - 1, args + 1);
    }
    if (count >= 3 && same(args[1], "--fail-unlink-ambiguous-cli")) {
        archive_fail_unlink_ambiguous = true;
        return helio(count - 1, args + 1);
    }
    if (count >= 3 && same(args[1], "--fail-slot-beat-cli")) {
        archive_fail_slot_beat = true;
        return helio(count - 1, args + 1);
    }
    if (count >= 4 && same(args[1], "--fail-slot-beat-after-cli")) {
        size_t v = 0;
        for (const char *p = args[2]; *p >= '0' && *p <= '9'; p++) v = v * 10 + (size_t)(*p - '0');
        archive_fail_slot_beat_after = v;
        return helio(count - 2, args + 2);
    }
    if (count >= 3 && same(args[1], "--fail-snapshot-hold-cli")) {
        helio_fail_snapshot_hold = true;
        return helio(count - 1, args + 1);
    }
    if (count >= 5 && same(args[1], "--fail-alloc-after-cli")) {
        size_t v = 0;
        for (const char *p = args[2]; *p >= '0' && *p <= '9'; p++) v = v * 10 + (size_t)(*p - '0');
        const char *marker = args[3];
        plat_fail_alloc_after = v;
        int rc = helio(count - 3, args + 3);
        plat_fail_alloc_after = 0;
        const char *tag = !plat_fail_alloc_fired ? "0\n" : plat_fail_alloc_in_reply ? "2\n" : "1\n";
        if (p_write(marker, tag, 2, true, "m") != P_OK) return 102;
        return rc;
    }
    if (count >= 4 && same(args[1], "--now")) {
        uint64_t v = 0;
        for (const char *p = args[2]; *p >= '0' && *p <= '9'; p++) v = v * 10 + (uint64_t)(*p - '0');
        plat_now_override = v;
        /* --now <us> --pause-cli ..., --inbox-budget-cli ..., --log-reads ..., or --fail-*-cli ...: that racer option under the fixed clock. */
        if (same(args[3], "--pause-cli") || same(args[3], "--inbox-budget-cli") || same(args[3], "--log-reads")
            || (starts(args[3], "--fail-") && len(args[3]) > 10 && same(args[3] + len(args[3]) - 4, "-cli")))
            return racer(count - 2, args + 2);
        return helio(count - 2, args + 2);
    }
    if (count >= 5 && same(args[1], "--now-list-step")) { /* --now-list-step <us> <step> <helio args>: clock moves on by step at each p_list entry */
        uint64_t v = 0, step = 0;
        for (const char *p = args[2]; *p >= '0' && *p <= '9'; p++) v = v * 10 + (uint64_t)(*p - '0');
        for (const char *p = args[3]; *p >= '0' && *p <= '9'; p++) step = step * 10 + (uint64_t)(*p - '0');
        plat_now_override = v, plat_now_step = 0, plat_list_step = step;
        if (same(args[4], "--pause-cli") || same(args[4], "--inbox-budget-cli")
            || (starts(args[4], "--fail-") && len(args[4]) > 10 && same(args[4] + len(args[4]) - 4, "-cli")))
            return racer(count - 3, args + 3);
        return helio(count - 3, args + 3);
    }
    if (count >= 5 && same(args[1], "--now-step")) { /* --now-step <us> <step> <helio args>: a clock that moves on by step at each reading */
        uint64_t v = 0, step = 0;
        for (const char *p = args[2]; *p >= '0' && *p <= '9'; p++) v = v * 10 + (uint64_t)(*p - '0');
        for (const char *p = args[3]; *p >= '0' && *p <= '9'; p++) step = step * 10 + (uint64_t)(*p - '0');
        plat_now_override = v, plat_now_step = step;
        if (same(args[4], "--pause-cli") || same(args[4], "--inbox-budget-cli")
            || (starts(args[4], "--fail-") && len(args[4]) > 10 && same(args[4] + len(args[4]) - 4, "-cli")))
            return racer(count - 3, args + 3);
        return helio(count - 3, args + 3);
    }
    if (count >= 4 && same(args[1], "--max-names")) {
        size_t lim = 0;
        for (const char *p = args[2]; *p >= '0' && *p <= '9'; p++) lim = lim * 10 + (size_t)(*p - '0');
        store_max_names = lim;
        return helio(count - 2, args + 2);
    }
    if (count >= 4 && same(args[1], "--batch-size")) {
        size_t lim = 0;
        for (const char *p = args[2]; *p >= '0' && *p <= '9'; p++) lim = lim * 10 + (size_t)(*p - '0');
        archive_batch_size = lim;
        if (same(args[3], "--pause-cli") || same(args[3], "--count-list-cli")
            || (starts(args[3], "--fail-") && len(args[3]) > 10 && same(args[3] + len(args[3]) - 4, "-cli")))
            return racer(count - 2, args + 2);
        return helio(count - 2, args + 2);
    }
    if (count >= 3 && same(args[1], "--count-list-cli")) {
        plat_list_calls = 0, plat_list_entries = 0, archive_emitted_cmps = 0, archive_month_cache_cmps = 0;
        bool chain = same(args[2], "--batch-size") || same(args[2], "--pause-cli") || same(args[2], "--now")
            || same(args[2], "--now-step") || same(args[2], "--now-list-step")
            || (starts(args[2], "--fail-") && len(args[2]) > 10 && same(args[2] + len(args[2]) - 4, "-cli"));
        int rc = chain ? racer(count - 1, args + 1) : helio(count - 1, args + 1);
        text line = {0};
        add(&line, "list_calls="), add_number(&line, plat_list_calls, 0);
        add(&line, " list_entries="), add_number(&line, plat_list_entries, 0);
        add(&line, " emitted_cmps="), add_number(&line, archive_emitted_cmps, 0);
        add(&line, " month_cache_cmps="), add_number(&line, archive_month_cache_cmps, 0), add(&line, "\n");
        if (!line.failed) p_error(line.data);
        text_free(&line);
        return rc;
    }
    if (count >= 4 && same(args[1], "--fail-list-after-cli")) {
        size_t v = 0;
        for (const char *p = args[2]; *p >= '0' && *p <= '9'; p++) v = v * 10 + (size_t)(*p - '0');
        plat_list_calls = 0, plat_fail_list_after = v;
        if (same(args[3], "--batch-size") || same(args[3], "--pause-cli") || same(args[3], "--count-list-cli"))
            return racer(count - 2, args + 2);
        return helio(count - 2, args + 2);
    }
#endif
    if (count >= 4 && same(args[1], "--archive-loop")) {
        const char *folder = args[2];
        int rounds = 0;
        for (const char *p = args[3]; *p >= '0' && *p <= '9'; p++) rounds = rounds * 10 + (*p - '0');
        text ready = {0}, go = {0};
        add(&ready, folder), add(&ready, "/ready."), add_number(&ready, p_tick(), 0);
        add(&go, folder), add(&go, "/go");
        if (p_write(ready.data, "x", 1, false, "r") != P_OK) return 100;
        char *gdata = NULL;
        size_t glen = 0;
        for (uint64_t until = p_now() + 30000000; p_read(go.data, 9, &gdata, &glen) != P_OK;)
            if (p_now() > until) return 101;
        p_free(gdata);
        text_free(&ready), text_free(&go);
        size_t total_moved = 0;
        for (int i = 0; i < rounds; i++) {
            size_t moved = 0;
            text rep = {0};
            plat_holds_refused = plat_holds_given_up = 0; /* counted per call, so its failures can be told apart */
            p_holds_call(); /* each round is a call: its first hold waits again */
            s_result r = archive_store(folder, 1, &moved, &rep, NULL, NULL);
            total_moved += moved;
            if (r == S_DAMAGED) {
                if (rep.length) p_error(rep.data);
                text hold = {0}; /* 0 given up means no folder hold failed in this call: each failure was another step */
                add(&hold, "racer: archive stopped, "), add_hold_counts(&hold), add(&hold, "\n");
                if (!hold.failed) p_error(hold.data);
                text_free(&hold), text_free(&rep);
                return 3;
            }
            text_free(&rep);
            if (r == S_NOTHING) break;
        }
        text out = {0};
        add_number(&out, (uint64_t)total_moved, 0), add(&out, "\n");
        if (!out.failed) p_print(out.data);
        text_free(&out);
        return 0;
    }
    if (count >= 6 && same(args[1], "--read-loop")) {
        const char *folder = args[2];
        int min_rounds = 0, live_count = 0;
        for (const char *p = args[3]; *p >= '0' && *p <= '9'; p++) min_rounds = min_rounds * 10 + (*p - '0');
        for (const char *p = args[4]; *p >= '0' && *p <= '9'; p++) live_count = live_count * 10 + (*p - '0');
        /* Load all eligible IDs from <folder>/watch_old.txt (one ID per line) so every round checks all live
           controls plus a rolling 1/10 slice of all 1,000 eligible IDs (100% coverage every 10 rounds). */
        text wf = {0};
        add(&wf, folder), add(&wf, "/watch_old.txt");
        char *wdata = NULL;
        size_t wlen = 0;
        if (wf.failed || p_read(wf.data, 200000, &wdata, &wlen) != P_OK) {
            text_free(&wf);
            p_free(wdata);
            return 103;
        }
        text_free(&wf);
        size_t old_cap = 1024, old_n = 0;
        char **old_ids = p_alloc(old_cap * sizeof(char *));
        if (!old_ids) {
            p_free(wdata);
            return 103;
        }
        for (char *p = wdata; *p;) {
            char *line = p;
            while (*p && *p != '\n' && *p != '\r') p++;
            if (*p) *p++ = 0;
            while (*p == '\n' || *p == '\r') p++;
            if (*line && old_n < old_cap) old_ids[old_n++] = line;
        }
        text ready = {0}, go = {0}, done = {0};
        add(&ready, folder), add(&ready, "/ready."), add_number(&ready, p_tick(), 0);
        add(&go, folder), add(&go, "/go");
        add(&done, folder), add(&done, "/done");
        if (p_write(ready.data, "x", 1, false, "r") != P_OK) return 100;
        char *gdata = NULL;
        size_t glen = 0;
        for (uint64_t until = p_now() + 30000000; p_read(go.data, 9, &gdata, &glen) != P_OK;)
            if (p_now() > until) return 101;
        p_free(gdata);
        text_free(&ready), text_free(&go);
        for (int i = 0;; i++) {
            store s = {0};
            if (store_open(&s, folder) != S_OK) {
                store_close(&s);
                text_free(&done);
                p_free(old_ids);
                p_free(wdata);
                return 3;
            }
            for (int k = 5; k < 5 + live_count && k < count; k++) {
                message m = {0};
                s_result mr = store_message(&s, args[k], &m);
                if (mr != S_OK) {
                    store_close(&s);
                    text_free(&done);
                    p_free(old_ids);
                    p_free(wdata);
                    return 4;
                }
                message_free(&m);
            }
            /* Verify 100% of ALL eligible IDs on EVERY SINGLE ROUND via live store list + archive month list
               (zero sampling, O(1) directory listings per round: every ID must be in messages/ OR archive/2025-02/!). */
            text adir = {0};
            add(&adir, folder), add(&adir, "/archive/2025-02");
            name_vec arch = {0};
            if (!adir.failed) {
                p_result al = p_list(adir.data, collect_post_names, &arch);
                if (al != P_OK && al != P_MISSING) {
                    name_vec_free(&arch);
                    text_free(&adir);
                    store_close(&s);
                    text_free(&done);
                    p_free(old_ids);
                    p_free(wdata);
                    return 6;
                }
                sort_names_simple(arch.names, arch.count);
            }
            for (size_t j = 0; j < old_n; j++) {
                text target = {0};
                add(&target, old_ids[j]), add(&target, ".post");
                bool found = !target.failed && (has_sorted_name(s.names, s.count, target.data) || has_sorted_name(arch.names, arch.count, target.data));
                text_free(&target);
                if (!found) {
                    /* Re-check archive directly once in case it moved between the two directory listings! */
                    message m = {0};
                    s_result mr = archive_read_message(&s, old_ids[j], &m);
                    message_free(&m);
                    if (mr != S_OK) {
                        name_vec_free(&arch);
                        text_free(&adir);
                        store_close(&s);
                        text_free(&done);
                        p_free(old_ids);
                        p_free(wdata);
                        return 5;
                    }
                }
            }
            name_vec_free(&arch);
            text_free(&adir);
            /* Also parse and verify full readable message bytes for a rotating window of 10 eligible IDs per round
               so every round checks both 100% membership across all 1,000 IDs and full message readability. */
            for (size_t w = 0; w < 10 && old_n > 0; w++) {
                const char *oid = old_ids[((size_t)i * 10 + w) % old_n];
                message m = {0};
                s_result mr = store_message(&s, oid, &m);
                if (mr != S_OK) {
                    message_free(&m);
                    mr = archive_read_message(&s, oid, &m);
                    if (mr != S_OK) {
                        store_close(&s);
                        text_free(&done);
                        p_free(old_ids);
                        p_free(wdata);
                        return 7;
                    }
                }
                message_free(&m);
            }
            store_close(&s);
            if (i + 1 >= min_rounds) {
                char *dd = NULL;
                size_t dl = 0;
                p_result dr = p_read(done.data, 9, &dd, &dl);
                p_free(dd);
                if (dr == P_OK) break;
            }
        }
        text_free(&done);
        p_free(old_ids);
        p_free(wdata);
        return 0;
    }
    if (count >= 2 && same(args[1], "--test-is-silent")) {
        const uint64_t T = 1000000000000ull; /* 1e12 us */
        const uint64_t M = 60000000ull;      /* 1 min in us */
        session_info sess[4] = {
            {.when = T - 10 * M, .lane = "os/apps", .session = "s-alive"},
            {.when = T - 200 * M, .lane = "os/apps", .session = "s-quiet"},
            {.when = T - 30 * M, .lane = "os/ui", .session = "s-ui"},
            {.when = T - 150 * M, .lane = "os/net", .session = ""},
        };
        /* 1. Active named session -> not silent. */
        job j1 = {.state = TAKEN, .when = T - 300 * M, .by = "os/apps", .session = "s-alive"};
        if (is_silent(sess, 4, &j1, T, 120 * M)) return 10;
        /* 2. Quiet named session, EVEN THOUGH sibling s-alive on same lane is active -> SILENT! */
        job j2 = {.state = TAKEN, .when = T - 300 * M, .by = "os/apps", .session = "s-quiet"};
        if (!is_silent(sess, 4, &j2, T, 120 * M)) return 11;
        /* 3. Named session missing from sessions[] -> falls back to j.when: recent take is alive, old take is silent. */
        job j3a = {.state = TAKEN, .when = T - 30 * M, .by = "os/apps", .session = "s-missing"};
        if (is_silent(sess, 4, &j3a, T, 120 * M)) return 12;
        job j3b = {.state = TAKEN, .when = T - 130 * M, .by = "os/apps", .session = "s-missing"};
        if (!is_silent(sess, 4, &j3b, T, 120 * M)) return 13;
        /* 4. Unnamed taker (session=="") -> uses max across ALL sessions of that lane (s-alive keeps os/apps alive). */
        job j4a = {.state = TAKEN, .when = T - 300 * M, .by = "os/apps", .session = ""};
        if (is_silent(sess, 4, &j4a, T, 120 * M)) return 14;
        /* 5. Unnamed taker whose only lane session is quiet -> SILENT. */
        job j4b = {.state = TAKEN, .when = T - 300 * M, .by = "os/net", .session = ""};
        if (!is_silent(sess, 4, &j4b, T, 120 * M)) return 15;
        /* 6. Boundary: exact == silent_us is silent; silent_us - 1 is not silent. */
        job j5 = {.state = TAKEN, .when = T - 120 * M, .by = "os/none", .session = "x"};
        if (!is_silent(sess, 4, &j5, T, 120 * M)) return 16;
        if (is_silent(sess, 4, &j5, T - 1, 120 * M)) return 17;
        /* 7. Clock skew (clock_now <= last) -> never silent, no underflow. */
        if (is_silent(sess, 4, &j5, T - 200 * M, 120 * M)) return 18;
        /* 8. Non-TAKEN states (OPEN, DONE, REFUSED) -> never silent. */
        job j6 = {.state = OPEN, .when = T - 500 * M, .by = "os/net", .session = ""};
        if (is_silent(sess, 4, &j6, T, 120 * M)) return 19;
        j6.state = DONE;
        if (is_silent(sess, 4, &j6, T, 120 * M)) return 20;
        j6.state = REFUSED;
        if (is_silent(sess, 4, &j6, T, 120 * M)) return 21;
        /* 9. Fresh take overrides stale session file (max(session.when, j.when)). */
        job j7 = {.state = TAKEN, .when = T - 5 * M, .by = "os/apps", .session = "s-quiet"};
        if (is_silent(sess, 4, &j7, T, 120 * M)) return 22;
        return 0;
    }
    /* --expiry <kind> <from> <to> <for-session or -> <sent-us> <now-us> [seen.<mark>...] [life:<lane>@<us>...]:
       prints archive_expiry's answer (not-yet, held or ready) for that message, with no store open. */
    if (count >= 8 && same(args[1], "--expiry")) {
        text id = {0};
        uint64_t sent = 0, now = 0;
        for (const char *p = args[6]; *p; p++) sent = sent * 10 + (uint64_t)(*p - '0');
        for (const char *p = args[7]; *p; p++) now = now * 10 + (uint64_t)(*p - '0');
        add_number(&id, sent, 0), add(&id, "-abc123");
        message m = {.id = id.data, .time = "", .kind = args[2], .from = args[3], .to = args[4], .for_session = same(args[5], "-") ? "" : args[5], .repository = ""};
        char *seen[64];
        expiry_life life[64];
        size_t ns = 0, nl = 0;
        if (count - 8 > 64) return p_error("racer: at most 64 marks and heartbeats\n"), 2;
        for (int i = 8; i < count; i++) {
            if (starts(args[i], "life:")) {
                const char *at = args[i] + 5;
                size_t n = 0;
                while (at[n] && at[n] != '@' && n + 1 < sizeof life[nl].lane) life[nl].lane[n] = at[n], n++;
                life[nl].lane[n] = 0;
                uint64_t w = 0;
                for (const char *p = at[n] == '@' ? at + n + 1 : ""; *p; p++) w = w * 10 + (uint64_t)(*p - '0');
                life[nl++].when = w;
            } else {
                seen[ns++] = args[i];
            }
        }
        expiry e = archive_expiry(&m, seen, ns, life, nl, now);
        text_free(&id);
        return p_print(e == EXPIRY_READY ? "ready\n" : e == EXPIRY_HELD ? "held\n" : "not-yet\n") ? 0 : 3;
    }
    if (count >= 2 && same(args[1], "--test-may-see")) {
        static const struct { const char *from, *to, *lane; bool expect; } cases[] = {
            {"os/main", "os/apps", "os/ui", true},
            {"os/main", "os/all", "os/ui", true},
            {"alpha/dev", "beta/dev", "alpha/other", true},
            {"alpha/dev", "beta/dev", "beta/other", true},
            {"alpha/dev", "beta/dev", "beta/dev", true},
            {"alpha/dev", "beta/dev", "gamma/dev", false},
            {"os/main", "os/apps", "os2/apps", false},
            {"os2/main", "os2/apps", "os/apps", false},
            {"os/main", "os/apps", "", false},
            {"os/main", "os/apps", "os/all", false},
            {"os/main", "os/apps", "badlane", false},
        };
        for (size_t i = 0; i < sizeof cases / sizeof *cases; i++) {
            message m = {.from = cases[i].from, .to = cases[i].to};
            if (may_see(&m, cases[i].lane) != cases[i].expect) return (int)(10 + i);
        }
        static const struct { const char *path; size_t root; bool win; } roots[] = {
            {"/", 1, false},
            {"/tmp/repo\\", 1, false},
            {"C:\\", 3, true},
            {"C:\\work\\sub", 3, true},
            {"\\\\server\\share\\work", 14, true},
            {"\\\\?\\C:\\work\\sub", 7, true},
            {"\\\\?\\UNC\\server\\share\\work", 20, true},
            {"\\\\?\\unc\\srv\\shr", 15, true},
            {"\\\\.\\C:\\work", 7, true},
            {"relative/path", 0, false},
        };
        for (size_t i = 0; i < sizeof roots / sizeof *roots; i++) {
            bool w = false;
            size_t got = place_path_root_len(roots[i].path, &w);
            if (got != roots[i].root || w != roots[i].win) return (int)(40 + i);
        }
        return 0;
    }
    /* --queue <store folder> <lane> [after-first]: a queue driver. It says it is ready, waits for <folder>/go, then runs the queue form of
       take (helio take --kind request --lane <lane>) until the queue is empty, one job id a line on standard output
       (the working folder holds the helio.conf); with after-first it waits until some job is taken first. Exits with the number of jobs it took, 101 when go never came, 102
       when a call failed. */
    if (count >= 4 && same(args[1], "--queue")) {
        char *data = NULL;
        size_t length = 0;
        text go = {0}, ready = {0};
        add(&ready, args[2]), add(&ready, "/ready."), add_number(&ready, p_tick(), 0);
        add(&go, args[2]), add(&go, "/go");
        if (p_write(ready.data, "x", 1, false, "r") != P_OK) return 100;
        for (uint64_t until = p_now() + 30000000; p_read(go.data, 9, &data, &length) != P_OK;)
            if (p_now() > until) return 101;
        p_free(data);
        text_free(&go);
        text_free(&ready);
        if (count >= 5 && same(args[4], "after-first")) { /* wait until some job has been taken, by anyone */
            text messages = {0};
            add(&messages, args[2]), add(&messages, "/messages");
            for (uint64_t until = p_now() + 30000000; !messages.failed && p_now() < until;) {
                bool taken = false;
                p_list(messages.data, any_taken_step, &taken);
                if (taken) break;
            }
            text_free(&messages);
        }
        char *call[] = {"helio", "take", "--kind", "request", "--lane", args[3], "--store", args[2]};
        int took = 0;
        for (;;) {
            int rc = helio((int)(sizeof call / sizeof *call), call);
            if (rc == 1) return took;
            if (rc != 0) return 102;
            took++;
        }
    }
    if (count >= 2 && same(args[1], "--wiring-templates")) {
        text out = {0};
        json_list root = json_object(&out);
        json_put_number(&root, "current", (uint64_t)HELIO_WIRING);
        json_key(&root, "versions");
        json_list arr = json_array(&out);
        for (unsigned v = 0; v <= (unsigned)HELIO_WIRING + 1; v++) {
            const wiring_template *t = wiring_template_for(v);
            json_key(&arr, NULL);
            if (!t) {
                add(&out, "null");
            } else {
                json_list obj = json_object(&out);
                json_put_number(&obj, "version", t->version);
                json_put_text(&obj, "conf_wiring_line", t->conf_wiring_line);
                json_put_text(&obj, "hook_type", t->hook_type);
                json_put_text(&obj, "hook_command", t->hook_command);
                json_put_text(&obj, "hook_timeout", t->hook_timeout);
                json_key(&obj, "hook_events");
                json_list hev = json_array(&out);
                for (size_t j = 0; j < t->hook_event_count; j++)
                    json_key(&hev, NULL), json_text(&out, t->hook_events[j]);
                json_array_end(&hev);
                json_put_text(&obj, "agents_rule", t->agents_rule);
                json_object_end(&obj);
            }
        }
        json_array_end(&arr);
        json_object_end(&root);
        add(&out, "\n");
        bool ok = !out.failed && p_print(out.data);
        text_free(&out);
        return ok ? 0 : 3;
    }
    if (count >= 4 && same(args[1], "--p-contained")) {
        bool ok = p_contained(args[2], args[3]);
        p_print(ok ? "contained=1\n" : "contained=0\n");
        return ok ? 0 : 1;
    }
    if (count >= 2 && same(args[1], "--wiring-hash")) {
        char *buf = NULL;
        size_t blen = 0;
        p_result ir = p_input(2u * 1024u * 1024u, &buf, &blen);
        if (ir != P_OK) return 3;
        char hex[65];
        bool ok = wiring_hash_bytes(buf ? buf : "", blen, hex);
        p_free(buf);
        if (!ok) return 3;
        text out = {0};
        add(&out, hex), add(&out, "\n");
        bool printed = !out.failed && p_print(out.data);
        text_free(&out);
        return printed ? 0 : 3;
    }
    if (count >= 5 && same(args[1], "--wiring-replace")) {
        int idx = 2;
        const char *p_stages = NULL, *p_dir_sig = NULL;
        while (idx < count) {
            if (same(args[idx], "--pause") && idx + 2 < count) {
                p_stages = args[idx + 1];
                p_dir_sig = args[idx + 2];
                idx += 3;
            } else if (same(args[idx], "--fail-sync")) {
                plat_fail_sync = true;
                idx++;
            } else if (same(args[idx], "--fail-write-flush")) {
                plat_fail_write_flush = true;
                idx++;
            } else {
                break;
            }
        }
        if (idx + 3 > count) return 104;
        const char *folder = args[idx], *file = args[idx + 1], *exp = args[idx + 2];
        if (same(exp, "-")) exp = NULL;
        char *buf = NULL;
        size_t blen = 0;
        p_result ir = p_input(2u * 1024u * 1024u, &buf, &blen);
        if (ir != P_OK) return 3;
        p_holds_call();
        unsigned long held_before = p_holds_held();
        pause_ctx pctx = {p_dir_sig ? p_dir_sig : "", p_stages ? p_stages : "", false};
        if (p_stages && p_dir_sig) {
            wiring_pause_fn = on_pause;
            wiring_pause_user = &pctx;
        }
        char err_buf[256] = {0};
        const char *why = NULL;
        s_result sr = wiring_replace(folder, file, exp, buf ? buf : "", blen, err_buf, sizeof err_buf, &why);
        wiring_pause_fn = NULL;
        wiring_pause_user = NULL;
        p_free(buf);
        if (pctx.timed_out) return PAUSE_TIMED_OUT;
        bool held = p_holds_held() > held_before;
        text out = {0};
        json_list root = json_object(&out);
        json_put_bool(&root, "ok", sr == S_OK);
        if (sr != S_OK) {
            json_put_text(&root, "status", sr == S_REFUSED ? "refused" : "damaged");
            json_put_bool(&root, "held", held);
            json_put_text(&root, "error", why ? why : "wiring replace failed");
        }
        json_object_end(&root);
        add(&out, "\n");
        bool printed = !out.failed && p_print(out.data);
        text_free(&out);
        if (!printed) return 3;
        return sr == S_OK ? 0 : (sr == S_REFUSED ? 2 : 3);
    }
    if (count >= 3 && same(args[1], "--wiring-classify")) {
        wiring_report rep = {0};
        const char *why = NULL;
        s_result sr = wiring_classify(args[2], &rep, &why);
        if (sr != S_OK) {
            text err = {0};
            add(&err, why ? why : "wiring classify failed"), add(&err, "\n");
            if (!err.failed) p_error(err.data);
            text_free(&err);
            return sr == S_REFUSED ? 2 : 3;
        }
        text out = {0};
        json_list root = json_object(&out);
        json_put_bool(&root, "has_identity", rep.has_identity);
        json_put_text(&root, "project", rep.has_identity ? rep.project : NULL);
        json_put_text(&root, "lane", rep.has_identity ? rep.lane : NULL);
        json_put_text(&root, "repository", rep.has_identity && *rep.repository ? rep.repository : NULL);
        if (rep.conf_wiring) json_put_number(&root, "conf_wiring", rep.conf_wiring);
        else json_put_null(&root, "conf_wiring");
        json_put_number(&root, "files_inspected", rep.files_inspected);
        json_put_bool(&root, "ref_limit_hit", rep.ref_limit_hit);
        json_put_number(&root, "refs_oversized", rep.refs_oversized);
        json_put_bool(&root, "refs_traversal_limit_hit", rep.refs_traversal_limit_hit);
        json_put_bool(&root, "refs_complete", rep.refs_complete);
        json_put_text(&root, "refs_partial_reason", rep.refs_complete ? NULL : rep.refs_partial_reason);
        json_key(&root, "points");
        json_list pts = json_array(&out);
        for (size_t i = 0; i < WIRING_POINT_COUNT; i++) {
            const wiring_point *pt = &rep.points[i];
            json_key(&pts, NULL);
            json_list po = json_object(&out);
            json_put_text(&po, "agent", pt->agent);
            json_put_text(&po, "file", pt->file);
            json_put_text(&po, "kind", pt->kind);
            json_put_text(&po, "state", wiring_state_name(pt->state));
            if (pt->version) json_put_number(&po, "version", pt->version);
            else json_put_null(&po, "version");
            json_put_bool(&po, "unversioned", pt->unversioned);
            json_put_text(&po, "what", pt->what);
            json_object_end(&po);
        }
        json_array_end(&pts);
        json_key(&root, "references");
        json_list refs = json_array(&out);
        for (size_t i = 0; i < rep.ref_count; i++) {
            json_key(&refs, NULL);
            json_list ro = json_object(&out);
            json_put_text(&ro, "file", rep.refs[i].file);
            json_key(&ro, "agents");
            json_list ag = json_array(&out);
            if (rep.refs[i].agents & WIRING_AGENT_CLAUDE) json_key(&ag, NULL), json_text(&out, "claude");
            if (rep.refs[i].agents & WIRING_AGENT_CODEX) json_key(&ag, NULL), json_text(&out, "codex");
            if (rep.refs[i].agents & WIRING_AGENT_ANTIGRAVITY) json_key(&ag, NULL), json_text(&out, "antigravity");
            json_array_end(&ag);
            json_object_end(&ro);
        }
        json_array_end(&refs);
        json_object_end(&root);
        add(&out, "\n");
        wiring_report_free(&rep);
        bool ok = !out.failed && p_print(out.data);
        text_free(&out);
        return ok ? 0 : 3;
    }
    if (count >= 2 && same(args[1], "--place-wiring")) {
        place p = {0};
        const char *why = NULL;
        if (place_open(&p, &why) != S_OK) {
            text err = {0};
            add(&err, why ? why : "helio.conf error"), add(&err, "\n");
            if (!err.failed) p_error(err.data);
            text_free(&err);
            place_close(&p);
            return 2;
        }
        text out = {0};
        add(&out, "found="), add_number(&out, p.found ? 1 : 0, 0);
        add(&out, " wiring="), add_number(&out, p.wiring, 0);
        add(&out, " silent="), add_number(&out, p.silent_minutes, 0);
        add(&out, "\n");
        if (!out.failed) p_print(out.data);
        text_free(&out);
        place_close(&p);
        return 0;
    }
    if (count >= 4 && same(args[1], "--post-subject")) {
        store s = {.folder = args[2]};
        message m = {.from = "os/main", .to = "os/apps", .kind = "headsup", .about = "", .urgency = "next", .re = "", .subject = args[3], .body = "b"};
        text id = {0};
        s_result r = store_post(&s, &m, NULL, &id);
        text_free(&id);
        if (r == S_OK) return 0;
        p_error("helio: "), p_error(s.why ? s.why : "(no reason)"), p_error("\n");
        return r == S_REFUSED ? 2 : 3;
    }
    if (count >= 3 && same(args[1], "--post-overlong-body")) {
        size_t n = MOST_BODY + 1;
        char *buf = p_alloc(n + 1);
        if (!buf) return 3;
        for (size_t i = 0; i < n; i++) buf[i] = 'a';
        buf[n] = 0;
        store s = {.folder = args[2]};
        message m = {.from = "os/main", .to = "os/apps", .kind = "headsup", .about = "", .urgency = "next", .re = "", .subject = "body limit check", .body = buf};
        text id = {0};
        s_result r = store_post(&s, &m, NULL, &id);
        text_free(&id);
        p_free(buf);
        if (r == S_OK) return 0;
        p_error("helio: "), p_error(s.why ? s.why : "(no reason)"), p_error("\n");
        return r == S_REFUSED ? 2 : 3;
    }
    if (count >= 2 && same(args[1], "--pause")) return run_pause(count, args);
    if (count >= 4 && same(args[1], "--pause-cli")) {
        pause_ctx ctx = {args[3], args[2], false};
        int code = helio_paused(count - 3, args + 3, on_pause, &ctx);
        if (ctx.timed_out) return p_error("racer: a pause timed out before the test resumed it\n"), PAUSE_TIMED_OUT;
        return code;
    }
    /* --setup-cli [--stop-after N] [--fail-flush-write N] [--upgrade-text TEXT] [--pause STAGE DIR N] -- <helio args...> */
    if (count >= 3 && same(args[1], "--setup-cli")) {
        int i = 2;
        int stop_after = 0, fail_flush = 0, pause_hit = 0;
        const char *pstage = NULL, *pdir = NULL;
        while (i < count && !same(args[i], "--")) {
            if (same(args[i], "--stop-after") && i + 1 < count) {
                stop_after = parse_small_int(args[++i]); i++;
            } else if (same(args[i], "--fail-flush-write") && i + 1 < count) {
                fail_flush = parse_small_int(args[++i]); i++;
            } else if (same(args[i], "--upgrade-text") && i + 1 < count) {
                wiring_upgrade_other_text = args[++i]; i++;
            } else if (same(args[i], "--pause") && i + 3 < count) {
                pstage = args[++i]; pdir = args[++i];
                pause_hit = parse_small_int(args[++i]); i++;
            } else return 2;
        }
        if (i >= count || !same(args[i], "--") || i + 1 >= count) return 2;
        int cli_start = i + 1;
        wiring_stop_after_writes = stop_after;
        wiring_fail_flush_on_write = fail_flush;
        setup_pause_ctx sctx = { { pdir, pstage, false }, pstage, pause_hit, 0 };
        int code = (pstage && pdir)
            ? helio_paused(count - cli_start, args + cli_start, on_setup_pause_nth, &sctx)
            : helio_paused(count - cli_start, args + cli_start, NULL, NULL);
        wiring_stop_after_writes = 0;
        wiring_fail_flush_on_write = 0;
        plat_fail_write_flush = 0;
        if (sctx.base.timed_out) return p_error("racer: a pause timed out before the test resumed it\n"), PAUSE_TIMED_OUT;
        return code;
    }
    char *data = NULL;
    size_t length = 0;
    text go = {0}, ready = {0};
    add(&ready, args[1]), add(&ready, "/ready."), add_number(&ready, p_tick(), 0);
    add(&go, args[1]), add(&go, "/go");
    if (p_write(ready.data, "x", 1, false, "r") != P_OK) return 100;
    for (uint64_t until = p_now() + 30000000; p_read(go.data, 9, &data, &length) != P_OK;)
        if (p_now() > until) return 101;
    p_free(data);
    text_free(&go);
    text_free(&ready);
    store s = {.folder = args[1]};
    int won = 0;
    for (int i = 3; i < count; i++) {
        s_result result = store_take(&s, args[i], (actor){.lane = args[2], .session = ""}, NULL);
        if (result == S_OK) won++;
        else if (result != S_REFUSED) {
            p_error("racer: take "), p_error(args[i]), p_error(result == S_NOTHING ? ": nothing: " : ": damaged: ");
            p_error(s.why ? s.why : "(no reason)"), p_error("\n");
            return 102;
        }
    }
    return won;
}
