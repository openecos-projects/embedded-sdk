#ifndef ECOS_STDIO_PORT_H
#define ECOS_STDIO_PORT_H

#include <stddef.h>

/* Write the entire span or return a negative value on failure. */
int ecos_stdio_write(const char *data, size_t size);

#endif
