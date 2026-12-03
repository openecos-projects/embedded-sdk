# ECOS Embedded SDK 3.1.1

本版修复了工具链 CLI 回归测试在正式版环境中的 SDK 选择问题。`v3.1.0` 的发布流程在这些测试处停止。以下是自 3.0.0 以来的主要变化。

## 新增与修复

- 新增实验性 CH32V103/C8T6 板卡支持，包括 GPIO、TIM2、I2C1、SPI1、ADC、PWM、RTC 和中断示例。
- PWM 驱动支持按时钟 tick 设置脉宽，CH32V103 支持四路输出，并修复周期只有一个 tick 时的电平更新。
- 安装器可安装锁定版本的 wlink。Windows x64 默认使用与 WCH-Link WDM 驱动配套的 x86 版本。
- 修复 StarrySky L4-C2 随机数发生器复位后首次初始化时的时钟使能顺序。
- SDK 随附可按需安装的 ECOS SDK Agent Skill。

## 实机验证范围

CH32V103 的 RTC 备份域时钟选择修复已纳入。修复后 `rtc-counter` 的实机复测仍待完成。DMA、Flash、PWR 和 USB 的初始化检查仅覆盖启动阶段，传输、擦写、低功耗和枚举的实机验证范围见[硬件验证记录](https://github.com/openecos-projects/embedded-sdk/blob/v3.1.1/docs/ch32v103-windows-test-checklist.md)。

## 安装

下载并解压 `ecos-embedded-sdk-3.1.1.tar.gz` 或 `.zip`，在解压目录运行 `python3 tools/install.py`（Windows 使用 `python`）。`SHA256SUMS` 提供归档与 SPDX 文件的校验值。详见[安装指南](https://github.com/openecos-projects/embedded-sdk/blob/v3.1.1/docs/install.md)。
