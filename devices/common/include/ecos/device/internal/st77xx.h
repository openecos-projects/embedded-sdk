#ifndef ECOS_DEVICE_INTERNAL_ST77XX_H
#define ECOS_DEVICE_INTERNAL_ST77XX_H

#include "ecos/driver/qspi.h"

/* The panel window is open and D/C is high. Accumulate rows instead of
 * multiplying width by height to keep rv32e independent of __mulsi3.
 * Odd-width rows always restart with the high half of the packed color. */
static ecos_err_t st77xx_fill_rgb565(ecos_qspi_id_t qspi,
                                     ecos_qspi_cs_t cs,
                                     uint16_t width,
                                     uint16_t height,
                                     uint32_t color)
{
    uint32_t pending = 0u;
    ecos_err_t result;

    for (uint32_t row = 0u; row < height; ++row) {
        pending += width;
        while (pending >= 64u) {
            result = ecos_qspi_write_32x32_cs(
                qspi,
                color, color, color, color, color, color, color, color,
                color, color, color, color, color, color, color, color,
                color, color, color, color, color, color, color, color,
                color, color, color, color, color, color, color, color,
                cs
            );
            if (result != ECOS_OK)
                return result;
            pending -= 64u;
        }
        if ((width & 1u) == 0u && row + 1u < height)
            continue;

        while (pending >= 16u) {
            result = ecos_qspi_write_32x8_cs(
                qspi, color, color, color, color, color, color, color, color, cs
            );
            if (result != ECOS_OK)
                return result;
            pending -= 16u;
        }
        while (pending >= 2u) {
            result = ecos_qspi_write_32_cs(qspi, color, cs);
            if (result != ECOS_OK)
                return result;
            pending -= 2u;
        }
        if (pending != 0u) {
            result = ecos_qspi_write_16_cs(qspi, (uint16_t)(color >> 16), cs);
            if (result != ECOS_OK)
                return result;
            pending = 0u;
        }
    }
    return ECOS_OK;
}

#endif
