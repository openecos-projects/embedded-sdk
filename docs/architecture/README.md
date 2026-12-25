# ECOS SDK 4.0 架构

ECOS SDK 面向 ECOS 硬件生态，主要支持 RISC-V。应用通过公共 Driver、BSP、Device 和运行库访问硬件。CLI 在构建前解析工程清单，选定具体芯片的启动文件和外设后端。

| 开发任务 | 阅读入口 |
| --- | --- |
| 判断功能应放在哪一层 | [软件分层](layers.md) |
| 为已有芯片增加板卡或检查板级资源 | [Board 与 Target](board-target.md) |
| 查外设、profile 和验证证据 | [硬件支持与验收](../hardware/README.md) |
| 使用 RISC-V CSR、中断临界区与屏障 | [RISC-V 架构接口](../../arch/riscv/README.md) |
| 为芯片接入外设 | [Driver 与 HAL](hal-driver.md) |
| 复用同系列芯片的实现 | [SoC Family](soc-family.md) |
| 运行 AM 程序或排查入口冲突 | [可选运行环境](environment.md) |

## 从清单到固件

```mermaid
flowchart TD
  App[工程 ecos-example.yml] --> Graph[组件依赖图]
  Core[SDK 默认组件] --> Graph
  Board[可选 Board] --> Graph
  Board --> Target[Target]
  Graph --> Needs[汇总 requires]
  Needs --> Check[校验所需能力和资源]
  Target --> Check
  Board --> Check
  Check --> Sources[选择外设后端]
  Graph --> Build[CMake / Ninja]
  Sources --> Build
  Target --> Build
  Build --> ELF[ELF 与固件镜像]
```

`ecos validate` 负责解析和检查依赖，`ecos configure` 生成配置，`ecos build` 完成编译与链接。命令用法见 [CLI](../cli.md)，字段定义见 [Manifest](../schemas.md)。

## 当前边界

CPU 指令集和 ABI 由各 Target 指定。`arch/riscv/` 提供按编译器 ISA 特性裁剪的内联操作和机器态整数现场保存与恢复。Target 选择 Trap 入口、向量模式和中断控制器实现。[统一时间与超时组件](../api/time.md)按需选用可用的时基。各官方 Target 完成早期初始化后交给[公共运行时入口](../api/core.md)，由工程提供 `main(void)`。使用现有 [公共接口](../api/README.md) 时应检查具体 Target 的返回值与限制。
