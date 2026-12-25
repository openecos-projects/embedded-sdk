#include "ecos/board_resources.h"
#include "ecos/bsp/console.h"
#include "ecos/validation.h"
#include <stdio.h>

static int output_claimed;

static void restore(ecos_test_context_t *ctx)
{
    const ecos_gpio_pin_t out = ECOS_BOARD_GPIO_DEMO_OUTPUT;
    if (output_claimed)
        ECOS_TEST_ASSERT_EQ(ctx, ECOS_OK, ecos_gpio_set_level(
            out.port, out.pin, ECOS_BOARD_GPIO_DEMO_OUTPUT_INITIAL_LEVEL));
}

static void gpio_cycle(ecos_test_context_t *ctx)
{
    const ecos_gpio_pin_t in = ECOS_BOARD_GPIO_DEMO_INPUT;
    const ecos_gpio_pin_t out = ECOS_BOARD_GPIO_DEMO_OUTPUT;
    const ecos_gpio_config_t input = { ECOS_GPIO_DIRECTION_INPUT, ECOS_GPIO_FUNCTION_GPIO };
    const ecos_gpio_config_t output = { ECOS_GPIO_DIRECTION_OUTPUT, ECOS_GPIO_FUNCTION_GPIO };
    static const char *const stages[] = { "idle", "active", "restored" };
    const int idle = ECOS_BOARD_GPIO_DEMO_INPUT_IDLE_LEVEL;
    const int initial = ECOS_BOARD_GPIO_DEMO_OUTPUT_INITIAL_LEVEL;
    ECOS_TEST_ASSERT(ctx, in.port != out.port || in.pin != out.pin);
    ECOS_TEST_ASSERT_EQ(ctx, ECOS_OK, ecos_gpio_configure(in.port, in.pin, &input));
    ECOS_TEST_ASSERT_EQ(ctx, ECOS_OK, ecos_gpio_set_level(out.port, out.pin, initial));
    output_claimed = 1;
    ECOS_TEST_ASSERT_EQ(ctx, ECOS_OK, ecos_gpio_configure(out.port, out.pin, &output));
    for (unsigned stage = 0; stage < 3; ++stage) {
        int expected = stage == 1 ? !idle : idle;
        int level = stage == 1 ? !initial : initial;
        printf("wait %s=%d\n", ECOS_BOARD_GPIO_DEMO_INPUT_LABEL, expected);
        unsigned stable = 0;
        ecos_validation_wait_t wait;
        ECOS_TEST_ASSERT_EQ(ctx, ECOS_OK, ecos_validation_wait_start(&wait, 8000u));
        while (stable < 32) {
            ECOS_TEST_ASSERT_EQ(ctx, ECOS_OK, ecos_validation_wait_poll(&wait));
            int sample = ecos_gpio_get_level(in.port, in.pin);
            ECOS_TEST_ASSERT(ctx, sample == 0 || sample == 1);
            stable = sample == expected ? stable + 1 : 0;
        }
        ECOS_TEST_ASSERT_EQ(ctx, ECOS_OK, ecos_validation_wait_finish(&wait));
        ECOS_TEST_ASSERT_EQ(ctx, ECOS_OK, ecos_gpio_set_level(out.port, out.pin, level));
        printf("ECOS_OBS %s\n", stages[stage]);
        printf("input=%d requested %s=%d\n", expected, ECOS_BOARD_GPIO_DEMO_OUTPUT_LABEL, level);
    }
}

int main(void)
{
    const ecos_test_case_t test = ECOS_TEST_CASE(gpio_cycle);
    if (bsp_console_init() != ECOS_OK)
        return 1;
    return ecos_validation_run(test, restore);
}
