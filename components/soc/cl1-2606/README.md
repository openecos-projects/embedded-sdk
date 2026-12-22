# CL1-2606 SoC

单核 CL1 / CX55 ASIC，`rv32imc_zicsr_zifencei`、`ilp32`。综合所用
`Cl1Top_FullSoc_Syn_fence.sv` 的 `misa` 为 `0x40001104`，不声明 A 扩展，
应用和预编译库都不能依赖 AMO 或 LR/SC。此 Target 提供 SoC 启动和 HAL，
不提供板级 BSP、`console`、LED、外部存储容量或烧录器。`hello` 示例依赖板级
`console`；无板卡时可以直接使用 `driver-uart`，见下方测试工程。

## 构建和启动

在已安装 SDK CLI 依赖和工具链的 `embedded-sdk` 根目录执行：

```sh
python3 tools/ecos.py --sdk . target describe cl1-2606
work=$(mktemp -d)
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
启动不切 PLL，不访问外部 SDRAM。`hal_sdram_init()` 是显式调用的 x16
参考初始化序列，刷新值 `0x320`、模式地址及控制字须与实际器件和时钟匹配。

## 无板卡启动验收

`tests/driver_smoke` 只使用公共 Driver，不依赖板级资源、外部 EEPROM、SDRAM
或堆。复位后从参考时钟启动，测试 `.data`、`.bss`、从 `.isram.text` 执行、
CPU 时钟查询、CLINT、Timer0 经 PLIC 回调和 UART0 发送。参考时钟频率是软件
配置值，测试不能代替对实际频率的测量。

1. 默认生成 `build/cl1_driver_smoke.bin`，从启动 Flash 偏移 0 加载；也可在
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
  `hal_rcu_pll_apply()` 仅允许所有域都在参考时钟时配置 CX55 PLL。`SELECT` 固定
  X1，N 仅 6 位，主时钟分频须为非零偶数。`PLL_STATUS.ready` 来自稳定计数器，
  不代表测得模拟锁定。操作不切换 Flash 和其他外设的时钟源。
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

## RTL 测试条件

`tests/rtl_smoke` 是另一套仿真专用无板卡工程，使用 24 MHz、ISRAM preload 和 DSRAM
结果邮箱。它会写仿真 EEPROM 的 `0x0010`、`0x0011`，不作为实板启动示例。

```sh
work=$(mktemp -d)
cp -R components/soc/cl1-2606/tests/rtl_smoke "$work/app"
python3 tools/ecos.py --sdk . validate --project "$work/app"
python3 tools/ecos.py --sdk . build --project "$work/app"
hexdump -v -e '/4 "%08x\n"' "$work/app/build/cl1_smoke.bin" > "$work/app.mem"
```

使用 CL1 工程的 `run/verilator_cl1_soc_tb_isram.sh` 的 FULL 配置，定义
`CL1_I2C_EEPROM_MODEL_ON_LITE`、`CL1_NO_FLASH_PAD_MODEL`，把编译列表中的
`run/at24c64_stub.sv` 替换为 `run/i2c_eeprom_model/eeprom/at24c64_verilator_model.sv`，
`MEM_FILE` 指向上述 `app.mem`。两个模型不能同时编译。检查 `0x01803ff0`
的结果值：`0x5a5ac0de` 通过，`0xdeadc0de` 失败；`0x01803fec` 是测试源文件行号。
覆盖 `misa`、启动数据搬运、BSS、片内堆、时钟查询、CLINT、四路 Timer 轮询、Timer3 中断、
GPIO 与 PLIC 映射及占用冲突、双 UART 初始化、UART0 发送、UART1 7E2 内部回环、
SSI 默认与显式分频、帧宽、片选参数和 FIFO 边界、
I2C NACK 和 EEPROM 写读。
此测试不验证 Flash 取指、动态 PLL 切换、外部 SDRAM 或 SD 卡读写。
