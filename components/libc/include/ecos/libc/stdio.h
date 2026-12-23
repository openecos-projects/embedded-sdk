#ifndef ECOS_LIBC_STDIO_H
#define ECOS_LIBC_STDIO_H

#include <stddef.h>

#ifdef __cplusplus
extern "C" {
#endif

/* Return bytes consumed or a negative error. Do not call stdout recursively. */
typedef int (*ecos_stdio_writer_t)(void *context, const char *data, size_t size);

/* Bind stdout during initialization. Pass (NULL, NULL) to detach.
 * The caller owns context and must serialize registration and output. */
int ecos_stdio_set_writer(ecos_stdio_writer_t writer, void *context);

#ifdef __cplusplus
}
#endif

#endif
