#include "ecos/board_resources.h"
#include "ecos/bsp/console.h"
#include "ecos/driver/gpio_interrupt.h"
#include "ecos/driver/interrupt.h"
#include "ecos/validation.h"
#include <stdio.h>

static volatile uint32_t edges;
static int registered;

static void edge(void *arg)
{
    (void)arg;
    ++edges;
}

static void cleanup(ecos_test_context_t *ctx)
{
    const ecos_gpio_pin_t in = ECOS_BOARD_GPIO_DEMO_INPUT;
    ecos_interrupt_global_disable();
    if (registered) {
        int disable = ecos_gpio_interrupt_disable(in.port, in.pin);
        int remove = ecos_gpio_interrupt_handler_remove(in.port, in.pin);
        ECOS_TEST_ASSERT_EQ(ctx, ECOS_OK, disable);
        ECOS_TEST_ASSERT_EQ(ctx, ECOS_OK, remove);
    }
}

static void gpio_edges(ecos_test_context_t *ctx)
{
    const ecos_gpio_pin_t in = ECOS_BOARD_GPIO_DEMO_INPUT;
    const ecos_gpio_config_t config = { ECOS_GPIO_DIRECTION_INPUT, ECOS_GPIO_FUNCTION_GPIO };
    const int idle = ECOS_BOARD_GPIO_DEMO_INPUT_IDLE_LEVEL;
    ecos_interrupt_global_disable();
    ECOS_TEST_ASSERT_EQ(ctx, ECOS_OK, ecos_gpio_configure(in.port, in.pin, &config));
    ECOS_TEST_ASSERT_EQ(ctx, idle, ecos_gpio_get_level(in.port, in.pin));
    ECOS_TEST_ASSERT_EQ(ctx, ECOS_OK, ecos_gpio_interrupt_set_trigger(
        in.port, in.pin, ECOS_GPIO_INTERRUPT_ANYEDGE));
    ECOS_TEST_ASSERT_EQ(ctx, ECOS_OK, ecos_gpio_interrupt_handler_add(in.port, in.pin, edge, NULL, 1u));
    registered = 1;
    ECOS_TEST_ASSERT_EQ(ctx, ECOS_OK, ecos_gpio_interrupt_enable(in.port, in.pin));
    ecos_interrupt_set_threshold(0u);
    ecos_interrupt_global_enable();
    printf("%s ready: 10 pulses\n", ECOS_BOARD_GPIO_DEMO_INPUT_LABEL);
    ECOS_TEST_ASSERT_EQ(ctx, 0u, edges);
    ecos_validation_wait_t wait;
    ECOS_TEST_ASSERT_EQ(ctx, ECOS_OK, ecos_validation_wait_start(&wait, 8000u));
    while (edges < 20)
        ECOS_TEST_ASSERT_EQ(ctx, ECOS_OK, ecos_validation_wait_poll(&wait));
    ECOS_TEST_ASSERT_EQ(ctx, ECOS_OK, ecos_validation_wait_finish(&wait));
    /* Observe a bounded quiet interval before closing the capture. */
    for (unsigned i = 0; i < 1000000u && edges == 20; ++i) {
    }
    ecos_interrupt_global_disable();
    printf("ECOS_OBS edges-%u\n", (unsigned)edges);
    ECOS_TEST_ASSERT_EQ(ctx, 20u, edges);
    ECOS_TEST_ASSERT_EQ(ctx, idle, ecos_gpio_get_level(in.port, in.pin));
}

int main(void)
{
    const ecos_test_case_t test = ECOS_TEST_CASE(gpio_edges);
    if (bsp_console_init() != ECOS_OK)
        return 1;
    return ecos_validation_run(test, cleanup);
}
