# GPIO 输入周期和输出控制

本例按 Board 的 `gpio-demo` 选择引脚。先完成[工位准备](../../../components/validation/README.md)。输出仅接高阻探头，不要短接输入与输出。输入须有稳定偏置，外部激励不得和板载器件争用。

| Board | 输入 → 输出 | 输入空闲 / 输出初始 |
| --- | --- | --- |
| T1-Pico | GPIOA7 → GPIOD4 | 高 / 高 |
| T2-Pico | GPIOB6 → GPIOB7 | 高 / 高 |
| L4C1、L4C2、L4C3 | GPIO1[7] → GPIO1[5] | 高 / 高 |
| CH32V103C8T6 | PA0 → PA1 | 低 / 低 |

```bash
ecos test build validate-gpio --board t2-pico --backend serial
ecos test run --project validate-gpio --backend serial --port "$PORT" --timeout 20
```

采集后复位，先保持空闲，再施加相反电平，最后恢复空闲。T2-Pico 可按下再释放 USER。每阶段须连续读到 32 个预期样本，输出依次写入初始、相反、初始电平。清理时重写初始电平。采样次数不代表固定消抖时长。

主机须收到 `idle`、`active`、`restored` 三条观测和 `gpio_cycle PASS`。另用探头验证输出波形，单凭写接口返回无法签收输出电气行为。
