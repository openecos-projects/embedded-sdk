#ifndef ECOS_VALIDATION_H
#define ECOS_VALIDATION_H

#include "ecos/test.h"

/* Poll limits are iteration counts. The host enforces elapsed time separately. */
#ifndef ECOS_VALIDATION_POLLS
#define ECOS_VALIDATION_POLLS 100000000u
#endif

/* Caller initializes stdout. One case per firmware, with optional cleanup. */
int ecos_validation_run(ecos_test_case_t test, ecos_test_fn_t cleanup);

#endif
