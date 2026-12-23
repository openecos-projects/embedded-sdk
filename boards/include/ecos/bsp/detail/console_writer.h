#ifndef ECOS_BSP_DETAIL_CONSOLE_WRITER_H
#define ECOS_BSP_DETAIL_CONSOLE_WRITER_H

#include "ecos/bsp/console.h"
#include "ecos/libc/stdio.h"
#include "ecos/log.h"

static int console_writer(void *context, const char *data, size_t size)
{
    (void)context;
    return bsp_console_write(data, size);
}

/* Both setters accept a non-null writer with no context. Bind only after
 * the board has successfully initialized its console hardware. */
static inline ecos_err_t console_bind_writers(void)
{
    if (ecos_stdio_set_writer(console_writer, NULL) < 0)
        return ECOS_ERR_IO;
    return ecos_log_set_writer(console_writer, NULL);
}

#endif
