#include "ecos/arch/riscv_context.h"

/* PFIC mtvec MODE=1 uses 60 fixed four-byte jump slots. Hardware stacking
 * and nesting are disabled in hal_interrupt_init. */
.section .text.ch32v103_vectors, "ax", @progbits
.balign 256
.option push
.option norvc
.option norelax
.globl ecos_ch32v103_vector_table
.type ecos_ch32v103_vector_table, @function
ecos_ch32v103_vector_table:
    .rept 60
    j ecos_ch32v103_trap_entry
    .endr
.globl ecos_ch32v103_vector_table_end
ecos_ch32v103_vector_table_end:
.size ecos_ch32v103_vector_table, . - ecos_ch32v103_vector_table

.section .text.ch32v103_trap, "ax", @progbits
.balign 4
.globl ecos_ch32v103_trap_entry
.type ecos_ch32v103_trap_entry, @function
ecos_ch32v103_trap_entry:
    ecos_machine_trap ecos_ch32v103_trap_handler, 1
.globl ecos_ch32v103_trap_entry_end
ecos_ch32v103_trap_entry_end:
.size ecos_ch32v103_trap_entry, . - ecos_ch32v103_trap_entry
.option pop

.section .note.GNU-stack, "", @progbits
