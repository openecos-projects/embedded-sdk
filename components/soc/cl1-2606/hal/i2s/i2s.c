#include "ecos/cl1_2606/i2s.h"
#include "cl1_2606_transfer.h"
#include <limits.h>

#define I2S(off) CL1_2606_MMIO32(CL1_2606_I2S_BASE_ADDR + (off))
#define IER I2S(0)
#define IRER I2S(4)
#define ITER I2S(8)
#define CER I2S(0x0c)
#define LEFT I2S(0x20)
#define RIGHT I2S(0x24)
#define ISR I2S(0x38)
#define DMACR I2S(0x200)

static unsigned enabled, dma;
static bool running;

static void disable(void)
{
    CER = 0;
    ITER = IRER = 0;
    IER = 0;
    DMACR = 0;
    I2S(0x28) = I2S(0x2c) = 0;
    I2S(0x14) = I2S(0x18) = 1;
    (void)I2S(0x40); /* clear overrun latches */
    (void)I2S(0x44);
    running = false;
    dma = 0;
}

ecos_err_t cl1_i2s_init(unsigned directions, uint32_t max_rate_hz, uint32_t *rate_hz)
{
    if (!directions || directions > 3 || !rate_hz || !max_rate_hz || max_rate_hz > UINT32_MAX / 32u)
        return ECOS_ERR_INVALID_ARGUMENT;
    if (enabled) return ECOS_ERR_BUSY;
    disable();
    uint32_t bclk = 0;
    ECOS_RETURN_ON_ERROR(cl1_aux_clock(false, max_rate_hz * 32u, &bclk));
    *rate_hz = bclk / 32u;
    I2S(0x10) = 0; /* 16 clocks per word, no gated bits */
    I2S(0x30) = I2S(0x34) = 2; /* 16-bit samples */
    I2S(0x3c) = 0x73u;
    I2S(0x48) = 0; /* RX available at one frame */
    I2S(0x4c) = 63; /* TX watermark, not a FIFO level register */
    I2S(0x28) = IRER = !!(directions & CL1_I2S_RX);
    I2S(0x2c) = ITER = !!(directions & CL1_I2S_TX);
    IER = 1;
    enabled = directions;
    return ECOS_OK;
}

ecos_err_t cl1_i2s_start(void)
{
    if (!enabled) return ECOS_ERR_NOT_INITIALIZED;
    if (running) return ECOS_ERR_BUSY;
    CER = 1;
    running = true;
    return ECOS_OK;
}

ecos_err_t cl1_i2s_stop(void)
{
    if (!enabled) return ECOS_ERR_NOT_INITIALIZED;
    CER = 0;
    running = false;
    return ECOS_OK;
}

ecos_err_t cl1_i2s_deinit(void)
{
    if (enabled) {
        disable();
        enabled = 0;
    }
    /* Also retry a failed release after the peripheral was stopped. */
    return cl1_aux_release(false);
}

ecos_err_t cl1_i2s_set_dma(unsigned directions)
{
    if (!enabled) return ECOS_ERR_NOT_INITIALIZED;
    if (directions & ~enabled) return ECOS_ERR_INVALID_ARGUMENT;
    if (running) return ECOS_ERR_BUSY;
    DMACR = (directions & CL1_I2S_TX ? 0x100u : 0u) | (directions & CL1_I2S_RX ? 1u : 0u);
    dma = directions;
    return ECOS_OK;
}

static int move(cl1_i2s_frame_t *rx, const cl1_i2s_frame_t *tx, size_t count)
{
    if ((!rx && !tx) || !count || count > INT_MAX) return ECOS_ERR_INVALID_ARGUMENT;
    unsigned dir = rx ? CL1_I2S_RX : CL1_I2S_TX;
    if (!(enabled & dir)) return ECOS_ERR_NOT_INITIALIZED;
    if (dma & dir) return ECOS_ERR_BUSY;
    if (rx && !running) return ECOS_ERR_INVALID_STATE;
    for (size_t n = 0; n < count; ++n) {
        uint32_t start = REG_CLINT_MTIME_LOW;
        for (;;) {
            uint32_t status = ISR;
            if (status & (rx ? 2u : 0x20u)) {
                (void)I2S(rx ? 0x40 : 0x44);
                return n ? (int)n : ECOS_ERR_IO;
            }
            if (status & (rx ? 1u : 0x10u)) break;
            if (!running || cl1_elapsed_ms(start, 100))
                return n ? (int)n : running ? ECOS_ERR_TIMEOUT : ECOS_ERR_BUSY;
        }
        if (rx) {
            rx[n].left = (int16_t)LEFT;
            rx[n].right = (int16_t)RIGHT;
        } else {
            LEFT = (uint16_t)tx[n].left;
            RIGHT = (uint16_t)tx[n].right;
        }
    }
    return (int)count;
}

int cl1_i2s_write(const cl1_i2s_frame_t *frames, size_t count)
{
    return move(NULL, frames, count);
}

int cl1_i2s_read(cl1_i2s_frame_t *frames, size_t count)
{
    return move(frames, NULL, count);
}
