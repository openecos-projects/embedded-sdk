#include "cl1_2512_soc.h"
#include "cl1_2512_sdram.h"
#include "ecos/heap.h"

#include <stdint.h>

extern uint8_t _heap_start[];
extern uint8_t _heap_end[];

/* 由 start.S 在 C 运行环境就绪后、main 之前调用：
 * SDRAM 独立于链接脚本堆区；运行环境独占片内堆时仍可使用外部池。 */
void ecos_soc_early_init(void)
{
    ecos_err_t sdram = cl1_2512_sdram_startup();

#ifndef ECOS_LINKER_HEAP_EXCLUSIVE
    (void)ecos_heap_add_pool((uintptr_t)_heap_start,
                             (uintptr_t)_heap_end - (uintptr_t)_heap_start,
                             ECOS_HEAP_ZONE_INTERNAL);
#endif
    if (sdram == ECOS_OK)
        (void)ecos_heap_add_pool(CL1_2512_SDRAM_BASE_ADDR,
                                 (size_t)CL1_2512_SDRAM_SIZE_BYTES,
                                 ECOS_HEAP_ZONE_EXTERNAL);
}
