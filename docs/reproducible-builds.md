# 固件可重复构建与体积回归

目标是在固件输入一致时，不因工作区目录或编译时刻变化而改变交付镜像。这里比较的是**相同功能版本的两次构建**，不要求修改前后的镜像相同。

## 根因与修复

对 [bed9993 的 CI 基线](hardware/p0-report.md)进行对照：以相同源码、工具链和配置在本地重建，把工程与 SDK 前缀映射为原 CI 路径，对含 Shell 时间的样本用其原时间设置 `SOURCE_DATE_EPOCH`。208 份 BIN 均复现了原 CI 摘要。原先不一致的 203 份中，176 份涉及路径，另 27 份还含 Letter Shell 构建时间；5 份 AM 镜像原先就一致。回放用于诊断，正常构建不依赖 CI 的目录或时间。

- `ECOS_LOG_FILE` 优先使用 `__FILE_NAME__`，不支持时回退到 `__FILE__`。日志仍显示文件名与行号。旧日志接口、FatFs 的显式诊断也使用这个宏。
- Letter Shell 启动横幅保留 Shell 和固件版本，不再嵌入当前日期和时间。C 编译启用 `-Wdate-time`，CI 拒绝未审核的新警告。自定义版本信息请使用确定的输入，避免以本机时间、临时目录或随机值生成源文件。
- CLI 生成的公共 CMake 入口在创建固件目标前应用 GCC `-ffile-prefix-map`。SDK、用户 BSP（若使用）、应用、构建目录、交叉工具链内部文件分别使用 `/ecos/sdk/`、`/ecos/bsp/`、`/ecos/app/`、`/ecos/build/`、`/ecos/toolchain/` 前缀。宽前缀在前，嵌套目录在后。目录自身未带尾部斜线时，调试器可能看到 `/ecos/app/build`。
- 编辑器、CMake 和 `compile_commands.json` 继续使用真实路径。GDB 源码定位可用 `set substitute-path /ecos/sdk /实际/SDK根目录` 和 `set substitute-path /ecos/app /实际/工程目录`，其他前缀同理。路径映射不清理应用主动嵌入的任意字符串。

## 验收口径

固定 SDK 与子模块提交、应用和 BSP 源码、工程名、Board/Target/profile、Kconfig、ISA/ABI、构建选项、输入数据和受管工具链版本。跨主机时匹配工具链发行版，不要求宿主可执行文件相同。构建前确认环境变量 `CFLAGS`、`ASMFLAGS`、`LDFLAGS` 不包含额外输入。

| 等级 | 操作 | 比较内容 |
| --- | --- | --- |
| R1 | 同一工程 `clean` 后从头构建 | BIN、HEX，另核完整 ELF |
| R2 | 同一 SDK，不同工程父目录（含空格和中文） | 同上 |
| R3 | 更换 SDK 和工程根目录，分别使用不同 `SOURCE_DATE_EPOCH` | 同上，另核 CL1-2606 `rtl_smoke` 派生 MEM |
| R4 | 比较 Linux x64、Linux ARM64、Windows x64 及 Python 3.9 的独立构建 | 六个代表工程的原始 BIN 与 HEX 摘要；不代表全矩阵跨宿主验证 |
| R5 | 从正式发布源码和固定输入独立复现官方交付文件 | 逐件归档原始摘要、输入清单、工具版本及复现记录；当前不是发布结论 |

不要求 `.map`、`.txt`、构建日志、缓存、`artifacts.json`、调试路径或归档时间戳逐字节一致。硬件验证 V0～V5 与 R 等级独立，摘要相同不代表程序已运行。

## 复测

在源码根目录、已安装受管工具链和 CLI 依赖的 Linux 主机执行。回归用例复制最小 SDK 子集和 Letter Shell 示例，并显式加入一条 `__FILE__` 诊断，检查调试信息、BIN、HEX 以及编辑器真实路径。

```sh
python3 -m unittest discover -s tools/ecos_cli/tests -p 'test_reproducible_build.py' -v
```

手动检查时先将两份源码分别放入不同目录（包含同一 AM 提交），设置 `SDK_A`、`SDK_B` 为两个 SDK 的绝对路径。以下使用两个全新工作区，不触碰已有工程：

```sh
set -eu
mkdir -p testdir
work=$(mktemp -d testdir/repro.XXXXXX)
for side in a b; do
  if [ "$side" = a ]; then
    sdk=${SDK_A:?set SDK_A}; epoch=946684800
  else
    sdk=${SDK_B:?set SDK_B}; epoch=1609459200
  fi
  mkdir "$work/$side"
  python3 "$sdk/tools/ecos.py" --sdk "$sdk" project create mini-os --board starrysky-t1-pico --path "$work/$side"
  SOURCE_DATE_EPOCH=$epoch python3 "$sdk/tools/ecos.py" --sdk "$sdk" build --project "$work/$side/mini-os"
done
for ext in bin hex elf; do
  cmp "$work/a/mini-os/build/retrosoc_fw.$ext" "$work/b/mini-os/build/retrosoc_fw.$ext"
done
```

全矩阵复核时用 `project list --format json` 枚举 `supported_boards`，两侧使用相同工程名，额外复制 CL1-2606 的五个无板卡工程。`llm-chat` 与 CI 一样用两个单字节零值占位文件，只比较链接产物。检查 `build/artifacts.json` 并重算磁盘文件 SHA-256；若不一致先比较输入，再用 `strings`、`readelf` 和 MAP 定位变化的节。

当前 CI 暂停 macOS Intel 和 Apple Silicon 任务，包括发布流程复用的检查。恢复时需同步更新 `.github/workflows/ci.yml` 的宿主矩阵和报告路径。此前 [d3d55c1 的第二次运行](https://github.com/openecos-projects/embedded-sdk/actions/runs/51511056502/attempts/2) 已通过含 macOS 的 R4 比较，新运行不再提供 macOS 验证证据。

`tools/ci_host_smoke.py` 的 `reproducibility` 字段记录 L4C1 `hello`、T1 Pico `mini-os`、L3.1 `hello`、T2 Pico `sdram-init`、C2 `fcc` 和 CH32V103C8T6 `gpio-basic`。CI 在所有宿主任务完成后下载同一次运行的报告，执行 `python3 tools/ci_host_smoke.py --compare-reports <报告1> <报告2> ...`。缺少或重复工程、配置标识不同、BIN 或 HEX 摘要不匹配均失败。

官方示例在应用根目录提供 `CMakeLists.txt`，通过 `include("${ECOS_TARGET_DIR}/CMakeLists.txt")` 引入 Target 规则。使用中文父目录的旧工程若直接以 Target 目录为 CMake 源目录，GNU 汇编器在 Windows 上可能无法创建含中文的 `.obj` 路径。可先执行 `ecos clean`，再参照 `examples/peripherals/sdram/init/CMakeLists.txt` 添加应用入口并重新构建。

## P0-16 非默认配置回归

Ubuntu x64 在初始化 AM 子模块后运行 `--check-variants`。这些独立工程位于含中文和空格的路径中，结果写入 `ci-report.json` 的 `variants`，不参与默认固件打包或 R4 跨宿主比较。普通工程及其他宿主的 R4 工程无需 AM。

| 板卡 | 构建内容 | 附加检查 |
|---|---|---|
| L4C1 | 最小 `hello` 的 Debug 和关闭日志的 Release 配置 | `-O0` / `-Os` 选项、日志位置、ELF 调试信息，关闭日志后 BIN 不应包含 Hello 日志文本 |
| L3.1 | `hello` 的 `flash-xip` 和 `mem` | 生效的链接选项，MEM Loader 包含完整的 `app.bin` |
| T2 Pico | 原生 `hello` 关闭和开启 SDRAM 堆，以及 `am-hello` 开启 SDRAM 堆 | `hal_sdram_init`、`am_main` 的链接状态和链接脚本堆区所有者 |

L3 与 L3.1 的 MEM 应用分别使用 RX 和 RW 加载段。单元测试检查 `app.elf` 的段权限和 `app.bin` 的增量重建。上述检查只覆盖配置、构建与镜像，不验证实物板卡启动或外部存储器的可靠性。

## 固件体积报告

`tools/ci-sizes-2d918c6.csv` 记录 P0-15 提交 `2d918c6` 在 Linux x64、xPack 15.2.0-1 上的 233 个板级组合。CI 通过 Board、Example、Target、profile、ISA 和 ABI 匹配基线。`matrix[].sizes` 为字节数，`size_delta` 为当前值减去基线值。`size_comparison` 单列新增与缺失组合，GitHub Actions 摘要显示变化最大的 20 个组合。体积变化只作报告，已有的镜像容量和 ELF 合法性检查继续生效。

- `.text`、`.rodata`、`.data`、`.bss` 按 ELF 中同名及其点号子节的 `SHF_ALLOC` 大小统计。链接脚本若将只读数据并入 `.text`，独立 `.rodata` 会显示为 0。
- `flash` 统计从 Flash 加载的完整 BIN，包含引导代码和镜像间隙。MEM Loader 工程的节和 RAM 取自 `app.elf`，Flash 取自最终烧录 BIN。
- `ram` 汇总运行地址位于非 Flash 内存区的已分配节，包括复制到 RAM 的代码、显式 `.stack` 与 `.fcc_exec` 等预留区。仅由符号划定的堆栈、节间空隙及运行时动态分配不计入。该值不能用于推断峰值占用。
- `llm-chat` 使用单字节模型占位文件，数字仅适用于链接回归。

在已准备好受管工具链与 AM 的源码工作区复测时，可将候选基线另存并审查。保留历史 CSV，更新工作流中的基线路径即可切换比较版本。

```sh
mkdir -p testdir/size-check
TMPDIR="$PWD/testdir/size-check" python3 tools/ci_host_smoke.py \
  --skip-install --skip-tests --all-examples --check-variants \
  --size-baseline tools/ci-sizes-2d918c6.csv \
  --write-size-baseline testdir/size-check/candidate.csv \
  --report testdir/size-check/ci-report.json
```

## P0-13 Linux 本地结果

基于 `bed9993` 加本轮修改，使用 xPack 15.2.0-1。R1、R2、R3 每组均比较了 208 个 Board × Example 组合和 5 个 CL1-2606 工程，213 对 BIN、HEX 和 ELF 全部一致。`rtl_smoke` 的 2,075 字 MEM 一致。相对第三轮本地构建，203 个板级 BIN 缩小，5 个不变；单个最多减少 496 字节。节省大小受原构建路径长度影响。R4 必须查看包含新比较任务的远端 CI，不能沿用 `bed9993` 的旧结果。
