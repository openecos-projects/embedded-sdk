# CL1-2606 数据传输与 IP 验收

在应用的 `ecos-example.yml` 中按需选择组件。`cl1-2606-i2s` 和
`cl1-2606-mshc` 只为本 SoC 定义，其余使用 SDK 公共 Driver。

| 组件 | 头文件 | 基址 / PLIC | 使用方式 |
| --- | --- | --- | --- |
| `driver-dma` | `ecos/driver/dma.h` | `0x11000000` / 19 | 4 个通道，轮询或回调 |
| `driver-spi`、`driver-qspi` | `ecos/driver/spi.h`、`ecos/driver/qspi.h` | `0x10040000` / 16 | 共用一个 DW SSI，互斥使用 |
| `cl1-2606-i2s` | `ecos/cl1_2606/i2s.h` | `0x10050000` / 15 | 主机，单对 16 位立体声，PIO 或 DMA 请求 |
| `cl1-2606-mshc` | `ecos/cl1_2606/mshc.h` | `0x10090000` / 18 | SD 存储卡 PIO/SDMA，纯 SDIO 功能卡 PIO |

调用方串行使用同一控制器，并串行修改共享 CRU 寄存器。表中列的是硬件中断源，
SSI、I2S、MSHC 的传输函数使用轮询。无板级引脚分配、外部器件复位或文件系统。

## 等待与故障恢复

DMA 停止、I²S 逐帧收发、SD/SDIO 命令、复位和卡就绪等待同时检查 CLINT 计数进度。`cl1_wait.h` 按相邻 `mtime` 低字的无符号差扣减剩余节拍，允许自然回绕。连续 4096 次无变化或差值大于 `INT32_MAX` 时结束等待。SD 识别前的最短延时失败时不会下发 CMD0。该机制要求寄存器读取本身能返回。

DMA 停止超时后仍保留通道，继续保留缓冲区，待硬件恢复后重试停止或反初始化。I²S 短传输只计完整帧。SD 写入超时后先取状态记录，确认复位完成并重新识别卡，核实介质内容后再决定是否继续，驱动不会自动重发。

## DMA

- `ecos_dma_init` 的 `count` 为 1–31 个 **32 位字**，两端均须设
  `ECOS_DMA_WIDTH_WORD`。控制器固定宽度，块长只有 5 位。不支持循环模式或半程中断。
  更长的数据应在上一块完成后重新配置地址及长度。内存复制时 `peripheral_address`
  是源地址，`memory_address` 是目的地址；递增复制时两端的 increment 都设为 1。
- 内存端只接受 4 字节对齐、完整落在单个物理 ISRAM/DSRAM 中的缓冲区。启动 Flash
  不可达。DMA 传输期间不要让 CPU 或其他通道修改同一缓存行，建议缓冲区独占 16 字节
  整数倍的空间。驱动使用本版 CL1 的 `fence.i` 和 `fence` 语义维护缓存。
- 轮询 `ecos_dma_get_flags` 时检查 COMPLETE 和 ERROR；不要只看剩余量。
  回调须在 start 前注册并使能全局中断，所有通道共享一个 PLIC 优先级（1–7）。
  中断路径锁存标志，应用通过 `ecos_dma_clear_flags` 清除。清标志不重置已完成的进度。
  `get_count` 在初始化或 `set_count` 后返回配置量，完成后返回 0；未确认完成的停止
  或错误不推测实际写入量，返回 `ECOS_ERR_INVALID_STATE`。再次 start 是新传输，不是续传。
  释放通道用 deinit。
- 外设端必须固定地址，驱动根据 FIFO 地址及方向选择高有效握手。默认 TX/RX 请求号：
  UART0 0/1，UART1 2/3，I2C 4/5，I2S 6/7，SSI 8/9。未使用 `SSI_QSPI_DMA_REMAP`。
  应用还要配置对应 IP 的 DMA 请求使能、阈值和传输格式。不能把 DMA 完成当成串行总线空闲。
  当前集成的外设请求由 PCLK 域产生，而跨时钟桥源端使用外设功能时钟；等频回环不能
  证明异频下不会丢请求。MSHC 的 SDMA 是独立主口，不占这 4 个通道。

## I2S

`cl1_i2s_init(CL1_I2S_TX | CL1_I2S_RX, 48000, &actual)` 使用 32 个 BCLK 周期一帧，
参数是采样率上限，`actual` 返回整数 Hz，可能低于目标值。PLL 的偶数分频超出
2–254 时返回不支持。外部 Codec 若需要精确采样率，应先核对返回值与实测 BCLK。
先 `cl1_i2s_write` 预装左右声道帧，再 `cl1_i2s_start`，接收用 `cl1_i2s_read`。
读写返回实际完成帧数或负错误码，须处理短传输；短传输不区分超时和 FIFO 异常。
结束时 stop、deinit。检查 `cl1_i2s_deinit()` 返回值，时钟恢复失败后重复 deinit 重试。

使用 DMA 时，先用 `cl1_i2s_set_dma` 选方向，按 `CL1_I2S_DMA_TX_ADDRESS` /
`CL1_I2S_DMA_RX_ADDRESS` 配置通用 DMA，再启动。该方向的 PIO 返回 BUSY。
I2S 的 PIO 帧结构不是 DMA FIFO 的打包格式。实测前需确认 DMA 通道字序及左右声道对应关系。

## SD 存储卡和 SDIO 功能卡

```c
#include "ecos/cl1_2606/mshc.h"

static uint8_t sector[512] __attribute__((aligned(16)));

ecos_err_t read_first_sector(void)
{
    ecos_err_t rc = cl1_sd_init(20000000, 1);
    if (!rc) rc = cl1_sd_read(0, sector, 1, CL1_SD_SDMA);
    /* 失败时在重新初始化前读取 cl1_sd_status()。 */
    ecos_err_t recovery = cl1_sd_deinit();
    return recovery != ECOS_OK ? recovery : rc;
}
```

- `cl1_sd_init` 需要能响应 CMD8 的 SD 存储卡。按 OCR 区分字节/扇区地址，逻辑块
  固定 512 字节。`cl1_sd_set_width(1/4)` 同步切换卡和主机。读写使用 CMD17/18、
  CMD24/25，多块时自动 CMD12。SDMA 缓冲区必须 16 字节对齐且完全位于单个片内 RAM；
  PIO 不要求对齐。调用者负责核对卡容量、有效 LBA 和缓冲区长度。低速 SDMA 应拆分块数，
  单次等待数据完成的上限为 1 秒。没有热插拔检测，卡检测在集成中固定有效。
- [T2-Pico](../../../boards/StarrySkyT2Pico/README.md) 的板级配置限制数据写入为 1 bit。
  CMD24/25 和 CMD53 写入前自动切换，下次读数据时恢复所选宽度。SD 存储卡写入后
  额外检查 DAT0 和 CMD13。识别时默认使用 80 MHz / 240，约 333.3 kHz。
  关闭启动外部堆以允许临时调整 PLL。无板卡仿真仍使用显式选择的读写宽度。
- 纯 I/O 卡用 `cl1_sdio_init`（CMD5），再 `cl1_sdio_enable(fn, true)` 使能功能并等待
  IOReady。`cl1_sdio_readb/writeb` 使用 CMD52；`cl1_sdio_read/write` 使用 CMD53 字节模式，
  一次 1–512 字节，`increment=false` 固定 FIFO 地址，`true` 递增。实际长度须符合设备
  允许的传输大小。使用 17 位地址，功能 0 用于 CCCR/FBR。当前不支持组合卡、CMD53 块模式、
  卡中断或 UHS。位宽只能通过 `cl1_sd_set_width()` 修改。对功能 0 的 CCCR `0x07`，
  CMD52 只允许保留实际位宽的写入；CMD53 固定地址或递增范围覆盖此寄存器的写入
  返回 `ECOS_ERR_INVALID_ARGUMENT`，不会发送命令或触发位宽切换。
- 卡脚时钟来自 CRU，MSHC 的频率选择输出未连到卡脚。识别阶段不超过 400 kHz。
  参考时钟 20/24 MHz、复位 N=32 时，若 PLL 未被使用，初始化可将其 OD 改为 /8，
  分别得到 80/96 MHz 再除以 200/240。借用前检查外设空闲，用 UART0 分频输出
  核对 PLL 频率，期间保持 UART0 收发静默。转回参考时钟、释放卡或初始化失败时
  恢复借用前的 OD。若有其他域占用 PLL，不强制重配。借用期间 I2S 初始化返回 BUSY。
  SD 和 I2S 均由 RCU 管理时钟，即使使用参考源，持有期间也会阻止主时钟切换。
  申请其他速率前注意实际分频范围，失败后可能需要重新初始化。
  `cl1_sd_set_clock` 接受 100 kHz–25 MHz 的上限，实际值看 `cl1_sd_status().clock_hz`。
  例如 24 MHz 输入、96 MHz PLL 时，指定 20 MHz 会得到 16 MHz，不能视为 20 MHz 实测。
- `cl1_sd_status()` 返回最近命令、参数、响应、OCR、RCA（已左移 16 位）、位宽、
  时钟和错误现场。命令/数据失败时保存 `present/normal/error`，复位命令和数据线，
  `ready=false`，重新识别后才能继续。`operation_error` 保留原始操作错误；若恢复也失败，
  优先返回 `recovery_error`。复位超时保留时钟并置 `reset_pending`，不得复用 SDMA 缓冲区。
  重试 `cl1_sd_deinit()` 确认复位及辅助时钟归还成功；无法恢复时走板级复位流程。
  不要自动重放失败写入。`error` 的 `0x10` 表示
  数据超时，`0x20` 表示数据 CRC；卡 DAT0 返回的 `101` 是线上 CRC 状态，和寄存器编码不同。

## 构建与验收

在 SDK 根目录，使用已安装工具链的 CLI：

```sh
mkdir -p testdir
work=$(mktemp -d testdir/cl1-2606-ip.XXXXXX)
cp -R components/soc/cl1-2606/tests/ip_smoke "$work/app"
# 仅当参考时钟为 20 MHz 时，在 .ecos/project.config 追加 CONFIG_CL1_2606_OSC_HZ=20000000
python3 tools/ecos.py --sdk . validate --project "$work/app"
python3 tools/ecos.py --sdk . build --project "$work/app"
```

默认 24 MHz、ISRAM 启动，`build/retrosoc_fw.bin` 加载至 `0x01000000`。测试先做
I2S 预装和启停，再做四通道 DMA 数据、越界保护和中断回调检查，最后只读 SD 存储卡
第 0 扇区，用 1-bit PIO 与 4-bit SDMA 比较 512 字节。需要已接好并支持 4-bit 的卡。
示例占用固定 DSRAM 邮箱；从调试器读取以下地址，行号对应 `tests/ip_smoke/main.c`：

| 地址 | 内容 |
| --- | --- |
| `0x01803ff0` | `0x13579bdf` 运行中，`0x5a5ac0de` 通过，`0xdeadc0de` 失败 |
| `0x01803fec` | 检查行号 |
| `0x01803fe0`、`0x01803fdc` | 失败时 MSHC PRESENT、`NORMAL << 16 \| ERROR` |
| `0x01803fd8`、`0x01803fd4` | 失败时最近响应和命令号 |

### 仿真配置

在上述副本构建前，为 `my_pll_wrap.v` 的 Verilator 直通分支追加
`CONFIG_CL1_2606_SIM_PLL_PASSTHROUGH=y` 到 `.ecos/project.config`。此选项禁止用于
ASIC。按需在 `ecos-example.yml` 增加一行，例如：

```yaml
defines: [CL1_SPI_LOOPBACK, CL1_I2S_LOOPBACK, CL1_SD_MODEL_WRITE_TEST]
```

- `CL1_SPI_LOOPBACK`：SSI 内部移位回环，SPI 模式 0–3、SPI/QSPI 占用冲突和
  8 字节 TX/RX 双通道 DMA 回环。`CL1_I2S_LOOPBACK`：在测试台连接 I2S SDO 到 SDI，
  比对四帧左右声道。`CL1_SKIP_SD`：不接卡时跳过存储卡测试。
- `CL1_SD_MODEL_WRITE_TEST` **覆盖模型扇区 64、65**，只给仿真使用。依次验证 1-bit
  PIO 单块、1-bit SDMA 双块、4-bit SDMA 单块、4-bit PIO 双块，逐字比较读回数据。
- `CL1_SDIO_MODEL_TEST`：替换存储卡测试。需要单功能 SDIO 测试模型，功能 1 实现
  `0x12345` 暂存字节、`0x200` 开始的 512 字节窗口，禁用功能后访问返回 R5 越界。
  普通 SD 存储卡模型没有这些命令。两种写测试均有仿真配置编译保护。

CL1 RTL 使用 FULL、ISRAM preload 和 `+nic450_result_probe +nic450_result_progress`。
移除 `SDIO_FAST_SIM_STUBS`，启用 `SDIO_CARD_MODEL`，加载 `sim_mode/Zicpu_sdio` 的
`mdl_sdcmd.v`、`mdl_sdrx.v`、`mdl_sdtx.v`、`mdl_sdio.v` 及 `run/sdio_model_default_nettype_wire.v`。
使用 `CL1_NO_FLASH_PAD_MODEL` 和 README 中的 EEPROM 模型，关闭无关的 I2C probe。
用 `hexdump -v -e '/4 "%08x\n"'` 将 BIN 转换为 MEM_FILE。组合测试建议留出至少
20 ms 仿真时间。RTL 结果只说明本次数字模型路径通过，不覆盖 ASIC 引脚建立/保持时间、
真实 PLL 锁定、外部 SDRAM 时序或实际 SD 卡的写 CRC 问题。
