#include "ecos/libc/stdio.h"
#include <stdio.h>
#include <string.h>

#define CHECK(condition) do { if (!(condition)) return __LINE__; } while (0)

struct capture {
    char bytes[80];
    size_t used;
    int budget;
};

static int capture_write(void *context, const char *data, size_t size)
{
    struct capture *out = context;
    if (out->budget == 0)
        return -1;
    --out->budget;
    if (size > 2)
        size = 2;
    if (size > sizeof(out->bytes) - out->used)
        return -1;
    memcpy(out->bytes + out->used, data, size);
    out->used += size;
    return (int)size;
}

static int invalid_write(void *context, const char *data, size_t size)
{
    (void)data;
    return context == NULL ? 0 : (int)size + 1;
}

int main(void)
{
    struct capture out = { {0}, 0, 80 };
    const char expected[] = "abc:-42:00ff:%:\0!ok\n";
    char buffer[5];
    CHECK(printf("unbound") < 0);
    CHECK(puts("unbound") < 0);
    CHECK(snprintf(buffer, sizeof(buffer), "%s", "hello") == 5);
    CHECK(memcmp(buffer, "hell", 5) == 0);
    CHECK(ecos_stdio_set_writer(capture_write, &out) == 0);
    CHECK(ecos_stdio_set_writer(NULL, &out) < 0);
    CHECK(printf("%s:%d:%04x:%%:%c", "abc", -42, 255u, 0) == 16);
    CHECK(putchar('!') == '!');
    CHECK(puts("ok") == 3);
    CHECK(out.used == sizeof(expected) - 1);
    CHECK(memcmp(out.bytes, expected, out.used) == 0);
    out.budget = 1;
    CHECK(printf("1234") < 0);
    CHECK(out.used == sizeof(expected) + 1);
    CHECK(putchar('!') < 0);
    CHECK(ecos_stdio_set_writer(invalid_write, NULL) == 0);
    CHECK(printf("no progress") < 0);
    CHECK(ecos_stdio_set_writer(invalid_write, &out) == 0);
    CHECK(puts("overreported") < 0);
    CHECK(ecos_stdio_set_writer(NULL, NULL) == 0);
    CHECK(printf("detached") < 0);
    return 0;
}
