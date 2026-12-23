#ifndef __STDIO_H__
#define __STDIO_H__

#include <stdarg.h>
#include <stddef.h>

#ifdef __cplusplus
extern "C" {
#endif

/* Output functions return a negative value on failure. */
int putchar(int c);

/**
 * @brief Formatted output to stdout
 * @param fmt Format string
 * @param ... Variable arguments
 * @return Number of characters written, or a negative error
 */
int printf(const char *fmt, ...);

/**
 * @brief Write a string followed by a newline to stdout
 * @param str Null-terminated string to write
 * @return Number of characters written
 */
int puts(const char *str);

/**
 * @brief Formatted output with va_list
 * @param fmt Format string
 * @param args Variable argument list
 * @return Number of characters written
 */
int vprintf(const char *fmt, va_list args);

int vsnprintf(char *str, size_t size, const char *fmt, va_list args);

int snprintf(char *buffer, size_t size, const char *format, ...);

#ifdef __cplusplus
}
#endif

#endif
