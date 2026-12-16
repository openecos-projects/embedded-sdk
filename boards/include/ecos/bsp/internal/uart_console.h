#ifndef ECOS_BSP_INTERNAL_UART_CONSOLE_H
#define ECOS_BSP_INTERNAL_UART_CONSOLE_H

#include "ecos/driver/uart.h"

#include <limits.h>

static inline int console_map_uart_result(int result)
{
    if (result >= 0)
        return result;
    return ecos_err_is_known(result) ? result : ECOS_ERR_IO;
}

/* Return input bytes consumed, excluding any inserted CR. Preserve the last
 * transmitted byte across short writes and retries, even for an inserted CR. */
static inline int console_uart_write_text(ecos_uart_port_t port, uint8_t *last_cr,
                                          const char *text, size_t size)
{
    size_t consumed = 0u;

    if ((text == NULL && size != 0u) || size > INT_MAX)
        return ECOS_ERR_INVALID_ARGUMENT;

    while (consumed < size) {
        size_t end = consumed + 1u;
        int result;

        if (text[consumed] == '\n' && *last_cr == 0u) {
            result = ecos_uart_write(port, "\r", 1u);
            if (result != 1)
                return consumed != 0u ? (int)consumed :
                       (result < 0 ? console_map_uart_result(result) : ECOS_ERR_IO);
            *last_cr = 1u;
        }
        /* Send preformatted CRLF and ordinary text in one contiguous span. */
        while (end < size && !(text[end] == '\n' && text[end - 1u] != '\r'))
            ++end;
        result = ecos_uart_write(port, text + consumed, end - consumed);
        if (result <= 0 || (size_t)result > end - consumed)
            return consumed != 0u ? (int)consumed :
                   (result < 0 ? console_map_uart_result(result) : ECOS_ERR_IO);
        consumed += (size_t)result;
        *last_cr = text[consumed - 1u] == '\r';
        if (consumed != end)
            break;
    }
    return (int)consumed;
}

#endif
