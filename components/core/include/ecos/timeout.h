#ifndef ECOS_TIMEOUT_H
#define ECOS_TIMEOUT_H

#include "ecos/time.h"

#ifdef __cplusplus
extern "C" {
#endif

typedef struct {
    ecos_time_point_t start;
    uint64_t duration_ticks;
} ecos_timeout_t;

/* Round up to a whole tick. Zero expires immediately on a valid clock.
 * A failed start invalidates the previous timeout. */
ecos_err_t ecos_timeout_start_us(ecos_timeout_t *timeout, uint32_t us);
ecos_err_t ecos_timeout_start_ms(ecos_timeout_t *timeout, uint32_t ms);
/* ECOS_OK while pending, ECOS_ERR_TIMEOUT at or beyond the deadline.
 * Other errors indicate invalid state or clock failure. */
ecos_err_t ecos_timeout_check(const ecos_timeout_t *timeout);

#ifdef __cplusplus
}
#endif
#endif
