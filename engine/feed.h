/* Incremental change feed since a microsecond cursor, with immutable identities. */
#pragma once
#include "place.h"
#include "store.h"

typedef struct feed_result {
    text changes_json; /* comma-separated JSON change objects (caller wraps in [...]) */
    text text_lines;   /* text-mode lines: "<iso>  <kind>  <identity>\n" */
    size_t count;
    uint64_t next;
    bool damaged;
    const char *why;
} feed_result;

void feed_result_free(feed_result *r);
s_result feed_collect(const char *store_folder, const place *here, uint64_t cursor, uint64_t clock_now, bool json, feed_result *out);
#ifdef HELIO_TEST_HOOKS
void feed_pauses(void (*pause)(void *, const char *), void *user);
#endif
