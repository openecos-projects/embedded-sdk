#include "ecos/device/esp01s_at.h"

#include "ecos/driver/timer.h"

#include <stddef.h>

#define ESP01S_TRY(expression)                   \
    do {                                         \
        ecos_err_t esp01s_result = (expression); \
        if (esp01s_result != ECOS_OK)            \
            return esp01s_result;                \
    } while (0)

#define ESP01S_MAX_POLLS_PER_MS 128u
#define ESP01S_COMMAND_SIZE 160u
#define ESP01S_SHORT_TIMEOUT_MS 2000u
#define ESP01S_JOIN_TIMEOUT_MS 20000u
#define ESP01S_POLL_INTERVAL_MS 1u

typedef enum {
    ESP01S_EXPECT_OK = 0,
    ESP01S_EXPECT_PROMPT
} ecos_esp01s_expect_t;

/* The runtime links against no libc, so strings are handled by hand. */
static size_t esp01s_length(const char *text)
{
    size_t length = 0u;

    while (text[length] != '\0')
        ++length;
    return length;
}

static int esp01s_line_is(const char *prefix, size_t length, const char *token)
{
    if (length != esp01s_length(token))
        return 0;
    for (size_t index = 0u; index < length; ++index) {
        if (prefix[index] != token[index])
            return 0;
    }
    return 1;
}

static ecos_err_t esp01s_write(ecos_esp01s_t *module, const void *data, size_t size)
{
    int result = ecos_uart_write(module->config.uart, data, size);

    if (result < 0)
        return (ecos_err_t)result;
    return (size_t)result == size ? ECOS_OK : ECOS_ERR_IO;
}

static ecos_err_t esp01s_write_string(ecos_esp01s_t *module, const char *text)
{
    return esp01s_write(module, text, esp01s_length(text));
}

/* Keep only a short prefix for status lines. Optional version output may
 * truncate independently without interfering with end-of-response parsing. */
static ecos_err_t esp01s_await(ecos_esp01s_t *module,
                               ecos_esp01s_expect_t expect,
                               uint32_t timeout_ms,
                               char *version,
                               size_t version_size)
{
    char prefix[sizeof("AT+GMR") - 1u];
    size_t length = 0u;
    uint32_t idle_ms = 0u;
    /* Delay only on idle polls. Also bound a continuously readable UART,
     * since not all targets expose a free-running clock. */
    uint32_t polls_left = timeout_ms * ESP01S_MAX_POLLS_PER_MS;

    while (polls_left-- != 0u) {
        uint8_t byte;
        int result = ecos_uart_try_read(module->config.uart, &byte);

        if (result < 0)
            return (ecos_err_t)result;
        if (result == 0) {
            if (idle_ms >= timeout_ms)
                return ECOS_ERR_TIMEOUT;
            ESP01S_TRY(ecos_timer_delay_ms(ECOS_TIMER_DEFAULT,
                                           ESP01S_POLL_INTERVAL_MS));
            idle_ms += ESP01S_POLL_INTERVAL_MS;
            continue;
        }
        if (expect == ESP01S_EXPECT_PROMPT && length == 0u && byte == '>')
            return ECOS_OK;
        if (byte != '\r' && byte != '\n') {
            if (length < sizeof(prefix))
                prefix[length] = (char)byte;
            if (version != NULL && length < version_size - 1u)
                version[length] = (char)byte;
            ++length;
            continue;
        }
        if (length == 0u)
            continue;
        if (length <= sizeof(prefix)) {
            if (esp01s_line_is(prefix, length, "ERROR") ||
                esp01s_line_is(prefix, length, "FAIL"))
                return ECOS_ERR_IO;
            if (expect == ESP01S_EXPECT_OK && esp01s_line_is(prefix, length, "OK"))
                return version == NULL ? ECOS_OK : ECOS_ERR_IO;
            if (version != NULL && esp01s_line_is(prefix, length, "AT+GMR")) {
                length = 0u;
                continue;
            }
        }
        if (version != NULL) {
            version[length < version_size ? length : version_size - 1u] = '\0';
            version = NULL;
        }
        length = 0u;
    }
    return ECOS_ERR_TIMEOUT;
}

/* Sends one AT command line (terminated with CRLF) and waits for OK. */
static ecos_err_t esp01s_command(ecos_esp01s_t *module,
                                 const char *command,
                                 uint32_t timeout_ms,
                                 char *response,
                                 size_t response_size)
{
    ESP01S_TRY(esp01s_write_string(module, command));
    ESP01S_TRY(esp01s_write_string(module, "\r\n"));
    return esp01s_await(module, ESP01S_EXPECT_OK, timeout_ms,
                        response, response_size);
}

static ecos_err_t esp01s_check_ready(const ecos_esp01s_t *module)
{
    if (module == NULL)
        return ECOS_ERR_INVALID_ARGUMENT;
    if (module->initialized == 0u)
        return ECOS_ERR_NOT_INITIALIZED;
    return ECOS_OK;
}

ecos_err_t ecos_esp01s_init(ecos_esp01s_t *module,
                            const ecos_esp01s_config_t *config)
{
    ecos_uart_config_t uart_config = ECOS_UART_CONFIG_DEFAULT;

    if (module == NULL || config == NULL)
        return ECOS_ERR_INVALID_ARGUMENT;

    module->config = *config;
    module->initialized = 0u;

    uart_config.baud_rate = config->baud_rate;
    ESP01S_TRY(ecos_uart_init(config->uart, &uart_config));

    ESP01S_TRY(esp01s_command(module, "AT", ESP01S_SHORT_TIMEOUT_MS,
                              NULL, 0u));
    ESP01S_TRY(esp01s_command(module, "ATE0", ESP01S_SHORT_TIMEOUT_MS,
                              NULL, 0u));
    module->initialized = 1u;
    return ECOS_OK;
}

ecos_err_t ecos_esp01s_deinit(ecos_esp01s_t *module)
{
    if (module == NULL || module->initialized == 0u)
        return ECOS_ERR_INVALID_ARGUMENT;

    module->initialized = 0u;
    return ECOS_OK;
}

ecos_err_t ecos_esp01s_get_version(ecos_esp01s_t *module,
                                   char *version,
                                   size_t size)
{
    ecos_err_t result;

    ESP01S_TRY(esp01s_check_ready(module));
    if (version == NULL || size == 0u)
        return ECOS_ERR_INVALID_ARGUMENT;

    result = esp01s_command(module, "AT+GMR", ESP01S_SHORT_TIMEOUT_MS,
                            version, size);
    if (result != ECOS_OK)
        version[0] = '\0';
    return result;
}

ecos_err_t ecos_esp01s_set_mode(ecos_esp01s_t *module,
                                ecos_esp01s_mode_t mode)
{
    char command[] = "AT+CWMODE=0";

    ESP01S_TRY(esp01s_check_ready(module));
    if (mode < ECOS_ESP01S_MODE_STA || mode > ECOS_ESP01S_MODE_AP_STA)
        return ECOS_ERR_INVALID_ARGUMENT;

    command[sizeof(command) - 2u] = (char)('0' + (int)mode);
    return esp01s_command(module, command, ESP01S_SHORT_TIMEOUT_MS,
                          NULL, 0u);
}

ecos_err_t ecos_esp01s_set_connection_mode(
    ecos_esp01s_t *module, ecos_esp01s_connection_mode_t mode)
{
    char command[] = "AT+CIPMUX=0";

    ESP01S_TRY(esp01s_check_ready(module));
    if (mode != ECOS_ESP01S_CONNECTION_SINGLE &&
        mode != ECOS_ESP01S_CONNECTION_MULTI)
        return ECOS_ERR_INVALID_ARGUMENT;

    command[sizeof(command) - 2u] = (char)('0' + (int)mode);
    return esp01s_command(module, command, ESP01S_SHORT_TIMEOUT_MS,
                          NULL, 0u);
}

ecos_err_t ecos_esp01s_wifi_join(ecos_esp01s_t *module,
                                 const char *ssid,
                                 const char *password)
{
    char command[ESP01S_COMMAND_SIZE];
    char *cursor = command;
    char *end = command + sizeof(command) - 1u;

    ESP01S_TRY(esp01s_check_ready(module));
    if (ssid == NULL || password == NULL)
        return ECOS_ERR_INVALID_ARGUMENT;

    /* AT+CWJAP="<ssid>","<password>" */
    const char *segments[] = { "AT+CWJAP=\"", ssid, "\",\"", password, "\"" };
    for (size_t segment = 0u; segment < 5u; ++segment) {
        const char *text = segments[segment];

        while (*text != '\0') {
            if (cursor >= end)
                return ECOS_ERR_INVALID_ARGUMENT;
            *cursor++ = *text++;
        }
    }
    *cursor = '\0';

    return esp01s_command(module, command, ESP01S_JOIN_TIMEOUT_MS,
                          NULL, 0u);
}

ecos_err_t ecos_esp01s_tcp_connect(ecos_esp01s_t *module,
                                   const char *host,
                                   const char *port)
{
    char command[ESP01S_COMMAND_SIZE];
    char *cursor = command;
    char *end = command + sizeof(command) - 1u;

    ESP01S_TRY(esp01s_check_ready(module));
    if (host == NULL || port == NULL)
        return ECOS_ERR_INVALID_ARGUMENT;

    /* AT+CIPSTART="TCP","<host>",<port> */
    const char *segments[] = { "AT+CIPSTART=\"TCP\",\"", host, "\",", port };
    for (size_t segment = 0u; segment < 4u; ++segment) {
        const char *text = segments[segment];

        while (*text != '\0') {
            if (cursor >= end)
                return ECOS_ERR_INVALID_ARGUMENT;
            *cursor++ = *text++;
        }
    }
    *cursor = '\0';

    return esp01s_command(module, command, ESP01S_JOIN_TIMEOUT_MS,
                          NULL, 0u);
}

ecos_err_t ecos_esp01s_enter_passthrough(ecos_esp01s_t *module)
{
    ESP01S_TRY(esp01s_check_ready(module));
    ESP01S_TRY(esp01s_command(module, "AT+CIPMODE=1",
                              ESP01S_SHORT_TIMEOUT_MS,
                              NULL, 0u));
    ESP01S_TRY(esp01s_write_string(module, "AT+CIPSEND\r\n"));
    return esp01s_await(module, ESP01S_EXPECT_PROMPT,
                        ESP01S_SHORT_TIMEOUT_MS,
                        NULL, 0u);
}

ecos_err_t ecos_esp01s_send(ecos_esp01s_t *module,
                            const void *data,
                            size_t size)
{
    ESP01S_TRY(esp01s_check_ready(module));
    if (data == NULL && size != 0u)
        return ECOS_ERR_INVALID_ARGUMENT;

    return esp01s_write(module, data, size);
}
