#define _GNU_SOURCE
#include <assert.h>
#include <stdint.h>
#include <sys/mman.h>
#include "ecos/hal/gpio.h"
#include "ecos/hal/pwm.h"
#include "ecos/hal/uart.h"
#include "ecos/hal/timer.h"
#include "ecos/hal/clint.h"
#include "ecos/hal/qspi.h"
#include "ysyx_2611_soc.h"

static void map_registers(uintptr_t base, size_t size)
{
    void *p = mmap((void *)base, size, PROT_READ | PROT_WRITE,
                   MAP_PRIVATE | MAP_ANONYMOUS | MAP_FIXED_NOREPLACE, -1, 0);
    assert(p == (void *)base);
}

int main(void)
{
    hal_uart_config_t uart = {115200u, 8u, 1u, HAL_UART_PARITY_NONE};
    hal_gpio_config_t gpio = {HAL_GPIO_DIRECTION_OUTPUT, HAL_GPIO_FUNCTION_GPIO};
    hal_timer_config_t timer = {100u};
    hal_clint_value_t time = {12u, 34u};
    map_registers(0x10000000u, 0x300000u);
    map_registers(0x02010000u, 0x10000u);

    hal_pwm_config_t pwm = {25u, 100u};
    assert(hal_pwm_set_pulse_ticks(0, HAL_PWM_CHANNEL_0, 0) == ECOS_ERR_NOT_INITIALIZED);
    assert(hal_pwm_init(0, &pwm) == ECOS_OK);
    assert(hal_pwm_set_pulse_ticks(0, HAL_PWM_CHANNEL_0, 0) == ECOS_OK && REG_PWM_0_CR0 == 0);
    assert(hal_pwm_set_pulse_ticks(0, HAL_PWM_CHANNEL_1, 50) == ECOS_OK && REG_PWM_0_CR1 == 50);
    assert(hal_pwm_set_pulse_ticks(0, HAL_PWM_CHANNEL_3, 100) == ECOS_OK && REG_PWM_0_CR3 == 100);
    assert(hal_pwm_set_pulse_ticks(0, HAL_PWM_CHANNEL_3, 101) == ECOS_ERR_INVALID_ARGUMENT);
    assert(REG_PWM_0_CR3 == 100);

    REG_GPIO_0_IOFCFG = 0x1ffu;
    assert(hal_gpio_configure(HAL_GPIO_PORT_0, 0, &gpio) == ECOS_ERR_BUSY);
    assert(REG_GPIO_0_IOFCFG == 0x1ffu && REG_GPIO_0_PADDIR == 0u);
    assert(hal_gpio_set_function(HAL_GPIO_PORT_1, 0, HAL_GPIO_FUNCTION_ALT_1) == ECOS_ERR_UNSUPPORTED);
    assert(hal_gpio_set_level(HAL_GPIO_PORT_2, 0, HAL_GPIO_LEVEL_HIGH) == ECOS_ERR_INVALID_ARGUMENT);
    assert(hal_gpio_set_level(HAL_GPIO_PORT_1, 16, HAL_GPIO_LEVEL_HIGH) == ECOS_ERR_INVALID_ARGUMENT);
    assert(hal_gpio_configure(HAL_GPIO_PORT_1, 15, &gpio) == ECOS_OK);
    assert(REG_GPIO_1_PADDIR == 0x8000u);

    uint32_t pinmux_before_uart = REG_GPIO_1_IOFCFG;
    assert(pinmux_before_uart == ((1u << 10) | (1u << 11) | (1u << 13)));
    REG_RCU_0_STAT = 0u;
    assert(hal_uart_init(HAL_UART_PORT_1, &uart) == ECOS_OK);
    assert(REG_GPIO_1_IOFCFG == (pinmux_before_uart | 3u));
    assert(REG_GPIO_0_IOFCFG == 0x1ffu);
    assert(REG_UART_1_DIV == 216u && REG_UART_1_LCR == 0x18u);
    assert(hal_clint_get_frequency_hz() == 25000000u);
    assert(hal_timer_init(0, &timer) == ECOS_OK);
    assert(REG_TIMER_0_PSCR == 24u && REG_TIMER_0_CMP == 99u);
    REG_RCU_0_STAT = 1u;
    assert(hal_uart_init(HAL_UART_PORT_1, &uart) == ECOS_OK);
    assert(REG_UART_1_DIV == 867u);
    assert(hal_clint_get_frequency_hz() == 100000000u);
    assert(hal_timer_init(1, &timer) == ECOS_OK);
    assert(REG_TIMER_1_PSCR == 99u);
    assert(hal_timer_init(2, &timer) == ECOS_ERR_INVALID_ARGUMENT);

    uart.baud_rate = 1u;
    assert(hal_uart_init(HAL_UART_PORT_1, &uart) == ECOS_ERR_UNSUPPORTED);
    REG_CLINT_MTIMEL = 123u;
    REG_CLINT_MTIMEH = 456u;
    assert(hal_clint_set_mtime(&time) == ECOS_ERR_UNSUPPORTED);
    assert(hal_clint_get_mtime(&time) == ECOS_OK);
    assert(time.low == 123u && time.high == 456u);
    assert(hal_clint_set_mtimecmp(&time) == ECOS_OK);
    assert(REG_CLINT_MTIMECMPL == 123u && REG_CLINT_MTIMECMPH == 456u);
    assert(hal_qspi_write_8_cs(HAL_QSPI_PORT_0, 0x9f, HAL_QSPI_CS_2) == ECOS_ERR_UNSUPPORTED);
    assert(REG_QSPI_0_STATUS == 0u);
    return 0;
}
