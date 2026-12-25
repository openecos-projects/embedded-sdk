#include "ecos/hal/time.h"
#include "ecos/hal/clint.h"

#include <stddef.h>

ecos_err_t hal_time_read(ecos_time_point_t *point)
{
    if (point == NULL)
        return ECOS_ERR_INVALID_ARGUMENT;
    uint32_t hz = hal_clint_get_frequency_hz();
    if (hz == 0u)
        return ECOS_ERR_INVALID_STATE;
    hal_clint_value_t value;
    ecos_err_t result = hal_clint_get_mtime(&value);
    if (result != ECOS_OK)
        return result;
    if (hz != hal_clint_get_frequency_hz())
        return ECOS_ERR_INVALID_STATE;
    point->ticks = ((uint64_t)value.high << 32) | value.low;
    point->frequency_hz = hz;
    return ECOS_OK;
}
