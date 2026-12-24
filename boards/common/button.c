#include "ecos/bsp/button.h"

#include "ecos/bsp_resources.h"
#include "ecos/driver/gpio.h"

#if !ECOS_BOARD_HAS_BUTTON || ECOS_BOARD_BUTTON_COUNT < 1 || ECOS_BOARD_BUTTON_COUNT > 2
#error "GPIO button BSP requires one or two declared buttons"
#endif

#include <stdint.h>

typedef struct {
    ecos_gpio_port_t port;
    uint8_t pin;
} button_gpio_t;

static const button_gpio_t button_gpios[ECOS_BOARD_BUTTON_COUNT] = {
    [BSP_BUTTON_0] = { ECOS_BOARD_BUTTON_0_PORT, ECOS_BOARD_BUTTON_0_PIN },
#if ECOS_BOARD_BUTTON_COUNT > 1
    [BSP_BUTTON_1] = { ECOS_BOARD_BUTTON_1_PORT, ECOS_BOARD_BUTTON_1_PIN },
#endif
};

static uint8_t buttons_initialized;

static int button_map_gpio_result(int result)
{
    return ecos_err_is_known(result) ? result : ECOS_ERR_IO;
}

ecos_err_t bsp_button_init(void)
{
    const ecos_gpio_config_t config = {
        ECOS_GPIO_DIRECTION_INPUT,
        ECOS_GPIO_FUNCTION_GPIO,
    };
    unsigned button;

    buttons_initialized = 0u;
    for (button = 0; button < ECOS_BOARD_BUTTON_COUNT; ++button) {
        const button_gpio_t *gpio = &button_gpios[button];
        int result = ecos_gpio_configure(gpio->port, gpio->pin, &config);

        if (result != ECOS_OK)
            return button_map_gpio_result(result);
    }
    buttons_initialized = 1u;
    return ECOS_OK;
}

int bsp_button_get_count(void)
{
    return ECOS_BOARD_BUTTON_COUNT;
}

int bsp_button_get_state(bsp_button_t button)
{
    const button_gpio_t *gpio;
    int level;

    if ((unsigned)button >= ECOS_BOARD_BUTTON_COUNT)
        return ECOS_ERR_INVALID_ARGUMENT;
    if (buttons_initialized == 0u)
        return ECOS_ERR_NOT_INITIALIZED;

    gpio = &button_gpios[button];
    level = ecos_gpio_get_level(gpio->port, gpio->pin);
    if (level == ECOS_BOARD_BUTTON_ACTIVE_LEVEL)
        return BSP_BUTTON_PRESSED;
    if (level == ECOS_BOARD_BUTTON_IDLE_LEVEL)
        return BSP_BUTTON_RELEASED;
    return button_map_gpio_result(level);
}
