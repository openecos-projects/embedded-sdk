#ifndef ECOS_HAL_TIME_H
#define ECOS_HAL_TIME_H

#include "ecos/time.h"

#ifdef __cplusplus
extern "C" {
#endif

/* Read a free-running 64-bit counter and its current frequency without
 * configuring the hardware. The backend must bound its own retry loop. */
ecos_err_t hal_time_read(ecos_time_point_t *point);

#ifdef __cplusplus
}
#endif
#endif
