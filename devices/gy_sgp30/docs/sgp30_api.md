# SGP30 空气质量传感器

SDK 4.0 使用 `ecos/device/sgp30.h`，完整接口见 [Device API](../../../docs/api/devices.md)。

先初始化 I2C 总线，再调用 `ecos_sgp30_init` 探测地址并启动 IAQ。每秒调用一次
`ecos_sgp30_measure_air_quality`，前 15 秒读数为默认值。使用 `ecos_sgp30_get_baseline`
和 `ecos_sgp30_set_baseline` 保存与恢复基线。

`ecos_sgp30_read_feature_set` 读取特征集。`ecos_sgp30_set_humidity` 接收绝对湿度，
单位为 g/m³，按 8.8 定点编码。传入 `0x0F80` 表示 15.5 g/m³，零表示关闭补偿。

下面的诊断函数会阻塞约 220 ms。请在周期测量之外调用。

```c
#include "ecos/device/sgp30.h"

ecos_err_t check_sensor(ecos_sgp30_t *sensor)
{
    uint16_t result;
    ecos_err_t status = ecos_sgp30_measure_test(sensor, &result);
    if (status != ECOS_OK)
        return status;
    return result == 0xD400u ? ECOS_OK : ECOS_ERR_IO;
}
```

[示例工程](../../../examples/peripherals/i2c/sgp30/) 展示了初始化、序列号读取和周期采样。
