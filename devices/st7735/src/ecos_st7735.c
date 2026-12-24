#include "ecos/device/st7735.h"

#include "ecos/driver/timer.h"

#include <stddef.h>

#define ST7735_TRY(expression)                 \
    do {                                       \
        ecos_err_t st7735_result = (expression); \
        if (st7735_result != ECOS_OK)           \
            return st7735_result;               \
    } while (0)

static ecos_err_t st7735_command(ecos_st7735_t *display, uint8_t command)
{
    ST7735_TRY(ecos_gpio_set_level(
        display->config.dc_port, display->config.dc_pin, ECOS_GPIO_LEVEL_LOW
    ));
    return ecos_qspi_write_8_cs(
        display->config.qspi, command, display->config.chip_select
    );
}

static ecos_err_t st7735_data8(ecos_st7735_t *display, uint8_t data)
{
    ST7735_TRY(ecos_gpio_set_level(
        display->config.dc_port, display->config.dc_pin, ECOS_GPIO_LEVEL_HIGH
    ));
    return ecos_qspi_write_8_cs(
        display->config.qspi, data, display->config.chip_select
    );
}

static ecos_err_t st7735_data16(ecos_st7735_t *display, uint16_t data)
{
    ST7735_TRY(ecos_gpio_set_level(
        display->config.dc_port, display->config.dc_pin, ECOS_GPIO_LEVEL_HIGH
    ));
    return ecos_qspi_write_16_cs(
        display->config.qspi, data, display->config.chip_select
    );
}

static ecos_err_t st7735_data32(ecos_st7735_t *display, uint32_t data)
{
    ST7735_TRY(ecos_gpio_set_level(
        display->config.dc_port, display->config.dc_pin, ECOS_GPIO_LEVEL_HIGH
    ));
    return ecos_qspi_write_32_cs(
        display->config.qspi, data, display->config.chip_select
    );
}

static ecos_err_t st7735_data32x32(ecos_st7735_t *display, uint32_t data)
{
    ST7735_TRY(ecos_gpio_set_level(
        display->config.dc_port, display->config.dc_pin, ECOS_GPIO_LEVEL_HIGH
    ));
    return ecos_qspi_write_32x32_cs(
        display->config.qspi,
        data, data, data, data, data, data, data, data,
        data, data, data, data, data, data, data, data,
        data, data, data, data, data, data, data, data,
        data, data, data, data, data, data, data, data,
        display->config.chip_select
    );
}

static const uint8_t madctl[] = { 0xC8u, 0xA8u, 0x08u, 0x68u };

#ifdef CONFIG_ST7735_INIT_MINIMAL
/* Keep the parameters of one command in a single 8-bit SPI transaction on
 * CS0. The generic QSPI command/address interface uses CS0 exclusively. */
static ecos_err_t st7735_send(ecos_st7735_t *display, uint8_t command,
                              const uint8_t *data, size_t count)
{
    ST7735_TRY(st7735_command(display, command));
    ST7735_TRY(ecos_gpio_set_level(
        display->config.dc_port, display->config.dc_pin, ECOS_GPIO_LEVEL_HIGH
    ));
    if (count > 1u && display->config.chip_select == ECOS_QSPI_CS_0)
        return ecos_qspi_write(display->config.qspi, data[0], 8u, 0u, 0u,
                               data + 1, count - 1u);
    for (size_t i = 0; i < count; ++i)
        ST7735_TRY(st7735_data8(display, data[i]));
    return ECOS_OK;
}

static ecos_err_t st7735_axis(ecos_st7735_t *display, uint8_t command,
                              uint16_t start, uint16_t end)
{
    const uint8_t bounds[] = { start >> 8, start & 0xFFu, end >> 8, end & 0xFFu };

    return st7735_send(display, command, bounds, sizeof(bounds));
}

static ecos_err_t st7735_init_sequence(ecos_st7735_t *display)
{
    static const struct {
        uint8_t command;
        uint8_t count;
        uint8_t delay_ms;
        uint8_t data[3];
    } sequence[] = {
        { 0x01u, 0u, 150u, { 0u } },
        { 0x11u, 0u, 150u, { 0u } },
        { 0xB1u, 3u,   0u, { 0x01u, 0x2Cu, 0x2Du } },
        { 0xB4u, 1u,   0u, { 0x07u } },
        { 0xC0u, 3u,   0u, { 0xA2u, 0x02u, 0x84u } },
        { 0xC1u, 1u,   0u, { 0xC5u } },
        { 0xC2u, 2u,   0u, { 0x0Au, 0x00u } },
        { 0xC5u, 1u,   0u, { 0x0Eu } },
        { 0x20u, 0u,   0u, { 0u } },
        { 0x36u, 1u,   0u, { 0u } }, /* MADCTL depends on rotation. */
        { 0x3Au, 1u,  10u, { 0x05u } },
        { 0x13u, 0u,  10u, { 0u } },
        { 0x29u, 0u, 100u, { 0u } },
    };

    ST7735_TRY(ecos_timer_delay_ms(ECOS_TIMER_DEFAULT, 120u));
    for (size_t i = 0; i < sizeof(sequence) / sizeof(sequence[0]); ++i) {
        const uint8_t *data = sequence[i].command == 0x36u ?
                              &madctl[display->config.rotation] : sequence[i].data;
        ST7735_TRY(st7735_send(display, sequence[i].command, data, sequence[i].count));
        if (sequence[i].delay_ms)
            ST7735_TRY(ecos_timer_delay_ms(ECOS_TIMER_DEFAULT, sequence[i].delay_ms));
    }
    return ECOS_OK;
}
#else
static ecos_err_t st7735_init_sequence(ecos_st7735_t *display)
{
    static const uint8_t frame_rate[] = { 0x01u, 0x2Cu, 0x2Du };
    static const uint8_t gamma_positive[] = {
        0x0Fu, 0x1Au, 0x0Fu, 0x18u, 0x2Fu, 0x28u, 0x20u, 0x22u,
        0x1Fu, 0x1Bu, 0x23u, 0x37u, 0x00u, 0x07u, 0x02u, 0x10u,
    };
    static const uint8_t gamma_negative[] = {
        0x0Fu, 0x1Bu, 0x0Fu, 0x17u, 0x33u, 0x2Cu, 0x29u, 0x2Eu,
        0x30u, 0x30u, 0x39u, 0x3Fu, 0x00u, 0x07u, 0x03u, 0x10u,
    };
    size_t index;

    ST7735_TRY(ecos_timer_delay_ms(ECOS_TIMER_DEFAULT, 120u));
    ST7735_TRY(st7735_command(display, 0x11u));
    ST7735_TRY(ecos_timer_delay_ms(ECOS_TIMER_DEFAULT, 120u));

    ST7735_TRY(st7735_command(display, 0xB1u));
    for (index = 0; index < sizeof(frame_rate); ++index)
        ST7735_TRY(st7735_data8(display, frame_rate[index]));
    ST7735_TRY(st7735_command(display, 0xB2u));
    for (index = 0; index < sizeof(frame_rate); ++index)
        ST7735_TRY(st7735_data8(display, frame_rate[index]));
    ST7735_TRY(st7735_command(display, 0xB3u));
    for (index = 0; index < sizeof(frame_rate); ++index)
        ST7735_TRY(st7735_data8(display, frame_rate[index]));
    for (index = 0; index < sizeof(frame_rate); ++index)
        ST7735_TRY(st7735_data8(display, frame_rate[index]));
    ST7735_TRY(st7735_command(display, 0xB4u));
    ST7735_TRY(st7735_data8(display, 0x07u));

    ST7735_TRY(st7735_command(display, 0xC0u));
    ST7735_TRY(st7735_data8(display, 0xA2u));
    ST7735_TRY(st7735_data8(display, 0x02u));
    ST7735_TRY(st7735_data8(display, 0x84u));
    ST7735_TRY(st7735_command(display, 0xC1u));
    ST7735_TRY(st7735_data8(display, 0xC5u));
    ST7735_TRY(st7735_command(display, 0xC2u));
    ST7735_TRY(st7735_data8(display, 0x0Au));
    ST7735_TRY(st7735_data8(display, 0x00u));
    ST7735_TRY(st7735_command(display, 0xC3u));
    ST7735_TRY(st7735_data8(display, 0x8Au));
    ST7735_TRY(st7735_data8(display, 0x2Au));
    ST7735_TRY(st7735_command(display, 0xC4u));
    ST7735_TRY(st7735_data8(display, 0x8Au));
    ST7735_TRY(st7735_data8(display, 0xEEu));
    ST7735_TRY(st7735_command(display, 0xC5u));
    ST7735_TRY(st7735_data8(display, 0x0Eu));

    ST7735_TRY(st7735_command(display, 0x36u));
    ST7735_TRY(st7735_data8(display, madctl[display->config.rotation]));

    ST7735_TRY(st7735_command(display, 0xE0u));
    for (index = 0; index < sizeof(gamma_positive); ++index)
        ST7735_TRY(st7735_data8(display, gamma_positive[index]));
    ST7735_TRY(st7735_command(display, 0xE1u));
    for (index = 0; index < sizeof(gamma_negative); ++index)
        ST7735_TRY(st7735_data8(display, gamma_negative[index]));

    ST7735_TRY(st7735_command(display, 0xF0u));
    ST7735_TRY(st7735_data8(display, 0x01u));
    ST7735_TRY(st7735_command(display, 0xF6u));
    ST7735_TRY(st7735_data8(display, 0x00u));
    ST7735_TRY(st7735_command(display, 0x3Au));
    ST7735_TRY(st7735_data8(display, 0x05u));
    ST7735_TRY(st7735_command(display, 0x29u));
    return ECOS_OK;
}
#endif

ecos_err_t ecos_st7735_init(ecos_st7735_t *display,
                            const ecos_st7735_config_t *config)
{
    ecos_gpio_config_t gpio_config = {
        ECOS_GPIO_DIRECTION_OUTPUT,
        ECOS_GPIO_FUNCTION_GPIO,
    };
    ecos_qspi_config_t qspi_config;

    if (display == NULL || config == NULL || config->width == 0u ||
        config->height == 0u || config->rotation > 3u)
        return ECOS_ERR_INVALID_ARGUMENT;
    qspi_config.clock_divider = config->qspi_clock_divider;
    ST7735_TRY(ecos_qspi_init(config->qspi, &qspi_config));
#ifdef CONFIG_ST7735_INIT_MINIMAL
    ST7735_TRY(ecos_gpio_set_level(
        config->dc_port, config->dc_pin, ECOS_GPIO_LEVEL_LOW
    ));
    if (config->reset_port != ECOS_GPIO_PORT_COUNT)
        ST7735_TRY(ecos_gpio_set_level(
            config->reset_port, config->reset_pin, ECOS_GPIO_LEVEL_LOW
        ));
#endif
    ST7735_TRY(ecos_gpio_configure(
        config->dc_port, config->dc_pin, &gpio_config
    ));
    if (config->reset_port != ECOS_GPIO_PORT_COUNT) {
        ST7735_TRY(ecos_gpio_configure(
            config->reset_port, config->reset_pin, &gpio_config
        ));
#ifdef CONFIG_ST7735_INIT_MINIMAL
        ST7735_TRY(ecos_timer_delay_ms(ECOS_TIMER_DEFAULT, 20u));
#endif
        ST7735_TRY(ecos_gpio_set_level(
            config->reset_port, config->reset_pin, ECOS_GPIO_LEVEL_HIGH
        ));
    }
    if (config->backlight_port != ECOS_GPIO_PORT_COUNT) {
        ST7735_TRY(ecos_gpio_configure(
            config->backlight_port, config->backlight_pin, &gpio_config
        ));
        ST7735_TRY(ecos_gpio_set_level(
            config->backlight_port, config->backlight_pin, ECOS_GPIO_LEVEL_HIGH
        ));
    }
    ST7735_TRY(ecos_gpio_set_level(
        config->dc_port, config->dc_pin, ECOS_GPIO_LEVEL_LOW
    ));
    display->config = *config;
    display->initialized = 0u;
    ST7735_TRY(st7735_init_sequence(display));
    display->initialized = 1u;
    return ECOS_OK;
}

ecos_err_t ecos_st7735_deinit(ecos_st7735_t *display)
{
    if (display == NULL || display->initialized == 0u)
        return ECOS_ERR_NOT_INITIALIZED;
    display->initialized = 0u;
    return ecos_qspi_deinit(display->config.qspi);
}

ecos_err_t ecos_st7735_set_window(ecos_st7735_t *display,
                                  uint16_t x,
                                  uint16_t y,
                                  uint16_t width,
                                  uint16_t height)
{
    uint32_t x_end_value;
    uint32_t y_end_value;
    uint16_t x_end;
    uint16_t y_end;

    if (display == NULL || display->initialized == 0u || width == 0u ||
        height == 0u || x >= display->config.width || y >= display->config.height)
        return ECOS_ERR_INVALID_ARGUMENT;
    if (width > display->config.width - x || height > display->config.height - y)
        return ECOS_ERR_INVALID_ARGUMENT;
    x_end_value = (uint32_t)x + width - 1u + display->config.horizontal_offset;
    y_end_value = (uint32_t)y + height - 1u + display->config.vertical_offset;
    if (x_end_value > UINT16_MAX || y_end_value > UINT16_MAX)
        return ECOS_ERR_INVALID_ARGUMENT;
    x_end = (uint16_t)x_end_value;
    y_end = (uint16_t)y_end_value;
#ifdef CONFIG_ST7735_INIT_MINIMAL
    ST7735_TRY(st7735_axis(display, 0x2Au, x + display->config.horizontal_offset, x_end));
    ST7735_TRY(st7735_axis(display, 0x2Bu, y + display->config.vertical_offset, y_end));
    return st7735_send(display, 0x2Cu, NULL, 0u);
#else
    ST7735_TRY(st7735_command(display, 0x2Au));
    ST7735_TRY(st7735_data16(
        display, (uint16_t)(x + display->config.horizontal_offset)
    ));
    ST7735_TRY(st7735_data16(display, x_end));
    ST7735_TRY(st7735_command(display, 0x2Bu));
    ST7735_TRY(st7735_data16(
        display, (uint16_t)(y + display->config.vertical_offset)
    ));
    ST7735_TRY(st7735_data16(display, y_end));
    return st7735_command(display, 0x2Cu);
#endif
}

ecos_err_t ecos_st7735_write_pixels(ecos_st7735_t *display, const uint32_t *data,
                                    uint32_t count)
{
    if (display == NULL || data == NULL || count == 0u)
        return ECOS_ERR_INVALID_ARGUMENT;
    if (!display->initialized)
        return ECOS_ERR_NOT_INITIALIZED;
    ST7735_TRY(ecos_gpio_set_level(display->config.dc_port, display->config.dc_pin,
                                    ECOS_GPIO_LEVEL_HIGH));
    if (count >= 2u)
        ST7735_TRY(ecos_qspi_write_words_cs(display->config.qspi, data, count / 2u,
                                             display->config.chip_select));
    if (count & 1u)
        return ecos_qspi_write_16_cs(display->config.qspi, (uint16_t)(data[count / 2u] >> 16),
                                      display->config.chip_select);
    return ECOS_OK;
}

ecos_err_t ecos_st7735_draw_bitmap(ecos_st7735_t *display, uint16_t x, uint16_t y,
                                   uint16_t width, uint16_t height, const uint32_t *data)
{
    if (data == NULL)
        return ECOS_ERR_INVALID_ARGUMENT;
    ST7735_TRY(ecos_st7735_set_window(display, x, y, width, height));
    for (uint16_t row = 0; row < height; ++row) {
        ST7735_TRY(ecos_st7735_write_pixels(display, data, width));
        data += (width + 1u) / 2u;
    }
    return ECOS_OK;
}

ecos_err_t ecos_st7735_fill(ecos_st7735_t *display,
                            uint16_t x,
                            uint16_t y,
                            uint16_t width,
                            uint16_t height,
                            uint32_t color)
{
    uint32_t row;
    uint32_t pixels;
    ecos_err_t result;

    if (display == NULL || display->initialized == 0u || width == 0u ||
        height == 0u || x >= display->config.width || y >= display->config.height ||
        width > display->config.width - x || height > display->config.height - y)
        return ECOS_ERR_INVALID_ARGUMENT;
    result = ecos_st7735_set_window(display, x, y, width, height);
    if (result != ECOS_OK)
        return result;
    /* Keep the freestanding rv32e image independent of libgcc's __mulsi3. */
    for (row = 0u; row < height; ++row) {
        pixels = width;
        while (pixels >= 64u) {
            result = st7735_data32x32(display, color);
            if (result != ECOS_OK)
                return result;
            pixels -= 64u;
        }
        while (pixels >= 2u) {
            result = st7735_data32(display, color);
            if (result != ECOS_OK)
                return result;
            pixels -= 2u;
        }
        if (pixels != 0u) {
            result = st7735_data16(display, (uint16_t)(color >> 16));
            if (result != ECOS_OK)
                return result;
        }
    }
    return ECOS_OK;
}
