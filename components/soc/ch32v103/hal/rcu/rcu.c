/* CH32V103 RCC clock/reset backend.
 * The target boots from HSI at 8 MHz.  This backend exposes status and a
 * conservative HSI/AHB/APB divider configuration; PLL/HSE switching is kept
 * out of the capability list until a board crystal and clock contract are
 * selected explicitly.
 */
#include "ecos/hal/rcu.h"
#include "ch32v103_clock_internal.h"

#include <stddef.h>
#include <stdint.h>

#define REG32 CH32V103_REG32
#define RCC_CTLR       REG32(0x40021000u)
#define RCC_CFGR0      REG32(CH32V103_RCC_CFGR0)

#define RCC_HSION      0x00000001u
#define RCC_HSIRDY     0x00000002u
#define RCC_SW         0x00000003u
#define RCC_SW_HSI     0x00000000u
#define RCC_SWS        0x0000000Cu
#define RCC_HPRE       0x000000F0u
#define RCC_PPRE1      0x00000700u
#define RCC_PPRE2      0x00003800u
#define RCC_ADCPRE     0x0000C000u
#define RCC_TIMEOUT    200000u

static int valid_id(hal_rcu_id_t id)
{
    return id == HAL_RCU_ID_0;
}

static ecos_err_t wait_hsi(void)
{
    uint32_t timeout = RCC_TIMEOUT;
    RCC_CTLR |= RCC_HSION;
    while ((RCC_CTLR & RCC_HSIRDY) == 0u) {
        if (timeout-- == 0u)
            return ECOS_ERR_TIMEOUT;
    }
    return ECOS_OK;
}

ecos_err_t hal_rcu_init(hal_rcu_id_t id, const hal_rcu_config_t *config)
{
    ecos_err_t result;
    uint32_t divider;
    uint32_t timeout = RCC_TIMEOUT;
    uint32_t hpre;

    if (!valid_id(id) || config == NULL || config->clock_divider == 0u)
        return ECOS_ERR_INVALID_ARGUMENT;
    if (config->control != 0u)
        return ECOS_ERR_UNSUPPORTED;
    /* clock_divider is the desired HSI-derived AHB divider. */
    divider = config->clock_divider;
    switch (divider) {
    case 1u: hpre = 0u; break;
    case 2u: hpre = 0x80u; break;
    case 4u: hpre = 0x90u; break;
    case 8u: hpre = 0xA0u; break;
    case 16u: hpre = 0xB0u; break;
    case 64u: hpre = 0xC0u; break;
    case 128u: hpre = 0xD0u; break;
    case 256u: hpre = 0xE0u; break;
    case 512u: hpre = 0xF0u; break;
    default: return ECOS_ERR_INVALID_ARGUMENT;
    }
    result = wait_hsi();
    if (result != ECOS_OK)
        return result;
    /* No PLL/HSE assumption: select HSI before changing dividers. */
    RCC_CFGR0 = (RCC_CFGR0 & ~RCC_SW) | RCC_SW_HSI;
    while ((RCC_CFGR0 & RCC_SWS) != 0u) {
        if (timeout-- == 0u)
            return ECOS_ERR_TIMEOUT;
    }
    /* Keep APB buses at the selected AHB frequency and use a legal ADC clock. */
    RCC_CFGR0 = (RCC_CFGR0 & ~(RCC_HPRE | RCC_PPRE1 | RCC_PPRE2 | RCC_ADCPRE)) |
                hpre | RCC_ADCPRE;
    return ECOS_OK;
}

ecos_err_t hal_rcu_deinit(hal_rcu_id_t id)
{
    if (!valid_id(id)) return ECOS_ERR_INVALID_ARGUMENT;
    return ECOS_OK;
}

ecos_err_t hal_rcu_get_status(hal_rcu_id_t id, uint32_t *status)
{
    if (!valid_id(id) || status == NULL) return ECOS_ERR_INVALID_ARGUMENT;
    *status = RCC_CFGR0;
    return ECOS_OK;
}

ecos_err_t hal_rcu_pll_apply(hal_rcu_id_t id,
                             const hal_rcu_pll_config_t *config)
{
    (void)id;
    (void)config;
    return ECOS_ERR_UNSUPPORTED;
}

ecos_err_t hal_rcu_pll_get_freq(hal_rcu_id_t id,
                                 hal_rcu_clock_domain_t domain,
                                 uint32_t *freq_hz)
{
    if (!valid_id(id) || freq_hz == NULL)
        return ECOS_ERR_INVALID_ARGUMENT;
    if ((unsigned)domain > (unsigned)HAL_RCU_CLOCK_APB)
        return ECOS_ERR_INVALID_ARGUMENT;
    /* CH32V103 currently exposes only the conservative HSI divider backend;
     * no public rcu-pll capability is declared for this target. */
    (void)freq_hz;
    return ECOS_ERR_UNSUPPORTED;
}

uint32_t ch32v103_get_ahb_clock_hz(void)
{
    return ch32v103_hclk(RCC_CFGR0);
}

uint32_t ch32v103_get_apb1_clock_hz(void)
{
    return ch32v103_pclk(CH32V103_APB1_SHIFT);
}

uint32_t ch32v103_get_apb2_clock_hz(void)
{
    return ch32v103_pclk(CH32V103_APB2_SHIFT);
}
