#include "ecos/bsp/led.h"

#include "ecos/board_resources.h"
#include "ecos/driver/gpio.h"

static uint8_t led_initialized;

static ecos_err_t led_write(bsp_led_state_t state)
{
    const ecos_gpio_level_t active = ECOS_BOARD_LED_ACTIVE_LEVEL;
    const ecos_gpio_level_t inactive = active == ECOS_GPIO_LEVEL_LOW ?
                                       ECOS_GPIO_LEVEL_HIGH : ECOS_GPIO_LEVEL_LOW;
    int result = ecos_gpio_set_level(
        ECOS_BOARD_LED_0_PORT, ECOS_BOARD_LED_0_PIN,
        state == BSP_LED_ON ? active : inactive
    );
    return ecos_err_is_known(result) ? result : ECOS_ERR_IO;
}

ecos_err_t bsp_led_init(void)
{
    const ecos_gpio_config_t config = {
        ECOS_GPIO_DIRECTION_OUTPUT,
        ECOS_GPIO_FUNCTION_GPIO,
    };
    int result;

    /* LED3 低电平点亮，切换方向前先将输出锁存器置高。 */
    led_initialized = 0u;
    ECOS_RETURN_ON_ERROR(led_write(BSP_LED_OFF));
    result = ecos_gpio_configure(
        ECOS_BOARD_LED_0_PORT, ECOS_BOARD_LED_0_PIN, &config
    );
    if (result != ECOS_OK)
        return ecos_err_is_known(result) ? result : ECOS_ERR_IO;
    led_initialized = 1u;
    return ECOS_OK;
}

ecos_err_t bsp_led_set_state(bsp_led_t led, bsp_led_state_t state)
{
    if (led != BSP_LED_0 || (state != BSP_LED_OFF && state != BSP_LED_ON))
        return ECOS_ERR_INVALID_ARGUMENT;
    if (led_initialized == 0u)
        return ECOS_ERR_NOT_INITIALIZED;

    return led_write(state);
}
