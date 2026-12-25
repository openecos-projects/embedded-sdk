# 附录 B · ECOS SDK 4.x SoC 与 Board 交付规范

[返回开发手册](development-guide-v4.md) · [测试规程](test-cases-v4.md) · [分层设计](../architecture/layers.md) · [清单契约](../schemas.md)

本文给出 SDK 4.x 新硬件的建议交付流程和评审清单。现有解析器执行的约束以 SDK Schema、解析代码及 `validate` 结果为准。接线表、性能数据、工位信息与授权记录由交付方提供，CLI 不能代为确认。

## B.1 先选择接入范围

| 场景 | 应交付 | 避免的重复工作 |
| --- | --- | --- |
| 同一芯片的新 PCB | Board 清单、BSP 组件、资源、接线与加载说明 | 复用已有 Target 和 Driver，无需复制芯片后端 |
| 同一家族的新型号 | 独立 Target、型号配置、差异后端、回归工程 | 仅共享已证实寄存器语义和行为一致的实现，见 [SoC 家族](../architecture/soc-family.md) |
| 全新 RISC-V SoC | Target、工具链约束、启动、链接、异常、基础 HAL 和无板卡或首板工程 | 最小启动通过后分外设声明能力 |
| 新模块或传感器 | Device 驱动、总线绑定、实例参数、接线和验证示例 | 总线传输复用 Driver，器件协议不写入 SoC 后端 |
| 外部验证工位 | 端口、探头、负载、夹具、介质身份、授权和恢复记录 | 工位端口不进入通用 BSP，个人设备信息不进入公共仓库 |

当前 CLI 可以发现外部 Board。新 Target 仍需放入选定 SDK 的 `components/soc/<target>/`。已有芯片的新 PCB 可单独交付板包。新增芯片要注明包含后端的 SDK 提交。参见 [Board 与 Target](../architecture/board-target.md)。

## B.2 各方交付职责

| 负责人 | 交付物 | 评审时需要回答的问题 |
| --- | --- | --- |
| SoC 作者 | `ecos-soc.yml`、启动、链接、时钟、异常入口、HAL 和专用测试 | 哪些实例可用？哪些参数会失败？资源如何清理、错误如何恢复？ |
| BSP 作者 | `ecos-board.yml`、`ecos-component.yml`、必要的 BSP 实现、接线图和板号 | 该 PCB 实际引出了哪些资源？哪些不能同时使用？如何复位和恢复？ |
| SDK 维护者 | 公共 Driver、Device、配置生成、能力解析和契约测试 | 单位、完成条件与错误语义是否跨芯片一致？ |
| 用例作者 | 测试固件、依赖、输入和边界、阈值、预期与故障反例 | 能否复用同一份源码？测到了哪一层？ |
| 主机工具作者 | 采集、协议、超时、校验、原始证据与报告 | 如何拒绝旧会话、断线、错误镜像及不完整结果？ |
| 测试人员 | 每轮独立的工位信息、固件摘要、接线确认、原始数据和恢复记录 | 另一位工程师能否按相同条件复测？ |

## B.3 Target 接入清单

参考 [CL1-2606 Target](../../components/soc/cl1-2606/ecos-soc.yml)。按实际型号声明 `schema`、ID、构建配置和能力。以下按依赖顺序检查。

1. **处理器契约**。写明 XLEN、寄存器集、ISA 扩展、ABI、对齐要求、特权级和可用 CSR。区分 RV32E 与 RV32I，分别核实 `Zicsr`、`Zifencei`、原子指令和缓存维护条件。不能从 RISC-V 架构名称推导可用扩展。
2. **复位与链接**。给出复位向量、装载地址和运行地址，说明 Flash、ISRAM、DSRAM、外存及保留窗口。检查 `_start`、栈边界、`.data` 搬移、`.bss` 清零、堆区间、结果邮箱及可能的二级加载器。核查 ELF 段权限，说明需要执行的 RAM 区域。
3. **运行时初始化**。列明具备可用栈、时钟、外存、控制台、堆的准确阶段。外部 RAM 就绪检查失败时不得注册对应堆。使用独占链接堆的可选环境时遵循[运行环境契约](../architecture/environment.md)，防止重复注册。
4. **时钟和中断**。写明复位时钟、各总线和外设时钟、独立计数源及回绕周期。记录每个源的触发、屏蔽、清除、完成通知与优先级约束。控制器专属源号由后端处理。
5. **逐项开放能力**。为每个能力声明源码、头文件和依赖。覆盖参数错误、不支持、忙、超时与重新初始化等路径，说明失败后设备状态。专用接口保持型号前缀，形成跨芯片契约后再开放通用 Driver。
6. **独立验证**。新 RISC-V Target 在 `build.sources` 中加入 `../../../arch/riscv/startup/runtime.S`，完成栈、数据段、BSS 和芯片早期初始化后单向进入 `ecos_runtime_entry`。根据中断能力提供 `ecos_soc_runtime_quiesce`。从复位镜像验证[启动失败、应用返回与显式退出](../api/core.md)，检查内存边界及退出后的中断状态。先做最小工程构建、ELF 和启动布局检查，再按可用条件做宿主模型、CPU 模拟或实物验证。若尚无正式 Board，可先交付 Target 专项工程。RTL 证据按需附上。

## B.4 Board 与资源清单

参考 [T2-Pico Board](../../boards/StarrySkyT2Pico/ecos-board.yml)、[BSP 组件](../../boards/StarrySkyT2Pico/ecos-component.yml)和[接线说明](../../boards/StarrySkyT2Pico/README.md)。板卡 `schema: 2`、Target `schema: 1` 与 SDK 主版本分开演进。清单中声明的资源以当前 PCB 可用范围为限。

### 建议的引脚交付表

| 资源 | 控制器及引脚 | 方向和电平 | 限制与检查方法 |
| --- | --- | --- | --- |
| 控制台 | 填 UART 实例、TX/RX、连接器针脚 | 分别标明逻辑电压及板端方向 | 波特率、帧格式、是否与下载器或被测口共用 |
| 按键和 LED | T2-Pico USER 为 GPIOB6，LED3 为 GPIOB7 | 按下为低，点亮为低 | `button-state` 轮询，`gpio-basic` 联动，USER 不参加 GPIOA 中断测试 |
| 外设总线 | 填实例、片选、时钟、数据脚及复用组 | 标明驱动、上拉、电压转换 | 外部器件、地址、允许速率、冲突资源和空闲状态 |
| IRQ 打点 | 填可用输出与仪器输入 | 标明有效边沿、驱动能力 | 探头负载、触发阈值、打点开销和回环接线 |
| 下载与恢复 | 填接口、启动选择、复位、救援入口 | 标明启动采样电平和供电顺序 | 目标介质、格式、擦除范围、已验证的恢复镜像 |

表中只有明确标注 T2-Pico 的行给出了该板的示例信息。其余字段按实际板号填写。资源 `console`、`button`、`led`、`gpio-demo`、`pwm-output`、`i2c-bus`、`spi-bus`、`qspi-bus`、`display` 应优先复用已有约定。公共 Console、LED 和 Button 实现位于 `boards/common/`，通过组件按需引入。配置生成的 `ecos/bsp_resources.h`、`ecos/board_resources.h` 不手工修改。

### 新资源如何加到 4.x

建议先写一份资源说明，明确使用者、字段类型、单位、有效范围、必选条件、默认值、冲突和缺失行为。以下为候选设计，未声明为现行标准字段。

| 候选资源 | Board 描述的固定信息 | 工位每轮提供的信息 |
| --- | --- | --- |
| `uart-test` | 实例、引脚、是否共享控制台 | 适配器、端口、实际连接方式 |
| `gpio-loopback`、`irq-test` | 可配对引脚、触发限制、打点口 | 跳线、脉冲源、仪器通道 |
| `pwm-test` | 通道、共享计数器组 | 探头与负载 |
| `spi-loopback`、`i2s-loopback` | 总线与复用冲突 | 回环跳线、时钟来源 |
| `i2c-oled` | 总线、型号、7 位地址和分辨率 | 实装型号、上拉与供电 |
| `sd-card` | 卡槽、检测脚和支持位宽 | 卡身份、容量、授权区间和备份 |
| `memory-test` | 内存布局、保留段、位宽和缓存限制 | 本轮可覆盖区间、运行固件、排除项 |

新增类型化资源时同步更新 `tools/ecos_cli/src/ecos_cli/` 下的 `resources/schemas/board.schema.json`、`project_model.py` 和 `configuration.py`，覆盖缺字段、类型错误、引脚越界、冲突及未请求资源的生成行为。确认只改变一个 Board 的资源后，增量构建只影响使用该资源的工程。对每个生成字段保留唯一的配置来源。

## B.5 后端能力说明卡

为每个外设实例复制下表。无法确认的参数明确标注待测，避免将芯片手册的理论上限直接列为本板保证值。

| 字段 | 填写内容 |
| --- | --- |
| 身份 | Target、板号、芯片步进、实例、后端 API、相关提交 |
| 支持范围 | 输入源、方向、位宽、模式、步进、对齐、最小值、最大值、互斥条件 |
| 计算与误差 | 请求值到实际寄存器配置的映射、舍入方向、独立实测方法 |
| 完成语义 | 同步或异步、返回值单位、部分完成、忙状态、FIFO 与线路完成条件 |
| 故障处理 | 超时来源、取消、清除、重新初始化、重试边界、复位和恢复 |
| 并发与内存 | ISR 可用性、共享状态、DMA 可达范围、缓存维护、缓冲区所有权 |
| 验证 | 适用用例、原始证据、已知限制、当前状态和未测原因 |

针对计划中的时间与时钟服务，至少区分单调计数、计数频率、CPU 周期数、配置推算和独立测量。跨换频需明确计数是否连续。时钟档位交付包括合法组合、快照、稳定等待、超时退出、恢复和回读复核。以上为契约需求，不能直接当作现有函数调用。

## B.6 工位与交付报告模板

以下是人工登记模板，当前 CLI 不读取这份 YAML。将其保存在本轮证据目录。空值代表尚未核实，候选操作默认未授权。

```yaml
station: null
run_id: null
operator_and_date: null
board_id: null
pcb_revision: null
chip_marking: null
firmware_sha256: null
console: {port: null, baudrate: null, framing: null}
power: {source: null, voltage_v: null, current_limit_ma: null}
fixtures: []
instruments: []
allowed_actions: []
writable_ranges: []
backup_reference: null
recovery_steps: []
```

对于同一功能不同模式，逐行记录。下表给出空白工位的初始状态示例，没有任何实测结论。

| 用例 | 目标等级 | 必测条件 | 状态 | 缺口或需要提交的证据 |
| --- | --- | --- | --- | --- |
| BOOT-TX | V4 | 声明了控制台输出 | BLOCKED | 待确认板号、端口、冷启动与复位日志 |
| IRQ-TIMER | V4 | 承诺 Timer 回调 | BLOCKED | 待确认触发周期、计数与持续运行 |
| Timer 周期误差 | V5 | 承诺精度 | BLOCKED | 待提供参考时基、容差和原始波形 |
| SD 写入 | V5 | 承诺该介质与写入模式 | BLOCKED | 待确认介质身份、授权 LBA、备份、读回和恢复 |

## B.7 从 CL1-T3 的独立测试移植到 SDK 4.x

以下路径相对于旧测试工程的 `lhtest/`，用于定位迁移来源。SDK 4.x 当前基线没有名为 `cl1-t3` 的正式 Board。移植前按原工程锁定来源提交及许可，确认芯片型号、存储布局、板级时钟和接线。不能借用 T1-Pico 或 T2-Pico 的链接布局在未知板卡上运行。

| 原测试材料 | 建议复用 | 4.x 中应重新确定的部分 |
| --- | --- | --- |
| `uart/driver/uart_exchange.c`、`uart/tools/uart_transfer.py` | 字节图案、轮次匹配、超时和逐字节核对 | 原始 UART 与 Console 隔离、端口选择、实际完成点 |
| `pll/driver/maxfreq.c`、`gpio/driver/maxfreq.c` | 候选档、采样窗口、长测和回切流程 | Target 允许的时钟档、稳定条件、恢复与测量负载 |
| `timer/driver/irq_latency.c`、`timer/tools/pwm_wave.py` | 延迟统计、周期与占空比分析 | 中断源、清除顺序与入口打点由后端提供，向量入口和 C 回调分别报告 |
| `memory/driver/memory_test.c` | 图案、首错、覆盖率计算 | 重新从 ELF、运行区及授权范围计算可写区间 |
| `dma/driver/dma_sram_sdram.c`、`dma/driver/dma_uart.c` | 路径组合、哨兵和全量数据比较 | 通道、请求线、缓存一致性、每次传输长度与对齐限制 |
| `sdio/driver/throughput.c` | 按方向、模式和长度分别计时 | 识别为 SD 存储块测试，重新确认卡、位宽、授权 LBA 和恢复范围 |
| `qspi/driver/maxfps.c`、`i2c/driver/maxfps.c`、`i2c/driver/oled.c` | 完整帧统计和显示观察 | 器件初始化归 Device，几何参数和总线绑定归 Board |
| `i2s/driver/i2s_loop.c` | 双声道图案与帧匹配 | 时隙、同步、板上回环接线和启动延迟 |
| `coremark/` | 基准校验与运行流程 | 核实上游版本和授权，重做计时、输出与内存移植层 |

第一批只迁移可复核的功能判据。以已知正确和已知错误的记录分别检验主机解析器，再通过至少两款兼容板的构建验证通用依赖。旧测试中的寄存器读写、异常入口汇编、清标志顺序和 PLL 寄存器操作保留在目标芯片专项测试。旧测量值只作历史参考，新报告从当前固件重新采集。

## B.8 交付评审

- [ ] Target 能力对应实际后端，Board 资源对应实际引脚，已说明板卡修订之间的差异。
- [ ] 可复建的最小工程、支持的 profile、已验证的 ISA/ABI 与镜像身份齐全。兼容集合包含正例和预期拒绝的反例。
- [ ] 新增能力带有至少一个可观察用例，注明哪些只完成了 V0～V2，哪些取得了实物证据。未测项目保留计划和原因。
- [ ] 测试人员仅凭交付材料即可选择用例、核对接线、理解阈值和恢复基线，无需修改通用固件中的寄存器、IRQ 号或引脚常量。
- [ ] 报告按方向、位宽、时钟、负载分别统计。确认不支持的可选功能说明 `N/A` 原因。必测项有 `FAIL` 或 `BLOCKED` 时，明确列为未完成范围。
- [ ] 保存修复前后的证据、提交及复测记录。新交付结果与旧型号、旧 PCB 和历史固件分开归档。
