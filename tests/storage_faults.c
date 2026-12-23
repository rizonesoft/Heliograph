/* storage_faults.exe <write|full|flush|move> <n> <helio's arguments>: helio with one fault in the file calls of Impossible
   SDK, below src/plat_windows.c. The n-th call of that kind fails, counted from 1; "full" has the disk take half of its
   bytes first. The last line of standard error says whether the command came that far. Exits as helio does. */
#include <impossible/file_test.h>
#include <impossible/text.h>
#include "helio.h"

int im_main(void) {
    int count;
    char **args = im_args(&count);
    if (!args || count < 4) return 104;
    im_file_fault_kind kind = im_equal(args[1], "write")   ? IM_FILE_FAULT_WRITE
                              : im_equal(args[1], "full")  ? IM_FILE_FAULT_DISK_FULL
                              : im_equal(args[1], "flush") ? IM_FILE_FAULT_FLUSH
                              : im_equal(args[1], "move")  ? IM_FILE_FAULT_REPLACE
                                                           : IM_FILE_FAULT_NONE;
    uint64_t at = 0;
    for (const char *c = args[2]; *c >= '0' && *c <= '9'; c++) at = at * 10 + (uint64_t)(*c - '0');
    if (kind == IM_FILE_FAULT_NONE || !at || at > 10000) return 104;
    im_file_test_reset();
    im_file_test_fail_next(kind, (uint32_t)at - 1);
    char *number = args[2];
    args[2] = args[0];
    int code = helio(count - 2, args + 2);
    args[2] = number; /* im_args_free frees each of them once */
    im_file_test_stats met = im_file_test_get_stats();
    uint64_t calls = kind == IM_FILE_FAULT_FLUSH ? met.flush_calls : kind == IM_FILE_FAULT_REPLACE ? met.replace_calls : met.write_calls;
    im_print_error(calls >= at ? "\nfault met\n" : "\nfault not met\n");
    im_args_free(args);
    return code;
}
