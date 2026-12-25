# 单调时间与超时

在 `ecos-example.yml` 的 `components` 中加入 `time`。组件按需链接，无需初始化、动态分配或定时中断。若应用离开硬件时基就不能工作，另在 Example 中声明 `requires: [monotonic-time]`，CLI 会在构建前拒绝不具备该能力的目标。

```yaml
schema: 1
name: timed-app
sources: [main.c]
components: [time]
requires: [monotonic-time]
```

## 选择时基

| Target | 计数器 | 频率来源 |
| --- | --- | --- |
| CL1-2512 | CLINT mtime | 5 MHz |
| CL1-2606 | CLINT mtime | 参考时钟除以 4，T2-Pico 默认 5 MHz，24 MHz 配置为 6 MHz |
| YSYX-2611 | CLINT mtime | APB，默认按当前时钟状态选择 25 或 100 MHz，可由 Target Kconfig 指定 |
| 其他官方 Target | 尚未提供 | 读取和启动超时返回 `ECOS_ERR_UNSUPPORTED` |

`time` 使用 `optional_requires: [monotonic-time]`。有此能力时构建系统定义 `ECOS_HAS_MONOTONIC_TIME`，选择 `hal_time_read()` 实现。没有该能力时，仍可用显式采样点计算时间差。服务不配置 SysTick、不借用应用 Timer，也不写 `mtime` 或 `mtimecmp`。已有 [CLINT Driver](clint.md) 仍可单独使用。

## 采样与换算

`ecos/time.h` 中的 `ecos_time_point_t` 包含 64 位 `ticks` 和 32 位 `frequency_hz`。采样不代表 UTC 时间。

| 接口 | 结果 |
| --- | --- |
| `ecos_time_now(&point)` | 读取原始计数和当前频率 |
| `ecos_time_now_us(&us)` | 自当前计数原点起的微秒数，向下取整 |
| `ecos_time_elapsed_us(&a, &b, &us)` | 先对原始计数做无符号差，再转为微秒，向下取整 |

只有返回 `ECOS_OK` 时才使用输出，失败保留原值。时间差允许 64 位计数自然回绕，要求跨度小于半个计数空间。两次采样必须来自同一计数器，且期间时钟频率保持不变。零频率、观察到频率变化、差值达到半范围或微秒结果溢出时返回 `ECOS_ERR_INVALID_STATE`。高低位读取最多尝试四次，持续不一致返回 `ECOS_ERR_IO`。

切换时钟、休眠、手动写计数器或复位后应重新采样并新建超时。两次采样之间先换频又切回、计数停走、同频时钟源切换或部分计数重置无法仅凭采样点可靠识别。跨回绕时使用原始点求差，避免相减两个已取整的绝对微秒值。

## 有限等待

`ecos/timeout.h` 提供 `ecos_timeout_start_us()`、`ecos_timeout_start_ms()` 和 `ecos_timeout_check()`。时长为 `uint32_t`，向上取整为计数间隔。零时长在有效时基上立即到期。开始失败会使旧超时失效。检查返回 `ECOS_OK` 表示尚未到期，`ECOS_ERR_TIMEOUT` 表示已到达或超过边界，其他错误须单独处理。零初始化的对象在开始前检查返回 `ECOS_ERR_INVALID_STATE`。

```c
#include "ecos/timeout.h"

ecos_err_t wait_ready(int (*ready)(void), unsigned poll_limit)
{
    if (!ready)
        return ECOS_ERR_INVALID_ARGUMENT;
    ecos_timeout_t limit;
    ECOS_RETURN_ON_ERROR(ecos_timeout_start_ms(&limit, 20));
    for (unsigned i = 0; i < poll_limit; ++i) {
        int state = ready();
        if (state < 0)
            return state;
        ECOS_RETURN_ON_ERROR(ecos_timeout_check(&limit));
        if (state > 0)
            return ECOS_OK;
    }
    return ECOS_ERR_TIMEOUT;
}
```

示例要求 `ready()` 为非阻塞查询。轮询预算独立于计数器，用于时钟停走时退出，可能早于设定时间耗尽。普通软件超时不能抢占卡住的总线访问或无法返回的调用。涉及硬件验收时同时设置[主机限时](../../components/validation/README.md)。
