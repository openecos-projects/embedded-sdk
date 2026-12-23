#include "ecos/device/esp01s_at.h"
#include "ecos/driver/timer.h"

#include <assert.h>
#include <string.h>

static const ecos_esp01s_config_t config = ECOS_ESP01S_CONFIG_DEFAULT;
static ecos_esp01s_t module;
static const char *rx;
static unsigned char tx[256];
static size_t sent, max_write;
static int init_status, read_error, write_error, timer_error;
static unsigned elapsed, continuous, reads;

static void prepare(const char *reply)
{
    rx = reply;
    memset(tx, 0, sizeof(tx));
    sent = 0;
    max_write = sizeof(tx);
    init_status = read_error = write_error = timer_error = 0;
    elapsed = continuous = reads = 0;
}

ecos_err_t ecos_uart_init(ecos_uart_port_t port, const ecos_uart_config_t *uart)
{
    assert(port == ECOS_UART_PORT_1 && uart->baud_rate == 115200);
    return init_status;
}

int ecos_uart_write(ecos_uart_port_t port, const void *data, size_t size)
{
    assert(port == ECOS_UART_PORT_1 && size != 0);
    if (write_error)
        return write_error;
    if (size > max_write)
        size = max_write;
    assert(sent + size < sizeof(tx));
    memcpy(tx + sent, data, size);
    sent += size;
    return (int)size;
}

int ecos_uart_try_read(ecos_uart_port_t port, uint8_t *byte)
{
    assert(port == ECOS_UART_PORT_1);
    ++reads;
    assert(reads < 30000); /* Catch runaway polling even with a broken timeout. */
    if (read_error)
        return read_error;
    if (continuous) {
        *byte = 'x';
        return 1;
    }
    if (!*rx)
        return 0;
    *byte = (uint8_t)*rx++;
    return 1;
}

ecos_err_t ecos_timer_delay_ms(ecos_timer_id_t timer, uint32_t duration)
{
    assert(timer == ECOS_TIMER_DEFAULT);
    elapsed += duration;
    return timer_error;
}

static void handshake(void)
{
    prepare("");
    module.initialized = 1;
    init_status = ECOS_ERR_BUSY;
    assert(ecos_esp01s_init(&module, &config) == ECOS_ERR_BUSY);
    assert(!module.initialized && !sent);
    prepare("ERROR\r\n");
    assert(ecos_esp01s_init(&module, &config) == ECOS_ERR_IO);
    assert(!module.initialized && !*rx);
    prepare("OK\r\nERROR\r\n");
    assert(ecos_esp01s_init(&module, &config) == ECOS_ERR_IO);
    assert(!module.initialized && !*rx);
    assert(ecos_esp01s_send(&module, "x", 1) == ECOS_ERR_NOT_INITIALIZED);
    prepare("AT\r\r\n\r\nOK\r\nATE0\r\r\nOK\r\n");
    max_write = 1;
    assert(ecos_esp01s_init(&module, &config) == ECOS_OK);
    assert(module.initialized && !*rx);
    assert(strcmp((const char *)tx, "AT\r\nATE0\r\n") == 0);
}

static void version_query(void)
{
    char version[80];
    char tiny[] = "xxxx";
    char reply[400];

    prepare("\r\nAT+GMR\r\r\n\r\nAT version:1.7\r\nSDK version:3\r\nOK\r\n");
    assert(ecos_esp01s_get_version(&module, version, sizeof(version)) == ECOS_OK);
    assert(strcmp(version, "AT version:1.7") == 0 && !*rx);
    assert(strcmp((const char *)tx, "AT+GMR\r\n") == 0);
    memset(reply, 'a', 350);
    strcpy(reply + 350, "\r\nOK\r\n");
    prepare(reply);
    assert(ecos_esp01s_get_version(&module, tiny, 3) == ECOS_OK);
    assert(memcmp(tiny, "aa\0x", 4) == 0 && !*rx && !elapsed);
    prepare("v1\nOK\n");
    assert(ecos_esp01s_get_version(&module, tiny, 1) == ECOS_OK);
    assert(!tiny[0] && tiny[1] == 'a' && !*rx);
    prepare("OK\r\n");
    assert(ecos_esp01s_get_version(&module, version, 0) == ECOS_ERR_INVALID_ARGUMENT);
    assert(!sent);
    assert(ecos_esp01s_get_version(&module, version, sizeof(version)) == ECOS_ERR_IO);
    assert(!version[0]);
    prepare("partial\r\nERROR\r\n");
    assert(ecos_esp01s_get_version(&module, version, sizeof(version)) == ECOS_ERR_IO);
    assert(!version[0] && !*rx);
}

static void status_and_timeouts(void)
{
    prepare("NOT OKAY\r\nERROR\r\n");
    assert(ecos_esp01s_set_mode(&module, ECOS_ESP01S_MODE_STA) == ECOS_ERR_IO);
    assert(!*rx);
    prepare("ERROR count: 0\r\nOK\r\n");
    assert(ecos_esp01s_set_connection_mode(&module, ECOS_ESP01S_CONNECTION_SINGLE) == ECOS_OK);
    assert(!*rx);
    prepare("");
    assert(ecos_esp01s_set_mode(&module, ECOS_ESP01S_MODE_STA) == ECOS_ERR_TIMEOUT);
    assert(elapsed == 2000);
    prepare("");
    continuous = 1;
    assert(ecos_esp01s_set_mode(&module, ECOS_ESP01S_MODE_STA) == ECOS_ERR_TIMEOUT);
    assert(reads == 4096 && !elapsed);
    prepare("");
    timer_error = ECOS_ERR_BUSY;
    assert(ecos_esp01s_set_mode(&module, ECOS_ESP01S_MODE_STA) == ECOS_ERR_BUSY);
    prepare("");
    read_error = ECOS_ERR_IO;
    assert(ecos_esp01s_set_mode(&module, ECOS_ESP01S_MODE_STA) == ECOS_ERR_IO);
}

static void commands(void)
{
    char large[160];
    memset(large, 'x', sizeof(large) - 1);
    large[sizeof(large) - 1] = '\0';
    prepare("");
    assert(ecos_esp01s_wifi_join(&module, large, "") == ECOS_ERR_INVALID_ARGUMENT);
    assert(ecos_esp01s_wifi_join(&module, "net", "x\r\nAT") == ECOS_ERR_INVALID_ARGUMENT);
    assert(ecos_esp01s_tcp_connect(&module, "host\n", "80") == ECOS_ERR_INVALID_ARGUMENT);
    assert(ecos_esp01s_tcp_connect(&module, "host", "80,1") == ECOS_ERR_INVALID_ARGUMENT);
    assert(!sent);
    prepare("+CWJAP:2\r\nFAIL\r\n");
    assert(ecos_esp01s_wifi_join(&module, "a,b", "x\"y\\z") == ECOS_ERR_IO);
    assert(strcmp((const char *)tx, "AT+CWJAP=\"a\\,b\",\"x\\\"y\\\\z\"\r\n") == 0);
    prepare("CONNECT\r\nOK\r\n");
    assert(ecos_esp01s_tcp_connect(&module, "example.org", "8080") == ECOS_OK);
    assert(strcmp((const char *)tx, "AT+CIPSTART=\"TCP\",\"example.org\",8080\r\n") == 0);
}

static void passthrough(void)
{
    const uint8_t payload[] = {0, 1, 2, 0xFF, 0};
    prepare("OK\r\nnot>prompt\r\nERROR\r\n");
    assert(ecos_esp01s_enter_passthrough(&module) == ECOS_ERR_IO);
    prepare("OK\r\nOK\r\n\r\n>");
    assert(ecos_esp01s_enter_passthrough(&module) == ECOS_OK && !*rx);
    assert(strcmp((const char *)tx, "AT+CIPMODE=1\r\nAT+CIPSEND\r\n") == 0);
    prepare("");
    max_write = 2;
    assert(ecos_esp01s_send(&module, payload, sizeof(payload)) == ECOS_OK);
    assert(sent == sizeof(payload) && memcmp(tx, payload, sizeof(payload)) == 0);
    max_write = 0;
    assert(ecos_esp01s_send(&module, payload, 1) == ECOS_ERR_IO);
    write_error = ECOS_ERR_BUSY;
    assert(ecos_esp01s_send(&module, payload, 1) == ECOS_ERR_BUSY);
    assert(ecos_esp01s_send(&module, NULL, 0) == ECOS_OK);
    assert(ecos_esp01s_deinit(&module) == ECOS_OK && !module.initialized);
}

int main(void)
{
    handshake();
    version_query();
    status_and_timeouts();
    commands();
    passthrough();
    return 0;
}
