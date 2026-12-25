# Timer 驱动

周期定时、到期查询与阻塞延时。

头文件：`drivers/timer/include/ecos/driver/timer.h`。
示例：`examples/get_start/blink`（`ecos_timer_delay_ms` 是示例程序的标准延时
手段）。

## 类型与常量

```c
typedef uint8_t ecos_timer_id_t;               /* Timer 实例号 */

#define ECOS_TIMER_DEFAULT ((ecos_timer_id_t)0u) /* 默认实例 0 */

typedef struct {
    uint32_t period_us;   /* 周期（微秒） */
} ecos_timer_config_t;

#define ECOS_TIMER_CONFIG_DEFAULT { 1000u }   /* 1 ms 周期 */
```

## 函数

```c
int ecos_timer_get_instance_count(void);
ecos_err_t ecos_timer_init(ecos_timer_id_t timer, const ecos_timer_config_t *config);
ecos_err_t ecos_timer_deinit(ecos_timer_id_t timer);
ecos_err_t ecos_timer_start(ecos_timer_id_t timer);
ecos_err_t ecos_timer_stop(ecos_timer_id_t timer);
ecos_err_t ecos_timer_get_count(ecos_timer_id_t timer, uint32_t *count);
int ecos_timer_is_expired(ecos_timer_id_t timer);
ecos_err_t ecos_timer_delay_us(ecos_timer_id_t timer, uint32_t duration_us);
ecos_err_t ecos_timer_delay_ms(ecos_timer_id_t timer, uint32_t duration_ms);
ecos_err_t ecos_timer_delay_s(ecos_timer_id_t timer, uint32_t duration_s);
```

- `ecos_timer_get_instance_count()` — 返回当前 Target 提供的 Timer 实例数量。
- `ecos_timer_init()` / `ecos_timer_deinit()` — 初始化/反初始化。
- `ecos_timer_start()` — 启动并**从零重新开始**已配置的周期；
  `ecos_timer_stop()` 停止。
- `ecos_timer_get_count()` — 读原始计数值；未接出计数值的 Target 返回
  `ECOS_ERR_UNSUPPORTED`。
- `ecos_timer_is_expired()` — 到期返回 1，未到期返回 0，失败返回负错误码。
- `ecos_timer_delay_us/ms/s()` — 阻塞轮询延时；**会临时替换所选实例的配置**，
  延时结束后恢复。

## 最小使用骨架

```c
#include "ecos/bsp/console.h"
#include "ecos/driver/timer.h"
#include "ecos/log.h"

#define LOG_TAG "timer"

int main(void)
{
    const ecos_timer_config_t config = ECOS_TIMER_CONFIG_DEFAULT;

    ECOS_PANIC_ON_ERROR(LOG_TAG, bsp_console_init(), "initialize console");
    ECOS_PANIC_ON_ERROR(LOG_TAG,
                        ecos_timer_init(ECOS_TIMER_DEFAULT, &config),
                        "initialize timer");
    ECOS_PANIC_ON_ERROR(LOG_TAG, ecos_timer_start(ECOS_TIMER_DEFAULT), "start");

    for (;;) {
        int expired = ecos_timer_is_expired(ECOS_TIMER_DEFAULT);

        ECOS_PANIC_ON_ERROR(LOG_TAG, expired, "query timer");
        if (expired == 1) {
            (void)ECOS_LOGI(LOG_TAG, "period elapsed");
            ECOS_PANIC_ON_ERROR(LOG_TAG, ecos_timer_start(ECOS_TIMER_DEFAULT),
                                "restart period");
        }
    }
}
```

如果只是要延时，无需 init/start，直接
`ecos_timer_delay_ms(ECOS_TIMER_DEFAULT, 500u)` 即可（见 blink 示例）。

## 注意事项

- 通用示例优先使用 `ECOS_TIMER_DEFAULT`。多实例应用先查询实例数。`ysyx-2512-1` 提供 Timer0～3，默认将 25 MHz 输入预分频到 1 MHz，支持轮询到期但无法读取 CNT。

- T1-Pico 和 T2-Pico 的轮询延时另用 CLINT 监视每段等待。请求时长再加 1 ms 后仍未见到期标志，或 CLINT 连续 4096 次读数无进展时，释放 Timer 并返回 `ECOS_ERR_TIMEOUT`。此保护不改变回调模式，也不能处理无法返回的总线访问。
- 轮询延时函数（`delay_us/ms/s`）会在内部临时改写该 Timer 实例的配置，因此
  **不要与同一实例的周期计时（start/is_expired）混用**；需要两者时请用不同
  实例。
- `get_count` 在部分 Target 上返回 `ECOS_ERR_UNSUPPORTED`，移植代码时做好
  分支处理。
- 周期回调见 [timer-interrupt.md](timer-interrupt.md)；未声明 `timer-interrupt` 能力的
  Target 仍需使用 `is_expired` 轮询。
- CH32V103 公共 Timer0 对应 TIM2，固定 HSI/APB1 8 MHz；支持最大 536870912 微秒周期，
  长周期采用 2 的幂微秒量子并向上取整。`get_count` 换算返回微秒，注册回调后
  同实例的重新初始化、反初始化和延时会返回 `ECOS_ERR_BUSY`。

## 从旧版延时和系统节拍接口迁移

- 延时使用 `ecos_timer_delay_us`、`ecos_timer_delay_ms` 或 `ecos_timer_delay_s`。
- 旧系统节拍包装只配置并启动一个硬件 Timer。改用 `ecos_timer_init`、
  `ecos_timer_start` 和 `ecos_timer_get_count`，分别检查返回值。旧包装在 CH32V103
  上使用 65536 微秒周期，在 2512 和 2611 上使用 `UINT32_MAX` 微秒周期。
- 2512-1、2512-2 和 2611 的计数读取返回 `ECOS_ERR_UNSUPPORTED`。旧包装会把
  读取失败转换为零。需要判断周期到期时用 `ecos_timer_is_expired`。
- 轮询延时会重新配置所选实例，持续计时时请避免在同一实例执行延时。
