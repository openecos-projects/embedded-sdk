#include "ecos/hal/clint.h"
#include "ecos_soc2609_soc.h"
#include <stddef.h>

uint32_t hal_clint_get_frequency_hz(void)
{
    /* The current RTL increments MTIME on APB, not on the RTC input. */
    return soc2609_apb_clock_hz();
}

ecos_err_t hal_clint_get_mtime(hal_clint_value_t *value)
{
    uint32_t high;
    if (value == NULL)
        return ECOS_ERR_INVALID_ARGUMENT;
    do {
        high = REG_CLINT_MTIMEH;
        value->low = REG_CLINT_MTIMEL;
        value->high = REG_CLINT_MTIMEH;
    } while (high != value->high);
    return ECOS_OK;
}

ecos_err_t hal_clint_set_mtime(const hal_clint_value_t *value)
{
    if (value == NULL)
        return ECOS_ERR_INVALID_ARGUMENT;
    /* MTIME is read-only on SoC2609. */
    return ECOS_ERR_UNSUPPORTED;
}

ecos_err_t hal_clint_get_mtimecmp(hal_clint_value_t *value)
{
    if (value == NULL)
        return ECOS_ERR_INVALID_ARGUMENT;
    value->high = REG_CLINT_MTIMECMPH;
    value->low = REG_CLINT_MTIMECMPL;
    return ECOS_OK;
}

ecos_err_t hal_clint_set_mtimecmp(const hal_clint_value_t *value)
{
    if (value == NULL)
        return ECOS_ERR_INVALID_ARGUMENT;
    /* Single-hart, ordered APB writes; prevent a transient early match. */
    REG_CLINT_MTIMECMPH = UINT32_MAX;
    REG_CLINT_MTIMECMPL = value->low;
    REG_CLINT_MTIMECMPH = value->high;
    return ECOS_OK;
}
