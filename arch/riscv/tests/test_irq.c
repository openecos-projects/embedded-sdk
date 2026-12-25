/* Machine-mode emulator only. Do not link into production startup. */
#include "ecos/arch/riscv.h"
#ifdef TEST_PFIC
#include "ch32v103_interrupt_internal.h"
#endif

#define CHECK(expr) do { if (!(expr)) return __LINE__; } while (0)
#define MIE ECOS_RISCV_MSTATUS_MIE
#define MPIE (1UL << 7)

_Static_assert(sizeof(ecos_riscv_irq_state_t) * 8 == ECOS_RISCV_XLEN, "CSR width");

int main(void)
{
    ecos_riscv_mstatus_clear(MIE | MPIE);
    ecos_riscv_mstatus_set(MIE);
    ecos_riscv_irq_state_t outer = ecos_riscv_irq_save();
    CHECK((outer & MIE) && !(ecos_riscv_mstatus_read() & MIE));
    ecos_riscv_irq_state_t inner = ecos_riscv_irq_save();
    CHECK(!(inner & MIE));
    ecos_riscv_mstatus_set(MPIE);
    ecos_riscv_irq_restore(inner);
    CHECK((ecos_riscv_mstatus_read() & (MPIE | MIE)) == MPIE);
    ecos_riscv_irq_restore(outer);
    CHECK((ecos_riscv_mstatus_read() & (MPIE | MIE)) == (MPIE | MIE));
    ecos_riscv_irq_restore(inner);
    CHECK((ecos_riscv_mstatus_read() & (MPIE | MIE)) == MPIE);

    unsigned long mie;
    ecos_riscv_mie_set(ECOS_RISCV_MIE_MEIE);
    __asm__ volatile("csrr %0, mie" : "=r"(mie));
    CHECK(mie & ECOS_RISCV_MIE_MEIE);
    ecos_riscv_mie_clear(ECOS_RISCV_MIE_MEIE);
    __asm__ volatile("csrr %0, mie" : "=r"(mie));
    CHECK(!(mie & ECOS_RISCV_MIE_MEIE));
#ifdef TEST_PFIC
    for (unsigned i = 0; i < 4; ++i) {
        unsigned mask = (i & 1 ? MIE : 0) | (i & 2 ? MPIE : 0);
        ch32v103_cpu_irq_disable();
        ecos_riscv_mstatus_set(mask);
        uint32_t saved = ch32v103_irq_lock();
        CHECK(!(ecos_riscv_mstatus_read() & (MIE | MPIE)));
        uint32_t nested = ch32v103_irq_lock();
        ch32v103_irq_restore(nested);
        CHECK(!(ecos_riscv_mstatus_read() & (MIE | MPIE)));
        ch32v103_irq_restore(saved);
        CHECK((ecos_riscv_mstatus_read() & (MIE | MPIE)) == mask);
    }
#endif
    return 0;
}
