# UART 驱动

阻塞式串口字节流收发。

头文件：`drivers/uart/include/ecos/driver/uart.h`。
示例：`examples/peripherals/uart/esp01s`（经 ESP01S 设备驱动间接使用 UART）。

## 类型与常量

```c
typedef enum {
    ECOS_UART_PORT_0 = 0,   /* 当前板卡默认控制台 */
    ECOS_UART_PORT_1,       /* StarrySky L4 示例用于连接 ESP01S */
    ECOS_UART_PORT_2,       /* 端口可用性由 Target 决定 */
    ECOS_UART_PORT_COUNT
} ecos_uart_port_t;

typedef enum {
    ECOS_UART_PARITY_NONE = 0,  /* 无校验 */
    ECOS_UART_PARITY_ODD,       /* 奇校验 */
    ECOS_UART_PARITY_EVEN       /* 偶校验 */
} ecos_uart_parity_t;

typedef struct {
    uint32_t baud_rate;          /* 波特率 */
    uint8_t data_bits;           /* 数据位 */
    uint8_t stop_bits;           /* 停止位 */
    ecos_uart_parity_t parity;   /* 校验 */
} ecos_uart_config_t;

#define ECOS_UART_CONFIG_DEFAULT \
    { 115200u, 8u, 1u, ECOS_UART_PARITY_NONE }   /* 115200 8N1 */
```

## 函数

```c
ecos_err_t ecos_uart_init(ecos_uart_port_t port, const ecos_uart_config_t *config);
int ecos_uart_write(ecos_uart_port_t port, const void *data, size_t size);
int ecos_uart_read(ecos_uart_port_t port, void *data, size_t size);
int ecos_uart_try_read(ecos_uart_port_t port, uint8_t *data);
```

- `ecos_uart_init()` — 初始化指定串口实例，返回 `ECOS_OK` 或负错误码。
- `ecos_uart_write()` / `ecos_uart_read()` — 阻塞收发，返回实际传输的字节数，
  失败返回负错误码。
- `ecos_uart_try_read()` — 非阻塞读一个字节：读到返回 1，无数据返回 0，失败
  返回负错误码。

## 最小使用骨架

```c
#include "ecos/bsp/console.h"
#include "ecos/driver/uart.h"
#include "ecos/log.h"

#define LOG_TAG "uart"

int main(void)
{
    const ecos_uart_config_t config = ECOS_UART_CONFIG_DEFAULT;
    const char message[] = "ping\n";
    uint8_t byte;

    ECOS_PANIC_ON_ERROR(LOG_TAG, bsp_console_init(), "initialize console");
    ECOS_PANIC_ON_ERROR(LOG_TAG,
                        ecos_uart_init(ECOS_UART_PORT_1, &config),
                        "initialize UART1");

    int sent = ecos_uart_write(ECOS_UART_PORT_1, message, sizeof(message) - 1u);
    ECOS_PANIC_ON_ERROR(LOG_TAG, sent, "write UART1");
    if ((size_t)sent != sizeof(message) - 1u)
        ECOS_PANIC_ON_ERROR(LOG_TAG, ECOS_ERR_TIMEOUT, "short UART1 write");

    for (;;) {
        int result = ecos_uart_try_read(ECOS_UART_PORT_1, &byte);

        ECOS_PANIC_ON_ERROR(LOG_TAG, result, "read UART1");
        if (result == 1)
            (void)ECOS_LOGI(LOG_TAG, "received 0x%02X", byte);
    }
}
```

## 注意事项

- 官方后端轮询发送就绪位时，每字节最多读取 `HAL_UART_TX_POLL_LIMIT` 次（当前为 1,000,000）。首字节等待耗尽返回 `ECOS_ERR_TIMEOUT`，已有进展则返回写入的字节数。返回正数只保证这些字节已交给外设。按协议决定是否从未发送的后缀继续，避免重发整帧。轮询次数不能换算成固定毫秒数。
- `ecos_uart_read()` 保留等待指定字节数的阻塞语义。需要超时时，使用 `ecos_uart_try_read()` 配合[时间服务](time.md)和独立轮询上限。

- 纯阻塞字节流：**没有中断、环形缓冲或 DMA API**；需要持续接收时请轮询
  `try_read` 或在专用任务中阻塞 `read`。
- `ECOS_UART_PORT_0` 是控制台串口，`bsp_console_*` 与 `printf` 都走它；应用再
  对它 `init` 会重配控制台参数。
- 使用 UART1 的示例可在 `ecos-example.yml` 的 `requires` 中声明 `uart-1`。
  该能力用于筛选 Target，板级引脚需另行确认。StarrySky L4 示例通过
  [ESP01S 驱动](devices.md) 使用 UART1。
- 文本控制台语义（CRLF、CR→LF 归一化）只在 BSP console 层；UART 驱动收发的是
  原始字节。

## 迁移旧高速串口工程

1. 在 `ecos-example.yml` 中保留 `driver-uart` 组件，将旧高速串口能力改为 `uart-1`，重新执行 `ecos validate` 和 `ecos configure`。
2. 包含 `ecos/driver/uart.h`，使用 `ecos_uart_init(ECOS_UART_PORT_1, &config)`。L4 系列的 UART1 使用 GPIO0[25] TX 和 GPIO0[26] RX，8N1、波特率可配。UART0 固定为 115200、8N1。
3. `ecos_uart_read` 和 `ecos_uart_write` 返回后检查实际字节数及错误。按行读取时用 `ecos_uart_try_read` 逐字节处理，在协议层限制行长和等待时间。
