#include "stdio.h"
#include "ecos/internal/format_digits.h"

#include <limits.h>

typedef struct {
    char *dest;
    size_t remaining;
    int count;
    void (*write_char)(char);
} output_t;

/* A truncated buffer still reports the complete length. Never iterate over
 * padding that cannot fit. Only vprintf needs a UART backend. */
static void repeat(output_t *out, char value, unsigned amount)
{
    if (out->count < 0 || amount > (unsigned)(INT_MAX - out->count)) {
        out->count = -1;
        return;
    }
    out->count += (int)amount;
    if (out->write_char != NULL) {
        while (amount-- != 0u)
            out->write_char(value);
    } else {
        if (amount > out->remaining)
            amount = (unsigned)out->remaining;
        out->remaining -= amount;
        while (amount-- != 0u)
            *out->dest++ = value;
    }
}

static void number(output_t *out, uint64_t magnitude, int negative,
                   char specifier, unsigned width, char pad)
{
    char digits[ECOS_INTEGER_DIGITS];
    size_t count = (specifier == 'x' || specifier == 'X' || specifier == 'p')
                   ? ecos_hexadecimal_digits(magnitude, specifier == 'X', digits)
                   : ecos_decimal_digits(magnitude, digits);
    unsigned total = (unsigned)count + (unsigned)negative;
    size_t i;

    if (negative && pad == '0')
        repeat(out, '-', 1);
    if (width > total)
        repeat(out, pad, width - total);
    if (negative && pad != '0')
        repeat(out, '-', 1);
    for (i = 0; i < count; ++i)
        repeat(out, digits[i], 1);
}

static int format_output(output_t *out, const char *fmt, va_list args)
{
    while (out->count >= 0 && *fmt != '\0') {
        enum { LENGTH_DEFAULT, LENGTH_L, LENGTH_LL, LENGTH_Z } length = LENGTH_DEFAULT;
        unsigned width = 0;
        char pad = ' ';
        char specifier;

        if (*fmt != '%') {
            repeat(out, *fmt++, 1);
            continue;
        }
        ++fmt;
        if (*fmt == '0') {
            pad = '0';
            ++fmt;
        }
        while (*fmt >= '0' && *fmt <= '9') {
            unsigned digit = (unsigned)(*fmt++ - '0');

            if (width > INT_MAX / 10u ||
                (width == INT_MAX / 10u && digit > INT_MAX % 10u))
                return -1;
            width = width * 10u + digit;
        }
        if (*fmt == 'l') {
            ++fmt;
            length = LENGTH_L;
            if (*fmt == 'l') {
                ++fmt;
                length = LENGTH_LL;
            }
        } else if (*fmt == 'z') {
            ++fmt;
            length = LENGTH_Z;
        }
        if (*fmt == '\0') {
            repeat(out, '%', 1);
            break;
        }
        specifier = *fmt++;
        switch (specifier) {
        case 'c':
            if (width > 1)
                repeat(out, ' ', width - 1);
            repeat(out, (char)va_arg(args, int), 1);
            break;
        case 's': {
            const char *str = va_arg(args, const char *);
            unsigned n = 0;

            if (str == NULL)
                str = "(null)";
            while (n < width && str[n] != '\0')
                ++n;
            repeat(out, ' ', width - n);
            while (out->count >= 0 && *str != '\0')
                repeat(out, *str++, 1);
            break;
        }
        case 'd':
        case 'i': {
            int64_t value;

            if (length == LENGTH_LL)
                value = va_arg(args, long long);
            else if (length == LENGTH_L)
                value = va_arg(args, long);
            else if (length == LENGTH_Z)
                value = va_arg(args, ptrdiff_t);
            else
                value = va_arg(args, int);
            number(out, ecos_signed_magnitude(value), value < 0,
                   specifier, width, pad);
            break;
        }
        case 'u':
        case 'x':
        case 'X': {
            uint64_t value;

            if (length == LENGTH_LL)
                value = va_arg(args, unsigned long long);
            else if (length == LENGTH_L)
                value = va_arg(args, unsigned long);
            else if (length == LENGTH_Z)
                value = va_arg(args, size_t);
            else
                value = va_arg(args, unsigned int);
            number(out, value, 0, specifier, width, pad);
            break;
        }
        case 'p':
            repeat(out, '0', 1);
            repeat(out, 'x', 1);
            number(out, (uintptr_t)va_arg(args, void *), 0, specifier, width, pad);
            break;
        default:
            if (specifier != '%')
                repeat(out, '%', 1);
            repeat(out, specifier, 1);
            break;
        }
    }
    return out->count;
}

int vsnprintf(char *str, size_t size, const char *fmt, va_list args)
{
    output_t out = { str, size ? size - 1u : 0u, 0, NULL };
    int result = format_output(&out, fmt, args);

    if (size != 0u)
        *out.dest = '\0';
    return result;
}

int snprintf(char *buffer, size_t size, const char *format, ...)
{
    va_list args;
    int result;

    va_start(args, format);
    result = vsnprintf(buffer, size, format, args);
    va_end(args);
    return result;
}

int vprintf(const char *fmt, va_list args)
{
    output_t out = { NULL, 0, 0, hal_sys_putchar };

    return format_output(&out, fmt, args);
}

int printf(const char *fmt, ...)
{
    va_list args;
    int result;

    va_start(args, fmt);
    result = vprintf(fmt, args);
    va_end(args);
    return result;
}

int puts(const char *str)
{
    int count = 0;

    while (*str != '\0') {
        if (count == INT_MAX - 1)
            return -1;
        hal_sys_putchar(*str++);
        ++count;
    }
    hal_sys_putchar('\n');
    return count + 1;
}
