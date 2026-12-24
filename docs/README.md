# ECOS Embedded SDK 4.x 文档索引

[SDK 开发与维护路线图](images/sdk-roadmap.svg) 按日历时间展示各版本的开发记录与维护计划。图中的历史起点分别取自 [1.0 仓库初始化](https://github.com/openecos-projects/embedded-sdk/commit/b290fa4)、[2.0 HAL 首次提交](https://github.com/openecos-projects/embedded-sdk/commit/f9db1ba)、[3.0 Python CLI](https://github.com/openecos-projects/embedded-sdk/commit/aca557f) 和 [3.1 的 CH32V103 适配](https://github.com/openecos-projects/embedded-sdk/commit/ccde44a)。3.2 从 `v3.1.1` 建立开发分支，预计于 2027 年 6 月发布；3.1 计划维护至 3.2 正式发布。

## 4.0 开发入口

- [硬件支持与验收](hardware/README.md) — [清单矩阵](hardware/matrix.md)、[实机清单](hardware/board-checklist.md)、[RTL 清单](hardware/rtl-checklist.md)与 [P0 报告](hardware/p0-report.md)
- [架构与依赖](architecture/README.md) — 软件分层、构建依赖、硬件资源及运行环境
- [Board 与 Target 对照表](architecture/board-target.md) — 当前板卡和无板卡芯片
- [StarrySky T2-Pico](../boards/StarrySkyT2Pico/README.md) — 烧录、引脚、外部堆与 ST7735
- [CL1-2606](../components/soc/cl1-2606/README.md) — Flash XIP、ISRAM、时钟及无板卡测试
- [可选 AM 环境](../environments/README.md) — 初始化公开子模块并构建 `am-hello`

- [StarrySky L4 共享 HAL、启动与链接布局](../components/soc/ysyx-2512-common/README.md) — 外设后端、两级引导、Flash 镜像、PSRAM 和栈堆边界
- [StarrySky L5 / YSYX-9](../components/soc/ysyx-2611/README.md) — `ysyx-2611` 轮询 Target、板级资源与 RTL 仿真

- [install.md](install.md) — 安装指南：Python 安装器、安装路径、工具链处理与多版本切换
- [cli.md](cli.md) — `ecos` CLI 命令、JSON 输出和工程工作流
- [可重复构建](reproducible-builds.md) — 路径映射、清理重建、跨工作区验证和跨宿主摘要比较
- [versioning.md](versioning.md) — 维护分支和开发分支命名、SemVer 与发布门槛
- [agent-skill.md](agent-skill.md) — ECOS SDK Agent Skill：工程/适配/排错/验收流程及显式安装
- [schemas.md](schemas.md) — Board、Target、Component 和 Example 的离线 schema 与样例
- [VS Code 扩展](../tools/vscode-ecos/README.md) — 4.x CLI 的编辑器预览集成与构建任务
- [sdk-3.0-manual-validation.md](sdk-3.0-manual-validation.md) — 3.0 历史基线的宿主、板卡和外部设备验收清单
- [ch32v103-windows-test-checklist.md](ch32v103-windows-test-checklist.md) — CH32V103 第一阶段（原 `3.0.1`）Windows 实机历史记录；分支已撤销，复现方式见 [versioning.md](versioning.md)
- [toolchain-cli.md](toolchain-cli.md) — Python 工具链命令：`ecos` CLI 的工具链识别、状态检查与安装
- [api/README.md](api/README.md) — 4.x 公共 API 概览：分层架构、错误模型、配置惯例与应用骨架
- [api/bsp.md](api/bsp.md) — BSP：控制台、LED、按键与板级资源宏
- [api/core.md](api/core.md) — 核心运行时：错误码与日志
- [api/gpio.md](api/gpio.md) — GPIO 驱动
- [api/uart.md](api/uart.md) — UART 驱动
- [api/i2c.md](api/i2c.md) — I2C 主机驱动
- [api/pwm.md](api/pwm.md) — PWM 驱动
- [api/timer.md](api/timer.md) — Timer 驱动
- [api/qspi.md](api/qspi.md) — QSPI/SPI 主机驱动
- [api/archinfo.md](api/archinfo.md) — Archinfo 芯片标识驱动
- [api/rng.md](api/rng.md) — RNG 随机数驱动
- [api/crc.md](api/crc.md) — CRC 校验驱动
- [api/rcu.md](api/rcu.md) — RCU 时钟复位驱动
- [api/rtc.md](api/rtc.md) — RTC 计数器驱动
- [api/ps2.md](api/ps2.md) — PS2 键盘原始键码驱动
- [api/wdg.md](api/wdg.md) — WDG 看门狗驱动
- [api/clint.md](api/clint.md) / [api/interrupt.md](api/interrupt.md) — CLINT 和机器中断驱动
- [api/gpio-interrupt.md](api/gpio-interrupt.md) / [api/timer-interrupt.md](api/timer-interrupt.md) — GPIO/Timer 中断驱动
- [api/sdram.md](api/sdram.md) — SDRAM 初始化驱动
- [api/devices.md](api/devices.md) — 设备驱动：传感器、EEPROM、蜂鸣器、WiFi 模组、RTC、显示屏、数码管
- [api/components.md](api/components.md) — libc、heap、LightCoroutine、sfud、FatFs、Letter-Shell、letter-shell-fs、soft-spi、text-editor 与 fcc 使用说明
