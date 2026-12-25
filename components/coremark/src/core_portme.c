#include "coremark.h"
#include "ecos/coremark.h"
#include "ecos/time.h"
#include <stdarg.h>
#include <stdio.h>
#include <string.h>

_Static_assert(TOTAL_DATA_SIZE == 2000 && MULTITHREAD == 1, "single context 2K runs only");

volatile ee_s32 seed1_volatile, seed2_volatile, seed3_volatile, seed4_volatile, seed5_volatile;
ee_u32 default_num_contexts = 1;
static ecos_time_point_t begin, end;
static ecos_err_t timing;
static CORE_TICKS elapsed;
static int validated, output_failed;

void portable_init(core_portable *port, int *argc, char *argv[])
{
    (void)argc;
    (void)argv;
    port->portable_id = 1;
}

void portable_fini(core_portable *port)
{
    port->portable_id = 0;
}

void start_time(void)
{
    timing = ecos_time_now(&begin);
}

void stop_time(void)
{
    if (timing == ECOS_OK)
        timing = ecos_time_now(&end);
}

CORE_TICKS get_time(void)
{
    uint64_t us;
    if (timing == ECOS_OK)
        timing = ecos_time_elapsed_us(&begin, &end, &us);
    if (timing == ECOS_OK && (us == 0 || us > UINT32_MAX))
        timing = ECOS_ERR_INVALID_STATE;
    elapsed = timing == ECOS_OK ? (CORE_TICKS)us : 0;
    return elapsed;
}

secs_ret time_in_secs(CORE_TICKS ticks)
{
    return ticks / 1000000u;
}

int ee_printf(const char *format, ...)
{
    /* Upstream returns zero even on validation failure. Only its success
     * message confirms the seed, algorithm CRCs, types and minimum time.
     * Its integer rate divides by truncated seconds. Defer rates to the host. */
    if (strcmp(format, "Iterations/Sec   : %d\n") == 0)
        return 0;
    if (strcmp(format, "Correct operation validated. See README.md for run and reporting rules.\n") == 0)
        validated = 1;
    va_list args;
    va_start(args, format);
    int count = vprintf(format, args);
    va_end(args);
    if (count < 0)
        output_failed = 1;
    return count;
}

ecos_err_t ecos_coremark_run(ecos_coremark_mode_t mode, uint32_t iterations)
{
    if ((mode != ECOS_COREMARK_PERFORMANCE && mode != ECOS_COREMARK_VALIDATION) ||
        iterations == 0 || iterations > INT32_MAX)
        return ECOS_ERR_INVALID_ARGUMENT;
    seed1_volatile = seed2_volatile = mode == ECOS_COREMARK_VALIDATION ? 0x3415 : 0;
    seed3_volatile = 0x66;
    seed4_volatile = (ee_s32)iterations;
    seed5_volatile = 0;
    timing = ECOS_ERR_INVALID_STATE;
    elapsed = 0;
    validated = output_failed = 0;
    int code = ecos_coremark_main();
    if (timing != ECOS_OK)
        return timing;
    int written = printf("ECOS_BENCH %s iterations=%u ticks=%llu hz=%u us=%u\n",
                         mode == ECOS_COREMARK_VALIDATION ? "validation" : "performance",
                         (unsigned)iterations, (unsigned long long)(end.ticks - begin.ticks),
                         (unsigned)begin.frequency_hz, (unsigned)elapsed);
    if (output_failed || written < 0)
        return ECOS_ERR_IO;
    return !code && validated && elapsed >= 10000000u ? ECOS_OK : ECOS_ERR_INVALID_STATE;
}
