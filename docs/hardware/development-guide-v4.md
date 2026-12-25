# ECOS Embedded SDK 4.x 测试与实板验证开发手册

适用版本为 SDK `4.0.0-dev.0`，源码基线为 [e69851b](https://github.com/openecos-projects/embedded-sdk/commit/e69851b7b4a19d7629078c7096bcf6bfd8385bce)。本手册面向 ECOS 自研 RISC-V SoC、板卡、SDK 和测试开发人员。文中的 **4.x** 指 SDK 版本，**V4** 专指实机基础验证的证据等级。

**目标**是用同一份测试源码和同一套判定规则验证多款板卡。每个 Target 单独构建固件，每块板单独留存结果。换板时，测试人员只需选板、选用例、确认接线与测量条件。寄存器地址、IRQ 编号和时钟分频细节由芯片后端处理。

| 我需要做什么 | 从哪里开始 | 完成后交付什么 |
| --- | --- | --- |
| 第一次验证一块板 | 下文第 1～3 章、[实机清单](board-checklist.md) | 工程、镜像摘要、按次保存的观测与判定 |
| 编写可移植用例 | 第 4 章、[十二类测试规程](test-cases-v4.md) | 独立示例、资源需求、判定规则及反例 |
| 接入新芯片或新 PCB | [SoC 与 Board 交付规范](soc-delivery-v4.md) | Target、BSP、接线表、能力与验证缺口 |
| 开发自动化工具 | 第 5～6 章 | 运行协议、执行器、失败路径测试 |
| 复核他人的结果 | 第 7～8 章、[证据规则](validation.md) | 可复测记录、覆盖边界、恢复与复测结论 |

第 1～3 章使用当前 CLI。第 4 章介绍如何开发新用例，第 5 章区分已提供的 [C 测试组件](../../components/test/README.md) 与后续规划。第 6 章给出双向工位协议 v1。[ecos test](../cli.md#71-测试套件) 支持只读采集和显式双向测试，仪器仍需独立控制。

## 1. 先确定测什么

### 1.1 一条结论只覆盖一个可观察行为

以 Timer 为例，`IRQ-TIMER` 观察回调计数是否递增，周期精度要另用独立参考源测量，最大无丢失频率还需要能独立计数的激励源。三个问题分别设阈值、出记录。即便它们使用同一份固件，也不共用通过结论。

| 开测前的问题 | 查询位置 | 处理方式 |
| --- | --- | --- |
| 工程能否为该板生成？ | `project list` 的 `supported_boards`、[原生矩阵](matrix.md) | 核对组件依赖、Target 能力、Board 资源 |
| 该实例支持本次模式吗？ | 公共 API、板级说明、芯片后端限制 | 确认实例、引脚组、方向、位宽、频率、冲突与恢复方法。缺少查询 API 时使用已核实的规格与实现 |
| 工位具备实测条件吗？ | 板号、原理图、供电、探头、介质、授权 | 记录实际连线与校准信息，缺项保留 `BLOCKED` |

例如 T2-Pico 的芯片支持 GPIO 中断，板载 USER 却接在 GPIOB6，该组只支持轮询。可执行 `button-state`，不能用该按键验证 GPIOA 的中断能力。

### 1.2 选择证据和基线

| 等级 | 本次能得出的结论 |
| --- | --- |
| V0 清单 | 当前选择的资源和依赖可解析 |
| V1 构建 | 指定配置能链接，已核对实际制品 |
| V2 软件模拟 | 执行过的代码路径满足列出的断言，列明替代的设备和停止点 |
| V3 RTL | 指定 RTL 版本、模型、参数和镜像产生了预期事件 |
| V4 实机基础 | 指定实物上完成冷启动、复位和所声明的 I/O 观察 |
| V5 实机专项 | 在 V4 基础上完成该功能规定的边界、负载、故障恢复和复测 |

已有实物可以直接做 V4。仅在需要证明特定芯片设计的行为时使用 [RTL 清单](rtl-checklist.md)。同一板卡的不同功能可以有不同证据等级。历史 [P0-17 索引](p0-17.md)固定在其原始固件提交，复建后按本次摘要新建记录。

## 2. 第一个工程：跨板 Timer IRQ

### 2.1 准备环境

按[安装指南](../install.md)准备 Python、SDK 依赖、RISC-V GCC、CMake 和 Ninja。以下 Bash 命令从 Git 源码根目录开始，在同一个终端依次执行。`--sdk .` 固定当前源码树，所有构建均在新目录完成，无需板卡或 AM。发布包用户可使用已安装的 `ecos` 替代 `sdk4`，在可写的外部工作区创建工程，按[记录字段](validation.md)手工建档。`tools/hardware_record.py`、`tools/hardware_matrix.py` 和 Git 命令用于源码工作区。

```bash
set -eu
mkdir -p testdir
work=$(mktemp -d "$PWD/testdir/irq-guide.XXXXXX")
sdk4() { python3 tools/ecos.py --sdk . "$@"; }
git rev-parse HEAD > "$work/sdk-commit.txt"
git status --short --untracked-files=normal > "$work/source-status.txt"
sdk4 project list --format json > "$work/catalog.json"
python3 - "$work/catalog.json" <<'PY'
import json, sys
from pathlib import Path
examples = json.loads(Path(sys.argv[1]).read_text(encoding='utf-8'))['data']['examples']
case = next(e for e in examples if e['name'] == 'timer-interrupt')
print('timer-interrupt:', *case['supported_boards'])
PY
printf '工作目录 %s\n' "$work"
```

4.0 当前的 `project list` 从完整列表筛选。若目标板缺失，先检查 SDK 路径、外部 BSP、Board ID 和组件依赖。不要通过移除 `requires` 强行创建工程。

### 2.2 构建、验证并生成未测记录

```bash
build_irq_case() {
  board=$1
  image=$2
  run="$work/$board"
  app="$run/timer-interrupt"
  mkdir "$run"
  sdk4 board describe "$board" --format json > "$run/board.json"
  sdk4 project create timer-interrupt --board "$board" --path "$run"
  sdk4 validate --project "$app" --format json > "$run/validate.json"
  sdk4 configure --project "$app" --format json > "$run/configure.json"
  sdk4 build --project "$app" --format json > "$run/build.json"
  python3 tools/hardware_record.py --project "$app" --case IRQ-TIMER \
    --image "$image" > "$run/draft.json"
  python3 - "$run/draft.json" <<'PY'
import json, sys
from pathlib import Path
r = json.loads(Path(sys.argv[1]).read_text(encoding='utf-8'))
print(r['project'], r['image']['path'], r['image']['sha256'], r['status'])
PY
}
build_irq_case starrysky-t2-pico bin
```

若需对照另外两款芯片，继续执行以下两行。CH32 使用清单中的板卡别名，记录中使用解析后的正式 ID。

```bash
build_irq_case starrysky-t1-pico bin
build_irq_case ch32v103-c8t6 hex
```

| 板卡 | Target | 默认 profile | 中断控制器 | 本例留档文件 |
| --- | --- | --- | --- | --- |
| T2-Pico | `cl1-2606` | `flash_xip` | PLIC | BIN |
| T1-Pico | `cl1-2512` | `flash_xip` | PLIC | BIN |
| CH32V103C8T6 | `ch32v103` | `flash` | PFIC | HEX |

执行完应看到各板独立的 `draft.json`，状态均为 `BLOCKED`。记录工具校验 `build/artifacts.json` 引用的文件，输出所选镜像路径、大小、SHA-256、ELF 摘要、配置指纹、ISA、ABI 和入口。它无法确认连接的设备或已加载固件。改过源码或配置后重新构建，加载格式改变时重建记录。一次失败产生的空文件或不完整 JSON 不可归档为结果。

### 2.3 理解代码边界

阅读 [main.c](../../examples/peripherals/timer/interrupt/main.c) 和 [示例清单](../../examples/peripherals/timer/interrupt/ecos-example.yml)。配置 `1000000u` 表示请求周期 1,000,000 微秒。调用顺序为初始化控制台、初始化 Timer、注册回调、配置中断阈值、打开全局中断、启动 Timer。回调仅增加 `tick_count`，主循环在值发生变化时输出 `ticks`。后端负责中断源，应用不要再分配同一个源。

原样工程持续运行。主循环可能在两次输出之间收到多次回调，串口也可能丢字节。`ticks` 跳号需要结合波形、原始计数和串口状态排查。该示例没有有限轮次协议、独立时间戳或自动 PASS 行。

## 3. 实物验收：从接线到判定

### 3.1 进入实机前

1. 确认板号、芯片丝印、PCB 修订、供电、引脚电压、时钟源、启动方式和救援方法。按[逐板清单](board-checklist.md)核对接线。断电接线，共地，板端 TX 接适配器 RX。避免反向供电和输出相接。
2. 指定一块板、一个端口和一个镜像，核对下载器身份、擦除范围、备份与授权。这里的构建命令不包含烧录。授权后按该板文档加载，保存工具命令、退出码及实际写入文件摘要。对可能解除读保护的设备先核实擦除后果。
3. 首次使用该板先按 `BOOT-TX` 进行 3 次冷启动和 3 次复位，每次 10 秒。换入 Timer 镜像后重新核对启动和复位行为，单独记录。不要根据上一份 Hello 日志推断 Timer 已启动。

### 3.2 采集与判读

仅在已完成授权加载后执行。下面固定选回 T2-Pico，避免沿用上个循环的工程。将 `PORT` 环境变量设置为已核对的端口。打开采集后立即手动复位，保留完整观察窗口。每次执行都会创建新的采集目录。

```bash
run="$work/starrysky-t2-pico"
app="$run/timer-interrupt"
sample=$(mktemp -d "$run/reset.XXXXXX")
rc=0
sdk4 monitor --project "$app" --port "${PORT:?请先指定已核对的串口}" \
  --timeout 15 --format json > "$sample/monitor.json" 2> "$sample/monitor.err" || rc=$?
printf '%s\n' "$rc" > "$sample/exit.txt"
printf '采集目录 %s，退出码 %s\n' "$sample" "$rc"
```

先看退出码、错误文件和 JSON 状态，再检查 `data.output`。`--timeout` 到期正常结束只说明采集完成。`--expect` 会在命中文本后提前退出，适合查找启动标记。当前 JSON 输出只保留最后 65,536 字节，并将无效 UTF-8 替换为文本字符。二进制回显、高速吞吐和单事件时间戳要用原始字节采集工具。

**建议的首次功能检查**是在开测前约定复位后 15 秒内看到一次 `Timer0 interrupt ready`，随后至少观察到 10 个连续递增的 `ticks` 值，期间无异常复位。若打开端口到复位的延迟挤占观察窗口，重新采集完整窗口。该检查只证明日志可见和回调持续工作。周期精度另设容差，用经校准的参考源采样并保存波形。

| 观察到的现象 | 本轮处理 |
| --- | --- |
| 看见启动行、计数满足约定、无复位 | 功能子项可记 `PASS`，另附冷启动和复位记录 |
| 有效采集中只有启动行，规定时间内没有计数 | 功能子项 `FAIL`，记录中断使能、来源、清标志和最后状态 |
| 日志缺号 | 按预设的日志连续性标准判定，不能直接归因为 ISR 丢失 |
| 串口断开、采集过晚或镜像身份不明 | 无有效证据的子项记 `BLOCKED`，排除工位问题后重测 |
| 没有独立参考时基 | 周期精度保留 `BLOCKED`，不影响回调功能的独立判定 |

## 4. 开发一项可复用的硬件测试

新贡献者可先按[测试协作指南](test-contributing.md)完成无板练习、选择模板并登记用例 ID。

### 4.1 从测试问题反推依赖

先写用例卡，再写固件。每张卡包含 ID、要证明的行为、前置资源、输入及次数、起止事件、观测点、阈值、停止条件、恢复动作、证据文件。原样示例用于演示，有限次数和自动化版本使用独立名称，避免改变现有用户示例。

以 [validate-timer-irq](../../examples/validation/validate-timer-irq/README.md) 为例，保留应用根目录的 `CMakeLists.txt`，避免 Windows 中文路径中的目标文件名问题。可直接使用 `ecos test build validate-timer-irq --board t2-pico --backend serial`。以下摘录省略了[完整清单](../../examples/validation/validate-timer-irq/ecos-example.yml)中的六条 `observations`。

```yaml
schema: 1
name: validate-timer-irq
sources: [main.c]
components: [test, validation, driver-timer, driver-timer-interrupt, driver-interrupt]
requires: [console]
test:
  cases: [timer_irq]
  backends: [serial]
```

组件已引入 `timer`、`timer-interrupt` 和 `interrupt`。通用用例不要求 `plic`。专门验证 PLIC 优先级、阈值和仲裁时另建子项，确认 PFIC 板被正确排除。需要 GPIO 打点时单独声明 GPIO 驱动、可测引脚和接线，保留基础用例。

### 4.2 有限轮次版本的实现顺序

1. 初始化输出通道，确认本轮 ID、请求周期、预期事件数和独立截止时间。计时器正被测试时，超时不能依赖同一个回调推进。
2. 清空本轮计数与错误状态，初始化并注册回调。每个 API 检查返回值，保留第一个错误及阶段。
3. 启动后由 ISR 维护计数或预分配的时间戳缓冲。主循环安全读取快照，避免在中断里打印、阻塞或动态分配。RV32 读取宽于 XLEN 的共享值需处理撕裂，`volatile` 本身不保证原子性。
4. 达到目标、出现错误或超时后停止 Timer，再注销回调。记录停止时的最终值、超额事件和恢复结果。若缺少独立板端时基，主机仍须限时，并标明板端超时路径尚未验证。
5. 对比独立触发数、回调数和主机收到的记录数。用故意缺少事件、错误轮次、重复结束帧和无响应四个反例验证判定程序。

### 4.3 合入前检查

- 通用用例只依赖公开 [Driver、Device、BSP 与组件](../api/README.md)。专属寄存器测试留在 Target。测试组件按需编译，普通应用无需安装 AM 或测试环境。
- 用 `project list` 检查名称唯一且至少有一个兼容 Board。对目标板各做一次干净构建，对不兼容板确认能力错误，维护板级资源的单一来源。
- 新增官方示例会影响全量 CI、制品数量和体积报告。源码工作区运行 `python3 tools/hardware_matrix.py` 更新矩阵，审阅差异后用 `python3 tools/hardware_matrix.py --check` 检查。已有历史证据快照保持原样。
- 记录宿主或模拟测试的入口、替身和断言。缺少实物时交付构建证据和待测卡，按板分别列出缺口。

## 5. 测试框架现状与规划

本章的 C 组件和 [test-smoke 示例](../../examples/validation/test-smoke/README.md) 在手册初版基线之后加入。用 `ecos component describe test` 确认所选 SDK 含此组件。使用 `ecos test list --board t2-pico` 查询兼容套件，使用 `ecos test run test-smoke --backend host` 执行宿主测试。[硬件验证组件与工位操作](../../components/validation/README.md)列出四个有限轮次工程。[CoreMark 双轮基准](../../examples/benchmark/coremark/README.md)使用同一测试框架和工位会话。

| 模块 | 规划职责 | 边界 |
| --- | --- | --- |
| `components/test/` | C 用例注册、断言、前后置动作、结果回调 | 允许裸机静态分配，不强制 UART、堆、Shell 或 RTOS |
| `components/validation/` | 单用例执行、清理、结果输出与轮询上限 | 应用通过公开驱动施加或读取激励，主机独立限时 |
| `components/coremark/` | 基准程序和移植层 | 单独按上游版本、许可及有效性规则管理 |
| `tools/ecos_cli/src/ecos_cli/testing/` | 发现、计划、执行、超时、证据及报告 | 复用项目解析和制品校验。Host、模拟器、串口分别实现 |

第一版用 `ecos-example.yml` 描述可构建的板级测试，用例 ID 与镜像可一对多对应。先复用现有工程模型。待明确测试特有字段后再评估独立清单。通用软件单元测试无需伪造 Board。

`ecos test list` 按[测试声明](../schemas.md#example-v1)筛选。`ecos test build` 创建可复用工程。`ecos test run` 可以执行 Host、Unicorn 或采集串口，校验 CASE 与 END，输出 JSON 和 JUnit XML。工位、镜像身份和授权仍由操作者核对。命令不会自动烧录。

### 5.1 建议实施顺序和验收条件

| 阶段 | 本轮交付 | 独立验收 |
| --- | --- | --- |
| P1-00A | 已提供 C 测试库、宿主自测与裸机示例 | 正常、断言失败、前置失败和清理路径可重复，交叉编译通过，未启用测试的固件摘要不变 |
| P1-00B | 已提供 CLI 测试发现、构建、执行和报告 | 正确筛选板卡，缺能力的反例被拒绝。用模拟数据回放成功、超时和协议异常，默认不操作硬件 |
| P1-00C | 已提供 Timer IRQ、UART 二进制回显、GPIO 轮询与双边沿 IRQ | 按兼容范围分别构建。用例能在不修改芯片常量的情况下复用，有实物时按板独立签收 |
| P1-01、02 | 已提供 [RISC-V 架构](../../arch/riscv/README.md)和[时间与超时](../api/time.md)接口 | 按编译目标校验 ISA，覆盖计数回绕、时钟失效和采样频率变化。工位记录板端实际等待模式和主机超时 |
| P1-03 | 已限制 [UART 发送](../api/uart.md)等待，增加 CL1 总线和[传输故障恢复](../../components/soc/cl1-2606/IP.md)检查 | 用寄存器模型注入停钟、持续忙、仲裁丢失和错误回读。实物按板复测短写、资源释放和恢复后首次传输 |
| P1-04 | 已统一[整数现场与异常诊断](../api/interrupt.md)，共享 CL1 PLIC | 模拟器检查寄存器恢复、异常现场和完成通知顺序。实板另查向量进入、栈余量、优先级和持续响应 |
| 后续核心模块 | 运行时入口 | 每个新增契约同时提交正反例，并按实物确认恢复行为 |
| P1-05 | 已提供[应用入口与退出](../api/core.md) | 从复位验证初始化、应用返回和退出状态 |
| P1-06 | 已提供[工位自检](../../examples/validation/station-smoke/README.md)、串口会话及复测关联 | 核对本地制品和 READY，拒绝错误会话与乱序结果。板卡身份及授权单独核实 |
| P1-07 | 已提供[基准计时与校验](test-cases-v4.md#a12-coremark) | 复核两组种子及 CRC、计时换算、最短时长与构建输入。实际成绩须另核硬件条件 |
| 后续专项 | 仪器联动、压力测试与性能对比 | 固定条件下可从原始记录复算指标，危险测试有独立的授权与恢复验证 |

这张表供开发排期使用。已有 `project`、`build`、`monitor` 流程可先用于板卡验证，无需等候新框架。

## 6. 双向工位协议 v1

`serial` 保持只读。`uart-echo` 独立实现[定长回显握手](../../examples/validation/validate-uart-echo/README.md)。`station` 需要专用固件，`station-smoke` 和 `coremark` 共用[工位组件](../../components/station/README.md)，不向已有四类验证工程注入控制命令。参见[工位配置、启动顺序与复测](../../examples/validation/station-smoke/README.md)。

每行使用 ASCII、单个空格分隔。主机发送 LF，接收 LF 或 CRLF。下表用 `build` 表示工程配置指纹、`id` 表示本轮 16 位小写十六进制随机数、`suite` 表示示例名、`n` 表示清单用例数。协议前缀保留给控制行，普通日志不能触发状态迁移。

| 方向 | 线上的字段顺序 | 校验 |
| --- | --- | --- |
| 板 → 主机 | `ECOS_STATION READY 1 build suite n` | 本地制品通过摘要和新鲜度检查后，逐字段核对。标识不符禁止发送 START |
| 主机 → 板 | `ECOS_STATION START id suite n` | `station-smoke` 固定三项用例，`coremark` 固定两轮。无任意命令或参数执行 |
| 板 → 主机 | `ECOS_STATION ACK id suite n` | 必须回传本次会话及相同参数 |
| 板 → 主机 | `ECOS_STATION DATA id seq case status` | 序号从 1 连续递增，名称与清单同序，状态为 PASS、FAIL 或 SKIP |
| 板 → 主机 | `ECOS_STATION END id passed=P failed=F skipped=S result=R` | 终态唯一，按 DATA 复算数量和结果。断言失败时 R 为 1，全部跳过由主机另判失败 |

整段会话在同一主机超时窗口内采集，重复 READY、重复 END、旧 ID、缺失行和不完整尾行均拒绝。报告中的时间指主机观察时刻，不能用于测量芯片执行周期。工程指纹由构建输入生成，最终 BIN、HEX、ELF 摘要另存于主机。固件自报值仅用于区分构建，无法证明设备身份、实物接线、仪器精度或介质恢复。

串口与被测 UART 共用时按握手、定长二进制传输、恢复文本、核对摘要四阶段执行。原始数据不得走有换行转换的 Console；载荷中的 `PASS`、换行和零字节不能被当作控制消息。仅有 TX 的设备可做单向启动采集，报告中注明无法验证双向握手。

主机为每次执行保留原始字节、带时间戳的事件和解析结论。超时、异常重启、协议冲突均需明确记录。允许重试时分配新 ID，保留首次失败。建议以 JSON 保存完整状态，另导出 JUnit XML，映射 `BLOCKED`、`N/A` 时保留原因和必测标记，防止缺失必测项被统计为全通过。

## 7. 归档和故障定位

每次执行创建独立目录，项目构建文件之外至少保存以下材料。涉及用户数据、设备标识和私有路径时，原始材料受控保管，对外报告另做脱敏。

```text
<board>/<case>/<run-id>/
├── identity/       SDK 提交、差异、Board、Target、profile、工具版本
├── firmware/       实际镜像、ELF、MAP、配置、artifacts.json、摘要
├── setup/          板号、接线、仪器、阈值、授权与恢复方案
├── raw/            原始日志、波形、照片、采集退出码
├── draft.json      保留原始未测记录
└── result.json     补齐实测字段、状态、证据摘要与复测关联
```

复制初稿填写结论，逐项补齐 `sdk_commit`、`example_and_changes`、`operator_and_date`、`board_revision_or_rtl_commit`、`setup_and_wiring`、`command_and_exit`、`expected_and_timeout`、`measurements_and_repetitions`、`evidence_files`、`recovery`、`evidence_level`、`status` 与 `reason`。证据路径使用归档内相对路径，每个原始文件附 SHA-256。未测时保留空的实际证据等级，另写计划等级。完整定义见[记录规则](validation.md)。

| 症状 | 建议排查顺序 |
| --- | --- |
| 找不到用例或板卡 | SDK 选择 → 子模块与用户 BSP → ID/别名 → 组件与能力声明 |
| 配置成功但链接失败 | 工程入口 → 实际 profile → 缺失后端 → ISA/ABI → 链接布局和容量 |
| 制品校验失败 | 保存错误 → 核对工程归属和修改时间 → 在新目录复建 → 对照摘要，禁止手改清单绕过检查 |
| 上电后静默 | 电源和启动绑带 → 端口身份、接地、电平和波特率 → 采集时序 → 实际镜像、入口和异常现场 |
| 性能波动 | 时钟来源 → 缓存和代码位置 → 数据规模 → 日志开销 → 仪器采样率和负载 → 重复统计 |
| 运行中失联 | 停止外部激励，保留最后阶段与故障现场，按已确认的恢复步骤回到基线并复测 `BOOT-TX` |

## 8. 交付前复核

- [ ] 每个必测项都有 `PASS`、`FAIL` 或带原因的 `BLOCKED`。`N/A` 仅用于确认不适用的可选项。
- [ ] 同一用例在不同板、方向、位宽、时钟、固件或接线下分别记录。报告明确覆盖和未覆盖范围。
- [ ] 从原始计数、时长和公式可重算结果。保留首次失败、修复提交和复测记录。
- [ ] 能依据镜像摘要找到当时实际加载的文件。能够区分本机构建、CI、模型、RTL 和实物证据。
- [ ] 已恢复工位、介质和启动配置。缺少恢复证据的有风险操作不得标记为完整通过。

继续阅读 [十二类测试规程](test-cases-v4.md) · [SoC 与 Board 交付规范](soc-delivery-v4.md) · [CLI 命令](../cli.md) · [可重复构建](../reproducible-builds.md)。
