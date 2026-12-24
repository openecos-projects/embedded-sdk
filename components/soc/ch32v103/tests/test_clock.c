/* Real drivers and HALs with process-local RCC and peripheral registers. */
#include "ch32v103_clock_internal.h"
#include "ecos/driver/gpio.h"
#include "ecos/driver/i2c.h"
#include "ecos/driver/rcu.h"
#include "ecos/driver/spi.h"
#include "ecos/driver/uart.h"

#include <assert.h>

#define RCC_CTLR CH32V103_REG32(0x40021000u)
#define RCC_CFGR0 CH32V103_REG32(CH32V103_RCC_CFGR0)
#define USART1_BRR CH32V103_REG16(0x40013808u)
#define USART2_BRR CH32V103_REG16(0x40004408u)
#define USART3_BRR CH32V103_REG16(0x40004808u)
#define SPI1_CTLR1 CH32V103_REG16(0x40013000u)
#define SPI2_CTLR1 CH32V103_REG16(0x40003800u)
#define SPI_BAUD(reg) (((reg) >> 3) & 7u)
#define I2C_CTLR2 CH32V103_REG16(0x40005404u)
#define I2C_TRISE CH32V103_REG16(0x40005420u)

static uint32_t words[0x22000u / 4u];
static uint16_t halfwords[0x14000u / 2u];
static unsigned gpio_calls;

volatile uint32_t *ch32v103_test_reg32(uintptr_t address)
{
    uintptr_t offset = address - 0x40000000u;
    assert(offset < sizeof(words) && offset % 4u == 0u);
    return &words[offset / 4u];
}

volatile uint16_t *ch32v103_test_reg16(uintptr_t address)
{
    uintptr_t offset = address - 0x40000000u;
    assert(offset < sizeof(halfwords) && offset % 2u == 0u);
    return &halfwords[offset / 2u];
}

ecos_err_t ecos_gpio_configure(ecos_gpio_port_t port, uint8_t pin,
                               const ecos_gpio_config_t *config)
{
    (void)port;
    (void)pin;
    (void)config;
    ++gpio_calls;
    return ECOS_OK;
}

ecos_err_t ecos_gpio_set_level(ecos_gpio_port_t port, uint8_t pin,
                               ecos_gpio_level_t level)
{
    (void)port;
    (void)pin;
    (void)level;
    ++gpio_calls;
    return ECOS_OK;
}

static void test_clock_ownership(void)
{
    const ecos_uart_config_t uart = ECOS_UART_CONFIG_DEFAULT;
    const ecos_spi_config_t spi = ECOS_SPI_CONFIG_DEFAULT;
    const ecos_i2c_config_t i2c = ECOS_I2C_CONFIG_DEFAULT;
    const ecos_rcu_config_t rcu = {4u, 0u};
    uint32_t status = 0u;

    /* UART before RCU. No separate clock initialization needed after reset. */
    RCC_CTLR = 3u;
    assert(ecos_uart_init(ECOS_UART_PORT_0, &uart) == ECOS_OK);
    assert(USART1_BRR == 69u && RCC_CFGR0 == 0u);
    assert(ecos_spi_init(0u, &spi) == ECOS_OK && SPI_BAUD(SPI1_CTLR1) == 2u);

    /* RCU then peripherals: re-init picks up the new 2 MHz APB frequency. */
    assert(ecos_rcu_init(0u, &rcu) == ECOS_OK);
    assert(ecos_spi_init(0u, &spi) == ECOS_OK && SPI_BAUD(SPI1_CTLR1) == 0u);
    assert(ecos_uart_init(ECOS_UART_PORT_0, &uart) == ECOS_OK);
    assert(USART1_BRR == 17u);
    assert(ecos_i2c_init(0u, &i2c) == ECOS_OK);
    assert(I2C_CTLR2 == 2u && I2C_TRISE == 3u);
    assert(ecos_rcu_get_status(0u, &status) == ECOS_OK && status == 0xC090u);
    assert(ch32v103_get_ahb_clock_hz() == 2000000u);
    assert(ch32v103_get_apb1_clock_hz() == 2000000u);
    assert(ch32v103_get_apb2_clock_hz() == 2000000u);

    /* APB1 /4, APB2 /2. Read back the live dividers for each instance. */
    RCC_CFGR0 = (5u << 8) | (4u << 11);
    assert(ecos_uart_init(ECOS_UART_PORT_0, &uart) == ECOS_OK);
    assert(ecos_uart_init(ECOS_UART_PORT_1, &uart) == ECOS_OK);
    assert(ecos_uart_init(ECOS_UART_PORT_2, &uart) == ECOS_OK);
    assert(USART1_BRR == 35u && USART2_BRR == 17u && USART3_BRR == 17u);
    assert(ecos_spi_init(0u, &spi) == ECOS_OK && SPI_BAUD(SPI1_CTLR1) == 1u);
    assert(ecos_spi_init(1u, &spi) == ECOS_OK && SPI_BAUD(SPI2_CTLR1) == 0u);
    assert(ch32v103_get_apb1_clock_hz() == 2000000u);
    assert(ch32v103_get_apb2_clock_hz() == 4000000u);
    assert(RCC_CFGR0 == ((5u << 8) | (4u << 11)));

    RCC_CFGR0 = 0xA0u; /* APB at 1 MHz */
    assert(ecos_i2c_init(0u, &i2c) == ECOS_ERR_UNSUPPORTED);
    assert(I2C_CTLR2 == 2u && I2C_TRISE == 3u);
    RCC_CFGR0 = 4u; /* External clock, no known rate */
    assert(ecos_uart_init(ECOS_UART_PORT_0, &uart) == ECOS_ERR_UNSUPPORTED);
    assert(ecos_spi_init(0u, &spi) == ECOS_ERR_UNSUPPORTED);
    assert(ecos_rcu_init(0u, &rcu) == ECOS_ERR_TIMEOUT && RCC_CFGR0 == 4u);
}

static void test_limits(void)
{
    ecos_uart_config_t uart = ECOS_UART_CONFIG_DEFAULT;
    ecos_spi_config_t spi = ECOS_SPI_CONFIG_DEFAULT;
    unsigned before = gpio_calls;
    uint16_t previous = SPI1_CTLR1;

    RCC_CFGR0 = 0u;
    uart.baud_rate = 500000u;
    assert(ecos_uart_init(ECOS_UART_PORT_0, &uart) == ECOS_OK && USART1_BRR == 16u);
    uart.baud_rate = 500001u;
    assert(ecos_uart_init(ECOS_UART_PORT_0, &uart) == ECOS_ERR_UNSUPPORTED);
    uart.baud_rate = 100u;
    assert(ecos_uart_init(ECOS_UART_PORT_0, &uart) == ECOS_ERR_UNSUPPORTED);
    assert(USART1_BRR == 16u);
    spi.clock_hz = 10000u;
    assert(ecos_spi_init(0u, &spi) == ECOS_ERR_UNSUPPORTED);
    spi.clock_hz = 31249u;
    assert(ecos_spi_init(0u, &spi) == ECOS_ERR_UNSUPPORTED);
    assert(SPI1_CTLR1 == previous && gpio_calls == before);
    spi.clock_hz = 31250u;
    assert(ecos_spi_init(0u, &spi) == ECOS_OK && SPI_BAUD(SPI1_CTLR1) == 7u);

    RCC_CFGR0 = 0xF0u; /* 15,625 Hz / 256 rounds up to 62 Hz. */
    spi.clock_hz = 61u;
    assert(ecos_spi_init(0u, &spi) == ECOS_ERR_UNSUPPORTED);
    spi.clock_hz = 62u;
    assert(ecos_spi_init(0u, &spi) == ECOS_OK && SPI_BAUD(SPI1_CTLR1) == 7u);
}

int main(void)
{
    test_clock_ownership();
    test_limits();
    return 0;
}
