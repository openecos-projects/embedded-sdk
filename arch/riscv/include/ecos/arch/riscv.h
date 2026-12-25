#ifndef ECOS_ARCH_RISCV_H
#define ECOS_ARCH_RISCV_H

/* Compile-time ISA features, not runtime privilege or hardware probes. */
#if !defined(__riscv) || (__riscv_xlen != 32 && __riscv_xlen != 64)
#error "ecos/arch/riscv.h requires an RV32 or RV64 target"
#endif

#include <stdint.h>

#define ECOS_RISCV_XLEN __riscv_xlen
#if defined(__riscv_e) || defined(__riscv_32e)
#define ECOS_RISCV_EMBEDDED 1
#else
#define ECOS_RISCV_EMBEDDED 0
#endif
#ifdef __riscv_zicsr
#define ECOS_RISCV_HAS_ZICSR 1
#else
#define ECOS_RISCV_HAS_ZICSR 0
#endif
#ifdef __riscv_zifencei
#define ECOS_RISCV_HAS_ZIFENCEI 1
#else
#define ECOS_RISCV_HAS_ZIFENCEI 0
#endif
#ifdef __riscv_atomic
#define ECOS_RISCV_HAS_ATOMIC 1
#else
#define ECOS_RISCV_HAS_ATOMIC 0
#endif

/* Clock switching and other SRAM-only paths must never call out to flash. */
#define ECOS_RISCV_INLINE static inline __attribute__((always_inline))

ECOS_RISCV_INLINE void ecos_riscv_compiler_barrier(void)
{
    __asm__ volatile("" ::: "memory");
}

ECOS_RISCV_INLINE void ecos_riscv_memory_fence(void)
{
    __asm__ volatile("fence rw, rw" ::: "memory");
}

ECOS_RISCV_INLINE void ecos_riscv_io_fence(void)
{
    __asm__ volatile("fence iorw, iorw" ::: "memory");
}

#if ECOS_RISCV_HAS_ZIFENCEI
/* Synchronize the local instruction stream. Cache maintenance is SoC-specific. */
ECOS_RISCV_INLINE void ecos_riscv_fence_i(void)
{
    __asm__ volatile("fence.i" ::: "memory");
}
#endif

#if ECOS_RISCV_HAS_ZICSR
/* Machine-mode CSRs. Read-clear returns the previous XLEN bits atomically. */
typedef unsigned long ecos_riscv_irq_state_t;
#define ECOS_RISCV_MSTATUS_MIE (1UL << 3)
#define ECOS_RISCV_MIE_MEIE (1UL << 11)

ECOS_RISCV_INLINE unsigned long ecos_riscv_mstatus_read(void)
{
    unsigned long value;
    __asm__ volatile("csrr %0, mstatus" : "=r"(value) :: "memory");
    return value;
}

ECOS_RISCV_INLINE unsigned long ecos_riscv_mstatus_read_clear(unsigned long mask)
{
    unsigned long previous;
    __asm__ volatile("csrrc %0, mstatus, %1" : "=r"(previous) : "rK"(mask) : "memory");
    return previous;
}

ECOS_RISCV_INLINE void ecos_riscv_mstatus_clear(unsigned long mask)
{
    __asm__ volatile("csrc mstatus, %0" :: "rK"(mask) : "memory");
}

ECOS_RISCV_INLINE void ecos_riscv_mstatus_set(unsigned long mask)
{
    __asm__ volatile("csrs mstatus, %0" :: "rK"(mask) : "memory");
}

ECOS_RISCV_INLINE void ecos_riscv_mie_set(unsigned long mask)
{
    __asm__ volatile("csrs mie, %0" :: "rK"(mask) : "memory");
}

ECOS_RISCV_INLINE void ecos_riscv_mie_clear(unsigned long mask)
{
    __asm__ volatile("csrc mie, %0" :: "rK"(mask) : "memory");
}

ECOS_RISCV_INLINE void ecos_riscv_mtvec_write(uintptr_t entry)
{
    __asm__ volatile("csrw mtvec, %0" :: "r"(entry) : "memory");
}

/* Save/restore on the same hart in LIFO order. Never replay other CSR bits. */
ECOS_RISCV_INLINE ecos_riscv_irq_state_t ecos_riscv_irq_save(void)
{
    return ecos_riscv_mstatus_read_clear(ECOS_RISCV_MSTATUS_MIE);
}

ECOS_RISCV_INLINE void ecos_riscv_irq_restore(ecos_riscv_irq_state_t state)
{
    if (state & ECOS_RISCV_MSTATUS_MIE)
        ecos_riscv_mstatus_set(ECOS_RISCV_MSTATUS_MIE);
    else
        ecos_riscv_mstatus_clear(ECOS_RISCV_MSTATUS_MIE);
}
#endif

#undef ECOS_RISCV_INLINE
#endif
