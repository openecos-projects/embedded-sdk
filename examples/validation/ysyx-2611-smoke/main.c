#include "ecos/bsp/console.h"
#include "ecos/driver/clint.h"
#include "ecos/driver/crc.h"
#include "ecos/driver/gpio.h"
#include "ecos/driver/i2c.h"
#include "ecos/driver/pwm.h"
#include "ecos/driver/qspi.h"
#include "ecos/driver/rng.h"
#include "ecos/driver/rcu.h"
#include "ecos/driver/rtc.h"
#include "ecos/driver/archinfo.h"
#include "ecos/driver/timer.h"
#include "ecos/driver/uart.h"
#include "ecos/log.h"
#include <stdint.h>

/* Dedicated SoC validation example: ARCHINFO is the RTL testbench mailbox. */
extern volatile uint32_t ysyx_2611_sim_result;
#define CHECK(expr) do { if (!(expr)) { \
    ECOS_LOGE("ysyx-2611", "check failed at line %u", (unsigned)__LINE__); \
    ysyx_2611_sim_result = 0x0fa115u; for (;;) {} \
} } while (0)

static volatile uint32_t initialized[] = {0x01234567u, 0x89abcdefu, 0xa55ac33cu};
static volatile uint8_t zeroed[37];

static void check_stack(unsigned depth)
{
    volatile uint32_t local[8];
    unsigned i;
    for (i = 0; i < 8; ++i) local[i] = 0x5aa50000u + depth * 8u + i;
    if (depth != 0u) check_stack(depth - 1u);
    for (i = 0; i < 8; ++i) CHECK(local[i] == 0x5aa50000u + depth * 8u + i);
}

int main(void)
{
    ecos_clint_value_t before, after, compare = {0xffffffffu, 0xffffffffu};
    ecos_uart_config_t uart = ECOS_UART_CONFIG_DEFAULT;
    ecos_gpio_config_t output = {ECOS_GPIO_DIRECTION_OUTPUT, ECOS_GPIO_FUNCTION_GPIO};
    ecos_pwm_config_t pwm = {25u, 100u};
    ecos_i2c_config_t i2c = ECOS_I2C_CONFIG_DEFAULT;
    ecos_qspi_config_t qspi = ECOS_QSPI_CONFIG_DEFAULT;
    ecos_rng_config_t rng = ECOS_RNG_CONFIG_DEFAULT;
    ecos_crc_config_t crc = {0xffffffffu, 0xffffffffu, 3u};
    ecos_rcu_config_t rcu = {256u, 0u};
    ecos_rtc_config_t rtc = {4u, 1u};
    uint8_t spi_bytes[133];
    uint32_t first, second;
    uint8_t byte = 0, sent = 0xa5u;
    unsigned limit;

    CHECK(bsp_console_init() == ECOS_OK);
    ECOS_LOGI("ysyx-2611", "SDK smoke start");
    CHECK(initialized[0] == 0x01234567u && initialized[1] == 0x89abcdefu);
    for (unsigned i = 0; i < sizeof(zeroed); ++i) CHECK(zeroed[i] == 0u);
    initialized[2] ^= 0xffffffffu;
    CHECK(initialized[2] == 0x5aa53cc3u);
    check_stack(4u);
    /* Check byte/halfword lane strobes independently of the C startup copy. */
    static volatile union {
        uint32_t word;
        uint16_t half[2];
        uint8_t byte[4];
    } memory;
    memory.word = 0x12345678u;
    memory.byte[1] = 0xabu;
    memory.half[1] = 0xcdefu;
    CHECK(memory.word == 0xcdefab78u);

    CHECK(ecos_gpio_set_function(ECOS_GPIO_PORT_0, 0, ECOS_GPIO_FUNCTION_GPIO) == ECOS_ERR_BUSY);
    CHECK(ecos_gpio_set_level(ECOS_GPIO_PORT_2, 0, ECOS_GPIO_LEVEL_HIGH) == ECOS_ERR_INVALID_ARGUMENT);
    CHECK(ecos_gpio_set_level(ECOS_GPIO_PORT_1, 16, ECOS_GPIO_LEVEL_HIGH) == ECOS_ERR_INVALID_ARGUMENT);
    CHECK(ecos_gpio_set_function(ECOS_GPIO_PORT_1, 14, ECOS_GPIO_FUNCTION_ALT_1) == ECOS_ERR_UNSUPPORTED);
    CHECK(ecos_gpio_configure(ECOS_GPIO_PORT_1, 14, &output) == ECOS_OK);
    CHECK(ecos_gpio_set_level(ECOS_GPIO_PORT_1, 14, ECOS_GPIO_LEVEL_HIGH) == ECOS_OK);
    CHECK(ecos_gpio_get_level(ECOS_GPIO_PORT_1, 14) == ECOS_GPIO_LEVEL_HIGH);
    CHECK(ecos_gpio_set_level(ECOS_GPIO_PORT_1, 14, ECOS_GPIO_LEVEL_LOW) == ECOS_OK);
    CHECK(ecos_gpio_get_level(ECOS_GPIO_PORT_1, 14) == ECOS_GPIO_LEVEL_LOW);

    CHECK(ecos_clint_set_mtime(&compare) == ECOS_ERR_UNSUPPORTED);
    CHECK(ecos_clint_set_mtimecmp(&compare) == ECOS_OK);
    CHECK(ecos_clint_get_mtimecmp(&after) == ECOS_OK);
    CHECK(after.low == compare.low && after.high == compare.high);
    CHECK(ecos_clint_get_mtime(&before) == ECOS_OK);
    CHECK(ecos_timer_get_instance_count() == 2);
    CHECK(ecos_timer_delay_us(0, 100u) == ECOS_OK);
    CHECK(ecos_timer_delay_us(1, 100u) == ECOS_OK);
    CHECK(ecos_clint_get_mtime(&after) == ECOS_OK);
    CHECK(after.high != before.high || after.low > before.low);
    CHECK(ecos_timer_delay_us(2, 1u) == ECOS_ERR_INVALID_ARGUMENT);

    CHECK(ecos_uart_init(ECOS_UART_PORT_1, &uart) == ECOS_OK);
    CHECK(ecos_uart_write(ECOS_UART_PORT_1, &sent, 1u) == 1);
    for (limit = 0; limit < 2000u; ++limit) {
        int result = ecos_uart_try_read(ECOS_UART_PORT_1, &byte);
        CHECK(result >= 0);
        if (result == 1) break;
    }
    CHECK(limit < 2000u && byte == sent);

    CHECK(ecos_pwm_get_instance_count() == 1);
    CHECK(ecos_pwm_init(0, &pwm) == ECOS_OK);
    CHECK(ecos_pwm_set_duty_cycle(0, ECOS_PWM_CHANNEL_0, 50u) == ECOS_OK);
    CHECK(ecos_pwm_set_pulse_ticks(0, ECOS_PWM_CHANNEL_0, 0u) == ECOS_OK);
    CHECK(ecos_pwm_set_pulse_ticks(0, ECOS_PWM_CHANNEL_0, 100u) == ECOS_OK);
    CHECK(ecos_pwm_set_pulse_ticks(0, ECOS_PWM_CHANNEL_0, 101u) == ECOS_ERR_INVALID_ARGUMENT);
    CHECK(ecos_pwm_set_pulse_ticks(0, ECOS_PWM_CHANNEL_0, 50u) == ECOS_OK);
    CHECK(ecos_pwm_start(0) == ECOS_OK);
    CHECK(ecos_timer_delay_us(0, 100u) == ECOS_OK);
    CHECK(ecos_pwm_stop(0) == ECOS_OK);

    CHECK(ecos_i2c_init(0, &i2c) == ECOS_OK);
    CHECK(ecos_i2c_probe(0, 0x50u) == 0); /* No slave attached: exercise NACK/STOP. */
    CHECK(ecos_i2c_deinit(0) == ECOS_OK);
    CHECK(ecos_qspi_init(0, &qspi) == ECOS_OK);
    CHECK(ecos_qspi_write_8_cs(0, 0x9fu, ECOS_QSPI_CS_0) == ECOS_OK);
    CHECK(ecos_qspi_write_8_cs(0, 0x9fu, ECOS_QSPI_CS_1) == ECOS_OK);
    CHECK(ecos_qspi_write_8_cs(0, 0x9fu, ECOS_QSPI_CS_2) == ECOS_ERR_UNSUPPORTED);
    /* The testbench supplies 0x31, 0x32, ... on QSPI IO1, per transaction. */
    CHECK(ecos_qspi_read(0, 0u, 0u, 0u, 0u, 0u, spi_bytes, sizeof(spi_bytes)) == ECOS_OK);
    for (unsigned i = 0; i < sizeof(spi_bytes); ++i) {
        if (spi_bytes[i] != (uint8_t)(0x31u + i))
            ECOS_LOGE("ysyx-2611", "SPI byte %u: got %x", i, (unsigned)spi_bytes[i]);
        CHECK(spi_bytes[i] == (uint8_t)(0x31u + i));
    }
    CHECK(ecos_qspi_write(0, 0u, 0u, 0u, 0u, spi_bytes, sizeof(spi_bytes)) == ECOS_OK);

    CHECK(ecos_rng_init(0, &rng) == ECOS_OK);
    CHECK(ecos_rng_read(0, &first) == ECOS_OK);
    CHECK(ecos_rng_read(0, &second) == ECOS_OK);
    CHECK(first != second);
    /* MSB-first, no reflection; gold values from a bitwise polynomial model. */
    static const uint32_t expected[][2] = {
        {0x32u, 0xc3u}, {0xcf13u, 0xfadbu},
        {0xe158u, 0xe830u}, {0x207575d4u, 0x82db5ce4u}
    };
    for (unsigned mode = 0; mode < 4; ++mode) {
        crc.mode = mode;
        CHECK(ecos_crc_init(0, &crc) == ECOS_OK);
        CHECK(ecos_crc_feed(0, 0x12345678u) == ECOS_OK);
        CHECK(ecos_crc_read(0, &first) == ECOS_OK);
        CHECK(first == expected[mode][0]);
        CHECK(ecos_crc_feed(0, 0x9abcdef0u) == ECOS_OK);
        CHECK(ecos_crc_read(0, &second) == ECOS_OK);
        CHECK(second == expected[mode][1]);
    }
    CHECK(ecos_archinfo_get_system_id(0, &first) == ECOS_OK);
    CHECK(ecos_rcu_init(0, &rcu) == ECOS_OK);
    CHECK(ecos_rcu_get_status(0, &first) == ECOS_OK);
    CHECK((first & ~1u) == 0u);
    CHECK(ecos_rtc_init(0, &rtc) == ECOS_OK);
    CHECK(ecos_rtc_set_counter(0, 0u) == ECOS_OK);
    CHECK(ecos_rtc_set_alarm(0, 4u) == ECOS_OK);
    for (limit = 0; limit < 100u; ++limit) {
        CHECK(ecos_rtc_get_counter(0, &first) == ECOS_OK);
        if (first >= 4u) break;
    }
    CHECK(limit < 100u);
    CHECK(ecos_rtc_alarm_triggered(0) == 1);
    CHECK(ecos_rtc_deinit(0) == ECOS_OK);
    ECOS_LOGI("ysyx-2611", "SDK smoke PASS");
    ysyx_2611_sim_result = 0x050a55u;
    return 0;
}
