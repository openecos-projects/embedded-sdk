#ifndef ECOS_ARCH_RISCV_CONTEXT_H
#define ECOS_ARCH_RISCV_CONTEXT_H

/* Integer machine trap ABI. x0 is constant, x2 is the end of the frame. */
#if !defined(__riscv) || (__riscv_xlen != 32 && __riscv_xlen != 64)
#error "RISC-V trap frames require RV32 or RV64"
#endif
#if defined(__riscv_e) || defined(__riscv_32e)
#define ECOS_RISCV_SAVED_GPRS 14
#else
#define ECOS_RISCV_SAVED_GPRS 30
#endif
#define ECOS_RISCV_SLOT_BYTES (__riscv_xlen / 8)
#define ECOS_RISCV_FRAME_BYTES (((ECOS_RISCV_SAVED_GPRS + 4) * ECOS_RISCV_SLOT_BYTES + 15) & ~15)

#ifdef __ASSEMBLER__
#ifndef __riscv_zicsr
#error "Machine trap entry requires Zicsr"
#endif
#if __riscv_xlen == 64
#define ECOS_TRAP_STORE sd
#define ECOS_TRAP_LOAD ld
#else
#define ECOS_TRAP_STORE sw
#define ECOS_TRAP_LOAD lw
#endif

.macro ecos_trap_gprs op
    \op x1, 0(sp)
    .irp n,3,4,5,6,7,8,9,10,11,12,13,14,15
        \op x\n, (\n - 2) * ECOS_RISCV_SLOT_BYTES(sp)
    .endr
#if ECOS_RISCV_SAVED_GPRS == 30
    .irp n,16,17,18,19,20,21,22,23,24,25,26,27,28,29,30,31
        \op x\n, (\n - 2) * ECOS_RISCV_SLOT_BYTES(sp)
    .endr
#endif
.endm

/* Pass cause, PC, optional trap value and the borrowed frame in a0..a3. */
.macro ecos_machine_trap handler, read_mtval=0
    addi sp, sp, -ECOS_RISCV_FRAME_BYTES
    ecos_trap_gprs ECOS_TRAP_STORE
    csrr a1, mepc
    ECOS_TRAP_STORE a1, ECOS_RISCV_SAVED_GPRS * ECOS_RISCV_SLOT_BYTES(sp)
    csrr t0, mstatus
    ECOS_TRAP_STORE t0, (ECOS_RISCV_SAVED_GPRS + 1) * ECOS_RISCV_SLOT_BYTES(sp)
    csrr a0, mcause
    ECOS_TRAP_STORE a0, (ECOS_RISCV_SAVED_GPRS + 2) * ECOS_RISCV_SLOT_BYTES(sp)
    .if \read_mtval
        csrr a2, mtval
    .else
        li a2, 0
    .endif
    ECOS_TRAP_STORE a2, (ECOS_RISCV_SAVED_GPRS + 3) * ECOS_RISCV_SLOT_BYTES(sp)
    mv a3, sp
    call \handler
    ECOS_TRAP_LOAD t0, ECOS_RISCV_SAVED_GPRS * ECOS_RISCV_SLOT_BYTES(sp)
    csrw mepc, t0
    ECOS_TRAP_LOAD t0, (ECOS_RISCV_SAVED_GPRS + 1) * ECOS_RISCV_SLOT_BYTES(sp)
    csrw mstatus, t0
    ecos_trap_gprs ECOS_TRAP_LOAD
    addi sp, sp, ECOS_RISCV_FRAME_BYTES
    mret
.endm
#else
#include <stdint.h>

/* Round the size without imposing a stronger stack alignment on ILP32E. */
typedef struct ecos_riscv_trap_frame {
    unsigned long gpr[ECOS_RISCV_SAVED_GPRS];
    unsigned long mepc, mstatus, mcause, mtval;
#if __riscv_xlen == 32
    unsigned long reserved[2];
#endif
} ecos_riscv_trap_frame_t;

#ifdef __cplusplus
extern "C" {
static_assert(sizeof(ecos_riscv_trap_frame_t) == ECOS_RISCV_FRAME_BYTES, "trap ABI");
#else
_Static_assert(sizeof(ecos_riscv_trap_frame_t) == ECOS_RISCV_FRAME_BYTES, "trap ABI");
#endif

/* Published by the interrupt backend only on entry to a non-returning fault hook. */
extern const ecos_riscv_trap_frame_t *volatile ecos_riscv_fault_frame;

static inline uintptr_t ecos_riscv_interrupted_sp(const ecos_riscv_trap_frame_t *frame)
{
    return (uintptr_t)(frame + 1);
}

static inline int ecos_riscv_is_interrupt(unsigned long cause)
{
    return (int)(cause >> (__riscv_xlen - 1));
}

static inline unsigned long ecos_riscv_cause_code(unsigned long cause)
{
    return cause & ~(1UL << (__riscv_xlen - 1));
}
#ifdef __cplusplus
}
#endif
#endif
#endif
