# ESP01S AT 模块示例

示例使用统一 UART Driver 的 `ECOS_UART_PORT_1` 驱动 ESP01S WiFi 模块。完成 AT 握手并关闭
回显后，查询并打印 AT 固件版本，随后设置为 Station 模式、单连接模式。
在 `main.c` 顶部填入 `WIFI_SSID` / `WIFI_PASSWORD` 后，还会执行入网
（`AT+CWJAP`）；留空则跳过入网步骤。

## 工程兼容性

示例要求 `console` 和 `uart-1`，组件还要求 `timer` 和 `uart`。CLI 按清单筛选出下列板卡。
接线前请核对板卡原理图、引脚引出和复用冲突。

| 板卡 | `--board` 参数 | UART1 引脚信息 |
| --- | --- | --- |
| StarrySky C2 | `starrysky-c2` | 后端不配置额外复用，需核对板卡引出 |
| StarrySky L3.1 | `starrysky-l3-1` | 后端配置 GPIO0[0:1]，需确认收发方向和引出 |
| StarrySky L4C1 | `starrysky-l4-c1` 或 `l4c1` | TX GPIO0[25]，RX GPIO0[26] |
| StarrySky L4C2 | `starrysky-l4-c2` 或 `l4c2` | TX GPIO0[25]，RX GPIO0[26] |
| StarrySky L4C3 | `starrysky-l4-c3` 或 `l4c3` | TX GPIO0[25]，RX GPIO0[26] |

## 创建和构建

创建并构建工程：

```bash
ecos project create uart-esp01s --board starrysky-l4-c1
cd uart-esp01s
ecos build
```

使用 L4C2/L4C3 时，将板卡参数改为 `--board l4c2` 或 `--board l4c3`。

## 连接和运行

在 L4 系列板卡上，模块 RX 接 GPIO0[25]（UART1 TX），模块 TX 接
GPIO0[26]（UART1 RX），注意电平匹配（ESP01S 为 3.3V 器件）并共地。
ESP01S 出厂波特率通常为 115200 8N1，驱动默认按此配置；不同时可在
`main.c` 中修改 `ECOS_ESP01S_CONFIG_DEFAULT` 的波特率。

未填入 WiFi 凭据时，串口输出形如：

```text
[uart-esp01s] AT handshake OK
[uart-esp01s] firmware version:
AT version:1.x.x.x(...)
SDK version:...
...
[uart-esp01s] station mode, single connection
[uart-esp01s] WIFI_SSID is empty, skipping wifi_join; edit main.c to join an access point
[uart-esp01s] done
```
