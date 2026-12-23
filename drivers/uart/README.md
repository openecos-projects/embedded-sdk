# UART 驱动

`driver-uart` 是 SDK 4.0 中与具体开发板无关的公共 UART 接口。

- 应用需要直接访问 UART 时，可以包含 `ecos/driver/uart.h`。
- Driver 负责校验端口和配置、记录初始化状态，并将 HAL 错误映射为公共错误码。
- Driver 只进行原始字节输入输出，不选择开发板引脚，也不转换换行符。
- 开发板默认终端的绑定和文本行为由 BSP Console API 负责。
- 端口与 SoC 实现的对应关系由 Target 决定：在 ysyx-2512-1/ysyx-2512-2 上，
  `ECOS_UART_PORT_0` 是 16550 风格控制台串口（固定 115200 8N1），
  `ECOS_UART_PORT_1` 对应 UART1（TX=GPIO0[25]，RX=GPIO0[26]，8N1，波特率可配）。

## SDK 4.0 迁移

原来使用独立高速串口接口的应用应包含 `ecos/driver/uart.h`，用
`ecos_uart_init(ECOS_UART_PORT_1, &config)` 初始化。读写分别使用 `ecos_uart_read`
和 `ecos_uart_write`，检查错误和实际字节数。读取一行时用 `ecos_uart_try_read`
逐字节处理，在协议层限制长度和等待时间。

在工程 `ecos-example.yml` 的 `requires` 中将旧高速串口能力名改为 `uart-1`，
保留 `driver-uart` 组件依赖，重新执行 `ecos validate` 和 `ecos configure`。
`uart` 表示通用驱动能力，`uart-1` 用于筛选明确声明 UART1 的 Target。
引脚和复用方式以所选板卡及 Target 为准。

以下示例初始化 UART0，并直接发送原始字节：

```c
#include "ecos/driver/uart.h"

static void write_uart0(void)
{
    static const char message[] = "raw uart0\n";
    const ecos_uart_config_t config = ECOS_UART_CONFIG_DEFAULT;

    if (ecos_uart_init(ECOS_UART_PORT_0, &config) == ECOS_OK)
        (void)ecos_uart_write(ECOS_UART_PORT_0, message, sizeof(message) - 1u);
}
```
