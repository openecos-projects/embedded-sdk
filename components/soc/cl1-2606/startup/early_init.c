#ifdef CL1_2606_USE_HEAP
#include "ecos/heap.h"

#ifdef CONFIG_BOARD_SDRAM_HEAP
#include "cl1_2606_soc.h"
#include "ecos/hal/sdram.h"
#endif

extern unsigned char _heap_start[], _heap_end[];
#endif

void ecos_soc_early_init(void)
{
#ifdef CL1_2606_USE_HEAP
#ifndef ECOS_LINKER_HEAP_EXCLUSIVE
    (void)ecos_heap_add_pool((uintptr_t)_heap_start,
                             (uintptr_t)_heap_end - (uintptr_t)_heap_start,
                             ECOS_HEAP_ZONE_INTERNAL);
#endif
#ifdef CONFIG_BOARD_SDRAM_HEAP
    /* 初始化失败时保留片内堆，禁止分配未就绪的外部内存。 */
    if (hal_sdram_init() == ECOS_OK)
        (void)ecos_heap_add_pool(CL1_2606_SDRAM_BASE_ADDR,
                                 CONFIG_BOARD_SDRAM_SIZE_KB * 1024u,
                                 ECOS_HEAP_ZONE_EXTERNAL);
#endif
#endif
}
