#include "ecos/hal/gpio.h"
#include "ecos_soc2609_soc.h"

#include <stddef.h>

static int gpio_port_is_valid(hal_gpio_port_t port)
{
    return port >= HAL_GPIO_PORT_0 && port <= HAL_GPIO_PORT_1;
}

static int gpio_pin_is_valid(uint8_t pin)
{
    return pin < 16u;
}

static volatile uint32_t *gpio_direction_register(hal_gpio_port_t port)
{
    switch (port) {
    case HAL_GPIO_PORT_0:
        return &REG_GPIO_0_PADDIR;
    case HAL_GPIO_PORT_1:
        return &REG_GPIO_1_PADDIR;
    default:
        return NULL;
    }
}

static volatile uint32_t *gpio_input_register(hal_gpio_port_t port)
{
    switch (port) {
    case HAL_GPIO_PORT_0:
        return &REG_GPIO_0_PADIN;
    case HAL_GPIO_PORT_1:
        return &REG_GPIO_1_PADIN;
    default:
        return NULL;
    }
}

static volatile uint32_t *gpio_output_register(hal_gpio_port_t port)
{
    switch (port) {
    case HAL_GPIO_PORT_0:
        return &REG_GPIO_0_PADOUT;
    case HAL_GPIO_PORT_1:
        return &REG_GPIO_1_PADOUT;
    default:
        return NULL;
    }
}

static volatile uint32_t *gpio_function_register(hal_gpio_port_t port)
{
    switch (port) {
    case HAL_GPIO_PORT_0:
        return &REG_GPIO_0_IOFCFG;
    case HAL_GPIO_PORT_1:
        return &REG_GPIO_1_IOFCFG;
    default:
        return NULL;
    }
}

static volatile uint32_t *gpio_mux_register(hal_gpio_port_t port)
{
    switch (port) {
    case HAL_GPIO_PORT_0:
        return &REG_GPIO_0_PINMUX;
    case HAL_GPIO_PORT_1:
        return &REG_GPIO_1_PINMUX;
    default:
        return NULL;
    }
}

ecos_err_t hal_gpio_set_direction(hal_gpio_port_t port,
                                  uint8_t pin,
                                  hal_gpio_direction_t direction)
{
    volatile uint32_t *direction_register;
    uint32_t bit;

    if (!gpio_port_is_valid(port) || !gpio_pin_is_valid(pin) ||
        (direction != HAL_GPIO_DIRECTION_INPUT &&
         direction != HAL_GPIO_DIRECTION_OUTPUT))
        return ECOS_ERR_INVALID_ARGUMENT;

    direction_register = gpio_direction_register(port);
    bit = (uint32_t)1u << pin;
    if (direction == HAL_GPIO_DIRECTION_OUTPUT)
        *direction_register |= bit;
    else
        *direction_register &= ~bit;
    return ECOS_OK;
}

ecos_err_t hal_gpio_set_level(hal_gpio_port_t port,
                              uint8_t pin,
                              hal_gpio_level_t level)
{
    volatile uint32_t *output_register;
    uint32_t bit;

    if (!gpio_port_is_valid(port) || !gpio_pin_is_valid(pin) ||
        (level != HAL_GPIO_LEVEL_LOW && level != HAL_GPIO_LEVEL_HIGH))
        return ECOS_ERR_INVALID_ARGUMENT;

    output_register = gpio_output_register(port);
    bit = (uint32_t)1u << pin;
    if (level == HAL_GPIO_LEVEL_HIGH)
        *output_register |= bit;
    else
        *output_register &= ~bit;
    return ECOS_OK;
}

int hal_gpio_get_level(hal_gpio_port_t port, uint8_t pin)
{
    volatile uint32_t *input_register;
    uint32_t bit;

    if (!gpio_port_is_valid(port) || !gpio_pin_is_valid(pin))
        return ECOS_ERR_INVALID_ARGUMENT;

    input_register = gpio_input_register(port);
    bit = (uint32_t)1u << pin;
    return (*input_register & bit) != 0u ?
           HAL_GPIO_LEVEL_HIGH : HAL_GPIO_LEVEL_LOW;
}

ecos_err_t hal_gpio_set_function(hal_gpio_port_t port,
                                 uint8_t pin,
                                 hal_gpio_function_t function)
{
    volatile uint32_t *function_register;
    volatile uint32_t *mux_register;
    uint32_t bit;

    if (!gpio_port_is_valid(port) || !gpio_pin_is_valid(pin) ||
        function < HAL_GPIO_FUNCTION_GPIO ||
        function > HAL_GPIO_FUNCTION_ALT_1)
        return ECOS_ERR_INVALID_ARGUMENT;

    if (function == HAL_GPIO_FUNCTION_ALT_1)
        return ECOS_ERR_UNSUPPORTED;
    if (port == HAL_GPIO_PORT_0 && pin <= 8u && function != HAL_GPIO_FUNCTION_ALT_0)
        return ECOS_ERR_BUSY; /* These pads carry the running stack/data. */
    function_register = gpio_function_register(port);
    mux_register = gpio_mux_register(port);
    bit = (uint32_t)1u << pin;
    if (function == HAL_GPIO_FUNCTION_GPIO) {
        *function_register &= ~bit;
    } else {
        if (function == HAL_GPIO_FUNCTION_ALT_1)
            *mux_register |= bit;
        else
            *mux_register &= ~bit;
        *function_register |= bit;
    }
    return ECOS_OK;
}

ecos_err_t hal_gpio_configure(hal_gpio_port_t port,
                              uint8_t pin,
                              const hal_gpio_config_t *config)
{
    int result;

    if (config == NULL ||
        (config->direction != HAL_GPIO_DIRECTION_INPUT &&
         config->direction != HAL_GPIO_DIRECTION_OUTPUT) ||
        config->function < HAL_GPIO_FUNCTION_GPIO ||
        config->function > HAL_GPIO_FUNCTION_ALT_1)
        return ECOS_ERR_INVALID_ARGUMENT;

    if (config->function == HAL_GPIO_FUNCTION_ALT_1)
        return ECOS_ERR_UNSUPPORTED;
    if (port == HAL_GPIO_PORT_0 && pin <= 8u && config->function != HAL_GPIO_FUNCTION_ALT_0)
        return ECOS_ERR_BUSY;
    result = hal_gpio_set_direction(port, pin, config->direction);
    if (result != ECOS_OK)
        return result;
    return hal_gpio_set_function(port, pin, config->function);
}
