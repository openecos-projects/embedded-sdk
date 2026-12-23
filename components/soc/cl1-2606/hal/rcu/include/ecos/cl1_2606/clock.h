#ifndef ECOS_CL1_2606_CLOCK_H
#define ECOS_CL1_2606_CLOCK_H

#include "ecos/error.h"
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

typedef struct {
    uint32_t cpu_hz, axi_hz, ahb_hz, apb_hz;
} cl1_clock_rates_t;

/* Measure a fresh window relative to CONFIG_CL1_2606_OSC_HZ. */
ecos_err_t cl1_clock_measure(cl1_clock_rates_t *rates);
/* Return the four main domains to reference without powering down the PLL. */
ecos_err_t cl1_clock_use_reference(void);

#ifdef __cplusplus
}
#endif
#endif
