#include "ecos/bsp/console.h"
#include "ecos/runtime.h"
#include "ecos/station.h"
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

int main(void)
{
    static const ecos_test_case_t cases[] = {
        ECOS_TEST_CASE(runtime_state), ECOS_TEST_CASE(error_names), ECOS_TEST_CASE(overlap_copy)
    };
    ECOS_RETURN_ON_ERROR(bsp_console_init());
    return ecos_station_run("station-smoke", ECOS_STATION_BUILD_ID, cases, sizeof(cases) / sizeof(cases[0]));
}
