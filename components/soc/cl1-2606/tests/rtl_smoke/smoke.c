#include "ecos/hal/uart.h"
#include "ecos/hal/timer_interrupt.h"
#include "ecos/hal/gpio_interrupt.h"
#include "ecos/hal/clint.h"
#include "ecos/hal/interrupt.h"
#include "ecos/hal/i2c.h"
#include "ecos/driver/qspi.h"
#include "ecos/hal/rcu.h"
#include "ecos/heap.h"

#define REG(address) (*(volatile uint32_t *)(address))
#define STAGE REG(0x01803fecu)
#define RESULT REG(0x01803ff0u)
#define CHECK(condition) do { \
    STAGE = __LINE__; \
    if (!(condition)) { \
        RESULT = 0xdeadc0deu; \
        for (;;) {} \
    } \
} while (0)

static volatile unsigned count;
static volatile unsigned data = 0x11223344;

static void handler(void *arg)
{
    count += (uintptr_t)arg;
}

int main(void)
{
    RESULT = 0x13579bdf;
    uint32_t misa;
    __asm__ volatile("csrr %0, misa" : "=r"(misa));
    CHECK(misa == 0x40001104u); /* RV32IMC, no A extension */
    CHECK(data == 0x11223344 && count == 0);
    CHECK(ecos_heap_alloc(ECOS_HEAP_ZONE_INTERNAL, 128) != 0);
    uint32_t freq;
    CHECK(hal_rcu_pll_get_freq(0, HAL_RCU_CLOCK_CPU, &freq) == 0 && freq == 24000000);
    CHECK(hal_clint_get_frequency_hz() == 6000000);
    hal_clint_value_t before, after;
    CHECK(hal_clint_get_mtime(&before) == 0);
    CHECK(hal_timer_get_instance_count() == 4);
    for (unsigned timer = 0; timer < 4; ++timer)
        CHECK(hal_timer_delay_us(timer, 10) == 0);
    CHECK(hal_clint_get_mtime(&after) == 0 && after.low - before.low >= 240);
    CHECK(hal_gpio_set_direction(1, 7, HAL_GPIO_DIRECTION_OUTPUT) == 0);
    CHECK(hal_gpio_set_level(1, 7, HAL_GPIO_LEVEL_HIGH) == 0 && (REG(0x1006000c) & 128));
    CHECK(hal_gpio_set_level(2, 0, HAL_GPIO_LEVEL_HIGH) == ECOS_ERR_INVALID_ARGUMENT);
    CHECK(hal_gpio_interrupt_set_trigger(0, 0, HAL_GPIO_INTERRUPT_ANYEDGE) == ECOS_ERR_UNSUPPORTED);
    CHECK(hal_interrupt_alloc(7, 1, handler, 0) == ECOS_OK);
    CHECK(hal_gpio_interrupt_handler_add(0, 0, handler, 0, 2) == ECOS_ERR_BUSY);
    CHECK(hal_interrupt_free(7) == ECOS_OK);
    CHECK(hal_gpio_interrupt_handler_add(0, 0, handler, 0, 2) == 0 && REG(0x0c00001c) == 2);
    CHECK(hal_gpio_interrupt_handler_remove(0, 0) == 0);
    const hal_uart_config_t uart = {115200, 8, 1, HAL_UART_PARITY_NONE};
    const hal_uart_config_t uart7 = {115200, 7, 2, HAL_UART_PARITY_EVEN};
    CHECK(hal_uart_init(1, &uart7) == 0 && REG(0x1001100c) == 0x1eu);
    REG(0x10011010) = 0x10u; /* Internal loopback on the second UART. */
    CHECK(hal_uart_write(1, (const uint8_t *)"Z", 1) == 1);
    uint8_t sample = 0;
    for (unsigned limit = 0; limit < 10000 && !hal_uart_try_read(1, &sample); ++limit) {}
    CHECK(sample == 'Z' && !(REG(0x10011014) & 0x1eu));
    CHECK(hal_uart_init(0, &uart) == 0 && hal_uart_init(1, &uart) == 0);
    CHECK(hal_uart_write(0, (const uint8_t *)"ok\n", 3) == 3);
    const ecos_qspi_config_t spi = ECOS_QSPI_CONFIG_DEFAULT;
    const ecos_qspi_config_t custom = {12}, odd = {3};
    CHECK(ecos_qspi_init(0, &odd) == ECOS_ERR_INVALID_ARGUMENT);
    CHECK(ecos_qspi_init(0, &custom) == 0 && REG(0x10040014) == 12);
    CHECK(ecos_qspi_deinit(0) == 0);
    CHECK(ecos_qspi_init(0, &spi) == 0 && REG(0x10040014) == 10);
    CHECK(ecos_qspi_write_8(0, 0x55) == 0);
    CHECK(ecos_qspi_write_16_cs(0, 0x2606, ECOS_QSPI_CS_1) == 0);
    CHECK((REG(0x10040000) >> 16 & 31u) == 15u);
    CHECK(ecos_qspi_write_32x2(0, 0xa5a5a5a5, 0x12345678) == 0);
    CHECK(ecos_qspi_write_32_repeat(0, 0x2606, 33) == ECOS_ERR_INVALID_ARGUMENT);
    CHECK(ecos_qspi_write_32_cs(0, 0, ECOS_QSPI_CS_2) == ECOS_ERR_UNSUPPORTED);
    CHECK(ecos_qspi_write_32_repeat(0, 0x2606, 32) == 0);
    static const uint8_t full_fifo[128] = {0x26, 0x06};
    CHECK(ecos_qspi_write(0, 0, 8, 0, 0, full_fifo, 128) == ECOS_ERR_UNSUPPORTED);
    CHECK(ecos_qspi_write(0, 0, 8, 0, 0, full_fifo, 127) == 0);
    CHECK(!REG(0x10040020) && !REG(0x10040010) && !(REG(0x10040034) & 2u));
    CHECK(ecos_qspi_deinit(0) == 0);
    const hal_i2c_config_t bus = {120};
    CHECK(hal_i2c_init(0, &bus) == 0);
    CHECK(REG(0x10030014) == 120);
    CHECK(hal_i2c_probe(0, 0x56) == 0);
    CHECK(hal_i2c_probe(0, 0x57) == 1);
#ifdef CL1_EEPROM_MODEL_WRITE_TEST
#ifndef CONFIG_CL1_2606_SIM_PLL_PASSTHROUGH
#error "EEPROM writes require the Verilator model configuration"
#endif
    const uint8_t payload[] = {0, 16, 0x55, 0xaa};
    uint8_t rx[2];
    CHECK(hal_i2c_write(0, 0x57, payload, sizeof payload) == 0);
    CHECK(hal_i2c_write_read(0, 0x57, payload, 2, rx, 2) == 0);
    CHECK(rx[0] == 0x55 && rx[1] == 0xaa);
#endif
    CHECK(hal_i2c_deinit(0) == 0);
    const hal_timer_config_t period = {100};
    CHECK(hal_timer_init(3, &period) == 0);
    CHECK(hal_timer_register_callback(3, handler, (void *)3, 1) == 0);
    hal_interrupt_global_enable();
    CHECK(hal_timer_start(3) == 0);
    for (unsigned limit = 0; !count && limit < 100000; ++limit) {}
    hal_interrupt_global_disable();
    CHECK(count == 3);
    CHECK(hal_timer_unregister_callback(3) == 0);
    RESULT = 0x5a5ac0de;
    return 0;
}
