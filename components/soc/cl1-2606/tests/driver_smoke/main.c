#include "ecos/driver/clint.h"
#include "ecos/driver/interrupt.h"
#include "ecos/driver/rcu.h"
#include "ecos/driver/timer_interrupt.h"
#include "ecos/driver/uart.h"

/* Dedicated test image, no heap. The SoC testbench watches these DSRAM words. */
#define STAGE (*(volatile uint32_t *)0x01803fecu)
#define RESULT (*(volatile uint32_t *)0x01803ff0u)
#define CHECK(expr) do { STAGE = __LINE__; if (!(expr)) goto fail; } while (0)

static volatile uint32_t cookie = 0x2606u;
static volatile uint32_t fired;

/* Exercise Flash-to-ISRAM relocation as well as .data and .bss startup. */
__attribute__((section(".isram.text"), noinline))
static uint32_t read_cookie(void)
{
    return cookie;
}

static void tick(void *arg)
{
    ecos_timer_stop(0);
    fired = (uintptr_t)arg;
}

int main(void)
{
    const ecos_uart_config_t uart = ECOS_UART_CONFIG_DEFAULT;
    const ecos_timer_config_t period = { .period_us = 1000u };
    ecos_clint_value_t start, now;
    uint32_t hz;

    RESULT = 0x13579bdfu;
    CHECK(read_cookie() == 0x2606u && fired == 0u);
    CHECK(ecos_rcu_pll_get_freq(0, ECOS_RCU_CLOCK_CPU, &hz) == ECOS_OK);
    CHECK(hz == CONFIG_CL1_2606_OSC_HZ && ecos_clint_get_frequency_hz() == hz / 4u);
    CHECK(ecos_uart_init(ECOS_UART_PORT_0, &uart) == ECOS_OK);
    CHECK(ecos_timer_init(0, &period) == ECOS_OK);
    /* Restart a latched period, then stop a second expired period. */
    CHECK(ecos_timer_start(0) == ECOS_OK);
    for (unsigned round = 0; round < 2; ++round) {
        CHECK(ecos_clint_get_mtime(&start) == ECOS_OK);
        while (ecos_timer_is_expired(0) == 0) {
            CHECK(ecos_clint_get_mtime(&now) == ECOS_OK);
            CHECK(now.low - start.low < hz / 40u);
        }
        CHECK(ecos_timer_is_expired(0) == 1);
        if (round == 0) CHECK(ecos_timer_start(0) == ECOS_OK);
        else CHECK(ecos_timer_stop(0) == ECOS_OK);
        CHECK(ecos_timer_is_expired(0) == 0);
    }
    CHECK(ecos_timer_register_callback(0, tick, (void *)1, 1) == ECOS_OK);
    CHECK(ecos_timer_deinit(0) == ECOS_ERR_BUSY);
    CHECK(ecos_clint_get_mtime(&start) == ECOS_OK);
    ecos_interrupt_global_enable();
    CHECK(ecos_timer_start(0) == ECOS_OK);
    do {
        CHECK(ecos_clint_get_mtime(&now) == ECOS_OK);
        CHECK(now.low - start.low < hz / 40u); /* 100 ms at OSC/4 */
    } while (!fired);
    ecos_interrupt_global_disable();
    CHECK(ecos_clint_get_mtime(&now) == ECOS_OK);
    CHECK(fired == 1u && now.low - start.low >= hz / 4000u);
    CHECK(ecos_timer_unregister_callback(0) == ECOS_OK);
    CHECK(ecos_timer_deinit(0) == ECOS_OK);
    CHECK(ecos_uart_write(ECOS_UART_PORT_0, "PASS\r\n", 6) == 6);
    RESULT = 0x5a5ac0deu;
    return 0;

fail:
    ecos_interrupt_global_disable();
    RESULT = 0xdeadc0deu;
    return 1;
}
