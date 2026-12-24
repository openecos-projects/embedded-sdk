#include "ecos/hal/sdram.h"
#include "cl1_2606_transfer.h"

#include <stdint.h>

/* x16、四个 bank、CL3，模式寄存器地址 0x80033000 选择顺序 burst 8。 */
#define SDRAM_CONTROL_NORMAL    0x01F8000Au
#define SDRAM_COMMAND_NOP       3u
#define SDRAM_COMMAND_PRECHARGE 1u
#define SDRAM_COMMAND_MODE      2u
#define SDRAM_COMMAND_MASK      0x0fu
#define SDRAM_ENGINE_BUSY       (1u << 5)
#define SDRAM_TIMEOUT_TICKS     (CL1_2606_CLINT_MTIME_FREQ_HZ / 500u)

static ecos_err_t sdram_write(volatile uint32_t *reg, uint32_t value,
                              uint32_t mask)
{
    *reg = value;
    __asm__ volatile("fence iorw, iorw" ::: "memory");
    return (*reg & mask) == value ? ECOS_OK : ECOS_ERR_IO;
}

/* CLINT 独立于 HCLK。上限同时防止控制器忙和时基停走导致启动挂起。 */
static ecos_err_t sdram_wait(uint32_t delay_us, bool wait_idle)
{
    uint32_t start = REG_CLINT_MTIME_LOW;
    uint32_t ticks = delay_us * (CL1_2606_CLINT_MTIME_FREQ_HZ / 1000u) / 1000u;

    for (uint32_t remaining = 1000000u; remaining != 0u; --remaining) {
        uint32_t elapsed = REG_CLINT_MTIME_LOW - start;

        if (elapsed > ticks &&
            (!wait_idle || !(REG_SDRAM_COMMAND & SDRAM_ENGINE_BUSY)))
            return ECOS_OK;
        if (elapsed >= SDRAM_TIMEOUT_TICKS)
            break;
    }
    return ECOS_ERR_TIMEOUT;
}

/* A timed-out final command can leave the programmed values in place while
 * EngineBusy is still asserted. Never publish the heap based on those alone. */
static ecos_err_t sdram_check_ready(uint32_t refresh)
{
    ECOS_RETURN_ON_ERROR(sdram_wait(0u, true));
    if (REG_SDRAM_CONTROL != SDRAM_CONTROL_NORMAL || REG_SDRAM_REFRESH != refresh ||
        (REG_SDRAM_COMMAND & (SDRAM_COMMAND_MASK | SDRAM_ENGINE_BUSY)))
        return ECOS_ERR_INVALID_STATE;
    return ECOS_OK;
}

ecos_err_t hal_sdram_init(void)
{
    uint32_t hclk = cl1_2606_clock_hz(REG_CRU_CLK_STATUS & (1u << 8),
                                      REG_CRU_CLK_DIV0 >> 16);
    /* 刷新间隔取 6 us，给 7.8125 us 的上限留出仲裁余量。 */
    uint32_t refresh = hclk / 1000u * 6u / 1000u;

    /* tRFC 固定为 7 拍，器件要求至少 60 ns。 */
    if (hclk < 19000000u || hclk > 116666666u)
        return ECOS_ERR_UNSUPPORTED;
    if (REG_SDRAM_CONTROL == SDRAM_CONTROL_NORMAL &&
        (REG_SDRAM_COMMAND & SDRAM_COMMAND_MASK) == 0u)
        return sdram_check_ready(refresh);

    /* 先清理缓存，保证后续模式寄存器读到达控制器。 */
    cl1_dma_sync();
    ECOS_RETURN_ON_ERROR(sdram_wait(0u, true));
    ECOS_RETURN_ON_ERROR(sdram_write(&REG_SDRAM_CONTROL, SDRAM_CONTROL_NORMAL,
                                     UINT32_MAX));
    ECOS_RETURN_ON_ERROR(sdram_write(&REG_SDRAM_COMMAND, SDRAM_COMMAND_NOP,
                                     SDRAM_COMMAND_MASK));
    ECOS_RETURN_ON_ERROR(sdram_wait(200u, false));
    ECOS_RETURN_ON_ERROR(sdram_write(&REG_SDRAM_COMMAND, SDRAM_COMMAND_PRECHARGE,
                                     SDRAM_COMMAND_MASK));
    ECOS_RETURN_ON_ERROR(sdram_wait(2u, true));

    /* 先按 2 us 快速刷新至少八次，再切到正常刷新周期。 */
    ECOS_RETURN_ON_ERROR(sdram_write(&REG_SDRAM_REFRESH, hclk / 500000u,
                                     UINT32_MAX));
    ECOS_RETURN_ON_ERROR(sdram_wait(80u, true));
    ECOS_RETURN_ON_ERROR(sdram_write(&REG_SDRAM_REFRESH, refresh, UINT32_MAX));
    ECOS_RETURN_ON_ERROR(sdram_wait(0u, true));
    ECOS_RETURN_ON_ERROR(sdram_write(&REG_SDRAM_COMMAND, SDRAM_COMMAND_MODE,
                                     SDRAM_COMMAND_MASK));
    (void)REG_SDRAM_MODE_ACCESS;
    __asm__ volatile("fence iorw, iorw" ::: "memory");
    ECOS_RETURN_ON_ERROR(sdram_wait(0u, true));
    ECOS_RETURN_ON_ERROR(sdram_wait(2u, false));
    ECOS_RETURN_ON_ERROR(sdram_write(&REG_SDRAM_COMMAND, 0u, SDRAM_COMMAND_MASK));
    return sdram_check_ready(refresh);
}
