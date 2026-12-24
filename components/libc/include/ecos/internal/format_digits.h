#ifndef ECOS_INTERNAL_FORMAT_DIGITS_H
#define ECOS_INTERNAL_FORMAT_DIGITS_H

#include <stddef.h>
#include <stdint.h>

/* Shared by stdio and the bounded log writer. Return digits only, without
 * padding or a terminator. Avoid 64-bit division on freestanding RV32. */
#define ECOS_INTEGER_DIGITS 20u

static inline size_t ecos_decimal_digits(uint64_t value, char *digits)
{
    static const uint64_t powers[] = {
        UINT64_C(10000000000000000000),
        UINT64_C(1000000000000000000),
        UINT64_C(100000000000000000),
        UINT64_C(10000000000000000),
        UINT64_C(1000000000000000),
        UINT64_C(100000000000000),
        UINT64_C(10000000000000),
        UINT64_C(1000000000000),
        UINT64_C(100000000000),
        UINT64_C(10000000000),
        UINT64_C(1000000000),
        UINT64_C(100000000),
        UINT64_C(10000000),
        UINT64_C(1000000),
        UINT64_C(100000),
        UINT64_C(10000),
        UINT64_C(1000),
        UINT64_C(100),
        UINT64_C(10),
        UINT64_C(1)
    };
    size_t count = 0u;
    size_t index;
    int started = 0;

    for (index = 0u; index < sizeof(powers) / sizeof(powers[0]); ++index) {
        unsigned digit = 0u;

        while (value >= powers[index]) {
            value -= powers[index];
            ++digit;
        }
        if (digit != 0u || started != 0 || powers[index] == UINT64_C(1)) {
            digits[count++] = (char)('0' + digit);
            started = 1;
        }
    }
    return count;
}

static inline size_t ecos_hexadecimal_digits(uint64_t value, int uppercase, char *digits)
{
    const char *alphabet = uppercase != 0 ?
                           "0123456789ABCDEF" : "0123456789abcdef";
    char reversed[16];
    size_t count = 0u;
    size_t index;

    do {
        reversed[count++] = alphabet[(unsigned)(value & UINT64_C(0x0f))];
        value >>= 4;
    } while (value != 0u);

    for (index = 0u; index < count; ++index)
        digits[index] = reversed[count - index - 1u];
    return count;
}

static inline uint64_t ecos_signed_magnitude(int64_t value)
{
    if (value >= 0)
        return (uint64_t)value;
    return (uint64_t)(-(value + 1)) + UINT64_C(1);
}

#endif
