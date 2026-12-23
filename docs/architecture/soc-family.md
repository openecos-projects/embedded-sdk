# SoC Family 共享方式

L4 的 `ysyx-2512-1` 与 `ysyx-2512-2` 是两个可选 Target。`ysyx-2512-common` 只提供共享实现。两个 Target 各自维护清单，显式引用共用文件。

| 共享范围 | 维护位置 |
| --- | --- |
| GPIO、UART、I2C、Timer、PWM、QSPI、Archinfo、CRC、RCU、RTC | `ysyx-2512-common/hal/` |
| 寄存器定义 | `ysyx-2512-common/include/ysyx_2512_soc.h` |
| 两级引导、链接脚本与固件规则 | `ysyx-2512-common/{startup,linker,cmake}/` |
| RNG、能力声明和 Target 配置 | `ysyx-2512-1/`、`ysyx-2512-2/` 各自维护 |

RNG 的寄存器写入顺序是保留差异的实例。`ysyx-2512-1` 先使能再写入种子，`ysyx-2512-2` 先写入种子再使能。若新型号增加硬件差异，在对应清单中选择专用后端，并检查其他型号继续使用共享文件。

## 回归检查

- 在三块 L4 板卡分别构建示例，检查 `compile_commands.json` 中同一外设只编译一次，RNG 来自正确的 Target。
- QSPI 轮询和启动加载器有单独的优化要求，检查最终生效的 `-O0` 参数。
- 核对 ELF 的 `main` 与 `_text_op` 一致、Flash 镜像容量、PSRAM 堆栈边界和段权限。启动与调试细节见 [L4 布局](../../components/soc/ysyx-2512-common/README.md)。
- 共享文件变更应触发相关工程重建。发布时检查 `tools/sdk-manifest.json` 覆盖共享目录及所有 Target 专用文件。
