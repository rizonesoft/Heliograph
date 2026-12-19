/* What a session was already given: one record file per acknowledgment in given/, so two that run together both
   count and no reader sees half of one.

   given/<project>+<lane>+<32 hex of the session>.<microseconds>-<tick> holds one receipt a line and "end: yes".
   A receipt is <id>@<opening>: 0 for a message, and for a job the number of steps it had when it was last open, so
   taking a given job does not bring it back and a release does. A record counts for 30 days. */
#pragma once
#include "store.h"

enum { GIVEN_MOST = 500 };
#define GIVEN_AGE_US (30ull * 86400000000ull)

typedef struct {
    char *id;
    unsigned opening;
} given_item;

typedef struct {
    given_item *items;
    size_t count, capacity;
} given_set;

/* The number of steps a job had when it was last open; 0 for NULL (a message). A job alternates between a take and a
   release, so it is open after an even number of steps and only then. */
unsigned given_opening(const job *now);
bool given_was_open(const job *now, uint64_t opening); /* whether opening is one the job has had */
/* Every record that can be read; S_DAMAGED when one cannot, with the others in out. The caller frees out either way. */
s_result given_load(store *s, actor me, uint64_t now, given_set *out);
bool given_has(const given_set *set, const char *id, unsigned opening);
bool given_add(given_set *set, const char *id, unsigned opening); /* false when out of memory */
void given_free(given_set *set);
/* Publishes one record of these receipts, whole or not at all, then removes the records of every session that no
   longer count; *left says that one of those could not be removed, which the record does not depend on. Nothing to
   write is no record. */
s_result given_write(store *s, actor me, uint64_t now, const given_set *fresh, bool *left);
/* A line of report for each record that cannot be read; S_DAMAGED when there is one. */
s_result given_check(store *s, text *report);
