#ifndef TEST_UART_2512_REGISTERS_H
#define TEST_UART_2512_REGISTERS_H

#include <stdint.h>

/* Capture both FIFO control writes so a missing reset cannot go unnoticed. */
extern volatile uint32_t gpio_cfg, gpio_mux, lcr, uart1_div, trx, lsr;
extern volatile uint8_t uart0_data, uart0_ie, uart0_lc, uart0_ls;
volatile uint32_t *next_fifo_write(void);

#define REG_GPIO_0_IOFCFG gpio_cfg
#define REG_GPIO_0_PINMUX gpio_mux
#define REG_UART_1_LCR lcr
#define REG_UART_1_DIV uart1_div
#define REG_UART_1_FCR (*next_fifo_write())
#define REG_UART_1_TRX trx
#define REG_UART_1_LSR lsr
#define REG_UART_0_TH uart0_data
#define REG_UART_0_RB uart0_data
#define REG_UART_0_IE uart0_ie
#define REG_UART_0_LC uart0_lc
#define REG_UART_0_LS uart0_ls

#endif
