ENTRY(_start)

MEMORY {
    flash : ORIGIN = 0x30000000, LENGTH = 16M,
    psram : ORIGIN = 0xC0000000, LENGTH = 8M
}

/* Keep ELF permissions independent of alignment gaps between sections. */
PHDRS {
    boot PT_LOAD FLAGS(5);
    code PT_LOAD FLAGS(5);
    consts PT_LOAD FLAGS(4);
    ram PT_LOAD FLAGS(6);
    stack PT_GNU_STACK FLAGS(6);
}

SECTIONS {
    . = ORIGIN(flash);

    .fsbl : ALIGN(4) {
        KEEP(*(entry))
        KEEP(*(entry.boot))
    } > flash :boot

    /* LOADADDR 获取加载地址 */
    _ssbl_start = LOADADDR(.ssbl);
    .ssbl : ALIGN(4) {
        _ssbl_op = .;
        KEEP(*(ssbl.boot))
        KEEP(*(ssbl*))
        . = ALIGN(4);
        _ssbl_ed = .;
    } > psram AT> flash :code

    _text_start = LOADADDR(.text);
    /* Keep any main alignment padding in both the PSRAM and Flash layouts. */
    .text : ALIGN_WITH_INPUT {
        _text_op = .;
        KEEP(*(.text.startup.main))
        KEEP(*(.text.main))
        *(.text .text.*)
        . = ALIGN(4);
        _text_ed = .;
    } > psram AT> flash :code
    ASSERT(_text_op == main, "PSRAM entry must point to main")

    _rodata_start = LOADADDR(.rodata);
    .rodata : ALIGN(4) {
        _rodata_op = .;
        *(.rodata .rodata.*)
        *(.srodata .srodata.*)
        *(.eh_frame*)
        . = ALIGN(4);
        _rodata_ed = .;
    } > psram AT> flash :consts

    _data_start = LOADADDR(.data);
    .data : ALIGN(4) {
        _data_op = .;
        _sdata = .;
        *(.data .data.*)
        *(.sdata .sdata.*)
        . = ALIGN(4);
        _edata = .;
        _data_ed = .;
    } > psram AT> flash :ram
    _sidata = _data_start;

    /* Match the RW segment's VMA/LMA delta even for over-aligned BSS. */
    .bss (NOLOAD) : AT(LOADADDR(.data) + (ADDR(.bss) - ADDR(.data))) ALIGN(4) {
        _bss_op = .;
        _sbss = .;
        *(.bss .bss.*)
        *(.sbss .sbss.*)
        *(COMMON)
        . = ALIGN(4);
        _ebss = .;
        _bss_ed = .;
    } > psram :ram

    /* Reserve PSRAM without extending any file-backed load segment. */
    _stack_size = 0x100000;
    .stack (NOLOAD) : ALIGN(0x1000) {
        _stack_bottom = .;
        _stack_top = .; /* Historical alias for the low address. */
        . += _stack_size;
        _stack_pointer = .;
    } > psram :NONE

    _heap_start = ALIGN(0x1000);
    _heap_end = ORIGIN(psram) + LENGTH(psram);
    _heap_size = _heap_end - _heap_start;
}

ASSERT(_start == ORIGIN(flash), "FSBL must start at Flash origin")
ASSERT(_ssbl_op == ORIGIN(psram) && _ssbl_op == _second_bootloader,
       "SSBL must start at PSRAM origin")
ASSERT((_ssbl_start | _ssbl_op | _text_start | _text_op |
        _rodata_start | _rodata_op | _data_start | _data_op | _bss_op) % 4 == 0,
       "Bootloader copy and zero addresses must be word aligned")
ASSERT(LOADADDR(.data) + SIZEOF(.data) <= ORIGIN(flash) + LENGTH(flash),
       "Flash image exceeds Flash capacity")
ASSERT(_bss_ed <= _stack_bottom, "BSS overlaps stack")
ASSERT(_stack_pointer % 16 == 0, "Stack pointer must be 16-byte aligned")
ASSERT(_heap_start <= _heap_end, "Data and stack exceed PSRAM capacity")
