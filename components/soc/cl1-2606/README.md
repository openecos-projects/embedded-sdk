# CL1-2606 SoC

单核 CL1 / CX55 ASIC，`rv32imc_zicsr_zifencei`、`ilp32`。综合所用
`Cl1Top_FullSoc_Syn_fence.sv` 的 `misa` 为 `0x40001104`，不声明 A 扩展，
应用和预编译库都不能依赖 AMO 或 LR/SC。此 Target 提供 SoC 启动和 HAL，
不提供板级 BSP、`console`、LED、外部存储容量或烧录器。`hello` 示例依赖板级
`console`；无板卡时可以直接使用 `driver-uart`，见下方测试工程。

## 构建和启动

以下 `tests/` 工程随 Git 源码提供，不打入 SDK 发布包。在已安装 SDK CLI 依赖和
工具链的 `embedded-sdk` 源码根目录执行：

```sh
python3 tools/ecos.py --sdk . target describe cl1-2606
mkdir -p testdir
work=$(mktemp -d testdir/cl1-2606-driver.XXXXXX)
cp -R components/soc/cl1-2606/tests/driver_smoke "$work/app"
python3 tools/ecos.py --sdk . validate --project "$work/app"
python3 tools/ecos.py --sdk . build --project "$work/app"
```

| `boot_sel` | `.ecos/project.config` | 入口与加载方式 |
| --- | --- | --- |
| 0 | 默认，`CONFIG_CL1_2606_ISRAM_BOOT=n` | `0x20000000`，16 MiB 只读映射窗口，Flash XIP |
| 1 | `CONFIG_CL1_2606_ISRAM_BOOT=y` | `0x01000000`，启动前把镜像装入 ISRAM |

ISRAM 和 DSRAM 各 64 KiB，不使用 NIC 译码窗口中的镜像地址。栈从
`0x01010000` 向下增长，链接时至少预留 4 KiB。`.data` 和 `.bss` 在
`0x01800000` 开始的 DSRAM 中。选择 `heap` 组件时只注册剩余的 DSRAM。
无板卡工程默认使用 24 MHz，启动不切 PLL，不访问外部 SDRAM。
[StarrySky T2-Pico](../../../boards/StarrySkyT2Pico/README.md) 默认使用 20 MHz，
启用 `CONFIG_BOARD_SDRAM_HEAP` 后在启动时初始化并注册 32 MiB 外部堆。
`hal_sdram_init()` 使用 x16、CL3、突发长度 8，按 HCLK 计算 6 µs 刷新间隔
（20 MHz 时为 120 拍）。其他器件需核对时序与模式地址。

## 无板卡启动验收

`tests/driver_smoke` 只使用公共 Driver，不依赖板级资源、外部 EEPROM、SDRAM
或堆。复位后从参考时钟启动，测试 `.data`、`.bss`、从 `.isram.text` 执行、
CPU 时钟查询、CLINT、Timer0 经 PLIC 回调和 UART0 发送。参考时钟频率是软件
配置值，测试不能代替对实际频率的测量。

1. 默认生成 `build/retrosoc_fw.bin`，从启动 Flash 偏移 0 加载；也可在
   构建前在项目 `.ecos/project.config` 中加 `CONFIG_CL1_2606_ISRAM_BOOT=y`，
   将镜像预装到 `0x01000000`。参考时钟为 20 MHz 时另加 `CONFIG_CL1_2606_OSC_HZ=20000000`。
2. 按上表选择启动源并复位。UART0 设为 115200 8N1，预期收到 `PASS`。
   通过调试器读取 `0x01803ff0`：`0x13579bdf` 表示已进入 main，`0x5a5ac0de`
   表示检查全部通过且串口写入已返回，`0xdeadc0de` 表示失败。`0x01803fec`
   是最近检查的源码行号。串口物理输出须另外观察，邮箱不表示最后一位已经发完。
3. 两种启动模式分别冷启动。测试独占上述 DSRAM 邮箱、Timer0、PLIC 和 UART0；
   不要将测试邮箱地址作为普通应用的保留区。测试不更改 PLL，不写入外部存储。

## HAL 边界

- `CONFIG_CL1_2606_OSC_HZ` 默认 24 MHz，与 `soc_tb` 一致。20 MHz 输入需改为
  `20000000`。CLINT 和四路 Timer 使用参考时钟除四；Timer 以微秒为单位，
  要求参考时钟为 4 MHz 的整数倍。轮询读 `TIMERS_RAW`，中断读各自的 EOI。
- UART 0/1 分别位于 `0x10010000`、`0x10011000`，按各自 CRU 时钟取整分频。
  支持 5–8 数据位、无/奇/偶校验、1/2 停止位。5 位数据不支持 2 停止位。
- `ecos_rcu_pll_apply()` 和 `ecos_rcu_pll_get_freq()` 可直接调用，见下文。
  本芯片没有通用 RDIV/CTRL 接口，`ecos_rcu_init()` 和 `ecos_rcu_deinit()`
  返回 `ECOS_ERR_UNSUPPORTED`，可直接查询时钟。
- PLIC 使用 M 态 context 0、优先级 1–7。当前接出的源为 UART 1–2、Timer 3–6、
  GPIO A 7–14、I2S 15、SSI 16、I2C 17、MSHC 18、DMAC 19。GPIO A/B 各 8 位，
  只有 A 口支持中断，硬件不支持双边沿。CLINT 的 MSIP 未接 CPU。
- DW I2C 采用标准模式，`clock_divider` 是分别写入 HCNT、LCNT 的计数值。
  该 IP 配置用 9 位 DATA_CMD，FIFO 空时自动 STOP，方向变化时自动重复 START。
  单次写入和读取合计最多 64 字节；`probe` 通过读一字节探测，会推进从机读指针。
- `driver-spi` 和 `driver-qspi` 共用 `0x10040000` 的 DW SSI，同时申请会返回
  `ECOS_ERR_BUSY`，切换前先 deinit。SPI 支持模式 0–3、8 位全双工、MSB/LSB 优先。
  SPI 公共驱动用 GPIO 保持片选，每个字节还会使能硬件 CS0 来启动移位器；注意外部
  CS0 从机也会被选中。QSPI 走单线，命令/地址事务使用 CS0，和启动 Flash 分离。
  `clock_divider=0` 选择默认分频 10，显式分频只允许 2 至 65534 的偶数。
  8/16/32 位原始帧支持 CS0/1，公共接口重复发送最多 32 个字。命令写入先预装
  FIFO，命令、地址和数据合计最多 128 字节，超出返回 `ECOS_ERR_UNSUPPORTED`。
- 通用 DMA、I2S、SD 存储卡和 SDIO 功能卡的组件选择、缓冲区限制、时钟和
  诊断见 [数据传输与 IP 验收](IP.md)。

## PLL 切换与恢复

工程选择 `cl1-2606-clock` 和 `driver-rcu`，包含 `ecos/cl1_2606/clock.h` 和
`ecos/driver/rcu.h`。在单核 M 态、外设空闲、尚未启用 SDRAM 时调用。例如：

```c
ecos_rcu_pll_config_t cfg = {
    .n = 32, .select = ECOS_RCU_PLL_SELECT_X1, .od = ECOS_RCU_PLL_OD_2,
    .cpu_div = 2, .axi_div = 2, .ahb_div = 4, .keep_apb = true,
};
ecos_err_t rc = ecos_rcu_pll_apply(ECOS_RCU_DEFAULT, &cfg);
cl1_clock_rates_t rates;
if (rc == ECOS_OK) rc = cl1_clock_measure(&rates);
/* 完成高速区间后，调用 cl1_clock_use_reference() 返回参考时钟。 */
```

24 MHz 参考输入时，该配置得到 CPU/AXI 192 MHz、AHB 96 MHz、APB 24 MHz；
20 MHz 时分别为 160、160、80、20 MHz。不要套用其他 SoC 的默认 PLL 参数。
此目标按 24 MHz 参考输入、384 MHz CKOUT1 的时序约束设置上限，不代表硅片实测：

- X1 固定，N 为 17–63，VCO 为 500–1200 MHz，OD 支持 /1、/2、/4、/8。
  主分频必须是 2–254 的偶数。CPU、AXI、AHB 上限 192 MHz，APB 上限 96 MHz。
  `keep_apb=false` 使用现有 APB 分频。若 APB 已选 PLL，`keep_apb=true` 返回
  `ECOS_ERR_BUSY`，先显式回参考时钟再申请。动态配置不接受高于 24 MHz 的参考输入。
- 停止 DMA、串口收发、I2C 和 SPI/QSPI，释放 MSHC 与 I2S。Flash、UART0 和辅助域
  必须在参考时钟。切换期间需保证外部设备不发起通信，特别是 UART0：CRU 没有
  CKOUT1 直测通道，驱动临时用空闲 UART0 的分频输出测频（不超过 48 MHz），
  确认切回参考时钟并恢复分频后才切主域。Flash 时钟保持参考源。
- 临界代码在 ISRAM 执行，保存并关闭 `mstatus.MIE`，退出时按原值恢复。重配前先把
  主域切回参考时钟并测频。选择和分频写入后等待至少 20 µs 再读回。`READY` 仅为
  稳定计数，超时 10 ms；额外 `settle_ticks` 以 CLINT 计，0 表示 200 tick，
  最短 20 µs、最长 10 ms。调用可能屏蔽中断数毫秒，不用于实时中断处理。
- `ecos_rcu_pll_get_freq()` 根据配置计算；`cl1_clock_measure()` 读取四个主域的
  新测量窗口，以配置的参考频率换算 Hz，恢复原计数器使能。每个窗口为 1024 个
  参考周期，切换校验允许 ±2 个目标时钟计数。测频只能校验相对频率，不能判断
  晶振绝对误差、模拟锁定质量或时钟毛刺。
- 检查失败时返回错误；已经开始重配时，先验证主域回到参考时钟，再恢复原 PLL
  参数与分频，保持主域在参考时钟。若无法确认主域已脱离 PLL，停止重配并报错。
  `cl1_clock_use_reference()` 不关闭 PLL。CPU 或总线完全停钟时软件无法自救。

将构建示例目录替换成 `tests/pll_smoke`，使用可响应 N/OD 的 PLL 模型或受控的
硬件测试环境。测试从复位配置启动，校验非法参数、I2S 占用、两次动态切换、
中断状态、测频和返回参考时钟。邮箱 `0x01803ff0` 写 `0x5a5ac0de` 表示成功；
失败为 `0xdeadc0de`，向下 4、8、12 字节依次是行号、期望值和实际值。
附加用例在复制的 `ecos-example.yml` 加入以下一项，均不启用
`CONFIG_CL1_2606_SIM_PLL_PASSTHROUGH`，以执行真实的切换代码：

- `defines: [CL1_PLL_FAULT_TEST]`：模型给出 READY，但 CKOUT1 直通参考时钟，
  预期 `ECOS_ERR_IO`，检查原配置和参考时钟。
- `defines: [CL1_PLL_TIMEOUT_TEST]`：仅在 OD=/8 时强制 READY 为 0，预期
  `ECOS_ERR_TIMEOUT`，检查回退。仿真时限至少 15 ms。
- `defines: [CL1_PLL_SD_TEST]`：需要 SD 存储卡模型，检查识别阶段临时修改 OD、
  互斥、转回参考时钟，以及申请无法产生的 100 kHz 后释放和恢复。无卡数据写入。

## 学习片分档测频

`tests/pll_sweep` 是单独的 ISRAM 测试，运行后会自动升到表中最高档，再退回参考时钟。
先确认参考输入为 20 或 24 MHz，使用匹配的镜像。频率计以该输入为基准，无法自行
识别晶振标称值。保持 UART0 静默，从复位配置启动，不初始化外部 SDRAM。

| 参考输入 | CPU、AXI、AHB 各档（MHz） | APB 各档（MHz） |
| --- | --- | --- |
| 20 MHz | 20 → 40 → 80 → 160 → 20 | 20 → 20 → 40 → 80 → 20 |
| 24 MHz | 24 → 48 → 96 → 192 → 24 | 24 → 24 → 48 → 96 → 24 |

按上文构建步骤将 `driver_smoke` 换为 `pll_sweep`。默认 24 MHz；20 MHz 时在
`validate` 前向副本的 `.ecos/project.config` 追加 `CONFIG_CL1_2606_OSC_HZ=20000000`。
使用 `boot_sel=1`，预载 `build/retrosoc_fw.bin` 到 `0x01000000`，从该地址启动。
每档用 CRU 检查四域频率，再写回并核对 1 KiB DSRAM。测试不依赖串口或 SD 卡。

运行结束或怀疑卡住时，先暂停 CPU，保留现场。在已连接目标的 GDB 中执行：

```gdb
source components/soc/cl1-2606/tests/pll_sweep/report.gdb
cl1-pll-report
```

- `0x01803ff0`：`0x13579bdf` 运行中，`0x5a5ac0de` 全部通过，`0xdeadc0de` 失败。
  失败时 `0x01803fec/e8/e4` 依次为源码行号、期望值和实际值。
- `0x01803fe0`：高字节为行号 0–4，低字节为阶段（1 切换、2 测频、3 访存）。
  例如 `0x301` 表示已进入最高档切换。`0x01803fdc` 为额外回退的返回值，
  `0xffffffff` 表示未尝试；`0x01803fd8` 为编译配置的参考频率（Hz）。
- `0x01803f00` 起每行 32 字节，依次是主域目标 Hz、CPU/AXI/AHB/APB 实测 Hz、
  `CLK_STATUS`、`CLK_DIV0` 和访存通过标志。仅本测试使用该固定邮箱。
  通过表示完成一次数字功能测试，不等同于长期稳定性或模拟 PLL 锁定验证。

## RTL 测试条件

`tests/rtl_smoke` 是另一套仿真专用无板卡工程，使用 24 MHz、ISRAM preload 和 DSRAM
结果邮箱。此工程将堆上界限制在 `0x01803fe0`，避免覆盖阶段与结果字。其他 ISRAM 工程仍可使用完整 DSRAM。
默认仅执行 I2C 探测，不写 EEPROM。仅在已确认使用 Verilator 直通时钟和 EEPROM 模型时，
在测试工程副本的 `.ecos/project.config` 中启用 `CONFIG_CL1_2606_SIM_PLL_PASSTHROUGH=y`，
并在 `ecos-example.yml` 中加入 `defines: [CL1_EEPROM_MODEL_WRITE_TEST]`，才会写读仿真 EEPROM 的
`0x0010`、`0x0011`。不要将此镜像用于实板。

```sh
mkdir -p testdir
work=$(mktemp -d testdir/cl1-2606-rtl.XXXXXX)
cp -R components/soc/cl1-2606/tests/rtl_smoke "$work/app"
python3 tools/ecos.py --sdk . validate --project "$work/app"
python3 tools/ecos.py --sdk . build --project "$work/app"
hexdump -v -e '/4 "%08x\n"' "$work/app/build/retrosoc_fw.bin" > "$work/app.mem"
```

使用 CL1 工程的 `run/verilator_cl1_soc_tb_isram.sh` 的 FULL 配置，定义
`CL1_I2C_EEPROM_MODEL_ON_LITE`、`CL1_NO_FLASH_PAD_MODEL`，把编译列表中的
`run/at24c64_stub.sv` 替换为 `run/i2c_eeprom_model/eeprom/at24c64_verilator_model.sv`，
`MEM_FILE` 指向上述 `app.mem`。两个模型不能同时编译。检查 `0x01803ff0`
的结果值：`0x5a5ac0de` 通过，`0xdeadc0de` 失败；`0x01803fec` 是测试源文件行号。
覆盖 `misa`、启动数据搬运、BSS、片内堆、时钟查询、CLINT、四路 Timer 轮询、Timer3 中断、
GPIO 与 PLIC 映射及占用冲突、双 UART 初始化、UART0 发送、UART1 7E2 内部回环、
SSI 默认与显式分频、帧宽、片选参数和 FIFO 边界、
I2C NACK 和可选的 EEPROM 模型写读。
此测试不验证 Flash 取指、动态 PLL 切换、外部 SDRAM 或 SD 卡读写。
