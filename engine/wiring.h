/* Versioned wiring templates and read-only folder classifier for helio setup. */
#pragma once
#include "place.h"

enum {
    WIRING_POINT_COUNT = 4,
    WIRING_CONF_MAX_BYTES = 65536,
    WIRING_REF_MAX_FILES = 200,
    WIRING_REF_MAX_BYTES = 262144,
    WIRING_REF_MAX_ENTRIES = 4096,
    WIRING_REF_MAX_DIRS = 512,
    WIRING_AGENT_CLAUDE = 1u << 0,
    WIRING_AGENT_CODEX = 1u << 1,
    WIRING_AGENT_ANTIGRAVITY = 1u << 2
};

typedef enum {
    WIRING_MISSING,
    WIRING_OLD,
    WIRING_EDITED,
    WIRING_CURRENT
} wiring_state;

typedef struct {
    unsigned version;
    const char *conf_wiring_line; /* NULL for version 1 (unversioned helio.conf) */
    const char *hook_type;
    const char *hook_command;
    const char *hook_timeout;
    const char *hook_events[2];
    size_t hook_event_count;
    const char *agents_rule;
} wiring_template;

typedef struct {
    const char *agent;
    const char *file;
    const char *kind;
    bool exists;
    wiring_state state;
    unsigned version;
    bool unversioned;
    char what[160];
} wiring_point;

typedef struct {
    char *file;
    uint8_t agents;
} wiring_ref;

typedef struct {
    bool is_git;
    bool has_identity;
    char project[36], lane[36], repository[36];
    unsigned conf_wiring;
    size_t upgrade_conf_plus;
    size_t upgrade_conf_minus;
    char *upgrade_diff;
    char *upgrade_text; /* the whole upgraded helio.conf, and the hash of the bytes it was made from */
    size_t upgrade_length;
    char upgrade_hash[65];
    wiring_point points[WIRING_POINT_COUNT];
    wiring_ref *refs;
    size_t ref_count;
    size_t ref_cap;
    size_t files_inspected;
    size_t refs_oversized;
    size_t refs_entries_seen;
    size_t refs_dirs_visited;
    bool ref_limit_hit;
    bool refs_traversal_limit_hit;
    bool refs_complete;
    char refs_partial_reason[96];
} wiring_report;

/* Returns the template for wiring version 1..HELIO_WIRING, or NULL when out of range. */
const wiring_template *wiring_template_for(unsigned version);

/* Human-readable state name: "missing", "old", "edited", "current". */
const char *wiring_state_name(wiring_state s);

/* Classifies folder's wiring points and references without writing. Returns S_OK on completed classification
   (including syntax damage recorded on points as WIRING_EDITED), S_REFUSED when folder does not exist, or S_DAMAGED
   on operational/containment/read/allocation failure. */
s_result wiring_classify(const char *folder, wiring_report *out, const char **why);

void wiring_report_free(wiring_report *report);

/* Computes the lowercase 64-char SHA-256 hex digest of data[0..length) into out_hex[65]. */
bool wiring_hash_bytes(const char *data, size_t length, char out_hex[65]);

/* Contained, conflict-safe write of a wiring file inside folder.
   - file is a relative path inside folder (e.g. "helio.conf", ".claude/settings.json", "AGENTS.md").
   - expected_hash is the 64-char lowercase SHA-256 hex digest of the existing file when replacing,
     or NULL when creating a file expected not to exist yet (an empty string "" is refused as an invalid hash).
   - On failure, formats the diagnostic into err_buf (if non-NULL and err_cap > 0) and sets *why.
   - Returns S_OK on verified write, S_REFUSED on containment/link or concurrent-change conflict,
     or S_DAMAGED on operational failure (P_HELD, P_TOO_LARGE, I/O error, or post-publish P_UNFLUSHED). */
s_result wiring_replace(const char *folder, const char *file, const char *expected_hash,
                        const char *data, size_t length, char *err_buf, size_t err_cap, const char **why);

typedef struct {
    char file[64];
    char how[16]; /* "new", "merged" or "upgraded" */
} wiring_setup_written;

typedef struct {
    char file[64];
    char why[192];
} wiring_setup_left;

typedef struct {
    wiring_setup_written written[WIRING_POINT_COUNT];
    size_t written_count;
    wiring_setup_left left[WIRING_POINT_COUNT];
    size_t left_count;
    bool published_unflushed;
    char err[256];
} wiring_setup_result;

/* Adds missing wiring to folder for the selected agents (WIRING_AGENT_* bitmask), checking every refusal
   and building every proposed output before creating any directory or writing any file, writing helio.conf
   last through wiring_replace with cross-file pre-publish revalidation. */
s_result wiring_setup_add(const char *folder, const char *project, const char *lane, const char *repository,
                          uint8_t agents, wiring_setup_result *out, const char **why);

/* Rewrites every old point of folder to the current wiring through the guarded write of wiring_replace, and leaves edited
   points, missing points and references alone. report then says what the folder held before: its counts and its diff are
   those of the write, and what was left is read from it. It is empty (points[0].file is NULL) when the folder was refused
   or could not be read. The caller frees it with wiring_report_free in every case. */
s_result wiring_setup_upgrade(const char *folder, wiring_report *report, wiring_setup_result *out, const char **why);

#ifdef HELIO_TEST_HOOKS
extern const char *wiring_upgrade_other_text; /* bytes to publish in place of the upgraded helio.conf */
extern void (*wiring_pause_fn)(void *user, const char *stage);
extern void *wiring_pause_user;
extern int wiring_fail_ref_list;
extern int wiring_stop_after_writes;
extern int wiring_fail_flush_on_write;
#endif
