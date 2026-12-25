# ECOS SDK 4.x 硬件验收

先查板卡是否能创建工程，再查对应功能有哪些证据。**清单声明、交叉链接、模拟执行和实板测量分别记录。**

| 需要回答的问题 | 入口 |
| --- | --- |
| 测试工程师如何入门、领取任务和提交 PR？ | [测试协作指南](test-contributing.md) · [自动化套件矩阵](matrix.md#自动化测试套件) |
| 如何从源码到实机完成一次跨板验证？ | [SDK 4.x 测试与实板验证开发手册](development-guide-v4.md) |
| 如何设计功能、性能和故障恢复测试？ | [附录 A · 十二类硬件测试规程](test-cases-v4.md) |
| 新芯片或 PCB 需要交付哪些材料？ | [附录 B · SoC 与 Board 交付规范](soc-delivery-v4.md) |
| 这块板对应哪个 Target，有哪些 profile、资源和原生示例？ | [硬件清单矩阵](matrix.md) |
| 如何给具体功能评级、记录失败或缺失的证据？ | [V0～V5 与记录模板](validation.md) |
| 实物到位后先测什么、接哪里、何时停止？ | [板卡与外设清单](board-checklist.md) |
| 如何准备 CL1-2606 和 StarrySky L5 的 RTL 验证？ | [RTL 清单](rtl-checklist.md) |
| 当前固件有哪些验证证据和待测镜像？ | [P0-17 证据索引](p0-17.md) · [镜像摘要表](p0-17-images.csv) |
| 早期 P0 基线覆盖了什么？ | [历史验收报告](p0-report.md) |

## 维护方式

从 SDK 源码根目录运行，使用与 CLI 相同的 Python 依赖。`tools/hardware_matrix.py` 通过 CLI 的工程解析器读取内置资源，不扫描用户 BSP 和可选环境。修改 Board、Target 或示例后重新生成，检查差异；不要用生成结果覆盖实测记录。

```sh
python3 tools/hardware_matrix.py
python3 tools/hardware_matrix.py --check
python3 tools/ecos.py --sdk . project list --format json
```

最后一条显示当前工作区的实际可选项，可能包含 AM 或用户板卡。`project list` 的组合数不包含同一板卡的其他 profile。使用发布包时直接阅读随包矩阵并用 `ecos --sdk SDK_ROOT ...` 查询；矩阵生成、记录助手和内部 RTL 工程是源码维护工具，不随 SDK 发布。

旧版验收记录见[历史资料](../versioning.md#历史资料)。对外报告请标注具体提交、板卡修订、配置和镜像摘要。
