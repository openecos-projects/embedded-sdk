/* Record ST7735 commands separately from data and check both panel profiles. */
#include "ecos/device/st7735.h"
#include "ecos/driver/timer.h"

#include <assert.h>
#include <string.h>

static uint8_t commands[32], bounds[8], rotation_byte;
static uint32_t delays[8];
static unsigned command_count, bound_count, delay_count;
static ecos_gpio_level_t dc, reset;

ecos_err_t ecos_gpio_configure(ecos_gpio_port_t port, uint8_t pin, const ecos_gpio_config_t *config)
{
    assert(port == 0 && pin < 2 && config->direction == ECOS_GPIO_DIRECTION_OUTPUT);
    return ECOS_OK;
}

ecos_err_t ecos_gpio_set_level(ecos_gpio_port_t port, uint8_t pin, ecos_gpio_level_t level)
{
    assert(port == 0 && pin < 2);
    if (pin == 0) dc = level;
    else reset = level;
    return ECOS_OK;
}

ecos_err_t ecos_timer_delay_ms(ecos_timer_id_t timer, uint32_t ms)
{
    assert(timer == ECOS_TIMER_DEFAULT && delay_count < 8);
    assert(reset == (ms == 20 ? ECOS_GPIO_LEVEL_LOW : ECOS_GPIO_LEVEL_HIGH));
    delays[delay_count++] = ms;
    return ECOS_OK;
}

ecos_err_t ecos_qspi_init(ecos_qspi_id_t id, const ecos_qspi_config_t *config)
{
    assert(id == 0 && config->clock_divider == 20);
    return ECOS_OK;
}

static void data_byte(uint8_t data)
{
    assert(dc == ECOS_GPIO_LEVEL_HIGH && command_count > 0);
    uint8_t command = commands[command_count - 1];
    if (command == 0x36) rotation_byte = data;
    if (command == 0x2a || command == 0x2b) {
        assert(bound_count < sizeof(bounds));
        bounds[bound_count++] = data;
    }
}

ecos_err_t ecos_qspi_write_8_cs(ecos_qspi_id_t id, uint8_t data, ecos_qspi_cs_t cs)
{
    assert(id == 0 && cs == ECOS_QSPI_CS_0);
    if (dc == ECOS_GPIO_LEVEL_LOW) {
        assert(command_count < sizeof(commands));
        commands[command_count++] = data;
    } else {
        data_byte(data);
    }
    return ECOS_OK;
}

ecos_err_t ecos_qspi_write_16_cs(ecos_qspi_id_t id, uint16_t data, ecos_qspi_cs_t cs)
{
    assert(id == 0 && cs == ECOS_QSPI_CS_0);
    data_byte(data >> 8);
    data_byte(data & 0xff);
    return ECOS_OK;
}

ecos_err_t ecos_qspi_write(ecos_qspi_id_t id, uint8_t first, uint8_t bits, uint32_t addr,
                           uint8_t addr_bits, const void *data, size_t size)
{
    assert(id == 0 && bits == 8 && !addr && !addr_bits);
    data_byte(first);
    for (size_t i = 0; i < size; ++i) data_byte(((const uint8_t *)data)[i]);
    return ECOS_OK;
}

int main(void)
{
#ifdef CONFIG_ST7735_INIT_MINIMAL
    const uint8_t expected[] = {0x01, 0x11, 0xb1, 0xb4, 0xc0, 0xc1, 0xc2, 0xc5,
                                0x20, 0x36, 0x3a, 0x13, 0x29, 0x2a, 0x2b, 0x2c};
    const uint32_t timing[] = {20, 120, 150, 150, 10, 10, 100};
#else
    const uint8_t expected[] = {0x11, 0xb1, 0xb2, 0xb3, 0xb4, 0xc0, 0xc1, 0xc2, 0xc3, 0xc4,
                                0xc5, 0x36, 0xe0, 0xe1, 0xf0, 0xf6, 0x3a, 0x29, 0x2a, 0x2b, 0x2c};
    const uint32_t timing[] = {120, 120};
#endif
    const uint8_t madctl[] = {0xc8, 0xa8, 0x08, 0x68};
    const uint8_t window[] = {0, 2, 0, 129, 0, 3, 0, 130};
    ecos_st7735_config_t config = ECOS_ST7735_CONFIG_DEFAULT;
    config.dc_pin = 0;
    config.reset_pin = 1;
    config.backlight_port = ECOS_GPIO_PORT_COUNT;
    config.qspi_clock_divider = 20;
    config.horizontal_offset = 2;
    config.vertical_offset = 3;
    for (unsigned i = 0; i < 4; ++i) {
        ecos_st7735_t panel = {0};
        command_count = bound_count = delay_count = 0;
        reset = ECOS_GPIO_LEVEL_HIGH;
        rotation_byte = 0;
        config.rotation = i;
        assert(ecos_st7735_init(&panel, &config) == ECOS_OK);
        assert(ecos_st7735_set_window(&panel, 0, 0, 128, 128) == ECOS_OK);
        assert(command_count == sizeof(expected) && !memcmp(expected, commands, sizeof(expected)));
        assert(delay_count == sizeof(timing) / sizeof(*timing) && !memcmp(timing, delays, sizeof(timing)));
        assert(rotation_byte == madctl[i]);
        assert(bound_count == sizeof(window) && !memcmp(window, bounds, sizeof(window)));
    }
    return 0;
}
