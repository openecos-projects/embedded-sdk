# ECOS SoC2609 Target

本适配对应 ECOS_SoC2609 的 `top/soc_top.sv`、`top/core_wrapper.sv`、
`address_space_map.txt` 和 `pad_map.txt`。Target ID 为 `ecos-soc2609`，
配套仿真 Board 为 `ecos-soc2609-sim`（别名 `ecos2609`）。

遵循 SDK 3.0 分层：寄存器与 HAL 在本 Target，资源与控制台在
[`boards/ECOS_SoC2609_Sim`](../../../boards/ECOS_SoC2609_Sim)，应用通过
`ecos/driver/*` 和 `ecos/bsp/*` 使用接口。工程在 SDK 目录之外创建。

## 构建与 Verilator

在 SDK 根目录执行。当前工作区已经准备好 `.venv` 和 SDK 锁定的 xPack
RISC-V GCC 15.2.0-1；新环境可按 [安装指南](../../../docs/install.md) 安装。

```bash
source .venv/bin/activate
python tools/ecos.py --sdk . board describe ecos-soc2609-sim
python tools/ecos.py --sdk . project create hello \
  --board ecos-soc2609-sim --path ../soc2609-apps
python tools/ecos.py --sdk . build --project ../soc2609-apps/hello

python tools/ecos.py --sdk . project create soc2609-smoke \
  --board ecos-soc2609-sim --path ../soc2609-apps
python tools/ecos.py --sdk . validate --project ../soc2609-apps/soc2609-smoke
python tools/ecos.py --sdk . build --project ../soc2609-apps/soc2609-smoke
python components/soc/ecos-soc2609/tests/run_verilator.py \
  --soc-root ../ECOS_SoC2609 \
  --firmware ../soc2609-apps/soc2609-smoke/build/retrosoc_fw.hex \
  --build-dir ../soc2609-apps/verilator \
  --verilator /nfs/home/hanzhangliu/miniconda3/bin/verilator
```

已经创建的工程直接执行 `build`，无需再次 `project create`。修改 SDK 示例后，
已有工程中的 `main.c` 不会自动同步；重新创建工程或显式同步应用源码和清单。
当前工作区已有工程位于 `../ecos2609-sdk-projects/{hello2609,soc2609-smoke}`。

仿真需要 Verilator（验证版本 5.034）、宿主 C++ 编译器、make 和 Python。
只读取外部 SoC RTL，编译产物全部写到 `--build-dir`；不依赖 VCS。
`--core 0..9` 选择 RTL 的 `core_sel`，默认 0；`--pll` 使用 100 MHz 核时钟
启动配置。RTL/测试平台未变化时可加 `--no-build` 复用仿真器。
编译日志为 `build.log`，运行日志为 `run-coreN-pllN.log`。
脚本仅在固件成功标记和测试平台检查均通过时返回成功。

此测试平台针对 `soc2609-smoke` 的结果寄存器协议，普通 `hello` 不会写结束标记，
应由自己的测试平台加载运行。详细覆盖项见
[smoke 示例说明](../../../examples/validation/soc2609-smoke/README.md)。

## 启动与内存

| 用途 | 地址/大小 | 说明 |
| --- | --- | --- |
| XIP Flash | `0x30000000` / 16 MiB | 复位入口、代码、只读数据、`.data` 装载镜像 |
| PSRAM | `0x80000000` / 8 MiB | 首颗芯片，`.data`、`.bss`、16 KiB 栈、剩余堆空间 |
| CLINT | `0x02010000` | 可读 mtime、可写 mtimecmp/MSIP；无 CPU 中断递送 |

编译参数为 `-march=rv32e -mabi=ilp32e`，禁用 relaxation 和 small-data，
不依赖 M/C 扩展、CSR、`fence.i` 或中断入口。链接使用 SDK 锁定工具链的匹配 multilib。
启动时保持 GPIO0[8:0] 为 PSRAM FUNC0，从 Flash 复制 `.data`，清零 `.bss`，
建立 `gp/sp` 后调用 `main`；`main` 返回后自旋。

PSRAM 总线译码窗口大于实际存储；当前 wrapper 仅传低 24 位地址，存在别名。
因此不能将整个窗口声明为可分配 RAM。本配置只使用第一颗 8 MiB PSRAM，
没有声明 SRAM、SDRAM 或 ChipLink 内存。

`.bin` 的偏移 0 对应 Flash 的 `0x30000000`；`.hex` 从 `.bin` 转换为偏移 0
开始的 byte hex，可直接用于测试平台的 `$readmemh`。`.elf` 保留实际 VMA/LMA。
还生成 `.map`、`.size`、反汇编 `.txt`、`compile_commands.json` 和 `artifacts.json`。

## 时钟与引脚

高频 APB 在 bypass 下为 25 MHz，PLL 启用后固定为 100 MHz。
UART1、Timer 的 HAL 通过 RCU.STAT.CLKLOCK 选择这两种频率；定制 RTL 可用
`CONFIG_SOC2609_APB_CLOCK_MHZ` 覆盖。CLINT mtime 使用此 APB 时钟，并非 RTC 时钟。

UART0 使用低频域：bypass 时 25 MHz，PLL 时为 **CPU 核频 / 4**。
默认 `CONFIG_SOC2609_UART0_CLOCK_HZ=25000000` 对应 bypass 或 PLL 核频 100 MHz。
更换 PLL 核频必须修改此配置，例如 200 MHz 核频应配置 50000000。
115200 波特率在 25 MHz 下取四舍五入除数 14，实际约 111607 baud。
仿真平台按此默认值解码 UART0。

| 功能 | Pad（FUNC0） | 实例/限制 |
| --- | --- | --- |
| PSRAM | GPIO0[0:3] CS、[4:7] IO、[8] SCK | 启动后保留，禁止通过 GPIO HAL 切为普通 GPIO |
| QSPI | GPIO0[9:12] IO、[13:14] CS、[15] SCK | 1 个控制器，2 个 CS，32-word FIFO |
| UART1 | GPIO1[0] TX、[1] RX | 8N1、轮询；UART0 使用独立旧串口 Pad |
| I2C | GPIO1[2] SCL、[3] SDA | 1 个控制器，7-bit 地址、16-bit 分频器 |
| PWM0 | GPIO1[10:13] CH0..3 | 1 个控制器，16-bit 周期/比较寄存器 |
| Timer | GPIO1[14:15] 捕获输入 | 2 个控制器；本 HAL 提供轮询延时 |

GPIO 仅暴露两组各 16 个 Pad；GPIO2、pin >= 16 和 FUNC1 不可用。
GPIO1[4:9] 对应 PS2/I2S，本适配尚未提供这两类 SDK HAL。

## HAL 约定与边界

- Timer 的一个 `period_ticks` 为 1 微秒；硬件 CNT 是捕获值，
  `get_count` 返回 `ECOS_ERR_UNSUPPORTED`。轮询溢出标志会清除状态。
- CLINT mtime 只读，`set_mtime` 返回 unsupported；mtimecmp 不产生可用 CPU 中断。
- QSPI 命令/地址接口使用 CS0，单次最多 8191 字节，事务内保持 CS。
  FIFO 通过 6-bit 元素计数轮询；固定长度 `_cs` 接口支持 CS0/CS1。
  当前 API 使用单线 SPI 模式；外部 Flash 擦写协议由设备驱动负责。
- I2C 完成轮询使用 sticky IF 标志，IRQ 输出保持禁用；不会错过已完成的短事务。
  `clock_divider` 是 PSCR+1，SCL 频率还包含硬件的 5 倍分频。
- CRC 输入为一个 32-bit word，按高字节优先、无位反转处理；mode 0/1/2/3
  分别为 CRC8/0x07、CRC16/0x1021、CRC16/0x8005、CRC32/0x04c11db7。
  每次 feed 轮询完成，软件承接前一次 CRC 状态；read 按位宽屏蔽高位。
- RNG 是带种子的 LFSR；初始化先使能再写 seed。它不是密码学随机源。
- RTC 是自由运行计数器。写 PSCR/CNT/ALRM 时进入配置模式并等待跨时钟写就绪；
  计数使能在 CTRL bit4，闹钟使能在 bit2，闹钟标志在 ISTA bit1。
  prescaler 范围 1..1048576；输入时钟来自音频晶振经 RCU.RDIV 分频。
- RCU 基础控制与状态可访问，PLL 选择由启动 Pad 决定，动态 PLL 接口返回 unsupported。
- 当前不声明 `interrupt`、`timer-interrupt`、RTOS 或看门狗复位能力。
  CLINT/PLIC 的输出和 watchdog reset 在该版 top 中未连到相应接收端。

物理板卡烧录、外部设备协议、电气时序和所有核/频率组合仍需分别验证。
本 Board 不声明下载器，也不虚构 LED、按键或屏幕接线。

## 验证记录

2026-12-03，Linux x86_64、xPack GCC 15.2.0-1、Verilator 5.034：

- SDK CLI 单元测试：168 项，成功（1 项按环境跳过）。
- SDK 官方 `ci_host_smoke.py --skip-install --skip-tests --board ecos-soc2609-sim`：
  21 个兼容示例全部构建成功，并校验产物 ISA/ABI/Board 信息。
- `soc2609-smoke` RTL 仿真：core 0 (`ysyx_24070003`) bypass 25 MHz、
  core 0 PLL 100 MHz、core 6 (`ysyx_26030082`) bypass 25 MHz，均得到
  `[TB][SDK2609] PASS`。其余核与时钟组合尚未运行。
- ELF 检查：ELF32、RVE/soft-float、`rv32e2p0`、入口 `0x30000000`，
  `.data` 的 VMA 位于 PSRAM，LMA 位于 Flash，HEX 从 `@00000000` 开始。

宿主单元测试可用 `python -m unittest discover -s tools/ecos_cli/tests` 复现。
构建 CI 已加入此 Board；RTL 仿真需要本地外部 SoC 源码，未加入托管 CI。
