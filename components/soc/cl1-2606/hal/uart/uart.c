#include "ecos/hal/uart.h"
#include "cl1_2606_soc.h"

#include <limits.h>

#define UART_DATA(base) CL1_2606_MMIO32((base) + 0x00u)
#define UART_DLH(base)  CL1_2606_MMIO32((base) + 0x04u)
#define UART_FCR(base)  CL1_2606_MMIO32((base) + 0x08u)
#define UART_LCR(base)  CL1_2606_MMIO32((base) + 0x0cu)
#define UART_MCR(base)  CL1_2606_MMIO32((base) + 0x10u)
#define UART_LSR(base)  CL1_2606_MMIO32((base) + 0x14u)
#define UART_USR(base)  CL1_2606_MMIO32((base) + 0x7cu)

static uintptr_t uart_base(hal_uart_port_t port)
{
    switch (port) {
    case HAL_UART_PORT_0: return CL1_2606_UART0_BASE_ADDR;
    case HAL_UART_PORT_1: return CL1_2606_UART1_BASE_ADDR;
    default: return 0u;
    }
}

ecos_err_t hal_uart_init(hal_uart_port_t port, const hal_uart_config_t *config)
{
    uintptr_t base = uart_base(port);
    if (!base || !config || !config->baud_rate)
        return ECOS_ERR_INVALID_ARGUMENT;
    if (config->data_bits < 5 || config->data_bits > 8 ||
        (config->stop_bits != 1 && config->stop_bits != 2) ||
        (unsigned)config->parity > HAL_UART_PARITY_EVEN)
        return ECOS_ERR_INVALID_ARGUMENT;
    /* DW UART encodes 1.5 rather than 2 stop bits for 5-bit words. */
    if (config->data_bits == 5 && config->stop_bits == 2)
        return ECOS_ERR_UNSUPPORTED;
    uint32_t format = config->data_bits - 5u;
    if (config->stop_bits == 2) format |= 4u;
    if (config->parity != HAL_UART_PARITY_NONE) format |= 8u;
    if (config->parity == HAL_UART_PARITY_EVEN) format |= 16u;

    uint32_t clock = port == HAL_UART_PORT_0 ?
        cl1_2606_clock_hz(REG_CRU_CLK_STATUS & (1u << 20), REG_CRU_CLK_DIV1 >> 8) :
        cl1_2606_clock_hz(REG_CRU_CLK_STATUS1 & 1u, REG_CRU_CLK_DIV2);
    if (config->baud_rate > clock / 16u)
        return ECOS_ERR_UNSUPPORTED;
    uint32_t divisor = (clock / config->baud_rate + 8u) / 16u;
    if (divisor > 0xffffu)
        return ECOS_ERR_UNSUPPORTED;
    if (UART_USR(base) & 1u)
        return ECOS_ERR_BUSY;
    UART_LCR(base) = format | 0x80u;
    UART_DATA(base) = divisor & 0xffu;
    UART_DLH(base) = divisor >> 8;
    UART_LCR(base) = format;
    UART_MCR(base) = 0u;
    UART_FCR(base) = 7u;
    return ECOS_OK;
}

int hal_uart_write(hal_uart_port_t port, const uint8_t *data, size_t size)
{
    uintptr_t base = uart_base(port);
    if (!base || (!data && size) || size > INT_MAX)
        return ECOS_ERR_INVALID_ARGUMENT;
    for (size_t index = 0; index < size; ++index) {
        uint32_t polls = HAL_UART_TX_POLL_LIMIT;
        while (!(UART_LSR(base) & 0x20u)) {
            if (!--polls) return index ? (int)index : ECOS_ERR_TIMEOUT;
        }
        UART_DATA(base) = data[index];
    }
    return (int)size;
}

int hal_uart_try_read(hal_uart_port_t port, uint8_t *data)
{
    uintptr_t base = uart_base(port);
    if (!base || !data)
        return ECOS_ERR_INVALID_ARGUMENT;
    if (!(UART_LSR(base) & 1u))
        return 0;
    *data = (uint8_t)UART_DATA(base);
    return 1;
}

int hal_uart_read(hal_uart_port_t port, uint8_t *data, size_t size)
{
    if (!uart_base(port) || (!data && size) || size > INT_MAX)
        return ECOS_ERR_INVALID_ARGUMENT;
    for (size_t index = 0; index < size; ++index)
        while (hal_uart_try_read(port, &data[index]) == 0)
            ;
    return (int)size;
}
