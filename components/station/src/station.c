#include "ecos/station.h"
#include "ecos/bsp_resources.h"
#include "ecos/driver/uart.h"
#include "ecos/validation.h"
#include <stdio.h>
#include <string.h>

#define PREFIX "ECOS_STATION START "
#define ID_LEN 16

typedef struct {
    char id[ID_LEN + 1];
    unsigned seq;
    int failed;
} session_t;

static int handshake(session_t *session, const char *name, const char *build_id, unsigned count)
{
    char params[96];
    int size = snprintf(params, sizeof(params), " %s %u\n", name, count);
    if (size < 0 || (unsigned)size >= sizeof(params))
        return ECOS_ERR_INVALID_ARGUMENT;
    ecos_validation_wait_t wait;
    ECOS_RETURN_ON_ERROR(ecos_validation_wait_start(&wait, 10000u));
    if (printf("ECOS_STATION READY 1 %s%s", build_id, params) < 0)
        return ECOS_ERR_IO;
    unsigned offset = sizeof(PREFIX) - 1;
    for (unsigned i = 0; i < offset + ID_LEN + (unsigned)size; ++i) {
        uint8_t c;
        int result;
        do {
            ECOS_RETURN_ON_ERROR(ecos_validation_wait_poll(&wait));
            result = ecos_uart_try_read(ECOS_BOARD_CONSOLE_UART, &c);
        } while (result == 0);
        if (result != 1)
            return ECOS_ERR_IO;
        if (i >= offset && i < offset + ID_LEN) {
            if (!((c >= '0' && c <= '9') || (c >= 'a' && c <= 'f')))
                return ECOS_ERR_INVALID_ARGUMENT;
            session->id[i - offset] = (char)c;
        } else if (c != (uint8_t)(i < offset ? PREFIX[i] : params[i - offset - ID_LEN])) {
            return ECOS_ERR_INVALID_ARGUMENT;
        }
    }
    ECOS_RETURN_ON_ERROR(ecos_validation_wait_finish(&wait));
    return printf("ECOS_STATION ACK %s%s", session->id, params) < 0 ? ECOS_ERR_IO : ECOS_OK;
}

static void report(const ecos_test_result_t *result, void *user)
{
    static const char *const labels[] = { "PASS", "FAIL", "SKIP" };
    session_t *s = user;
    if (printf("ECOS_STATION DATA %s %u %s %s\n", s->id, ++s->seq, result->name,
               labels[result->status]) < 0)
        s->failed = 1;
}

int ecos_station_run(const char *name, const char *build_id, const ecos_test_case_t *cases, unsigned count)
{
    if (!name || !*name || !build_id || strlen(build_id) != 64 || !cases || !count)
        return ECOS_ERR_INVALID_ARGUMENT;
    session_t session = {0};
    const ecos_test_suite_t suite = { .cases = cases, .count = count };
    ecos_test_summary_t counts;
    ECOS_RETURN_ON_ERROR(handshake(&session, name, build_id, count));
    int status = ecos_test_run(&suite, NULL, report, &session, &counts);
    if (status < 0)
        return status;
    if (session.failed || printf("ECOS_STATION END %s passed=%u failed=%u skipped=%u result=%d\n",
                                 session.id, (unsigned)counts.passed, (unsigned)counts.failed,
                                 (unsigned)counts.skipped, status) < 0)
        return ECOS_ERR_IO;
    return status;
}
