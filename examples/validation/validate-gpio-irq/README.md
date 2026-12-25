# GPIO 双边沿 IRQ

`IRQ-GPIO` 仅使用 T1-Pico GPIOA7（空闲高）或 CH32V103C8T6 PA0（空闲低）。T2-Pico 的 GPIOB6 请用 [GPIO 轮询](../validate-gpio/README.md)。按[工位准备](../../../components/validation/README.md)核对电压、共地、隔离及引脚冲突。不要用机械按键代替无抖动脉冲源。

```bash
ecos test build validate-gpio-irq --board starrysky-t1-pico --backend serial
ecos test run --project validate-gpio-irq --backend serial --port "$PORT" --timeout 20
```

先保持空闲，采集开始后复位。通过探头确认 TX 的 `ready: 10 pulses` 行后，输入 10 个完整脉冲，例如 100 Hz、50% 占空比的单次脉冲串，再保持空闲。保留外部计数和波形。程序检查初始电平、双边沿计数和结束电平，关闭并移除处理器。

主机校验 `ECOS_OBS edges-20` 与 `gpio_edges PASS`。达到 20 后最多再观察一百万次循环，窗口内多余边沿导致失败。窗口外事件、单边沿触发、共享中断和最大频率需另测。结束或超时后先停激励，再恢复接线。
