#include "ecos/arch/riscv.h"
#include "ecos/arch/riscv_context.h"
#include "ecos/hal/interrupt.h"
#include "cl1_hal_config.h"

#include <stddef.h>
#include <stdint.h>

_Static_assert(CL1_PLIC_SOURCE_COUNT <= 32u, "CL1 uses one PLIC enable word");

extern void CL1_TRAP_ENTRY(void);
const ecos_riscv_trap_frame_t *volatile ecos_riscv_fault_frame;

static struct {
    hal_interrupt_handler_t handler;
    void *arg;
} entries[CL1_PLIC_SOURCE_COUNT];
static uint32_t enabled;
static uint32_t active_bit;
static uint8_t initialized;

static int valid_source(uint32_t source)
{
    return source != 0u && source < CL1_PLIC_SOURCE_COUNT;
}

/* The PLIC may ignore completion if the source is no longer enabled. Keep
 * the claimed bit live while a non-nested callback changes registrations. */
static void apply_enable(void)
{
    REG_PLIC_ENABLE = enabled | active_bit;
    ecos_riscv_io_fence();
}

__attribute__((weak, noreturn)) void hal_exception_handler(uint32_t mcause, uint32_t mepc)
{
    (void)mcause;
    (void)mepc;
    hal_interrupt_global_disable();
    for (;;)
        __asm__ volatile("nop");
}

ecos_err_t hal_interrupt_init(void)
{
    ecos_riscv_irq_state_t state = ecos_riscv_irq_save();
    if (!initialized) {
        REG_PLIC_ENABLE = 0u;
        REG_PLIC_THRESHOLD = 0u;
        ecos_riscv_mtvec_write((uintptr_t)CL1_TRAP_ENTRY);
        ecos_riscv_io_fence();
        initialized = 1u;
    }
    ecos_riscv_irq_restore(state);
    return ECOS_OK;
}

ecos_err_t hal_interrupt_alloc(uint32_t source, uint32_t priority,
                               hal_interrupt_handler_t handler, void *arg)
{
    if (!valid_source(source) || !priority || priority > CL1_PLIC_MAX_PRIORITY || !handler)
        return ECOS_ERR_INVALID_ARGUMENT;
    (void)hal_interrupt_init();
    ecos_riscv_irq_state_t state = ecos_riscv_irq_save();
    if (entries[source].handler) {
        ecos_riscv_irq_restore(state);
        return ECOS_ERR_BUSY;
    }
    entries[source].arg = arg;
    entries[source].handler = handler;
    REG_PLIC_PRIORITY(source) = priority;
    ecos_riscv_io_fence();
    ecos_riscv_irq_restore(state);
    return ECOS_OK;
}

static ecos_err_t update_source(uint32_t source, bool enable, bool release)
{
    if (!valid_source(source)) return ECOS_ERR_INVALID_ARGUMENT;
    ecos_riscv_irq_state_t state = ecos_riscv_irq_save();
    if (!entries[source].handler) {
        ecos_riscv_irq_restore(state);
        return ECOS_ERR_NOT_INITIALIZED;
    }
    uint32_t bit = 1u << source;
    if (enable) enabled |= bit;
    else enabled &= ~bit;
    apply_enable();
    if (release) {
        entries[source].handler = NULL;
        entries[source].arg = NULL;
        if (active_bit != bit) REG_PLIC_PRIORITY(source) = 0u;
        ecos_riscv_io_fence();
    }
    ecos_riscv_irq_restore(state);
    return ECOS_OK;
}

ecos_err_t hal_interrupt_free(uint32_t source)
{
    return update_source(source, false, true);
}

ecos_err_t hal_interrupt_enable(uint32_t source)
{
    return update_source(source, true, false);
}

ecos_err_t hal_interrupt_disable(uint32_t source)
{
    return update_source(source, false, false);
}

void hal_interrupt_set_threshold(uint32_t threshold)
{
    (void)hal_interrupt_init();
    REG_PLIC_THRESHOLD = threshold > CL1_PLIC_MAX_PRIORITY ? CL1_PLIC_MAX_PRIORITY : threshold;
    ecos_riscv_io_fence();
}

void hal_interrupt_global_enable(void)
{
    (void)hal_interrupt_init();
    if (active_bit) return;
    ecos_riscv_mie_set(ECOS_RISCV_MIE_MEIE);
    ecos_riscv_mstatus_set(ECOS_RISCV_MSTATUS_MIE);
}

void hal_interrupt_global_disable(void)
{
    ecos_riscv_mstatus_clear(ECOS_RISCV_MSTATUS_MIE);
    ecos_riscv_mie_clear(ECOS_RISCV_MIE_MEIE);
}

void CL1_TRAP_HANDLER(uint32_t mcause, uint32_t mepc, uint32_t mtval,
                      const ecos_riscv_trap_frame_t *frame)
{
    (void)mtval;
    if (!ecos_riscv_is_interrupt(mcause) || ecos_riscv_cause_code(mcause) != 11u) {
        ecos_riscv_fault_frame = frame;
        hal_exception_handler(mcause, mepc);
    }
    uint32_t source = REG_PLIC_CLAIM;
    if (!valid_source(source)) return;
    active_bit = 1u << source;
    if (entries[source].handler && (enabled & active_bit))
        entries[source].handler(entries[source].arg);
    /* Acknowledge the peripheral before completing the claim, then apply
     * any mask requested by the callback before returning to the hart. */
    ecos_riscv_io_fence();
    REG_PLIC_COMPLETE = source;
    ecos_riscv_io_fence();
    if (!(enabled & active_bit)) {
        REG_PLIC_ENABLE = enabled;
        if (!entries[source].handler) REG_PLIC_PRIORITY(source) = 0u;
        ecos_riscv_io_fence();
    }
    active_bit = 0u;
}
