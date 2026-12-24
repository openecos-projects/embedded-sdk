#include "ecos/heap.h"

#include <assert.h>
#include <stdint.h>

#define INTERNAL ECOS_HEAP_ZONE_INTERNAL
#define EXTERNAL ECOS_HEAP_ZONE_EXTERNAL

int main(void)
{
    static _Alignas(16) unsigned char storage[80], shifted[96];
    const uintptr_t base = (uintptr_t)storage;
    const uintptr_t other = (uintptr_t)shifted + 1u;
    size_t available;
    unsigned char *first, *second, *all;

    assert(ecos_heap_add_pool(0, 64, INTERNAL) == ECOS_ERR_INVALID_ARGUMENT);
    assert(ecos_heap_add_pool(UINTPTR_MAX - 3u, 32, INTERNAL) ==
           ECOS_ERR_INVALID_ARGUMENT);
    assert(ecos_heap_add_pool(base, SIZE_MAX, INTERNAL) ==
           ECOS_ERR_INVALID_ARGUMENT);
    assert(ecos_heap_add_pool(base, 1, INTERNAL) == ECOS_ERR_INVALID_ARGUMENT);
    assert(ecos_heap_add_pool(base, 65, INTERNAL) == ECOS_OK);
    assert(ecos_heap_add_pool(base + 8, 48, EXTERNAL) ==
           ECOS_ERR_INVALID_ARGUMENT);
    available = ecos_heap_free_bytes(INTERNAL);
    assert(available > 0 && available < 65);
    assert(ecos_heap_malloc(0) == NULL);
    assert(ecos_heap_malloc(SIZE_MAX) == NULL);
    assert(ecos_heap_malloc(SIZE_MAX - 2u * sizeof(void *)) == NULL);
    assert(ecos_heap_calloc(INTERNAL, SIZE_MAX, 2) == NULL);
    assert(ecos_heap_free_bytes(INTERNAL) == available);

    all = ecos_heap_malloc(available);
    assert(all != NULL && all >= storage && all + available <= storage + 65);
    assert(ecos_heap_free_bytes(INTERNAL) == 0);
    ecos_heap_free(all);
    first = ecos_heap_malloc(1);
    second = ecos_heap_calloc(INTERNAL, 2, 4);
    assert(first != NULL && second != NULL && first < second);
    assert(second[0] == 0 && second[7] == 0);
    first[0] = 123;
    assert(ecos_heap_realloc(first, SIZE_MAX) == NULL);
    assert(first[0] == 123);
    ecos_heap_free(second);
    ecos_heap_free(first);
    assert(ecos_heap_free_bytes(INTERNAL) == available);

    assert(ecos_heap_add_pool(other, 77, EXTERNAL) == ECOS_OK);
    available = ecos_heap_free_bytes(EXTERNAL);
    all = ecos_heap_alloc(EXTERNAL, available);
    assert(all != NULL && (uintptr_t)all >= other);
    assert((uintptr_t)all % _Alignof(void *) == 0);
    assert((uintptr_t)all + available <= other + 77);
    ecos_heap_free(all);
    return 0;
}
