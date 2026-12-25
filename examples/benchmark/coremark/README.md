# CoreMark® 双轮基准

支持 StarrySky T1-Pico、T2-Pico 和 L5。需要双向 Console 和独立单调时基。L5 的构建支持不代表已有实板或完整 RTL 工位。参考[组件来源、授权和接口](../../../components/coremark/README.md)、[工位准备与复测](../../validation/station-smoke/README.md)和[硬件报告规程](../../../docs/hardware/test-cases-v4.md)。

## 构建和预演

在独立工作目录中执行。`bench.json` 使用工位自检的格式，`board` 填规范 ID，例如 `starrysky-t2-pico`，`asset` 和 `port` 填实际值。

```sh
ecos test list --board t2-pico --backend station
ecos test build coremark --board t2-pico --backend station --format json
ecos test run --project coremark --backend station --port /dev/ttyUSB0 \
  --station bench.json --timeout 120 --evidence run-01.json --junit run-01.xml --dry-run
```

默认每轮 2000 次仅为起点。按目标调整工程副本 `coremark/ecos-example.yml` 中的 `ECOS_COREMARK_ITERATIONS`，使用无前导零的正十进制整数。更改参数后执行 `ecos test build --project coremark --backend station`，核对新镜像及构建标识，按板级授权另行加载。真实执行时去掉 `--dry-run`，先启动采集再按板级规程启动固件。主机超时应覆盖两轮计算、输出和启动等待，默认 120 秒。CLI 会采集整个窗口，检查重复会话。超时不会中止板端计算。

## 读取证据

工位协议 v1 的 START 参数为 `coremark 2`。`performance` 使用 `0,0,0x66`，`validation` 使用 `0x3415,0x3415,0x66`。两个 DATA 之前各有上游串口日志和一条 `ECOS_BENCH` 原始计时记录。任何一轮时长不足、时基异常或自检失败，均不生成速率。时长不足时增大迭代次数并重新构建。用 `--retest-of run-01.json` 和新证据路径保留首次结果。

主机核对两组种子及三个算法 CRC、编译信息、迭代次数和计时换算。两轮均通过后，证据文件中的 `measurement.runs` 保存各轮原始值，`measurement.iterations_per_second` 取性能轮的 `iterations × frequency_hz / ticks`。`--format json` 在 `data.measurement` 中提供同一对象。`frequency_hz` 是计数器频率，不能直接用作 CPU 主频。`requires_hardware_review` 恒为真。

横向比较前固定单上下文、数据量、编译器版本、选项、缓存、代码与数据存储器及中断负载。保存 `build/compile_commands.json`、`build/build.ninja`、MAP、制品和原始证据。报告实际 CPU 与内存频率、测量方法及重复结果，归一化时用性能轮速率除以已核实的 CPU MHz。主机不自动推断主频或发布分数。
