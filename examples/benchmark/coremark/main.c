#include "ecos/bsp/console.h"
#include "ecos/coremark.h"
#include "ecos/station.h"

_Static_assert(ECOS_COREMARK_ITERATIONS > 0 && ECOS_COREMARK_ITERATIONS <= INT32_MAX,
               "set a positive signed 32-bit iteration count");

static void performance(ecos_test_context_t *ctx)
{
    ECOS_TEST_ASSERT_EQ(ctx, ECOS_OK,
                        ecos_coremark_run(ECOS_COREMARK_PERFORMANCE, ECOS_COREMARK_ITERATIONS));
}

static void validation(ecos_test_context_t *ctx)
{
    ECOS_TEST_ASSERT_EQ(ctx, ECOS_OK,
                        ecos_coremark_run(ECOS_COREMARK_VALIDATION, ECOS_COREMARK_ITERATIONS));
}

int main(void)
{
    static const ecos_test_case_t cases[] = { ECOS_TEST_CASE(performance), ECOS_TEST_CASE(validation) };
    ECOS_RETURN_ON_ERROR(bsp_console_init());
    return ecos_station_run("coremark", ECOS_STATION_BUILD_ID, cases, sizeof(cases) / sizeof(cases[0]));
}
