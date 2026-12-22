#ifndef CL1_2606_TRANSFER_H
#define CL1_2606_TRANSFER_H

#include "cl1_2606_soc.h"
#include "ecos/error.h"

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

/* Only call with the peripheral stopped. Do not retune the shared PLL here. */
static inline ecos_err_t cl1_aux_clock(bool sd, uint32_t limit, uint32_t *actual)
{
    uint32_t sel = sd ? 1u << 16 : 1u << 8;
    unsigned shift = sd ? 24 : 16;
    volatile uint32_t *divreg = sd ? &REG_CRU_CLK_DIV1 : &REG_CRU_CLK_DIV2;
    uint32_t src = cl1_2606_pll_hz();
    uint32_t div = 0;
    if (!limit)
        return ECOS_ERR_INVALID_ARGUMENT;
    if (limit < CL1_2606_OSC_HZ) {
        if (!src || (REG_CRU_RESET_STATUS & (1u << 7)))
            return ECOS_ERR_INVALID_STATE;
        uint32_t start = REG_CLINT_MTIME_LOW;
        while (!(REG_CRU_PLL_STATUS & 4u))
            if (cl1_elapsed_ms(start, 20)) return ECOS_ERR_TIMEOUT;
        div = ((src - 1u) / limit + 2u) & ~1u;
        if (!div || div > 254u)
            return ECOS_ERR_UNSUPPORTED;
    }
    REG_CRU_CLK_CTRL1 = REG_CRU_CLK_STATUS1 | sel;
    uint32_t start = REG_CLINT_MTIME_LOW;
    while (REG_CLINT_MTIME_LOW - start < 16u) {}
    if (div) {
        *divreg = (*divreg & ~(0xffu << shift)) | (div << shift);
        REG_CRU_CLK_CTRL1 = REG_CRU_CLK_STATUS1 & ~sel;
        start = REG_CLINT_MTIME_LOW;
        while (REG_CLINT_MTIME_LOW - start < 64u) {}
    }
    *actual = cl1_2606_clock_hz(REG_CRU_CLK_STATUS1 & sel, *divreg >> shift);
    return *actual && *actual <= limit ? ECOS_OK : ECOS_ERR_INVALID_STATE;
}
#endif
