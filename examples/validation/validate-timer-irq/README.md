# 有限轮次 Timer IRQ

`IRQ-TIMER` 使用默认 Timer、优先级 1、阈值 0。T1-Pico 与 T2-Pico 通过 PLIC，CH32V103C8T6 通过 PFIC。各板单独构建，应用不指定控制器源号。使用独占定时器和全局中断的独立固件。

```bash
ecos test build validate-timer-irq --board t2-pico --backend serial
ecos test run --project validate-timer-irq --backend serial --port "$PORT" --timeout 15
```

先完成[工位准备](../../../components/validation/README.md)，采集开始后复位一次。每轮请求 1 秒周期，主循环须依次读到 1、2、3，停止并注销后重新注册。ISR 仅计数。主机校验 `ECOS_OBS round-1.tick-1` 到 `round-2.tick-3` 共六条记录的顺序和完整性，再校验 `timer_irq` 与 END。失败时检查最后轮次、清理状态与启动配置。

通过仅证明窗口内的回调及重新注册行为。周期误差、漏中断率和停用后的无事件区间需要独立参考源与外部计数。
