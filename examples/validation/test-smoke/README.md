# test-smoke · 裸机测试运行器示例

本例通过 [test 组件](../../../components/test/README.md)运行两项软件检查。`runtime_errors` 检查 Core Runtime 的错误分类与名称，`overlapping_copy` 检查 libc 的重叠移动与终止字节。板卡只需提供 `console`。输出由示例通过 `printf` 发送，运行器不绑定控制台。

## 在源码工作区构建

```sh
set -eu
mkdir -p testdir
work=$(mktemp -d testdir/test-smoke.XXXXXX)
python3 tools/ecos.py --sdk . project create test-smoke --board starrysky-t2-pico --path "$work"
python3 tools/ecos.py --sdk . build --project "$work/test-smoke"
```

从 `project list --format json` 查看其他兼容板。按[硬件手册](../../../docs/hardware/development-guide-v4.md)核实镜像与接线。完成授权加载后先启动采集，再复位。程序只运行一轮。预期收到以下三行，串口可能使用 CRLF。

```text
ECOS_TEST CASE runtime_errors PASS
ECOS_TEST CASE overlapping_copy PASS
ECOS_TEST END passed=2 failed=0 skipped=0 result=0
```

本例用 `ECOS_TEST CASE <name> <PASS|FAIL|SKIP>` 表示单项结果，失败或跳过可附带诊断行。最后一行包含统计与运行器返回值。判定时核对两项名称、顺序、唯一性和唯一的结束行。未观察到完整输出应排查镜像、复位、串口采集和运行状态。

这是单向输出示例，没有握手、轮次编号或主机自动判定。观察到示例结果只覆盖实际执行的软件检查和输出路径。UART 输入、中断和硬件性能需分别验证。
