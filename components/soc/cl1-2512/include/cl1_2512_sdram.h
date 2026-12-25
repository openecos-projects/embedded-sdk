#ifndef CL1_2512_SDRAM_H
#define CL1_2512_SDRAM_H

#include "ecos/error.h"

/* Cold start only, before any external memory has been published. */
ecos_err_t cl1_2512_sdram_startup(void);

#endif
