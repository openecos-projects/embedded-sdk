#include "stdio_port.h"
#include "ecos/libc/stdio.h"

#include <limits.h>

static ecos_stdio_writer_t stdout_writer;
static void *stdout_context;

int ecos_stdio_set_writer(ecos_stdio_writer_t writer, void *context)
{
    if (writer == NULL && context != NULL)
        return -1;
    stdout_writer = writer;
    stdout_context = context;
    return 0;
}

int ecos_stdio_write(const char *data, size_t size)
{
    size_t offset = 0;

    if (size > INT_MAX || stdout_writer == NULL)
        return -1;
    while (offset < size) {
        int n = stdout_writer(stdout_context, data + offset, size - offset);
        if (n <= 0 || (size_t)n > size - offset)
            return -1;
        offset += (size_t)n;
    }
    return (int)size;
}
