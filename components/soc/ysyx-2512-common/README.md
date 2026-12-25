# StarrySky L4 共享 HAL、启动与链接布局

L4-C1、L4-C2 使用 `ysyx-2512-1`，L4-C3 使用 `ysyx-2512-2`。两个 Target 各自定义
CPU、内存、外设能力和工具链。它们通过 `ecos-soc.yml` 引用本目录的启动代码和
[链接脚本](linker/sections.lds)，通过各自的 `CMakeLists.txt` 引用
[固件构建规则](cmake/firmware.cmake)。旧的独立 `flash.ld` 未用于 L4 启动，已移除。

## 外设实现

两个 Target 通过 `build.capability_sources` 按需选择 [共享 HAL](hal/) 中的 ARCHINFO、CRC、
GPIO、I2C、PWM、QSPI、RCU、RTC、Timer 和 UART 后端。寄存器定义集中在
[ysyx_2512_soc.h](include/ysyx_2512_soc.h)，原 Target 头文件保留为兼容入口。

RNG 仍由各 Target 单独实现。`ysyx-2512-1` 先使能再写种子，`ysyx-2512-2` 先写种子再使能。
引入新的硬件差异时，可在对应 Target 的清单中单独选择后端。

## 内存与启动

Flash 起始地址为 `0x30000000`，容量为 16 MiB。PSRAM 起始地址为 `0xC0000000`，
容量为 8 MiB。固件 BIN 从 Flash 起始地址烧录，Verilog HEX 使用相对该地址的偏移。

| 输出节 | 运行位置 | 加载来源 | ELF 加载段权限 |
| --- | --- | --- | --- |
| `.fsbl` | Flash | Flash | RX |
| `.ssbl`、`.text` | PSRAM | Flash | RX |
| `.rodata` | PSRAM | Flash | R |
| `.data`、`.bss` | PSRAM | Flash 数据、启动时清零 | RW |

权限由 ELF `PHDRS` 显式指定。裸机从 BIN 启动时，硬件访问控制取决于平台配置。

1. [start.S](startup/start.S) 将 SP 设置为 `_stack_pointer`，随后进入一级引导程序。
2. [loader.c](startup/loader.c) 将 GPIO 置为输入，复制 `.ssbl` 到 PSRAM 并跳转到 `_second_bootloader`。
3. 二级引导程序复制 `.text`、`.rodata` 和 `.data`，清零 `.bss`，随后进入 `ecos_runtime_entry()`。
   链接脚本保留 `_text_op == main` 的布局约定。各节的 `_*_start` 为加载地址，`_*_op` 和 `_*_ed` 为运行区间的起点和开区间终点。

`.stack` 在 `.bss` 之后按 4 KiB 对齐并预留 1 MiB，不占用烧录镜像。栈从 `_stack_pointer`
向低地址增长，低地址边界为 `_stack_bottom`。历史符号 `_stack_top` 仍指向低地址边界。
堆的可用范围为 `[_heap_start, _heap_end)`，容量为 `_heap_size`。链接期容量检查无法检测运行时栈溢出。

## 修改与验证

- 保留 Loader 和 QSPI 的 `-O0` 编译选项。前者避免启动阶段调用尚未搬运的代码，后者用于保持轮询时序。
- 新增分配内存的输出节时，需显式指定加载段、运行地址和初始化方式，并同步更新启动程序与布局测试。
- `build.cmake_inputs` 记录 CLI 构建指纹所需的共享 CMake 文件。CMake 通过 `include()` 跟踪构建规则，
  通过 `LINK_DEPENDS` 跟踪链接脚本与输出脚本。
- 在具备 SDK 工具链和 CLI 依赖的环境下，从 SDK 根目录运行
  `python3 -m unittest discover -s tools/ecos_cli/tests -p 'test_l4*.py' -v`。
  硬件验收还应覆盖三块板的冷启动、复位、串口输出、PSRAM 数据与屏幕刷新。
