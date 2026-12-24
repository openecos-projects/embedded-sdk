#include "ecos/bsp/console.h"
#include "ecos/driver/uart.h"
#include "ecos/libc/stdio.h"
#include "stdio.h"
#include "ecos/log.h"

#include <assert.h>
#include <stddef.h>
#include <stdint.h>
#include <string.h>

static char uart_output[256];
static size_t uart_output_size;
static ecos_err_t uart_init_result = ECOS_OK;
static int uart_write_budget = -1;
static int uart_read_result;
static int uart_write_error = ECOS_ERR_IO;

ecos_err_t ecos_uart_init(ecos_uart_port_t port,
                          const ecos_uart_config_t *config)
{
    assert(port == EXPECTED_UART);
    assert(config != NULL);
    return uart_init_result;
}

int ecos_uart_write(ecos_uart_port_t port, const void *data, size_t size)
{
    assert(port == EXPECTED_UART);
    if (uart_write_budget == 0)
        return uart_write_error;
    if (uart_write_budget > 0)
        --uart_write_budget;
    assert(uart_output_size + size <= sizeof(uart_output));
    memcpy(uart_output + uart_output_size, data, size);
    uart_output_size += size;
    return (int)size;
}

int ecos_uart_read(ecos_uart_port_t port, void *data, size_t size)
{
    assert(port == EXPECTED_UART);
    if (uart_read_result > 0 && (size_t)uart_read_result <= size)
        memset(data, '\r', (size_t)uart_read_result);
    return uart_read_result;
}

int ecos_uart_try_read(ecos_uart_port_t port, uint8_t *data)
{
    return ecos_uart_read(port, data, 1);
}

int main(void)
{
    static const char mixed_newlines[] = "a\nb\r\n";
    int result;

    uint8_t byte = 'x';
    assert(bsp_console_write(NULL, 0) == 0);
    assert(bsp_console_read(NULL, 0) == 0);
    assert(bsp_console_try_read(NULL) == ECOS_ERR_INVALID_ARGUMENT);
    assert(bsp_console_read(NULL, 1) == ECOS_ERR_INVALID_ARGUMENT);
    assert(bsp_console_write(NULL, 1) == ECOS_ERR_INVALID_ARGUMENT);
    assert(bsp_console_write("x", 1) == ECOS_ERR_NOT_INITIALIZED);
    assert(bsp_console_read(&byte, 1) == ECOS_ERR_NOT_INITIALIZED);
    assert(bsp_console_try_read(&byte) == ECOS_ERR_NOT_INITIALIZED);
    assert(ecos_log_set_writer(NULL, NULL) == ECOS_OK);
    uart_init_result = ECOS_ERR_UNSUPPORTED;
    assert(bsp_console_init() == ECOS_ERR_UNSUPPORTED);
    assert(ECOS_LOGI("console", "unavailable") == ECOS_ERR_NOT_INITIALIZED);

    assert(printf("unavailable") < 0);
    uart_init_result = ECOS_OK;
    assert(bsp_console_init() == ECOS_OK);
    result = ECOS_LOGI("console", "ready");
    assert(result == (int)strlen("[I][console] ready\r\n"));
    assert(uart_output_size == strlen("[I][console] ready\r\n"));
    assert(memcmp(uart_output, "[I][console] ready\r\n", uart_output_size) == 0);

    uart_output_size = 0u;
    assert(printf("id=%d\r", 7) == 5);
    assert(puts("") == 1);
    assert(uart_output_size == 6u);
    assert(memcmp(uart_output, "id=7\r\n", 6u) == 0);
    uart_write_budget = 2;
    assert(printf("partial") < 0);
    assert(uart_output_size == 8u);
    uart_write_budget = -1;
    assert(ecos_stdio_set_writer(NULL, NULL) == 0);
    assert(puts("detached") < 0);
    assert(ECOS_LOGI("console", "still bound") > 0);
    assert(bsp_console_init() == ECOS_OK);
    assert(putchar('!') == '!');
    uart_output_size = 0u;
    result = bsp_console_write(mixed_newlines, sizeof(mixed_newlines) - 1u);
    assert(result == (int)(sizeof(mixed_newlines) - 1u));
    assert(uart_output_size == strlen("a\r\nb\r\n"));
    assert(memcmp(uart_output, "a\r\nb\r\n", uart_output_size) == 0);

    uart_output_size = 0u;
    uart_write_budget = 1;
    assert(bsp_console_write("\n", 1u) == ECOS_ERR_IO);
    assert(uart_output_size == 1u);
    assert(uart_output[0] == '\r');
    uart_write_budget = -1;
    assert(bsp_console_write("\n", 1u) == 1);
    assert(uart_output_size == 2u);
    assert(memcmp(uart_output, "\r\n", 2u) == 0);
    assert(bsp_console_try_read(&byte) == 0 && byte == 'x');
    uart_read_result = 1;
    assert(bsp_console_try_read(&byte) == 1 && byte == '\n');
    byte = 'x';
    assert(bsp_console_read(&byte, 1) == 1 && byte == '\n');
    uart_read_result = ECOS_ERR_TIMEOUT;
    assert(bsp_console_read(&byte, 1) == ECOS_ERR_TIMEOUT);
    uart_read_result = 2;
    assert(bsp_console_try_read(&byte) == ECOS_ERR_IO);
    assert(bsp_console_read(&byte, 1) == ECOS_ERR_IO);
    uart_read_result = -999;
    assert(bsp_console_try_read(&byte) == ECOS_ERR_IO);
    uart_write_budget = 1;
    uart_write_error = 0;
    assert(bsp_console_write("ab", 2) == 1);
    assert(bsp_console_write("b", 1) == ECOS_ERR_IO);
    uart_write_error = ECOS_ERR_BUSY;
    assert(bsp_console_write("b", 1) == ECOS_ERR_BUSY);
    uart_init_result = -999;
    assert(bsp_console_init() == ECOS_ERR_IO);
    assert(bsp_console_try_read(&byte) == ECOS_ERR_NOT_INITIALIZED);
    return 0;
}
