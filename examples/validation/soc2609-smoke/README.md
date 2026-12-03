# SoC2609 SDK smoke

该示例通过公共 Driver/BSP API 验证 `ecos-soc2609`，要求 `console` 和
`soc2609-test` 能力。搭配 Target 的 Verilator 测试平台运行，具体命令见
[Target 说明](../../../components/soc/ecos-soc2609/README.md)。

覆盖启动数据复制、BSS、嵌套栈、PSRAM 字/半字/字节访问、GPIO 越界与 PSRAM
引脚保护、GPIO Pad 电平、UART0 日志、UART1 回环、Timer0/1 延时、CLINT
读取与比较值、PWM0 输出、I2C 无从机 NACK/STOP、QSPI 两个片选及 133-byte
收发、RNG、四种 CRC 的单 word/连续 word 已知结果、ARCHINFO、RCU 和 RTC 闹钟轮询。

测试平台实例化外部 SoC checkout 的实际 `soc_top`、所有 core wrapper、总线和外设。
Flash 使用功能性的 03h 读模型，PSRAM 使用 SoC 自带 ESP_PSRAM64H 模型；UART1
回环接 GPIO1[0]→[1]，SPI 响应装置在 IO1 输出递增字节序列。

应用失败会打印源码行号并写 ARCHINFO.IDH=`0x0fa115`；成功打印 `SDK smoke PASS`
并写 `0x050a55`。测试平台还检查 GPIO/PWM/QSPI 活动，最终输出
`[TB][SDK2609] PASS core=N pll=N`。超时或任一断言失败返回非零。

这些检查不覆盖 I2C 从机 ACK/数据传输、真实 QSPI Flash 擦写、模拟时序、实物板和
RTOS/中断。133-byte SPI 读取校验全部字节，写入侧验证完成及片选活动。
