#ifndef ECOS_TEST_H
#define ECOS_TEST_H

#include <stddef.h>
#include <string.h>

#ifdef __cplusplus
extern "C" {
#endif

typedef enum {
    ECOS_TEST_PASS,
    ECOS_TEST_FAIL,
    ECOS_TEST_SKIPPED
} ecos_test_status_t;

typedef enum {
    ECOS_TEST_SETUP,
    ECOS_TEST_BODY,
    ECOS_TEST_TEARDOWN
} ecos_test_phase_t;

typedef struct {
    const char *name;
    ecos_test_status_t status;
    ecos_test_phase_t phase;
    const char *file;
    unsigned line;
    const char *detail;
    int teardown_failed;
} ecos_test_result_t;

typedef struct ecos_test_context ecos_test_context_t;
typedef void (*ecos_test_fn_t)(ecos_test_context_t *ctx);

typedef struct {
    const char *name;
    ecos_test_fn_t run;
} ecos_test_case_t;

typedef struct {
    const ecos_test_case_t *cases;
    size_t count;
    ecos_test_fn_t setup;
    ecos_test_fn_t teardown;
} ecos_test_suite_t;

typedef struct {
    size_t passed;
    size_t failed;
    size_t skipped;
} ecos_test_summary_t;

/* The result is borrowed for this call only. */
typedef void (*ecos_test_report_t)(const ecos_test_result_t *result, void *user);

/* 0: no failures, 1: at least one failure, -1: invalid suite or summary.
 * All entries are validated before any fixture or test runs. */
int ecos_test_run(const ecos_test_suite_t *suite, void *fixture,
                  ecos_test_report_t report, void *user, ecos_test_summary_t *summary);
void *ecos_test_fixture(ecos_test_context_t *ctx);

/* Assertion implementation. Only FAIL and SKIPPED are accepted. Other values
 * fail the case. Detail must remain valid through reporting. */
void ecos_test_record(ecos_test_context_t *ctx, ecos_test_status_t status,
                      const char *file, unsigned line, const char *detail);

#define ECOS_TEST_CASE(fn) { #fn, (fn) }

#if defined(__FILE_NAME__)
#define ECOS_TEST_FILE __FILE_NAME__
#else
#define ECOS_TEST_FILE __FILE__
#endif

/* Assertions return from the current void function. Each operand is evaluated once. */
#define ECOS_TEST_FAIL_NOW(ctx, detail) do { \
    ecos_test_record((ctx), ECOS_TEST_FAIL, ECOS_TEST_FILE, __LINE__, (detail)); \
    return; \
} while (0)
#define ECOS_TEST_SKIP(ctx, reason) do { \
    ecos_test_record((ctx), ECOS_TEST_SKIPPED, ECOS_TEST_FILE, __LINE__, (reason)); \
    return; \
} while (0)
#define ECOS_TEST_ASSERT(ctx, expr) do { \
    if (!(expr)) ECOS_TEST_FAIL_NOW((ctx), #expr); \
} while (0)
#define ECOS_TEST_ASSERT_EQ(ctx, expected, actual) \
    ECOS_TEST_ASSERT((ctx), (expected) == (actual))
#define ECOS_TEST_ASSERT_NULL(ctx, ptr) ECOS_TEST_ASSERT((ctx), (ptr) == NULL)
#define ECOS_TEST_ASSERT_NOT_NULL(ctx, ptr) ECOS_TEST_ASSERT((ctx), (ptr) != NULL)

static inline int ecos_test_strings_equal(const char *a, const char *b)
{
    return a && b && strcmp(a, b) == 0;
}

static inline int ecos_test_bytes_equal(const void *a, const void *b, size_t size)
{
    return size == 0 || (a && b && memcmp(a, b, size) == 0);
}

#define ECOS_TEST_ASSERT_STR_EQ(ctx, expected, actual) \
    ECOS_TEST_ASSERT((ctx), ecos_test_strings_equal((expected), (actual)))
#define ECOS_TEST_ASSERT_MEM_EQ(ctx, expected, actual, size) \
    ECOS_TEST_ASSERT((ctx), ecos_test_bytes_equal((expected), (actual), (size)))

#ifdef __cplusplus
}
#endif
#endif
