# SDK 4.x 测试工程师协作指南

第一次参与建议先跑通下方无板练习，再认领一个可独立判定的行为。首批围绕 T2-Pico（`cl1-2606`）和 T1-Pico（`cl1-2512`）。测试开发起点为 `4.0-dev` 的 `de318ff`，新任务基于当前分支，记录实际测试的完整 SHA。普通测试不依赖 AM。

## 1. 第一次运行

按[安装指南](../install.md)准备 SDK 依赖。从源码仓库根目录使用 Bash，Host 需要 C11 编译器。下面的命令只在 `testdir/` 写入临时结果，不访问串口。每次练习使用新的目录。

```bash
mkdir -p testdir
work=$(mktemp -d "$PWD/testdir/onboard.XXXXXX")
sdk4() { python3 tools/ecos.py --sdk . "$@"; }
git rev-parse HEAD > "$work/sdk-commit.txt"
git status --short > "$work/source-status.txt"
sdk4 test list --board t2-pico
sdk4 test run test-smoke --backend host --format json --junit "$work/host.xml" > "$work/host.json"
python3 - "$work/host.json" <<'PY'
import json, sys
from pathlib import Path
report = json.loads(Path(sys.argv[1]).read_text(encoding='utf-8'))
assert report['status'] == 'ok'
assert report['data']['passed'] == 2 and report['data']['result'] == 0
print('test-smoke: 2 PASS')
PY
```

接着准备 RISC-V 工具链，在同一终端完成第一个外设工程。以下命令也不接触设备。`hardware_record.py` 仅在源码仓库提供。

```bash
sdk4 test build validate-timer-irq --board t2-pico --backend serial --path "$work"
app="$work/validate-timer-irq"
sdk4 test run --project "$app" --backend serial --port unused --timeout 20 --dry-run --format json
python3 tools/hardware_record.py --project "$app" --case IRQ-TIMER --image bin > "$work/irq-timer.json"
```

预期得到一个 `timer_irq` 执行计划、六条预期观察和一份 `BLOCKED` 初稿。可以提交 Host V2 和固件 V1 的结果。没有得到 Timer 实测结果。安装 Unicorn 后可另跑 `sdk4 test run test-smoke --board t2-pico --backend unicorn`，该后端从 `main` 开始并替代控制台。遇到问题先核对[后端和退出码](../cli.md#71-测试套件)。

## 2. 认领与交接

1. 在 Issues 搜索用例 ID 和板型。已有任务就在原任务下认领，说明负责范围、可用设备和交付物。新任务使用 `.github/ISSUE_TEMPLATE/test-case.md`。在 GitHub 看不到模板时，从 `4.0-dev` 复制正文，去掉文件开头的 YAML 元数据。任务的负责人和进度以 Issue 为准。
2. 测试工程师提出可观察行为、输入、阈值、重复次数、超时、负例及恢复条件。SDK 维护者核对 API 契约和能力范围。工位负责人核对实物、接线、可操作范围和授权。没有工位时可先认领软件部分。
3. 在任务中区分待认领、进行中、待评审和已交付。受阻时写明缺什么、由谁跟进、哪些部分可以继续。软件 PR 合并后仍缺实物验收的，保留对应 Issue 或链接单独的实测任务。必测项全部有明确结论、缺陷去向和恢复记录后再关闭验收任务。

### 认领示例

`[Test] IRQ-TIMER — T2-Pico 停止后重新注册` 可由一位测试工程师先在 V2 验证正常路径和停止失败，再交给实测负责人做 V4。复用 `validate-timer-irq / timer_irq`，请求周期 1 秒，运行两轮，每轮依次观察 1、2、3。单次等待上限 2500 ms 并保留轮询预算，主机采集 20 秒。任一轮超时、缺序或停止失败都不能通过。V2 可注入停止失败，确认后续清理仍执行。V4 另存板号、镜像摘要和完整串口记录。若还要验证周期精度，另列仪器、容差和打点方法。

### 编号、命名和优先级

| 字段 | 约定 | 示例 |
| --- | --- | --- |
| 用例 ID | 沿用[已有编号](board-checklist.md)。新增使用大写 ASCII 和连字符，按模块和行为区分。新增独立判定用新 ID，保留历史编号 | `IRQ-TIMER`、`IRQ-TIMER-RESTART` |
| 套件 | 全仓唯一，目录名与 `ecos-example.yml` 的 `name` 相同。软件用 `test-`，外设用 `validate-`，工位用 `station-`。基准沿用项目名 | `validate-timer-irq` |
| CASE | 小写 C 函数名，单词用下划线分隔。`test.cases` 与实际报告名称及顺序一致 | `timer_irq` |
| 单次执行 | 记录用例 ID、套件 / CASE、板型与版本、profile、镜像摘要及条件。每次复测分配新的 run_id 或记录目录 | 同一 ID 可在 T1、T2 分开验收 |

分类选软件单元、集成、外设、工位、基准或系统。P0 优先处理启动、常用外设和回归阻断项，P1 处理专项能力与异常恢复，P2 处理持续负载和性能趋势。此处为任务优先级，与 SDK 阶段编号、缺陷影响和 V0～V5 证据等级独立。编号、负责人、优先级、必测范围填写在 Issue 和用例 README 中，不向 Example 清单添加未定义的字段。

## 3. 首批任务与覆盖缺口

先看[自动化套件矩阵](matrix.md#自动化测试套件)核实当前清单。下表按[十二类规程](test-cases-v4.md)列出建议任务。**套件**表示已有自动判定入口，**示例**表示可复用的普通工程，**待开发**表示仍需开发或确认条件。所有行均未在本表签署实物结果。

| 用例 ID | 优先级 | 先测板型 | 当前入口 | 要交付的判定或缺口 |
| --- | --- | --- | --- | --- |
| UART-ECHO | P0 | T2、T1 | 套件 `validate-uart-echo` | 4096 字节一致，损坏和截断分别定位。吞吐率另测 |
| GPIO | P0 | T2、T1 | 套件 `validate-gpio` | 三阶段输入和恢复，另用探头核对输出电平 |
| IRQ-GPIO | P0 | T1 | 套件 `validate-gpio-irq` | 10 个干净脉冲、20 个边沿，注入额外边沿。T2 的 USER 引脚不支持此双边沿用例 |
| IRQ-TIMER | P0 | T2、T1 | 套件 `validate-timer-irq` | 两轮各三次回调，停止、注销和重注册，独立测周期 |
| CLINT-DELTA | P0 | T2、T1 | 示例 `clint-clock` | 对照外部参考，先定容差。回绕、停钟先用模型 |
| PWM | P0 | CH32V103C8T6 | 示例 `pwm-basic` | 记录周期、占空比和停止电平。T1、T2 尚未声明该能力 |
| PLIC-MASK | P1 | T2、T1 | 示例 `plic` | 实际触发、屏蔽、恢复与完成顺序，管理接口自测范围单列 |
| PLL-RECOVERY | P1 | T2、T1 | 示例 `rcu-pll` | 先验证模型中的失败回退，实测需独立换频授权和恢复方案 |
| SPI-LOOP | P0 | T2 | 待开发 | 确认引脚和回环接线，逐字节比对并记录首错。屏幕显示不能证明 RX |
| QSPI-ID | P0 | T2 | 待开发 | 核对空闲总线、器件 ID 和超时释放，排除正在取指的介质。写擦另立任务 |
| I2C | P0 | T2、T1 | 示例 `i2c-scan` | 已知地址 ACK、空地址 NACK、STOP 和下次事务。先核实从机允许探测 |
| SDRAM | P1 | T2、T1 | 示例 `sdram-init` | 授权空闲区域内复核 4 KiB 图样，容量与长稳另测 |
| DMA-COPY | P1 | T2 | 示例 `dma-memory-copy` | 逐字节对比、边界哨兵、超时后保留未停通道的缓冲区 |
| SD-READ | P1 | T2 | 待开发 | 核对介质及只读范围，比较已知块。写入、断电和 SDIO 分任务 |
| I2S-LOOP | P1 | T2 | 待开发 | 核对板级引出、主从时钟、声道顺序及丢帧计数 |
| COREMARK | P1 | T2、T1 | 套件 `coremark` | 双轮 CRC、各至少 10 秒。核实真实时钟与存储条件后才可报告成绩 |
| IRQ-SOAK | P2 | T2、T1 | 待开发 | 预先固定负载、时长、允许丢失数及最大延迟，保留首次异常现场 |

看覆盖率时先冻结板型、用例、目标等级和必测集合。按板和等级分别报告 `PASS / 适用必测总数`，同时列出 FAIL、BLOCKED 和未执行数量。仅有明确不适用理由的 N/A 从分母剔除。复测更新当前结论并保留原记录，重复执行不增加用例数。分母为零时写 N/A。

## 4. 从可运行模板开始

直接复用 CI 持续构建的示例，保留 `CMakeLists.txt`、清单、`main.c` 和 README。先在自己的开发分支选一个目录复制。以下是三种起点，同一任务通常只需一种。

| 模板 | 复制来源 | 修改要点 |
| --- | --- | --- |
| 软件 | [test-smoke](../../examples/validation/test-smoke/README.md) | 保留 `ECOS_TEST_HOST` 分支、静态表和 CASE / END。Host 仅编译测试框架、错误模块、示例源码并用宿主 libc，固件 libc 另用 Unicorn 验证 |
| 外设 | [validate-timer-irq](../../examples/validation/validate-timer-irq/README.md) | 按实际 Driver 修改 `components` 和 `requires`。ISR 只计数，等待有上限，`cleanup` 按已获得的资源逐项清理。`observations` 对应成功路径的有序日志 |
| 工位 | [station-smoke](../../examples/validation/station-smoke/README.md) | 同步修改 `ecos_station_run` 的套件名、CASE 表和数量。使用配置生成的构建 ID。协议 v1 不声明 `observations` |

以下示范新增一个软件套件。只在打算新增用例的源码工作区执行，目标目录已存在时脚本会停止。示范名称用于练习，提交前换成任务的真实名称与断言。不要提交原样复制的重复套件。

```bash
python3 - <<'PY'
from pathlib import Path
import shutil
src = Path('examples/validation/test-smoke')
dst = src.with_name('test-result-boundary')
dst.mkdir()
for name in ('CMakeLists.txt', 'ecos-example.yml', 'main.c', 'README.md'):
    shutil.copyfile(src / name, dst / name)
for name in ('ecos-example.yml', 'main.c', 'README.md'):
    path = dst / name
    text = path.read_text(encoding='utf-8').replace('test-smoke', dst.name)
    text = text.replace('runtime_errors', 'positive_result')
    text = text.replace('ecos_result_succeeded(0)', 'ecos_result_succeeded(1)')
    path.write_text(text, encoding='utf-8')
PY
sdk4 test run test-result-boundary --backend host
sdk4 test build test-result-boundary --board t2-pico --backend unicorn --path "$work"
```

在副本中把 `ecos_result_succeeded(1)` 暂改为 `ecos_result_succeeded(-1)`，重跑 Host 应返回 1，首例 FAIL、第二例仍 PASS。恢复后应返回 0。`test build` 复制出的应用与源码目录相互独立，源码变更后在新目录重新创建工程，或明确同步后再构建。固件只在工程副本中修改时，记得把最终源码带回仓库示例。

每个新增套件的 README 至少填写下表。完整硬件条件可复用[交付表](soc-delivery-v4.md)和[验收记录](validation.md)。

```text
用例 ID / 套件 / CASE / 分类 / 优先级 / 关联任务
目标行为与依据、适用板和排除原因、目标等级、必测范围
前置状态、资源与接线、仪器、风险与许可、是否主动发送数据
执行命令、输入、预期输出、单位与阈值、重复次数、超时与停止条件
负例与预期错误、失败后资源归属、恢复步骤与健康检查
原始证据位置、判定方法、未覆盖范围
```

## 5. 提交、评审与缺陷闭环

- **提交者**在源码根目录运行下列检查。修改示例或能力时重新生成矩阵并审阅差异。涉及协议、工具或共享驱动时补对应回归。按 `CONTRIBUTING.md` 使用 `git commit -s` 签署 DCO，PR 指向 `4.0-dev`，附 `.github/PULL_REQUEST_TEMPLATE/test.md` 正文。只提交源码、清单、说明及必要测试，排除工程副本、制品和原始日志。

```bash
python3 tools/hardware_matrix.py
python3 tools/hardware_matrix.py --check
python3 -m unittest discover -s tools/ecos_cli/tests -p 'test_hardware_docs.py' -v
git diff --check
```

练习结束后如不准备提交该示例，移走练习目录并重新生成矩阵，检查 `git status --short`。提交实际用例时，`git diff --check` 与 `git diff --cached --check` 分别检查未暂存和已暂存内容。

- **评审者**按 PR 的 SHA 独立重做一个正常路径和一个负例。核对能力筛选、实际 CASE 顺序、超时与清理、预期值来源、证据等级和 CI。若宣称跨板支持，列明实际构建和运行的各块板。公共测试不写死 SoC 地址或 IRQ 源号。判定条件改变时解释原因并保留旧结果。
- **验收者**按[证据规则](validation.md)分别签收。Host 或模拟通过不能补签 V4，已有实物可直接 V4。工位 `ERROR` 先区分设备失败和采集条件不足。未授权、缺接线或缺可靠证据保留 `BLOCKED`，软件 `SKIP` 不折算为通过。若只交付软件，明确实测负责人和跟踪任务。
- **发生缺陷**先停危险动作，保存首次失败记录。按 `.github/ISSUE_TEMPLATE/test-defect.md` 提交最小复现、预期和实际、环境、退出码与影响。修复 PR 关联缺陷并补回归。按同一条件复测，工位可用 `--retest-of` 引用原报告。若条件改变，单列差异。完成健康检查并核实恢复后再关闭缺陷。

任务分配、代码评审和 CI 都不授予实物操作权限。打开串口也可能改变控制线。烧录、主动串口发送、写存储、改时钟、启用看门狗等按实际设备和操作逐项确认。私有日志、板号、串口序列号、密钥和用户数据留在受控存储，公开材料只给脱敏摘要与可追溯索引。
