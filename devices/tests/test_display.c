#include "ecos/device/st7735.h"
#include "ecos/device/st7789.h"
#include "ecos/hal/qspi.h"

#include <assert.h>

#ifdef TEST_ST7789
static ecos_st7789_t display = { ECOS_ST7789_CONFIG_DEFAULT, 1 };
#define write_pixels ecos_st7789_write_pixels
#define draw_bitmap ecos_st7789_draw_bitmap
#else
static ecos_st7735_t display = { ECOS_ST7735_CONFIG_DEFAULT, 1 };
#define write_pixels ecos_st7735_write_pixels
#define draw_bitmap ecos_st7735_draw_bitmap
#endif

static ecos_gpio_level_t dc;
static unsigned commands, halfwords, words, bursts;
static uint16_t halves[8];
static uint32_t stream[40];
static int fail;

ecos_err_t ecos_gpio_set_level(ecos_gpio_port_t port, uint8_t pin, ecos_gpio_level_t level)
{
    assert(port == display.config.dc_port && pin == display.config.dc_pin);
    dc = level;
    return ECOS_OK;
}

int hal_qspi_write_8_cs(hal_qspi_port_t port, uint8_t data, hal_qspi_cs_t cs)
{
    static const uint8_t expected[] = {0x2A, 0x2B, 0x2C};
    assert(port == HAL_QSPI_PORT_0 && cs == HAL_QSPI_CS_2 && dc == ECOS_GPIO_LEVEL_LOW);
    assert(commands < 3 && expected[commands] == data);
    ++commands;
    return ECOS_OK;
}

int hal_qspi_write_16_cs(hal_qspi_port_t port, uint16_t data, hal_qspi_cs_t cs)
{
    assert(port == HAL_QSPI_PORT_0 && cs == HAL_QSPI_CS_2 && dc == ECOS_GPIO_LEVEL_HIGH);
    assert(halfwords < 8);
    halves[halfwords++] = data;
    return ECOS_OK;
}

int hal_qspi_write_32_cs(hal_qspi_port_t port, uint32_t data, hal_qspi_cs_t cs)
{
    assert(port == HAL_QSPI_PORT_0 && cs == HAL_QSPI_CS_2 && dc == ECOS_GPIO_LEVEL_HIGH);
    assert(words < 40);
    stream[words++] = data;
    return fail ? ECOS_ERR_IO : ECOS_OK;
}

int hal_qspi_write_32x32_cs(hal_qspi_port_t port,
    uint32_t a0, uint32_t a1, uint32_t a2, uint32_t a3, uint32_t a4, uint32_t a5,
    uint32_t a6, uint32_t a7, uint32_t a8, uint32_t a9, uint32_t a10, uint32_t a11,
    uint32_t a12, uint32_t a13, uint32_t a14, uint32_t a15, uint32_t a16, uint32_t a17,
    uint32_t a18, uint32_t a19, uint32_t a20, uint32_t a21, uint32_t a22, uint32_t a23,
    uint32_t a24, uint32_t a25, uint32_t a26, uint32_t a27, uint32_t a28, uint32_t a29,
    uint32_t a30, uint32_t a31, hal_qspi_cs_t cs)
{
    const uint32_t data[] = {a0,a1,a2,a3,a4,a5,a6,a7,a8,a9,a10,a11,a12,a13,a14,a15,
                             a16,a17,a18,a19,a20,a21,a22,a23,a24,a25,a26,a27,a28,a29,a30,a31};
    ++bursts;
    for (unsigned i = 0; i < 32; ++i) {
        int result = hal_qspi_write_32_cs(port, data[i], cs);
        if (result != ECOS_OK)
            return result;
    }
    return ECOS_OK;
}

int main(void)
{
    const uint32_t bitmap[] = {0x12345678, 0x9ABCFFFF, 0xDEADBEEF, 0xABCDFFFF};
    uint32_t data[34];
    display.config.chip_select = ECOS_QSPI_CS_2;
    display.config.horizontal_offset = 2;
    display.config.vertical_offset = 3;
    assert(draw_bitmap(&display, 0, 0, 1, 1, NULL) == ECOS_ERR_INVALID_ARGUMENT);
    assert(draw_bitmap(&display, display.config.width - 1, 0, 3, 2, bitmap) == ECOS_ERR_INVALID_ARGUMENT);
    assert(draw_bitmap(&display, 4, 5, 3, 2, bitmap) == ECOS_OK);
    assert(commands == 3 && halfwords == 6 && words == 2);
    assert(halves[0] == 6 && halves[1] == 8 && halves[2] == 8 && halves[3] == 9);
    assert(halves[4] == 0x9ABC && halves[5] == 0xABCD);
    assert(stream[0] == bitmap[0] && stream[1] == bitmap[2]);
    words = 0;
    for (unsigned i = 0; i < 34; ++i)
        data[i] = (i << 16) | (i + 1);
    assert(write_pixels(&display, data, 67) == ECOS_OK);
    assert(bursts == 1 && words == 33 && halfwords == 7 && halves[6] == 33);
    for (unsigned i = 0; i < words; ++i)
        assert(stream[i] == data[i]);
    fail = 1;
    assert(write_pixels(&display, data, 67) == ECOS_ERR_IO);
    assert(words == 34 && halfwords == 7);
    assert(write_pixels(&display, data, 0) == ECOS_ERR_INVALID_ARGUMENT);
    display.initialized = 0;
    assert(write_pixels(&display, data, 1) == ECOS_ERR_NOT_INITIALIZED);
    return 0;
}
