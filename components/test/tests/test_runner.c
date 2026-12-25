/* Run unchanged on the host and RV32E/I/IMC and RV64I. */
#include "ecos/test.h"
#include "ecos/heap.h"

#define CHECK(expr) do { if (!(expr)) return __LINE__; } while (0)

struct fixture {
    unsigned started, bodies, cleaned;
    int active;
};

struct log {
    unsigned count;
    ecos_test_result_t results[10];
};

static void collect(const ecos_test_result_t *result, void *user)
{
    struct log *log = user;
    if (log->count < 10)
        log->results[log->count] = *result;
    ++log->count;
}

static void setup(ecos_test_context_t *ctx)
{
    struct fixture *f = ecos_test_fixture(ctx);
    ECOS_TEST_ASSERT_EQ(ctx, 0, f->active);
    f->active = 1;
    if (++f->started == 2)
        ECOS_TEST_FAIL_NOW(ctx, "setup error");
    if (f->started == 3)
        ECOS_TEST_SKIP(ctx, "absent fixture");
}

static void teardown(ecos_test_context_t *ctx)
{
    struct fixture *f = ecos_test_fixture(ctx);
    ECOS_TEST_ASSERT(ctx, f->active);
    f->active = 0;
    ++f->cleaned;
    if (f->cleaned == 5 || f->cleaned == 6)
        ECOS_TEST_FAIL_NOW(ctx, "cleanup error");
    if (f->cleaned == 7)
        ECOS_TEST_SKIP(ctx, "invalid cleanup skip");
}

static void pass(ecos_test_context_t *ctx)
{
    struct fixture *f = ecos_test_fixture(ctx);
    ECOS_TEST_ASSERT_NOT_NULL(ctx, f);
    ++f->bodies;
    int once = 0;
    ECOS_TEST_ASSERT_EQ(ctx, 0, once++);
    ECOS_TEST_ASSERT_EQ(ctx, 1, once);
    ECOS_TEST_ASSERT_NULL(ctx, NULL);
    ECOS_TEST_ASSERT_STR_EQ(ctx, "ok", "ok");
    ECOS_TEST_ASSERT_MEM_EQ(ctx, NULL, NULL, 0);
    ECOS_TEST_ASSERT_MEM_EQ(ctx, "a\0b", "a\0b", 3);
}

static void skip(ecos_test_context_t *ctx)
{
    ECOS_TEST_SKIP(ctx, "optional");
}

static void fail(ecos_test_context_t *ctx)
{
    ECOS_TEST_ASSERT(ctx, 2 + 2 == 5);
    ++((struct fixture *)ecos_test_fixture(ctx))->bodies;
}

static void bad_string(ecos_test_context_t *ctx)
{
    ECOS_TEST_ASSERT_STR_EQ(ctx, NULL, "");
}

static void bad_memory(ecos_test_context_t *ctx)
{
    ECOS_TEST_ASSERT_MEM_EQ(ctx, "a\0b", "a\0c", 3);
}

static int lifecycle(void)
{
    static const ecos_test_case_t cases[] = {
        ECOS_TEST_CASE(pass), {"setup fails", pass}, {"setup skips", pass},
        ECOS_TEST_CASE(skip), ECOS_TEST_CASE(fail), {"skip then fail", skip},
        {"bad teardown", pass}, ECOS_TEST_CASE(bad_string), ECOS_TEST_CASE(bad_memory),
        {"after failure", pass}
    };
    const ecos_test_suite_t suite = {cases, 10, setup, teardown};
    struct fixture fixture = {0};
    struct log log = {0};
    ecos_test_summary_t summary;
    CHECK(ecos_test_run(&suite, &fixture, collect, &log, &summary) == 1);
    CHECK(fixture.started == 10 && fixture.cleaned == 10 && !fixture.active);
    CHECK(fixture.bodies == 3 && log.count == 10);
    CHECK(summary.passed == 2 && summary.skipped == 2 && summary.failed == 6);
    const ecos_test_result_t *r = log.results;
    for (unsigned i = 0; i < 10; ++i) {
        CHECK(strcmp(r[i].name, cases[i].name) == 0);
        if (r[i].status != ECOS_TEST_PASS)
            CHECK(r[i].line && r[i].file && r[i].detail);
    }
    CHECK(r[0].status == ECOS_TEST_PASS && !r[0].file);
    CHECK(r[1].phase == ECOS_TEST_SETUP && r[1].status == ECOS_TEST_FAIL);
    CHECK(r[2].phase == ECOS_TEST_SETUP && r[2].status == ECOS_TEST_SKIPPED);
    CHECK(r[3].phase == ECOS_TEST_BODY && r[3].status == ECOS_TEST_SKIPPED);
    CHECK(r[4].phase == ECOS_TEST_BODY && r[4].teardown_failed);
    CHECK(strcmp(r[4].detail, "2 + 2 == 5") == 0);
    CHECK(r[5].phase == ECOS_TEST_TEARDOWN && !strcmp(r[5].detail, "cleanup error"));
    CHECK(r[6].status == ECOS_TEST_FAIL && r[6].teardown_failed);
    CHECK(r[7].status == ECOS_TEST_FAIL && r[8].status == ECOS_TEST_FAIL);
    CHECK(r[9].status == ECOS_TEST_PASS && !r[9].teardown_failed);
    return 0;
}

static void invalid_status(ecos_test_context_t *ctx)
{
    ecos_test_record(ctx, (ecos_test_status_t)99, ECOS_TEST_FILE, __LINE__, "invalid");
}

static void heap_boundaries(ecos_test_context_t *ctx)
{
    _Alignas(max_align_t) static unsigned char storage[512];
    ECOS_TEST_ASSERT_EQ(ctx, ECOS_OK, ecos_heap_add_pool((uintptr_t)storage, sizeof(storage),
                                                        ECOS_HEAP_ZONE_INTERNAL));
    size_t before = ecos_heap_free_bytes(ECOS_HEAP_ZONE_INTERNAL);
    ECOS_TEST_ASSERT_NULL(ctx, ecos_heap_malloc(SIZE_MAX));
    void *p = ecos_heap_malloc(1);
    ECOS_TEST_ASSERT_NOT_NULL(ctx, p);
    ecos_heap_free(p);
    ECOS_TEST_ASSERT_EQ(ctx, before, ecos_heap_free_bytes(ECOS_HEAP_ZONE_INTERNAL));
}

int main(void)
{
    int error = lifecycle();
    if (error) return error;
    ecos_test_case_t entries[] = {ECOS_TEST_CASE(heap_boundaries), ECOS_TEST_CASE(skip)};
    ecos_test_suite_t suite = {entries, 2, NULL, NULL};
    ecos_test_summary_t summary = {1, 2, 3};
    CHECK(ecos_test_run(NULL, NULL, NULL, NULL, &summary) == -1);
    CHECK(!summary.passed && !summary.failed && !summary.skipped);
    CHECK(ecos_test_run(&suite, NULL, NULL, NULL, NULL) == -1);
    suite.count = 0;
    CHECK(ecos_test_run(&suite, NULL, NULL, NULL, &summary) == -1);
    suite.count = 2;
    entries[1].name = entries[0].name;
    CHECK(ecos_test_run(&suite, NULL, NULL, NULL, &summary) == -1);
    entries[1].name = "";
    CHECK(ecos_test_run(&suite, NULL, NULL, NULL, &summary) == -1);
    entries[1].name = "skip";
    entries[1].run = NULL;
    CHECK(ecos_test_run(&suite, NULL, NULL, NULL, &summary) == -1);
    entries[1].run = skip;
    CHECK(ecos_test_run(&suite, NULL, NULL, NULL, &summary) == 0);
    CHECK(summary.passed == 1 && summary.skipped == 1 && !summary.failed);
    suite.count = 1;
    entries[0].run = invalid_status;
    CHECK(ecos_test_run(&suite, NULL, NULL, NULL, &summary) == 1);
    CHECK(summary.failed == 1 && !summary.passed && !summary.skipped);
    entries[0].run = skip;
    CHECK(ecos_test_run(&suite, NULL, NULL, NULL, &summary) == 0);
    CHECK(summary.skipped == 1 && !summary.passed && !summary.failed);
    return 0;
}
