#include "ecos/bsp/console.h"
#include "ecos/bsp_resources.h"
#include "ecos/driver/uart.h"
#include "ecos/runtime.h"
#include "ecos/validation.h"
#include <stdio.h>
#include <string.h>

static void runtime_state(ecos_test_context_t *ctx)
{
    ECOS_TEST_ASSERT_EQ(ctx, ECOS_RUNTIME_NO_EXIT, ecos_runtime_result.reason);
    ECOS_TEST_ASSERT_EQ(ctx, 0, ecos_runtime_result.code);
}

static void error_names(ecos_test_context_t *ctx)
{
    ECOS_TEST_ASSERT_STR_EQ(ctx, "ECOS_ERR_TIMEOUT", ecos_err_name(ECOS_ERR_TIMEOUT));
}

static void overlap_copy(ecos_test_context_t *ctx)
{
    char bytes[] = "ABCDE";
    memmove(bytes + 1, bytes, 4);
    ECOS_TEST_ASSERT_STR_EQ(ctx, "AABCD", bytes);
}

static const ecos_test_case_t cases[] = {
    ECOS_TEST_CASE(runtime_state), ECOS_TEST_CASE(error_names), ECOS_TEST_CASE(overlap_copy)
};

#define PREFIX "ECOS_STATION START "
#define PARAMS " station-smoke 3"
#define ID_LEN 16
static char run_id[ID_LEN + 1];

static int handshake(void)
{
    uint8_t line[sizeof(PREFIX) - 1 + ID_LEN + sizeof(PARAMS "\n") - 1];
    ecos_validation_wait_t wait;
    ECOS_RETURN_ON_ERROR(ecos_validation_wait_start(&wait, 10000u));
    printf("ECOS_STATION READY 1 " ECOS_STATION_BUILD_ID PARAMS "\n");
    for (unsigned i = 0; i < sizeof(line); ++i) {
        int result;
        do {
            ECOS_RETURN_ON_ERROR(ecos_validation_wait_poll(&wait));
            result = ecos_uart_try_read(ECOS_BOARD_CONSOLE_UART, line + i);
        } while (result == 0);
        if (result != 1)
            return ECOS_ERR_IO;
    }
    ECOS_RETURN_ON_ERROR(ecos_validation_wait_finish(&wait));
    const uint8_t *id = line + sizeof(PREFIX) - 1;
    if (memcmp(line, PREFIX, sizeof(PREFIX) - 1) ||
        memcmp(id + ID_LEN, PARAMS "\n", sizeof(PARAMS "\n") - 1))
        return ECOS_ERR_INVALID_ARGUMENT;
    for (unsigned i = 0; i < ID_LEN; ++i) {
        if (!((id[i] >= '0' && id[i] <= '9') || (id[i] >= 'a' && id[i] <= 'f')))
            return ECOS_ERR_INVALID_ARGUMENT;
        run_id[i] = (char)id[i];
    }
    printf("ECOS_STATION ACK %s" PARAMS "\n", run_id);
    return ECOS_OK;
}

static void report(const ecos_test_result_t *result, void *user)
{
    static const char *const labels[] = { "PASS", "FAIL", "SKIP" };
    unsigned *seq = user;
    printf("ECOS_STATION DATA %s %u %s %s\n", run_id, ++*seq, result->name, labels[result->status]);
}

int main(void)
{
    const ecos_test_suite_t suite = { .cases = cases, .count = sizeof(cases) / sizeof(cases[0]) };
    ecos_test_summary_t counts;
    unsigned seq = 0;
    ECOS_RETURN_ON_ERROR(bsp_console_init());
    ECOS_RETURN_ON_ERROR(handshake());
    int status = ecos_test_run(&suite, NULL, report, &seq, &counts);
    if (status >= 0)
        printf("ECOS_STATION END %s passed=%u failed=%u skipped=%u result=%d\n", run_id,
               (unsigned)counts.passed, (unsigned)counts.failed, (unsigned)counts.skipped, status);
    return status;
}
