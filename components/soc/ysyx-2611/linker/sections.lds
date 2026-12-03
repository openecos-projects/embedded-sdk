OUTPUT_ARCH(riscv)
ENTRY(_start)
/* Simulation completion mailbox (ARCHINFO.IDH), used by the smoke firmware. */
PROVIDE(ysyx_2611_sim_result = 0x10006008);

/* First PSRAM chip only. Bus window size is not physical capacity. */
MEMORY {
    flash (rx) : ORIGIN = 0x30000000, LENGTH = 16M
    psram (rw) : ORIGIN = 0x80000000, LENGTH = 8M
}
SECTIONS {
    .text : ALIGN(4) {
        KEEP(*(entry))
        *(.text .text.*)
        *(.rodata .rodata.* .srodata .srodata.*)
        . = ALIGN(4);
    } > flash
    .data : ALIGN(4) {
        _sdata = .;
        __global_pointer$ = . + 0x800;
        *(.data .data.* .sdata .sdata.*)
        . = ALIGN(4);
        _edata = .;
    } > psram AT> flash
    _sidata = LOADADDR(.data);
    .bss (NOLOAD) : ALIGN(4) {
        _sbss = .;
        *(.bss .bss.* .sbss .sbss.*)
        *(COMMON)
        . = ALIGN(4);
        _ebss = .;
    } > psram
    .stack (NOLOAD) : ALIGN(16) {
        _stack_bottom = .;
        . += 16K;
        _stack_pointer = .;
    } > psram
    _heap_start = ALIGN(16);
    _heap_end = ORIGIN(psram) + LENGTH(psram);
    _end = _heap_start;
    end = _end;
    /DISCARD/ : { *(.comment .note* .eh_frame*) }
}
ASSERT(_heap_start < _heap_end, "ECOS2609 data/stack exceeds PSRAM")
