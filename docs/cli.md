# ECOS 4.0 命令行接口

本文管理 ECOS SDK 4.0 的 CLI 命令层级、命名规则、实现状态和公共行为。新增、重命名或
废弃命令时，必须同时更新本文、Python 参数解析、帮助、四类 Shell 补全和对应测试。

本文中的状态含义如下：

| 状态 | 含义 |
| --- | --- |
| 已实现 | 已由 Python CLI 注册，可以出现在帮助、补全和用户文档中。 |
| 计划中 | 已确定命令职责，但尚未实现；不得出现在正式帮助和补全中。 |
| 已废弃 | 仅为迁移保留，执行时必须给出替代命令和移除版本。 |

当前 CLI 包版本为 `4.0.0.dev0`。SDK 版本以 `tools/sdk-manifest.json` 为唯一来源，不能
根据 CLI 包版本推断 SDK 版本。

## 1. 命令模型

ECOS 采用“管理能力分组，高频当前工程操作扁平化”的混合模型。

分组命令由三个基本部分组成：

```text
ecos project create
|    |       |
|    |       `-- 动作：创建工程
|    `---------- 资源组：工程
`--------------- Python CLI 入口
```

从命令解析角度看，`ecos` 是可执行程序，`project` 是一级命令组，`create` 是二级子命令。
命令的正确拼写是 `create`，不得使用 `creat`。

以下管理操作必须分组，因为脱离资源名称后容易产生歧义：

```bash
ecos project list
ecos project create hello
ecos sdk list
ecos toolchain status
ecos board list
```

以下操作默认作用于当前工程，属于高频工作流，可以直接位于根命令下：

```bash
ecos configure
ecos menuconfig
ecos build
ecos clean
ecos flash
ecos monitor
```

不得为了缩短输入而同时维护 `ecos create` 和 `ecos project create` 两套正式接口。确有
迁移需求时，短命令只能作为有明确移除期限的兼容别名。

## 2. 通用语法

```text
ecos [--sdk NAME|VERSION|PATH] <command> [subcommand] [arguments] [options]
```

当前已实现的全局选项：

| 选项 | 状态 | 作用 |
| --- | --- | --- |
| `-h`, `--help` | 已实现 | 显示根帮助；命令组和子命令也必须提供局部帮助。 |
| `-V`, `--version` | 已实现 | 显示 Python `ecos` CLI 版本。 |
| `--sdk SELECTOR` | 已实现 | 仅覆盖本次命令使用的 SDK。 |

`--sdk` 当前必须写在一级命令之前：

```bash
ecos --sdk 4.0.0-dev.0 toolchain status
ecos --sdk /path/to/sdk sdk current
```

以下形式不属于当前语法：

```bash
ecos toolchain --sdk 4.0.0-dev.0 status
```

路径选择优先级固定为：命令行 `--sdk`、工程 pin、`ECOS_SDK_HOME` 兼容变量、
用户 active SDK、从源码入口识别出的 checkout。高优先级选择
无效时必须直接报告错误，不得静默使用低优先级 SDK。

## 3. 命令总览

### 3.1 当前已实现命令

| 命令 | 作用 |
| --- | --- |
| `ecos sdk register PATH` | 注册 SDK checkout 或 release 安装。 |
| `ecos sdk list` | 列出已注册 SDK 及 active SDK。 |
| `ecos sdk current` | 按固定优先级解析当前使用的 SDK。 |
| `ecos sdk use SELECTOR` | 设置用户级 active SDK。 |
| `ecos sdk pin SELECTOR` | 将 SDK 注册项固定到工程。 |
| `ecos sdk unregister NAME` | 删除 SDK 注册关系，不删除 SDK 文件。 |
| `ecos sdk uninstall NAME` | 校验并删除受管的正式 SDK 版本，同时移除注册关系。 |
| `ecos sdk doctor` | 检查所有注册项的路径和清单。 |
| `ecos toolchain detect` | 识别宿主平台并选择 SDK 锁定的工具链资产。 |
| `ecos toolchain status` | 检查工具链安装状态和编译器身份。 |
| `ecos toolchain install` | 下载或导入并安装锁定的工具链。 |
| `ecos test list` | 列出声明测试契约的套件，可按 Board 或执行后端筛选。 |
| `ecos test build` | 编译宿主测试程序或构建指定板卡的测试工程。 |
| `ecos test run` | 运行可信宿主程序、模拟固件、只读采集或执行显式双向串口会话，可导出 JUnit XML。 |
| `ecos project list` | 列出可创建的 Example、有效能力需求和兼容 Board。 |
| `ecos project create EXAMPLE` | 从指定 Example 创建外部工程并写入工程元数据。 |
| `ecos project set-board BOARD` | 设置 Board，并用 Board 清单映射覆盖 Target。 |
| `ecos project set-target TARGET` | 设置 Target/SoC，并清空工程的 Board。 |
| `ecos project info` | 只读显示工程选择、有效 profile 和配置/构建状态。 |
| `ecos project set-profile PROFILE` | 验证并修改工程配置 profile。 |
| `ecos board list/describe` | 查询 Board、profile、资源和能力。 |
| `ecos target list/describe` | 查询 Target、ISA/ABI、内存和外设能力。 |
| `ecos component list/describe` | 查询 Component 依赖和公开接口元数据。 |
| `ecos driver list/describe` | 查询公共 Driver 接口与能力要求。 |
| `ecos device list/describe` | 查询外部器件 Driver 及总线依赖。 |
| `ecos schema list/describe/validate` | 离线查询五类清单的 JSON Schema，或校验单个 YAML/JSON 文件。 |
| `ecos validate` | 只读校验并解析 Project、Example、Board、Target 和 Component 清单。 |
| `ecos configure` | 生成统一 resolved project、CMake 和 Kconfig 派生配置。 |
| `ecos menuconfig` | 进入交互式 Kconfig 配置界面。 |
| `ecos build` | 按工程中的 Board/Target 选择 SoC 构建规则并生成固件。 |
| `ecos clean` | 只删除已识别为当前工程的 CMake 构建目录，支持预览。 |
| `ecos doctor` | 只读检查工程、宿主工具、工具链、烧录器和串口。 |
| `ecos flash` | 按 Board 烧录配置写入 `artifacts.json` 声明的固件。 |
| `ecos monitor` | 按 Board 串口配置打开跨平台串口监视器。 |
| `ecos completion SHELL` | 输出指定 Shell 的补全脚本。 |

### 3.2 资源查询

资源类命令统一采用 `<resource> list` 和 `<resource> describe ID`，不得分别发明
`list-boards`、`show-target`、`component-info` 等近似命令。Board 和 Target 在内部是不同
资源；工程选择 Board 后由 Board 清单解析 Target，工程元数据不得保存相互冲突的两份选择。

```bash
ecos board list --format json
ecos board describe starrysky-l3-1 --format json
ecos target describe ysyx-l3-1 --format json
ecos component describe driver-ps2 --format json
ecos driver describe driver-ps2 --format json
ecos device describe device-st7735 --format json
```

五类资源均支持 `list` 和 `describe ID`，默认输出文本，`--format json` 使用第 8 节的统一
envelope。Board 描述包含资源接线、可选 profile 和 Target 能力；Target 描述包含 ISA、ABI、
内存及构建输入；Component、Driver 和 Device 描述包含公开 include、宏定义和依赖。
查询不写入工程或 SDK。

`ecos schema list` 和 `ecos schema describe KIND` 查询 CLI 包内的正式 schema；
`ecos schema validate KIND PATH` 只检查单个清单的结构，不解析跨文件依赖。
`KIND` 是 `board`、`target`、`component`、`example` 或 `sdk`。完整字段、最小样例和典型错误见
[schemas.md](schemas.md)。

## 4. SDK 命令组

### 4.1 注册 SDK

```bash
ecos sdk register PATH [--name NAME] [--kind checkout|release] [--activate] [--replace]
```

| 参数 | 作用 |
| --- | --- |
| `PATH` | SDK checkout 或 release 根目录。 |
| `--name NAME` | 指定注册名；默认由 SDK 清单确定。 |
| `--kind` | 注册类型，默认为 `checkout`。 |
| `--activate` | 注册成功后设为 active SDK。 |
| `--replace` | 替换已有同名注册。 |
| `--format text\|json` | 选择人类可读或机器可读输出。 |

注册只记录并校验路径，不复制 SDK 文件。删除注册也不删除对应目录。

### 4.2 查询和切换

```bash
ecos sdk list [--format text|json]
ecos sdk current [--project PATH] [--sdk SELECTOR] [--format text|json]
ecos sdk use SELECTOR [--format text|json]
ecos sdk pin SELECTOR [--project PATH] [--format text|json]
ecos sdk unregister NAME [--format text|json]
ecos sdk uninstall NAME [--dry-run] [--format text|json]
ecos sdk doctor [--format text|json]
```

`sdk use` 修改用户注册表中的 active 项，不修改 `PATH`。`sdk pin` 写入工程 pin，其优先级
高于 active SDK。`sdk current` 是查询命令，不得修改注册表或工程。
`sdk uninstall` 只接受带有效安装标记、内容摘要未改变的 release 目录；`--dry-run`
仅预览路径和文件数量。checkout、被其他注册项引用的目录和已修改的目录不会被删除。

## 5. 工具链命令组

```bash
ecos toolchain detect [--format text|json]
ecos toolchain status [--prefix PATH] [--custom DIRECTORY] [--format text|json]
ecos toolchain install [--prefix PATH] [--cache-dir PATH] [--archive PATH]
                       [--force] [--dry-run] [--format text|json]
```

| 命令 | 网络访问 | 文件写入 |
| --- | --- | --- |
| `detect` | 否 | 否 |
| `status` | 否 | 否 |
| `install --dry-run` | 否 | 否 |
| `install` | 缓存或本地归档不可用时访问 | 是 |

`--custom` 只检查明确提供的工具链目录。`--archive` 使用本地归档，但仍执行清单要求的
SHA-256 校验。`--force` 允许替换无效安装；正常且匹配的安装默认复用。

`ecos toolchain status --format json` 即使发现工具链缺失也可能正常退出。检查 `data.installation.state` 和 `diagnostics` 判断安装状态。`ecos build` 使用解析出的绝对路径，无需把版本化的 `riscv-none-elf-gcc` 加入全局 `PATH`。CMake 和 Ninja 由安装器单独管理。

```bash
ecos toolchain status --custom /path/to/toolchain
ecos toolchain install --dry-run
ecos toolchain install --archive /path/to/xpack-archive
```

源码 checkout 的默认工具链前缀为 `~/.local/ecos-sdk`，发布版工具链位于对应 SDK 的 `toolchain/`。以当前 `status` 输出为准。安装位置和离线依赖见[安装指南](install.md)，退出码见第 8 节。

## 6. 工程命令组设计

使用以下只读命令查看可创建的工程、有效能力需求和兼容 Board：

```bash
ecos project list [--format text|json]
```

列表从 SDK 的 Example、Component、Board 和 Target 清单实时解析兼容关系。清单损坏或
Example 名称重名时命令明确失败，不生成临时工程或 `.ecos` 派生文件。

源码工作区也会发现 `environments/<名称>/examples/` 下的示例。按照 [AM 使用说明](../environments/README.md) 初始化子模块后，使用 `ecos component describe am-runtime` 查看组件，使用 `ecos project create am-hello --board starrysky-l4-c2` 创建应用。未拉取子模块时，`am-hello` 不在列表中。发布归档不含 AM 源码。

工程创建的正式接口为：

```bash
ecos project create EXAMPLE [--name NAME] [--path DIRECTORY]
                            [--board ID | --target ID] [--profile PROFILE]
                            [--dry-run] [--force] [--format text|json]
```

参数的职责：

| 参数 | 作用 |
| --- | --- |
| `EXAMPLE` | 用作工程初始源码的全局唯一 Example 名称，例如 `hello`。不得包含父级目录。 |
| `--name NAME` | 工程目录名和默认 CMake 工程名；默认使用 Example 名称。 |
| `--path DIRECTORY` | 工程的父目录，默认当前目录。 |
| `--board ID` | 创建时选择 Board，并从 Board 清单派生 Target。 |
| `--target ID` | 创建时只选择 Target/SoC；与 `--board` 互斥。 |
| `--profile PROFILE` | 选择初始配置 profile；Board 可将 profile 映射为 Kconfig 预设。 |
| `--dry-run` | 显示目标路径、Example 和元数据计划，不执行写入。 |
| `--force` | 允许执行明确列出的替换；默认不得覆盖用户源码。 |
| `--format text\|json` | 选择人类可读或机器可读输出。 |

示例：

```bash
ecos project list
ecos project list --format json
ecos project create hello
ecos project create hello --board starrysky-l4-c1
ecos project create hello --name my-app
ecos project create hello --name my-app --path ~/workspace --board starrysky-l4-c1
ecos project create hello --target ysyx-2512-1
ecos --sdk 4.0.0-dev.0 project create hello --name hello-demo
```

创建后可随时切换硬件选择：

```bash
ecos project set-board starrysky-l4-c1
ecos project set-board starrysky-l4-c1 --dry-run --format json
ecos project set-target ysyx-2512-1
ecos project set-profile memory
ecos project info --format json
```

这两个命令使用覆盖语义。`set-board` 将 `board` 写为规范 Board ID，并将 `target`
覆盖为该 Board 清单声明的 Target；`set-target` 将 `target` 写为指定 SoC ID，并将
`board` 清空为 `null`。因此工程元数据不会保留不兼容的 Board 与 Target 组合。
`set-profile` 使用同一解析器校验 Board 允许的 profile；重复设置不会重写工程元数据。
三个 `set-*` 命令均支持 `--dry-run`：先解析候选配置并返回 `changed`，不写工程元数据。
`project info` 通过源码和配置指纹报告 `configured`、`built`，不会修改工程。

`project create` 不提供独立的空工程模式。需要从最小工程开始时使用 `hello`
Example，再在生成的工程中修改应用源码。Example 可以存放在 SDK 内部的分类目录中，
但创建时只使用其清单声明的 `name`，不得携带 `get_start/` 等父级目录。所有 Example
名称必须全局唯一，重名时 CLI 必须明确失败。

已选择硬件的工程可直接构建：

```bash
ecos build
```

`ecos build` 必须重新验证 Board 到 Target 的映射，随后从
`components/soc/<target>/CMakeLists.txt` 加载目标构建规则，并使用 Ninja 生成器。
StarrySky L4C1 当前生成 `build/retrosoc_fw.elf`、`.bin`、`.txt`、`.hex`、`.map`、`.size`
和 `compile_commands.json`；缺少 ELF、BIN、HEX、MAP、size 报告或编译数据库时即使
底层构建命令返回成功也视为失败。

创建工程必须完成以下工作：

1. 解析所选 SDK，但不复制 SDK、BSP 或工具链源码到工程。
2. 复制所选 Example 目录的内容。
3. 写入 `.ecos/project.yml`，保存 schema、Example、Board、Target、profile 和可移植的
   SDK pin。
4. 验证 Board、Target、Component 和 Example 的能力及依赖关系。
5. 仅在 `build/` 或 `.ecos/generated/` 中生成本机派生配置。

当前统一解析器已经接入 `validate`、`configure`、`menuconfig`、`build`、`flash` 和
`monitor`。它负责
校验 Project、Example、Board、Target 和 Component 清单，递归解析 Component 依赖，检查
Board 到 Target 映射、profile、能力、源码、头文件、内存、产物和工具链声明，并产生唯一
的 resolved project model。CMake 不再自行选择 Board、Component 或应用源码。
`ecos validate --format json` 会直接返回该模型的 `graph`：应用、Target 源码与 include、
Component 依赖和最终产物列表；自动化工具无需解析 CMake/Ninja 文件或读取人类日志。

工程元数据不得记录某台主机的 SDK 绝对路径。正式工程应位于 SDK 安装目录之外。

工程创建统一使用 `ecos project create`；旧版 Shell 工程初始化入口已从 3.0 源码树移除。

## 7. 高频工程命令设计

以下已实现命令默认使用当前目录中的工程，同时支持 `--project PATH`，以便 IDE、CI 和 AI
不依赖进程当前目录：

```bash
ecos validate [--project PATH] [--format text|json]
ecos configure [--project PATH] [--dry-run] [--format text|json]
ecos menuconfig [--project PATH]
ecos build [--project PATH] [--clean] [--format text|json]
ecos clean [--project PATH] [--dry-run] [--format text|json]
ecos doctor [--project PATH] [--format text|json]
ecos flash [--project PATH] [--device DIRECTORY] [--tool PATH]
           [--unprotect|--no-unprotect] [--format text|json]
ecos monitor [--project PATH] [--port PORT] [--baudrate RATE]
             [--timeout SECONDS] [--expect TEXT] [--format text|json]
```

`ecos configure` 只写 `.ecos/generated/`，并原子维护以下完整文件集：

- `resolved-project.json`：唯一的已解析工程模型。
- `resolved-project.cmake`、`sdkconfig.cmake`：CMake 输入。
- `Kconfig`、`.config`、`sdkconfig.h`：Kconfig 输入和输出。
- `configuration.fingerprint`：当前解析和 Kconfig 配置指纹。

`ecos menuconfig` 使用 Kconfiglib 的 curses 终端界面，将用户选择持久化到
`.ecos/project.config`，退出界面后自动执行与 `ecos configure` 相同的派生配置生成流程。
该命令必须在交互式终端中运行；Windows 安装包会额外安装 `windows-curses`。

`ecos build` 每次先检查并按需更新上述配置，然后从磁盘重新读取
`resolved-project.json`。构建成功后写入 `build/artifacts.json`，记录 ELF、BIN、HEX 等
文件的路径、大小和 SHA-256，以及架构、ISA、ABI、入口、段布局、SDK、Board、Target、
工具链、源码指纹和配置指纹。`flash` 只接受摘要完整、配置未过期且符合当前 Board 的产物清单，
不会猜测固件文件名。

生成清单前，CLI 校验小端可执行 ELF 的位宽、RVE 与浮点 ABI 标志、入口所在的可执行文件段、
LOAD 的运行和加载地址范围、已导出的栈指针对齐及堆边界。这些检查不能替代实际 ISA 或板级测试。
默认拒绝可写且可执行的 LOAD；仅 C2 可使用独立的 32 KiB `.fcc_exec` 无文件内容段，
起点必须与 16 字节对齐的 `fcc_code_buffer` 一致。它用于 FCC 运行时生成的代码，不可与普通数据混放。

StarrySky L4C1 的 mass-storage provider 在 GNU/Linux、macOS 和 Windows 上由 Python 查找
卷标，也允许 `--device` 显式指定挂载目录。`monitor` 使用 PySerial 发现或打开串口；JSON
模式必须通过 `--timeout` 或 `--expect` 保证命令能够结束。

CH32V103C8T6 声明 `provider: wlink`。此时 `--device` 不适用。工具选择顺序为
`--tool`、`ECOS_WLINK`、Board 的显式 `flash.tool` 路径或自定义命令；Board 未指定工具
或使用默认名称 `wlink` / `wlink.exe` 时，先查受管安装，缺失时才查 `PATH`。已有受管
安装时，仅把其他 wlink 放到 `PATH` 不会覆盖它。

命令会先运行 `wlink status` 检查读保护：若芯片处于保护状态，只有在
`Board.flash.unprotect: true` 或显式 `--unprotect` 时才执行 `wlink unprotect`
（全片擦除）后继续烧录，否则返回配置错误；`--no-unprotect` 可显式拒绝自动解除保护。

Windows 默认受管 wlink 使用 x86 构建，兼容常见的 WCH WDM 驱动；`windows-x86_64`
是主机平台键，不表示默认下载 x64 wlink。收到 `incompatible driver` 时返回
`ECOS_FLASH_DRIVER_INCOMPATIBLE`（退出码 `3`），JSON 诊断的 `suggestion` 和文本输出
会说明 x86 默认路径，以及 x64 wlink 所需的 WinUSB/设备标识设置。CLI 不会自动换工具、
改绑驱动或继续擦写；驱动安装与已安装 CLI 清单的刷新方法见 [install.md](install.md)。

`ecos clean` 只删除经 CMake 缓存确认归属当前工程的 `build/`。没有应用 `CMakeLists.txt` 的工程允许使用解析出的 Target CMake 源目录，同时要求缓存目录和生成配置均指向本工程。无法识别的目录
会保留并报错。`--dry-run` 返回待删除路径，不写入文件。`ecos build --clean` 保留为
兼容入口，使用同一归属检查。清理重建和 GCC 调试源码路径映射见[可重复构建](reproducible-builds.md)。

`ecos doctor` 不修改工程。工程、宿主 CMake/Ninja 或锁定工具链不可用时返回错误；
已声明的烧录器卷或串口暂未连接时返回 warning，允许离线编译开发。

工程命令遵循以下语义：

- `validate` 和其他查询命令无副作用。
- `configure` 生成派生状态，不修改用户维护的应用源码。
- `build` 使用 CMake 和 Ninja，并通过统一 SDK/工具链解析器获得环境。
- `clean` 只能删除已识别工程内的构建产物。
- `flash` 和 `monitor` 不从未校验的工程文本拼接 Shell 命令。
- `flash` 不应隐式启动永久运行的监视器；需要组合时由明确选项或顺序命令完成。

### 7.1 测试套件

```text
ecos test list [--board ID] [--backend host|unicorn|serial|uart-echo|station] [--format text|json]
ecos test build NAME [--board ID] [--backend host|unicorn|serial|uart-echo|station] [--path PARENT]
ecos test build --project DIR [--backend unicorn|serial|uart-echo|station]
ecos test run NAME [--board ID] [--backend host|unicorn] [--timeout SECONDS] [--junit FILE]
ecos test run --project DIR [--backend host|unicorn|serial|uart-echo] [--port PORT] [--timeout SECONDS] [--junit FILE]
ecos test run --project DIR --backend station --port PORT --station FILE --evidence NEW_FILE [--retest-of FILE] [--timeout SECONDS] [--junit FILE]
```

所有子命令都支持 `--format json`。`build` 与 `run` 可加 `--dry-run` 预览，校验选择及现有运行镜像，不创建目录、编译、执行、打开串口或写报告。预演不能确认实际端口或环境依赖是否可用。`NAME` 是在 [Example 清单](schemas.md#example-v1)声明了 `test` 的套件名。`list` 校验清单和能力，支持板卡别名，不检查工位和工具安装状态。`--board` 筛选兼容套件，`supported_boards` 仍列出该套件支持的全部板卡。普通示例不会自动执行。

```sh
ecos test list --board t2-pico
ecos test run test-smoke --backend host --format json
ecos test run test-smoke --board t2-pico --backend unicorn
```

**选择与构建**。传入名称且未指定板卡时默认 `host`，指定 `--board` 或 `--project` 时默认 `unicorn`。名称和 `--project` 二选一。`--project` 沿用现有工程的 Board 和 profile。`test build NAME` 在 `--path` 指向的已有父目录（默认当前目录）中新建同名目录，拒绝覆盖。`test build --project DIR` 重新构建已有固件。`test run NAME` 在临时目录编译并运行，结束后清理。要复用固件，先 `test build`，再 `test run --project DIR`。详见 [test-smoke 示例](../examples/validation/test-smoke/README.md)。

| 后端 | 执行范围 | 条件与限制 |
| --- | --- | --- |
| `host` | 编译应用 C 源码、`components/test/src/test.c`、`components/core/src/error.c`，使用宿主 libc，定义 `ECOS_TEST_HOST=1` | 需要 C11 编译器，`CC` 指定单个可执行文件，否则查找 cc、gcc、clang。读取应用 `include_dirs` 与 `defines`，不自动链接其他 SDK 组件。`run` 即使指定工程也会重新编译。仅执行可信源码 |
| `unicorn` | 将验证过的 RISC-V ELF 装入运行地址，从 `main` 执行，替代 `bsp_console_init` 与 `ecos_stdio_write` | 需要 CLI 所用 Python 可导入 `unicorn`，已验证 2.1.4。最多 1000 万条指令、64 MiB 映射页和位于 `0x50000000` 的独立 64 KiB 栈。应用必须返回并提供相关符号。无复位流程、MMIO 或真实 UART 验证 |
| `serial` | `build` 仅构建固件。`run` 使用 Board 的监视器配置，在整个窗口内只读采集 | `run` 必须显式指定 `--project DIR --backend serial --port PORT`。需自行确认已加载的镜像、端口、复位和接线。无自动烧录、复位命令或身份握手，`device_identity_verified` 为 `false` |
| `uart-echo` | `build` 仅构建。`run` 在专用串口等待 READY，主动发送 START 和 4096 字节图案 | 必须显式指定 `--project DIR --backend uart-echo --port PORT`，先核实镜像、接线及独占端口。详见 [UART 回显规程](../examples/validation/validate-uart-echo/README.md) |
| `station` | 匹配 READY 的版本、工程配置指纹、套件和用例数后发送带新会话号的 START | 仅用于声明该协议的固件。见[工位自检、JSON 示例和复测流程](../examples/validation/station-smoke/README.md) |

`station` 运行时要求 `--station` 为 UTF-8 JSON 对象，必填字符串 `board`（规范 ID）、`asset`（板卡资产号）和 `port`（与 `--port` 相同），可选 `adapter_serial`。该字段启用串口适配器序列号唯一匹配。`--evidence` 指定已有目录中的新 JSON 文件，须与 `--junit` 分开。`--retest-of` 引用同一板型、资产与套件的既有会话文件。`--dry-run` 检查输入和本地制品，不枚举串口。`build_id` 取自 `configuration_fingerprint`，`images` 保存本地制品摘要。`build_id_matched`、`adapter_serial_matched` 和 `device_identity_verified` 独立记录。工位配置错误返回 3，端口、协议或证据写入失败返回 5。证据文件在打开端口前独占创建，记录会话结果，随后才生成 JUnit。

[硬件验证用例](../components/validation/README.md)在构建和执行时都需明确选择声明的后端，例如 `ecos test build validate-timer-irq --board t2-pico --backend serial`。声明了 `observations` 的套件成功时还要逐项匹配首条 CASE 前的 `ECOS_OBS`。UART 二进制载荷单独比较，原始字节以十六进制保存在 JSON 的 `data.echo.capture_hex`。

**基准套件**。`ecos test build coremark --board t2-pico --backend station` 构建[双轮基准](../examples/benchmark/coremark/README.md)。`test run --project` 使用同一工位参数，默认超时 120 秒。两轮均通过后 `data.measurement` 包含原始计时、各项 CRC 和按性能轮复算的每秒迭代数。用例失败返回 1，参考源码或工程配置不符返回 3，主机发现数据矛盾返回 5。`requires_hardware_review` 提醒另行核实物理条件。

**结果**。`--timeout` 对执行或串口采集生效，普通套件默认 10 秒，范围 `(0, 86400]`，不计固件构建。输出最多 64 KiB，按 UTF-8 和完整行解析。每个 `ECOS_TEST CASE` 必须按声明顺序出现一次，唯一的 `ECOS_TEST END` 须与通过、失败、跳过的数量一致。宿主进程或模拟 `main` 的返回值还须与结束行匹配。重复、乱序、超时、截断、错误摘要和过期工程均不会通过。

JSON 的 `data` 包含套件、后端、实际输出和判定，固件附本地制品摘要。`data.result` 是 CLI 的执行判定，`returncode` 为宿主或模拟程序返回值。全跳过时程序可以返回 0，CLI 仍返回 1。`--junit` 写入已有目录下的新 XML 文件，不覆盖已有报告。断言失败记 `failure`，跳过记 `skipped`，执行异常及全跳过另记 `error`。原始输出保存在 `system-out`。测试报告不自动签收硬件。

## 8. 输出与退出码

已实现的 SDK、工具链和工程命令支持：

```bash
ecos sdk list --format json
ecos toolchain status --format json
ecos validate --format json
ecos build --format json
```

JSON 顶层固定包含：

```text
cli_version
schema_version
command
status
data
diagnostics
```

JSON 数据写入标准输出；日志、警告和下载进度写入标准错误。机器模式不得包含颜色控制符。
面向人的文本输出使用统一的 `【ECOS-INFO】`、`【ECOS-WARN】` 和 `【ECOS-ERR】` 前缀。

当前退出码：

| 退出码 | 含义 |
| --- | --- |
| `0` | 命令成功。 |
| `1` | `test run` 有断言失败或全部用例跳过。 |
| `2` | 用法或参数错误。 |
| `3` | SDK、注册表、清单或其他配置错误。 |
| `4` | 不支持的宿主平台或架构。 |
| `5` | 工具链校验、解压、外部程序、测试执行、输出协议或报告写入错误。 |
| `6` | 网络下载错误。 |

未来为能力不匹配或构建失败增加退出码时，必须同时更新 Python 枚举、本文、JSON 契约
测试和 IDE fixture，不能复用已有退出码表达不同语义。

## 9. 自动补全

当前支持：

```bash
ecos completion bash
ecos completion zsh
ecos completion fish
ecos completion powershell
```

安装器会生成四类补全文件，并根据用户选择或检测到的 Shell 配置对应启动文件。补全规则：

- 只能公开状态为“已实现”的 Python 命令。
- 新命令实现时，必须同时补全命令组、子命令、枚举值和常用选项。
- 计划命令和内部测试参数不得出现在用户补全中。
- Bash、Zsh、Fish 和 PowerShell 必须提供等价命令集合。
- Windows CMD 不提供可编程补全，Windows 默认面向 PowerShell。

## 10. 命名与参数规范

新增命令必须遵守：

1. 一级分组使用资源名词单数，例如 `project`、`sdk`、`toolchain`、`board`。
2. 二级子命令使用小写动词，例如 `create`、`list`、`describe`、`install`。
3. 多单词命令或长选项使用 kebab-case，例如 `set-board`、`--dry-run`。
4. 相同语义使用相同名称；查询详情统一使用 `describe`，不混用 `show`、`info` 和
   `inspect`。`project info` 是当前工程汇总视图的特例。
5. 路径使用明确的 `--project`、`--path`、`--prefix` 或 `--cache-dir`，不得用含义不明的
   `--dir`。
6. 布尔开关默认采用安全行为；覆盖、删除、替换必须显式使用 `--force`。
7. 查询和验证命令不得写文件；修改类命令应提供 `--dry-run`。
8. 参数完整时不得强制交互；交互功能必须存在可用于 CI 的非交互形式。
9. 命令不得依赖 Bash、Unix 路径分隔符或 `shell=True`。
10. 用户可见命令和选项使用英文 ASCII；诊断文本可以本地化，但稳定诊断码不能变化。

## 11. 变更和验收规则

增加或修改一个正式命令时，提交必须同时完成：

1. 在 Python CLI 中注册命令、参数和局部 `--help`。
2. 使用统一 `SdkContext` 和公共业务模块，不在参数处理层复制解析逻辑。
3. 增加成功、参数错误、无效状态和 `--dry-run` 测试。
4. 对机器接口增加 JSON envelope、诊断码和退出码契约测试。
5. 更新 Bash、Zsh、Fish、PowerShell 补全及一致性测试。
6. 将本文中的状态从“计划中”改为“已实现”，并补充完整参数说明。
7. 涉及安装或迁移时同步更新 `docs/install.md` 和 [版本管理与发布规则](versioning.md)。

命令只有在实现、帮助、补全、文档和测试一致时，才可以标记为“已实现”。
