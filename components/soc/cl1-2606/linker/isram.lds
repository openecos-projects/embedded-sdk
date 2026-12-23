OUTPUT_ARCH(riscv)
ENTRY(_start)

MEMORY
{
    isram (rwx) : ORIGIN = 0x01000000, LENGTH = 64K
    dsram (rwx) : ORIGIN = 0x01800000, LENGTH = 64K
}

SECTIONS
{
    .text : ALIGN(4)
    {
        KEEP(*(.text.start))
        *(.text .text.* .isram.text .isram.text.*)
        *(.rodata .rodata.* .srodata .srodata.*)
        . = ALIGN(4);
    } > isram
    _isram_text_load = .;
    _isram_text_start = .;
    _isram_text_end = .;

    .data : ALIGN(4)
    {
        _data_start = .;
        *(.data .data.* .sdata .sdata.*)
        . = ALIGN(4);
        _data_end = .;
    } > dsram AT> isram
    _data_load = LOADADDR(.data);

    .bss (NOLOAD) : ALIGN(4)
    {
        _bss_start = .;
        *(.bss .bss.* .sbss .sbss.*)
        *(COMMON)
        . = ALIGN(4);
        _bss_end = .;
    } > dsram

    _heap_start = ALIGN(16);
    /* Only the RTL fixture reserves its fixed result mailbox. */
    _heap_end = DEFINED(__rtl_mailbox) ? __rtl_mailbox : ORIGIN(dsram) + LENGTH(dsram);
    _stack_top = ORIGIN(isram) + LENGTH(isram);
    _stack_pointer = _stack_top;
    _stack_bottom = _data_load + SIZEOF(.data);
    ASSERT(_stack_bottom <= _stack_top - 0x1000, "ISRAM image leaves less than 4 KiB for stack")
    ASSERT(_heap_start <= _heap_end, "DSRAM overflow")
}
