# 双向工位自检 station-smoke

在已核实的独占 Console 上验证固件标识、双向通信和三项 C 测试。固件只处理一次启动请求，检查运行时初态、错误名称、重叠内存复制，然后返回。板端不重置、不写存储、不改变时钟或启动外部激励。11 块板均可构建，实测还需要 UART 双向接线和对应授权。

## 准备

以下命令在空的工作目录中执行。先构建并保存 CLI 返回的 `build_id` 和 `images`。按板级规程另行加载准确的镜像。`build_id` 是工程配置指纹，包含源码输入和工程元数据。即使同一示例，仅改工程名也可能改变指纹。它不能证明实际 Flash 内容或板卡身份。

```sh
ecos test build station-smoke --board t2-pico --backend station --format json
```

建立 `bench.json`，替换为工位资产编号、规范 Board ID 和操作系统端口名。`adapter_serial` 可选，填入后要求枚举时恰有一个匹配的 USB 串口且端口名相符。它标识转接器。没有该字段时需人工核对转接器。不能通过工位文件授予烧录或运行权限。

```json
{"board":"starrysky-t2-pico","asset":"T2-07","port":"/dev/ttyUSB0","adapter_serial":"LAB-07"}
```

```sh
ecos test run --project station-smoke --backend station --port /dev/ttyUSB0 \
  --station bench.json --evidence first.json --timeout 15 --junit first.xml --dry-run
```

预演不枚举或打开串口。实测前确认授权、仪器和接线，移除 `--dry-run` 启动采集，再按板级规程使固件从复位开始运行。先开采集以免错过 READY。主机在本轮超时窗口内持续检查重复输出，端口打开可能影响转接器的控制线。板端从发送 READY 前开始等待，单调时基可用时上限 10 秒，另有轮询上限。无独立时基时只有轮询上限。

## 证据与复测

`first.json` 独占创建，记录 UTC 起止、收发字节的十六进制、按方向划分的事件偏移和相对秒数、镜像摘要、工位校验及解析结果。事件时间为主机读取完整行或完成写入的时刻。`output` 是转换给公共解析器的 CASE 和 END，线上的实际字节以 `rx_hex` 和 `tx_hex` 为准。工位文件和固件校验失败时不会开始会话。进入会话后端口或协议失败记 `ERROR`，用例失败或全跳过记 `FAIL`。`PASS` 仅覆盖本次会话和三项断言。`device_identity_verified` 始终为 `false`，操作者仍需独立保存板号、装载和恢复证据。报告可能含敏感日志，对外分享前脱敏。

复测使用新文件名及 `--retest-of first.json`。同一资产、Board 和套件允许更换已修复的固件，保留上一份报告的 SHA-256、结论和会话号。每次重新启动采集和固件，不自动重发。详见[工位协议](../../../docs/hardware/development-guide-v4.md)。
