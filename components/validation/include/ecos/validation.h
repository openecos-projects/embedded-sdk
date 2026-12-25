#ifndef ECOS_VALIDATION_H
#define ECOS_VALIDATION_H

#include "ecos/test.h"
#include "ecos/timeout.h"

/* Poll limits are iteration counts. The host enforces elapsed time separately. */
#ifndef ECOS_VALIDATION_POLLS
#define ECOS_VALIDATION_POLLS 100000000u
#endif

/* The poll guard also bounds a stopped counter. */
typedef struct {
    ecos_timeout_t timeout;
    unsigned remaining;
} ecos_validation_wait_t;

ecos_err_t ecos_validation_wait_start(ecos_validation_wait_t *wait, uint32_t ms);
ecos_err_t ecos_validation_wait_poll(ecos_validation_wait_t *wait);
ecos_err_t ecos_validation_wait_finish(const ecos_validation_wait_t *wait);

/* Caller initializes stdout. One case per firmware, with optional cleanup. */
int ecos_validation_run(ecos_test_case_t test, ecos_test_fn_t cleanup);

#endif
