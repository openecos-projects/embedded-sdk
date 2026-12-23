#include "ecos/cl1_2606/clock.h"
#include "ecos/cl1_2606/i2s.h"
#include "ecos/driver/rcu.h"
#include "ecos/cl1_2606/mshc.h"

#define MAIL(offset) (*(volatile uint32_t *)(0x01803ff0u - (offset)))
#define CRU(offset) (*(volatile uint32_t *)(0x100a0000u + (offset)))
#define CHECK(expr, expected) do { MAIL(4) = __LINE__; MAIL(8) = (expected); \
    MAIL(12) = (expr); if (MAIL(12) != MAIL(8)) goto fail; } while (0)

static uint32_t mie(void)
{
    uint32_t value;
    __asm__ volatile("csrr %0, mstatus" : "=r"(value));
    return value & 8u;
}

static int verify(uint32_t cpu, uint32_t ahb, uint32_t apb)
{
    cl1_clock_rates_t r;
    if (cl1_clock_measure(&r) != ECOS_OK) return 0;
    uint32_t tolerance = CONFIG_CL1_2606_OSC_HZ / 512u;
    return r.cpu_hz - cpu + tolerance <= 2u * tolerance &&
           r.axi_hz - cpu + tolerance <= 2u * tolerance &&
           r.ahb_hz - ahb + tolerance <= 2u * tolerance &&
           r.apb_hz - apb + tolerance <= 2u * tolerance;
}

int main(void)
{
    MAIL(0) = 0x13579bdf;
    uint32_t ref = CONFIG_CL1_2606_OSC_HZ, rate, irq = mie();
    uint32_t div = CRU(0x10), aux = CRU(0x14), counters = CRU(0x0c);
    uint32_t od = CRU(0x40), n = CRU(0x48), enable = CRU(0x4c) & 0x11u;
    ecos_rcu_pll_config_t c = { 44, ECOS_RCU_PLL_SELECT_X1, ECOS_RCU_PLL_OD_2,
                                2, 2, 4, true, 0 };
    CHECK(verify(ref, ref, ref), 1);
    CHECK(ecos_rcu_pll_apply(0, &c), ECOS_ERR_INVALID_ARGUMENT);
    c.n = 32;
    c.od = ECOS_RCU_PLL_OD_8;
    c.cpu_div = 3;
    CHECK(ecos_rcu_pll_apply(0, &c), ECOS_ERR_INVALID_ARGUMENT);
    c.cpu_div = 2;
    CHECK(cl1_i2s_init(CL1_I2S_TX, 750000u, &rate), ECOS_OK);
    CHECK(ecos_rcu_pll_apply(0, &c), ECOS_ERR_BUSY);
    CHECK(cl1_clock_use_reference(), ECOS_ERR_BUSY);
    CHECK(cl1_i2s_deinit(), ECOS_OK);
    CHECK(CRU(0x10), div);
    CHECK(CRU(0x40), od);
    CHECK(CRU(0x48), n);
    CHECK(CRU(0x4c) & 0x11u, enable);
#ifdef CL1_PLL_SD_TEST
    /* Reset N=32, OD=/2. Keep the card below REF to retain the OD loan. */
    CHECK(cl1_sd_init(16000000u, 1), ECOS_OK);
    CHECK((CRU(0x40) >> 12) & 3u, 3u);
    CHECK(ecos_rcu_pll_apply(0, &c), ECOS_ERR_BUSY);
    CHECK(cl1_i2s_init(CL1_I2S_TX, 750000u, &rate), ECOS_ERR_BUSY);
    CHECK(cl1_sd_set_clock(ref), ECOS_OK);
    CHECK(CRU(0x40), od);
    CHECK(cl1_sd_set_clock(400000u), ECOS_OK);
    CHECK((CRU(0x40) >> 12) & 3u, 3u);
    CHECK(cl1_sd_set_clock(100000u), ECOS_ERR_UNSUPPORTED);
    CHECK(cl1_sd_status().ready, false);
    CHECK(CRU(0x40), od);
    CHECK(CRU(0x14), aux);
    CHECK(cl1_sd_deinit(), ECOS_OK);
#endif
    __asm__ volatile("csrsi mstatus, 8" ::: "memory");
#if defined(CL1_PLL_FAULT_TEST) || defined(CL1_PLL_TIMEOUT_TEST)
#ifdef CL1_PLL_TIMEOUT_TEST
    /* Suppress READY only while the requested OD=/8 is active. */
    CHECK(ecos_rcu_pll_apply(0, &c), ECOS_ERR_TIMEOUT);
#else
    /* Run on a model that asserts READY but produces a wrong frequency. */
    CHECK(ecos_rcu_pll_apply(0, &c), ECOS_ERR_IO);
#endif
    CHECK(mie(), 8);
    CHECK(CRU(0x10), div);
    CHECK(CRU(0x40), od);
    CHECK(CRU(0x48), n);
    CHECK(CRU(0x4c) & 0x11u, enable);
#else
    CHECK(ecos_rcu_pll_apply(0, &c), ECOS_OK);
    CHECK(mie(), 8);
    CHECK(verify(ref * 2u, ref, ref), 1);
    __asm__ volatile("csrci mstatus, 8" ::: "memory");
    c.n = 28;
    c.keep_apb = false;
    CHECK(ecos_rcu_pll_apply(0, &c), ECOS_OK);
    CHECK(mie(), 0);
    CHECK(verify(ref * 7u / 4u, ref * 7u / 8u, ref * 7u / 8u), 1);
    c.keep_apb = true;
    CHECK(ecos_rcu_pll_apply(0, &c), ECOS_ERR_BUSY);
    CHECK(cl1_clock_use_reference(), ECOS_OK);
    CHECK(mie(), 0);
#endif
    CHECK(CRU(0x50), 0x111111u);
    CHECK(CRU(0x14), aux);
    CHECK(CRU(0x0c), counters);
    CHECK(verify(ref, ref, ref), 1);
    if (irq) __asm__ volatile("csrsi mstatus, 8" ::: "memory");
    else __asm__ volatile("csrci mstatus, 8" ::: "memory");
    MAIL(0) = 0x5a5ac0de;
    return 0;
fail:
    MAIL(0) = 0xdeadc0de;
    return 1;
}
