#ifndef ECOS_TIME_H
#define ECOS_TIME_H

#include "ecos/error.h"

#ifdef __cplusplus
extern "C" {
#endif

/* Raw counter samples are comparable only within the same clock epoch. */
typedef struct {
    uint64_t ticks;
    uint32_t frequency_hz;
} ecos_time_point_t;

/* Select the time component. No usable backend returns ECOS_ERR_UNSUPPORTED. */
ecos_err_t ecos_time_now(ecos_time_point_t *point);
/* Microseconds since the counter origin, rounded down. */
ecos_err_t ecos_time_now_us(uint64_t *us);
/* Delta modulo 2^64, strictly below half the counter range. */
ecos_err_t ecos_time_elapsed_us(const ecos_time_point_t *start,
                                const ecos_time_point_t *end, uint64_t *us);

#ifdef __cplusplus
}
#endif
#endif
