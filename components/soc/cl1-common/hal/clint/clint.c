#include "ecos/arch/riscv.h"
#include "ecos/hal/clint.h"
#include "cl1_hal_config.h"

#include <stddef.h>
#include <stdint.h>

ecos_err_t hal_clint_get_mtime(hal_clint_value_t *value)
{
    uint32_t high_first;
    uint32_t high_second;
    uint32_t low;

    if (value == NULL)
        return ECOS_ERR_INVALID_ARGUMENT;
    for (unsigned attempt = 0; attempt < 4; ++attempt) {
        high_first = REG_CLINT_MTIME_HIGH;
        low = REG_CLINT_MTIME_LOW;
        high_second = REG_CLINT_MTIME_HIGH;
        if (high_first == high_second) {
            value->low = low;
            value->high = high_second;
            return ECOS_OK;
        }
    }
    return ECOS_ERR_IO;
}

ecos_err_t hal_clint_set_mtime(const hal_clint_value_t *value)
{
    if (value == NULL)
        return ECOS_ERR_INVALID_ARGUMENT;
    REG_CLINT_MTIME_LOW = 0u;
    REG_CLINT_MTIME_HIGH = value->high;
    REG_CLINT_MTIME_LOW = value->low;
    ecos_riscv_io_fence();
    return ECOS_OK;
}

ecos_err_t hal_clint_get_mtimecmp(hal_clint_value_t *value)
{
    if (value == NULL)
        return ECOS_ERR_INVALID_ARGUMENT;
    value->high = REG_CLINT_MTIMECMP_HIGH;
    value->low = REG_CLINT_MTIMECMP_LOW;
    return ECOS_OK;
}

ecos_err_t hal_clint_set_mtimecmp(const hal_clint_value_t *value)
{
    if (value == NULL)
        return ECOS_ERR_INVALID_ARGUMENT;
    REG_CLINT_MTIMECMP_HIGH = UINT32_MAX;
    REG_CLINT_MTIMECMP_LOW = value->low;
    REG_CLINT_MTIMECMP_HIGH = value->high;
    ecos_riscv_io_fence();
    return ECOS_OK;
}

uint32_t hal_clint_get_frequency_hz(void)
{
    return CL1_CLINT_MTIME_FREQ_HZ;
}
