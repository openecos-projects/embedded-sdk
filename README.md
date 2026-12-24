# ECOS 嵌入式 SDK (ECOS Embedded SDK)

[English](README_EN.md) | 中文

**ECOS 嵌入式 SDK** 面向 ECOS 硬件生态，主要支持 RISC-V 芯片和 StarrySky 开发板，也支持第三方芯片适配。4.x 应用通过公共 Driver、BSP 和 Device 接口使用硬件，CLI 根据工程需求选择 Target 后端，用 Kconfig、CMake、Ninja 和 xPack 工具链构建固件。

参阅 [4.0 架构](docs/architecture/README.md)、[Board 与 Target 对照表](docs/architecture/board-target.md)及 [CL1-2606 无板卡开发](components/soc/cl1-2606/README.md)。源码用户可以按需初始化 [Abstract Machine 子模块](environments/README.md)，普通工程无需下载 AM。

当前分支 `4.0-dev` 使用 SDK `4.0.0-dev.0` 和 CLI `4.0.0.dev0`。查看[硬件支持矩阵](docs/hardware/matrix.md)和 [P0 验收报告](docs/hardware/p0-report.md)，区分可构建示例与实际硬件验证范围。

SDK `3.1.1` 新增实验性 CH32V103 支持。RTC 备份域修复已纳入，实机复测待完成。详见[发布说明](docs/release-notes-3.1.1.md)。
版本与发布规则见 [docs/versioning.md](docs/versioning.md)。

![ECOS Embedded SDK 开发与维护甘特图，覆盖 1.0 至 3.2。3.1 预计维护至 3.2 正式发布，目标窗口为 2027 年 6 月。](docs/images/sdk-roadmap.svg)

---

## 目录
1. [环境依赖与安装](#环境依赖与安装)
2. [标准开发与测试流程 (必读)](#标准开发与测试流程-必读)
3. [第三方组件支持](#第三方组件支持)
4. [分支管理](#分支管理)
5. [致谢](#致谢)

---

### 1. 环境依赖与安装

#### 依赖项
- SDK 锁定的 xPack GNU RISC-V Embedded GCC 15.2.0-1
  (`riscv-none-elf-gcc`，安装脚本按宿主平台下载并校验)
- CMake 3.20 或更高版本（安装脚本锁定 `cmake==3.31.10` 并安装到 SDK 私有目录）
- Ninja（安装脚本锁定 `ninja==1.11.1.4` 并安装到 SDK 私有目录）
- wlink 0.1.3（安装脚本按宿主平台下载并校验，用于 `ecos flash`）
- Python 3.9 或更高版本

#### 快速安装
详细的安装路径、参数、离线安装、多版本和故障排查见
[docs/install.md](docs/install.md)。

在源码根目录运行 Python 安装器。开发模式直接使用当前源码目录，并安装当前宿主对应的 CLI、锁定工具链、CMake/Ninja 和 wlink。
```bash
python3 tools/install.py
```
安装器会读取 `tools/sdk-manifest.json` 中的 SDK `4.0.0-dev.0` 标识，并将源码目录
注册为 active SDK。它会识别 Bash、Zsh、Fish 或 PowerShell，安装对应的 `ecos` 自动
补全，并在该 Shell 的用户启动文件中维护带 `ECOS SDK` 标记的配置块。该配置块会添加
SDK CLI、CMake/Ninja 路径和补全，不会持久设置 `ECOS_SDK_HOME`。安装完成后按输出提示
重新加载配置或打开新终端。可以先用以下命令在不写文件、不联网的情况下检查完整安装计划：
```bash
python3 tools/install.py --dry-run
```

离线安装 xPack 工具链使用 `--archive <path>`，wlink 使用 `--wlink-archive <path>`；
首次安装 Python/CMake/Ninja 依赖仍需 PyPI 或 pip 本地缓存。`--skip-toolchain`
只跳过交叉编译器，`--skip-wlink` 只跳过 wlink；SDK 所需的 Python、CMake 和 Ninja
依赖仍会安装。使用
`--shell bash|zsh|fish|powershell` 可以覆盖自动识别结果，
`--shell-profile <path>` 可以指定启动文件，`--shell none` 可以禁用 Shell 配置。
正式 release 的 `--prefix <path>` 表示版本目录的父目录，安装器会自动追加清单版本号，
例如 `~/ecos-sdks/<sdk_version>`；开发模式不复制 SDK，继续使用当前 checkout。
`--registration-name <name>` 可以指定注册名，`--no-activate` 保留当前全局 active SDK，
`--force` 强制重新部署 SDK、替换同名注册，并在未跳过工具链时重新安装工具链。
`--replace-registration` 和 `--force-toolchain` 可用于只强制对应部分。完整参数见
`python3 tools/install.py --help`。

安装器会在主机级入口目录生成 Python `ecos` 启动器；SDK 源码树不再包含旧版 Shell
命令。帮助和自动补全只公开 4.x Python CLI 命令。
当前公开入口包括 `sdk`、`toolchain`、`project`、资源查询、`schema`、
`validate`、`configure`、`menuconfig`、`build`、`clean`、`doctor`、
`flash`、`monitor` 和 `completion`；完整命令表见
[CLI 文档](docs/cli.md)。

工具链识别、状态检查和安装由 Python `ecos` CLI 统一提供：
```bash
ecos sdk register /path/to/checkout --name dev --activate
ecos sdk list
ecos sdk current
ecos sdk use 4.0.0-dev.0
ecos sdk pin 4.0.0-dev.0 --project /path/to/project
ecos sdk doctor
ecos project list
ecos project create hello --path ~/workspace
ecos toolchain detect
ecos toolchain status
ecos toolchain install
ecos toolchain status --format json
ecos completion bash
ecos completion zsh
ecos completion fish
ecos completion powershell
```

SDK 路径按固定优先级解析：单次命令的全局 `--sdk`、工程 pin、当前路径所属的源码
checkout、兼容变量 `ECOS_SDK_HOME`、注册表 active 项、源码入口 checkout。高优先级配置
存在但无效时会直接报错，不会静默切换到另一个版本。`ecos sdk unregister` 只删除注册
关系，不删除 SDK 文件。

使用 `ecos toolchain install --dry-run` 可以在不联网、不写文件的情况下查看安装计划；
使用 `--archive <path>` 可以导入已离线下载的官方归档。

---

### 2. 标准开发与测试流程 (必读)

4.0 工程由 Python `ecos` CLI 创建和编排，核心构建使用 CMake/Ninja。不要在 SDK
安装目录或 `examples/` 源码中修改应用源码；工程目录应位于 SDK 外部。

#### 步骤 1：创建你的独立工程目录
得益于 `ecos` 命令和环境变量的配置，你可以在电脑的任意位置创建自己的项目。
```bash
# 假设你在自己的开发工作区
cd ~/my_workspace/
```

#### 步骤 2：创建工程
从 SDK Example 创建工程，并在创建时选择 Board：
```bash
ecos project list --format json
ecos project create hello --name my_smoke_test --path ~/my_workspace \
    --board starrysky-l3-1
cd my_smoke_test
```

#### 步骤 3：校验、配置和构建
```bash
ecos validate --project ~/my_workspace/my_smoke_test --format json
ecos configure --project ~/my_workspace/my_smoke_test
ecos build --project ~/my_workspace/my_smoke_test --format json
```
构建产物和 `artifacts.json` 位于工程的 `build/` 目录。切换 Board 时修改工程元数据后
重新执行 `ecos configure` 和 `ecos build`，不需要复制板卡专用应用源码。

CI 的 Ubuntu 全量构建会遍历每个 Board 支持的全部 Example，并上传
`ecos-firmware-matrix-<commit>` 产物。压缩包和其中的 `firmware/` 目录包含按
`<example>-<board>.bin` 命名的固件、`manifest.json` 和 `SHA256SUMS`；清单记录实际
profile、ISA、ABI、大小、摘要以及源码/配置指纹，自动化测试可以据此选择并校验固件。
本地可用同一命令复现：`python tools/ci_host_smoke.py --all-examples --firmware-dir ci-firmware`。

硬件操作使用同一 CLI：

```bash
ecos flash --project ~/my_workspace/my_smoke_test
ecos monitor --project ~/my_workspace/my_smoke_test --port /dev/ttyUSB0
```

#### AI Agent Skill（可选）

SDK 同仓提供标准 [ECOS SDK Skill](.agents/skills/ecos-sdk/SKILL.md)，指导 Agent 查询当前
SDK/板卡能力、使用公共 API、执行适配/构建/排错流程并区分自动化检查与实机验收。
支持显式复制到外部应用工程或用户级 Skill 目录，不随普通 SDK 安装自动启用：

```bash
python3 tools/install_skill.py --project /path/to/app --dry-run
python3 tools/install_skill.py --project /path/to/app
```

客户端发现方式、安全更新、Windows 用法和只读工程检查助手见
[docs/agent-skill.md](docs/agent-skill.md)。Skill 不会自动修改 Agent 设置、SDK 选择或执行烧录。

---

### 3. 第三方组件支持

#### ECOS Core Runtime（错误与日志）
Core Runtime 和 libc 子集是 SDK 4.x 工程的默认组件。Core Runtime 提供统一的 `ECOS_ERR_*` 错误语义和无堆内存日志服务，libc 提供裸机编译所需的内存操作。BSP Console 初始化成功后同时绑定标准输出与日志后端，默认输出 ASCII、CRLF 且不启用 ANSI 颜色。详见[标准输出迁移说明](docs/api/core.md#stdout)。

- **代码使用示例**：
  ```c
  #include "ecos/bsp/console.h"
  #include "ecos/log.h"

  int main(void) {
      ECOS_RETURN_ON_ERROR(bsp_console_init());
      ecos_log_set_level(ECOS_LOG_DEBUG);
      ECOS_LOGI("app", "设备启动成功");
      ECOS_LOGW("app", "检测到异常输入");
      ECOS_LOG_ERR("app", ECOS_ERR_IO, "初始化外设");
      return ECOS_OK;
  }
  ```

  `ECOS_RETURN_ON_ERROR()` 用于向调用者传播错误；需要统一清理时使用
  `ECOS_GOTO_ON_ERROR()`；不可恢复的应用错误可使用 `ECOS_PANIC_ON_ERROR()`
  记录错误后停机。三个宏都只会对结果表达式求值一次。

---

### 4. 分支管理

仓库当前采用“版本分支 + 产品分支”的方式管理长期演进：

- `main`：默认分支
- `1.0`、`2.0`、`3.0`、`3.1`：各次版本系列的维护分支
- `3.2-dev`：3.2 开发分支
- `4.0-dev`：SDK 4.0 功能开发分支
- `starryskypi`：StarrySkyPi 产品线分支

完整规则及 RC / 正式发布步骤见 [docs/versioning.md](docs/versioning.md)。

---

### 5. 致谢
感谢以下开发者对 ECOS 嵌入式 SDK 的代码贡献：

- [XHTimmo](https://github.com/XHTimmo)
- [maksyuki](https://github.com/maksyuki)
- [Krismile233](https://github.com/Krismile233)
- [FINALxxx](https://github.com/FINALxxx)
- 雪泥喵爪
- Ayana nana
- [myyerrol](https://github.com/myyerrol)
