.section .text.start, "ax"
.globl _start
.type _start, @function

_start:
    csrci mstatus, 8
    csrw mie, zero
    mv s0, zero
    la sp, _stack_pointer

    la t0, _data_load
    la t1, _data_start
    la t2, _data_end
.Lcopy_data:
    bgeu t1, t2, .Lcopy_isram_text_start
    lw t3, 0(t0)
    sw t3, 0(t1)
    addi t0, t0, 4
    addi t1, t1, 4
    j .Lcopy_data

.Lcopy_isram_text_start:
    la t0, _isram_text_load
    la t1, _isram_text_start
    la t2, _isram_text_end
.Lcopy_isram_text:
    bgeu t1, t2, .Lclear_bss_start
    lw t3, 0(t0)
    sw t3, 0(t1)
    addi t0, t0, 4
    addi t1, t1, 4
    j .Lcopy_isram_text

.Lclear_bss_start:
    la t1, _bss_start
    la t2, _bss_end
.Lclear_bss:
    bgeu t1, t2, .Lc_runtime_ready
    sw zero, 0(t1)
    addi t1, t1, 4
    j .Lclear_bss

.Lc_runtime_ready:
    fence rw, rw
    fence.i
    call ecos_soc_early_init
    call main

.Lhalt:
    j .Lhalt

.size _start, . - _start
