#ifndef ECOS_CL1_2606_I2S_H
#define ECOS_CL1_2606_I2S_H

#include "ecos/error.h"
#include <stddef.h>

#ifdef __cplusplus
extern "C" {
#endif

enum { CL1_I2S_TX = 1, CL1_I2S_RX = 2 };
typedef struct { int16_t left, right; } cl1_i2s_frame_t;

/* Master, stereo, 16-bit slots. Rate is rounded down to an attainable value.
 * Queue TX before start. PIO returns frames transferred or a negative error.
 * Select DMA directions before start; the caller owns the DMAC channels. */
ecos_err_t cl1_i2s_init(unsigned directions, uint32_t max_rate_hz, uint32_t *rate_hz);
ecos_err_t cl1_i2s_start(void);
ecos_err_t cl1_i2s_stop(void);
/* On clock restoration failure the interface is stopped; retry deinit. */
ecos_err_t cl1_i2s_deinit(void);
int cl1_i2s_write(const cl1_i2s_frame_t *frames, size_t count);
int cl1_i2s_read(cl1_i2s_frame_t *frames, size_t count);
ecos_err_t cl1_i2s_set_dma(unsigned directions);
#define CL1_I2S_DMA_RX_ADDRESS 0x10050204u
#define CL1_I2S_DMA_TX_ADDRESS 0x10050214u

#ifdef __cplusplus
}
#endif
#endif
