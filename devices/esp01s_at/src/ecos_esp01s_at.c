#include "ecos/device/esp01s_at.h"

#include "ecos/driver/timer.h"

#include <stddef.h>
#include <string.h>

#define ESP01S_TRY(expression)                   \
    do {                                         \
        ecos_err_t esp01s_result = (expression); \
        if (esp01s_result != ECOS_OK)            \
            return esp01s_result;                \
    } while (0)

#define ESP01S_COMMAND_SIZE 160u
#define ESP01S_SHORT_TIMEOUT_MS 2000u
#define ESP01S_JOIN_TIMEOUT_MS 20000u
#define ESP01S_POLL_INTERVAL_MS 1u
/* Bound continuous input independently of the idle polling budget. */
#define ESP01S_MAX_RESPONSE_BYTES 4096u

static ecos_err_t esp01s_write_all(ecos_esp01s_t *module, const void *data, size_t size)
{
    const uint8_t *cursor = data;

    while (size != 0u) {
        int written = ecos_uart_write(module->config.uart, cursor, size);
        if (written < 0)
            return (ecos_err_t)written;
        if (written == 0 || (size_t)written > size)
            return ECOS_ERR_IO;
        cursor += written;
        size -= (size_t)written;
    }
    return ECOS_OK;
}

/* Only the short status lines and the GMR echo need to fit in token.
 * Stream the first payload line into the caller's buffer, but keep reading
 * through the final status even after that buffer fills. */
static ecos_err_t esp01s_await(ecos_esp01s_t *module, int expect_prompt,
                               uint32_t timeout_ms, char *version, size_t capacity)
{
    char token[sizeof("AT+GMR")];
    size_t length = 0u;
    size_t content = 0u;
    int have_version = 0;
    uint32_t received = 0u;

    while (received < ESP01S_MAX_RESPONSE_BYTES) {
        uint8_t byte;
        int result = ecos_uart_try_read(module->config.uart, &byte);
        if (result < 0)
            return (ecos_err_t)result;
        if (result == 0) {
            if (timeout_ms < ESP01S_POLL_INTERVAL_MS)
                return ECOS_ERR_TIMEOUT;
            ESP01S_TRY(ecos_timer_delay_ms(ECOS_TIMER_DEFAULT, ESP01S_POLL_INTERVAL_MS));
            timeout_ms -= ESP01S_POLL_INTERVAL_MS;
            continue;
        }
        ++received;
        if (expect_prompt && length == 0u && byte == '>')
            return ECOS_OK;
        if (byte != '\n') {
            if (length < sizeof(token))
                token[length] = (char)byte;
            if (!have_version && version != NULL && length < capacity - 1u)
                version[length] = (char)byte;
            ++length;
            /* Echoes may end in CR CR LF. Only strip trailing CR bytes. */
            if (byte != '\r')
                content = length;
            continue;
        }

        length = 0u;
        if (content == 0u)
            continue;
        if ((content == 5u && memcmp(token, "ERROR", 5u) == 0) ||
            (content == 4u && memcmp(token, "FAIL", 4u) == 0))
            return ECOS_ERR_IO;
        if (content == 2u && memcmp(token, "OK", 2u) == 0) {
            if (!expect_prompt)
                return version == NULL || have_version ? ECOS_OK : ECOS_ERR_IO;
        } else if (version != NULL && !have_version &&
                   !(content == 6u && memcmp(token, "AT+GMR", 6u) == 0)) {
            version[content < capacity ? content : capacity - 1u] = '\0';
            have_version = 1;
        }
        content = 0u;
    }
    return ECOS_ERR_TIMEOUT;
}

static ecos_err_t esp01s_command(ecos_esp01s_t *module, const char *command,
                                 uint32_t timeout_ms, char *version, size_t capacity)
{
    ESP01S_TRY(esp01s_write_all(module, command, strlen(command)));
    ESP01S_TRY(esp01s_write_all(module, "\r\n", 2u));
    return esp01s_await(module, 0, timeout_ms, version, capacity);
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
    ESP01S_TRY(esp01s_command(module, "AT", ESP01S_SHORT_TIMEOUT_MS, NULL, 0u));
    ESP01S_TRY(esp01s_command(module, "ATE0", ESP01S_SHORT_TIMEOUT_MS, NULL, 0u));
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
    result = esp01s_command(module, "AT+GMR", ESP01S_SHORT_TIMEOUT_MS, version, size);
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
    return esp01s_command(module, command, ESP01S_SHORT_TIMEOUT_MS, NULL, 0u);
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
    return esp01s_command(module, command, ESP01S_SHORT_TIMEOUT_MS, NULL, 0u);
}

/* Append a literal or an ESP-AT quoted argument, reserving space for NUL. */
static ecos_err_t esp01s_append(char **cursor, const char *end, const char *text, int escape)
{
    while (*text != '\0') {
        char c = *text++;
        if (c == '\r' || c == '\n')
            return ECOS_ERR_INVALID_ARGUMENT;
        if (escape && (c == '"' || c == '\\' || c == ',')) {
            if (*cursor == end)
                return ECOS_ERR_INVALID_ARGUMENT;
            *(*cursor)++ = '\\';
        }
        if (*cursor == end)
            return ECOS_ERR_INVALID_ARGUMENT;
        *(*cursor)++ = c;
    }
    **cursor = '\0';
    return ECOS_OK;
}

ecos_err_t ecos_esp01s_wifi_join(ecos_esp01s_t *module,
                                 const char *ssid,
                                 const char *password)
{
    char command[ESP01S_COMMAND_SIZE];
    char *cursor = command;
    const char *end = command + sizeof(command) - 1u;

    ESP01S_TRY(esp01s_check_ready(module));
    if (ssid == NULL || password == NULL)
        return ECOS_ERR_INVALID_ARGUMENT;
    ESP01S_TRY(esp01s_append(&cursor, end, "AT+CWJAP=\"", 0));
    ESP01S_TRY(esp01s_append(&cursor, end, ssid, 1));
    ESP01S_TRY(esp01s_append(&cursor, end, "\",\"", 0));
    ESP01S_TRY(esp01s_append(&cursor, end, password, 1));
    ESP01S_TRY(esp01s_append(&cursor, end, "\"", 0));
    return esp01s_command(module, command, ESP01S_JOIN_TIMEOUT_MS, NULL, 0u);
}

ecos_err_t ecos_esp01s_tcp_connect(ecos_esp01s_t *module,
                                   const char *host,
                                   const char *port)
{
    char command[ESP01S_COMMAND_SIZE];
    char *cursor = command;
    const char *end = command + sizeof(command) - 1u;

    ESP01S_TRY(esp01s_check_ready(module));
    if (host == NULL || port == NULL || *port == '\0')
        return ECOS_ERR_INVALID_ARGUMENT;
    for (const char *digit = port; *digit != '\0'; ++digit) {
        if (*digit < '0' || *digit > '9')
            return ECOS_ERR_INVALID_ARGUMENT;
    }
    ESP01S_TRY(esp01s_append(&cursor, end, "AT+CIPSTART=\"TCP\",\"", 0));
    ESP01S_TRY(esp01s_append(&cursor, end, host, 1));
    ESP01S_TRY(esp01s_append(&cursor, end, "\",", 0));
    ESP01S_TRY(esp01s_append(&cursor, end, port, 0));
    return esp01s_command(module, command, ESP01S_JOIN_TIMEOUT_MS, NULL, 0u);
}

ecos_err_t ecos_esp01s_enter_passthrough(ecos_esp01s_t *module)
{
    static const char send[] = "AT+CIPSEND\r\n";

    ESP01S_TRY(esp01s_check_ready(module));
    ESP01S_TRY(esp01s_command(module, "AT+CIPMODE=1", ESP01S_SHORT_TIMEOUT_MS, NULL, 0u));
    ESP01S_TRY(esp01s_write_all(module, send, sizeof(send) - 1u));
    return esp01s_await(module, 1, ESP01S_SHORT_TIMEOUT_MS, NULL, 0u);
}

ecos_err_t ecos_esp01s_send(ecos_esp01s_t *module,
                            const void *data,
                            size_t size)
{
    ESP01S_TRY(esp01s_check_ready(module));
    if (data == NULL && size != 0u)
        return ECOS_ERR_INVALID_ARGUMENT;
    return esp01s_write_all(module, data, size);
}
