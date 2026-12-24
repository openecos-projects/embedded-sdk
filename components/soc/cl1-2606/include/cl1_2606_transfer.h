#ifndef CL1_2606_TRANSFER_H
#define CL1_2606_TRANSFER_H

#include "cl1_2606_soc.h"
#include "ecos/error.h"

#ifdef CONFIG_BOARD_SD_IDENT_HZ
#define CL1_2606_SD_IDENT_HZ CONFIG_BOARD_SD_IDENT_HZ
#else
#define CL1_2606_SD_IDENT_HZ 400000u
#endif

/* The NIC decode windows are larger than the physical RAMs. */
static inline bool cl1_dma_ram(uintptr_t addr, uint32_t bytes)
{
    return bytes && bytes <= CL1_2606_DSRAM_SIZE_BYTES && !(addr & 3u) &&
        (addr - CL1_2606_DSRAM_BASE_ADDR <= CL1_2606_DSRAM_SIZE_BYTES - bytes ||
         addr - CL1_2606_ISRAM_BASE_ADDR <= CL1_2606_ISRAM_SIZE_BYTES - bytes);
}

static inline void cl1_dma_sync(void)
{
    /* CL1 Syn_fence: fence.i cleans D-cache; fence invalidates it. */
    __asm__ volatile("fence.i\n\tfence iorw, iorw" ::: "memory");
}

static inline bool cl1_elapsed_ms(uint32_t start, uint32_t ms)
{
    return REG_CLINT_MTIME_LOW - start >= ms * (CL1_2606_CLINT_MTIME_FREQ_HZ / 1000u);
}

/* Both clients stop their peripheral before changing its clock. */
ecos_err_t cl1_aux_clock(bool sd, uint32_t limit, uint32_t *actual);
/* Idempotent. A failed restore retains ownership for a subsequent retry. */
ecos_err_t cl1_aux_release(bool sd);
#endif
