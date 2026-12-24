/* The expected pin tables come directly from the Board manifest in the host test. */
#include "ecos/bsp/button.h"
#include "ecos/bsp/led.h"
#include "ecos/driver/gpio.h"
#include <assert.h>

static const ecos_gpio_pin_t leds[] = EXPECT_LEDS;
static ecos_gpio_level_t expected_level = !LED_ACTIVE;
static unsigned writes, outputs;
static int write_result, configure_result;

static void check_pin(ecos_gpio_pin_t expected, ecos_gpio_port_t port, uint8_t pin)
{
    assert(expected.port == port && expected.pin == pin);
}

ecos_err_t ecos_gpio_set_level(ecos_gpio_port_t port, uint8_t pin, ecos_gpio_level_t level)
{
    assert(writes < LED_COUNT);
    check_pin(leds[writes], port, pin);
    assert(level == expected_level);
    ++writes;
    return write_result;
}

#ifdef BUTTON_COUNT
static const ecos_gpio_pin_t buttons[] = EXPECT_BUTTONS;
static unsigned inputs, reading;
static int input_level;

int ecos_gpio_get_level(ecos_gpio_port_t port, uint8_t pin)
{
    assert(reading < BUTTON_COUNT);
    check_pin(buttons[reading], port, pin);
    return input_level;
}
#endif

ecos_err_t ecos_gpio_configure(ecos_gpio_port_t port, uint8_t pin, const ecos_gpio_config_t *config)
{
    assert(config && config->function == ECOS_GPIO_FUNCTION_GPIO);
#ifdef BUTTON_COUNT
    if (config->direction == ECOS_GPIO_DIRECTION_INPUT) {
        assert(inputs < BUTTON_COUNT);
        check_pin(buttons[inputs++], port, pin);
        return configure_result;
    }
#endif
    assert(config->direction == ECOS_GPIO_DIRECTION_OUTPUT);
    assert(outputs < LED_COUNT && writes == outputs + 1); /* preload before output */
    check_pin(leds[outputs++], port, pin);
    return configure_result;
}

int main(void)
{
    assert(bsp_led_set_state(BSP_LED_0, BSP_LED_ON) == ECOS_ERR_NOT_INITIALIZED);
    assert(bsp_led_set_state((bsp_led_t)LED_COUNT, BSP_LED_OFF) == ECOS_ERR_INVALID_ARGUMENT);
    assert(bsp_led_set_state((bsp_led_t)-1, BSP_LED_ON) == ECOS_ERR_INVALID_ARGUMENT);
    assert(bsp_led_init() == ECOS_OK && outputs == LED_COUNT);
    assert(bsp_led_set_state(BSP_LED_0, (bsp_led_state_t)2) == ECOS_ERR_INVALID_ARGUMENT);
    writes = 0;
    expected_level = LED_ACTIVE;
    for (unsigned i = 0; i < LED_COUNT; ++i)
        assert(bsp_led_set_state((bsp_led_t)i, BSP_LED_ON) == ECOS_OK);
    writes = 0;
    expected_level = !LED_ACTIVE;
    for (unsigned i = 0; i < LED_COUNT; ++i)
        assert(bsp_led_set_state((bsp_led_t)i, BSP_LED_OFF) == ECOS_OK);
    writes = outputs = 0;
    write_result = -999;
    assert(bsp_led_init() == ECOS_ERR_IO && outputs == 0);
    assert(bsp_led_set_state(BSP_LED_0, BSP_LED_ON) == ECOS_ERR_NOT_INITIALIZED);
    writes = 0;
    write_result = 0;
    configure_result = ECOS_ERR_TIMEOUT;
    assert(bsp_led_init() == ECOS_ERR_TIMEOUT);
    writes = outputs = 0;
    configure_result = 0;
    assert(bsp_led_init() == ECOS_OK && outputs == LED_COUNT);
#ifdef BUTTON_COUNT
    assert(bsp_button_get_count() == BUTTON_COUNT);
    assert(bsp_button_get_state((bsp_button_t)BUTTON_COUNT) == ECOS_ERR_INVALID_ARGUMENT);
    assert(bsp_button_get_state((bsp_button_t)-1) == ECOS_ERR_INVALID_ARGUMENT);
    assert(bsp_button_get_state(BSP_BUTTON_0) == ECOS_ERR_NOT_INITIALIZED);
    assert(bsp_button_init() == ECOS_OK && inputs == BUTTON_COUNT);
    for (reading = 0; reading < BUTTON_COUNT; ++reading) {
        input_level = BUTTON_ACTIVE;
        assert(bsp_button_get_state((bsp_button_t)reading) == BSP_BUTTON_PRESSED);
        input_level = !BUTTON_ACTIVE;
        assert(bsp_button_get_state((bsp_button_t)reading) == BSP_BUTTON_RELEASED);
    }
    reading = 0;
    input_level = ECOS_ERR_BUSY;
    assert(bsp_button_get_state(BSP_BUTTON_0) == ECOS_ERR_BUSY);
    input_level = 2;
    assert(bsp_button_get_state(BSP_BUTTON_0) == ECOS_ERR_IO);
    inputs = 0;
    configure_result = -999;
    assert(bsp_button_init() == ECOS_ERR_IO);
    assert(bsp_button_get_state(BSP_BUTTON_0) == ECOS_ERR_NOT_INITIALIZED);
    inputs = 0;
    configure_result = 0;
    assert(bsp_button_init() == ECOS_OK && inputs == BUTTON_COUNT);
#endif
    return 0;
}
