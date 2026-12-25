#include "ecos/bsp/console.h"
#include "ecos/driver/interrupt.h"
#include "ecos/driver/timer_interrupt.h"
#include "ecos/validation.h"
#include <stdio.h>

static volatile uint32_t ticks;
static int initialized, registered, started;

static void tick(void *arg)
{
    (void)arg;
    ++ticks;
}

static void cleanup(ecos_test_context_t *ctx)
{
    ecos_interrupt_global_disable();
    int stop = started ? ecos_timer_stop(ECOS_TIMER_DEFAULT) : ECOS_OK;
    int remove = registered ? ecos_timer_unregister_callback(ECOS_TIMER_DEFAULT) : ECOS_OK;
    int deinit = initialized ? ecos_timer_deinit(ECOS_TIMER_DEFAULT) : ECOS_OK;
    ECOS_TEST_ASSERT_EQ(ctx, ECOS_OK, stop);
    ECOS_TEST_ASSERT_EQ(ctx, ECOS_OK, remove);
    ECOS_TEST_ASSERT_EQ(ctx, ECOS_OK, deinit);
}

static void timer_irq(ecos_test_context_t *ctx)
{
    const ecos_timer_config_t config = { 1000000u };
    const ecos_timer_id_t timer = ECOS_TIMER_DEFAULT;
    ecos_interrupt_global_disable();
    ECOS_TEST_ASSERT_EQ(ctx, ECOS_OK, ecos_timer_init(timer, &config));
    initialized = 1;
    for (unsigned round = 1; round <= 2; ++round) {
        ticks = 0;
        ECOS_TEST_ASSERT_EQ(ctx, ECOS_OK, ecos_timer_register_callback(timer, tick, NULL, 1u));
        registered = 1;
        ecos_interrupt_set_threshold(0u);
        ECOS_TEST_ASSERT_EQ(ctx, ECOS_OK, ecos_timer_start(timer));
        started = 1;
        ecos_interrupt_global_enable();
        for (unsigned expected = 1; expected <= 3; ++expected) {
            ecos_validation_wait_t wait;
            ECOS_TEST_ASSERT_EQ(ctx, ECOS_OK, ecos_validation_wait_start(&wait, 2500u));
            while (ticks < expected)
                ECOS_TEST_ASSERT_EQ(ctx, ECOS_OK, ecos_validation_wait_poll(&wait));
            ECOS_TEST_ASSERT_EQ(ctx, ECOS_OK, ecos_validation_wait_finish(&wait));
            unsigned observed = ticks;
            printf("ECOS_OBS round-%u.tick-%u\n", round, observed);
            ECOS_TEST_ASSERT_EQ(ctx, expected, observed);
        }
        ecos_interrupt_global_disable();
        ECOS_TEST_ASSERT_EQ(ctx, ECOS_OK, ecos_timer_stop(timer));
        started = 0;
        ECOS_TEST_ASSERT_EQ(ctx, ECOS_OK, ecos_timer_unregister_callback(timer));
        registered = 0;
        ECOS_TEST_ASSERT_EQ(ctx, 3u, ticks);
    }
}

int main(void)
{
    const ecos_test_case_t test = ECOS_TEST_CASE(timer_irq);
    if (bsp_console_init() != ECOS_OK)
        return 1;
    return ecos_validation_run(test, cleanup);
}
