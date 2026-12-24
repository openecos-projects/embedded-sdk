# SDK 4.0 P0 验收报告

**结论：软件基线通过，RTL 与实板未签收。** 本报告固定在 `4.0-dev` 的 [bed9993](https://github.com/openecos-projects/embedded-sdk/commit/bed9993b1282ae846c91b969821c0e1d83044324)，SDK `4.0.0-dev.0`、CLI `4.0.0.dev0`、xPack `15.2.0-1`。第四轮增加的文档、生成器和测试不在该次远端运行中。此报告不是发布批准，也不替代新提交的回归。

## 已核对的证据

| 轮次 | 范围和结果 | 未覆盖事项 |
| --- | --- | --- |
| 1 运行库 | 本地 258 项通过、1 项 PowerShell 跳过；38 个相关固件组合通过；RV32E、RV32I、RV32IMC、RV64I 的格式化、内存、算术及 Shell 调用模拟通过。 | 指令模拟不代表芯片时序。C2 FCC 的 32 KiB 专用 RWX 执行段是审核例外，并非所有固件都允许 RWX。 |
| 2 硬件契约 | 94 项专项测试、29 个固件组合通过。检查资源映射、ELF 装载、栈堆边界和启动复制。CL1-2606 的五个无板卡工程均可链接。 | 未测 PLL、真实总线或芯片复位。 |
| 3 自动化和交付 | 本地 263 项通过、1 项 PowerShell 跳过；扩展 8 项通过。临时仓库发布预演：ZIP 与 TAR.GZ 文件集合一致、摘要及 SBOM 检查通过，50 个原生示例可发现。 | 当时的预演不是正式发布。安装器测试不证明烧录器驱动和真实串口可用。 |
| 4 证据核对 | 重新查询 CI，逐项对照 `project list`、远端 Ubuntu 报告和固件包，复核下列组合与摘要。生成[清单矩阵](matrix.md)，建立[记录规则](validation.md)。 | 无本轮外部 RTL 运行和物理仪器记录，不填硬件 PASS。 |

[Actions #51379494892 第二次运行](https://github.com/openecos-projects/embedded-sdk/actions/runs/51379494892/attempts/2) 最终 7/7 成功：Ubuntu x64/ARM64、Windows 2025、macOS Apple Silicon/Intel、Python 3.9、VS Code 扩展。第一次两个 macOS 任务没有获得 Runner；重跑成功后保留其余五项结果。完整固件矩阵来自 Ubuntu x64，并非每台宿主各运行 208 次。

- 203 个原生组合 + [AM 固定提交](https://github.com/openecos-projects/ecos-abstract-machine/commit/e1acb5ed88b6dfec56f3b3f0e88365de7c4fe7aa)的 5 个 `am-hello` 组合 = 208 个默认 profile 构建。ILP32E 93、ILP32 87、LP64 28。CL1-2606 单独计数。`llm-chat` 使用链接占位文件，无模型推理结论。
- 远端 `ecos-ci-ubuntu-24.04/ci-report.json` SHA-256：`1841653eb943bd777bceb6aca747e42ad86014affe3953133b2da7750b37d327`。
- 远端 `ecos-firmware-matrix.tar.gz` SHA-256：`c939fadf185cce80f11d2373980488068793653321cf408ff00830c60a470567`。已核对 208 个 BIN 和 208 份 README 的 416 条 SHA-256；Actions 制品有保留期限，需另行归档。
- **不可用 Git SHA 代替镜像摘要。** 第三轮本地与远端按 Board、示例配对，只有 5/208 个 BIN 字节一致。抽查 L5 `hello` 可见不同的绝对源码路径，未证明这是全部差异的唯一原因。跨路径可重复构建的后续对照与修复见 [P0-13](../reproducible-builds.md)，不追溯改变旧制品。实际测试要记录加载的文件、长度、摘要和配置。

## 第四轮本地复核（基于 bed9993 的工作区）

- Linux 本地共 267 项，266 项通过，1 项需要 Windows PowerShell，未执行。新增用例检查生成矩阵、发布包文档引用及被修改镜像的拒绝行为。
- 208 个组合全部重新构建，与第三轮远端报告逐项核对 Board、示例、Target、profile、ISA、ABI、SDK 和工具链；本次打包的 416 条摘要全部匹配。C2 FCC 保留已审查的专用执行段警告。
- 独立发布预演两种归档各 806 个文件，包含 6 份硬件文档，不带维护工具。安装和重复安装、50 个原生示例发现以及 L4C1 `hello`、L3.1 `text-editor`、C2 `fcc` 构建通过。
- 实际执行了清单中的三组构建准备命令，L4C1 BIN、L5 HEX、CL1-2606 ISRAM BIN 均能生成未测记录。CL1-2606 预载为 2,075 个字，`.mem` SHA-256 为 `056fca486e427fce68a4200c6dc2075e051ae09c8545351528a42117697d7b87`。未接入物理板卡，未安装 Verilator，未进行烧录、串口采集或 RTL 仿真。

## 按范围签收

| 范围 | V1 构建 | V2 已执行子项 | V3 / V4 / V5 |
| --- | --- | --- | --- |
| C1、C2、L3、L3.1 | 默认 profile 14 / 20 / 4 / 24 | [历史系列 UART 模型](https://github.com/openecos-projects/embedded-sdk/blob/bed9993b1282ae846c91b969821c0e1d83044324/tools/ecos_cli/tests/test_legacy_uart.py)仅覆盖相应后端；未启动全部示例 | 无本轮 RTL 和实物签收 |
| L4C1、L4C2、L4C3 | 27 / 22 / 22 | [BIN 启动](https://github.com/openecos-projects/embedded-sdk/blob/bed9993b1282ae846c91b969821c0e1d83044324/tools/ecos_cli/tests/test_startup.py)从 `_start` 经 FSBL、SSBL 到 `main`；[AM 测试](https://github.com/openecos-projects/embedded-sdk/blob/bed9993b1282ae846c91b969821c0e1d83044324/tools/ecos_cli/tests/test_am_build.py)在 L4C2 替代 BSP 串口验证入口与错误路径 | 三板冷启动、串口、PSRAM 和外设待测 |
| L5 | 22 | [MMIO 模型](https://github.com/openecos-projects/embedded-sdk/blob/bed9993b1282ae846c91b969821c0e1d83044324/tools/ecos_cli/tests/test_ysyx_2611.py)；[历史 RTL 记录](../../components/soc/ysyx-2611/README.md#验证记录)来自其他提交 | 当前 RTL 复跑 BLOCKED；实物连接未核实 |
| T1 Pico | 23 | 链接与向量检查不计作实机中断；未据此签收 Timer/PLIC | 待实测中断、串口与 SDRAM |
| CL1-2606 | 五个无板卡工程 | 两种启动镜像到 `ecos_soc_early_init` 入口，未执行 `main` 和外设断言 | RTL BLOCKED；Board 验收 N/A，芯片实测待安排 |
| CH32V103 | 30 | [中断模型](https://github.com/openecos-projects/embedded-sdk/blob/bed9993b1282ae846c91b969821c0e1d83044324/tools/ecos_cli/tests/test_ch32v103_interrupts.py)、[PWM 模型](https://github.com/openecos-projects/embedded-sdk/blob/bed9993b1282ae846c91b969821c0e1d83044324/tools/ecos_cli/tests/test_ch32v103_pwm.py) | 旧 R8T6 证据不覆盖 C8T6；RTC 修复后仍需复测 |

## 退出条件与交接

1. **可复核的软件范围**：在源码根目录执行 `python3 tools/hardware_matrix.py --check`、`python3 -m unittest discover -s tools/ecos_cli/tests -v`。确认使用受管工具链、安装 Unicorn/pyelftools、初始化 AM；检查实际跳过项。运行完整矩阵需按 CI 配置执行 `python3 tools/ci_host_smoke.py --all-examples --report ci-report.json`。
2. **待验证的 RTL 范围**：按 [CL1 与 L5 清单](rtl-checklist.md)固定模型、输入和超时，并附状态字/日志，分别复核结论。只生成 `.mem` 不通过 V3。
3. **待签收的实物范围**：按[实机清单](board-checklist.md)逐板记录供电、恢复、冷启动和收发。优先 L4 三板和 T1 Pico。任一关键用例 `FAIL` 需修复复测；`BLOCKED` 需补证据或明确缩减对外支持范围，不能计入通过。未补齐前不宣布 P0 实机验收完成。
