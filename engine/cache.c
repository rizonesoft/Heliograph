/* The local copy of messages/: see cache.h. One file, "helio-<32 hex digits of the store's path>.cache":
     helio cache 1
     <SHA-256 of all that follows>
     store <the store's path>
     <name> <time> <length>     and its bytes and a line end, for each file */
#include "cache.h"
#include "store.h"

enum { SAVE_EVERY_MS = 2000, RECORD_EXTRA = 64, DIGEST = 64 };
#define PART_AGE_US 3600000000ull
static const char FIRST[] = "helio cache 1\n";

#ifdef HELIO_TEST_HOOKS
size_t cache_most_bytes = 64u << 20, cache_most_files = 200000;
bool cache_fail_alloc, cache_fail_write;
#else
static const size_t cache_most_bytes = 64u << 20, cache_most_files = 200000;
#endif

typedef struct {
    char *name;
    const char *data; /* NULL: not read yet */
    char *own;        /* data, when it is not inside the loaded file */
    uint64_t time, size;
    bool listed;
} entry;

struct cache {
    char *store;  /* its folder and the part: what the file says it is of */
    char *path;   /* of the cache file */
    char *loaded; /* that file, which entries point into */
    entry *entries;
    size_t count, capacity;
    size_t *slots, slot_count; /* a hash table of entry numbers + 1 */
    size_t bytes, files;       /* of the entries that are listed and have data */
    uint64_t saved_at;
    bool complete, changed, swept;
    bool broken;  /* out of memory: it takes nothing more */
    bool no_save; /* the file is held or cannot be written: what is in memory still answers this call */
};

static void *room(size_t bytes) {
#ifdef HELIO_TEST_HOOKS
    if (cache_fail_alloc) return NULL;
#endif
    return p_alloc(bytes);
}

static size_t cost(const char *name, uint64_t size) { return len(name) + (size_t)size + RECORD_EXTRA; }

static bool name_ok(const char *name) {
    for (const char *p = name; *p; p++)
        if ((unsigned char)*p <= ' ') return false;
    return *name != 0;
}

static size_t hash(const char *name) {
    uint64_t h = 14695981039346656037ull;
    for (const char *p = name; *p; p++) h = (h ^ (unsigned char)*p) * 1099511628211ull;
    return (size_t)(h ^ h >> 32);
}

static entry *find(const cache *c, const char *name) {
    if (!c->slot_count) return NULL;
    for (size_t i = hash(name) & (c->slot_count - 1); c->slots[i]; i = (i + 1) & (c->slot_count - 1))
        if (same(c->entries[c->slots[i] - 1].name, name)) return &c->entries[c->slots[i] - 1];
    return NULL;
}

static entry *add_entry(cache *c, const char *name, size_t name_length) {
    if (c->count == c->capacity) {
        size_t capacity = c->capacity ? c->capacity * 2 : 1024, slot_count = capacity * 2;
        entry *entries = room(capacity * sizeof *entries);
        size_t *slots = entries ? room(slot_count * sizeof *slots) : NULL;
        if (!slots) return p_free(entries), NULL;
        if (c->count) memcpy(entries, c->entries, c->count * sizeof *entries);
        p_free(c->entries), p_free(c->slots);
        c->entries = entries, c->capacity = capacity, c->slots = slots, c->slot_count = slot_count;
        for (size_t n = 0; n < c->count; n++) {
            size_t i = hash(entries[n].name) & (slot_count - 1);
            while (slots[i]) i = (i + 1) & (slot_count - 1);
            slots[i] = n + 1;
        }
    }
    char *own = room(name_length + 1);
    if (!own) return NULL;
    memcpy(own, name, name_length);
    size_t i = hash(own) & (c->slot_count - 1);
    while (c->slots[i]) i = (i + 1) & (c->slot_count - 1);
    entry *e = &c->entries[c->count++];
    *e = (entry){.name = own};
    c->slots[i] = c->count;
    return e;
}

/* Where the cache of a store is. */
static bool full_path(const char *p) {
    if (!same(p_host(), "windows")) return *p == '/';
    bool letter = (*p >= 'A' && *p <= 'Z') || (*p >= 'a' && *p <= 'z');
    return (letter && p[1] == ':' && (p[2] == '\\' || p[2] == '/')) || (*p == '\\' && p[1] == '\\') || (*p == '/' && p[1] == '/');
}

static bool slash(char c) { return c == '/' || (c == '\\' && same(p_host(), "windows")); }

/* The folder named by HELIO_CACHE is made when its parent is there. It is never the store or a folder inside it, where a
   file of ours would be taken for one of the store's. */
static bool in_store(const char *store_folder, const char *folder) {
    static const char *const parts[] = {"", "/messages", "/sessions", "/given", "/feed", "/summary", "/silent", "/working", "/archive"};
    for (size_t i = 0; i < sizeof parts / sizeof *parts; i++) { /* each one: a link may lead straight into a part */
        text part = {0};
        add(&part, store_folder), add(&part, parts[i]);
        bool in = part.failed || ((!i || p_real_dir(part.data) == P_OK) && p_inside(part.data, folder));
        text_free(&part);
        if (in) return true;
    }
    return false;
}

static bool chosen_folder(const char *store_folder, char *chosen) {
    size_t end = len(chosen);
    while (end > 1 && slash(chosen[end - 1]) && chosen[end - 2] != ':') chosen[--end] = 0; /* "link/" would be what the link leads to */
    p_result there = p_real_dir(chosen);
    if (there == P_OK) return !in_store(store_folder, chosen);
    if (there != P_MISSING) return false;
    size_t n = end;
    while (n && !slash(chosen[n - 1])) n--;
    char *parent = n ? copy(chosen, n) : NULL;
    bool good = parent && !in_store(store_folder, parent) && p_folder(chosen) == P_OK;
    p_free(parent);
    return good;
}

static bool where(const char *store_folder, const char *part, text *out) {
    for (const char *p = store_folder; *p; p++)
        if ((unsigned char)*p < ' ') return false; /* its path is a line of the file */
    char *folder = NULL;
    bool good = false;
    p_result set = p_env_checked("HELIO_CACHE", &folder);
    if (set == P_OK) good = full_path(folder) && chosen_folder(store_folder, folder);
    else if (set == P_MISSING && p_remote(store_folder)) good = p_beside_program("cache", &folder) == P_OK && !p_remote(folder) /* as slow, and perhaps in the store */ && p_folder(folder) == P_OK;
    if (good) {
        text digest = {0}, of = {0};
        add(&of, store_folder), add(&of, part);
        if (of.failed) digest.failed = true;
        else add_sha256_hex(&digest, of.data, of.length);
        add(out, folder), add(out, "/helio-");
        if (digest.failed) out->failed = true;
        else add_bytes(out, digest.data, 32);
        add(out, ".cache");
        text_free(&digest), text_free(&of);
    }
    p_free(folder);
    return good && !out->failed;
}

/* Takes the files out of the loaded file. False when it is not a whole cache of this store. */
static bool number(const char **at, const char *end, char stop, uint64_t most, uint64_t *out) {
    uint64_t n = 0;
    const char *p = *at;
    for (; p < end && *p >= '0' && *p <= '9'; p++) {
        uint64_t digit = (uint64_t)(*p - '0');
        if (n > (most - digit) / 10) return false;
        n = n * 10 + digit;
    }
    if (p == *at || p >= end || *p != stop) return false;
    *at = p + 1, *out = n;
    return true;
}

static bool take_apart(cache *c, size_t length) {
    size_t head = len(FIRST) + DIGEST + 1;
    if (length < head || len(c->loaded) < len(FIRST) || !starts(c->loaded, FIRST) || c->loaded[head - 1] != '\n') return false;
    const char *at = c->loaded + head, *end = c->loaded + length;
    text digest = {0};
    add_sha256_hex(&digest, at, (size_t)(end - at));
    bool good = !digest.failed;
    for (size_t i = 0; good && i < DIGEST; i++) good = digest.data[i] == c->loaded[len(FIRST) + i];
    text_free(&digest);
    text mine = {0};
    add(&mine, "store "), add(&mine, c->store), add(&mine, "\n");
    good = good && !mine.failed && (size_t)(end - at) >= mine.length;
    for (size_t i = 0; good && i < mine.length; i++) good = at[i] == mine.data[i];
    at += good ? mine.length : 0;
    text_free(&mine);
    size_t bytes = 0;
    while (good && at < end) {
        const char *name = at;
        while (at < end && (unsigned char)*at > ' ') at++;
        size_t name_length = (size_t)(at - name);
        uint64_t time = 0, size = 0;
        good = name_length && at < end && *at++ == ' ' && number(&at, end, ' ', UINT64_MAX, &time) && number(&at, end, '\n', MOST_FILE, &size)
            && size < (uint64_t)(end - at) && at[size] == '\n' && c->count < cache_most_files;
        entry *e = good ? add_entry(c, name, name_length) : NULL;
        if (!e) return false;
        e->data = at, e->time = time, e->size = size;
        bytes += cost(e->name, size);
        if (bytes > cache_most_bytes) return false;
        at += size + 1;
    }
    return good;
}

static void forget(cache *c) {
    for (size_t i = 0; i < c->count; i++) p_free(c->entries[i].name), p_free(c->entries[i].own);
    p_free(c->entries), p_free(c->slots), p_free(c->loaded);
    c->entries = NULL, c->slots = NULL, c->loaded = NULL;
    c->count = c->capacity = c->slot_count = c->bytes = c->files = 0;
}

cache *cache_open(const char *store_folder, const char *part) {
    p_quiet(true);
    text at = {0}, of = {0};
    add(&of, store_folder), add(&of, part);
    cache *c = !of.failed && where(store_folder, part, &at) ? room(sizeof *c) : NULL;
    if (c) {
        c->store = of.data, of = (text){0}, c->path = at.data, at = (text){0}, c->saved_at = p_ms();
        size_t length = 0;
        p_result r = p_read(c->path, cache_most_bytes + 65536, &c->loaded, &length);
        if (r == P_HELD) c->no_save = true; /* another program holds it */
        if (r == P_OK && !take_apart(c, length)) forget(c);
    }
    text_free(&at), text_free(&of);
    p_quiet(false);
    return c;
}

void cache_listing_begin(cache *c) {
    if (!c) return;
    for (size_t i = 0; i < c->count; i++) c->entries[i].listed = false;
    c->bytes = c->files = 0, c->complete = false;
}

void cache_listed(cache *c, const char *name, uint64_t mtime_us, uint64_t size) {
    if (!c || c->broken || !name_ok(name) || size > MOST_FILE) return;
    p_quiet(true);
    entry *e = find(c, name);
    if (!e && (e = add_entry(c, name, len(name)))) e->time = mtime_us, e->size = size;
    if (!e) c->broken = true;
    else {
        if (e->data && (e->time != mtime_us || e->size != size)) p_free(e->own), e->own = NULL, e->data = NULL, c->changed = true;
        e->time = mtime_us, e->size = size, e->listed = true;
        if (e->data) c->bytes += cost(name, size), c->files++;
    }
    p_quiet(false);
}

void cache_listing_done(cache *c) {
    if (!c) return;
    c->complete = true;
    for (size_t i = 0; i < c->count; i++)
        if (c->entries[i].data && !c->entries[i].listed) c->changed = true; /* it left the store */
}

bool cache_get(cache *c, const char *name, char **data, size_t *length) {
    if (!c) return false;
    entry *e = find(c, name);
    if (!e || !e->listed || !e->data) return false;
    p_quiet(true);
    char *out = room((size_t)e->size + 1);
    p_quiet(false);
    if (!out) return false;
    memcpy(out, e->data, (size_t)e->size);
    *data = out, *length = (size_t)e->size;
    return true;
}

/* "helio-<32 hex digits>.cache.<digits>.part" */
static bool own_part(const char *name) {
    if (!starts(name, "helio-")) return false;
    const char *p = name + 6;
    for (int i = 0; i < 32; i++, p++)
        if (!((*p >= '0' && *p <= '9') || (*p >= 'a' && *p <= 'f'))) return false;
    if (!starts(p, ".cache.")) return false;
    const char *digits = p += 7;
    while (*p >= '0' && *p <= '9') p++;
    return p > digits && same(p, ".part");
}

typedef struct {
    const char *folder;
    uint64_t now;
} sweep;

static bool sweep_part(void *user, const char *name, uint64_t mtime_us) {
    const sweep *s = user;
    if (own_part(name) && s->now > mtime_us && s->now - mtime_us > PART_AGE_US) {
        text at = {0};
        add(&at, s->folder), add(&at, "/"), add(&at, name);
        if (!at.failed) p_remove(at.data);
        text_free(&at);
    }
    return true;
}

static void save(cache *c) {
    if (c->broken || c->no_save || !c->complete || !c->changed) return;
    text all = {0}, temp = {0}, digest = {0};
    add(&all, FIRST);
    for (int i = 0; i < DIGEST; i++) add(&all, "0");
    add(&all, "\n");
    size_t head = all.length;
    add(&all, "store "), add(&all, c->store), add(&all, "\n");
    for (size_t i = 0; i < c->count; i++) {
        const entry *e = &c->entries[i];
        if (!e->listed || !e->data) continue;
        add(&all, e->name), add(&all, " "), add_number(&all, e->time, 0), add(&all, " "), add_number(&all, e->size, 0), add(&all, "\n");
        add_bytes(&all, e->data, (size_t)e->size), add(&all, "\n");
    }
    if (!all.failed) add_sha256_hex(&digest, all.data + head, all.length - head);
    add(&temp, c->path), add(&temp, "."), add_number(&temp, p_tick(), 0), add(&temp, ".part");
    bool good = !all.failed && !digest.failed && !temp.failed;
    if (good) memcpy(all.data + len(FIRST), digest.data, DIGEST);
#ifdef HELIO_TEST_HOOKS
    if (cache_fail_write) good = false;
#endif
    if (good) good = p_put(c->path, temp.data, all.data, all.length);
    if (good && !c->swept) {
        size_t n = len(c->path);
        while (n && !slash(c->path[n - 1])) n--;
        char *folder = copy(c->path, n ? n - 1 : 0);
        sweep s = {.folder = folder, .now = p_now()};
        if (folder) p_list_times(folder, sweep_part, &s);
        p_free(folder);
        c->swept = true;
    }
    if (good) c->changed = false;
    else c->no_save = true; /* one refusal is enough */
    text_free(&all), text_free(&temp), text_free(&digest);
    c->saved_at = p_ms();
}

void cache_put(cache *c, const char *name, const char *data, size_t length) {
    if (!c || c->broken) return;
    entry *e = find(c, name);
    if (!e || !e->listed || e->data || e->size != length) return;
    size_t more = cost(name, length);
    if (c->files >= cache_most_files || more > cache_most_bytes || c->bytes > cache_most_bytes - more) return;
    p_quiet(true);
    if ((e->own = room(length + 1))) {
        memcpy(e->own, data, length);
        e->data = e->own, c->bytes += more, c->files++, c->changed = true;
        if (p_ms() - c->saved_at >= SAVE_EVERY_MS) save(c);
    } else c->broken = true;
    p_quiet(false);
}

typedef struct {
    cache *c;
    const char **names;
} filling;

static void fill_one(void *user, size_t index, const char *data, size_t length) {
    const filling *f = user;
    if (length) cache_put(f->c, f->names[index], data, length); /* an empty one is being written */
}

void cache_fill(cache *c, const char *folder, size_t most) {
    if (!c || c->broken || !c->count) return;
    filling f = {c, room(c->count * sizeof *f.names)};
    if (!f.names) return;
    size_t count = 0, bytes = c->bytes;
    for (size_t i = 0; i < c->count; i++) {
        const entry *e = &c->entries[i];
        if (!e->listed || e->data || e->size > most) continue;
        size_t more = cost(e->name, e->size);
        if (c->files + count >= cache_most_files || bytes > cache_most_bytes || more > cache_most_bytes - bytes) continue;
        f.names[count++] = e->name, bytes += more;
    }
    p_read_many(folder, f.names, count, most, fill_one, &f);
    p_free(f.names);
}

void cache_close(cache *c) {
    if (!c) return;
    p_quiet(true);
    save(c);
    forget(c);
    p_free(c->path), p_free(c->store), p_free(c);
    p_quiet(false);
}

#ifdef HELIO_TEST_HOOKS
bool cache_path(const char *store_folder, const char *part, text *out) { return where(store_folder, part, out); }
#endif
