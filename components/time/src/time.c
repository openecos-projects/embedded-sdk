#include "ecos/timeout.h"
#include "ecos/hal/time.h"

#include <stddef.h>

/* Some freestanding RV32 targets have no __udivdi3. The partial remainder
 * never exceeds 33 bits. Reuse the consumed bits to hold the quotient. */
static uint64_t divide(uint64_t value, uint32_t divisor, uint32_t *remainder)
{
    uint64_t rem = 0;
    for (unsigned i = 0; i < 64; ++i) {
        rem = (rem << 1) | (value >> 63);
        value <<= 1;
        if (rem >= divisor) {
            rem -= divisor;
            value |= 1u;
        }
    }
    *remainder = (uint32_t)rem;
    return value;
}

static ecos_err_t ticks_to_us(uint64_t ticks, uint32_t hz, uint64_t *us)
{
    uint32_t rem;
    uint64_t seconds = divide(ticks, hz, &rem);
    if (seconds > UINT64_MAX / 1000000u)
        return ECOS_ERR_INVALID_STATE;
    uint64_t whole = seconds * 1000000u;
    uint64_t fraction = divide((uint64_t)rem * 1000000u, hz, &rem);
    if (fraction > UINT64_MAX - whole)
        return ECOS_ERR_INVALID_STATE;
    *us = whole + fraction;
    return ECOS_OK;
}

ecos_err_t ecos_time_now(ecos_time_point_t *point)
{
    if (point == NULL)
        return ECOS_ERR_INVALID_ARGUMENT;
#ifdef ECOS_HAS_MONOTONIC_TIME
    ecos_time_point_t sample;
    ecos_err_t result = hal_time_read(&sample);
    if (result != ECOS_OK)
        return result;
    if (sample.frequency_hz == 0u)
        return ECOS_ERR_INVALID_STATE;
    *point = sample;
    return ECOS_OK;
#else
    return ECOS_ERR_UNSUPPORTED;
#endif
}

ecos_err_t ecos_time_now_us(uint64_t *us)
{
    if (us == NULL)
        return ECOS_ERR_INVALID_ARGUMENT;
    ecos_time_point_t point;
    ecos_err_t result = ecos_time_now(&point);
    if (result != ECOS_OK)
        return result;
    return ticks_to_us(point.ticks, point.frequency_hz, us);
}

static ecos_err_t delta(const ecos_time_point_t *start, const ecos_time_point_t *end,
                        uint64_t *ticks)
{
    if (!start->frequency_hz || start->frequency_hz != end->frequency_hz)
        return ECOS_ERR_INVALID_STATE;
    *ticks = end->ticks - start->ticks;
    return *ticks > UINT64_MAX / 2u ? ECOS_ERR_INVALID_STATE : ECOS_OK;
}

ecos_err_t ecos_time_elapsed_us(const ecos_time_point_t *start,
                                const ecos_time_point_t *end, uint64_t *us)
{
    if (!start || !end || !us)
        return ECOS_ERR_INVALID_ARGUMENT;
    uint64_t ticks;
    ecos_err_t result = delta(start, end, &ticks);
    if (result != ECOS_OK)
        return result;
    return ticks_to_us(ticks, start->frequency_hz, us);
}

static ecos_err_t begin(ecos_timeout_t *timeout, uint32_t duration, uint32_t units)
{
    if (!timeout)
        return ECOS_ERR_INVALID_ARGUMENT;
    timeout->start.frequency_hz = 0;
    ecos_err_t result = ecos_time_now(&timeout->start);
    if (result != ECOS_OK)
        return result;
    uint32_t rem;
    uint64_t product = (uint64_t)duration * timeout->start.frequency_hz;
    uint64_t ticks = divide(product, units, &rem);
    timeout->duration_ticks = ticks + (rem != 0u);
    return ECOS_OK;
}

ecos_err_t ecos_timeout_start_us(ecos_timeout_t *timeout, uint32_t us)
{
    return begin(timeout, us, 1000000u);
}

ecos_err_t ecos_timeout_start_ms(ecos_timeout_t *timeout, uint32_t ms)
{
    return begin(timeout, ms, 1000u);
}

ecos_err_t ecos_timeout_check(const ecos_timeout_t *timeout)
{
    if (!timeout)
        return ECOS_ERR_INVALID_ARGUMENT;
    if (!timeout->start.frequency_hz)
        return ECOS_ERR_INVALID_STATE;
    ecos_time_point_t now;
    ecos_err_t result = ecos_time_now(&now);
    if (result != ECOS_OK)
        return result;
    uint64_t ticks;
    result = delta(&timeout->start, &now, &ticks);
    if (result != ECOS_OK)
        return result;
    return ticks >= timeout->duration_ticks ? ECOS_ERR_TIMEOUT : ECOS_OK;
}
