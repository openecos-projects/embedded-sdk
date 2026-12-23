#include "ecos/cl1_2606/mshc.h"
#include "ecos/cl1_2606/i2s.h"
#include "ecos/driver/dma.h"
#include "ecos/driver/interrupt.h"
#include "ecos/driver/spi.h"
#include "ecos/driver/qspi.h"

#if (defined(CL1_SD_MODEL_WRITE_TEST) || defined(CL1_SDIO_MODEL_TEST)) && !defined(CONFIG_CL1_2606_SIM_PLL_PASSTHROUGH)
#error "Card write tests require the Verilator card model configuration"
#endif

#define MAIL(offset) (*(volatile uint32_t *)(0x01803ff0u - (offset)))
#define CHECK(expr) do { MAIL(4) = __LINE__; if (!(expr)) goto fail; } while (0)

static uint32_t tx[256] __attribute__((aligned(16)));
static uint32_t rx[256] __attribute__((aligned(16)));
static volatile unsigned completed;

#ifdef CL1_SPI_LOOPBACK
static int spi_dma_test(void)
{
    /* Test the actual SSI TX/RX handshakes (requests 8/9) with no CPU
     * accesses to DR. The shift-register loopback is already on. */
    volatile uint32_t *ssi = (volatile uint32_t *)0x10040000u;
    ecos_dma_config_t c = ECOS_DMA_CONFIG_DEFAULT;
    c.peripheral_address = 0x10040060u;
    c.memory_width = c.peripheral_width = ECOS_DMA_WIDTH_WORD;
    c.count = 8;
    for (unsigned i = 0; i < c.count; ++i) {
        tx[i] = 0xf0u ^ (i * 31u);
        rx[i] = 0xdeadbeef;
    }
    c.memory_address = (uintptr_t)rx;
    CHECK(ecos_dma_init(0, &c) == ECOS_OK);
    c.direction = ECOS_DMA_DIRECTION_MEMORY_TO_PERIPHERAL;
    c.memory_address = (uintptr_t)tx;
    CHECK(ecos_dma_init(1, &c) == ECOS_OK);
    ssi[2] = 0;
    ssi[0x50/4] = ssi[0x54/4] = 0;
    ssi[0x4c/4] = 3;
    ssi[4] = 1;
    ssi[2] = 1;
    CHECK(ecos_dma_start(0) == ECOS_OK);
    CHECK(ecos_dma_start(1) == ECOS_OK);
    for (unsigned ch = 0; ch < 2; ++ch) {
        uint32_t flags = 0;
        for (unsigned n = 0; n < 256 && !flags; ++n)
            if (ecos_dma_get_flags(ch, &flags)) goto fail;
        CHECK(flags == (ECOS_DMA_FLAG_COMPLETE | ECOS_DMA_FLAG_GLOBAL));
        CHECK(ecos_dma_deinit(ch) == ECOS_OK);
    }
    ssi[2] = 0;
    ssi[0x4c/4] = 0;
    ssi[4] = 0;
    for (unsigned i = 0; i < c.count; ++i) {
        MAIL(12) = rx[i]; MAIL(8) = tx[i];
        CHECK(tx[i] == rx[i]);
        rx[i] = 0;
    }
    return 0;
fail:
    return 1;
}

static int spi_test(void)
{
    const ecos_qspi_config_t q = ECOS_QSPI_CONFIG_DEFAULT;
    ecos_spi_config_t s = ECOS_SPI_CONFIG_DEFAULT;
    const uint8_t out[] = {0x27, 0x55, 0xf0, 0, 0xff};
    uint8_t in[sizeof out];
    CHECK(ecos_qspi_init(0, &q) == ECOS_OK);
    CHECK(ecos_spi_init(0, &s) == ECOS_ERR_BUSY);
    CHECK(ecos_qspi_deinit(0) == ECOS_OK);
    for (unsigned i = 0; i < 4; ++i) {
        s.mode = i;
        s.bit_order = i & 1;
        CHECK(ecos_spi_init(0, &s) == ECOS_OK);
        CHECK(ecos_qspi_init(0, &q) == ECOS_ERR_BUSY);
        /* Enable the SSI shift-register loopback only in this test. */
        volatile uint32_t *ssi = (volatile uint32_t *)0x10040000u;
        ssi[2] = 0;
        ssi[0] |= 1u << 11;
        ssi[2] = 1;
        CHECK(ecos_spi_select(0) == ECOS_OK);
        CHECK(ecos_spi_transfer(0, out, in, sizeof out) == ECOS_OK);
        for (unsigned j = 0; j < sizeof out; ++j) CHECK(in[j] == out[j]);
        if (i == 0 && spi_dma_test()) goto fail;
        CHECK(ecos_spi_deinit(0) == ECOS_OK);
    }
    return 0;
fail:
    return 1;
}
#endif

static void callback(ecos_dma_channel_t channel, uint32_t flags, void *arg)
{
    if (channel == (uintptr_t)arg && (flags & ECOS_DMA_FLAG_COMPLETE))
        completed |= 1u << channel;
}

static int dma_test(void)
{
    CHECK(ecos_dma_get_instance_count() == 4);
    for (unsigned i = 0; i < 128; ++i) tx[i] = 0x80260401u ^ (i * 103u);
    for (unsigned i = 0; i < 4; ++i) {
        ecos_dma_config_t c = ECOS_DMA_CONFIG_DEFAULT;
        c.direction = ECOS_DMA_DIRECTION_MEMORY_TO_MEMORY;
        c.memory_address = (uintptr_t)&rx[32*i];
        c.peripheral_address = (uintptr_t)&tx[32*i];
        c.peripheral_increment = 1;
        c.count = 31;
        c.interrupt_complete = c.interrupt_error = i & 1;
        CHECK(ecos_dma_init(i, &c) == ECOS_ERR_UNSUPPORTED);
        c.memory_width = c.peripheral_width = ECOS_DMA_WIDTH_WORD;
        CHECK(ecos_dma_init(i, &c) == ECOS_OK);
        CHECK(ecos_dma_set_count(i, 32) == ECOS_ERR_UNSUPPORTED);
        if (i & 1) CHECK(ecos_dma_register_callback(i, callback, (void *)(uintptr_t)i, 2) == ECOS_OK);
    }
    ecos_interrupt_global_enable();
    for (unsigned i = 0; i < 4; ++i) CHECK(ecos_dma_start(i) == ECOS_OK);
    for (unsigned i = 0; i < 4; ++i) {
        uint32_t flags = 0;
        for (unsigned poll = 0; poll < 200; ++poll) {
            if (ecos_dma_get_flags(i, &flags)) goto fail;
            if (flags && (!(i & 1) || (completed & (1u << i)))) break;
        }
        CHECK(flags == (ECOS_DMA_FLAG_COMPLETE | ECOS_DMA_FLAG_GLOBAL));
        uint16_t remaining;
        CHECK(ecos_dma_get_count(i, &remaining) == ECOS_OK && remaining == 0);
        CHECK(ecos_dma_clear_flags(i, ECOS_DMA_FLAG_GLOBAL) == ECOS_OK);
        CHECK(ecos_dma_get_flags(i, &flags) == ECOS_OK && !flags);
        CHECK(ecos_dma_get_count(i, &remaining) == ECOS_OK && remaining == 0);
        CHECK(ecos_dma_set_count(i, 8) == ECOS_OK);
        CHECK(ecos_dma_get_count(i, &remaining) == ECOS_OK && remaining == 8);
        CHECK(ecos_dma_deinit(i) == ECOS_OK);
        for (unsigned j = 32*i; j < 32*i+31; ++j) CHECK(rx[j] == tx[j]);
        CHECK(rx[32*i+31] == 0);
    }
    ecos_interrupt_global_disable();
    CHECK(completed == 10);
    return 0;
fail:
    ecos_interrupt_global_disable();
    return 1;
}

static int audio_test(void)
{
    uint32_t rate;
    const cl1_i2s_frame_t samples[] = {
        {0x1020, -0x3040}, {-1, 0x1234}, {0x55aa, -0x55ab}, {0x2606, -2}
    };
    CHECK(cl1_i2s_init(3, 48000, &rate) == ECOS_OK && rate && rate <= 48000);
    CHECK(cl1_i2s_set_dma(CL1_I2S_TX) == ECOS_OK);
    CHECK(cl1_i2s_write(samples, 1) == ECOS_ERR_BUSY);
    CHECK(cl1_i2s_set_dma(0) == ECOS_OK);
    CHECK(cl1_i2s_write(samples, 4) == 4);
    CHECK(cl1_i2s_start() == ECOS_OK);
    CHECK(cl1_i2s_set_dma(0) == ECOS_ERR_BUSY);
#ifdef CL1_I2S_LOOPBACK
    for (unsigned i = 0; i < 4; ++i) {
        cl1_i2s_frame_t frame;
        CHECK(cl1_i2s_read(&frame, 1) == 1);
        MAIL(12) = (uint16_t)frame.left | ((uint32_t)(uint16_t)frame.right << 16);
        MAIL(8) = (uint16_t)samples[i].left | ((uint32_t)(uint16_t)samples[i].right << 16);
        CHECK(frame.left == samples[i].left && frame.right == samples[i].right);
    }
#endif
    CHECK(cl1_i2s_stop() == ECOS_OK);
    CHECK(cl1_i2s_deinit() == ECOS_OK);
    return 0;
fail:
    return 1;
}

int main(void)
{
    MAIL(0) = 0x13579bdf;
#ifdef CL1_SPI_LOOPBACK
    if (spi_test()) goto fail;
#endif
    if (audio_test() || dma_test()) goto fail;
#ifdef CL1_SDIO_MODEL_TEST
    /* Test fixture: one SDIO function, scratch register and a 512-byte window. */
    uint8_t value;
    CHECK(cl1_sdio_init(CONFIG_CL1_2606_OSC_HZ, 1) == ECOS_OK);
    CHECK(cl1_sd_status().io_functions == 1);
    CHECK(cl1_sd_read(0, rx, 1, CL1_SD_PIO) == ECOS_ERR_INVALID_STATE);
    CHECK(cl1_sdio_enable(2, true) == ECOS_ERR_INVALID_ARGUMENT);
    CHECK(cl1_sdio_enable(1, true) == ECOS_OK);
    CHECK(cl1_sdio_writeb(1, 0x12345, 0xa6) == ECOS_OK);
    CHECK(cl1_sdio_readb(1, 0x12345, &value) == ECOS_OK && value == 0xa6);
    CHECK(cl1_sd_set_width(4) == ECOS_OK);
    CHECK(cl1_sdio_read(1, 0x1ffff, true, rx, 2) == ECOS_ERR_INVALID_ARGUMENT);
    for (unsigned j = 0; j < 128; ++j) tx[j] = (j + 1u) * 0x12342606u;
    CHECK(cl1_sdio_write(1, 0x200, true, tx, 512) == ECOS_OK);
    CHECK(cl1_sdio_read(1, 0x200, true, rx, 512) == ECOS_OK);
    for (unsigned j = 0; j < 128; ++j) CHECK(tx[j] == rx[j]);
    CHECK(cl1_sdio_enable(1, false) == ECOS_OK);
    CHECK(cl1_sdio_readb(1, 0x12345, &value) == ECOS_ERR_IO);
    CHECK(!cl1_sd_status().ready && (cl1_sd_status().response & 0x100u));
    CHECK(cl1_sd_deinit() == ECOS_OK);
#elif !defined(CL1_SKIP_SD)
    CHECK(cl1_sd_init(CONFIG_CL1_2606_OSC_HZ, 1) == ECOS_OK);
    CHECK(cl1_sd_read(0, rx, 0, CL1_SD_PIO) == ECOS_ERR_INVALID_ARGUMENT);
    CHECK(cl1_sd_read(0, rx + 1, 1, CL1_SD_SDMA) == ECOS_ERR_INVALID_ARGUMENT);
#ifdef CL1_SD_MODEL_WRITE_TEST
    /* Simulation only. Never enable on a card containing real data. */
    for (unsigned i = 0; i < 4; ++i) {
        unsigned blocks = (i & 1) + 1;
        cl1_sd_mode_t mode = (i == 1 || i == 2) ? CL1_SD_SDMA : CL1_SD_PIO;
        CHECK(cl1_sd_set_width(i < 2 ? 1 : 4) == ECOS_OK);
        for (unsigned j = 0; j < blocks * 128; ++j) {
            tx[j] = (0x26063201u * (j + 1u)) ^ i;
            rx[j] = ~tx[j];
        }
        CHECK(cl1_sd_write(64, tx, blocks, mode) == ECOS_OK);
        CHECK(cl1_sd_read(64, rx, blocks, mode) == ECOS_OK);
        for (unsigned j = 0; j < blocks * 128; ++j) {
            if (tx[j] != rx[j]) { MAIL(12) = rx[j]; MAIL(8) = tx[j]; goto fail; }
        }
    }
#else
    CHECK(cl1_sd_read(0, tx, 1, CL1_SD_PIO) == ECOS_OK);
    CHECK(cl1_sd_set_width(4) == ECOS_OK);
    CHECK(cl1_sd_read(0, rx, 1, CL1_SD_SDMA) == ECOS_OK);
    for (unsigned i = 0; i < 128; ++i) CHECK(tx[i] == rx[i]);
#endif
    CHECK(cl1_sd_deinit() == ECOS_OK);
#endif
    MAIL(0) = 0x5a5ac0de;
    return 0;
fail: ;
    cl1_sd_status_t status = cl1_sd_status();
    MAIL(16) = status.present;
    MAIL(20) = ((uint32_t)status.normal << 16) | status.error;
    MAIL(24) = status.response;
    MAIL(28) = status.command;
    MAIL(0) = 0xdeadc0de;
    return 1;
}
