#include "ecos/hal/uart.h"
#include "ysyx_2611_soc.h"

#include <limits.h>

#ifndef CONFIG_YSYX_2611_UART0_CLOCK_HZ
#define CONFIG_YSYX_2611_UART0_CLOCK_HZ 25000000u
#endif
#define UART_LCR_DLAB         0x80u
#define UART_LCR_8N1          0x03u
#define UART_LSR_DATA_READY   0x01u
#define UART_LSR_THR_EMPTY    0x20u

/* UART1: TX = GPIO1[0], RX = GPIO1[1], FUNC0. */
#define UART1_GPIO_MASK       ((uint32_t)0x3u)
#define UART1_LCR_8N1         0x18u
#define UART1_FCR_RESET       0x0Fu
#define UART1_FCR_RUN         0x0Cu
#define UART1_LSR_RX_EMPTY    0x080u
#define UART1_LSR_TX_FULL     0x100u

static int uart_port_is_valid(hal_uart_port_t port)
{
    return port == HAL_UART_PORT_0 || port == HAL_UART_PORT_1;
}

static int uart0_config_is_supported(const hal_uart_config_t *config)
{
    return config->baud_rate != 0u &&
           config->data_bits == 8u &&
           config->stop_bits == 1u &&
           config->parity == HAL_UART_PARITY_NONE;
}


/* Compute the baud divisor with shift-subtract long division. */
static uint32_t uart1_divide(uint32_t numerator, uint32_t denominator)
{
    uint32_t quotient = 0u;
    uint32_t remainder = 0u;
    int bit;

    for (bit = 31; bit >= 0; --bit) {
        remainder = (remainder << 1) | ((numerator >> bit) & 1u);
        if (remainder >= denominator) {
            remainder -= denominator;
            quotient |= (uint32_t)1u << bit;
        }
    }
    return quotient;
}

static ecos_err_t uart1_init(const hal_uart_config_t *config)
{
    uint32_t clock;
    uint32_t divisor;

    /* UART1 supports 8N1 here. Other LCR encodings remain unverified. */
    if (config->data_bits != 8u || config->stop_bits != 1u ||
        config->parity != HAL_UART_PARITY_NONE)
        return ECOS_ERR_UNSUPPORTED;

    clock = ysyx_2611_apb_clock_hz();
    if (config->baud_rate == 0u || config->baud_rate > clock)
        return ECOS_ERR_UNSUPPORTED;
    divisor = uart1_divide(clock + config->baud_rate / 2u, config->baud_rate) - 1u;
    if (divisor < 2u || divisor > 65535u)
        return ECOS_ERR_UNSUPPORTED;

    REG_GPIO_1_IOFCFG |= UART1_GPIO_MASK;
    REG_GPIO_1_PINMUX &= ~UART1_GPIO_MASK;

    REG_UART_1_LCR = 0u;
    REG_UART_1_DIV = divisor;
    REG_UART_1_FCR = UART1_FCR_RESET;
    REG_UART_1_FCR = UART1_FCR_RUN;
    REG_UART_1_LCR = UART1_LCR_8N1;
    return ECOS_OK;
}

static int uart1_write(const uint8_t *data, size_t size)
{
    size_t index;

    for (index = 0u; index < size; ++index) {
        uint32_t polls = HAL_UART_TX_POLL_LIMIT;
        while ((REG_UART_1_LSR & UART1_LSR_TX_FULL) != 0u) {
            if (!--polls) return index ? (int)index : ECOS_ERR_TIMEOUT;
        }
        REG_UART_1_TRX = data[index];
    }
    return (int)size;
}

static int uart1_read(uint8_t *data, size_t size)
{
    size_t index;

    for (index = 0u; index < size; ++index) {
        while ((REG_UART_1_LSR & UART1_LSR_RX_EMPTY) != 0u)
            ;
        data[index] = REG_UART_1_TRX;
    }
    return (int)size;
}

static int uart1_try_read(uint8_t *data)
{
    if ((REG_UART_1_LSR & UART1_LSR_RX_EMPTY) != 0u)
        return 0;

    *data = REG_UART_1_TRX;
    return 1;
}

ecos_err_t hal_uart_init(hal_uart_port_t port,
                         const hal_uart_config_t *config)
{
    if (!uart_port_is_valid(port) || config == NULL)
        return ECOS_ERR_INVALID_ARGUMENT;
    if (port == HAL_UART_PORT_1)
        return uart1_init(config);
    if (!uart0_config_is_supported(config))
        return ECOS_ERR_UNSUPPORTED;

    if (config->baud_rate > CONFIG_YSYX_2611_UART0_CLOCK_HZ / 16u)
        return ECOS_ERR_UNSUPPORTED;
    uint32_t denominator = config->baud_rate << 4;
    uint32_t divisor = uart1_divide(CONFIG_YSYX_2611_UART0_CLOCK_HZ + denominator / 2u,
                                    denominator);
    if (divisor == 0u || divisor > 65535u)
        return ECOS_ERR_UNSUPPORTED;
    REG_UART_0_LC = UART_LCR_DLAB;
    REG_UART_0_TH = (uint8_t)divisor;
    REG_UART_0_IE = (uint8_t)(divisor >> 8);
    REG_UART_0_LC = UART_LCR_8N1;
    REG_UART_0_IE = 0u;
    return ECOS_OK;
}

int hal_uart_write(hal_uart_port_t port, const uint8_t *data, size_t size)
{
    size_t index;

    if (!uart_port_is_valid(port) || (data == NULL && size != 0u) || size > INT_MAX)
        return ECOS_ERR_INVALID_ARGUMENT;
    if (port == HAL_UART_PORT_1)
        return uart1_write(data, size);

    for (index = 0u; index < size; ++index) {
        uint32_t polls = HAL_UART_TX_POLL_LIMIT;
        while ((REG_UART_0_LS & UART_LSR_THR_EMPTY) == 0u) {
            if (!--polls) return index ? (int)index : ECOS_ERR_TIMEOUT;
        }
        REG_UART_0_TH = data[index];
    }
    return (int)size;
}

int hal_uart_read(hal_uart_port_t port, uint8_t *data, size_t size)
{
    size_t index;

    if (!uart_port_is_valid(port) || (data == NULL && size != 0u) || size > INT_MAX)
        return ECOS_ERR_INVALID_ARGUMENT;
    if (port == HAL_UART_PORT_1)
        return uart1_read(data, size);

    for (index = 0u; index < size; ++index) {
        while ((REG_UART_0_LS & UART_LSR_DATA_READY) == 0u)
            ;
        data[index] = REG_UART_0_RB;
    }
    return (int)size;
}

int hal_uart_try_read(hal_uart_port_t port, uint8_t *data)
{
    if (!uart_port_is_valid(port) || data == NULL)
        return ECOS_ERR_INVALID_ARGUMENT;
    if (port == HAL_UART_PORT_1)
        return uart1_try_read(data);
    if ((REG_UART_0_LS & UART_LSR_DATA_READY) == 0u)
        return 0;

    *data = REG_UART_0_RB;
    return 1;
}
