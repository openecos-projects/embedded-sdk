#include "ecos/validation.h"
#include <stdio.h>

static void report(const ecos_test_result_t *result, void *user)
{
    static const char *const labels[] = { "PASS", "FAIL", "SKIP" };
    (void)user;
    printf("ECOS_TEST CASE %s %s\n", result->name, labels[result->status]);
    if (result->file)
        printf("%s:%u %s cleanup_failed=%d\n", result->file, result->line,
               result->detail ? result->detail : "", result->teardown_failed);
}

int ecos_validation_run(ecos_test_case_t test, ecos_test_fn_t cleanup)
{
    const ecos_test_suite_t suite = { .cases = &test, .count = 1, .teardown = cleanup };
    ecos_test_summary_t summary;
    int status = ecos_test_run(&suite, NULL, report, NULL, &summary);
    if (status >= 0)
        printf("ECOS_TEST END passed=%u failed=%u skipped=%u result=%d\n",
               (unsigned)summary.passed, (unsigned)summary.failed, (unsigned)summary.skipped, status);
    return status;
}
