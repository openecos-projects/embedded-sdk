# ECOS 硬件验证组件

`validation` 在 [test](../test/README.md) 上提供单用例运行、清理和文本报告。应用初始化控制台后调用 `ecos_validation_run(test, cleanup)`，返回值沿用 `ecos_test_run`。清理函数可为空。断言失败也会进入清理，清理失败会使该例失败。初始化控制台失败时没有可信报告，主机必须拒绝通过。

| 测试工程 | 后端 | 板端判据 |
| --- | --- | --- |
| [validate-timer-irq](../../examples/validation/validate-timer-irq/README.md) | `serial` | 两轮各三次回调、停止及注销 |
| [validate-gpio](../../examples/validation/validate-gpio/README.md) | `serial` | 空闲、激励、恢复三个输入状态和输出写入 |
| [validate-gpio-irq](../../examples/validation/validate-gpio-irq/README.md) | `serial` | 10 脉冲对应 20 个边沿，回到空闲电平 |
| [validate-uart-echo](../../examples/validation/validate-uart-echo/README.md) | `uart-echo` | 主机与固件逐字节比较 4096 字节 |

## 工位操作

进入可写工作目录，先 `ecos test list --board t2-pico`，再按用例指定 `--backend` 构建。复核目标、制品摘要、实物版本、电压、共地和接线。加载已批准镜像是独立操作。手动指定专用串口，关闭其它监视器，先开始采集，再让固件从复位运行一次。串口打开可能改变控制线。普通 `serial` 只读，`uart-echo` 和独立的[工位自检](../../examples/validation/station-smoke/README.md)后端 `station` 会主动发送数据。命令本身不核实板卡身份、不烧录。

在 `run` 末尾加 `--dry-run` 可核对工程且不打开端口。正式运行可加 `--format json --junit result.xml` 并另存标准输出，报告文件名需未占用。采集窗口应覆盖启动、外部激励、清理和唯一 END 行。为便于工位按时施加激励，可用独立高阻探头观察 TX，CLI 文本在采集结束后统一输出。

## 等待边界

日志 `wait clock=monotonic+poll` 表示同时使用[时间服务](../../docs/api/time.md)和轮询上限。T1-Pico、T2-Pico 与 L5 使用 CLINT。Timer IRQ 每次回调最多等待 2500 ms，GPIO 每个输入阶段和 GPIO IRQ 脉冲串各 8000 ms，UART 握手 10000 ms、每块 2000 ms。UART 在通知主机发送前启动下一段计时，包含前一块的发送时间。每 64 次轮询复核时钟，事件到达后再次核对。时基异常时用例失败。GPIO IRQ 收尾的静默观察仍按循环计数。

`wait clock=poll-only` 表示当前 Target 没有声明独立时基，只限制轮询次数。两种模式都使用 `ECOS_VALIDATION_POLLS`，默认一亿次，计数器停走时也能退出可返回的轮询。循环上限可能在计划时间之前耗尽，不能用它测量秒数。主机用 `--timeout` 独立限时。阻塞的底层发送、异常或中断风暴可能阻止板端清理。超时后停止激励、断开外接驱动、按板规程恢复安全状态，保留首次记录。

程序成功仅覆盖已声明的观测项。按[实板手册](../../docs/hardware/development-guide-v4.md)另记外部测量与证据等级，无板卡或缺少激励时保留 `BLOCKED`。本组件按需链接，普通固件无需测试运行器。
