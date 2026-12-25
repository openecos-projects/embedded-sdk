#include "ecos/arch/riscv_context.h"

.section .text.trap, "ax"
.align 2
.globl ecos_cl1_2512_machine_trap_entry
.type ecos_cl1_2512_machine_trap_entry, @function
ecos_cl1_2512_machine_trap_entry:
    ecos_machine_trap ecos_cl1_2512_machine_trap_handler
.size ecos_cl1_2512_machine_trap_entry, . - ecos_cl1_2512_machine_trap_entry
