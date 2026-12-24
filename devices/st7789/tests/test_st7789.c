#include "ecos/driver/timer.h"

#include <assert.h>
#include <stddef.h>

#ifdef TEST_ST7735
#include "ecos/device/st7735.h"
static ecos_st7735_t display = { ECOS_ST7735_CONFIG_DEFAULT, 1u };
#define panel_fill ecos_st7735_fill
#else
#include "ecos/device/st7789.h"
static ecos_st7789_t display = { ECOS_ST7789_CONFIG_DEFAULT, 1u };
#define panel_fill ecos_st7789_fill
#endif

#define PACKED_COLOR 0x1234ABCDu

static ecos_gpio_level_t dc;
static int writing_pixels;
static unsigned width;
static unsigned pixel_count;
static unsigned pixel_calls;
static unsigned gpio_calls;
static unsigned qspi_calls;
static unsigned fail_call;
static ecos_err_t data_mode_result;

/* Some host linkers retain the unused panel initialization functions. */
ecos_err_t ecos_qspi_init(ecos_qspi_id_t qspi, const ecos_qspi_config_t *config)
{
    (void)qspi;
    (void)config;
    return ECOS_ERR_UNSUPPORTED;
}

ecos_err_t ecos_qspi_deinit(ecos_qspi_id_t qspi)
{
    (void)qspi;
    return ECOS_ERR_UNSUPPORTED;
}

ecos_err_t ecos_timer_delay_ms(ecos_timer_id_t timer, uint32_t duration_ms)
{
    (void)timer;
    (void)duration_ms;
    return ECOS_ERR_UNSUPPORTED;
}

ecos_err_t ecos_gpio_configure(ecos_gpio_port_t port, uint8_t pin,
                               const ecos_gpio_config_t *config)
{
    (void)port;
    (void)pin;
    (void)config;
    return ECOS_ERR_UNSUPPORTED;
}

static void prepare(unsigned row_width, ecos_qspi_cs_t cs)
{
    display.config.chip_select = cs;
    width = row_width;
    writing_pixels = 0;
    pixel_count = 0u;
    pixel_calls = 0u;
    fail_call = 0u;
    data_mode_result = ECOS_OK;
}

ecos_err_t ecos_gpio_set_level(ecos_gpio_port_t port, uint8_t pin,
                               ecos_gpio_level_t level)
{
    assert(port == display.config.dc_port && pin == display.config.dc_pin);
    ++gpio_calls;
    dc = level;
    return writing_pixels ? data_mode_result : ECOS_OK;
}

ecos_err_t ecos_qspi_write_8_cs(ecos_qspi_id_t qspi, uint8_t command,
                                ecos_qspi_cs_t cs)
{
    ++qspi_calls;
    assert(qspi == display.config.qspi && cs == display.config.chip_select);
    assert(dc == ECOS_GPIO_LEVEL_LOW && !writing_pixels);
    if (command == 0x2Cu)
        writing_pixels = 1;
    return ECOS_OK;
}

static void check_pixel(uint16_t pixel)
{
    unsigned column = pixel_count % width;
    assert(pixel == ((column & 1u) == 0u ? 0x1234u : 0xABCDu));
    ++pixel_count;
}

ecos_err_t ecos_qspi_write_16_cs(ecos_qspi_id_t qspi, uint16_t data,
                                 ecos_qspi_cs_t cs)
{
    ++qspi_calls;
    assert(qspi == display.config.qspi && cs == display.config.chip_select);
    assert(dc == ECOS_GPIO_LEVEL_HIGH);
    if (writing_pixels) {
        if (++pixel_calls == fail_call)
            return ECOS_ERR_UNSUPPORTED;
        check_pixel(data);
    }
    return ECOS_OK;
}

static ecos_err_t check_words(ecos_qspi_id_t qspi, ecos_qspi_cs_t cs,
                               const uint32_t *words, size_t count)
{
    ++qspi_calls;
    assert(qspi == display.config.qspi && cs == display.config.chip_select);
    assert(dc == ECOS_GPIO_LEVEL_HIGH && writing_pixels);
    if (++pixel_calls == fail_call)
        return ECOS_ERR_UNSUPPORTED;
    for (size_t i = 0u; i < count; ++i) {
        check_pixel((uint16_t)(words[i] >> 16));
        check_pixel((uint16_t)words[i]);
    }
    return ECOS_OK;
}

ecos_err_t ecos_qspi_write_32_cs(ecos_qspi_id_t qspi, uint32_t data,
                                 ecos_qspi_cs_t cs)
{
    return check_words(qspi, cs, &data, 1u);
}

ecos_err_t ecos_qspi_write_32x8_cs(
    ecos_qspi_id_t qspi, uint32_t d1, uint32_t d2, uint32_t d3, uint32_t d4,
    uint32_t d5, uint32_t d6, uint32_t d7, uint32_t d8, ecos_qspi_cs_t cs)
{
    const uint32_t words[] = { d1, d2, d3, d4, d5, d6, d7, d8 };
    return check_words(qspi, cs, words, 8u);
}

ecos_err_t ecos_qspi_write_32x32_cs(
    ecos_qspi_id_t qspi, uint32_t d1, uint32_t d2, uint32_t d3, uint32_t d4,
    uint32_t d5, uint32_t d6, uint32_t d7, uint32_t d8,
    uint32_t d9, uint32_t d10, uint32_t d11, uint32_t d12,
    uint32_t d13, uint32_t d14, uint32_t d15, uint32_t d16,
    uint32_t d17, uint32_t d18, uint32_t d19, uint32_t d20,
    uint32_t d21, uint32_t d22, uint32_t d23, uint32_t d24,
    uint32_t d25, uint32_t d26, uint32_t d27, uint32_t d28,
    uint32_t d29, uint32_t d30, uint32_t d31, uint32_t d32, ecos_qspi_cs_t cs)
{
    const uint32_t words[] = {
        d1, d2, d3, d4, d5, d6, d7, d8,
        d9, d10, d11, d12, d13, d14, d15, d16,
        d17, d18, d19, d20, d21, d22, d23, d24,
        d25, d26, d27, d28, d29, d30, d31, d32,
    };
    return check_words(qspi, cs, words, 32u);
}

static void check_fill(uint16_t columns, uint16_t rows, ecos_qspi_cs_t cs)
{
    prepare(columns, cs);
    assert(panel_fill(&display, 0u, 0u, columns, rows, PACKED_COLOR) == ECOS_OK);
    assert(pixel_count == (unsigned)columns * rows);
}

int main(void)
{
    /* One window and one 64-pixel burst per tile in the donut example. */
    for (unsigned tile = 0u; tile < 256u; ++tile) {
        check_fill(8u, 8u, ECOS_QSPI_CS_0);
        assert(pixel_calls == 1u);
    }
    assert(gpio_calls == 2048u && qspi_calls == 2048u);

    gpio_calls = 0u;
    check_fill(128u, 128u, ECOS_QSPI_CS_0);
    assert(pixel_calls == 256u && gpio_calls == 8u);
#ifndef TEST_ST7735
    check_fill(240u, 240u, ECOS_QSPI_CS_0);
    assert(pixel_calls == 900u);
#endif
    check_fill(120u, 120u, ECOS_QSPI_CS_1);
    assert(pixel_calls == 225u);
    for (uint16_t columns = 1u; columns <= display.config.width; ++columns)
        check_fill(columns, 3u, ECOS_QSPI_CS_1);

    /* 83 pixels exercise a 64-pixel burst and 16-, 2- and 1-pixel tails. */
    for (unsigned call = 1u; call <= 4u; ++call) {
        prepare(83u, ECOS_QSPI_CS_1);
        fail_call = call;
        assert(panel_fill(&display, 1u, 1u, 83u, 2u, PACKED_COLOR)
               == ECOS_ERR_UNSUPPORTED);
        assert(pixel_calls == call);
    }
    prepare(1u, ECOS_QSPI_CS_0);
    assert(panel_fill(&display, 0u, 0u, 0u, 1u, PACKED_COLOR)
           == ECOS_ERR_INVALID_ARGUMENT);
    assert(!writing_pixels && pixel_calls == 0u);
    data_mode_result = ECOS_ERR_IO;
    assert(panel_fill(&display, 0u, 0u, 1u, 1u, PACKED_COLOR) == ECOS_ERR_IO);
    assert(pixel_calls == 0u);
    return 0;
}
