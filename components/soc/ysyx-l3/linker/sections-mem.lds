ENTRY(_start)

MEMORY {
    mem (rwx) : ORIGIN = 0x80000000, LENGTH = 128M
}

PHDRS {
    code PT_LOAD;
    data PT_LOAD;
}

SECTIONS {
    . = ORIGIN(mem);
    .text : ALIGN(8) {
        KEEP(*(.text.startup))
        *(.text .text.*)
    } > mem :code
    .rodata : ALIGN(8) {
        *(.rodata .rodata.*)
        *(.srodata .srodata.*)
    } > mem
    _sidata = LOADADDR(.data);
    .data : ALIGN(8) {
        _sdata = .;
        *(.data .data.*)
        *(.sdata .sdata.*)
        . = ALIGN(8);
        _edata = .;
    } > mem :data
    .bss (NOLOAD) : ALIGN(8) {
        _sbss = .;
        *(.bss .bss.*)
        *(.sbss .sbss.*)
        *(COMMON)
        . = ALIGN(8);
        _ebss = .;
    } > mem :data
    . = ALIGN(16);
    _heap_start = .;
    _stack_pointer = ORIGIN(mem) + LENGTH(mem) - 16;
}
