/* Test-only program that reads a JSON file with json_read and writes it back with json_tree_write. */
#include "jsonread.h"
#ifdef _WIN32
#include <impossible/text.h>
#else
#include <signal.h>
#endif

static int run_check(int count, char **args) {
    if (count != 2 || !args[1] || !args[1][0]) {
        p_error("usage: jsonread_check <file>\n");
        return 2;
    }
    p_clear_oom();
    char *data = NULL;
    size_t length = 0;
    p_result r = p_read(args[1], JSON_MAX_BYTES + 1, &data, &length);
    if (r == P_TOO_LARGE) {
        p_error("not JSON (line 1)\n");
        return 2;
    }
    if (r != P_OK) {
        p_error("cannot read file\n");
        return 3;
    }
    text err = {0};
    json_node *root = json_read(data, length, &err);
    p_free(data);
    if (!root) {
        if (p_oom() || err.failed) {
            text_free(&err);
            p_error("out of memory\n");
            return 3;
        }
        add(&err, "\n");
        if (err.failed) {
            text_free(&err);
            p_error("out of memory\n");
            return 3;
        }
        p_error(err.data);
        text_free(&err);
        return 2;
    }
    text_free(&err);
    text out = {0};
    json_tree_write(&out, root);
    json_tree_free(root);
    if (out.failed || p_oom()) {
        text_free(&out);
        p_error("out of memory\n");
        return 3;
    }
    bool ok = p_print(out.data ? out.data : "");
    text_free(&out);
    return ok ? 0 : 3;
}

#ifdef _WIN32
int im_main(void) {
    int count = 0;
    char **args = im_args(&count);
    if (!args) return 3;
    int code = run_check(count, args);
    im_args_free(args);
    return code;
}
#else
int main(int count, char **args) {
    signal(SIGPIPE, SIG_IGN);
    return run_check(count, args);
}
#endif
