/* Messages, and for a job one numbered chain of events. Every file is made once.
   A change to a job is the next link of its chain: it is decided from the links
   before it, and when someone else made that link first it is decided again. */
#pragma once
#include "base.h"

enum { MOST_BODY = 16384, MOST_FILE = 32768, MOST_SESSION_FILE = 2048, MOST_NOTE = 1000, MOST_LINKS = 1000, MOST_NAMES = 500000 };
typedef enum { S_OK, S_NOTHING, S_REFUSED, S_DAMAGED } s_result; /* also the exit codes */
typedef enum { OPEN, TAKEN, DONE, REFUSED } job_state;

typedef struct message {
    char *file; /* owns the strings below */
    const char *id, *time, *from, *to, *for_session, *repository, *kind, *about, *urgency, *re, *subject, *body;
    uint64_t due; /* microseconds since 1970, or 0 */
    bool archived;
} message;

typedef struct store {
    const char *folder;
    char **names; /* sorted */
    size_t count, capacity;
    bool failed;
    const char *why; /* after S_REFUSED or S_DAMAGED */
    void (*pause)(void *user, const char *stage);
    void *pause_user;
    bool read_snapshot;
    bool no_archive;
    struct cache *cache; /* of messages/, or NULL: see cache.h */
    struct session_files *sessions; /* one listing of sessions/ for the whole read, or NULL: each reader looks itself */
    struct archive_month_names *months; /* of a fixed read: see archive_may_hold */
    bool fixed; /* all is read from the listing made at the start: store_open_fixed */
    bool moved; /* a file of messages/ that listing names is gone */
} store;

/* Who acts. A lane may have several sessions after each other; when both the
   taker and the caller name theirs, they must be the same. */
typedef struct actor {
    const char *lane, *session, *repository;
} actor;

typedef struct job {
    job_state state;
    unsigned links;
    char by[72], session[72], repository[40]; /* the taker (or who closed it), and scoped repo if any */
    char taker[72], taker_session[72];        /* who holds the take in force (a release clears it); empty when none */
    char closer[72];                          /* the lane of the done or refuse step; empty while the job is not closed */
    uint64_t when;                            /* of the last step */
    uint64_t since;                           /* of the last step that is no takeover's release: see job_since */
    bool from_archive;                        /* true when replayed from archive/<YYYY-MM>/ */
    bool withdrawn;                           /* refused by its sender's lane while it was open */
} job;

/* The time from which the silence of the session that a job is for counts, with its heartbeats: the post, or the last step.
   A release in place of an ended session does not count, because it says nothing of the session the job is for. */
uint64_t job_since(const message *m, const job *now);

bool store_id_ok(const char *id); /* 8..40 of 0-9, a-f and a dash that is not first */
bool address_ok(const char *address, bool may_be_all); /* project/lane, or project/all */
bool repo_ok(const char *repo);                        /* valid non-empty repository name (same grammar as lane, not "all") */
bool session_ok(const char *session); /* empty, or 1..64 bytes unchanged by clean(..., true) */
s_result store_open(store *s, const char *folder);
/* The same with the cache of cache.h, for a command that looks through the whole store for what is new or open. */
s_result store_open_cached(store *s, const char *folder);
/* The same for a command that says what is live now and reads nearly every file: one listing of messages/ and one of
   sessions/ hold for the whole read, and nothing asks the store whether a post is still there. store_look_again says that
   at the end. Without a cache this is store_open. */
s_result store_open_fixed(store *s, const char *folder);
/* Copies every file of messages/ that has no copy yet, several at a time: the first of a fixed read. */
void store_fetch(store *s);
/* S_OK: every post of the listing is still there. S_REFUSED: something was archived meanwhile, so what was read is of no
   use. S_DAMAGED: messages/ cannot be listed. S_OK at once for a store that was not opened fixed. */
s_result store_look_again(store *s);
/* The names in sessions/, and one of its files: from the fixed listing and the cache, or from the store. A file that the
   listing names and that is gone is P_MISSING: the next call of store_each_session_file lists the folder again, so that
   its reader comes to an end, and store_look_again throws the answer away, which would mix two listings. */
p_result store_each_session_file(const store *s, bool (*each)(void *user, const char *name), void *user);
p_result store_read_session_file(const store *s, const char *name, size_t most, char **data, size_t *length);
void store_close(store *s);
s_result store_message(store *s, const char *id, message *out);
s_result store_message_live(store *s, const char *id, message *out);
void message_free(message *m);

/* With a key, sending the same again gives the first message and no second one. */
s_result store_post(store *s, const message *m, const char *key, text *id);
/* What a job change tells its caller: the job as it is after the step this call wrote (a later step of a peer is not
   described), or, when the change was refused, as it stands. has_job is false when no job was read (an id the caller
   cannot see, a message that is not a job, a chain that cannot be read). jc may be NULL. */
typedef struct job_change {
    bool has_job;
    job now;
    bool waits;     /* refused because the session it is for, or that took it, has not ended */
    bool published; /* this call's own step reached the store, whatever came after (a refusal then is not a lost race) */
} job_change;
s_result store_take(store *s, const char *id, actor me, job_change *jc);
/* The same, and a named session of the lane also takes an open job limited to another one that ended says has ended (S_OK;
   S_NOTHING: it has not, S_DAMAGED: that cannot be read). The step names that session in its instead-of line. */
typedef s_result (*session_ended)(store *s, const message *m, const job *now, void *user);
s_result store_take_ended(store *s, const char *id, actor me, session_ended ended, void *user, job_change *jc);
/* A named session of the lane that holds the take takes the job over from the session that took it, when taker_gone says that
   it has ended. Two steps: a release that names the ended session in its instead-of line, and a take by the rules of
   store_take_ended. The first decides for both: when the job is for that same
   session, a sign of life after the release does not undo it. A stop between them leaves an open job. taker_gone may set s->why to the words of a refusal. */
s_result store_take_over(store *s, const char *id, actor me, session_ended taker_gone, session_ended ended, void *user, job_change *jc);
/* The sender's lane closes its own job while it is open, from any of its sessions. */
s_result store_withdraw(store *s, const char *id, actor me, const char *note, job_change *jc);
s_result store_release(store *s, const char *id, actor me, job_change *jc);
s_result store_end(store *s, const char *id, actor me, bool done, const char *note, job_change *jc);
s_result store_landed(store *s, const char *id, const char *commit, actor me);
bool store_normalize_commit(const char *in, char out[65]); /* 7..64 hex digits -> lowercase */
bool store_valid_landed_event(const char *ev);             /* landed.<7..64 lowercase hex> */
bool store_parse_landed_payload(const char *data, size_t length, const char *commit, char by[72], char when[24], char session[72]);
bool store_valid_landed_payload(const char *data, size_t length, const char *commit);
s_result store_landed_commits(store *s, const message *m, const job *now, bool compact, text *out);
/* Every normalized landed commit as a JSON array of strings ("[]" for none), never shortened. */
s_result store_landed_array(store *s, const message *m, const job *now, text *out);
/* Every step of a job (sent, taken, released, landed, done, refused) as a JSON array of objects.
   If step_actors is non-NULL, appends "<lane>\t<session>\n" for each step with a non-empty session. */
s_result store_job_steps(store *s, const message *m, const job *now, text *out, text *step_actors);
s_result store_seen(store *s, const char *id, actor me);
/* Every validated live and archived non-alert seen mark for id, deduplicated and sorted, one event name per line. */
s_result store_seen_marks(store *s, const char *id, text *marks);
/* Whether me's own seen mark is there: live, and for an archived message the archive too. */
s_result store_message_seen(store *s, const message *m, actor me, bool *seen_out);
/* Whether lane has seen m via either its lane-level mark or any session-level mark of that lane. */
s_result store_lane_any_seen(store *s, const message *m, const char *lane, bool *seen_out);
s_result store_seen_archived(store *s, const char *id, actor me);
s_result store_seen_alert(store *s, const char *id, const char *owner_lane, unsigned alert_links);
bool owns(const char *lane, const message *m);      /* the owner of a project on either side */
bool dest_owns(const char *lane, const message *m); /* the owner of the destination project only */
bool store_valid_seen_event(const char *ev);        /* seen.<proj>+<lane>[+<32-hex>|~alert[NNNN]] */
s_result store_check(store *s, text *report);       /* S_DAMAGED when anything is wrong */

bool is_job(const message *m);
uint64_t message_time(const message *m); /* when it was sent: the id's microseconds, else its time line */
bool store_seen_event_name(text *out, actor me); /* the seen mark me writes, "seen.<proj>+<lane>[+<32-hex>]" */
bool lane_is_for(const message *m, const char *lane);
bool is_for(const message *m, actor me);
/* Whether me may take this job once the session it names has ended: another session of its lane, with a name. */
bool may_replace(const message *m, actor me);
bool may_see(const message *m, const char *lane); /* same project on either side, or addressed to lane */
s_result store_was_seen(store *s, const char *id, actor me, bool alert, unsigned alert_links, bool *seen_out);
s_result store_job(store *s, const message *m, job *out);
void clean(text *out, const char *in, bool one_line);
s_result store_parse_post(char *data, size_t length, const char *id, message *out, const char **why);
/* The note of a step's file. False when the line is missing or longer than add_link writes one: then the step is damaged. */
bool store_step_note(const char *data, char note[MOST_NOTE + 1]);
bool store_apply_step_info(const message *m, job *now, char *data, char what[16], char by[72], char session[72], char when[24], char note[MOST_NOTE + 1]);
bool store_apply_step(const message *m, job *now, char *data);
bool store_kv_field(const char *data, const char *key, char *out, size_t room);
s_result store_ensure_feed_seeded(store *s);
