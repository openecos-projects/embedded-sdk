# 实机验收清单

每一行是待执行用例，不是通过记录。先按[清单矩阵](matrix.md)选板卡、工程及 profile，按[记录模板](validation.md)留存结果。建议先分别签收 T2 Pico、T1 Pico 和 L4C1、L4C2、L4C3，再按下表覆盖其余板卡。共享 HAL 不能替代板级复测。

## 1. 先准备，不自动烧录

- [ ] 查芯片丝印、板号、原理图、启动选择、供电、引脚电压和复用。未确认电气限制前不接线、不上电。断电接线，共地，板端 TX 接适配器 RX；需要输入时反接另一方向。不要将两个输出互接，不用串口适配器反向供电。
- [ ] 核对下载器序列号、目标介质和备份，准备恢复镜像与复位/启动绑带方案。L4 和 T1 Pico 的 mass-storage 都可能显示 `YSYX-HFPLnk`，同一时间只连接一块待测板；复制完成不代表启动成功。
- [ ] 无 provider 的板卡先确认专用加载流程。CH32V103 的 `wlink` 配置允许擦除和解除读保护，可能全片擦除。**未获逐项授权不得烧录、解除保护、写 Flash/EEPROM、启用看门狗、切换 PLL 或进入低功耗。** 不对 CI 包进行批量烧录。

以下在 SDK 根目录运行，只创建独立工程。改变 `board` 或示例前先核对 `supported_boards`。比较 profile 时创建不同目录，用 `--profile` 明确指定。

```sh
set -eu
mkdir -p testdir
work=$(mktemp -d testdir/board-check.XXXXXX)
board=starrysky-l4-c1
app="$work/hello"
python3 tools/ecos.py --sdk . board describe "$board" --format json > "$work/board.json"
python3 tools/ecos.py --sdk . project create hello --board "$board" --path "$work"
python3 tools/ecos.py --sdk . validate --project "$app"
python3 tools/ecos.py --sdk . build --project "$app"
python3 tools/hardware_record.py --project "$app" --case BOOT-TX --image bin > "$work/boot-tx.json"
```

在已获授权且完成加载后，将 `PORT` 设为核实过的独立串口，先启动采集再手动复位。冷启动时确保适配器不断开。只发送一次的日志若未采到要复核采集时序，不要盲目重刷。每次保存独立文件。

```sh
python3 tools/ecos.py --sdk . monitor --project "$app" --port "${PORT:?set PORT}" \
  --timeout 10 --expect 'Hello, World!' --format json > "$work/reset-1.json"
```

## 2. 逐板选择

| 板卡 | 原样工程与接线重点 | 必须分开判定 |
| --- | --- | --- |
| L4C1 / L4C2 / L4C3 | `hello`、`gpio-basic`、`blink`、`pwm-basic`。GPIO1[7] 按下为低，GPIO1[5] LED 低有效；PWM0 CH0 在 GPIO1[14]。 | 三板分别冷启动和复位。仅 C1 声明 `i2c-bus`，C2/C3 不外接测试；`gpio-tm1650` 走 GPIO。 |
| T1 Pico | `gpio-basic`：GPIOA7 → GPIOD4，按键和 LED 均低有效。`gpio-interrupt`、`timer-interrupt`、`sdram-init`。 | PLIC 分配不等于回调；`llm-chat` 需真实模型和词表，CI 占位文件不能用于推理。 |
| [T2 Pico](../../boards/StarrySkyT2Pico/README.md) | `gpio-basic` 读取 GPIOB6 并驱动 GPIOB7，按键和 LED 均低有效。检查 20 MHz 默认时钟、`timer-interrupt` 和 `sdram-init`。 | USER 只支持轮询。SD 写入限 1 bit，4 bit 仅读取。外接 ST7735 单独验收。 |
| C1 / C2 | `hello`、`spi-master-st7735`、`i2c-scan`；显示屏接线以各自 `display` 资源为准。 | C2 分开测试 `flash-xip`、`psram-data`，核对 `.data`、`.bss` 和堆所在介质。FCC 另测，不用首次启动验证执行区。 |
| L3 / L3.1 | 两板分别测 `flash-xip` 和 `mem`；按对应加载器说明复位。L3.1 可测 `blink` 的 GPIO0[26] 高有效。 | LP64 启动和外设单独记录。L3 不套用 L3.1 的 LED、Timer 或 PS2 接线。 |
| L5 | 当前 [BSP](../../boards/StarrySkyL5/README.md) 描述仿真资源。执行 [RTL 验证](rtl-checklist.md)。 | 未核实实物修订、时钟与 Pad 前不把仿真 UART 回环、PWM、I2C 视为实物接线。 |
| CH32V103C8T6 | USART1 PA9/PA10；GPIO PA0 输入 → PA1 输出；TIM1 CH1 PA8；I2C1 PB6/PB7。 | 按[板级适配说明](../../boards/CH32V103C8T6/README.md)复测，不能沿用 R8T6 结果。RTC 保持、PFIC、USB 分项记录。 |

## 3. 子项判定

下面是建议的 P0 验收窗口，不是芯片标称精度。实测前依据时钟、仪器精度和板级规格填写允许偏差；没有可依据的阈值时只记录观测，不签精度 PASS。

| ID / 示例 | 操作与时限 | 通过依据 |
| --- | --- | --- |
| BOOT-TX / `hello` | 核实控制台 115200、8N1；3 次断电冷启、3 次复位，各 10 秒。 | 每次均收到 `Hello, World!`，无乱码、反复启动或异常。另查启动介质，排除调试器代为初始化。 |
| RX-CMD / `mini-os` | 在支持的板上用串口终端输入 `ps`、`uptime`，每条等 5 秒，重复 3 次。 | 每次均返回对应任务或运行时间，心跳继续。`letter-shell-smoke` 只在内部运行 `help`，不测 RX。 |
| GPIO / `gpio-basic` | 30 秒内改变输入 10 次，比较输入、日志和输出实际电平。 | 输出镜像输入，按有效电平解释 LED；日志正确但电平异常仍失败。 |
| BUTTON / `button-state` | 各按键分别按下、释放 10 次，限时 30 秒。 | `button N: pressed` 和 `released` 与相应按键一致，不用机械触点的瞬时跳变次数判定中断丢失。 |
| DELAY / `blink` | 捕获 10 个完整周期，限时 15 秒。 | 高低阶段目标各 500 ms；记录平均值与最大偏差。L4、L5 的 `get_count` 不支持，延时成功不证明可读计数。 |
| PWM / `pwm-basic` | 逻辑分析仪采集至少 2 轮，限时 15 秒。 | 1000 tick 周期，25% → 75% → 停止，每阶段约 2 秒；频率按实际外设输入时钟及分频核算，不能假设全板通用。 |
| IRQ-TIMER / `timer-interrupt`、IRQ-GPIO / `gpio-interrupt` | 分别运行；15 秒采集约 1 秒周期的 `ticks`，再于 30 秒内施加 10 个干净双边沿脉冲。 | 比较实际间隔与计数增量；10 对干净边沿应增加 20。不能用机械抖动推断丢中断。ISR 只计数，主循环持续运行。 |
| I2C / `i2c-scan` | 核实 SCL/SDA、电平、上拉和从机地址，断电接入已知模块，限时 30 秒。 | 在 `0x08..0x77` 中正确识别 ACK 与空地址 NACK；用总线波形核查 STOP。扫描不覆盖数据读写，另测 `i2c-aht20` 等。 |
| SDRAM / `sdram-init` | T1 Pico 和 T2 Pico 分别确认外存空闲、允许覆盖测试区后运行，限时 30 秒。 | `SDRAM 4 KiB read/write check passed`，只代表 1024 个字的单一图样，不代表容量、刷新裕量或长稳。 |
| DISPLAY / `spi-master-st7735` | 按对应 Board 的 SPI 和面板接线，在复位后 30 秒内观察并拍照。 | 与本版示例的图案、颜色和方向相符，无明显错位或截断。 |
| AM-TX / `am-hello` | 使用已初始化的 AM 源码构建；复位后采集 10 秒。 | 出现 `Hello from ECOS AM`。单独记录退出行为，不据此认定 RX 或 Timer 可用。 |

## 4. 扩展和恢复

- 显示与总线：确认 CS、DC、复位、背光电源及共用设备片选。先核对颜色、方向、边界和频率，再连续刷新 30 分钟，记录花屏、丢帧及异常复位。CRC 用相同输入顺序、初值和多项式的独立参考值；RNG 数值变化不证明随机质量。
- V5 扩展需在工程副本执行：覆盖 PWM 的 0/100%、Timer 停止及重启、中断禁用与重新注册、串口短传输、总线 NACK 后恢复。建议持续 30 分钟以上并预先规定负载、次数及容差。保留异常前后波形，不将单次 smoke 计作耐久通过。
- 涉及存储时先确认非启动区、非数据加载区、有备份且已获授权；记录相邻区域、写后比对、掉电保持和恢复。`fcc` 仅在专用卷运行可信自测源码，验证返回 42 后 Shell 仍可用。看门狗和低功耗放最后，先验证复位/唤醒与救援方案。
- 存储与交互扩展：在批准的专用介质上分别核对 SFUD 容量与跨页读写、FatFs 挂载与重启后读回、编辑器保存和退出确认。软件 SPI 单独验证片选与 JEDEC 读取。Shell 交互使用真实串口输入，覆盖退格、历史、长输入和连续操作。
- 超时或失联停止测试，记录最后日志、供电和故障寄存器。断开外部激励，恢复正常启动配置、已知良好镜像与数据，再复测 BOOT-TX。无恢复条件则标 `BLOCKED` 并暂停后续破坏性操作。
