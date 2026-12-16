# SDK 3.x 版本管理与发布规则

## 1. 分支与发布标签

| 用途 | 命名 | 当前示例 |
| --- | --- | --- |
| 次版本维护 | `主版本.次版本` | `1.0`、`2.0`、`3.0`、`3.1` |
| 次版本开发 | `主版本.次版本-dev` | `3.2-dev` |
| 正式发布 | `v主版本.次版本.补丁号` | `v3.1.1` |

`main` 是默认分支。`3.1` 已纳入正式版 `v3.1.1`，`3.2-dev` 从该标签分出。
原 `v3.0`、`v3.1` 分支现分别名为 `3.0`、`3.1`。发布标签不可移动。
CI 检查推送到 `main`、`3.0`、`3.1`、`3.2-dev` 的提交和以这些分支为目标的 PR。
发布工作流由 `v*` 标签触发。

## 2. SDK 与 CLI 版本

本次候选版为 SDK `3.2.0-rc.1`、CLI `3.2.0rc1`，清单通道为 `release`。发布标签为 `v3.2.0-rc.1`。参见[候选版说明](release-notes-3.2.0-rc.1.md)。

SDK 版本和通道以 `tools/sdk-manifest.json` 为准。`3.2-dev` 当前使用 `development` 通道，SDK 的 SemVer 为
`3.2.0-dev.0`。Python CLI 使用 PEP 440，对应写法为 `3.2.0.dev0`，
`tools/ecos_cli/pyproject.toml` 和 `tools/ecos_cli/src/ecos_cli/__init__.py` 中的版本须一致。
新增向后兼容的 Target、Board 或公共 API 时递增次版本，兼容修复递增补丁版本。

3.x 更新只比较同一主版本内的发布包。SDK 使用 SemVer 排序，受管 CLI 单独读取包版本和输出 schema。正式版和 RC 仍使用 `release` 通道，RC 通过预发布标记区分。3.1.1 的发布包及标签保持不变。

改变工程锁定格式、版本选择优先级或发布信任要求的提案见 [v4 开发计划](v4-development-plan.md)。

### 原 `3.0.1` 基线与历史复现

删除的只是本地及远端分支引用，不是代码或提交。原分支末端为
`59bcb7733ffd1af1cf1a5913eaf174e22778eed1`，可从 `3.1` 的祖先历史定位。
[Windows 实机清单](ch32v103-windows-test-checklist.md) 保留当时的分支名称、命令、提交号
和结果，不把旧记录改写为新版本已验收。

旧清单中的 `git switch 3.0.1`、`git pull origin 3.0.1` 和 `clone --branch 3.0.1`
不再适用于已撤销的分支。当前开发使用 `3.2-dev`；如需复现清单原始适配代码，可在干净
checkout 中按固定提交进入 detached HEAD：

```bash
git fetch origin 3.1
git switch --detach adf5293dae197fbcce6c364fe3232ebd4a710c89
```

如需 RTC 修复后的原分支末端代码，改用 `git switch --detach 59bcb77`；它包含修复，
但不代表修复后的 RTC 实机复测已经通过。完成历史检查后使用 `git switch 3.2-dev`
回到当前开发线。

## 3. 开发验证与证据边界

所有本地编译工程和产物必须放在 `testdir/` 下，配置使用无头命令，不运行交互式
`menuconfig`。测试应使用隔离的 `ECOS_SDK_REGISTRY`，不要为了通过测试改写用户全局
active SDK、工程 pin 或工具链配置。

在源码仓库运行 `python3 tools/run_cli_tests.py`，也可追加测试模块名。该入口为测试子进程分配独立的用户目录、SDK 注册表、主机前缀和 BSP 路径。本地隔离环境缺少编译器时会跳过依赖项，CI 在同一临时环境安装并验证交叉工具链。

版本迁移至少检查以下内容。

- CLI 完整回归、SDK manifest / schema 校验，以及 Python 包版本一致性；
- CH32V103 的全部兼容示例创建、无头构建、ELF / ISA / ABI / 容量契约；
- 发布路径完整性，确认 CH32 Target/Board、公共 Driver/HAL、示例、Skill 与其显式
  安装器进入 SDK 包，用户 BSP、测试工程和内部资料不进入制品；
- 开发通道不能作为正式版本发布，RC / 正式标签必须与清单精确匹配；
- 在临时仓库内预演 SDK 归档、摘要、SBOM 和归档安装器检查，不在真实开发分支上创建
  “测试发布”标签，也不把预演制品当作正式交付。

本机旧注册项可能仍记录 `3.0.0`，切换分支后显式路径选择也会因身份不一致而报错。
这是安全检查，不是版本解析失败；手动刷新方式见
[安装指南：从旧开发版本切换](install.md#切换开发分支时刷新注册信息)。

CH32 第一阶段范围保持关闭；本次版本迁移**不增加实机验收结论**。
[Windows 实机清单](ch32v103-windows-test-checklist.md) 仍是 `3.0.1` 阶段的历史证据：

- 编译、CI、ELF 检查、寄存器模型、初始化 smoke 和硬件测量是不同证据；
- RTC 备份域修复已进入基线，但 `rtc-counter` 修复后的实机复测仍待完成；
- DMA/Flash/PWR/USB 的 smoke 结果不等于传输、擦写、低功耗或枚举验收；
- 不宣称 CAN、DMA2、TouchKey、I2C2、ADC2、TIM3/TIM4、完整 HSE/PLL 切换、USB class
  或外设集成 DMA API 已受支持；标准 SPI 继续使用 `hal/spi`、`drivers/spi`。

## 4. 候选版流程

在 `3.2-dev` 通过回归并完成候选范围评审后，再创建候选分支：

```bash
git switch -c release/3.2.0-rc.1 3.2-dev
```

同步候选身份：

```json
"sdk_version": "3.2.0-rc.1",
"channel": "release"
```

若同步 CLI 包版本，两处设置为 PEP 440 的 `3.2.0rc1`；兼容 major 和 schema 不变。
提交候选清单前完成回归、文档和包内容检查，再创建标签：

```bash
git add tools/sdk-manifest.json tools/ecos_cli/pyproject.toml \
  tools/ecos_cli/src/ecos_cli/__init__.py
# 同时提交经过评审的当前版本文档更新，不使用 git add . 混入本地资料。
git commit -m "chore(release): prepare v3.2.0-rc.1"
git tag -a v3.2.0-rc.1 -m "Release v3.2.0-rc.1"
python3 tools/release.py --tag v3.2.0-rc.1 --ref v3.2.0-rc.1 \
  --output-dir testdir/release-3.2.0-rc.1
# 仅在评审和验证完成后发布：
git push -u origin release/3.2.0-rc.1
git push origin v3.2.0-rc.1
```

发布脚本从标签指向的已提交文件打包；工作区未提交修改不会进入归档。候选通道也必须
是 `release`，GitHub 工作流会因标签含 `-` 而标记 prerelease。

## 5. 正式发布与维护（本次不执行）

RC / 硬件范围评审通过后，在候选发布线上把 SDK 身份改为 `3.2.0`，保持
`channel: release`，同步 CLI 包两处为 `3.2.0`，更新当前安装示例及发布说明。
不要把未完成的硬件测试改标为通过。

```bash
git add tools/sdk-manifest.json tools/ecos_cli/pyproject.toml \
  tools/ecos_cli/src/ecos_cli/__init__.py
# 同时提交经过评审的当前版本文档和发布说明。
git commit -m "chore(release): prepare v3.2.0"
git tag -a v3.2.0 -m "Release v3.2.0"
python3 tools/release.py --tag v3.2.0 --ref v3.2.0 \
  --output-dir testdir/release-3.2.0
(cd testdir/release-3.2.0 && sha256sum -c SHA256SUMS)
git push origin HEAD
git push origin v3.2.0
```

发布的必要条件：

1. 标签去掉 `v` 后与 `sdk_version` 完全一致，且 `channel` 为 `release`。
2. `--ref` 必须解析为标签指向的提交。
3. `.github/workflows/release.yml` 的宿主 / SDK 矩阵、测试、归档安装与代表固件构建通过。
4. 制品包括 `.tar.gz`、`.zip`、SPDX 2.3 `.spdx.json`、`SHA256SUMS`，并关联 Artifact
   Attestation。已有同版本制品摘要不同时拒绝替换。

正式发布后才建立维护分支，并补充其 CI 分支触发配置：

```bash
git switch -c 3.2 v3.2.0
git push -u origin 3.2
```

`3.2-dev` 后续继续开发时重新使用 `development` 通道和下一开发版本，不移动任何已发布标签。
