#include "ecos/validation.h"
#include <stdio.h>

ecos_err_t ecos_validation_wait_start(ecos_validation_wait_t *wait, uint32_t ms)
{
    if (!wait)
        return ECOS_ERR_INVALID_ARGUMENT;
    wait->remaining = ECOS_VALIDATION_POLLS;
#ifdef ECOS_HAS_MONOTONIC_TIME
    return ecos_timeout_start_ms(&wait->timeout, ms);
#else
    (void)ms;
    return ECOS_OK;
#endif
}

ecos_err_t ecos_validation_wait_finish(const ecos_validation_wait_t *wait)
{
    if (!wait)
        return ECOS_ERR_INVALID_ARGUMENT;
#ifdef ECOS_HAS_MONOTONIC_TIME
    return ecos_timeout_check(&wait->timeout);
#else
    return ECOS_OK;
#endif
}

ecos_err_t ecos_validation_wait_poll(ecos_validation_wait_t *wait)
{
    if (!wait)
        return ECOS_ERR_INVALID_ARGUMENT;
    if (!wait->remaining)
        return ECOS_ERR_TIMEOUT;
    /* Amortize MMIO reads. Check once more when the event actually arrives. */
    return (--wait->remaining & 63u) ? ECOS_OK : ecos_validation_wait_finish(wait);
}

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
#ifdef ECOS_HAS_MONOTONIC_TIME
    printf("wait clock=monotonic+poll\n");
#else
    printf("wait clock=poll-only\n");
#endif
    int status = ecos_test_run(&suite, NULL, report, NULL, &summary);
    if (status >= 0)
        printf("ECOS_TEST END passed=%u failed=%u skipped=%u result=%d\n",
               (unsigned)summary.passed, (unsigned)summary.failed, (unsigned)summary.skipped, status);
    return status;
}
