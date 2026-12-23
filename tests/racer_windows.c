#include <impossible/file.h>
#include <impossible/text.h>
#include <impossible/thread.h>
#include "base.h"
int racer(int, char **);
unsigned long plat_retry_probe(unsigned long error, unsigned long *ms, bool *held);

/* A whole number up to most; anything else (empty, not digits, larger) is refused rather than wrapped. */
static bool number(const char *p, unsigned long most, unsigned long *out) {
    unsigned long n = 0;
    if (!*p) return false;
    for (; *p >= '0' && *p <= '9'; p++) {
        unsigned long digit = (unsigned long)(*p - '0');
        if (n > (most - digit) / 10) return false;
        n = n * 10 + digit;
    }
    *out = n;
    return !*p;
}
enum { MOST_HOLD_MS = 600000 }; /* ten minutes */

/* The racer's Windows-only entries, -1 for any other:
   --retry-probe <error>: runs the platform's wait against an operation refused every time with that error and prints
   "<tries> <ms> <held>", held 1 when a hold given up on that error is P_HELD.
   --hold <folder> <ms> <marker>: opens the folder with DELETE access, as a rename in progress does, so an open that does
   not share delete is refused; writes <marker> once it holds, and closes it after <ms> milliseconds (at most ten
   minutes; a larger or malformed time exits 104). */
static int native(int count, char **args) {
    unsigned long value = 0;
    if (count >= 3 && same(args[1], "--retry-probe")) {
        if (!number(args[2], 0xFFFFFFFFul, &value)) return 104;
        unsigned long ms = 0;
        bool held = false;
        unsigned long tries = plat_retry_probe(value, &ms, &held);
        text out = {0};
        add_number(&out, tries, 0), add(&out, " "), add_number(&out, ms, 0), add(&out, held ? " 1\n" : " 0\n");
        bool good = !out.failed && p_print(out.data);
        text_free(&out);
        return good ? 0 : 3;
    }
    if (count >= 5 && same(args[1], "--hold")) {
        if (!number(args[3], MOST_HOLD_MS, &value)) return 104;
        im_file *held = NULL;
        if (im_file_open(args[2], IM_ACCESS_DELETE | IM_ACCESS_ATTRIBUTES, IM_SHARE_READ | IM_SHARE_WRITE | IM_SHARE_DELETE, IM_OPEN_EXISTING,
                         IM_OPEN_FOLDER | IM_OPEN_LINK, &held) != IM_OK) return 3;
        bool marked = p_write(args[4], "x", 1, true, "h") == P_OK;
        if (marked) im_thread_sleep_ms((uint32_t)value);
        im_file_close(held);
        return marked ? 0 : 3;
    }
    return -1;
}

int im_main(void) {
    int count;
    char **args = im_args(&count);
    if (!args) return 103;
    int done = native(count, args);
    return done >= 0 ? done : racer(count, args);
}
