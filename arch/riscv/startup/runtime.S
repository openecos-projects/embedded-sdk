/* Enter once after the Target has prepared memory and the current stack.
 * A loader compiled for ILP32E may leave sp aligned to only four bytes.
 * This non-returning handoff needs no frame and preserves 16-byte alignment
 * at both C calls, including when the init hook is overridden. */
.section .text.ecos_runtime_entry, "ax", @progbits
.balign 4
.globl ecos_runtime_entry
.type ecos_runtime_entry, @function
ecos_runtime_entry:
    andi sp, sp, -16
    call ecos_runtime_before_main
    bnez a0, .Lfailed
    call main
    tail ecos_runtime_main_returned
.Lfailed:
    tail ecos_runtime_init_failed
.size ecos_runtime_entry, . - ecos_runtime_entry
