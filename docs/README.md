# ECOS Embedded SDK 4.x 文档

第一次使用 SDK，先按[安装指南](install.md)准备环境，再按[CLI 工程流程](cli.md)创建并构建 `hello`。开发板支持范围可查[硬件矩阵](hardware/matrix.md)，实测结果请核对[证据索引](hardware/p0-17.md)中的固件版本。

## 开发应用

| 任务 | 入口 |
| --- | --- |
| 安装、升级与多版本切换 | [安装指南](install.md) · [工具链与命令行](cli.md#5-工具链命令组) |
| 配置工程、构建与调试 | [CLI 参考](cli.md) · [VS Code 扩展](https://github.com/openecos-projects/embedded-sdk/blob/4.0-dev/tools/vscode-ecos/README.md) · [Agent Skill](agent-skill.md) |
| 使用控制台、外设和组件 | [公共 API 索引](api/README.md) · [BSP](api/bsp.md) · [Device](api/devices.md) · [组件](api/components.md) |
| 理解源码分层与依赖 | [架构指南](architecture/README.md) · [可选 AM 环境](../environments/README.md) |

## 适配芯片与开发板

- [Board 与 Target 对照](architecture/board-target.md) · [清单与 Schema](schemas.md) · [SoC 与 Board 交付规范](hardware/soc-delivery-v4.md)
- [T1-Pico / CL1-2512](../components/soc/cl1-2512/README.md) · [T2-Pico 接线与启动](../boards/StarrySkyT2Pico/README.md) · [CL1-2606 无板卡开发](../components/soc/cl1-2606/README.md)
- [L4 共享 HAL 与引导](../components/soc/ysyx-2512-common/README.md) · [L5 / YSYX-9](../components/soc/ysyx-2611/README.md) · [CH32V103C8T6 实验性适配](../boards/CH32V103C8T6/README.md)

## 测试与交付

| 任务 | 入口 |
| --- | --- |
| 认领测试任务、提交用例或报告缺陷 | [测试工程师协作指南](hardware/test-contributing.md) · [自动化套件矩阵](hardware/matrix.md#自动化测试套件) |
| 自动执行测试 | [ecos test 命令](cli.md#71-测试套件) · [test-smoke 示例](../examples/validation/test-smoke/README.md) |
| 编写跨板测试 | [测试与实板验证开发手册](hardware/development-guide-v4.md) · [十二类测试规程](hardware/test-cases-v4.md) |
| 准备设备和记录结果 | [硬件验收索引](hardware/README.md) · [实机清单](hardware/board-checklist.md) · [可选 RTL 验证](hardware/rtl-checklist.md) · [证据等级](hardware/validation.md) |
| 复现固件和准备发布 | [可重复构建](reproducible-builds.md) · [版本与发布流程](versioning.md) · [旧版本资料](versioning.md#历史资料) |
