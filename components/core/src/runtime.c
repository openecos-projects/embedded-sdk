#include "ecos/runtime.h"

volatile ecos_runtime_result_t ecos_runtime_result;

__attribute__((weak)) ecos_err_t ecos_runtime_before_main(void)
{
    return ECOS_OK;
}

__attribute__((weak)) void ecos_runtime_on_exit(int code, ecos_runtime_reason_t reason)
{
    (void)code;
    (void)reason;
}

/* Startup provides a strong definition on targets with machine interrupts.
 * Avoid linking an interrupt controller or assuming Zicsr on other targets. */
__attribute__((weak)) void ecos_soc_runtime_quiesce(void)
{
}

static __attribute__((noreturn)) void finish(int code, ecos_runtime_reason_t reason)
{
    ecos_soc_runtime_quiesce();
    if (ecos_runtime_result.reason == ECOS_RUNTIME_NO_EXIT) {
        ecos_runtime_result.code = code;
        ecos_runtime_result.reason = reason;
        ecos_runtime_on_exit(code, reason);
    }
    for (;;)
        __asm__ volatile("" ::: "memory");
}

void ecos_runtime_exit(int code)
{
    finish(code, ECOS_RUNTIME_EXPLICIT_EXIT);
}

/* Called by the architecture entry with the original return value in a0. */
__attribute__((noreturn)) void ecos_runtime_init_failed(int status)
{
    finish(status, ECOS_RUNTIME_INIT_FAILED);
}

__attribute__((noreturn)) void ecos_runtime_main_returned(int code)
{
    finish(code, ECOS_RUNTIME_MAIN_RETURNED);
}
