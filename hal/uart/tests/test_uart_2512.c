#include "ecos/hal/uart.h"
#include "uart_2512_registers.h"

#include <assert.h>

volatile uint32_t gpio_cfg, gpio_mux, lcr, uart1_div, trx, lsr;
volatile uint8_t uart0_data, uart0_ie, uart0_lc, uart0_ls;
static volatile uint32_t fifo[2];
static unsigned int writes;

volatile uint32_t *next_fifo_write(void)
{
    assert(writes < 2u);
    return &fifo[writes++];
}

int main(void)
{
    const hal_uart_config_t invalid[] = {
        {0u, 8u, 1u, HAL_UART_PARITY_NONE},
        {50000001u, 8u, 1u, HAL_UART_PARITY_NONE},
        {9600u, 7u, 1u, HAL_UART_PARITY_NONE},
        {9600u, 8u, 2u, HAL_UART_PARITY_NONE},
        {9600u, 8u, 1u, HAL_UART_PARITY_ODD},
    };
    hal_uart_config_t cfg = {115200u, 8u, 1u, HAL_UART_PARITY_NONE};
    const uint32_t pins = 3u << 25;
    const uint8_t tx = 0xa5u;
    uint8_t rx = 0u;

    gpio_cfg = 0x81u;
    gpio_mux = UINT32_MAX;
    assert(hal_uart_init(HAL_UART_PORT_0, &cfg) == ECOS_OK);
    assert(hal_uart_init(HAL_UART_PORT_2, &cfg) == ECOS_ERR_INVALID_ARGUMENT);
    for (size_t i = 0; i < sizeof(invalid) / sizeof(invalid[0]); ++i)
        assert(hal_uart_init(HAL_UART_PORT_1, &invalid[i]) == ECOS_ERR_UNSUPPORTED);
    assert(writes == 0u && uart1_div == 0u && lcr == 0u);
    assert(gpio_cfg == 0x81u && gpio_mux == UINT32_MAX);

    assert(hal_uart_init(HAL_UART_PORT_1, &cfg) == ECOS_OK);
    assert(gpio_cfg == (0x81u | pins) && gpio_mux == ~pins);
    assert(writes == 2u && fifo[0] == 0x0fu && fifo[1] == 0x0cu);
    assert(lcr == 0x1fu && uart1_div == 50000000u / 115200u - 1u);
    writes = 0u;
    cfg.baud_rate = 9600u;
    assert(hal_uart_init(HAL_UART_PORT_1, &cfg) == ECOS_OK);
    assert(uart1_div == 50000000u / 9600u - 1u);
    lsr = 0x100u;
    assert(hal_uart_write(HAL_UART_PORT_1, &tx, 1u) == ECOS_ERR_TIMEOUT && trx == 0u);
    lsr = 0u;
    assert(hal_uart_write(HAL_UART_PORT_1, &tx, 1u) == 1 && trx == tx);
    lsr = 0x80u;
    assert(hal_uart_try_read(HAL_UART_PORT_1, &rx) == 0 && rx == 0u);
    lsr = 0u;
    trx = 0xffu;
    assert(hal_uart_try_read(HAL_UART_PORT_1, &rx) == 1 && rx == 0xffu);
    trx = 0x42u;
    assert(hal_uart_read(HAL_UART_PORT_1, &rx, 1u) == 1 && rx == 0x42u);
    assert(uart0_lc == 3u && uart0_ie == 0u && uart0_data == 13u);
    assert(hal_uart_write(HAL_UART_PORT_0, &tx, 1u) == ECOS_ERR_TIMEOUT);
    assert(uart0_data == 13u);
    uart0_ls = 0x20u;
    assert(hal_uart_write(HAL_UART_PORT_0, &tx, 1u) == 1);
    assert(uart0_data == tx && trx == 0x42u);
    return 0;
}
