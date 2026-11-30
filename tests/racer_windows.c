#include <impossible/text.h>
#include <windows.h>
#include "base.h"
int racer(int, char **);
unsigned long plat_retry_probe(unsigned long error, unsigned long *ms);

static bool number(const char *p, unsigned long *out) {
    unsigned long n = 0;
    if (!*p) return false;
    for (; *p >= '0' && *p <= '9'; p++) n = n * 10 + (unsigned long)(*p - '0');
    *out = n;
    return !*p;
}

/* The racer's Windows-only entries, -1 for any other:
   --retry-probe <error>: runs the platform's wait against an operation refused every time with that error and prints
   "<tries> <ms>".
   --hold <folder> <ms> <marker>: opens the folder with DELETE access, as a rename in progress does, so an open that does
   not share delete is refused; writes <marker> once it holds, and closes it after <ms> milliseconds. */
static int native(int count, char **args) {
    unsigned long value = 0;
    if (count >= 3 && same(args[1], "--retry-probe")) {
        if (!number(args[2], &value)) return 104;
        unsigned long ms = 0, tries = plat_retry_probe(value, &ms);
        text out = {0};
        add_number(&out, tries, 0), add(&out, " "), add_number(&out, ms, 0), add(&out, "\n");
        bool good = !out.failed && p_print(out.data);
        text_free(&out);
        return good ? 0 : 3;
    }
    if (count >= 5 && same(args[1], "--hold")) {
        if (!number(args[3], &value)) return 104;
        wchar_t *wide = im_wide(args[2]);
        if (!wide) return 3;
        HANDLE held = CreateFileW(wide, DELETE | FILE_READ_ATTRIBUTES, FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE, NULL,
                                  OPEN_EXISTING, FILE_FLAG_BACKUP_SEMANTICS | FILE_FLAG_OPEN_REPARSE_POINT, NULL);
        im_free(wide);
        if (held == INVALID_HANDLE_VALUE) return 3;
        bool marked = p_write(args[4], "x", 1, true, "h") == P_OK;
        if (marked) Sleep((DWORD)value);
        CloseHandle(held);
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
