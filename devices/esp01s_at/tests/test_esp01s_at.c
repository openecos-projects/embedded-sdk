#include "ecos/device/esp01s_at.h"
#include "ecos/driver/timer.h"

#include <assert.h>
#include <string.h>

static const char *reply;
static int continuous;
static int read_error;
static int short_write;
static uint32_t idle_ms;

ecos_err_t ecos_uart_init(ecos_uart_port_t port, const ecos_uart_config_t *config)
{
    assert(port == ECOS_UART_PORT_1 && config->baud_rate == 115200u);
    return ECOS_OK;
}

int ecos_uart_write(ecos_uart_port_t port, const void *data, size_t size)
{
    assert(port == ECOS_UART_PORT_1 && data != NULL);
    return short_write ? 0 : (int)size;
}

int ecos_uart_try_read(ecos_uart_port_t port, uint8_t *data)
{
    assert(port == ECOS_UART_PORT_1);
    if (read_error != 0)
        return read_error;
    if (continuous) {
        *data = 'x';
        return 1;
    }
    if (*reply == '\0')
        return 0;
    *data = (uint8_t)*reply++;
    return 1;
}

ecos_err_t ecos_timer_delay_ms(ecos_timer_id_t timer, uint32_t duration_ms)
{
    assert(timer == ECOS_TIMER_DEFAULT);
    idle_ms += duration_ms;
    return ECOS_OK;
}

int main(void)
{
    const ecos_esp01s_config_t config = ECOS_ESP01S_CONFIG_DEFAULT;
    ecos_esp01s_t module;
    char version[32];
    char long_reply[384];

    reply = "ERROR\r\n";
    assert(ecos_esp01s_init(&module, &config) == ECOS_ERR_IO);
    assert(ecos_esp01s_set_mode(&module, ECOS_ESP01S_MODE_STA) == ECOS_ERR_NOT_INITIALIZED);
    reply = "OK\r\nFAIL\r\n";
    assert(ecos_esp01s_init(&module, &config) == ECOS_ERR_IO);
    assert(module.initialized == 0u);

    reply = "AT\r\r\nOK\r\nATE0\r\r\nOK\r\n";
    assert(ecos_esp01s_init(&module, &config) == ECOS_OK);
    reply = "\r\nAT+GMR\r\nAT version 1.2\r\nSDK version 3\r\n\r\nOK\r\n";
    assert(ecos_esp01s_get_version(&module, version, sizeof(version)) == ECOS_OK);
    assert(strcmp(version, "AT version 1.2") == 0);

    memset(long_reply, 'V', 350u);
    strcpy(long_reply + 350u, "\r\nOK\r\n");
    reply = long_reply;
    assert(ecos_esp01s_get_version(&module, version, 4u) == ECOS_OK);
    assert(strcmp(version, "VVV") == 0);
    strcpy(long_reply + 350u, "\r\nERROR\r\n");
    reply = long_reply;
    assert(ecos_esp01s_get_version(&module, version, sizeof(version)) == ECOS_ERR_IO);
    assert(version[0] == '\0');

    reply = "OKAY\r\nERROR\r\n";
    assert(ecos_esp01s_set_mode(&module, ECOS_ESP01S_MODE_STA) == ECOS_ERR_IO);
    reply = "NO ERROR HERE\r\nOK\r\n";
    assert(ecos_esp01s_set_mode(&module, ECOS_ESP01S_MODE_STA) == ECOS_OK);
    reply = "OK\r\nOK\r\ninfo>text\r\n>";
    assert(ecos_esp01s_enter_passthrough(&module) == ECOS_OK);
    assert(*reply == '\0');

    assert(ecos_esp01s_send(&module, "hello", 5u) == ECOS_OK);
    short_write = 1;
    assert(ecos_esp01s_send(&module, "hello", 5u) == ECOS_ERR_IO);
    short_write = 0;

    reply = "";
    assert(ecos_esp01s_init(&module, &config) == ECOS_ERR_TIMEOUT);
    assert(idle_ms > 0u && module.initialized == 0u);
    continuous = 1;
    assert(ecos_esp01s_init(&module, &config) == ECOS_ERR_TIMEOUT);
    continuous = 0;
    read_error = ECOS_ERR_BUSY;
    assert(ecos_esp01s_init(&module, &config) == ECOS_ERR_BUSY);
    read_error = 0;
    short_write = 1;
    assert(ecos_esp01s_init(&module, &config) == ECOS_ERR_IO);
    assert(module.initialized == 0u);
    return 0;
}
