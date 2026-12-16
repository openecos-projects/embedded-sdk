#ifndef ECOS_HAL_INTERNAL_I2C_POLL_H
#define ECOS_HAL_INTERNAL_I2C_POLL_H

#include "ecos/error.h"

#include <stdint.h>

/* Shared by cores with the OpenCores I2C status register layout. Each
 * backend selects its own completion condition and command sequence. */
#define I2C_STATUS_RX_NACK 0x80u
#define I2C_STATUS_BUSY 0x40u
#define I2C_STATUS_ARBITRATION_LOST 0x20u
#define I2C_STATUS_TRANSFER_IN_PROGRESS 0x02u
#define I2C_STATUS_COMPLETE 0x01u

static inline ecos_err_t i2c_poll_status(uint32_t (*read_status)(void),
                                         uint32_t mask, uint32_t expected,
                                         uint32_t timeout, int check_ack)
{
    for (;;) {
        /* Completion, error and ACK must describe the same bus cycle. */
        const uint32_t status = read_status();
        if ((status & I2C_STATUS_ARBITRATION_LOST) != 0u)
            return ECOS_ERR_IO;
        if ((status & mask) == expected) {
            if (check_ack && (status & I2C_STATUS_RX_NACK) != 0u)
                return ECOS_ERR_NOT_FOUND;
            return ECOS_OK;
        }
        if (timeout-- == 0u)
            return ECOS_ERR_TIMEOUT;
    }
}

#endif
