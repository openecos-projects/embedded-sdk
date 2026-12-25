# SDRAM 驱动

`ecos/driver/sdram.h` 提供板级 SDRAM 控制器初始化：

```c
ecos_err_t result = ecos_sdram_init();
```

初始化时序、刷新周期和模式寄存器访问属于 Target HAL 的实现细节。T1-Pico 启动时
执行一次完整初始化，核对控制字、刷新值和命令低四位，通过后才注册外部堆。
核对失败时仍可使用 SDK 管理的片内堆。后续 `ecos_sdram_init()` 只复核配置，
异常返回 `ECOS_ERR_INVALID_STATE`。它不会重置可能正在使用的外部内存，
也不会补注册外部堆。配置恢复后需重新启动才能重新建立堆。

[T2-Pico](../../boards/StarrySkyT2Pico/README.md) 默认不启用外部堆。
启用 `CONFIG_BOARD_SDRAM_HEAP` 后，启动代码完成初始化并注册外部堆。
重复初始化时仍须在限定时间内等到控制器空闲并核对配置。持续忙返回 `ECOS_ERR_TIMEOUT`，
刷新参数不匹配返回 `ECOS_ERR_INVALID_STATE`。启动时初始化失败只保留片内堆；
之后即使单独调用初始化接口成功，也不会自动创建外部堆。
`sdram-init` Example 从外部内存池分配 4 KiB 并校验读写；真实容量、长时间稳定性和
断电启动仍需按人工验收清单验证。
