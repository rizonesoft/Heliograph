/* A local copy of the files in a store's messages/ or sessions/, for a store that is slow to open file by file (Windows,
   over \\wsl.localhost). Every such file is made once and never changed (a sign of life makes a file of a new name), so a copy is as good as the file while the folder
   still lists its name with the same time and length. The store stays the truth: whatever goes wrong here means no
   copy, never another answer. */
#pragma once
#include "base.h"

typedef struct cache cache;
/* The cache of one part of the store in folder ("" is messages/, "/sessions" is sessions/), loaded, or NULL when there
   is none: HELIO_CACHE names a folder, or "off"; without it a store on a network path has one beside the program. Each
   part has a file of its own, since a call that lists one part cannot say what the other still holds. */
cache *cache_open(const char *store_folder, const char *part);
/* Reads what is listed and has no copy yet, as far as the limits allow, from this folder: for a read that needs nearly
   all. A file of more than `most` bytes is left to its reader, who refuses it. */
void cache_fill(cache *c, const char *folder, size_t most);
/* A new listing begins: what the one before it named counts no more. */
void cache_listing_begin(cache *c);
/* Tells of one file as the folder lists it. Only a file told of is answered or kept. */
void cache_listed(cache *c, const char *name, uint64_t mtime_us, uint64_t size);
/* The listing was read to its end: only then is anything saved. */
void cache_listing_done(cache *c);
/* New memory with the bytes of the file, or false: read it from the store. */
bool cache_get(cache *c, const char *name, char **data, size_t *length);
/* Keeps what was read from the store. Saves now and then, so that a call that is killed still helps the next. */
void cache_put(cache *c, const char *name, const char *data, size_t length);
/* Saves what is new and frees it. NULL is fine. */
void cache_close(cache *c);
#ifdef HELIO_TEST_HOOKS
extern size_t cache_most_bytes, cache_most_files;
extern bool cache_fail_alloc, cache_fail_write;
/* The file a store's cache is in, or false when it has none. */
bool cache_path(const char *store_folder, const char *part, text *out);
#endif
