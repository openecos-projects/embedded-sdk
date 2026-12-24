#include "stdio.h"
#include "string.h"

#include <limits.h>
#include <stdint.h>

/* The SDK assert macro is disabled in release builds. */
#define CHECK(x) do { if (!(x)) return __LINE__; } while (0)

static char uart[96];
static size_t length;

void hal_sys_putchar(char c)
{
    if (length < sizeof(uart))
        uart[length++] = c;
}

int main(void)
{
    char out[96];
    char dst[5] = {1, 2, 3, 4, 5};
    const char src[4] = {'A', 0, 'B', 'C'};
    const unsigned char high = 255, low = 1;
    size_t (*legacy_compare)(const void *, const void *, size_t) = memcmp;

    CHECK(legacy_compare("a", "a", 1) == 0);
    CHECK(legacy_compare("a", "b", 1) != 0);
    CHECK(ecos_memcmp(&low, &high, 1) < 0);
    CHECK(ecos_memcmp(&high, &low, 1) > 0);
    CHECK(ecos_memcmp("abc", "abd", 2) == 0);
    CHECK(ecos_memcmp("a", "b", 0) == 0);
    CHECK(strncpy(dst, src, 0) == dst && dst[0] == 1);
    CHECK(strncpy(dst, src, 4) == dst);
    CHECK(dst[0] == 'A' && !dst[1] && !dst[2] && !dst[3] && dst[4] == 5);
    CHECK(strncpy(dst, "ABCDE", 4) == dst);
    CHECK(memcmp(dst, "ABCD", 4) == 0 && dst[4] == 5);

    CHECK(snprintf(NULL, 0, "abc") == 3);
    CHECK(snprintf(NULL, 0, "%032d%s", -4, "xy") == 34);
    out[1] = '!';
    CHECK(snprintf(out, 1, "abc") == 3 && out[0] == 0 && out[1] == '!');
    CHECK(snprintf(out, sizeof(out), "%u %i", UINT_MAX, INT_MIN) == 22);
    CHECK(strcmp(out, "4294967295 -2147483648") == 0);
    CHECK(snprintf(out, sizeof(out), "%lld %llu", LLONG_MIN, ULLONG_MAX) == 41);
    CHECK(strcmp(out, "-9223372036854775808 18446744073709551615") == 0);
    CHECK(snprintf(out, sizeof(out), "%lu %lX %zu", 4294967295ul,
                   0xabcdeful, (size_t)42) == 20);
    CHECK(strcmp(out, "4294967295 ABCDEF 42") == 0);
    CHECK(snprintf(out, sizeof(out), "%31d", -3) == 31);
    CHECK(out[0] == ' ' && strcmp(out + 29, "-3") == 0);
    CHECK(snprintf(out, sizeof(out), "%032d", -3) == 32);
    CHECK(out[0] == '-' && out[1] == '0' && strcmp(out + 31, "3") == 0);
    CHECK(snprintf(out, sizeof(out), "%033llx", ULLONG_MAX) == 33);
    CHECK(out[16] == '0' && strcmp(out + 17, "ffffffffffffffff") == 0);
    out[4] = '!';
    CHECK(snprintf(out, 4, "%032d", -3) == 32);
    CHECK(strcmp(out, "-00") == 0 && out[4] == '!');
    CHECK(snprintf(out, 4, "%2147483647u", 1u) == INT_MAX);
    CHECK(strcmp(out, "   ") == 0 && out[4] == '!');
    CHECK(snprintf(out, 4, "%2147483647u!", 1u) < 0 && out[3] == 0);
    CHECK(snprintf(out, 4, "%9999999999999999d", 1) < 0);
    CHECK(snprintf(out, sizeof(out), "%08X %c %% %p", 11u, 'Z',
                   (void *)(uintptr_t)0xabc) == 18);
    CHECK(strcmp(out, "0000000B Z % 0xabc") == 0);

    CHECK(printf("%032d/%llu", -123, ULLONG_MAX) == 53);
    CHECK(length == 53 && uart[0] == '-' && uart[1] == '0');
    CHECK(strcmp(uart + 29, "123/18446744073709551615") == 0);
    return 0;
}
