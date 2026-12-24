#ifndef ECOS_CL1_2606_MSHC_H
#define ECOS_CL1_2606_MSHC_H

#include "ecos/error.h"

#ifdef __cplusplus
extern "C" {
#endif

typedef enum { CL1_SD_PIO, CL1_SD_SDMA } cl1_sd_mode_t;
typedef struct {
    uint32_t clock_hz, ocr, rca, response, argument, present;
    uint16_t normal, error;
    uint8_t command, width, io_functions, io_caps;
    bool ready;
    /* Do not reuse SDMA buffers until reset_pending clears. */
    bool reset_pending;
    ecos_err_t operation_error, recovery_error;
} cl1_sd_status_t;

/* One host, serialized calls. Frequencies are upper bounds. Sector size is 512. */
ecos_err_t cl1_sd_init(uint32_t transfer_hz, unsigned width);
ecos_err_t cl1_sd_set_clock(uint32_t hz);
/* With CONFIG_BOARD_SD_WRITE_1BIT this selects the read width. Data writes
 * switch to 1 bit and the next read restores the selected width. */
ecos_err_t cl1_sd_set_width(unsigned width);
ecos_err_t cl1_sd_read(uint32_t lba, void *buffer, uint16_t blocks, cl1_sd_mode_t mode);
ecos_err_t cl1_sd_write(uint32_t lba, const void *buffer, uint16_t blocks, cl1_sd_mode_t mode);
/* Pure SDIO cards share the host, clock, width, status and deinit calls.
 * CMD52 addresses function 0 (CCCR/FBR) or 1..io_functions. CMD53 transfers
 * 1..512 bytes in byte mode; increment=false addresses a fixed FIFO.
 * Use cl1_sd_set_width() for width changes. CMD52 writes to CCCR 0x07 must
 * preserve the current width; CMD53 writes covering 0x07 are rejected. */
ecos_err_t cl1_sdio_init(uint32_t transfer_hz, unsigned width);
ecos_err_t cl1_sdio_enable(unsigned function, bool enable);
ecos_err_t cl1_sdio_readb(unsigned function, uint32_t address, uint8_t *value);
ecos_err_t cl1_sdio_writeb(unsigned function, uint32_t address, uint8_t value);
ecos_err_t cl1_sdio_read(unsigned function, uint32_t address, bool increment,
                         void *buffer, uint16_t bytes);
ecos_err_t cl1_sdio_write(unsigned function, uint32_t address, bool increment,
                          const void *buffer, uint16_t bytes);
/* Retry a pending reset or clock release; check the result before reuse. */
ecos_err_t cl1_sd_deinit(void);
cl1_sd_status_t cl1_sd_status(void);

#ifdef __cplusplus
}
#endif
#endif
