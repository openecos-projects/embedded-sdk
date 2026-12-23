#include "string.h"
#define CHECK(c) do { if (!(c)) return __LINE__; } while (0)
int main(void)
{
    char buf[8] = "abcdef";
    CHECK(memcpy(buf + 1, "123", 3) == buf + 1 && !strcmp(buf, "a123ef"));
    CHECK(memmove(buf + 1, buf, 5) == buf + 1 && !strcmp(buf, "aa123e"));
    CHECK(memmove(buf, buf + 1, 5) == buf && !strcmp(buf, "a123ee"));
    CHECK(memmove(buf, buf, 0) == buf && memcpy(buf, "", 0) == buf);
    CHECK(memset(buf + 1, 0x1ff, 2) == buf + 1 && (unsigned char)buf[2] == 255);
    CHECK(memcmp("\x7f", "\xff", 1) < 0 && memcmp("b", "a", 1) > 0);
    CHECK(strcmp("\x80", "\x7f") > 0 && strncmp("ab", "abc", 3) < 0);
    CHECK(strncpy(buf, "a\0xxx", 5) == buf && !memcmp(buf, "a\0\0\0\0e", 6));
    CHECK(strncpy(buf, "xy", 0) == buf && buf[0] == 'a');
    CHECK(strncpy(buf, "xyz", 2) == buf && !strcmp(buf, "xy"));
    CHECK(strlen("") == 0 && strlen(buf) == 2 && strchr(buf, 0) == buf + 2);
    return 0;
}
