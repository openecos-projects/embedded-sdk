# UART 定长二进制回显

按[工位准备](../../../components/validation/README.md)确认目标运行本固件，使用 Board Console 对应的专用 UART、115200 8N1、交叉 TX/RX 和共地。关闭本地回显与软流控。不得连接正在运行命令解释器、下载器或其他业务的端口。仅有 TX 时本项不可执行。

```bash
ecos test build validate-uart-echo --board t2-pico --backend uart-echo
ecos test run --project validate-uart-echo --backend uart-echo --port "$PORT" \
  --timeout 15 --format json --junit echo.xml > echo.json
```

采集开始后复位一次。主机在整个窗口内独占串口，协议如下。

1. 等待完整的 `ECOS_ECHO READY 1 16 256` 行。主机发送 `START ` 加八位小写十六进制运行编号，无换行。收到匹配的 `ECOS_ECHO ACK <编号>` 行后才开始发送图案。编号用来关联本轮请求，不能鉴别设备或镜像身份。
2. 每块发送 `00..FF` 共 256 字节，完整接收该块后再发下一块，重复 16 次。板端直接调用 UART Driver，按原字节回传，双方独立比较。二进制段禁止插入日志。
3. 主机另读 `ECOS_ECHO DONE 4096`、`uart_echo` 结果和 END。JSON 的 `data.echo` 保存运行编号、发送字节总数（含 14 字节 START）、已接收载荷长度、首个差异的零基偏移和原始接收字节 `capture_hex`。JUnit 保留文本结果。

短写、截断、错字节、握手错误或超时均不能通过。复测前保留原记录，重启固件并更换报告文件名。该分块模式只验证数据完整性，不代表连续全双工吞吐率。L5 的构建只表明可供相应仿真工位集成。
