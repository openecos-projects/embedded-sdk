#ifndef CL1_WAIT_H
#define CL1_WAIT_H

#include "cl1_hal_config.h"
#include <stdbool.h>
#include <stdint.h>

/* Target-local waits must work before runtime init and from SRAM with XIP
 * unavailable. Sample within half a low-word wrap. A stationary counter
 * ends a wait, but can never satisfy a minimum hardware settling time. */
#define CL1_STALL_POLLS 4096u

typedef struct {
    uint32_t last;
    uint32_t remaining;
    uint32_t stalled;
} cl1_wait_t;

static inline __attribute__((always_inline)) cl1_wait_t cl1_wait_ticks(uint32_t ticks)
{
    return (cl1_wait_t){ REG_CLINT_MTIME_LOW, ticks, 0u };
}

/* Internal callers use 1..1500 ms and a fixed 5 or 6 MHz CLINT. */
static inline cl1_wait_t cl1_wait_ms(uint32_t ms)
{
    return cl1_wait_ticks(ms * (CL1_CLINT_MTIME_FREQ_HZ / 1000u));
}

static inline __attribute__((always_inline)) bool cl1_wait_expired(cl1_wait_t *wait)
{
    uint32_t now = REG_CLINT_MTIME_LOW;
    uint32_t delta = now - wait->last;
    if (delta > INT32_MAX) {
        wait->stalled = CL1_STALL_POLLS;
        return true;
    }
    if (delta >= wait->remaining) return true;
    if (!delta) return ++wait->stalled >= CL1_STALL_POLLS;
    wait->last = now;
    wait->remaining -= delta;
    wait->stalled = 0u;
    return false;
}

static inline __attribute__((always_inline)) bool cl1_delay_ticks(uint32_t ticks)
{
    cl1_wait_t wait = cl1_wait_ticks(ticks);
    while (!cl1_wait_expired(&wait)) {}
    return wait.stalled < CL1_STALL_POLLS;
}

#endif
