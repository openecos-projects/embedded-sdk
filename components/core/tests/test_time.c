#include "ecos/timeout.h"
#include "ecos/hal/time.h"
#include <stddef.h>

#define CHECK(expr) do { if (!(expr)) return __LINE__; } while (0)

#ifdef ECOS_HAS_MONOTONIC_TIME
static ecos_time_point_t clock_value;
static ecos_err_t error;

ecos_err_t hal_time_read(ecos_time_point_t *point)
{
    *point = clock_value;
    return error;
}
#endif

int main(void)
{
    ecos_timeout_t wait = {0};
    ecos_time_point_t a = {UINT64_MAX - 4, 5000000};
    ecos_time_point_t b = {5, 5000000};
    uint64_t us = 99;
    CHECK(ecos_time_now(NULL) == ECOS_ERR_INVALID_ARGUMENT);
    CHECK(ecos_time_now_us(NULL) == ECOS_ERR_INVALID_ARGUMENT);
    CHECK(ecos_time_elapsed_us(NULL, &b, &us) == ECOS_ERR_INVALID_ARGUMENT);
    CHECK(ecos_time_elapsed_us(&a, NULL, &us) == ECOS_ERR_INVALID_ARGUMENT);
    CHECK(ecos_time_elapsed_us(&a, &b, NULL) == ECOS_ERR_INVALID_ARGUMENT);
    CHECK(ecos_time_elapsed_us(&a, &b, &us) == ECOS_OK && us == 2);
    CHECK(ecos_time_elapsed_us(&b, &a, &us) == ECOS_ERR_INVALID_STATE && us == 2);
    a.ticks = 0;
    b.ticks = UINT64_C(1) << 63;
    CHECK(ecos_time_elapsed_us(&a, &b, &us) == ECOS_ERR_INVALID_STATE);
    b.frequency_hz = 25000000;
    CHECK(ecos_time_elapsed_us(&a, &b, &us) == ECOS_ERR_INVALID_STATE);
    CHECK(ecos_timeout_check(NULL) == ECOS_ERR_INVALID_ARGUMENT);
    CHECK(ecos_timeout_start_ms(NULL, 1) == ECOS_ERR_INVALID_ARGUMENT);
    CHECK(ecos_timeout_start_us(NULL, 1) == ECOS_ERR_INVALID_ARGUMENT);
    CHECK(ecos_timeout_check(&wait) == ECOS_ERR_INVALID_STATE);
#ifdef ECOS_HAS_MONOTONIC_TIME
    CHECK(ecos_time_now_us(&us) == ECOS_ERR_INVALID_STATE && us == 2);
    clock_value.frequency_hz = 32768;
    clock_value.ticks = 32767;
    CHECK(ecos_time_now_us(&us) == ECOS_OK && us == 999969);
    CHECK(ecos_timeout_start_us(&wait, 1) == ECOS_OK && wait.duration_ticks == 1);
    CHECK(ecos_timeout_check(&wait) == ECOS_OK);
    ++clock_value.ticks;
    CHECK(ecos_timeout_check(&wait) == ECOS_ERR_TIMEOUT);
    CHECK(ecos_timeout_start_ms(&wait, 1) == ECOS_OK && wait.duration_ticks == 33);
    CHECK(ecos_timeout_start_ms(&wait, 0) == ECOS_OK);
    CHECK(ecos_timeout_check(&wait) == ECOS_ERR_TIMEOUT);
    clock_value.frequency_hz = 5000000;
    clock_value.ticks = UINT64_MAX - 3;
    CHECK(ecos_timeout_start_us(&wait, 1) == ECOS_OK);
    clock_value.ticks = 0;
    CHECK(ecos_timeout_check(&wait) == ECOS_OK);
    clock_value.ticks = 1;
    CHECK(ecos_timeout_check(&wait) == ECOS_ERR_TIMEOUT);
    clock_value.frequency_hz = 6000000;
    CHECK(ecos_timeout_check(&wait) == ECOS_ERR_INVALID_STATE);
    clock_value.frequency_hz = UINT32_MAX;
    clock_value.ticks = UINT64_MAX;
    CHECK(ecos_time_now_us(&us) == ECOS_OK && us == UINT64_C(4294967297000000));
    CHECK(ecos_timeout_start_ms(&wait, UINT32_MAX) == ECOS_OK);
    CHECK(wait.duration_ticks == UINT64_C(18446744065119618));
    clock_value.frequency_hz = 1000000;
    CHECK(ecos_time_now_us(&us) == ECOS_OK && us == UINT64_MAX);
    clock_value.frequency_hz = 999999;
    CHECK(ecos_time_now_us(&us) == ECOS_ERR_INVALID_STATE && us == UINT64_MAX);
    error = ECOS_ERR_IO;
    CHECK(ecos_time_now(&a) == error && a.ticks == 0);
    CHECK(ecos_timeout_check(&wait) == error);
    CHECK(ecos_timeout_start_us(&wait, 100) == error);
    CHECK(ecos_timeout_check(&wait) == ECOS_ERR_INVALID_STATE);
#else
    CHECK(ecos_time_now(&a) == ECOS_ERR_UNSUPPORTED && a.ticks == 0);
    CHECK(ecos_time_now_us(&us) == ECOS_ERR_UNSUPPORTED && us == 2);
    CHECK(ecos_timeout_start_us(&wait, 1) == ECOS_ERR_UNSUPPORTED);
#endif
    return 0;
}
