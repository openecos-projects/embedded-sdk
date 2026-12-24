#ifdef CL1_2606_USE_HEAP
#include "ecos/heap.h"

extern unsigned char _heap_start[], _heap_end[];
#endif

void ecos_soc_early_init(void)
{
#ifdef CL1_2606_USE_HEAP
    (void)ecos_heap_add_pool((uintptr_t)_heap_start,
                             (uintptr_t)_heap_end - (uintptr_t)_heap_start,
                             ECOS_HEAP_ZONE_INTERNAL);
#endif
}
