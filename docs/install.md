# ECOS SDK 3.x 安装与升级指南

`3.2-dev` 的 SDK 为 `3.2.0-dev.0`，CLI 为 `3.2.0.dev0`。安装器按 `tools/sdk-manifest.json` 选择模式。开发通道直接注册源码目录，`3.1.1` 等正式包安装到独立版本目录。版本与发布规则见
[versioning.md](versioning.md)。

## 从 3.1.1 升级 CLI，保留原有 SDK

先从 [GitHub Releases](https://github.com/openecos-projects/embedded-sdk/releases) 下载目标 3.2 版本的 SDK 包和 `SHA256SUMS`。Linux 可用 `sha256sum`，macOS 可用 `shasum -a 256`，Windows 可用 PowerShell 的 `Get-FileHash -Algorithm SHA256` 核对归档摘要。解压后进入**新包**根目录，在已有 `ecos` 的终端运行以下命令。Windows 上可用 `python` 代替 `python3`。

```bash
ecos --version
ecos sdk current --format json
python3 tools/install.py --cli-only --dry-run --format json
python3 tools/install.py --cli-only
ecos --version
ecos sdk current --format json
```

核对预览中 `data.host_prefix` 和 `data.host_cli.launcher` 是否指向旧安装。自定义主机目录需要在两次调用中都加 `--host-prefix DIR`。该模式只处理 CLI、启动器、补全和私有 Python 依赖，可以复用验证通过的依赖。缺失或不匹配时需要 pip 包源或缓存。它不改 SDK 注册和工程绑定，也不配置 Shell、CMake、Ninja、wlink 或交叉工具链。请勿与 `--no-activate` 或 SDK 安装选项混用。新机器需要完整安装，请看第 2 节。

如果升级期间进程被强制终止，在同一新包中用原主机前缀重跑以上安装器预览。若 `data.host_cli.recovery_pending` 为真，正式执行会先核验并恢复原文件，再继续升级。遇到文件被手动改动、备份损坏或锁被占用时，保留 `.ecos-cli-recovery`，先处理错误提示。强制退出后可能留有未发布的临时目录，不会按名称批量清理。

## 1. 开发 checkout

在仓库根目录执行：

```bash
python3 tools/install.py --dry-run --format json
python3 tools/install.py --mode development --registration-name dev32
ecos sdk current
```

开发模式把 checkout 注册为 `checkout`，源码修改立即生效。安装器还会在用户级目录安装
Python `ecos` 启动器、CLI 依赖、CMake、Ninja、wlink、Shell 补全，以及缺失时的锁定工具链。
`--dry-run` 不写文件也不访问网络。使用 `--skip-toolchain` 可暂缓交叉编译器安装；随后运行
`ecos toolchain install`。使用 `--skip-wlink` 可暂缓 wlink 烧录工具安装。

要注册另一个 checkout 而不运行安装器，可执行：

```bash
ecos sdk register /path/to/checkout --name dev --kind checkout --activate
```

### 切换开发分支时刷新注册信息

同一路径切到 `3.2-dev` 后，注册项和工程 pin 中保存的旧身份不会自动更新。
如果出现 `no longer matches registration` 或 pin 身份不一致，先核对当前清单和
`ecos sdk list`，不要关闭校验或把正式 `3.0.0` 安装重命名为开发版本。
先运行上面的安装器以获得新版 CLI。若旧注册名确实指向当前源码，显式刷新该项，预览工程变更后再迁移。若要保留原工程的可构建环境，先在独立目录保留旧版及其注册项。

```bash
ecos sdk register /path/to/checkout --name dev --kind checkout --replace --activate
ecos project migrate dev --project /path/to/project --dry-run
ecos project migrate dev --project /path/to/project
```

这里 `dev` 必须替换为该 checkout 的实际旧注册名；只有确认其路径正确后才使用
`--replace`。需要同时保留不同开发线时，使用独立 checkout / worktree 和不同注册名，
不要让旧工程 pin 随同一路径的分支切换而漂移。安装器 `--replace-registration`
同样需要显式选择，不会自动修改已有工程 pin。

### 共享 CLI 的安装计划

`python3 tools/install.py --dry-run --format json` 的 `data.host_cli` 显示主机目录、现有和随包 CLI 版本，以及 `action`。首次安装为 `install`，同版本为 `refresh`，较新版本为 `upgrade`。安装旧 SDK 时默认 `keep`，只有显式指定 `--allow-cli-downgrade` 才会 `downgrade`。已安装 CLI 时，`--no-activate` 保持当前 CLI 和全局 SDK，不能与允许降级同时使用。CLI 主版本或输出 schema 不兼容时请用独立的 `--host-prefix`。

安装器暂存受管 CLI 文件，替换或最终注册失败时尝试恢复。CMake、Ninja、wlink 和交叉工具链独立安装，不随 CLI 回退。首次安装和修复依赖仍使用安装器。旧版安装器没有这些保护，已有最新版 CLI 时请用下面的 `sdk install` 安装旧版 SDK。

## 2. 正式 release

发布制品须由匹配 `tools/sdk-manifest.json` 中 `sdk_version` 的 Git tag 生成，清单
`channel` 必须为 `release`。发布脚本只打包清单 `release.paths` 声明的 SDK 路径，并排除
`release.exclude` 列出的用户 BSP、测试和开发目录；未声明的工作树文件不会进入制品。

发布脚本同时生成归档对应的 SPDX 2.3 文件清单和锁定主机依赖清单
`ecos-embedded-sdk-<version>.spdx.json`。新版打包工具另生成 `ecos-embedded-sdk-<version>.cli.json`，其中记录 CLI 版本、schema、SDK 版本与 ZIP 摘要。`SHA256SUMS` 覆盖两种归档和随附的 JSON 文件。
SBOM 中未完成审查的许可证标为 `NOASSERTION`，正式发布前仍需核对第三方许可证。

解压发布制品后，在其根目录执行：

```bash
python3 tools/install.py --dry-run
python3 tools/install.py
ecos sdk current
ecos toolchain status
```

release 模式把声明的 SDK 文件先复制到同一文件系统的 staging 目录，计算文件摘要，
校验后一次性激活 `<sdk_version>` 目录。同版本内容一致时复用已有安装；内容不同或旧
安装没有有效标记时拒绝覆盖，`--force` 也不会改写已有版本内容。其他 SDK 版本不会受影响。

默认正式版本目录：

| 平台 | 版本目录 |
| --- | --- |
| GNU/Linux | `${XDG_DATA_HOME:-~/.local/share}/ecos/sdk/<sdk_version>/` |
| macOS | `~/Library/Application Support/ECOS/SDKs/<sdk_version>/` |
| Windows | `%LOCALAPPDATA%\ECOS\SDKs\<sdk_version>\` |

`--prefix PATH` 指定版本目录的父目录，安装器仍会追加清单中的版本号。
`--mode development|release` 可明确选择模式；`--mode auto` 是默认值，按清单通道
选择。开发清单不能通过 `--mode release` 安装为正式版本。

## 3. 主机工具与用户数据

全局 `ecos` CLI 不绑定某个 SDK 版本。GNU/Linux 和 macOS 默认入口是
`~/.local/bin/ecos`，Windows 默认入口是 `%LOCALAPPDATA%\ECOS\bin\ecos.cmd`。
CLI 包、Python 依赖、CMake、Ninja、wlink 和补全安装在主机级目录；切换 active SDK 只修改
注册表，不重写 `PATH`。可通过 `--host-prefix PATH` 指定主机工具前缀。

交叉编译器按 `<toolchain-id>/<release>/<host>` 共享安装：

| 平台 | 默认工具链根目录 |
| --- | --- |
| GNU/Linux | `${XDG_DATA_HOME:-~/.local/share}/ecos/toolchains/` |
| macOS | `~/Library/Application Support/ECOS/toolchains/` |
| Windows | `%LOCALAPPDATA%\ECOS\toolchains\` |

当前 SDK 锁定 xPack GNU RISC-V Embedded GCC `15.2.0-1`，编译器命令前缀是
`riscv-none-elf-`。`ecos build` 通过工具链状态解析绝对路径，不要求把交叉编译器加入
全局 `PATH`。下载缓存独立于安装目录；清理缓存不会删除已安装工具链。

wlink 同样按 `<release>/<host>` 安装在主机级目录：

| 平台 | 默认 wlink 根目录 |
| --- | --- |
| GNU/Linux | `~/.local/lib/ecos/tools/wlink/` |
| macOS | `~/.local/lib/ecos/tools/wlink/` |
| Windows | `%LOCALAPPDATA%\ECOS\lib\ecos\tools\wlink\` |

当前锁定 wlink `0.1.3`。`ecos flash` 默认使用该受管安装；`--tool PATH` 或
`ECOS_WLINK` 可覆盖。当前 pin 提供 `linux-x86_64`、`macos-arm64` 和
`windows-x86_64` 资产；其他宿主会跳过 wlink 安装，需要手动提供可执行文件。

Windows 的默认受管资产现在是
`wlink-v0.1.3-win-x86.zip`。它使用原生 WCH 驱动路径，适配常见的
WCH-Link WDM 驱动 `WCHLink_A64`，因此普通 Windows WCH-Link 安装不需要改设备标识或
切换调试接口驱动。x86 wlink 可以在 Windows x64 上正常运行；这里的
`windows-x86_64` 是主机平台键，不表示下载 x64 wlink。

如果旧版本已经安装了 Windows x64 受管 wlink，请用修复后的 SDK checkout 执行一次：

```powershell
python tools/install.py --force --skip-toolchain --shell none
```

`--force` 会用默认 x86 资产替换同版本旧安装。若不能替换现有安装，可先执行
`python tools/install.py --skip-wlink --shell none`，删除旧的受管 wlink 目录后再运行
安装器。保留发行包文件和自定义工具的用户也可以继续显式指定：

```powershell
ecos flash --tool C:\tools\wlink-x86\wlink.exe
# 或在当前 PowerShell 会话设置
$env:ECOS_WLINK = "C:\tools\wlink-x86\wlink.exe"
ecos flash
```

x64 wlink 仍可从 [wlink v0.1.3 release](https://github.com/ch32-rs/wlink/releases/tag/v0.1.3)
手动下载，但它使用 nusb/WinUSB 后端，需要通过其他工具修改 WCH-Link 调试设备标识
或绑定 WinUSB（复合设备还需正确的 USBCCGP 父驱动）。给 x64 程序补
`CH375DLL64.dll` 不能解决驱动不兼容问题。改绑调试接口可能影响 WCH-LinkUtility/MRS，
请不要替换串口接口驱动。

遇到 `incompatible driver is installed for this interface` 时，CLI 返回配置诊断
`ECOS_FLASH_DRIVER_INCOMPATIBLE`，不会自动换工具、重绑驱动或继续擦写。

用户 BSP 存在版本目录之外：

| 平台 | 默认用户 BSP 目录 |
| --- | --- |
| GNU/Linux | `${XDG_DATA_HOME:-~/.local/share}/ecos/boards/UserBSP/` |
| macOS | `~/Library/Application Support/ECOS/boards/UserBSP/` |
| Windows | `%LOCALAPPDATA%\ECOS\boards\UserBSP\` |

从旧安装升级时，安装器会把版本目录中原有的 `boards/UserBSP` 文件复制到该目录；同名
内容冲突时停止，不覆盖用户文件。CLI 在 SDK Board 目录和用户 BSP 目录中发现板卡与
组件。`ECOS_USER_BSP_ROOT` 可覆盖用户 BSP 路径，安装与 CLI 运行时须使用相同值。

主机级 `share/ecos/cli-launch.json` 记录 Python 可执行文件和 `bin/ecos` 脚本路径，
供 VS Code 等客户端在 Windows 上以参数数组、无 Shell 的方式启动 CLI。

## 4. 依赖与离线安装

需要 Python 3.9 或更高版本以及可运行的 `python -m pip`。安装器把锁定的
`PyYAML`、JSON Schema、Kconfiglib、PySerial、CMake 和 Ninja 安装到主机级私有目录；首次安装这些
wheel 时需要 PyPI 或已有的 pip 缓存。Windows 另需 `windows-curses`。

工具链覆盖 GNU/Linux x86_64/arm64、macOS x86_64/arm64 和 Windows x86_64。
使用已取得的官方归档可跳过工具链下载，但仍会验证 SHA-256、宿主和编译器身份：

```bash
python3 tools/install.py --archive /path/to/xpack-archive.tar.gz
ecos toolchain detect
ecos toolchain status --format json
```

`--archive` 只影响交叉工具链，不提供 Python wheel。若只想先配置 SDK 和主机工具：

```bash
python3 tools/install.py --skip-toolchain
ecos toolchain install
```

wlink 也可离线安装或暂缓：

```bash
python3 tools/install.py --wlink-archive /path/to/wlink-v0.1.3-linux-x64.tar.gz
python3 tools/install.py --skip-wlink
```

`--skip-wlink` 之后可设置 `ECOS_WLINK` 或 `--tool` 指向手动准备的 wlink。

### 更新已安装 CLI 的内置清单

全局 `ecos` 使用主机级安装中的 Python 包和工具链清单；修改 SDK checkout 中的 JSON
不会自动更新该副本。更新到修复 CH32V103 ISA/ABI 声明的代码后，应从此 checkout
重跑安装器以刷新 CLI（PowerShell 将 `python3` 换为 `python`）：

```bash
python3 tools/install.py --skip-toolchain --skip-wlink --shell none
```

该命令仍会检查/安装主机 Python、CMake/Ninja 依赖并注册 SDK；不会重装交叉工具链和
wlink，也不修改 Shell 配置。若有同名 SDK 注册冲突，确认目标 checkout 后添加
`--replace-registration`。不要只修改已安装目录里的 JSON 作为长期修复。

## 5. 注册表与多版本

默认注册表为 GNU/Linux `${XDG_CONFIG_HOME:-~/.config}/ecos/sdks.json`、macOS
`~/Library/Application Support/ECOS/sdks.json`、Windows `%APPDATA%\ECOS\sdks.json`。
`--registry PATH` 可在安装时覆盖该路径；CLI 使用 `ECOS_SDK_REGISTRY` 环境变量。
注册表采用带 schema 版本的 JSON、锁文件和原子替换。

```bash
ecos sdk list
ecos sdk current
ecos sdk use 3.1.1
ecos sdk pin 3.1.1 --project /path/to/project
ecos sdk doctor
```

`unregister` 只移除注册关系，不删除 checkout 或正式安装目录。SDK 选择优先级为单次
`--sdk`、项目 pin、`ECOS_SDK_HOME` 兼容变量、active 注册项、源码入口 checkout。
高优先级选择无效时会明确失败，不回退到另一个版本。`ECOS_SDK_HOME` 不应持久写入
Shell 启动文件。

从旧 `~/.local/ecos-sdk` 安装迁移时，同名注册可能仍指向旧目录。先运行
`python3 tools/install.py --dry-run --format json` 查看冲突；`--replace-registration`
只替换注册关系，`--force` 还会强制重装主机依赖和工具链，但不会覆盖不同内容的正式
SDK 版本目录。旧目录不会自动删除。

### 只升级 SDK，保留旧工程

以下命令需要 3.2 CLI。旧版用户先按页首步骤升级 CLI。源码用户也可以用 `python3 tools/ecos.py` 代替 `ecos` 试用 SDK 管理和工程迁移。

```bash
ecos sdk available
ecos sdk install 3.1.1 --no-activate
ecos sdk update --check --format json
ecos sdk update --dry-run
ecos sdk update
ecos sdk current --project /path/to/project
```

`sdk update` 比较全局 active 与最新的 3.x 正式包，只向前更新。没有 active 时可安装最新正式包。若 active 已是 3.2 开发版，较低的 3.1.1 不会触发更新。需要指定版本可用 `sdk install VERSION`。默认激活新注册项，可加 `--no-activate`。用 `sdk use NAME` 切回仍已注册的旧版本。默认更新不改工程 pin，也不安装或替换共享 CLI、Python 依赖和交叉工具链。

预览中 `active_before` 和 `active_after` 表示安装前后全局选择，`archive_size` 为可用时的 ZIP 字节数。文本模式显示进度，JSON 模式只输出结构化结果。可重试的网络中断最多尝试三次。同一命令内，已知总长度的 ZIP 可以续传。服务器忽略 Range 时重新下载整包，分段范围不符时停止。不会跨命令保留下载片段。摘要失败或磁盘空间不足时停止。解决问题后重跑原命令即可复用内容一致的已安装 SDK。

默认使用官方 GitHub Releases 的 ZIP 和 `SHA256SUMS`，校验内容完整性，两者来自同一发布源，尚无独立签名验证。在线预览会查询发布列表。离线时从可信渠道取得 ZIP 和对应的 64 位十六进制 SHA-256，使用 `ecos sdk install 3.1.1 --archive /path/to/package.zip --sha256 HEX`，将 `HEX` 替换为真实摘要。已有同版本安装时，在线预览会校验现有目录与安装清单是否一致。离线预览会在临时目录中校验包，并根据正式安装的文件选择规则比对已有目录。

### 同时升级 SDK 和受管 CLI

从 3.1.1 或 RC1 首次切换到含这些选项的 CLI 时，先按页首步骤从新包执行 `--cli-only`，以便更新启动器与私有 Python 依赖。以下命令适用于已支持 `--with-cli` 的受管 CLI。

```bash
ecos sdk update --check --with-cli --project /path/to/project
ecos sdk update --dry-run --with-cli --format json
ecos sdk update --with-cli
```

预览时检查默认 SDK、当前 CLI 和指定工程的实际选择，省略 `--project` 时检查当前目录。预览不写入工程。工程绑定不会随全局版本改变，未绑定工程可能跟随默认版本。要验证工程兼容性，请另做迁移预览。

实际执行复用一次下载并通过校验的 ZIP。SDK 与 CLI 分别比较版本，只升级需要更新的部分。`--no-activate` 保留默认 SDK，加了 `--with-cli` 时仍允许升级 CLI。若新 CLI 依赖或启动器要求变化，请从新包运行 `tools/install.py --cli-only`。升级过程会在独立进程验证入口、版本和私有依赖。健康检查或注册写入失败时恢复原 CLI 并撤销本次新增的未注册 SDK。

可选环境变量 `ECOS_SDK_MIRROR` 指定 HTTPS 镜像根地址。例如设为 `https://mirror.example.org/ecos` 时，ZIP 路径为 `/ecos/vVERSION/ecos-embedded-sdk-VERSION.zip`。请替换为实际提供相同文件的镜像，不要在地址中放入凭据、查询参数或片段。镜像只允许同源 HTTPS 重定向。版本列表、CLI 元数据和摘要仍从 GitHub 官方仓库获取。离线环境请使用上文的本地 ZIP 和摘要。

### 升级一个工程或撤销迁移

```bash
ecos project migrate 3.1.1 --project /path/to/project --dry-run
ecos project migrate 3.1.1 --project /path/to/project
ecos validate --project /path/to/project
```

迁移预览会列出组件、工具链要求、板卡 profile 与直接声明的 Kconfig 输入变化，以及旧 SDK 是否仍可解析。预览不执行配置脚本或编译。

如果工程使用 SDK 内的 CMake 入口，切换和回退前可能需要清理旧构建目录。遇到提示时，先在当前 SDK 下运行 `ecos clean --project /path/to/project --dry-run` 核对路径，再去掉 `--dry-run` 执行，或另存整个 `build/` 目录后重试。

迁移只更新工程 SDK 元数据和 pin。保留旧版 SDK 和注册项以便恢复。需要撤销时执行 `ecos project migrate --rollback --project /path/to/project`。迁移或回退后重新配置及构建。备份与保护条件见[命令参考](cli.md#6-工程命令组设计)。

### 单独更新受管 CLI

```bash
ecos self update --check
ecos self update --dry-run
ecos self update
```

检查与预览优先下载 `SHA256SUMS` 和 `.cli.json`，核对元数据及对应 ZIP 的摘要记录。旧版发布缺少 `.cli.json` 时下载完整归档。已有元数据校验失败时停止。实际升级始终下载并校验完整 ZIP，重新检查 CLI 版本和兼容性。只升级当前运行的受管 CLI，保留 SDK 注册和工程选择。源码入口和 pip 安装不支持原地自更新。

检查时如报告 `recovery-pending`，优先按提示使用原主机目录和新包的 `--cli-only` 修复中断的安装。若启动器已经不可用，直接按页首步骤恢复。成功升级后可离线恢复保留的上一版 CLI。

```bash
ecos self update --rollback --dry-run
ecos self update --rollback
ecos --version
```

只保留最近一次升级的回退副本，位于主机前缀的 `.ecos-cli-rollback`，成功回退后消耗。当前文件或备份被改动时会拒绝覆盖。此操作不切换默认 SDK、不改工程，也不恢复独立安装的编译器。要切换全局 SDK 使用 `ecos sdk use NAME`，要撤销工程迁移使用 `ecos project migrate --rollback`。兼容边界与后续格式变更见 [v4 开发计划](v4-development-plan.md)。

## 6. Shell 与补全

安装器识别 Bash、Zsh、Fish、PowerShell，在对应的用户启动文件中维护
`# >>> ECOS SDK >>>` 与 `# <<< ECOS SDK <<<` 标记块。它加入主机级 `ecos`、
CMake、Ninja 路径，并加载补全；不把某个版本的 SDK 或工具链目录加入全局 `PATH`。

```bash
python3 tools/install.py --shell zsh
python3 tools/install.py --shell bash --shell-profile /path/to/bashrc
python3 tools/install.py --shell none
ecos completion bash
```

安装结束后打开新终端，或重新加载对应启动文件。`--shell none` 不修改启动文件。

## 7. 可选 Agent Skill

SDK 自带 `.agents/skills/ecos-sdk/`，普通安装器不自动修改任何 Agent 设置。
在 SDK 外的应用工程中使用时，可单独选择项目级、用户级或客户端自定义 Skill 目录：

```bash
python3 tools/install_skill.py --project /path/to/app --dry-run
python3 tools/install_skill.py --project /path/to/app
# 用户级是显式 opt-in：python3 tools/install_skill.py --user
```

Windows 使用 `python`。脚本离线运行，拒绝覆盖未受管或已被用户修改的同名 Skill；
更新需显式 `--update`，不支持强制清除用户改动。安装 Skill 不会选择/切换 SDK，也不会
自动构建或烧录。客户端发现、维护和只读诊断助手详见 [agent-skill.md](agent-skill.md)。

## 8. 验证与移除

```bash
ecos sdk current --format json
ecos sdk doctor --format json
ecos toolchain status --format json
ecos doctor --project /path/to/project --format json
```

移除正式版本前先用 `ecos sdk list --details` 检查受管文件逻辑大小、工程引用和卸载限制。源码目录或无法验证的版本不统计大小。旧工程和移动过的工程可追加 `--project PATH`，支持多次指定。若目标是 active，先用 `ecos sdk use NAME` 选择要保留的版本。运行预览并确认 `data.blocked` 为假后再卸载。

```bash
ecos sdk uninstall 3.1.1 --dry-run --format json
ecos sdk uninstall 3.1.1
```

从 3.2 开始，创建、绑定或迁移已注册 SDK 的工程时，CLI 会在注册表旁的 `sdks.json.projects.json` 记录本机工程路径。自定义注册表时使用注册表文件名加 `.projects.json`。卸载会重新读取索引里的路径、当前工程及其迁移回退记录。它不会扫描磁盘。旧工程或移动过的工程应在预览和卸载时都加 `--project PATH`，可多次指定。

当前 active、仍有工程绑定、工程回退需要或工程状态无法确认时，默认阻止卸载。先迁移相关工程，并保留回退需要的版本。只有确认接受工程或回退暂时失效时才使用 `--allow-pinned`。该选项无法绕过 active、其他注册项、目录和内容完整性检查。卸载只移除受管 release 目录及对应注册项，保留 checkout、用户 BSP、共享工具链、下载缓存和其他版本。

机器模式的成功退出码为 `0`；用法、配置、能力不匹配、外部工具及网络错误分别使用
`2`、`3`、`4`、`5`、`6`。自动化程序应读取 `--format json` 的 `status`、`data` 和
`diagnostics`。
