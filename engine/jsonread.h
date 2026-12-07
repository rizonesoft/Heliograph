/* Read and write a JSON document without floating point or system calls: preserves object key order, repeated keys,
   and exact number text, refusing non-JSON input with a 1-based line number. */
#pragma once
#include "base.h"

enum {
    JSON_MAX_DEPTH = 64,
    JSON_MAX_BYTES = 1048576
};

typedef enum {
    JSON_NULL,
    JSON_BOOL,
    JSON_NUMBER,
    JSON_STRING,
    JSON_ARRAY,
    JSON_OBJECT
} json_kind;

typedef struct json_node json_node;

typedef struct {
    char *key;
    size_t key_len;
    json_node *value;
} json_member;

struct json_node {
    json_kind kind;
    bool boolean;
    char *text;
    size_t text_len;
    json_node **items;
    json_member *members;
    size_t count;
    size_t capacity;
};

/* Parses length bytes of RFC 8259 JSON. Returns a tree owned by the caller (free with json_tree_free), or NULL on
   error (writing "not JSON (line <n>)" to error when error is non-NULL and not out of memory). Escaped lone UTF-16
   surrogates (\uD800..\uDFFF) are preserved via WTF-8 in string nodes and re-emitted as \udXXX by json_tree_write;
   literal invalid UTF-8 bytes in input are refused. */
json_node *json_read(const char *data, size_t length, text *error);

/* Serializes root into out (2-space indented with trailing newline, stopping early and falling back to compact when
   pretty output would exceed JSON_MAX_BYTES). If even compact output exceeds JSON_MAX_BYTES, sets out->failed = true
   without writing oversized output. Numbers are written verbatim; object member order is preserved. */
void json_tree_write(text *out, const json_node *root);

/* Frees a tree returned by json_read (safe on NULL). */
void json_tree_free(json_node *node);
