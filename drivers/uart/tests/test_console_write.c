/* Exercise the real BSP and UART driver with a short-writing HAL. */
#include "ecos/bsp/console.h"
#include "ecos/hal/uart.h"
#include "ecos/log.h"

#include <assert.h>
#include <limits.h>
#include <string.h>

static char output[512];
static size_t used;
static unsigned calls;
static unsigned fail_call;
static int fail_result;

ecos_err_t hal_uart_init(hal_uart_port_t port, const hal_uart_config_t *config)
{
    assert(port == HAL_UART_PORT_0 && config != NULL);
    return ECOS_OK;
}

int hal_uart_write(hal_uart_port_t port, const uint8_t *data, size_t size)
{
    assert(port == HAL_UART_PORT_0);
    if (++calls == fail_call) {
        if (fail_result <= 0)
            return fail_result;
        assert((size_t)fail_result < size);
        size = (size_t)fail_result;
    }
    assert(used + size <= sizeof(output));
    memcpy(output + used, data, size);
    used += size;
    return (int)size;
}

int hal_uart_read(hal_uart_port_t port, uint8_t *data, size_t size)
{
    (void)port;
    (void)data;
    (void)size;
    return 0;
}

int hal_uart_try_read(hal_uart_port_t port, uint8_t *data)
{
    (void)port;
    (void)data;
    return 0;
}

ecos_err_t ecos_log_set_writer(ecos_log_writer_t writer, void *context)
{
    assert(writer != NULL && context == NULL);
    return ECOS_OK;
}

int main(void)
{
    char message[257];

    assert(bsp_console_init() == ECOS_OK);
    assert(bsp_console_write(NULL, 0u) == 0);
    assert(bsp_console_write(NULL, 1u) == ECOS_ERR_INVALID_ARGUMENT);
    assert(bsp_console_write("x", (size_t)INT_MAX + 1u) == ECOS_ERR_INVALID_ARGUMENT);
    memset(message, 'A', 256u);
    message[256] = '\n';
    assert(bsp_console_write(message, sizeof(message)) == 257);
    assert(used == 258u && calls == 3u);
    assert(memcmp(output, message, 256u) == 0);
    assert(memcmp(output + 256u, "\r\n", 2u) == 0);

    used = 0u;
    calls = 0u;
    assert(bsp_console_write("a\r\nb\r", 5u) == 5 && calls == 1u);
    assert(bsp_console_write("\n\n", 2u) == 2);
    assert(used == 8u && memcmp(output, "a\r\nb\r\n\r\n", 8u) == 0);

    used = 0u;
    fail_call = calls + 1u;
    fail_result = 2;
    assert(bsp_console_write("a\r\nb", 4u) == 2);
    assert(bsp_console_write("\nb", 2u) == 2);
    assert(used == 4u && memcmp(output, "a\r\nb", 4u) == 0);

    used = 0u;
    fail_call = calls + 3u;
    fail_result = ECOS_ERR_TIMEOUT;
    assert(bsp_console_write("x\ny", 3u) == 1);
    assert(used == 2u && memcmp(output, "x\r", 2u) == 0);
    assert(bsp_console_write("\ny", 2u) == 2);
    assert(used == 4u && memcmp(output, "x\r\ny", 4u) == 0);
    fail_call = calls + 1u;
    assert(bsp_console_write("text", 4u) == ECOS_ERR_TIMEOUT);
    fail_call = calls + 1u;
    fail_result = 0;
    assert(bsp_console_write("text", 4u) == ECOS_ERR_IO);
    assert(used == 4u);
    return 0;
}
