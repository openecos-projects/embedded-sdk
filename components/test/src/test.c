#include "ecos/test.h"

struct ecos_test_context {
    void *fixture;
    ecos_test_phase_t phase;
    ecos_test_result_t result;
};

void *ecos_test_fixture(ecos_test_context_t *ctx)
{
    return ctx->fixture;
}

void ecos_test_record(ecos_test_context_t *ctx, ecos_test_status_t status,
                      const char *file, unsigned line, const char *detail)
{
    ecos_test_result_t *result = &ctx->result;
    /* Only FAIL and SKIPPED are legal assertion outcomes. */
    if (status != ECOS_TEST_SKIPPED)
        status = ECOS_TEST_FAIL;
    /* Cleanup cannot turn a completed test into a skip. Keep the first failure. */
    if (ctx->phase == ECOS_TEST_TEARDOWN) {
        status = ECOS_TEST_FAIL;
        result->teardown_failed = 1;
    }
    if (result->status == ECOS_TEST_FAIL ||
        (result->status == ECOS_TEST_SKIPPED && status == ECOS_TEST_SKIPPED))
        return;
    result->status = status;
    result->phase = ctx->phase;
    result->file = file;
    result->line = line;
    result->detail = detail;
}

int ecos_test_run(const ecos_test_suite_t *suite, void *fixture,
                  ecos_test_report_t report, void *user, ecos_test_summary_t *summary)
{
    if (!summary)
        return -1;
    *summary = (ecos_test_summary_t){0};
    if (!suite || !suite->cases || !suite->count)
        return -1;
    for (size_t i = 0; i < suite->count; ++i) {
        const ecos_test_case_t *entry = &suite->cases[i];
        if (!entry->run || !entry->name || !entry->name[0])
            return -1;
        for (size_t j = 0; j < i; ++j) {
            if (strcmp(suite->cases[j].name, entry->name) == 0)
                return -1;
        }
    }

    for (size_t i = 0; i < suite->count; ++i) {
        const ecos_test_case_t *entry = &suite->cases[i];
        ecos_test_context_t ctx = {
            .fixture = fixture,
            .phase = ECOS_TEST_SETUP,
            .result = { .name = entry->name, .status = ECOS_TEST_PASS, .phase = ECOS_TEST_BODY }
        };
        if (suite->setup)
            suite->setup(&ctx);
        if (ctx.result.status == ECOS_TEST_PASS) {
            ctx.phase = ECOS_TEST_BODY;
            entry->run(&ctx);
        }
        ctx.phase = ECOS_TEST_TEARDOWN;
        if (suite->teardown)
            suite->teardown(&ctx);

        switch (ctx.result.status) {
        case ECOS_TEST_PASS:    ++summary->passed; break;
        case ECOS_TEST_FAIL:    ++summary->failed; break;
        case ECOS_TEST_SKIPPED: ++summary->skipped; break;
        }
        if (report)
            report(&ctx.result, user);
    }
    return summary->failed ? 1 : 0;
}
