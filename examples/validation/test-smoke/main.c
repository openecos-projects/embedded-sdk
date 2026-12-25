#ifndef ECOS_TEST_HOST
#include "ecos/bsp/console.h"
#endif
#include "ecos/error.h"
#include "ecos/test.h"
#include <stdio.h>

static void runtime_errors(ecos_test_context_t *ctx)
{
    ECOS_TEST_ASSERT(ctx, ecos_result_succeeded(0));
    ECOS_TEST_ASSERT(ctx, ecos_result_failed(ECOS_ERR_TIMEOUT));
    ECOS_TEST_ASSERT_STR_EQ(ctx, "ECOS_ERR_TIMEOUT", ecos_err_name(ECOS_ERR_TIMEOUT));
}

static void overlapping_copy(ecos_test_context_t *ctx)
{
    char data[] = "abcd";
    ECOS_TEST_ASSERT_EQ(ctx, data + 1, memmove(data + 1, data, 3));
    ECOS_TEST_ASSERT_MEM_EQ(ctx, "aabc", data, sizeof(data));
}

static void report(const ecos_test_result_t *result, void *user)
{
    static const char *const labels[] = { "PASS", "FAIL", "SKIP" };
    (void)user;
    printf("ECOS_TEST CASE %s %s\n", result->name, labels[result->status]);
    if (result->file)
        printf("%s:%u %s\n", result->file, result->line, result->detail ? result->detail : "");
}

int main(void)
{
    static const ecos_test_case_t cases[] = {
        ECOS_TEST_CASE(runtime_errors),
        ECOS_TEST_CASE(overlapping_copy)
    };
    static const ecos_test_suite_t suite = {
        .cases = cases, .count = sizeof(cases) / sizeof(cases[0])
    };
    ecos_test_summary_t summary;
#ifndef ECOS_TEST_HOST
    if (bsp_console_init() != ECOS_OK)
        return 1;
#endif
    int result = ecos_test_run(&suite, NULL, report, NULL, &summary);
    printf("ECOS_TEST END passed=%u failed=%u skipped=%u result=%d\n",
           (unsigned)summary.passed, (unsigned)summary.failed, (unsigned)summary.skipped, result);
    return result;
}
