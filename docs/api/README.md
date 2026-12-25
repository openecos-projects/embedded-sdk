# ECOS SDK 4.x 公共 API 概览

本文是 SDK 4.x 应用层公共 API 的总入口，说明分层架构、统一的错误模型、配置与
命名惯例，并给出标准应用骨架。各模块的详细参考见子页面：

- [工位协议](../../components/station/README.md) — 串口会话、逐例报告和退出状态
- [CoreMark 基准](../../components/coremark/README.md) — 双轮算法校验、计时与结果复算
- [时间与超时](time.md) — 单调时钟采样、跨回绕计时和有限等待
- [RISC-V 架构接口](../../arch/riscv/README.md) — ISA 特性、机器态 CSR、临界区和屏障
- [硬件验证组件](../../components/validation/README.md) — 有限轮次执行、清理、观测与串口验收
- [C 测试框架](../../components/test/README.md) — 静态用例、前后置动作、断言和结果回调，见 [test-smoke](../../examples/validation/test-smoke/README.md)
- [bsp.md](bsp.md) — BSP：控制台、LED、按键、板级资源
- [core.md](core.md) — 应用入口与退出、错误码和日志
- [gpio.md](gpio.md) / [uart.md](uart.md) / [i2c.md](i2c.md) / [pwm.md](pwm.md) /
  [timer.md](timer.md) / [qspi.md](qspi.md) — 总线与外设驱动
- [archinfo.md](archinfo.md) / [rng.md](rng.md) / [crc.md](crc.md) /
  [rcu.md](rcu.md) / [rtc.md](rtc.md) — 芯片服务类驱动（标识、随机数、校验、
  时钟复位、计数闹钟）
- [interrupt.md](interrupt.md) — T1-Pico、T2-Pico 的 PLIC 和 CH32V103 的 PFIC
- [clint.md](clint.md) / [sdram.md](sdram.md) — 机器计时器与 SDRAM 初始化
- [PS2](ps2.md) / [WDG](wdg.md) — 原始键码与看门狗
- [SPI](../../drivers/spi/README.md) / [DMA](../../drivers/dma/README.md) / [USB](../../drivers/usb/README.md) / [Flash](../../drivers/flash/README.md) — 驱动能力和限制
- [备份域](../../drivers/backup/README.md) / [电源](../../drivers/power/README.md) / [SysTick](../../drivers/systick/README.md) / [窗口看门狗](../../drivers/wwdg/README.md) — 芯片专项接口
- [gpio-interrupt.md](gpio-interrupt.md) / [timer-interrupt.md](timer-interrupt.md) — GPIO
  外部中断和 Timer 周期回调
- [devices.md](devices.md) — 设备驱动（AHT20、AT24C64、蜂鸣器、ESP01S、SGP30、
  PCF8563、ST7735、ST7789、TM1650）
- [components.md](components.md) — libc、heap、LightCoroutine、sfud、FatFs、Letter-Shell、letter-shell-fs、soft-spi、text-editor 与 fcc 使用说明

工程清单中的组件 ID 见 `drivers/<模块>/ecos-component.yml`，例如 `driver-gpio`、`driver-archinfo` 和 `driver-uart`。组件依赖和目标能力由 `ecos validate` 核对。

## 分层架构

[架构指南](../architecture/README.md) 说明了软件调用、组件解析与硬件能力之间的关系。应用可以直接使用 Driver。可选 AM 环境的入口与支持范围见[运行环境](../architecture/environment.md)。

```
Application（用户应用）
    ↓ 只能调用以下公共层
BSP（ecos/bsp/*）/ Device Driver（ecos/device/*）/ Component（应用向组件）
    ↓
Driver（ecos/driver/*，gpio / uart / i2c / pwm / timer / qspi / archinfo / rng /
crc / rcu / rtc / clint / interrupt / sdram）
    ↓
HAL（ecos/hal/*，SDK 内部接口，不承诺稳定）
    ↓
SoC / LL（寄存器与引脚复用，由 Target/Board 决定）
```

**应用只能使用以下公共 API：**

- 外设驱动：`drivers/` 发布的 `ecos/driver/*.h`
- 板级支持包：`boards/include/ecos/bsp/*.h` 与生成的 `ecos/board_resources.h`
- 设备驱动：`devices/` 发布的 `ecos/device/*.h`
- 应用向组件：构建图中的 libc 子集、heap、LightCoroutine、sfud、FatFs、Letter-Shell、letter-shell-fs、soft-spi 和 text-editor（见 [components.md](components.md)）
- 核心运行时：`ecos/error.h`、`ecos/log.h`

**应用不得直接使用：**

- `hal/` 下的 `ecos/hal/*.h` —— SDK 内部接口，跨版本不承诺稳定
- `components/soc/*/include/*_soc.h` —— SoC 寄存器定义
- `board.h` 及任何引脚复用魔法数 —— 板级差异由 BSP 与 `board_resources.h` 屏蔽

## 错误模型

所有公共 API 的返回值遵循同一约定，核心类型为 `ecos_err_t`（`int32_t`，
见 [core.md](core.md)）：

- **0**（`ECOS_OK`）：成功；
- **正数**：成功且携带数据，例如读写字节数、`ecos_i2c_probe` 的 ACK 结果、
  `ecos_uart_try_read` 是否读到字节；
- **负数**：失败，取值为 `ECOS_ERR_*` 系列错误码
  （`ECOS_ERR_INVALID_ARGUMENT`、`ECOS_ERR_TIMEOUT` 等）。

辅助函数 `ecos_result_succeeded()` / `ecos_result_failed()` /
`ecos_err_is_known()` 用于判定结果；`ecos_err_name()` /
`ecos_err_description()` 把错误码转成可读字符串。

控制流宏简化错误处理：

- `ECOS_RETURN_ON_ERROR(expr)`：失败时把错误码直接 return 给调用者；
- `ECOS_GOTO_ON_ERROR(expr, errvar, label)`：失败时记录到 `errvar` 并跳转清理；
- `ECOS_PANIC_ON_ERROR(tag, expr, operation)`：失败时打印错误并停机，
  示例程序普遍使用它。

## 配置结构体惯例

驱动与设备统一采用「配置结构体 + 默认值宏」的初始化方式：

- `ecos_<x>_config_t`：实例配置（时钟分频、周期、引脚等）；
- `ECOS_<X>_CONFIG_DEFAULT`：与配置结构体对应的默认初始化器；
- 总线型模块另有 `ECOS_<X>_DEFAULT` 宏直接选择实例 0。

设备驱动（`ecos/device/*`）的 config 通过总线实例 ID 指定挂载点，例如
`ecos_aht20_config_t` 里的 `i2c` 字段。**应用必须先初始化总线驱动**
（如 `ecos_i2c_init`），再调用设备驱动的 `ecos_<dev>_init`；
设备句柄（`ecos_<dev>_t`）由应用持有，内部含 `initialized` 标志。

## include 命名空间

| 头文件 | 内容 |
| --- | --- |
| `ecos/error.h` | 错误码类型与判定/控制流宏 |
| `ecos/log.h` | 日志与 panic |
| `ecos/driver/<mod>.h` | 外设驱动：gpio、gpio_interrupt、uart、i2c、pwm、timer、timer_interrupt、qspi、archinfo、rng、crc、rcu、rtc、ps2、wdg、clint、interrupt、sdram |
| `ecos/device/<dev>.h` | 设备驱动：aht20、at24c64、buzzer、esp01s_at、sgp30、pcf8563、st7735、st7789、tm1650 |
| `ecos/bsp/<res>.h` | BSP：console、led、button |
| `ecos/board_resources.h` | 由 CLI 依板级清单生成（输出到工程的 `.ecos/generated/include/`），描述板载演示资源 |

## 标准应用骨架

`examples/` 下的每个示例都是同一个形状：初始化控制台 → 用
`ECOS_PANIC_ON_ERROR` 处理每一步错误 → 用 `ECOS_LOGI` 输出进度 →
用 `ecos_timer_delay_ms` 做阻塞延时 → 末尾空转。

```c
#include "ecos/bsp/console.h"
#include "ecos/driver/timer.h"
#include "ecos/log.h"

#define LOG_TAG "app"

int main(void)
{
    ECOS_PANIC_ON_ERROR(LOG_TAG, bsp_console_init(), "initialize console");
    (void)ECOS_LOGI(LOG_TAG, "application started");

    for (;;) {
        /* 周期性工作…… */
        ECOS_PANIC_ON_ERROR(LOG_TAG,
                            ecos_timer_delay_ms(ECOS_TIMER_DEFAULT, 1000u),
                            "delay");
    }
}
```

可直接参考的最小示例：`examples/get_start/hello`（控制台输出）、
`examples/get_start/blink`（LED + 定时器）。

## SDK 4.0 HAL 头文件迁移

WDG、PS2、RCU、RTC、SDRAM、CLINT、ARCHINFO、CRC、RNG 和 PWM 已移除
模块根目录下的旧头文件。应用和设备驱动使用 `ecos/driver/<模块名>.h`，
Target 后端使用 `ecos/hal/<模块名>.h`。构建配置只需添加 `hal/<模块名>/include`。

| 旧代码用途 | 推荐迁移方式 |
| --- | --- |
| 写 WDG、PS2、RCU 或 RTC 寄存器 | 按各驱动的配置及操作接口迁移。裸寄存器写入没有通用的一对一替代。 |
| SDRAM 初始化、CLINT 计时 | 使用 [SDRAM](sdram.md) 和 [CLINT](clint.md) 的公共接口及配套类型。 |
| ARCHINFO 打印或写入芯片标识 | [ARCHINFO](archinfo.md) 只提供读取操作。由应用自行格式化和打印。 |
| CRC 与 RNG 寄存器操作 | 通过 [CRC](crc.md) 和 [RNG](rng.md) 的配置结构体初始化，再调用相应的数据接口。 |
| PWM 初始化、比较值和启停 | 使用 `ecos_pwm_init`、`ecos_pwm_set_pulse_ticks`、`ecos_pwm_start` 和 `ecos_pwm_stop`，按通道配置引脚。 |

GPIO、I2C 和 QSPI 已移除旧头文件。ST7735、ST7789、PCF8563 和 SGP30
使用 `ecos/device/*`，迁移示例见 [Device API](devices.md)。
使用 `ECOS_BOARD_I2C_BUS_CONTROLLER` 的代码可直接读取控制器编号，调用 I2C
接口时请显式包含 `ecos/driver/i2c.h`。

Timer 的轮询延时和计数读取迁移见 [Timer](timer.md)，周期回调见
[Timer Interrupt](timer-interrupt.md)。CL1 与 CH32 的异常处理和现场诊断见
[Interrupt](interrupt.md)。所有 HAL 模块均使用 `ecos/hal/*` 头文件。
