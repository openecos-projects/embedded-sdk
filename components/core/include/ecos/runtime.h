#ifndef ECOS_RUNTIME_H
#define ECOS_RUNTIME_H

#include "ecos/error.h"

#ifdef __cplusplus
extern "C" {
#endif

typedef enum {
    ECOS_RUNTIME_NO_EXIT = 0,
    ECOS_RUNTIME_INIT_FAILED,
    ECOS_RUNTIME_MAIN_RETURNED,
    ECOS_RUNTIME_EXPLICIT_EXIT
} ecos_runtime_reason_t;

typedef struct {
    int code;
    ecos_runtime_reason_t reason;
} ecos_runtime_result_t;

/* Inspect after termination. NO_EXIT is the zero-initialized state. */
extern volatile ecos_runtime_result_t ecos_runtime_result;

/* Optional strong application definitions. Only ECOS_OK proceeds to main.
 * The exit observer runs once, after the result is published. It must return
 * without blocking, enabling interrupts or recursively entering the runtime. */
ecos_err_t ecos_runtime_before_main(void);
void ecos_runtime_on_exit(int code, ecos_runtime_reason_t reason);

/* Terminal operations. Only Target startup may enter the runtime. */
__attribute__((noreturn)) void ecos_runtime_entry(void);
__attribute__((noreturn)) void ecos_runtime_exit(int code);

#ifdef __cplusplus
}
#endif
#endif
