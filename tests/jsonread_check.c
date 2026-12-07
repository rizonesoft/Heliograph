/* Test-only program that reads a JSON file with json_read and writes it back with json_tree_write. */
#include "jsonread.h"
#ifdef _WIN32
#include <impossible/text.h>
#else
#include <signal.h>
#endif

static bool append_string_member(json_node *root, const char *key, const char *val) {
    if (!root || root->kind != JSON_OBJECT) return false;
    if (root->count == root->capacity) {
        size_t next_cap = root->capacity ? root->capacity * 2 : 8;
        json_member *grown = p_alloc(next_cap * sizeof(*grown));
        if (!grown) return false;
        if (root->count > 0) memcpy(grown, root->members, root->count * sizeof(*grown));
        p_free(root->members);
        root->members = grown;
        root->capacity = next_cap;
    }
    size_t klen = len(key), vlen = len(val);
    char *kcopy = copy(key, klen);
    char *vcopy = copy(val, vlen);
    json_node *vnode = p_alloc(sizeof(*vnode));
    if (!kcopy || !vcopy || !vnode) {
        p_free(kcopy);
        p_free(vcopy);
        p_free(vnode);
        return false;
    }
    vnode->kind = JSON_STRING;
    vnode->text = vcopy;
    vnode->text_len = vlen;
    root->members[root->count].key = kcopy;
    root->members[root->count].key_len = klen;
    root->members[root->count].value = vnode;
    root->count++;
    return true;
}

static int run_check(int count, char **args) {
    bool add_member = (count == 5 && same(args[2], "--add-member"));
    if ((count != 2 && !add_member) || !args[1] || !args[1][0]) {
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
    if (add_member && !append_string_member(root, args[3], args[4])) {
        json_tree_free(root);
        p_error("cannot add member\n");
        return 3;
    }
    text out = {0};
    json_tree_write(&out, root);
    json_tree_free(root);
    if (out.failed || p_oom()) {
        text_free(&out);
        p_error(p_oom() ? "out of memory\n" : "output exceeds 1 MiB\n");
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
