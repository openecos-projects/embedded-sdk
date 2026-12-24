#include "ecos/bsp/console.h"

#include "ecos/bsp_resources.h"
#include "ecos/driver/uart.h"
#include "ecos/bsp/detail/console_writer.h"

#include <limits.h>

static const ecos_uart_port_t console_uart = ECOS_BOARD_CONSOLE_UART;
static uint8_t initialized;
static uint8_t previous_was_carriage_return;

static int console_map_uart_result(int result)
{
    return ecos_err_is_known(result) ? result : ECOS_ERR_IO;
}

ecos_err_t bsp_console_init(void)
{
    ecos_uart_config_t config = ECOS_UART_CONFIG_DEFAULT;
#ifdef CONFIG_UART_BAUD_RATE
    config.baud_rate = CONFIG_UART_BAUD_RATE;
#endif
    initialized = 0u;
    int result = ecos_uart_init(console_uart, &config);

    if (result != ECOS_OK)
        return console_map_uart_result(result);
    previous_was_carriage_return = 0u;
    result = console_bind_writers();
    initialized = result == ECOS_OK;
    return result;
}

int bsp_console_write(const char *text, size_t size)
{
    size_t consumed;

    if ((text == NULL && size != 0u) || size > INT_MAX)
        return ECOS_ERR_INVALID_ARGUMENT;

    if (size == 0u)
        return 0;
    if (!initialized)
        return ECOS_ERR_NOT_INITIALIZED;

    for (consumed = 0u; consumed < size; ++consumed) {
        int result;

        if (text[consumed] == '\n' && previous_was_carriage_return == 0u) {
            const char carriage_return = '\r';
            result = ecos_uart_write(console_uart, &carriage_return, 1u);
            if (result != 1)
                return consumed == 0u ?
                       (result < 0 ? console_map_uart_result(result) :
                                     ECOS_ERR_IO) :
                       (int)consumed;
            previous_was_carriage_return = 1u;
        }
        result = ecos_uart_write(console_uart, &text[consumed], 1u);
        if (result != 1)
            return consumed == 0u ?
                   (result < 0 ? console_map_uart_result(result) :
                                 ECOS_ERR_IO) :
                   (int)consumed;
        previous_was_carriage_return = text[consumed] == '\r';
    }
    return (int)consumed;
}

int bsp_console_read(void *data, size_t size)
{
    uint8_t *bytes = (uint8_t *)data;
    int result;
    int index;

    if ((data == NULL && size != 0u) || size > INT_MAX)
        return ECOS_ERR_INVALID_ARGUMENT;

    if (size == 0u)
        return 0;
    if (!initialized)
        return ECOS_ERR_NOT_INITIALIZED;

    result = ecos_uart_read(console_uart, data, size);
    if (result < 0 || (size_t)result > size)
        return console_map_uart_result(result);
    for (index = 0; index < result; ++index) {
        if (bytes[index] == '\r')
            bytes[index] = '\n';
    }
    return result;
}

int bsp_console_try_read(uint8_t *data)
{
    int result;

    if (data == NULL)
        return ECOS_ERR_INVALID_ARGUMENT;

    if (!initialized)
        return ECOS_ERR_NOT_INITIALIZED;

    result = ecos_uart_try_read(console_uart, data);
    if (result < 0 || result > 1)
        return console_map_uart_result(result);
    if (result == 1 && *data == '\r')
        *data = '\n';
    return result;
}
