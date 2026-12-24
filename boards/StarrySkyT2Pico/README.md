# StarrySky T2-Pico

板卡 ID 为 `starrysky-t2-pico`，别名为 `t2-pico`，使用 [CL1-2606](../../components/soc/cl1-2606/README.md)
和 `bsp-starrysky-t2-pico`。默认直接使用板上 20 MHz 参考时钟，启动时不切换 PLL。
CLINT 和 Timer 的计数时钟为 5 MHz。

## 首次运行

在工作目录创建工程。使用 SDK 源码树开发时，请在 `testdir/` 下创建副本。

```sh
ecos board describe t2-pico
ecos project create hello --board t2-pico
cd hello
ecos validate
ecos build
```

1. 选择 Flash 启动（`boot_sel=0`），用 USB 数据线连接板载下载器。
2. 确认挂载的可写卷为目标板的 `YSYX-HFPLNK`。运行 `ecos flash`，或将
   `build/` 下单个应用的原始 `.bin` 复制到卷根目录一次。不要复制 ELF 或压缩包。
   多块板卡同时连接时，用 `ecos flash --device <挂载目录>` 指定目标。
3. 等待写入结束，检查本次 `STATE.TXT` 是否为 `write successful !!!`。
   主机复制完成后下载器还要校验并写入 Flash。若出现 `write fail !!!`，请检查卷剩余空间和镜像。
4. 用 `ecos monitor` 打开 UART0（115200、8N1），再复位板卡，核对当前固件的启动日志。
   可用 `--port` 指定实际串口。状态文件可能保留上次结果。

连续烧录遇到 I/O 错误时，停止写入并检查 `STATE.TXT`、`findmnt` 和 `lsblk`。
确认烧录器已完成提交、块设备可写后，可正常卸载并重新挂载下载盘，刷新主机缓存。
块设备处于只读状态时不要强制写入。

## 存储与时钟

| 存储区 | 基址 | 容量 | 用途 |
| --- | --- | --- | --- |
| 启动 Flash | `0x20000000` | 16 MiB | `flash_xip`，代码和只读数据 |
| ISRAM | `0x01000000` | 64 KiB | 片内代码、栈 |
| DSRAM | `0x01800000` | 64 KiB | 数据、BSS、片内堆 |
| SDRAM | `0x80000000` | 32 MiB | 可选外部堆 |

`CONFIG_BOARD_SDRAM_HEAP` 默认关闭。在工程 `.ecos/project.config` 中加入
`CONFIG_BOARD_SDRAM_HEAP=y` 并重新构建，即可在启动时初始化 U2（MT48LC16M16A2，x16）。
仅初始化成功时注册外部堆。用 `ecos_heap_alloc(ECOS_HEAP_ZONE_EXTERNAL, size)`
申请空间并检查返回值。单独调用 `ecos_sdram_init()` 只初始化控制器，不注册堆。

`sdram-init` 示例已启用该选项。板卡配置保持物理 Flash 启动，ISRAM 预装和 PLL 直通仿真
请使用无板卡 Target 工程。`rcu-pll` 示例需要关闭外部堆，控制器启用后不允许切换时钟。

## 板载资源与排针

| 资源 | 信号 | 位置 |
| --- | --- | --- |
| 控制台 | UART0 | 板载 USB 串口 |
| LED3 | GPIOB7，低电平亮 | U5-7 |
| USER / SW1 | GPIOB6，按下为低 | U5-8 |
| microSD 插卡检测 | GPIOB5，低电平有效 | U5-9 |
| UART1 | TX2、RX2 | U3-11、U3-14 |
| I²C0 | SCL、SDA | U3-20、U3-17 |
| QSPI0 | SCLK、IO0、IO1、IO2、IO3 | U3-12、U3-7、U3-8、U3-5、U3-6 |
| QSPI0 | CS0、CS1 | U3-9、U3-10 |
| I²S | SDI0、SDO0、WS、BCLK | U5-3 至 U5-6 |

`gpio-basic` 直接读取 USER 并驱动 LED3，无需短接。GPIO 中断只支持 A 组，
USER 请用 `button-state` 轮询。`gpio-interrupt` 的双边沿配置不适用于本板。
外部 QSPI0 与启动 Flash 分离。`flash-sfud` 和 `flash-fatfs` 需要外接适配的测试 Flash，
运行前断开占用同一片选的显示屏，备份测试 Flash 中的数据。

## 外接 ST7735

按 `cl1_t3/lhtest/qspi` 的 128 × 128 模组参数配置，QSPI0 分频 20，默认 SCLK 为 1 MHz。
板级配置选择 `CONFIG_ST7735_INIT_MINIMAL`，使用 20 ms 硬件复位和 13 条初始化命令。
旋转为 0，列偏移 2，行偏移 3。断电后按下表接线。

| 模组 | 板卡 |
| --- | --- |
| 3.3 V、GND | U3-1、U3-19 |
| SCL / SCK、SDA / MOSI | U3-12、U3-7 |
| CS、DC、RST | U3-9、U5-22（GPIOA0）、U5-21（GPIOA1） |
| BL | 按模组供电和限流要求连接，无专用背光 GPIO |

先运行 `spi-master-st7735` 检查红、绿、蓝循环及边缘偏移，再运行 `display-donut`。
不同面板可能需要调整 `ecos-board.yml` 中的偏移和旋转。

## microSD 与 SDIO

工程添加 `cl1-2606-mshc` 组件，使用 [MSHC 接口](../../components/soc/cl1-2606/IP.md)。
按 `cl1_t3/lhtest/sdio` 的实测结果，**写数据只使用 1 bit**。4 bit 写入在 PIO
和 SDMA 下均出现过 CRC 错误，降低时钟也无法消除。

- 保持外部堆关闭，初始化时让 UART0 空闲。识别阶段暂借 PLL，标称 SDCLK 为
  80 MHz / 240，约 333.3 kHz。使用 `cl1_sd_init(20000000u, 1)` 可在识别后切回 20 MHz。
- 支持 4 bit 的卡可用 `cl1_sd_set_width(4)` 选择 4 bit 读取。驱动在 CMD24、CMD25
  和 SDIO CMD53 数据写入前同步切换卡和主机到 1 bit。SD 存储卡写完等待 DAT0
  释放及 CMD13 就绪，下次读取前恢复所选读宽。CMD52 仅走命令线。
- `cl1_sd_status().width` 表示当前实际位宽。插卡检测 GPIOB5 与控制器检测输入独立。
  写入前核对卡容量和允许覆盖的扇区范围，失败后不要自动重放写命令。
