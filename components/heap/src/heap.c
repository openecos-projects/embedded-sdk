#include "ecos/heap.h"

/* Single-threaded first-fit pools. A block belongs to exactly one list. */
#define HEAP_MAX_POOLS 4u
#define HEAP_ALIGN _Alignof(max_align_t)
#define HEAP_ALIGN_MASK (HEAP_ALIGN - 1u)

typedef struct heap_block {
    _Alignas(max_align_t) struct heap_block *next;
    size_t size; /* Includes the aligned header. */
} heap_block_t;

typedef struct {
    uintptr_t base, end; /* Original half-open range, including unused padding. */
    ecos_heap_zone_t zone;
    heap_block_t *free_list;
    heap_block_t *allocated;
} heap_pool_t;

static heap_pool_t g_pools[HEAP_MAX_POOLS];
static size_t g_pool_count;

#ifdef ECOS_LINKER_HEAP_EXCLUSIVE
extern unsigned char _heap_start[], _heap_end[];
#endif

/* Never infer a header from an untrusted pointer. Scan only live allocations,
 * reusing the existing link field rather than a separate allocation table. */
static heap_block_t **find_allocation(void *ptr, heap_pool_t **owner)
{
    uintptr_t address = (uintptr_t)ptr;
    for (size_t i = 0; i < g_pool_count; ++i) {
        heap_pool_t *pool = &g_pools[i];
        if (address < pool->base || address >= pool->end)
            continue;
        for (heap_block_t **link = &pool->allocated; *link; link = &(*link)->next) {
            if ((void *)(*link + 1) == ptr) {
                *owner = pool;
                return link;
            }
        }
        break;
    }
    return NULL;
}

ecos_err_t ecos_heap_add_pool(uintptr_t base, size_t size, ecos_heap_zone_t zone)
{
    if (!base || size > UINTPTR_MAX - base ||
        (zone != ECOS_HEAP_ZONE_INTERNAL && zone != ECOS_HEAP_ZONE_EXTERNAL))
        return ECOS_ERR_INVALID_ARGUMENT;

    uintptr_t end = base + size;
    size_t skip = (0u - base) & HEAP_ALIGN_MASK;
    if (size < skip || size - skip < sizeof(heap_block_t) + HEAP_ALIGN)
        return ECOS_ERR_INVALID_ARGUMENT;
#ifdef ECOS_LINKER_HEAP_EXCLUSIVE
    if (base < (uintptr_t)_heap_end && (uintptr_t)_heap_start < end)
        return ECOS_ERR_BUSY;
#endif
    for (size_t i = 0; i < g_pool_count; ++i) {
        if (base < g_pools[i].end && g_pools[i].base < end)
            return ECOS_ERR_BUSY;
    }
    if (g_pool_count >= HEAP_MAX_POOLS)
        return ECOS_ERR_NO_MEMORY;

    /* Round both boundaries inward; never extend the supplied storage. */
    heap_block_t *initial = (heap_block_t *)(base + skip);
    initial->next = NULL;
    initial->size = (size - skip) & ~HEAP_ALIGN_MASK;
    g_pools[g_pool_count++] = (heap_pool_t){base, end, zone, initial, NULL};
    return ECOS_OK;
}

void *ecos_heap_alloc(ecos_heap_zone_t zone, size_t size)
{
    if (!size || size > SIZE_MAX - sizeof(heap_block_t) - HEAP_ALIGN_MASK)
        return NULL;
    size_t needed = (size + sizeof(heap_block_t) + HEAP_ALIGN_MASK) & ~HEAP_ALIGN_MASK;

    for (size_t i = 0; i < g_pool_count; ++i) {
        heap_pool_t *pool = &g_pools[i];
        if (pool->zone != zone)
            continue;
        for (heap_block_t **link = &pool->free_list; *link; link = &(*link)->next) {
            heap_block_t *block = *link;
            if (block->size < needed)
                continue;
            size_t left = block->size - needed;
            if (left >= sizeof(heap_block_t) + HEAP_ALIGN) {
                heap_block_t *remainder = (heap_block_t *)((uintptr_t)block + needed);
                remainder->next = block->next;
                remainder->size = left;
                *link = remainder;
                block->size = needed;
            } else {
                *link = block->next;
            }
            block->next = pool->allocated;
            pool->allocated = block;
            return block + 1;
        }
    }
    return NULL;
}

void *ecos_heap_malloc(size_t size)
{
    return ecos_heap_alloc(ECOS_HEAP_ZONE_INTERNAL, size);
}

void *ecos_heap_calloc(ecos_heap_zone_t zone, size_t count, size_t size)
{
    if (!size || count > SIZE_MAX / size)
        return NULL;
    size_t total = count * size;
    uint8_t *ptr = ecos_heap_alloc(zone, total);
    if (ptr) {
        for (size_t i = 0; i < total; ++i)
            ptr[i] = 0;
    }
    return ptr;
}

void *ecos_heap_realloc(void *ptr, size_t size)
{
    if (!ptr)
        return ecos_heap_malloc(size);
    if (!size) {
        ecos_heap_free(ptr);
        return NULL;
    }
    heap_pool_t *pool;
    heap_block_t **link = find_allocation(ptr, &pool);
    if (!link)
        return NULL;
    size_t capacity = (*link)->size - sizeof(heap_block_t);
    if (size <= capacity)
        return ptr;

    uint8_t *resized = ecos_heap_alloc(pool->zone, size);
    if (!resized)
        return NULL;
    for (size_t i = 0; i < capacity; ++i)
        resized[i] = ((const uint8_t *)ptr)[i];
    ecos_heap_free(ptr);
    return resized;
}

void ecos_heap_free(void *ptr)
{
    heap_pool_t *pool;
    heap_block_t **live = find_allocation(ptr, &pool);
    if (!live)
        return;
    heap_block_t *block = *live;
    *live = block->next;

    /* Free list is ordered by address. Merge only within this pool. */
    heap_block_t *prev = NULL;
    heap_block_t **link = &pool->free_list;
    while (*link && (uintptr_t)*link < (uintptr_t)block) {
        prev = *link;
        link = &prev->next;
    }
    heap_block_t *next = *link;
    if (next && (uintptr_t)block + block->size == (uintptr_t)next) {
        block->size += next->size;
        next = next->next;
    }
    if (prev && (uintptr_t)prev + prev->size == (uintptr_t)block) {
        prev->size += block->size;
        prev->next = next;
    } else {
        block->next = next;
        *link = block;
    }
}

size_t ecos_heap_free_bytes(ecos_heap_zone_t zone)
{
    size_t total = 0;
    for (size_t i = 0; i < g_pool_count; ++i) {
        if (g_pools[i].zone != zone)
            continue;
        for (heap_block_t *block = g_pools[i].free_list; block; block = block->next)
            total += block->size - sizeof(heap_block_t);
    }
    return total;
}
