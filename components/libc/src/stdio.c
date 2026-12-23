#include "stdio.h"
#include "string.h"
#include "stdio_port.h"
#include <limits.h>
#include <stdint.h>

int putchar(int c)
{
    char byte = (char)c;
    return ecos_stdio_write(&byte, 1u) < 0 ? -1 : (unsigned char)c;
}

int puts(const char *str)
{
    size_t size = strlen(str);
    if (size >= INT_MAX || ecos_stdio_write(str, size) < 0 || putchar('\n') < 0)
        return -1;
    return (int)size + 1;
}

struct output {
    char *next;
    size_t remaining;
};

/* A NULL output selects stdout. A zero-capacity output only counts bytes. */
static int emit(struct output *out, const char *data, size_t size, int count)
{
    if (size > (size_t)(INT_MAX - count))
        return -1;
    if (!out) {
        if (ecos_stdio_write(data, size) < 0)
            return -1;
    } else if (out->remaining) {
        size_t n = size < out->remaining ? size : out->remaining;
        memcpy(out->next, data, n);
        out->next += n;
        out->remaining -= n;
    }
    return count + (int)size;
}

/* The freestanding RV32 runtime has no 64-bit division helpers. Divide
 * the upper word first, then carry the remainder through two halfwords.
 * Each partial dividend is at most 9 * 65536 + 65535. */
static unsigned divide_by_ten(unsigned long long *value)
{
    uint32_t low = (uint32_t)*value;
    uint32_t high = (uint32_t)(*value >> 32);
    if (!high) {
        *value = low / 10;
        return low % 10;
    }
    uint32_t middle = ((high % 10) << 16) | (low >> 16);
    uint32_t last = ((middle % 10) << 16) | (low & 0xffffu);
    *value = ((unsigned long long)(high / 10) << 32) | ((middle / 10) << 16) | (last / 10);
    return last % 10;
}

static int format_output(struct output *out, const char *fmt, va_list args)
{
    int count = 0;
    while (*fmt) {
        if (*fmt != '%' || !fmt[1]) {
            const char *start = fmt++;
            while (*fmt && *fmt != '%')
                ++fmt;
            count = emit(out, start, (size_t)(fmt - start), count);
            if (count < 0)
                return -1;
            continue;
        }

        ++fmt;
        char buffer[32];
        char pad = *fmt == '0' ? '0' : ' ';
        unsigned width = 0;
        while (*fmt >= '0' && *fmt <= '9') {
            width = width * 10 + (unsigned)(*fmt++ - '0');
            if (width >= sizeof(buffer))
                return -1;
        }
        int longs = 0;
        while (longs < 2 && *fmt == 'l') {
            ++longs;
            ++fmt;
        }
        if (!*fmt)
            return -1;
        char spec = *fmt++;
        const char *data = buffer;
        size_t length;
        if (!longs && spec == 's') {
            data = va_arg(args, const char *);
            if (!data)
                data = "(null)";
            length = strlen(data);
        } else if (!longs && (spec == 'c' || spec == '%')) {
            buffer[0] = spec == '%' ? '%' : (char)va_arg(args, int);
            length = 1;
        } else if (spec == 'd' || spec == 'i' || spec == 'u' || spec == 'x' ||
                   spec == 'X' || (!longs && spec == 'p')) {
            unsigned long long value;
            int negative = 0;
            if (spec == 'p') {
                value = (uintptr_t)va_arg(args, void *);
                /* ECOS applies the width to digits after the pointer prefix. */
                count = emit(out, "0x", 2, count);
                if (count < 0)
                    return -1;
            } else if (spec == 'd' || spec == 'i') {
                long long number = longs == 2 ? va_arg(args, long long) :
                                   longs == 1 ? va_arg(args, long) : va_arg(args, int);
                negative = number < 0;
                /* Negate in unsigned arithmetic so LLONG_MIN is representable. */
                value = negative ? 0ULL - (unsigned long long)number : (unsigned long long)number;
            } else {
                value = longs == 2 ? va_arg(args, unsigned long long) :
                        longs == 1 ? va_arg(args, unsigned long) : va_arg(args, unsigned int);
            }

            char *end = buffer + sizeof(buffer);
            char *p = end;
            if (spec == 'x' || spec == 'X' || spec == 'p') {
                const char *digits = spec == 'X' ? "0123456789ABCDEF" : "0123456789abcdef";
                do {
                    *--p = digits[value & 15];
                    value >>= 4;
                } while (value);
            } else {
                do {
                    *--p = (char)('0' + divide_by_ten(&value));
                } while (value);
            }
            if (negative && pad == ' ')
                *--p = '-';
            if (negative && pad == '0' && width)
                --width;
            while ((size_t)(end - p) < width)
                *--p = pad;
            if (negative && pad == '0')
                *--p = '-';
            data = p;
            length = (size_t)(end - p);
        } else {
            buffer[0] = '%';
            buffer[1] = spec;
            length = 2;
        }
        count = emit(out, data, length, count);
        if (count < 0)
            return -1;
    }
    return count;
}

int vprintf(const char *fmt, va_list args)
{
    return format_output(NULL, fmt, args);
}

int vsnprintf(char *str, size_t size, const char *fmt, va_list args)
{
    struct output out = { str, size ? size - 1 : 0 };
    int result = format_output(&out, fmt, args);
    if (size)
        *out.next = '\0';
    return result;
}

int snprintf(char *buffer, size_t size, const char *format, ...)
{
    va_list args;
    va_start(args, format);
    int result = vsnprintf(buffer, size, format, args);
    va_end(args);
    return result;
}

int printf(const char *fmt, ...)
{
    va_list args;
    va_start(args, fmt);
    int result = vprintf(fmt, args);
    va_end(args);
    return result;
}
