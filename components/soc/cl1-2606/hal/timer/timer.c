#include "ecos/hal/timer.h"
#include "cl1_wait.h"
#include "timer_internal.h"

#include <limits.h>
#include <stddef.h>
#include <stdint.h>

#define TIMER_TICKS_PER_MICROSECOND \
    (CL1_2606_TIMER_CLOCK_HZ / 1000000u)
#define TIMER_MAX_PERIOD_US \
    (UINT32_MAX / TIMER_TICKS_PER_MICROSECOND - 1000u)
#define TIMER_CONTROL_ENABLE        (1u << 0)
#define TIMER_CONTROL_USER_DEFINED  (1u << 1)

_Static_assert(CONFIG_CL1_2606_OSC_HZ % 4000000u == 0u,
               "Timer HAL needs an integer number of RTC ticks per microsecond");

uint8_t cl1_2606_timer_initialized[CL1_2606_TIMER_COUNT];
uint8_t cl1_2606_timer_interrupt_active[CL1_2606_TIMER_COUNT];

static int timer_id_is_valid(hal_timer_id_t timer)
{
    return timer < CL1_2606_TIMER_COUNT;
}

static void timer_stop_and_clear(hal_timer_id_t timer)
{
    uint32_t eoi;

    TIMER_CONTROL(timer) = CL1_2606_TIMER_CONTROL_MASK;
    __asm__ volatile("fence iorw, iorw" : : : "memory");
    eoi = TIMER_EOI(timer);
    (void)eoi;
}

int hal_timer_get_instance_count(void)
{
    return (int)CL1_2606_TIMER_COUNT;
}

ecos_err_t hal_timer_init(hal_timer_id_t timer,
                          const hal_timer_config_t *config)
{
    if (!timer_id_is_valid(timer) || config == NULL ||
        config->period_ticks == 0u || TIMER_TICKS_PER_MICROSECOND == 0u)
        return ECOS_ERR_INVALID_ARGUMENT;
    if (cl1_2606_timer_interrupt_active[timer] != 0u)
        return ECOS_ERR_BUSY;
    if (config->period_ticks > UINT32_MAX / TIMER_TICKS_PER_MICROSECOND)
        return ECOS_ERR_UNSUPPORTED;

    timer_stop_and_clear(timer);
    TIMER_LOAD(timer) =
        config->period_ticks * TIMER_TICKS_PER_MICROSECOND - 1u;
    TIMER_CONTROL(timer) = TIMER_CONTROL_USER_DEFINED |
                          CL1_2606_TIMER_CONTROL_MASK;
    cl1_2606_timer_initialized[timer] = 1u;
    return ECOS_OK;
}

ecos_err_t hal_timer_deinit(hal_timer_id_t timer)
{
    if (!timer_id_is_valid(timer))
        return ECOS_ERR_INVALID_ARGUMENT;
    if (cl1_2606_timer_interrupt_active[timer] != 0u)
        return ECOS_ERR_BUSY;

    timer_stop_and_clear(timer);
    TIMER_LOAD(timer) = 0u;
    cl1_2606_timer_initialized[timer] = 0u;
    return ECOS_OK;
}

ecos_err_t hal_timer_start(hal_timer_id_t timer)
{
    if (!timer_id_is_valid(timer))
        return ECOS_ERR_INVALID_ARGUMENT;
    if (cl1_2606_timer_initialized[timer] == 0u)
        return ECOS_ERR_NOT_INITIALIZED;

    /* Restart, even when already enabled. Mask the source while acknowledging
     * the previous period, then restore the configured mode and IRQ mask. */
    uint32_t control = TIMER_CONTROL(timer);
    timer_stop_and_clear(timer);
    TIMER_CONTROL(timer) = control | TIMER_CONTROL_ENABLE;
    __asm__ volatile("fence iorw, iorw" : : : "memory");
    return ECOS_OK;
}

ecos_err_t hal_timer_stop(hal_timer_id_t timer)
{
    if (!timer_id_is_valid(timer))
        return ECOS_ERR_INVALID_ARGUMENT;
    if (cl1_2606_timer_initialized[timer] == 0u)
        return ECOS_ERR_NOT_INITIALIZED;

    uint32_t control = TIMER_CONTROL(timer);
    timer_stop_and_clear(timer);
    TIMER_CONTROL(timer) = control & ~TIMER_CONTROL_ENABLE;
    __asm__ volatile("fence iorw, iorw" : : : "memory");
    return ECOS_OK;
}

ecos_err_t hal_timer_get_count(hal_timer_id_t timer, uint32_t *count)
{
    if (!timer_id_is_valid(timer) || count == NULL)
        return ECOS_ERR_INVALID_ARGUMENT;
    if (cl1_2606_timer_initialized[timer] == 0u)
        return ECOS_ERR_NOT_INITIALIZED;

    *count = TIMER_VALUE(timer) / TIMER_TICKS_PER_MICROSECOND;
    return ECOS_OK;
}

int hal_timer_is_expired(hal_timer_id_t timer)
{
    if (!timer_id_is_valid(timer))
        return ECOS_ERR_INVALID_ARGUMENT;
    if (cl1_2606_timer_initialized[timer] == 0u)
        return ECOS_ERR_NOT_INITIALIZED;
    return (REG_TIMERS_RAW & (1u << timer)) != 0u ? 1 : 0;
}

ecos_err_t hal_timer_delay_us(hal_timer_id_t timer, uint32_t duration_us)
{
    hal_timer_config_t config;

    if (!timer_id_is_valid(timer) || duration_us == 0u)
        return ECOS_ERR_INVALID_ARGUMENT;

    while (duration_us != 0u) {
        int result;

        config.period_ticks = duration_us;
        if (config.period_ticks > TIMER_MAX_PERIOD_US)
            config.period_ticks = TIMER_MAX_PERIOD_US;

        result = hal_timer_init(timer, &config);
        if (result != ECOS_OK)
            return result;
        result = hal_timer_start(timer);
        if (result != ECOS_OK) {
            (void)hal_timer_deinit(timer);
            return result;
        }
        /* Allow 1 ms beyond the requested period for control and sampling. */
        cl1_wait_t wait = cl1_wait_ticks((config.period_ticks + 1000u) *
                                         (CL1_CLINT_MTIME_FREQ_HZ / 1000000u));
        do {
            result = hal_timer_is_expired(timer);
            if (result == 0 && cl1_wait_expired(&wait))
                result = ECOS_ERR_TIMEOUT;
        } while (result == 0);
        if (result < 0) {
            (void)hal_timer_deinit(timer);
            return result;
        }
        result = hal_timer_deinit(timer);
        if (result != ECOS_OK)
            return result;
        duration_us -= config.period_ticks;
    }
    return ECOS_OK;
}
