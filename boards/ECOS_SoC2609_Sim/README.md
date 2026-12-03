# ECOS SoC2609 仿真 Board

Board ID：`ecos-soc2609-sim`；别名：`ecos2609`；Target：`ecos-soc2609`。
仅提供 `xip` profile，控制台使用 UART0，默认 115200 / 8N1。

本 BSP 描述 RTL 仿真资源：I2C0、QSPI0（CS0 默认）、PWM0 CH0（GPIO1[10]）。
没有声明 LED、按键、屏幕和 flash provider。仿真用 UART1 TX→RX 回环与 SPI
响应装置属于测试平台，不代表真实开发板的外部连接。

完整构建、Verilator 命令、内存与时钟要求见
[Target 说明](../../components/soc/ecos-soc2609/README.md)。

后续实物板复用该 Target，按原理图另建 Board：填写 Flash/PSRAM 实际容量、
UART0 时钟配置、外设连接与下载器配置，并执行硬件验证。
