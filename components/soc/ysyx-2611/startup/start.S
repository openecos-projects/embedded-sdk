.section entry, "ax"
.option norvc
.option norelax
.globl _start
.type _start, @function

/* PSRAM initializes in hardware. Keep GPIO0[8:0] on FUNC0.
 * XIP needs no CSR, fence.i or extension beyond RV32E. */
_start:
    li t0, 0x10100000
    lw t1, 0x20(t0)
    li t2, -512
    and t1, t1, t2
    sw t1, 0x20(t0)
    lw t1, 0x1c(t0)
    ori t1, t1, 0x1ff
    sw t1, 0x1c(t0)
    la gp, __global_pointer$
    la sp, _stack_pointer
    la t0, _sidata
    la t1, _sdata
    la t2, _edata
1:
    bgeu t1, t2, 2f
    lw a0, 0(t0)
    sw a0, 0(t1)
    addi t0, t0, 4
    addi t1, t1, 4
    j 1b
2:
    la t1, _sbss
    la t2, _ebss
3:
    bgeu t1, t2, 4f
    sw zero, 0(t1)
    addi t1, t1, 4
    j 3b
4:
    tail ecos_runtime_entry
.size _start, . - _start
