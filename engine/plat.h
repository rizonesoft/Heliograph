/* What Heliograph needs from a system. plat_windows.c and plat_linux.c give it. */
#pragma once
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

/* P_HELD: a file or folder another program held (a sharing or lock refusal) for the whole wait; nothing is damaged,
   and a later call may succeed. Only Windows has it. */
typedef enum { P_OK, P_EXISTS, P_MISSING, P_TOO_LARGE, P_FAILED, P_UNFLUSHED, P_HELD, P_EXPIRED } p_result;

void *p_alloc(size_t bytes); /* zeroed */
void p_free(void *memory);
/* Sticky allocation-failure flag for the current command: set whenever p_alloc returns NULL. */
void p_clear_oom(void);
bool p_oom(void);
p_result p_read(const char *path, size_t most, char **data, size_t *length);
/* Reads at most `most` leading bytes of a regular file without failing with P_TOO_LARGE on larger files. */
p_result p_read_head(const char *path, size_t most, char **data, size_t *length);
/* Complete or not at all. Without replace the second writer gets P_EXISTS. */
p_result p_write(const char *path, const char *data, size_t length, bool replace, const char *unique);
/* As p_write without replace, for a name that callers on both systems may claim at once: one of them gets P_OK. On a
   network path Windows then makes the name first and writes its text into it, so a reader may find the file empty for a
   moment, and a caller killed between the two leaves it empty. p_write is not enough there: over \\wsl.localhost a
   rename that may not replace looks first and renames after, and two callers were both told that they made the file. */
p_result p_claim(const char *path, const char *data, size_t length, const char *unique);
/* Atomic exclusive create (O_CREAT|O_EXCL / CREATE_NEW); returns P_EXISTS if path already exists. */
p_result p_create_excl(const char *path, const char *data, size_t length);
/* Last-modified time in Unix microseconds. */
p_result p_file_mtime(const char *path, uint64_t *mtime_us);
p_result p_remove(const char *path);
/* Atomically claim and remove path via a unique per-caller rename before unlink. */
p_result p_claim_remove(const char *path, const char *unique, uint64_t min_us, uint64_t max_us);
p_result p_move_excl(const char *from, const char *to);
p_result p_sync(const char *path);
p_result p_folder(const char *path);
/* One look at path: P_OK when it is a real directory (never a symlink or reparse point), P_MISSING when
   nothing is there, P_FAILED when something else is there or it cannot be looked at. One call, so a folder
   another program creates meanwhile is never mistaken for one that is not a real directory. */
p_result p_real_dir(const char *path);
/* A folder held open below a trusted root, for acting on names inside it without following a folder swapped
   meanwhile. p_dir_open opens rel ("a" or "a/b", no "." or "..") under root: P_MISSING when a folder of it is
   absent, P_FAILED when one is a symlink, a junction or anything but a real folder, P_HELD when another program
   held one for the whole wait. While held, the folder cannot
   be renamed or removed on Windows; on Linux every name is reached through the held descriptor. The calls below
   act on a plain name inside it, never following a link in its place, and match their path counterparts. */
typedef struct p_dir p_dir;
typedef enum { P_ENTRY_MISSING, P_ENTRY_FILE, P_ENTRY_DIR, P_ENTRY_LINK, P_ENTRY_OTHER } p_entry_kind;
p_result p_dir_open(const char *root, const char *rel, p_dir **out);
/* Opens folder itself as a held root without following a symlink or reparse point on folder. */
p_result p_dir_open_root(const char *folder, p_dir **out);
/* Opens one plain child directory inside a held parent without following symlinks or junctions (no depth cap). */
p_result p_dir_open_child(p_dir *parent, const char *name, p_dir **out);
/* Inspects one plain name inside dir without following symlinks or junctions. */
p_result p_dir_entry_kind(p_dir *dir, const char *name, p_entry_kind *out);
void p_dir_close(p_dir *dir);
p_result p_dir_read(p_dir *dir, const char *name, size_t most, char **data, size_t *length);
p_result p_dir_read_head(p_dir *dir, const char *name, size_t most, char **data, size_t *length);
p_result p_dir_write(p_dir *dir, const char *name, const char *data, size_t length, bool replace, const char *unique);
typedef bool (*p_verify_fn)(void *user);
/* Writes data to a temporary file inside dir, flushes it, runs verify(user) immediately before publication
   and again before every further try of a name that another program holds (if verify returns false, removes only
   our own temp file and returns P_EXISTS without publishing), then publishes onto name (atomically replacing when
   replace is true, or failing with P_EXISTS when replace is false and name exists). Returns P_UNFLUSHED only if
   publication succeeded and post-publish sync failed. */
p_result p_dir_write_checked(p_dir *dir, const char *name, const char *data, size_t length,
                             bool replace, const char *unique, p_verify_fn verify, void *user);
/* Returns true if held still refers to the same real directory reached by walking rel_dir under root
   without following symlinks or junctions (detects Linux directory relocation outside root). */
bool p_dir_same_child(p_dir *root, const char *rel_dir, p_dir *held);
/* Returns true if folder is an existing real directory (not a symlink or junction) and path resolves
   inside folder (with links, junctions, and .. rejected; missing tails beneath a real ancestor inside
   folder are allowed when no traversed component is a link or ..). */
bool p_contained(const char *folder, const char *path);
p_result p_dir_remove(p_dir *dir, const char *name);
p_result p_dir_mtime(p_dir *dir, const char *name, uint64_t *mtime_us);
p_result p_dir_sync(p_dir *dir, const char *name);
p_result p_dir_folder(p_dir *dir, const char *name);
p_result p_dir_list(p_dir *dir, bool (*each)(void *user, const char *name), void *user);
p_result p_dir_list_times(p_dir *dir, bool (*each)(void *user, const char *name, uint64_t mtime_us), void *user);
/* How many holds or reads of this process ended P_HELD (p_read, p_read_head, p_dir_open, p_dir_folder, p_dir_read),
   so a caller can tell a failure a held file or folder caused from damage: read it before and after a call. Always 0 on Linux. */
unsigned long p_holds_held(void);
/* Starts a call: until one of its holds ends P_HELD, a hold waits out a refusal; after that, the call's later holds try
   once, so a listing of many jobs under one held folder fails in one wait, not one per job. */
void p_holds_call(void);
#ifdef HELIO_TEST_HOOKS
void p_test_note_hold(void);
#endif
/* Current working directory as newly allocated UTF-8 string, or P_FAILED. */
p_result p_cwd(char **path_out);
p_result p_list(const char *path, bool (*each)(void *user, const char *name), void *user);
/* Reads these files of one folder in any order, several at a time on Windows, where each waits for the share, and gives
   each one that could be read to `each`, one call at a time. One that is gone, held or too large is passed over without
   a wait: who needs it reads it with p_read and learns why. */
void p_read_many(const char *folder, const char *const *names, size_t count, size_t most, void (*each)(void *user, size_t index, const char *data, size_t length), void *user);
p_result p_list_times(const char *path, bool (*each)(void *user, const char *name, uint64_t mtime_us), void *user);
/* With the length too, from the listing itself: on Windows no file is opened for it. */
p_result p_list_files(const char *path, bool (*each)(void *user, const char *name, uint64_t mtime_us, uint64_t size), void *user);
/* Between p_quiet(true) and p_quiet(false) a refusal is not waited for, and neither a held file nor a failed allocation
   is counted: for work that may fail without a word. It does not nest. */
void p_quiet(bool on);
/* Whether path is on another computer or behind a network path (\\server\share, \\wsl.localhost), by its spelling
   alone. Always false on Linux. */
bool p_remote(const char *path);
/* Whether the existing folder inner is outer or lies in it, however it is spelled. True when that cannot be told, on
   Windows also when a link is on the way. */
bool p_inside(const char *outer, const char *inner);
/* Writes a file that may be lost: to temp, which must not exist, then one rename over path, with no wait and no flush.
   False when either fails; path is then as it was and temp is gone. */
bool p_put(const char *path, const char *temp, const char *data, size_t length);
p_result p_input(size_t most, char **data, size_t *length);
uint64_t p_now(void); /* microseconds since 1970 */
uint64_t p_tick(void); /* differs between programs started together */
uint64_t p_ms(void); /* milliseconds on a clock nobody can set, for how long something took */
void p_sleep(unsigned ms);
char *p_env(const char *name); /* new memory or NULL */
/* Distinguishes present (P_OK, sets *value_out), absent (P_MISSING), and allocation failure (P_FAILED). */
p_result p_env_checked(const char *name, char **value_out);
bool p_print(const char *text);
bool p_error(const char *text);
const char *p_host(void); /* "windows" or "linux" */
/* The path of a file with this name in the folder of the running program, as new memory. P_MISSING where the system
   keeps no such file (Linux: the installed wrapper says what it would hold). */
p_result p_beside_program(const char *name, char **path_out);
