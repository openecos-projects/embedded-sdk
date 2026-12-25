# SDK 4.x 版本管理与发布规则

## 1. 分支与发布标签

| 用途 | 命名 | 当前示例 |
| --- | --- | --- |
| 次版本维护 | `主版本.次版本` | `1.0`、`2.0`、`3.0`、`3.1` |
| 次版本开发 | `主版本.次版本-dev` | `4.0-dev` |
| 正式发布 | `v主版本.次版本.补丁号` | `v3.1.1` |

`main` 是默认分支。`3.1` 已纳入正式版 `v3.1.1`，当前开发分支为 `4.0-dev`。
原 `v3.0`、`v3.1` 分支现分别名为 `3.0`、`3.1`。发布标签不可移动。
CI 检查推送到 `main`、`3.0`、`3.1`、`3.2-dev`、`4.0-dev` 的提交和以这些分支为目标的 PR。
发布工作流由 `v*` 标签触发。

## 2. SDK 与 CLI 版本

SDK 版本和通道以 `tools/sdk-manifest.json` 为准。开发版使用 SemVer，例如
`4.0.0-dev.0`。Python CLI 使用 PEP 440，对应写法为 `4.0.0.dev0`，
`tools/ecos_cli/pyproject.toml` 和 `tools/ecos_cli/src/ecos_cli/__init__.py` 中的版本须一致。
新增向后兼容的 Target、Board 或公共 API 时递增次版本，兼容修复递增补丁版本。

### 历史资料

旧版手册和实测记录按原版本存档。复现时使用文中指定的代码、板号和工具，4.x 的验收流程见[开发手册](hardware/development-guide-v4.md)。

- [3.1.0 发布说明](https://github.com/openecos-projects/embedded-sdk/blob/v3.1.0/docs/release-notes-3.1.0.md) · [3.1.1 发布说明](https://github.com/openecos-projects/embedded-sdk/blob/v3.1.1/docs/release-notes-3.1.1.md)
- [3.0 人工验收清单](https://github.com/openecos-projects/embedded-sdk/blob/v3.1.1/docs/sdk-3.0-manual-validation.md) · [CH32V103 Windows 实测原始记录](https://github.com/openecos-projects/embedded-sdk/blob/v3.1.1/docs/ch32v103-windows-test-checklist.md)
- [1.0 至 3.2 的历史路线图](https://github.com/openecos-projects/embedded-sdk/blob/e69851b7b4a19d7629078c7096bcf6bfd8385bce/docs/images/sdk-roadmap.svg)

原 `3.0.1` 分支末端为 `59bcb7733ffd1af1cf1a5913eaf174e22778eed1`，可从 `3.1` 的祖先历史定位。

旧清单中的 `git switch 3.0.1`、`git pull origin 3.0.1` 和 `clone --branch 3.0.1`
不再适用于已撤销的分支。当前开发使用 `4.0-dev`；如需复现清单原始适配代码，可在干净
checkout 中按固定提交进入 detached HEAD：

```bash
git fetch origin 3.1
git switch --detach adf5293dae197fbcce6c364fe3232ebd4a710c89
```

如需 RTC 修复后的原分支末端代码，改用 `git switch --detach 59bcb77`；它包含修复，
但不代表修复后的 RTC 实机复测已经通过。完成历史检查后使用 `git switch 4.0-dev`
回到当前开发线。

## 3. 开发验证与证据边界

硬件声明变更后运行 `python3 tools/hardware_matrix.py --check`。按[证据等级](hardware/validation.md)分别记录每个子项；复测基线见 [P0-17 证据索引](hardware/p0-17.md)，不得用旧报告替代新版本签收。

所有本地编译工程和产物必须放在 `testdir/` 下，配置使用无头命令，不运行交互式
`menuconfig`。测试应使用隔离的 `ECOS_SDK_REGISTRY`，不要为了通过测试改写用户全局
active SDK、工程 pin 或工具链配置。

版本迁移至少检查：

- CLI 完整回归、SDK manifest / schema 校验，以及 Python 包版本一致性；
- L4C1、L4C2、L4C3 的共享 HAL、独立 RNG、镜像布局及链接测试；
- CL1-2606 的五个无板卡工程和两种启动入口，参阅 [Target 文档](../components/soc/cl1-2606/README.md)；
- 未拉取 AM 时构建普通 `hello`，初始化公开子模块后分别构建 `hello` 和 `am-hello`。发布归档保留 `environments/README.md` 并排除 `environments/abstract-machine`；
- Ubuntu x64 通过 `python tools/ci_host_smoke.py --all-examples` 构建已发现的全部兼容组合，含 RV64、AM 和 CH32V103。CH32V103 结果并入 `ci-report.json` 与固件矩阵。示例编译出现未审核警告即失败；仅允许通过 ELF 校验的 C2 FCC 专用执行段警告；
- 发布路径完整性，确认 CH32 Target/Board、公共 Driver/HAL、示例、Skill 与其显式
  安装器进入 SDK 包，用户 BSP、测试工程和内部资料不进入制品；
- 开发通道不能作为正式版本发布，RC / 正式标签必须与清单精确匹配；
- 在临时仓库内预演 SDK 归档、摘要、SBOM 和归档安装器检查，不在真实开发分支上创建
  “测试发布”标签，也不把预演制品当作正式交付。

本机旧注册项可能仍记录 `3.0.0`，切换分支后显式路径选择也会因身份不一致而报错。
这是安全检查，不是版本解析失败；手动刷新方式见
[安装指南：从旧开发版本切换](install.md#切换开发分支时刷新注册信息)。

### 发布前人工复核

- 在隔离环境核对发布包安装、并存版本选择、离线校验失败与中断恢复。确认已有版本和用户工程保持完整。
- VS Code 扩展检查工作区信任、多根工程目录隔离、任务取消与调试器所用 ELF 和工具链。
- 核对 SBOM、许可证、固件摘要和 CI 实际执行的宿主。归档各平台报告和待测项。

[CH32V103C8T6](../boards/CH32V103C8T6/README.md) 仍属实验性适配。历史测试的覆盖边界如下。

- 编译、CI、ELF 检查、寄存器模型、初始化 smoke 和硬件测量是不同证据；
- RTC 备份域修复已进入基线，但 `rtc-counter` 修复后的实机复测仍待完成；
- DMA/Flash/PWR/USB 的 smoke 结果不等于传输、擦写、低功耗或枚举验收；
- 不宣称 CAN、DMA2、TouchKey、I2C2、ADC2、TIM3/TIM4、完整 HSE/PLL 切换、USB class
  或外设集成 DMA API 已受支持；标准 SPI 继续使用 `hal/spi`、`drivers/spi`。

## 4. 后续 RC 流程（本次不执行）

在 `4.0-dev` 通过回归并完成候选范围评审后，再创建候选分支：

```bash
git switch -c release/4.0.0-rc.1 4.0-dev
```

同步候选身份：

```json
"sdk_version": "4.0.0-rc.1",
"channel": "release"
```

若同步 CLI 包版本，两处设置为 PEP 440 的 `4.0.0rc1`；兼容 major 和 schema 不变。
提交候选清单前完成回归、文档和包内容检查，再创建标签：

```bash
git add tools/sdk-manifest.json tools/ecos_cli/pyproject.toml \
  tools/ecos_cli/src/ecos_cli/__init__.py
# 同时提交经过评审的当前版本文档更新，不使用 git add . 混入本地资料。
git commit -m "chore(release): prepare v4.0.0-rc.1"
git tag -a v4.0.0-rc.1 -m "Release v4.0.0-rc.1"
python3 tools/release.py --tag v4.0.0-rc.1 --ref v4.0.0-rc.1 \
  --output-dir testdir/release-4.0.0-rc.1
# 仅在评审和验证完成后发布：
git push -u origin release/4.0.0-rc.1
git push origin v4.0.0-rc.1
```

发布脚本从标签指向的已提交文件打包；工作区未提交修改不会进入归档。候选通道也必须
是 `release`，GitHub 工作流会因标签含 `-` 而标记 prerelease。

## 5. 正式发布与维护（本次不执行）

RC / 硬件范围评审通过后，在候选发布线上把 SDK 身份改为 `4.0.0`，保持
`channel: release`，同步 CLI 包两处为 `4.0.0`，更新当前安装示例及发布说明。
不要把未完成的硬件测试改标为通过。

```bash
git add tools/sdk-manifest.json tools/ecos_cli/pyproject.toml \
  tools/ecos_cli/src/ecos_cli/__init__.py
# 同时提交经过评审的当前版本文档和发布说明。
git commit -m "chore(release): prepare v4.0.0"
git tag -a v4.0.0 -m "Release v4.0.0"
python3 tools/release.py --tag v4.0.0 --ref v4.0.0 \
  --output-dir testdir/release-4.0.0
(cd testdir/release-4.0.0 && sha256sum -c SHA256SUMS)
git push origin HEAD
git push origin v4.0.0
```

发布的必要条件：

1. 标签去掉 `v` 后与 `sdk_version` 完全一致，且 `channel` 为 `release`。
2. `--ref` 必须解析为标签指向的提交。
3. `.github/workflows/release.yml` 的宿主 / SDK 矩阵、测试、归档安装与代表固件构建通过。
4. 制品包括 `.tar.gz`、`.zip`、SPDX 2.3 `.spdx.json`、`SHA256SUMS`，并关联 Artifact
   Attestation。已有同版本制品摘要不同时拒绝替换。

正式发布后才建立维护分支，并补充其 CI 分支触发配置：

```bash
git switch -c 4.0 v4.0.0
git push -u origin 4.0
```

`4.0-dev` 后续继续开发时重新使用 `development` 通道和下一开发版本，不移动任何已发布标签。
