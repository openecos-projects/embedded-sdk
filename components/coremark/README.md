# CoreMark® 单上下文移植

本组件按需链接，使用 SDK 的 `time` 组件和独立 `monotonic-time` 时基。运行方式见[基准示例](../../examples/benchmark/coremark/README.md)。普通工程不依赖此组件。

## 上游与授权

`upstream/` 中的五个 C 文件、`coremark.h` 和 `coremark.md5` 取自 [EEMBC/coremark 的固定提交 96a71e4](https://github.com/eembc/coremark/tree/96a71e474305e2ba177bcc5427a46f5429582bc8)，保留原始字节和版权声明。代码采用 Apache License 2.0。CoreMark® 是 Embedded Microprocessor Benchmark Consortium (EEMBC) 的注册商标。随附[上游使用协议和许可证](upstream/LICENSE.md)，仅整理行尾空白。对外报告须遵守[该版本运行及报告规则](https://github.com/eembc/coremark/blob/96a71e474305e2ba177bcc5427a46f5429582bc8/README.md)。

在 `upstream/` 内可用 `md5sum -c coremark.md5` 复核上游清单。`ecos test` 另按固定 SHA-256 检查六个参考文件。更新上游时同步复核许可、校验常量、输出格式与测试。正常构建不联网。

## 接口与计时

在工程中加入组件 `coremark`，包含 `ecos/coremark.h`。控制台就绪后按顺序调用 `ecos_coremark_run(ECOS_COREMARK_PERFORMANCE, iterations)` 和 `ecos_coremark_run(ECOS_COREMARK_VALIDATION, iterations)`。单线程、静态工作区、不可重入。两轮共用同一个固件和正整数迭代次数。接口不自动校准，零值可能使上游在时基停走时无限校准，因此直接拒绝。

`include/core_portme.h` 使用上游 `MAIN_FUNC_NAME` 将入口命名为 `ecos_coremark_main`，保留 SDK 启动路径。`src/core_portme.c` 提供 volatile 种子、计时和输出。数据区共 2000 字节，按上游算法每项 666 字节，使用 8 字节对齐的静态数组。只在计算前后读取单调时钟，输出放在计时区间外。链接地址以 ELF 的 `static_memblk` 和 MAP 为准。

- `ECOS_ERR_INVALID_ARGUMENT` 表示模式错误或迭代次数超出 `1..2147483647`。
- SDK 时基读取失败时透传错误。两次采样频率不同、倒退、零时长或超出 32 位微秒范围时拒绝结果。单轮可计范围最多 4294.967295 秒。
- `ECOS_ERR_INVALID_STATE` 也用于拒绝未通过上游自检或不足 10 秒的运行。上游 `main` 的返回码不能独立证明成功，移植层还检查成功消息。输出失败返回 `ECOS_ERR_IO`。
- 上游无浮点模式的 `Total ticks` 单位是微秒，`Total time (secs)` 向下取整。移植层省略该模式下按整数秒相除的速率行。`ECOS_BENCH` 中的 `ticks` 才是 64 位原始差值，主机按原始 tick 和频率计算速率。

计时期间不得换频、重置时钟或休眠。同频切换、计数器部分停走和时钟标称误差可能无法仅从起止点识别。实测前独立核对时基，保存完整编译、链接选项和硬件条件。模拟结果限于软件验证。
