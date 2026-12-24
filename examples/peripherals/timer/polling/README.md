# Timer 轮询基础测试

## StarrySky T2-Pico

用 `ecos project create timer-polling --board t2-pico` 创建工程。
默认计数时钟为 5 MHz，连续轮询 5 次 10 ms 到期事件，每次翻转 GPIOB7。
通过 UART0 查看 `period elapsed` 计数和 `timer polling completed`。
间隔很短，可用逻辑分析仪观察 U5-7。

## CH32V103

该示例使用 CH32V103 的 TIM2 验证基础定时器轮询链路：

- 初始化 TIM2；
- 使用 HSI 8 MHz、1 MHz timer tick；
- 启动/停止定时器；
- 轮询 update flag；
- 连续观察 5 次 10 ms 周期；
- 每次到期翻转 Board `gpio-demo` 的输出引脚，并通过串口输出结果。

```bash
ecos project create timer-polling \
  --board ch32v103c8t6 \
  --name timer-polling-ch32
cd timer-polling-ch32
ecos build
ecos flash
ecos monitor --port <串口设备> --expect "timer polling completed"
```

预期日志包含：

```text
[I][timer-polling] TIM2 polling ready: 10 ms period, HSI 8 MHz
[I][timer-polling] period elapsed: 1, output=HIGH
...
[I][timer-polling] period elapsed: 5, output=HIGH
[I][timer-polling] timer polling completed
```

该示例是轮询测试，不验证 PFIC、Timer 中断、PLL 或 HSI 频率精度。CH32V103 上
PA1 会每 10 ms 翻转一次，可用示波器或逻辑分析仪观察约 20 ms 的完整方波周期；PA0
保留为 GPIO 基础测试输入。
