# ECOS RISC-V 架构接口

`arch-riscv` 是纯头文件组件，使用 `#include "ecos/arch/riscv.h"`。清单中的 CMake 目标为 `ecos::arch::riscv`。应用在 `ecos-example.yml` 的 `components` 中加入 `arch-riscv`，库在 `ecos-component.yml` 的 `dependencies` 或 `private_dependencies` 中声明。可用 `ecos component describe arch-riscv` 检查当前 CLI 和 SDK。

CL1-2512、CL1-2606 和 CH32V103 在 Target 的 `build.include_dirs` 中引用此目录，供底层后端使用。PLIC、PFIC、Trap 入口、时钟切换流程和芯片的缓存维护顺序仍由 Target 管理。普通应用使用 [Interrupt Driver](../../docs/api/interrupt.md) 配置中断源、优先级和处理程序。

## 编译期能力

| 宏 | 含义 |
| --- | --- |
| `ECOS_RISCV_XLEN` | 编译目标的整数寄存器宽度，32 或 64 |
| `ECOS_RISCV_EMBEDDED` | E 基础指令集，寄存器数较少 |
| `ECOS_RISCV_HAS_ZICSR` | 工具链允许 CSR 指令 |
| `ECOS_RISCV_HAS_ZIFENCEI` | 工具链允许 `fence.i` |
| `ECOS_RISCV_HAS_ATOMIC` | 工具链定义了 `__riscv_atomic` |

除 XLEN 外，上述宏为 0 或 1。取值来自编译器预定义宏，包括隐含的扩展。当前 xPack GCC 为 `rv64ifd_zifencei` 隐含启用 Zicsr。运行时特权级、实际 CSR、原子操作适用的地址区域仍需核对芯片规范。没有对应扩展时，相关接口不声明。禁止为绕开编译错误擅自增加 `-march` 扩展。

## 本地中断临界区

以下操作要求机器态及可用的 `mstatus`。在同一 hart 上按后进先出顺序配对，所有退出路径均须恢复。临界区应短小，避免等待依赖中断的外设。

```c
#include "ecos/arch/riscv.h"

#if ECOS_RISCV_HAS_ZICSR
void update_flags(volatile unsigned *flags, unsigned mask)
{
    ecos_riscv_irq_state_t saved = ecos_riscv_irq_save();
    *flags |= mask;
    ecos_riscv_irq_restore(saved);
}
#endif
```

`ecos_riscv_irq_save()` 用一条读改写指令保存原 `mstatus` 并清除 MIE。`ecos_riscv_irq_restore(saved)` 只恢复 MIE，保留其他位的当前值，包括 MPIE。该接口不修改 `mie` 中的源选择位，不能隔离其他 hart、NMI 或 DMA。CH32V103 的 PFIC 后端继续采用专用的 `0x88` 掩码，同时保存和恢复 MIE、MPIE。

机器态底层接口包括 `ecos_riscv_mstatus_read()`、`ecos_riscv_mstatus_read_clear(mask)`、`ecos_riscv_mstatus_set(mask)`、`ecos_riscv_mstatus_clear(mask)`、`ecos_riscv_mie_set(mask)`、`ecos_riscv_mie_clear(mask)` 与 `ecos_riscv_mtvec_write(entry)`。读清操作返回修改前的值。`mtvec` 的对齐和模式位由调用方根据芯片要求设置。使用 `ECOS_RISCV_MSTATUS_MIE`、`ECOS_RISCV_MIE_MEIE` 区分全局开关与机器外部中断使能。

## 屏障

| 接口 | 作用 |
| --- | --- |
| `ecos_riscv_compiler_barrier()` | 限制编译器跨越此处重排内存访问，不生成硬件屏障 |
| `ecos_riscv_memory_fence()` | `fence rw, rw`，约束普通内存读写顺序 |
| `ecos_riscv_io_fence()` | `fence iorw, iorw`，同时覆盖设备输入输出和内存 |
| `ecos_riscv_fence_i()` | Zifencei 可用时同步当前 hart 的指令流 |

这些操作均带编译器内存屏障，强制内联以支持 SRAM 中执行的代码。不要将 `fence.i` 当作通用数据缓存清理操作。CL1-2606 的 DMA 一致性仍遵循其专用传输契约。跨 hart 代码发布、缓存一致性和原子同步需要独立的平台协议。
