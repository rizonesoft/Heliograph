#include "jsonread.h"
#include "json.h"

static const char HEX[] = "0123456789abcdef";
static const char REPLACEMENT[] = "\xef\xbf\xbd"; /* U+FFFD */

typedef struct {
    const char *data;
    size_t len;
    size_t pos;
    size_t line;
    text *error;
    bool failed;
} json_parser;

static void set_error_line(json_parser *p, size_t line) {
    if (p->failed) return;
    p->failed = true;
    if (p->error && !p_oom()) {
        add(p->error, "not JSON (line ");
        add_number(p->error, (uint64_t)line, 0);
        add(p->error, ")");
    }
}

static void fail(json_parser *p) {
    set_error_line(p, p->line);
}

static void skip_ws(json_parser *p) {
    while (p->pos < p->len) {
        char c = p->data[p->pos];
        if (c == ' ' || c == '\t') {
            p->pos++;
        } else if (c == '\n') {
            p->pos++;
            p->line++;
        } else if (c == '\r') {
            p->pos++;
            if (p->pos < p->len && p->data[p->pos] == '\n') p->pos++;
            p->line++;
        } else {
            break;
        }
    }
}

static int hex_val(char c) {
    if (c >= '0' && c <= '9') return c - '0';
    if (c >= 'a' && c <= 'f') return 10 + (c - 'a');
    if (c >= 'A' && c <= 'F') return 10 + (c - 'A');
    return -1;
}

static bool parse_hex4(json_parser *p, uint32_t *out) {
    if (p->len - p->pos < 4) return false;
    uint32_t v = 0;
    for (int i = 0; i < 4; i++) {
        int d = hex_val(p->data[p->pos + (size_t)i]);
        if (d < 0) return false;
        v = (v << 4) | (uint32_t)d;
    }
    p->pos += 4;
    *out = v;
    return true;
}

/* Encodes any Unicode scalar value or WTF-8 lone surrogate (0xD800..0xDFFF) as 1..4 bytes. */
static void add_wtf8_cp(text *out, uint32_t cp) {
    char buf[4];
    if (cp < 0x80) {
        buf[0] = (char)cp;
        add_bytes(out, buf, 1);
    } else if (cp < 0x800) {
        buf[0] = (char)(0xc0 | (cp >> 6));
        buf[1] = (char)(0x80 | (cp & 0x3f));
        add_bytes(out, buf, 2);
    } else if (cp < 0x10000) {
        buf[0] = (char)(0xe0 | (cp >> 12));
        buf[1] = (char)(0x80 | ((cp >> 6) & 0x3f));
        buf[2] = (char)(0x80 | (cp & 0x3f));
        add_bytes(out, buf, 3);
    } else {
        buf[0] = (char)(0xf0 | (cp >> 18));
        buf[1] = (char)(0x80 | ((cp >> 12) & 0x3f));
        buf[2] = (char)(0x80 | ((cp >> 6) & 0x3f));
        buf[3] = (char)(0x80 | (cp & 0x3f));
        add_bytes(out, buf, 4);
    }
}

static bool parse_string_raw(json_parser *p, char **out_text, size_t *out_len) {
    if (p->pos >= p->len || p->data[p->pos] != '"') {
        fail(p);
        return false;
    }
    p->pos++;
    text tmp = {0};
    while (p->pos < p->len) {
        unsigned char c = (unsigned char)p->data[p->pos];
        if (c == '"') {
            p->pos++;
            if (tmp.failed) {
                text_free(&tmp);
                return false;
            }
            char *buf = p_alloc(tmp.length + 1);
            if (!buf) {
                text_free(&tmp);
                return false;
            }
            if (tmp.length > 0) memcpy(buf, tmp.data, tmp.length);
            buf[tmp.length] = '\0';
            *out_text = buf;
            *out_len = tmp.length;
            text_free(&tmp);
            return true;
        }
        if (c < 0x20) {
            text_free(&tmp);
            fail(p);
            return false;
        }
        if (c == '\\') {
            p->pos++;
            if (p->pos >= p->len) {
                text_free(&tmp);
                fail(p);
                return false;
            }
            char esc = p->data[p->pos++];
            switch (esc) {
                case '"':  add_bytes(&tmp, "\"", 1); break;
                case '\\': add_bytes(&tmp, "\\", 1); break;
                case '/':  add_bytes(&tmp, "/", 1); break;
                case 'b':  add_bytes(&tmp, "\b", 1); break;
                case 'f':  add_bytes(&tmp, "\f", 1); break;
                case 'n':  add_bytes(&tmp, "\n", 1); break;
                case 'r':  add_bytes(&tmp, "\r", 1); break;
                case 't':  add_bytes(&tmp, "\t", 1); break;
                case 'u': {
                    uint32_t u1 = 0;
                    if (!parse_hex4(p, &u1)) {
                        text_free(&tmp);
                        fail(p);
                        return false;
                    }
                    if (u1 >= 0xd800 && u1 <= 0xdbff) {
                        size_t saved = p->pos;
                        if (p->len - p->pos >= 6 && p->data[p->pos] == '\\' && p->data[p->pos + 1] == 'u') {
                            p->pos += 2;
                            uint32_t u2 = 0;
                            if (parse_hex4(p, &u2) && u2 >= 0xdc00 && u2 <= 0xdfff) {
                                uint32_t cp = 0x10000u + (((u1 - 0xd800u) << 10) | (u2 - 0xdc00u));
                                add_wtf8_cp(&tmp, cp);
                                break;
                            }
                            p->pos = saved;
                        }
                        /* Lone high surrogate (RFC 8259 §8.2): preserve as WTF-8 and re-emit as \udXXX. */
                        add_wtf8_cp(&tmp, u1);
                    } else {
                        /* BMP scalar value or lone low surrogate (RFC 8259 §8.2). */
                        add_wtf8_cp(&tmp, u1);
                    }
                    break;
                }
                default:
                    text_free(&tmp);
                    fail(p);
                    return false;
            }
        } else if (c < 0x80) {
            add_bytes(&tmp, p->data + p->pos, 1);
            p->pos++;
        } else {
            size_t k = json_utf8_length((const unsigned char *)p->data + p->pos, p->len - p->pos);
            if (!k) {
                text_free(&tmp);
                fail(p);
                return false;
            }
            add_bytes(&tmp, p->data + p->pos, k);
            p->pos += k;
        }
        if (tmp.failed) {
            text_free(&tmp);
            return false;
        }
    }
    text_free(&tmp);
    fail(p);
    return false;
}

static json_node *new_node(json_kind kind) {
    json_node *n = p_alloc(sizeof(*n));
    if (n) n->kind = kind;
    return n;
}

static json_node *parse_value(json_parser *p, size_t depth);

static json_node *parse_array(json_parser *p, size_t depth) {
    p->pos++; /* '[' */
    json_node *arr = new_node(JSON_ARRAY);
    if (!arr) return NULL;
    skip_ws(p);
    if (p->pos < p->len && p->data[p->pos] == ']') {
        p->pos++;
        return arr;
    }
    for (;;) {
        json_node *item = parse_value(p, depth);
        if (!item) {
            json_tree_free(arr);
            return NULL;
        }
        if (arr->count == arr->capacity) {
            size_t next_cap = arr->capacity ? arr->capacity * 2 : 8;
            json_node **grown = p_alloc(next_cap * sizeof(*grown));
            if (!grown) {
                json_tree_free(item);
                json_tree_free(arr);
                return NULL;
            }
            if (arr->count > 0) memcpy(grown, arr->items, arr->count * sizeof(*grown));
            p_free(arr->items);
            arr->items = grown;
            arr->capacity = next_cap;
        }
        arr->items[arr->count++] = item;
        skip_ws(p);
        if (p->pos >= p->len) {
            fail(p);
            json_tree_free(arr);
            return NULL;
        }
        if (p->data[p->pos] == ']') {
            p->pos++;
            return arr;
        }
        if (p->data[p->pos] != ',') {
            fail(p);
            json_tree_free(arr);
            return NULL;
        }
        p->pos++;
        skip_ws(p);
        if (p->pos >= p->len || p->data[p->pos] == ']') {
            fail(p);
            json_tree_free(arr);
            return NULL;
        }
    }
}

static json_node *parse_object(json_parser *p, size_t depth) {
    p->pos++; /* '{' */
    json_node *obj = new_node(JSON_OBJECT);
    if (!obj) return NULL;
    skip_ws(p);
    if (p->pos < p->len && p->data[p->pos] == '}') {
        p->pos++;
        return obj;
    }
    for (;;) {
        skip_ws(p);
        char *key = NULL;
        size_t key_len = 0;
        if (!parse_string_raw(p, &key, &key_len)) {
            json_tree_free(obj);
            return NULL;
        }
        skip_ws(p);
        if (p->pos >= p->len || p->data[p->pos] != ':') {
            p_free(key);
            fail(p);
            json_tree_free(obj);
            return NULL;
        }
        p->pos++;
        json_node *val = parse_value(p, depth);
        if (!val) {
            p_free(key);
            json_tree_free(obj);
            return NULL;
        }
        if (obj->count == obj->capacity) {
            size_t next_cap = obj->capacity ? obj->capacity * 2 : 8;
            json_member *grown = p_alloc(next_cap * sizeof(*grown));
            if (!grown) {
                p_free(key);
                json_tree_free(val);
                json_tree_free(obj);
                return NULL;
            }
            if (obj->count > 0) memcpy(grown, obj->members, obj->count * sizeof(*grown));
            p_free(obj->members);
            obj->members = grown;
            obj->capacity = next_cap;
        }
        obj->members[obj->count].key = key;
        obj->members[obj->count].key_len = key_len;
        obj->members[obj->count].value = val;
        obj->count++;
        skip_ws(p);
        if (p->pos >= p->len) {
            fail(p);
            json_tree_free(obj);
            return NULL;
        }
        if (p->data[p->pos] == '}') {
            p->pos++;
            return obj;
        }
        if (p->data[p->pos] != ',') {
            fail(p);
            json_tree_free(obj);
            return NULL;
        }
        p->pos++;
        skip_ws(p);
        if (p->pos >= p->len || p->data[p->pos] == '}') {
            fail(p);
            json_tree_free(obj);
            return NULL;
        }
    }
}

static bool is_digit(char c) {
    return c >= '0' && c <= '9';
}

static json_node *parse_number(json_parser *p) {
    size_t start = p->pos;
    if (p->pos < p->len && p->data[p->pos] == '-') p->pos++;
    if (p->pos >= p->len) {
        fail(p);
        return NULL;
    }
    if (p->data[p->pos] == '0') {
        p->pos++;
    } else if (p->data[p->pos] >= '1' && p->data[p->pos] <= '9') {
        p->pos++;
        while (p->pos < p->len && is_digit(p->data[p->pos])) p->pos++;
    } else {
        fail(p);
        return NULL;
    }
    if (p->pos < p->len && p->data[p->pos] == '.') {
        p->pos++;
        if (p->pos >= p->len || !is_digit(p->data[p->pos])) {
            fail(p);
            return NULL;
        }
        while (p->pos < p->len && is_digit(p->data[p->pos])) p->pos++;
    }
    if (p->pos < p->len && (p->data[p->pos] == 'e' || p->data[p->pos] == 'E')) {
        p->pos++;
        if (p->pos < p->len && (p->data[p->pos] == '+' || p->data[p->pos] == '-')) p->pos++;
        if (p->pos >= p->len || !is_digit(p->data[p->pos])) {
            fail(p);
            return NULL;
        }
        while (p->pos < p->len && is_digit(p->data[p->pos])) p->pos++;
    }
    size_t nlen = p->pos - start;
    json_node *n = new_node(JSON_NUMBER);
    if (!n) return NULL;
    n->text = p_alloc(nlen + 1);
    if (!n->text) {
        p_free(n);
        return NULL;
    }
    memcpy(n->text, p->data + start, nlen);
    n->text[nlen] = '\0';
    n->text_len = nlen;
    return n;
}

static bool match_literal(json_parser *p, const char *lit, size_t n) {
    if (p->len - p->pos < n) return false;
    for (size_t i = 0; i < n; i++)
        if (p->data[p->pos + i] != lit[i]) return false;
    p->pos += n;
    return true;
}

static json_node *parse_value(json_parser *p, size_t depth) {
    skip_ws(p);
    if (p->pos >= p->len) {
        fail(p);
        return NULL;
    }
    char c = p->data[p->pos];
    if (c == '{') {
        if (depth >= JSON_MAX_DEPTH) {
            fail(p);
            return NULL;
        }
        return parse_object(p, depth + 1);
    }
    if (c == '[') {
        if (depth >= JSON_MAX_DEPTH) {
            fail(p);
            return NULL;
        }
        return parse_array(p, depth + 1);
    }
    if (c == '"') {
        char *s = NULL;
        size_t slen = 0;
        if (!parse_string_raw(p, &s, &slen)) return NULL;
        json_node *n = new_node(JSON_STRING);
        if (!n) {
            p_free(s);
            return NULL;
        }
        n->text = s;
        n->text_len = slen;
        return n;
    }
    if (c == 't') {
        if (!match_literal(p, "true", 4)) {
            fail(p);
            return NULL;
        }
        json_node *n = new_node(JSON_BOOL);
        if (n) n->boolean = true;
        return n;
    }
    if (c == 'f') {
        if (!match_literal(p, "false", 5)) {
            fail(p);
            return NULL;
        }
        json_node *n = new_node(JSON_BOOL);
        if (n) n->boolean = false;
        return n;
    }
    if (c == 'n') {
        if (!match_literal(p, "null", 4)) {
            fail(p);
            return NULL;
        }
        return new_node(JSON_NULL);
    }
    if (c == '-' || is_digit(c)) return parse_number(p);
    fail(p);
    return NULL;
}

json_node *json_read(const char *data, size_t length, text *error) {
    json_parser p = { .data = data, .len = length, .pos = 0, .line = 1, .error = error, .failed = false };
    if (length > JSON_MAX_BYTES) {
        set_error_line(&p, 1);
        return NULL;
    }
    if (length > 0 && !data) {
        set_error_line(&p, 1);
        return NULL;
    }
    if (length >= 3 && (unsigned char)data[0] == 0xef && (unsigned char)data[1] == 0xbb && (unsigned char)data[2] == 0xbf) {
        set_error_line(&p, 1);
        return NULL;
    }
    if (length >= 2 && (((unsigned char)data[0] == 0xfe && (unsigned char)data[1] == 0xff) ||
                        ((unsigned char)data[0] == 0xff && (unsigned char)data[1] == 0xfe))) {
        set_error_line(&p, 1);
        return NULL;
    }
    json_node *root = parse_value(&p, 0);
    if (!root) return NULL;
    skip_ws(&p);
    if (p.pos != p.len) {
        json_tree_free(root);
        fail(&p);
        return NULL;
    }
    return root;
}

typedef struct {
    text *out;
    size_t limit;
    bool overflow;
} json_writer;

static void w_bytes(json_writer *w, const char *s, size_t n) {
    if (w->overflow || w->out->failed) return;
    if (n > w->limit || w->out->length > w->limit - n) {
        w->overflow = true;
        return;
    }
    add_bytes(w->out, s, n);
}

static void w_string(json_writer *w, const char *s, size_t n) {
    const unsigned char *p = (const unsigned char *)s;
    w_bytes(w, "\"", 1);
    for (size_t i = 0; i < n && !w->overflow && !w->out->failed;) {
        unsigned char c = p[i];
        if (c == '"') w_bytes(w, "\\\"", 2), i++;
        else if (c == '\\') w_bytes(w, "\\\\", 2), i++;
        else if (c == '\b') w_bytes(w, "\\b", 2), i++;
        else if (c == '\f') w_bytes(w, "\\f", 2), i++;
        else if (c == '\n') w_bytes(w, "\\n", 2), i++;
        else if (c == '\r') w_bytes(w, "\\r", 2), i++;
        else if (c == '\t') w_bytes(w, "\\t", 2), i++;
        else if (c < 0x20) {
            char esc[6] = {'\\', 'u', '0', '0', HEX[c >> 4], HEX[c & 15]};
            w_bytes(w, esc, 6), i++;
        } else if (c < 0x80) {
            w_bytes(w, s + i, 1), i++;
        } else if (c == 0xed && n - i >= 3 && p[i + 1] >= 0xa0 && p[i + 1] <= 0xbf && (p[i + 2] & 0xc0) == 0x80) {
            /* WTF-8 lone surrogate (0xD800..0xDFFF): re-emit as \udXXX. */
            uint32_t cp = ((uint32_t)(p[i] & 0x0f) << 12) | ((uint32_t)(p[i + 1] & 0x3f) << 6) | (uint32_t)(p[i + 2] & 0x3f);
            char esc[6] = {'\\', 'u', HEX[(cp >> 12) & 15], HEX[(cp >> 8) & 15], HEX[(cp >> 4) & 15], HEX[cp & 15]};
            w_bytes(w, esc, 6);
            i += 3;
        } else {
            size_t k = json_utf8_length(p + i, n - i);
            if (k) w_bytes(w, s + i, k), i += k;
            else w_bytes(w, REPLACEMENT, 3), i += json_utf8_bad_run(p + i, n - i);
        }
    }
    w_bytes(w, "\"", 1);
}

static void w_indent(json_writer *w, size_t depth) {
    for (size_t i = 0; i < depth && !w->overflow && !w->out->failed; i++)
        w_bytes(w, "  ", 2);
}

static void write_node(json_writer *w, const json_node *n, size_t depth, bool pretty) {
    if (!n || w->overflow || w->out->failed) return;
    switch (n->kind) {
        case JSON_NULL:
            w_bytes(w, "null", 4);
            break;
        case JSON_BOOL:
            if (n->boolean) w_bytes(w, "true", 4);
            else w_bytes(w, "false", 5);
            break;
        case JSON_NUMBER:
            w_bytes(w, n->text, n->text_len);
            break;
        case JSON_STRING:
            w_string(w, n->text, n->text_len);
            break;
        case JSON_ARRAY:
            if (n->count == 0) {
                w_bytes(w, "[]", 2);
                break;
            }
            w_bytes(w, "[", 1);
            if (pretty) w_bytes(w, "\n", 1);
            for (size_t i = 0; i < n->count && !w->overflow && !w->out->failed; i++) {
                if (i > 0) {
                    w_bytes(w, ",", 1);
                    if (pretty) w_bytes(w, "\n", 1);
                }
                if (pretty) w_indent(w, depth + 1);
                write_node(w, n->items[i], depth + 1, pretty);
            }
            if (pretty) {
                w_bytes(w, "\n", 1);
                w_indent(w, depth);
            }
            w_bytes(w, "]", 1);
            break;
        case JSON_OBJECT:
            if (n->count == 0) {
                w_bytes(w, "{}", 2);
                break;
            }
            w_bytes(w, "{", 1);
            if (pretty) w_bytes(w, "\n", 1);
            for (size_t i = 0; i < n->count && !w->overflow && !w->out->failed; i++) {
                if (i > 0) {
                    w_bytes(w, ",", 1);
                    if (pretty) w_bytes(w, "\n", 1);
                }
                if (pretty) w_indent(w, depth + 1);
                w_string(w, n->members[i].key, n->members[i].key_len);
                if (pretty) w_bytes(w, ": ", 2);
                else w_bytes(w, ":", 1);
                write_node(w, n->members[i].value, depth + 1, pretty);
            }
            if (pretty) {
                w_bytes(w, "\n", 1);
                w_indent(w, depth);
            }
            w_bytes(w, "}", 1);
            break;
    }
}

void json_tree_write(text *out, const json_node *root) {
    if (!out || !root) return;
    text pretty = {0};
    json_writer wp = { .out = &pretty, .limit = JSON_MAX_BYTES, .overflow = false };
    write_node(&wp, root, 0, true);
    w_bytes(&wp, "\n", 1);
    if (pretty.failed) {
        out->failed = true;
        text_free(&pretty);
        return;
    }
    if (!wp.overflow) {
        add_bytes(out, pretty.data, pretty.length);
        text_free(&pretty);
        return;
    }
    text_free(&pretty);

    text compact = {0};
    json_writer wc = { .out = &compact, .limit = JSON_MAX_BYTES, .overflow = false };
    write_node(&wc, root, 0, false);
    if (compact.failed || wc.overflow) {
        out->failed = true;
        text_free(&compact);
        return;
    }
    add_bytes(out, compact.data, compact.length);
    text_free(&compact);
}

void json_tree_free(json_node *node) {
    if (!node) return;
    if (node->kind == JSON_STRING || node->kind == JSON_NUMBER) {
        p_free(node->text);
    } else if (node->kind == JSON_ARRAY) {
        for (size_t i = 0; i < node->count; i++) json_tree_free(node->items[i]);
        p_free(node->items);
    } else if (node->kind == JSON_OBJECT) {
        for (size_t i = 0; i < node->count; i++) {
            p_free(node->members[i].key);
            json_tree_free(node->members[i].value);
        }
        p_free(node->members);
    }
    p_free(node);
}
