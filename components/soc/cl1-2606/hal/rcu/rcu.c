#include "ecos/hal/rcu.h"
#include "cl1_2606_soc.h"

#define MAIN_SELECT_MASK  0x1111u
#define FLASH_UART_MASK   0x110000u
#define AUX_SELECT_MASK   0x11111u
#define PLL_READY         (1u << 2)
#define PLL_ENABLE        1u
#define PLL_BYPASS        (1u << 4)

ecos_err_t hal_rcu_init(hal_rcu_id_t id, const hal_rcu_config_t *config)
{
    return id == HAL_RCU_ID_0 && config ? ECOS_ERR_UNSUPPORTED : ECOS_ERR_INVALID_ARGUMENT;
}

ecos_err_t hal_rcu_deinit(hal_rcu_id_t id)
{
    return id == HAL_RCU_ID_0 ? ECOS_ERR_UNSUPPORTED : ECOS_ERR_INVALID_ARGUMENT;
}

ecos_err_t hal_rcu_get_status(hal_rcu_id_t id, uint32_t *status)
{
    if (id != HAL_RCU_ID_0 || !status)
        return ECOS_ERR_INVALID_ARGUMENT;
    *status = REG_CRU_CLK_STATUS;
    return ECOS_OK;
}

ecos_err_t hal_rcu_pll_get_freq(hal_rcu_id_t id, hal_rcu_clock_domain_t domain,
                                uint32_t *freq_hz)
{
    if (id != HAL_RCU_ID_0 || !freq_hz || (unsigned)domain > HAL_RCU_CLOCK_APB)
        return ECOS_ERR_INVALID_ARGUMENT;
    if (domain == HAL_RCU_CLOCK_PLL) {
        *freq_hz = cl1_2606_pll_hz();
        return ECOS_OK;
    }
    unsigned index = domain - HAL_RCU_CLOCK_CPU;
    *freq_hz = cl1_2606_clock_hz(REG_CRU_CLK_STATUS & (1u << (index * 4u)),
                                 REG_CRU_CLK_DIV0 >> (index * 8u));
    return *freq_hz ? ECOS_OK : ECOS_ERR_INVALID_STATE;
}

static bool valid_divider(uint8_t value)
{
    return value >= 2u && (value & 1u) == 0u;
}

__attribute__((section(".isram.text")))
ecos_err_t hal_rcu_pll_apply(hal_rcu_id_t id, const hal_rcu_pll_config_t *config)
{
#ifdef CONFIG_CL1_2606_SIM_PLL_PASSTHROUGH
    return ECOS_ERR_UNSUPPORTED;
#endif
    if (id != HAL_RCU_ID_0 || !config || config->n <= 16u || config->n > 63u ||
        (unsigned)config->od > HAL_RCU_PLL_OD_8 || config->settle_ticks > INT32_MAX ||
        !valid_divider(config->cpu_div) || !valid_divider(config->axi_div) ||
        !valid_divider(config->ahb_div))
        return ECOS_ERR_INVALID_ARGUMENT;
    if (config->select != HAL_RCU_PLL_SELECT_X1)
        return ECOS_ERR_UNSUPPORTED;
    uint32_t vco = CL1_2606_OSC_HZ * config->n;
    if (vco < 500000000u || vco > 1200000000u)
        return ECOS_ERR_INVALID_ARGUMENT;

    uint32_t select = REG_CRU_CLK_STATUS;
    uint32_t apb_div = REG_CRU_CLK_DIV0 & 0xff000000u;
    if ((select & (MAIN_SELECT_MASK | FLASH_UART_MASK)) !=
        (MAIN_SELECT_MASK | FLASH_UART_MASK) ||
        (REG_CRU_CLK_STATUS1 & AUX_SELECT_MASK) != AUX_SELECT_MASK)
        return ECOS_ERR_BUSY;
    if (!config->keep_apb && !valid_divider(apb_div >> 24))
        return ECOS_ERR_INVALID_STATE;

    uint32_t control = REG_CRU_PLL_CTRL3 & ~(PLL_ENABLE | PLL_BYPASS);
    REG_CRU_PLL_CTRL3 = control;
    REG_CRU_PLL_CTRL0 = (REG_CRU_PLL_CTRL0 & ~(3u << 12)) | ((uint32_t)config->od << 12);
    REG_CRU_PLL_CTRL2 = (REG_CRU_PLL_CTRL2 & ~(63u << 8)) | ((uint32_t)config->n << 8);
    REG_CRU_CLK_DIV0 = apb_div | ((uint32_t)config->ahb_div << 16) |
                       ((uint32_t)config->axi_div << 8) | config->cpu_div;
    REG_CRU_PLL_CTRL3 = control | PLL_ENABLE;
    uint32_t start = REG_CLINT_MTIME_LOW;
    while (!(REG_CRU_PLL_STATUS & PLL_READY)) {
        if (REG_CLINT_MTIME_LOW - start >= CL1_2606_CLINT_MTIME_FREQ_HZ / 100u)
            return ECOS_ERR_TIMEOUT;
    }
    start = REG_CLINT_MTIME_LOW;
    uint32_t ticks = config->settle_ticks ? config->settle_ticks : 200u;
    while (REG_CLINT_MTIME_LOW - start < ticks)
        ;
    REG_CRU_CLK_CTRL = (select & ~MAIN_SELECT_MASK) | (config->keep_apb ? 0x1000u : 0u);
    __asm__ volatile("fence iorw, iorw\n\tfence.i" ::: "memory");
    return ECOS_OK;
}
