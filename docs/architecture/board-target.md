# Board 与 Target

`ecos-board.yml` 给出板卡绑定的 Target、默认组件和资源。`ecos-soc.yml` 声明芯片的 RISC-V 指令集、ABI、存储区、启动方式和可选硬件能力。多个 Board 可以选用同一个 Target，独立的芯片验证工程也可只指定 Target。

| Board ID | Target ID |
| --- | --- |
| `starrysky-c1` | `ysyx-c1` |
| `starrysky-c2` | `ysyx-c2` |
| `starrysky-l3` | `ysyx-l3` |
| `starrysky-l3-1` | `ysyx-l3-1` |
| `starrysky-l4-c1`、`starrysky-l4-c2` | `ysyx-2512-1` |
| `starrysky-l4-c3` | `ysyx-2512-2` |
| `starrysky-l5` | `ysyx-2611` |
| `starrysky-t1-pico` | `cl1-2512` |
| [`starrysky-t2-pico`](../../boards/StarrySkyT2Pico/README.md) | `cl1-2606` |
| `ch32v103c8t6` | `ch32v103` |

## 如何判断工程是否兼容

1. 用 `ecos target describe` 查看芯片能力，如 `uart`、`i2c`。
2. 用 `ecos board describe` 查看引出的资源，如 `console`、`i2c-bus`。核对原理图、引脚复用与外部接线。
3. 用 `ecos project list` 查看示例的 `supported_boards`。CLI 还会检查示例的 `unsupported_boards`。例如 L4C2、L4C3 的 Target 支持 `i2c`，但外接总线未确认引出，Board 不声明 `i2c-bus`。这与现有五个 I2C 示例的板卡限制一致。需要原理图和实板确认后才能开放。
4. 用 `ecos validate --project PATH` 检查工程。能力匹配和链接成功后仍须实测电气连接、时钟和外设行为。

[CL1-2606 无板卡测试](../../components/soc/cl1-2606/README.md) 使用公共 UART Driver，提供 Flash XIP 和 ISRAM 两种启动示例。普通 `hello` 和 `am-hello` 需要 `console`，单独指定该 Target 无法满足这个要求。
