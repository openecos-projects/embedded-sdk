#ifndef ECOS_CORE_PORTME_H
#define ECOS_CORE_PORTME_H

#include <stddef.h>
#include <stdint.h>

#define HAS_FLOAT 0
#define HAS_TIME_H 0
#define USE_CLOCK 0
#define HAS_STDIO 0
#define HAS_PRINTF 0
#define HAS_C99 0
#define SEED_METHOD SEED_VOLATILE
#define MEM_METHOD MEM_STATIC
#define STATIC_MEMBLK_ATTR _Alignas(8)
#define MULTITHREAD 1
#define MAIN_HAS_NOARGC 1
#define MAIN_HAS_NORETURN 0
#define MAIN_FUNC_NAME ecos_coremark_main
#define COMPILER_VERSION "GCC " __VERSION__
#define COMPILER_FLAGS CONFIG_BUILD_OPT_FLAGS " (full flags in compile_commands.json and build.ninja)"
#define MEM_LOCATION "static 2000 B (see linker map)"

typedef uint8_t ee_u8;
typedef int16_t ee_s16;
typedef uint16_t ee_u16;
typedef int32_t ee_s32;
typedef uint32_t ee_u32;
typedef uintptr_t ee_ptr_int;
typedef size_t ee_size_t;
typedef uint32_t CORE_TICKS; /* elapsed microseconds */
typedef struct { ee_u8 portable_id; } core_portable;
#define align_mem(x) ((void *)(((uintptr_t)(x) + 3u) & ~(uintptr_t)3u))

extern ee_u32 default_num_contexts;
void portable_init(core_portable *port, int *argc, char *argv[]);
void portable_fini(core_portable *port);
int ee_printf(const char *format, ...);
int ecos_coremark_main(void);

#endif
