#include "ecos/hal/timer_interrupt.h"
#include "ecos/hal/interrupt.h"
#include "cl1_2606_soc.h"
#include "timer_internal.h"

static hal_timer_interrupt_handler_t callbacks[CL1_2606_TIMER_COUNT];
static void *arguments[CL1_2606_TIMER_COUNT];

ecos_err_t hal_timer_clear_interrupt(hal_timer_id_t timer)
{
    if (timer >= CL1_2606_TIMER_COUNT)
        return ECOS_ERR_INVALID_ARGUMENT;
    (void)TIMER_EOI(timer);
    __asm__ volatile("fence iorw, iorw" ::: "memory");
    return ECOS_OK;
}

static void timer_dispatch(void *arg)
{
    hal_timer_id_t timer = (hal_timer_id_t)(uintptr_t)arg;
    hal_timer_clear_interrupt(timer);
    callbacks[timer](arguments[timer]);
}

ecos_err_t hal_timer_register_callback(hal_timer_id_t timer,
                                       hal_timer_interrupt_handler_t callback,
                                       void *arg, uint32_t priority)
{
    if (timer >= CL1_2606_TIMER_COUNT || !callback)
        return ECOS_ERR_INVALID_ARGUMENT;
    if (!cl1_2606_timer_initialized[timer])
        return ECOS_ERR_NOT_INITIALIZED;
    uint32_t source = CL1_2606_IRQ_TIMER0 + timer;
    ecos_err_t result = hal_interrupt_alloc(source, priority, timer_dispatch,
                                             (void *)(uintptr_t)timer);
    if (result != ECOS_OK)
        return result;
    callbacks[timer] = callback;
    arguments[timer] = arg;
    cl1_2606_timer_interrupt_active[timer] = 1u;
    hal_timer_clear_interrupt(timer);
    result = hal_interrupt_enable(source);
    if (result != ECOS_OK) {
        hal_interrupt_free(source);
        cl1_2606_timer_interrupt_active[timer] = 0u;
        return result;
    }
    TIMER_CONTROL(timer) &= ~CL1_2606_TIMER_CONTROL_MASK;
    return ECOS_OK;
}

ecos_err_t hal_timer_unregister_callback(hal_timer_id_t timer)
{
    if (timer >= CL1_2606_TIMER_COUNT || !cl1_2606_timer_interrupt_active[timer])
        return ECOS_ERR_INVALID_ARGUMENT;
    uint32_t source = CL1_2606_IRQ_TIMER0 + timer;
    hal_interrupt_disable(source);
    TIMER_CONTROL(timer) |= CL1_2606_TIMER_CONTROL_MASK;
    hal_timer_clear_interrupt(timer);
    cl1_2606_timer_interrupt_active[timer] = 0u;
    return hal_interrupt_free(source);
}
