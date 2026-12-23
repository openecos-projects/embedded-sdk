# Driver 与 HAL

从 [I2C Driver 清单](../../drivers/i2c/ecos-component.yml) 开始，可以沿一条依赖链定位实现。

| 位置 | 内容 |
| --- | --- |
| `drivers/i2c/include/ecos/driver/i2c.h` | 定义应用可用的 `ecos_i2c_*` 接口 |
| `drivers/i2c/src/i2c.c` | 检查参数、转换配置并映射 HAL 返回值 |
| `hal/i2c/include/ecos/hal/i2c.h` | 定义内部 `hal_i2c_*` 契约 |
| `components/soc/<target>/ecos-soc.yml` | 将 `i2c` 能力映射到源文件和私有头文件目录 |
| `components/soc/ysyx-2512-common/hal/i2c/i2c.c` | L4 系列共享的寄存器实现 |

## 清单的三种关系

- `dependencies` 声明公共组件依赖。AHT20 依赖 `driver-i2c` 和 `driver-timer`。
- `private_dependencies` 声明内部实现依赖。`driver-i2c` 私有依赖 `hal-i2c`。
- `requires` 声明运行所需的能力或资源。`hal-i2c` 要求 `i2c`，AHT20 示例还需要 `i2c-bus` 与 `console`。

CLI 递归解析两类组件依赖，汇总 `requires`，然后按 Target 的 `capability_sources` 和 `capability_include_dirs` 选择实现。公共应用不直接包含 HAL 和芯片寄存器头文件。

## 移植检查

新增后端时，核对实例数、引脚、时钟、中断路由和返回语义。部分外设只支持契约的子集，例如 L4 与 L5 的 `hal_timer_get_count()` 返回 `ECOS_ERR_UNSUPPORTED`。测试应分别覆盖参数错误、超时、短传输和不支持的操作。通过生成的 `compile_commands.json` 和 MAP 检查实际使用的后端。
