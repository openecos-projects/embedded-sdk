/* Same boundary tests on the host and in freestanding RV32/RV64 images. */
#include "ecos/heap.h"
#include <string.h>

#define CHECK(c) do { if (!(c)) return __LINE__; } while (0)
#define INTERNAL ECOS_HEAP_ZONE_INTERNAL
#define EXTERNAL ECOS_HEAP_ZONE_EXTERNAL
#define ALIGN _Alignof(max_align_t)

_Alignas(max_align_t) static unsigned char arena[8192];
_Alignas(max_align_t) static unsigned char extra[2048];

static int boundaries(void)
{
    const uintptr_t base = (uintptr_t)arena;
    CHECK(ecos_heap_malloc(1) == NULL);
    CHECK(ecos_heap_add_pool(0, 512, INTERNAL) == ECOS_ERR_INVALID_ARGUMENT);
    CHECK(ecos_heap_add_pool(UINTPTR_MAX - 31, 64, INTERNAL) == ECOS_ERR_INVALID_ARGUMENT);
    CHECK(ecos_heap_add_pool(base, 1, INTERNAL) == ECOS_ERR_INVALID_ARGUMENT);
    CHECK(ecos_heap_add_pool(base, 128, (ecos_heap_zone_t)99) == ECOS_ERR_INVALID_ARGUMENT);
    memset(arena, 0xa5, sizeof(arena));
    CHECK(ecos_heap_add_pool(base + 1, 4094, INTERNAL) == ECOS_OK);
    size_t initial = ecos_heap_free_bytes(INTERNAL);
    CHECK(initial > 4000 && initial < 4094);
    CHECK(ecos_heap_add_pool(base + 1, 4094, INTERNAL) == ECOS_ERR_BUSY);
    CHECK(ecos_heap_add_pool(base, 512, EXTERNAL) == ECOS_ERR_BUSY);
    CHECK(ecos_heap_add_pool(base + 4080, 64, EXTERNAL) == ECOS_ERR_BUSY);
    CHECK(ecos_heap_add_pool(base, 8192, EXTERNAL) == ECOS_ERR_BUSY);
    CHECK(ecos_heap_add_pool(base + 64, 512, INTERNAL) == ECOS_ERR_BUSY);
    CHECK(ecos_heap_free_bytes(INTERNAL) == initial);
    CHECK(!ecos_heap_malloc(0) && !ecos_heap_malloc(SIZE_MAX));
    CHECK(!ecos_heap_malloc(SIZE_MAX - ALIGN));
    volatile size_t count = SIZE_MAX / 2 + 1;
    CHECK(!ecos_heap_calloc(INTERNAL, count, 2));
    CHECK(!ecos_heap_calloc(INTERNAL, 0, 7) && !ecos_heap_calloc(INTERNAL, 7, 0));
    CHECK(!ecos_heap_calloc(INTERNAL, 1, SIZE_MAX));
    CHECK(!ecos_heap_alloc(EXTERNAL, 1) && !ecos_heap_alloc(INTERNAL, initial + 1));
    unsigned char *p = ecos_heap_malloc(initial);
    CHECK(p && (uintptr_t)p % ALIGN == 0 && ecos_heap_free_bytes(INTERNAL) == 0);
    memset(p, 0x55, initial);
    CHECK(arena[0] == 0xa5 && arena[4095] == 0xa5);
    ecos_heap_free(p);
    CHECK(ecos_heap_add_pool(base + 4096, 4096, EXTERNAL) == ECOS_OK);
    size_t ext = ecos_heap_free_bytes(EXTERNAL);
    unsigned char *a = ecos_heap_calloc(EXTERNAL, 5, 7);
    CHECK(a && (uintptr_t)a % ALIGN == 0);
    for (unsigned i = 0; i < 35; ++i) CHECK(a[i] == 0);
    memset(a, 0x66, 35);
    CHECK(ecos_heap_add_pool(base + 4096, 4096, INTERNAL) == ECOS_ERR_BUSY);
    CHECK(ecos_heap_realloc(a, SIZE_MAX) == NULL);
    CHECK(ecos_heap_realloc(a, ext) == NULL);
    unsigned char *grown = ecos_heap_realloc(a, 160);
    CHECK(grown && grown >= arena + 4096 && grown + 160 <= arena + sizeof(arena));
    for (unsigned i = 0; i < 35; ++i) CHECK(grown[i] == 0x66);
    CHECK(ecos_heap_realloc(grown, 12) == grown);
    CHECK(ecos_heap_realloc(grown, 0) == NULL);
    CHECK(ecos_heap_free_bytes(EXTERNAL) == ext);
    p = ecos_heap_realloc(NULL, 96);
    CHECK(p != NULL);
    void *q = ecos_heap_malloc(1);
    CHECK(q && (uintptr_t)q % ALIGN == 0);
    size_t in_use = ecos_heap_free_bytes(INTERNAL);
    ecos_heap_free(NULL);
    ecos_heap_free(extra);
    ecos_heap_free(p + 1);
    ecos_heap_free(p + ALIGN);
    CHECK(!ecos_heap_realloc(p + ALIGN, 8));
    CHECK(ecos_heap_free_bytes(INTERNAL) == in_use);
    ecos_heap_free(p);
    ecos_heap_free(q);
    ecos_heap_free(q); /* old header now inside a larger coalesced free block */
    CHECK(!ecos_heap_realloc(q, 1));
    CHECK(ecos_heap_free_bytes(INTERNAL) == initial);
    CHECK(ecos_heap_add_pool((uintptr_t)extra, 1024, INTERNAL) == ECOS_OK);
    CHECK(ecos_heap_add_pool((uintptr_t)extra + 1024, 512, EXTERNAL) == ECOS_OK);
    CHECK(ecos_heap_add_pool((uintptr_t)extra + 1536, 512, INTERNAL) == ECOS_ERR_NO_MEMORY);
    return 0;
}

#ifndef HEAP_STRESS_STEPS
#define HEAP_STRESS_STEPS 256u
#endif

static uint32_t random_word(void)
{
    static uint32_t state = 0x24f1d2c3u;
    state ^= state << 13;
    state ^= state >> 17;
    state ^= state << 5;
    return state;
}

int main(void)
{
    int result = boundaries();
    if (result) return result;
    size_t initial[] = {ecos_heap_free_bytes(INTERNAL), ecos_heap_free_bytes(EXTERNAL)};
    struct slot { unsigned char *ptr; size_t size; } slots[32] = {{0}};
    for (unsigned step = 0; step < HEAP_STRESS_STEPS + 32; ++step) {
        unsigned index = step < HEAP_STRESS_STEPS ? random_word() % 32 : step - HEAP_STRESS_STEPS;
        struct slot *s = &slots[index];
        unsigned char tag = (unsigned char)(index + 1);
        for (size_t i = 0; i < s->size; ++i) CHECK(s->ptr[i] == tag);
        if (step >= HEAP_STRESS_STEPS || (random_word() & 3u) == 0) {
            ecos_heap_free(s->ptr);
            s->ptr = NULL;
            s->size = 0;
            continue;
        }
        size_t n = (random_word() % 512) + 1;
        unsigned char *next = s->ptr ? ecos_heap_realloc(s->ptr, n) : ecos_heap_alloc(index & 1, n);
        if (!next) continue;
        CHECK((uintptr_t)next % ALIGN == 0);
        for (size_t i = 0; i < n && i < s->size; ++i) CHECK(next[i] == tag);
        memset(next, tag, n);
        s->ptr = next;
        s->size = n;
    }
    CHECK(ecos_heap_free_bytes(INTERNAL) == initial[0]);
    CHECK(ecos_heap_free_bytes(EXTERNAL) == initial[1]);
    CHECK(arena[0] == 0xa5 && arena[4095] == 0xa5);
    return 0;
}
