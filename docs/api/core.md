# 核心运行时、应用入口、错误码与日志

`core-runtime` 提供应用入口与退出处理、错误模型（`ecos/error.h`）和日志及 panic 接口（`ecos/log.h`）。

## 应用入口与退出（ecos/runtime.h）

官方 Target 从 `_start` 建立栈，按需要设置 `gp`、搬移代码与 `.data`、清零 `.bss`，完成芯片早期初始化，再单向进入 `ecos_runtime_entry()`。不要从应用手动调用入口。每次启动只调用一次 `ecos_runtime_before_main()`。默认实现返回 `ECOS_OK`，随后运行 `int main(void)`。应用可在直接编入固件的 C 源文件中提供同名强定义，例如在这里检查板级初始化结果。仅返回零会进入 `main()`。

| `ecos_runtime_result.reason` | `ecos_runtime_result.code` |
| --- | --- |
| `ECOS_RUNTIME_NO_EXIT` | `.bss` 清零后为零，尚未记录退出 |
| `ECOS_RUNTIME_INIT_FAILED` | 启动钩子返回的非零值，跳过 `main()` |
| `ECOS_RUNTIME_MAIN_RETURNED` | `main()` 的有符号返回值，包括零 |
| `ECOS_RUNTIME_EXPLICIT_EXIT` | 调用 `ecos_runtime_exit(int code)` 时传入的值 |

三个终止路径都先执行 Target 的 `ecos_soc_runtime_quiesce()`，写入 `code` 和 `reason`，再调用一次可覆盖的弱函数 `void ecos_runtime_on_exit(int code, ecos_runtime_reason_t reason)`，最后自旋。CL1 清除 MIE 并清空 `mie`，CH32 同时清除 MPIE。其他官方 Target 使用空操作。T1 此前在 `main()` 返回后执行 `ebreak`，现在可在退出钩子设断点，或暂停 CPU 查看 `ecos_runtime_result`。该记录仅在本次启动期间有效。

入口按单核裸机设计，不运行 C++ 构造析构或 `atexit`。显式退出用于前台代码。请在返回前完成必要的输出、停止 DMA 并释放外设。退出钩子应短小、非阻塞，禁止重新开中断、递归退出或重入启动。运行库不自动初始化控制台、停止看门狗或复位。异常、panic 和 [AM 的 `halt()`](../architecture/environment.md) 有各自的处理路径。

## 错误模型（ecos/error.h）

```c
typedef int32_t ecos_err_t;

enum {
    ECOS_OK = 0,
    ECOS_ERR_INVALID_ARGUMENT = -1,
    ECOS_ERR_UNSUPPORTED      = -2,
    ECOS_ERR_NOT_INITIALIZED  = -3,
    ECOS_ERR_IO               = -4,
    ECOS_ERR_TIMEOUT          = -5,
    ECOS_ERR_BUSY             = -6,
    ECOS_ERR_NO_MEMORY        = -7,
    ECOS_ERR_NOT_FOUND        = -8,
    ECOS_ERR_INVALID_STATE    = -9,
    ECOS_ERR_INTERNAL         = -10
};
```

返回 `int`/`ecos_err_t` 的公共 API 遵循统一约定：**0 表示成功，正数表示成功
且携带数据**（如传输字节数、probe 的 ACK 结果），**负数为上述错误码之一**。

| 错误码 | 含义 |
| --- | --- |
| `ECOS_OK` | 成功 |
| `ECOS_ERR_INVALID_ARGUMENT` | 参数非法 |
| `ECOS_ERR_UNSUPPORTED` | 当前 Target/平台不支持该操作 |
| `ECOS_ERR_NOT_INITIALIZED` | 模块/实例尚未初始化 |
| `ECOS_ERR_IO` | 底层 IO 错误 |
| `ECOS_ERR_TIMEOUT` | 超时 |
| `ECOS_ERR_BUSY` | 资源忙 |
| `ECOS_ERR_NO_MEMORY` | 内存不足 |
| `ECOS_ERR_NOT_FOUND` | 未找到目标（实例、设备等） |
| `ECOS_ERR_INVALID_STATE` | 当前状态不允许该操作 |
| `ECOS_ERR_INTERNAL` | SDK 内部错误 |

### 结果判定与可读化

```c
bool ecos_result_succeeded(int result);
bool ecos_result_failed(int result);
bool ecos_err_is_known(int result);
const char *ecos_err_name(ecos_err_t error);
const char *ecos_err_description(ecos_err_t error);
```

- `ecos_result_succeeded()` / `ecos_result_failed()` — 按「非负成功、负数失败」
  判定任意返回值；携带正数负载的成功值也算成功。
- `ecos_err_is_known()` — 判断是否为已定义的 `ECOS_ERR_*` 值。
- `ecos_err_name()` / `ecos_err_description()` — 返回错误码的名称与描述字符串
  （静态存储期，调用者不得修改）。

### 控制流宏

```c
ECOS_RETURN_ON_ERROR(result_expression)
ECOS_GOTO_ON_ERROR(result_expression, error_variable, label)
```

- `ECOS_RETURN_ON_ERROR` — 表达式失败时以其错误码作为本函数的返回值；
  表达式只求值一次。
- `ECOS_GOTO_ON_ERROR` — 失败时把错误码赋给 `error_variable`（须为可赋值的
  `int`/`ecos_err_t` 左值）并 `goto label`，用于集中清理。

<a id="stdout"></a>

## SDK 4.0 标准输出与控制台迁移

SDK 4.0 移除了旧系统串口兼容接口。使用 `ecos/bsp/console.h` 中的
`bsp_console_init()` 初始化板载控制台并检查返回值。初始化成功后，BSP 同时绑定
标准输出和日志后端。重复初始化会重新绑定两者，应用自定义的回调应在初始化后设置。

- `stdio.h` 中的 `printf`、`vprintf`、`puts` 和 `putchar` 使用标准输出后端。
  `puts` 追加换行，BSP 负责将 LF 转为 CRLF。字符计数按转换前的字节计算。
  未绑定时写入或写入失败会返回负值，失败前可能已发出部分数据。
- `snprintf` 和 `vsnprintf` 只写内存，无需初始化控制台。成功时返回未截断的字节数，不包含结尾的 `\0`。容量为零时允许传入空指针，用于计算所需长度。
- 整数格式 `%d`、`%i`、`%u`、`%x`、`%X` 支持 `l` 和 `ll` 长度修饰符。数字最小宽度上限为 31，超出时返回负值。`%p` 的宽度只作用于 `0x` 后的十六进制数字。
- 文本输入使用 `bsp_console_read` 或 `bsp_console_try_read`，CR 会转换为 LF。
  原始数据收发使用 `ecos/driver/uart.h`，需由应用显式选择并初始化端口。

### 替换标准输出后端

包含 `ecos/libc/stdio.h`，调用 `ecos_stdio_set_writer(writer, context)`。
回调签名为 `int writer(void *context, const char *data, size_t size)`，数据可以包含
零字节。返回已消费的字节数，短写时 libc 继续提交剩余内容。返回负值、零或超过
请求长度的计数会终止本次写入。回调应避免递归调用标准输出，调用方负责保证
上下文有效，并串行执行绑定及写入。传入 `(NULL, NULL)` 可解除绑定。
`ecos_log_set_writer` 独立控制日志输出。

自定义板卡应在底层初始化成功后绑定两个后端。仓库内的 BSP 通过
`boards/include/ecos/bsp/detail/console_writer.h` 共享绑定逻辑。

## 日志与 panic（ecos/log.h）

```c
typedef enum {
    ECOS_LOG_DEBUG = 0,
    ECOS_LOG_INFO,
    ECOS_LOG_WARN,
    ECOS_LOG_ERROR,
    ECOS_LOG_FATAL,
    ECOS_LOG_OFF
} ecos_log_level_t;

typedef int (*ecos_log_writer_t)(void *context, const char *data, size_t size);
typedef void (*ecos_panic_handler_t)(void *context);
```

- `ecos_log_level_t` — 日志级别，DEBUG 最低、OFF 关闭全部输出。
- `ecos_log_writer_t` — 日志输出回调，返回接受的字节数或负错误码。
- `ecos_panic_handler_t` — panic 钩子回调。

### 运行时控制

```c
ecos_err_t ecos_log_set_level(ecos_log_level_t level);
ecos_log_level_t ecos_log_get_level(void);
ecos_err_t ecos_log_set_writer(ecos_log_writer_t writer, void *context);
void ecos_panic_set_handler(ecos_panic_handler_t handler, void *context);
void ecos_panic(void);  /* noreturn */
```

- `ecos_log_set_level()` / `ecos_log_get_level()` — 运行时日志级别门限。
- `ecos_log_set_writer()` — 替换日志输出通道（默认写到控制台）。
- `ecos_panic_set_handler()` — 注册停机前钩子（如熄屏、复位外设）。
- `ecos_panic()` — 输出致命信息后停机，永不返回。

### 底层写接口

```c
int ecos_log_vwrite(ecos_log_level_t level, const char *tag,
                    const char *file, int line,
                    const char *format, va_list arguments);
int ecos_log_write(ecos_log_level_t level, const char *tag,
                   const char *file, int line, const char *format, ...);
int ecos_log_error(const char *tag, ecos_err_t error, const char *operation,
                   const char *file, int line);
```

一般直接用下面的宏，而不是手写 `__FILE__`/`__LINE__`。

### 日志宏

文件位置使用 `ECOS_LOG_FILE`。受管 GCC 在编译期取文件名，不将主机绝对路径作为日志参数。其他编译器回退到 `__FILE__`。直接调用 `ecos_log_write()` 仍可传完整路径，输出时只取文件名。

```c
ECOS_LOGD(tag, ...)   ECOS_LOGI(tag, ...)   ECOS_LOGW(tag, ...)
ECOS_LOGE(tag, ...)   ECOS_LOGF(tag, ...)
ECOS_LOG_ERR(tag, error, operation)   /* 打印 error 的名称/描述与出错操作 */
ECOS_PANIC(tag, ...)                  /* FATAL 日志 + ecos_panic() */
ECOS_PANIC_ON_ERROR(tag, result_expression, operation)
```

`ECOS_PANIC_ON_ERROR` 对表达式求值一次，失败时先 `ECOS_LOG_ERR` 打印再停机，
是示例程序的标准错误处理方式。

编译期门控：`CONFIG_ECOS_LOG_LEVEL`（默认 1 = INFO）。级别高于门限的宏在编译期
展开为空操作 `(ECOS_OK)`，不产生任何代码。因此日志宏的调用常写成
`(void)ECOS_LOGI(...);` 以同时适应两种展开。

### 内部兼容包装

`components/core/include/log.h`（注意：不是 `ecos/log.h`）保留了旧日志接口的
`LogLevel`、`log_init()`、`log_print()`、`log_close()` 与
`log_debug/info/warn/error/fatal` 宏，全部标记 `deprecated`，仅供内部兼容，
新应用不要使用。

## 最小使用骨架

```c
#include "ecos/bsp/console.h"
#include "ecos/error.h"
#include "ecos/log.h"

#define LOG_TAG "demo"

static ecos_err_t may_fail(void)
{
    return ECOS_ERR_TIMEOUT; /* 举例 */
}

int main(void)
{
    ecos_err_t err;

    ECOS_PANIC_ON_ERROR(LOG_TAG, bsp_console_init(), "initialize console");

    err = may_fail();
    if (ecos_result_failed(err)) {
        (void)ECOS_LOG_ERR(LOG_TAG, err, "run may_fail");
    } else {
        (void)ECOS_LOGI(LOG_TAG, "ok");
    }

    for (;;)
        __asm__ volatile("nop");
}
```

## 注意事项

- 裸机单线程运行时：日志与 panic 不支持在中断处理函数中调用，除非自行安装
  的 writer 支持。
- 需要完全静默的固件可把 `CONFIG_ECOS_LOG_LEVEL` 调到 `ECOS_LOG_OFF` 对应值，
  全部日志宏编译期消失。
- `ecos_panic()` 的默认行为是停机死循环；量产固件建议用
  `ecos_panic_set_handler()` 登记看门狗喂狗或安全态切换逻辑。
