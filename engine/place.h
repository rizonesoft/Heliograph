/* Where a session is: the repository's helio.conf, and who else is there.

   helio.conf has one "name: value" a line:
     project: impossible        the project, as in project/lane
     lane: apps                 the lane of a session here that names none
     repository: heliograph     optional repository identity
     silent: 120                optional minutes before a taker is silent (default 120)
     wiring: 2                  optional wiring version from 1 to HELIO_WIRING
     path: ui/ apps             this lane owns what is under ui/ (any number) */
#pragma once
#include "store.h"

enum { PLACE_SILENT_DEFAULT = 120, PLACE_LEGACY_REPOS = 16, PLACE_HOST_WINDOWS = 1u << 0, PLACE_HOST_LINUX = 1u << 1 };

typedef struct place {
    char *file;
    bool found;
    char project[36], lane[36], repository[36];
    uint64_t silent_minutes;
    uint64_t wiring;
    bool wiring_conflict;
    char why[128];
} place;

typedef struct repo_time {
    char name[36];
    uint64_t when;
} repo_time;

typedef struct session_info {
    uint64_t when;
    uint64_t order;       /* one past the session's highest order when written; older records have 0 */
    uint64_t agent_order; /* the order of the write that last named the agent */
    uint64_t agent_when;  /* when the agent was last named; a record without the line counts its own time */
    uint64_t newest;      /* from place_session: the newest time of any of the session's keys; `when` stays this record's own */
    uint64_t found_agent_when; /* when an inferred agent was recorded */
    uint64_t silent_us;        /* project silent threshold in force when this heartbeat was written (0 on legacy records) */
    char lane[72];
    char agent[16];
    char found_agent[16]; /* inferred from a single integration session variable */
    char repository[36];
    char session[72];
    repo_time legacy_repos[PLACE_LEGACY_REPOS];
    size_t legacy_repo_count;
    uint8_t hosts;        /* bitmask of PLACE_HOST_WINDOWS | PLACE_HOST_LINUX; 0 when absent */
    bool legacy;
} session_info;

s_result place_open(place *p, const char **why); /* from this folder or one above it */
/* Parses helio.conf bytes already read from a single folder into p (without walking parent folders). */
s_result place_parse_conf(place *p, const char *data, size_t file_len, const char **why);
/* Validates a project and lane pair using the same address rules as helio.conf. */
bool place_pair_ok(const char *project, const char *lane);
void place_close(place *p);

/* Records this repository's configured silence threshold in the store when it differs
   from the stored value, and resolves the silence threshold in microseconds for a project.
   An edit to silent: in helio.conf becomes shared-store-authoritative on the next helio
   call in that repository. place_silent_us returns P_OK on live/stored/absent-default and
   P_FAILED on I/O error or corrupt stored threshold. */
p_result place_record_silent(store *s, const place *here);
p_result place_silent_us(const store *s, const place *here, const char *project, uint64_t *out_us);

/* "project/lane" for a path, from the longest owner; "" when nobody owns it. */
void place_owner(const place *p, const char *path, text *to);

bool place_parse_session(const char *data, size_t length, session_info *out);
/* written, when given, is the record this call wrote (as read back from disk when it was verified). */
s_result place_hello(store *s, const char *lane, const char *agent, const char *found, const char *repository, const char *session, session_info *written);
s_result place_session(store *s, const char *lane, const char *session, session_info *out);
s_result place_session_repo(store *s, const char *lane, const char *session, const char *repository, session_info *out);
/* The session's last sign of life in one repository, or in any when repository is empty. */
uint64_t place_session_repo_when(const session_info *info, const char *repository);
p_result place_each_session(store *s, bool (*each)(void *user, const session_info *info), void *user);
p_result place_lane_worked(store *s, const char *lane, bool *worked);
p_result place_lane_sessions(store *s, const char *lane, bool (*each)(void *user, const session_info *info), void *user);
p_result place_lane_sessions_repo(store *s, const char *lane, const char *repository, bool (*each)(void *user, const session_info *info), void *user);

/* A lane of this project (and repository, when non-empty), other than me, said hello within the time. */
s_result place_busy(store *s, const char *project, const char *repository, const char *me, uint64_t within, bool *busy);

/* Root prefix length of an absolute path; sets *win_out when Windows separators apply. */
size_t place_path_root_len(const char *path, bool *win_out);

s_result place_absolute(text *out, const char *cwd, const char *folder, const char **why);
