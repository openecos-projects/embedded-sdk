# SoC Family 共享方式

L4 的 `ysyx-2512-1` 与 `ysyx-2512-2` 是两个可选 Target。`ysyx-2512-common` 只提供共享实现。两个 Target 各自维护清单，显式引用共用文件。

| 共享范围 | 维护位置 |
| --- | --- |
| GPIO、UART、I2C、Timer、PWM、QSPI、Archinfo、CRC、RCU、RTC | `ysyx-2512-common/hal/` |
| 寄存器定义 | `ysyx-2512-common/include/ysyx_2512_soc.h` |
| 两级引导、链接脚本与固件规则 | `ysyx-2512-common/{startup,linker,cmake}/` |
| RNG、能力声明和 Target 配置 | `ysyx-2512-1/`、`ysyx-2512-2/` 各自维护 |

RNG 的寄存器写入顺序是保留差异的实例。`ysyx-2512-1` 先使能再写入种子，`ysyx-2512-2` 先写入种子再使能。若新型号增加硬件差异，在对应清单中选择专用后端，并检查其他型号继续使用共享文件。

## CL1 系列

`cl1-2512` 和 `cl1-2606` 的 `capability_sources` 直接引用 `cl1-common/hal/` 下的基础 GPIO、CLINT 和 PLIC。每个 Target 的 `include/cl1_hal_config.h` 选择本型号的寄存器定义、端口数、引脚上限和时基。CL1-2512 有 A 至 D 四个端口，CL1-2606 只有 A 和 B。两款板卡的 CLINT 均为 5 MHz，CL1-2606 仍按振荡器配置计算频率。

GPIO 中断仍按型号实现。共享 PLIC 通过配置头选择源数量、优先级上限和 Trap 符号，保留型号间的阈值差异。UART 波特率配置、I²C 传输与错误恢复、Timer 通道数及中断状态各有差异，继续由独立后端维护。RCU、SDRAM、DMA、MSHC 沿用各自的能力声明。

## 回归检查

- 在三块 L4 板卡分别构建示例，检查 `compile_commands.json` 中同一外设只编译一次，RNG 来自正确的 Target。
- QSPI 轮询和启动加载器有单独的优化要求，检查最终生效的 `-O0` 参数。
- 核对 ELF 的 `main` 与 `_text_op` 一致、Flash 镜像容量、PSRAM 堆栈边界和段权限。启动与调试细节见 [L4 布局](../../components/soc/ysyx-2512-common/README.md)。
- 共享文件变更应触发相关工程重建。发布时检查 `tools/sdk-manifest.json` 覆盖共享目录及所有 Target 专用文件。
