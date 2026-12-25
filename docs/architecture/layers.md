# 软件分层

以读取 AHT20 为例，应用负责初始化总线和传感器。Device 发送测量命令，借助 Timer 等待，读取 I2C 数据并校验 CRC。Driver 检查公共参数并调用 HAL，最终由所选 Target 操作寄存器。

```text
examples/peripherals/i2c/aht20/main.c
  ├── bsp_console_init()      → Board 的控制台实现
  ├── ecos_i2c_init()         → I2C Driver
  └── ecos_aht20_read()       → AHT20 Device
          ├── ecos_timer_*    → Timer Driver
          └── ecos_i2c_read() → I2C Driver → hal_i2c_read() → 芯片后端
```

| 模块 | 负责的变化 | 推荐入口 |
| --- | --- | --- |
| Application | 业务流程、初始化顺序和错误处理 | `examples/` |
| BSP | 板载 LED、按键、控制台的连接方式 | `ecos/bsp/*.h` |
| Device | 外部器件协议和数据格式 | `ecos/device/*.h` |
| Driver | 公共配置、参数、返回值 | `ecos/driver/*.h` |
| HAL | SDK 内部硬件操作契约 | `hal/*/include/ecos/hal/` |
| Architecture | RISC-V CSR、当前 hart 中断保存与恢复、屏障、机器态整数现场 | [arch/riscv/](../../arch/riscv/README.md) |
| Target | 寄存器、启动和内存布局 | `components/soc/` |

`Component` 是构建单位。BSP、Driver、Device、HAL 契约和部分中间件都可以拥有 `ecos-component.yml`。`components/` 同时容纳基础库、中间件和芯片实现，判断依赖应查看清单和源码。

`core-runtime` 默认引入[应用入口与退出处理](../api/core.md)、错误处理、日志及 libc 子集。初始化控制台之前，输出可能失败。应用应检查负错误码，并按各接口约定处理正数返回值与短传输。
