# ST7735 显示驱动

SDK 4.0 使用 `ecos/device/st7735.h`。完整配置和接口见 [Device API](../../../docs/api/devices.md)。

- `ecos_st7735_init` 使用板卡提供的 QSPI 和 GPIO 资源初始化屏幕。
- `ecos_st7735_fill` 接受起点、宽、高及一对打包的 RGB565 像素。纯色填充时将两个半字设为相同的颜色值。
- `ecos_st7735_draw_bitmap` 取代旧 `fill_img`，按行读取图片。每个 32 位字先发高半字，奇数宽度时每行最后一个低半字留空。
- 分块刷新时使用 `ecos_st7735_set_window` 和 `ecos_st7735_write_pixels`，调用方负责控制窗口剩余像素数。

[示例工程](../../../examples/peripherals/spi_master/st7735/) 展示了板卡资源、屏幕旋转与填充操作。
