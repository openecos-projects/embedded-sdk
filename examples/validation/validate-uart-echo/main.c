#include "ecos/bsp/console.h"
#include "ecos/bsp_resources.h"
#include "ecos/driver/uart.h"
#include "ecos/validation.h"
#include <stdio.h>

static int receive(ecos_validation_wait_t *wait, uint8_t *buffer, unsigned size)
{
    for (unsigned i = 0; i < size; ++i) {
        int result;
        do {
            ECOS_RETURN_ON_ERROR(ecos_validation_wait_poll(wait));
            result = ecos_uart_try_read(ECOS_BOARD_CONSOLE_UART, buffer + i);
        } while (result == 0);
        if (result != 1)
            return ECOS_ERR_IO;
    }
    return ecos_validation_wait_finish(wait);
}

static void uart_echo(ecos_test_context_t *ctx)
{
    uint8_t start[14]; /* START + space + 8 lower-case hex digits, no newline */
    static uint8_t block[256];
    unsigned first_bad = 4096;
    /* Arm before releasing the peer to transmit, including between blocks. */
    ecos_validation_wait_t wait;
    ECOS_TEST_ASSERT_EQ(ctx, ECOS_OK, ecos_validation_wait_start(&wait, 10000u));
    printf("ECOS_ECHO READY 1 16 256\n");
    ECOS_TEST_ASSERT_EQ(ctx, ECOS_OK, receive(&wait, start, sizeof(start)));
    ECOS_TEST_ASSERT_MEM_EQ(ctx, "START ", start, 6);
    for (unsigned i = 6; i < sizeof(start); ++i) {
        uint8_t c = start[i];
        ECOS_TEST_ASSERT(ctx, (c >= '0' && c <= '9') || (c >= 'a' && c <= 'f'));
    }
    ECOS_TEST_ASSERT_EQ(ctx, ECOS_OK, ecos_validation_wait_start(&wait, 2000u));
    printf("ECOS_ECHO ACK ");
    ECOS_TEST_ASSERT_EQ(ctx, 8, ecos_uart_write(ECOS_BOARD_CONSOLE_UART, start + 6, 8));
    printf("\n");
    for (unsigned n = 0; n < 16; ++n) {
        ECOS_TEST_ASSERT_EQ(ctx, ECOS_OK, receive(&wait, block, sizeof(block)));
        for (unsigned i = 0; i < sizeof(block); ++i) {
            if (block[i] != i && first_bad == 4096)
                first_bad = n * 256 + i;
        }
        if (n < 15)
            ECOS_TEST_ASSERT_EQ(ctx, ECOS_OK, ecos_validation_wait_start(&wait, 2000u));
        ECOS_TEST_ASSERT_EQ(ctx, 256, ecos_uart_write(ECOS_BOARD_CONSOLE_UART, block, sizeof(block)));
    }
    printf("ECOS_ECHO DONE 4096\n");
    if (first_bad < 4096)
        printf("first_bad=%u\n", first_bad);
    ECOS_TEST_ASSERT_EQ(ctx, 4096u, first_bad);
}

int main(void)
{
    const ecos_test_case_t test = ECOS_TEST_CASE(uart_echo);
    if (bsp_console_init() != ECOS_OK)
        return 1;
    return ecos_validation_run(test, NULL);
}
