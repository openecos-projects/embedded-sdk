#include "ecos/cl1_2606/clock.h"
#include "ecos/driver/rcu.h"

#if defined(CONFIG_CL1_2606_SIM_PLL_PASSTHROUGH) || !defined(CONFIG_CL1_2606_ISRAM_BOOT)
#error "Use an ISRAM preload and a PLL that responds to N/OD"
#endif
#if CONFIG_CL1_2606_OSC_HZ != 20000000 && CONFIG_CL1_2606_OSC_HZ != 24000000
#error "The sweep profiles require a 20 or 24 MHz reference"
#endif

#define REF CONFIG_CL1_2606_OSC_HZ
#define MAIL(offset) (*(volatile uint32_t *)(0x01803ff0u - (offset)))
#define CRU(offset) (*(volatile uint32_t *)(0x100a0000u + (offset)))
#define ROW(index) ((volatile uint32_t *)(0x01803f00u + 32u * (index)))
#define CHECK(value, expected) do { MAIL(4) = __LINE__; MAIL(8) = (expected); \
    MAIL(12) = (value); if (MAIL(12) != MAIL(8)) goto fail; } while (0)

/* No UART traffic: UART0 is the clock manager's pre-switch probe. Publish
 * each phase to DSRAM before entering code that could stop the processor. */
static void publish(void)
{
    __asm__ volatile("fence.i\n\tfence iorw, iorw" ::: "memory");
}

static volatile uint32_t scratch[256];

static bool memory_check(uint32_t seed)
{
    for (unsigned i = 0; i < 256; ++i) scratch[i] = seed ^ (i * 0x9e3779b9u);
    publish();
    for (unsigned i = 0; i < 256; ++i)
        if (scratch[i] != (seed ^ (i * 0x9e3779b9u))) return false;
    return true;
}

static bool close_to(uint32_t hz, uint32_t target)
{
    uint32_t delta = hz > target ? hz - target : target - hz;
    return delta <= REF / 512u; /* Two counts in 1024 reference cycles. */
}

int main(void)
{
    ecos_rcu_pll_config_t cfg = {
        .n = 32, .select = ECOS_RCU_PLL_SELECT_X1,
        .cpu_div = 2, .axi_div = 2, .ahb_div = 2,
    };
    bool switched = false;
    MAIL(0) = 0x13579bdfu;
    for (unsigned i = 0; i < 5; ++i)
        for (unsigned j = 0; j < 8; ++j) ROW(i)[j] = 0;
    MAIL(16) = 0;
    MAIL(20) = 0xffffffffu; /* No recovery attempted. */
    MAIL(24) = REF;
    publish();
    CHECK(CRU(0x50), 0x111111u);
    CHECK(CRU(0x10) >> 24, 4u);

    /* Reset reference, PLL /8, /4, /2, then reference again. */
    for (unsigned i = 0; i < 5; ++i) {
        volatile uint32_t *row = ROW(i);
        uint32_t target = (i == 4) ? REF : REF << i;
        uint32_t apb = i == 0 || i == 4 ? REF : target / 2u;
        row[0] = target;
        MAIL(16) = (i << 8) | 1u;
        publish();
        if (i == 4) {
            CHECK(cl1_clock_use_reference(), ECOS_OK);
            switched = false;
        } else if (i) {
            cfg.od = (ecos_rcu_pll_od_t)(4u - i);
            cfg.keep_apb = i == 1;
            switched = true;
            CHECK(ecos_rcu_pll_apply(ECOS_RCU_DEFAULT, &cfg), ECOS_OK);
        }
        MAIL(16) = (i << 8) | 2u;
        row[5] = CRU(0x50);
        row[6] = CRU(0x10);
        publish();
        CHECK(row[5], i == 0 || i == 4 ? 0x111111u : i == 1 ? 0x111000u : 0x110000u);
        cl1_clock_rates_t rates;
        CHECK(cl1_clock_measure(&rates), ECOS_OK);
        row[1] = rates.cpu_hz;
        row[2] = rates.axi_hz;
        row[3] = rates.ahb_hz;
        row[4] = rates.apb_hz;
        CHECK(close_to(rates.cpu_hz, target), true);
        CHECK(close_to(rates.axi_hz, target), true);
        CHECK(close_to(rates.ahb_hz, target), true);
        CHECK(close_to(rates.apb_hz, apb), true);
        MAIL(16) = (i << 8) | 3u;
        publish();
        CHECK(memory_check(target), true);
        row[7] = 1;
    }
    MAIL(0) = 0x5a5ac0deu;
    publish();
    return 0;
fail:
    publish();
    if (switched) MAIL(20) = cl1_clock_use_reference();
    MAIL(0) = 0xdeadc0deu;
    publish();
    return 1;
}
