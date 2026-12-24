# Heap 动态分配组件

`heap` 提供两个独立的内存区。

- `ECOS_HEAP_ZONE_INTERNAL`：片上 SRAM 池，注册后可用，是
  `ecos_heap_malloc()` 的默认去向；
- `ECOS_HEAP_ZONE_EXTERNAL`：外部大容量内存池（如 SDRAM），适合显式申请的
  大缓冲（帧缓冲、算法工作集等）。

内存池由 Target 启动代码在 `main` 之前通过 `ecos_heap_add_pool()` 注册；
未注册任何池时分配返回 `NULL`。

## 接口

```c
ecos_err_t ecos_heap_add_pool(uintptr_t base, size_t size,
                              ecos_heap_zone_t zone);

void *ecos_heap_malloc(size_t size);                 /* INTERNAL 区 */
void *ecos_heap_alloc(ecos_heap_zone_t zone, size_t size);
void *ecos_heap_calloc(ecos_heap_zone_t zone, size_t count, size_t size);
void *ecos_heap_realloc(void *ptr, size_t size);
void ecos_heap_free(void *ptr);
size_t ecos_heap_free_bytes(ecos_heap_zone_t zone);
```

## 注册与分配约定

- 最多注册 4 个池。调用方提供持续可写、非零起址的内存，分配器将首尾向内对齐。无效区间、地址溢出、空间不足以容纳块头和最小载荷、非法区号返回 `ECOS_ERR_INVALID_ARGUMENT`。原始区间与任一已注册池或独占堆区重叠时返回 `ECOS_ERR_BUSY`，池数已满返回 `ECOS_ERR_NO_MEMORY`。
- 按注册顺序首次适配，返回地址满足 `_Alignof(max_align_t)`。零长度、尺寸溢出或空间不足返回 `NULL`。`calloc` 清零载荷，`realloc` 缩小时保留原块，增长失败时原块仍有效，传入零大小时释放原块。
- `free` 和 `realloc` 在所属池中线性查找活动块。传入空闲块、块内地址或池外地址时，`free` 忽略，`realloc` 返回 `NULL`。`realloc(NULL, n)` 等价于 `ecos_heap_malloc(n)`。地址被重新分配后，旧指针无法与新指针区分。
- 释放时合并池内相邻空闲块。`ecos_heap_free_bytes()` 汇总扣除块头后的空闲容量，单次可分配大小可能更小。接口无锁，不要在中断与主流程中并发调用。

以下为原生工程的默认行为。选中 `am-runtime` 时，链接脚本堆区由 AM 独占，SDK 跳过片内池注册，也拒绝跨区重复注册。`ecos_heap_malloc()` 不会回退到外部池。独立的 SDRAM 池仍按板级配置注册。

## StarrySky T1-Pico

T1-Pico（cl1-2512）的启动代码在 `main` 前完成 SDRAM 初始化并注册两个池：
INTERNAL 为 DSRAM 堆区（`.data/.bss` 之后到 bank 末尾），EXTERNAL 为
32 MiB SDRAM。默认 `ecos_heap_malloc` 落在 SRAM；大缓冲用
`ecos_heap_alloc(ECOS_HEAP_ZONE_EXTERNAL, size)` 显式申请。

## StarrySky T2-Pico

[T2-Pico](../../boards/StarrySkyT2Pico/README.md) 默认只注册 DSRAM 中的片内堆。
设置 `CONFIG_BOARD_SDRAM_HEAP=y` 后，启动代码在初始化成功时注册 32 MiB 外部堆。
申请外部内存时应处理返回 `NULL` 的情况。
