#ifndef ECOS_COREMARK_H
#define ECOS_COREMARK_H

#include "ecos/error.h"

typedef enum {
    ECOS_COREMARK_PERFORMANCE,
    ECOS_COREMARK_VALIDATION
} ecos_coremark_mode_t;

/* Single context, static workspace, non-reentrant. Run both modes with the
 * same positive iteration count and keep the full console log. */
ecos_err_t ecos_coremark_run(ecos_coremark_mode_t mode, uint32_t iterations);

#endif
