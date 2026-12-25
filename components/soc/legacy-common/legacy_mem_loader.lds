ENTRY(_start)

MEMORY {
    flash (rx) : ORIGIN = 0x30000000, LENGTH = 16M
    mem (rw) : ORIGIN = 0x80000000, LENGTH = 128M
}

SECTIONS {
    .text : ALIGN(4) {
        KEEP(*(entry))
        *(.text .text.*)
    } > flash

    .rodata : ALIGN(4) {
        *(.rodata .rodata.*)
    } > flash

    .data : ALIGN(4) {
        *(.data .data.*)
    } > flash

    .bss (NOLOAD) : ALIGN(4) {
        *(.bss .bss.*)
        *(.sbss .sbss.*)
        *(COMMON)
    } > flash

    /* Share the payload stack after the one-way jump to its reset entry.
     * Even a full Flash image cannot overwrite the live loader stack. */
    _loader_stack_pointer = ORIGIN(mem) + LENGTH(mem) - 16;
    ASSERT(ORIGIN(mem) + LENGTH(flash) <= _loader_stack_pointer - 0x4000,
           "MEM payload overlaps loader stack")
}
