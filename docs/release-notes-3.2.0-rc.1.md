# ECOS Embedded SDK 3.2.0-rc.1

这是 3.2 系列的首个候选版。SDK 版本为 `3.2.0-rc.1`，Python CLI 版本为 `3.2.0rc1`，保持 CLI 主版本 3 和 JSON schema 1.0。正式版用户可继续使用 3.1.1。默认在线更新只选择正式发布，试用候选版需要 `--prerelease`。

## 从 3.1.1 开始试用

下载本页的 SDK ZIP 或 tar.gz 和 `SHA256SUMS`，核对文件名与 SHA-256 后再解压。已有受管 CLI 的用户可以在**解压后的新目录**中单独更新 CLI。首次安装整套环境请运行 `python3 tools/install.py`。Windows 可将 `python3` 换为 `python`。

```bash
python3 tools/install.py --cli-only --dry-run --format json
python3 tools/install.py --cli-only
ecos --version
ecos sdk install 3.2.0-rc.1 --prerelease --no-activate
ecos sdk list
```

预览时核对 `host_prefix`。原 CLI 安装在自定义目录时，两次调用都要指定 `--host-prefix DIR`。CLI 升级不会修改全局 SDK 或工程绑定。`--no-activate` 让候选版与原版本并存。已有 ZIP 时，也可将上述安装命令替换为 `ecos sdk install 3.2.0-rc.1 --archive PATH --sha256 HEX --no-activate`，使用实际文件路径和独立核对过的摘要。

## 迁移一个工程

```bash
ecos project migrate 3.2.0-rc.1 --project PATH --dry-run
ecos project migrate 3.2.0-rc.1 --project PATH
ecos validate --project PATH
ecos build --project PATH
```

先提交或备份工程中的手工修改。迁移会重新解析目标 SDK 的组件与板卡要求，更新工程元数据和 pin。需要撤销时运行 `ecos project migrate --rollback --project PATH`，再重新验证、构建。只保存上一次有变更的迁移记录。请保留旧 SDK 及其注册项。迁移后手工改过元数据时，回退会拒绝覆盖。

## 主要改动

- `sdk available`、`sdk install` 与 `sdk update` 支持已校验的在线发布包，指定版本也可从本地 ZIP 安装。下载中断可有限重试，预览显示版本、可用的下载大小和全局选择变化。
- `self update` 独立更新受管 CLI。安装旧 SDK 时默认保护较新的 CLI。强制退出后，可用原前缀执行新版安装器 `--cli-only --dry-run` 检查恢复计划，再去掉 `--dry-run` 执行。
- `sdk list` 和 `sdk doctor` 检查本地注册状态。无效注册或丢失的工程绑定会明确报错。跨版本变更请使用 `project migrate`。
- 卸载会保护 active 版本、已知工程引用和有效回退记录。旧工程或已移动的目录用 `sdk uninstall NAME --project PATH --dry-run` 显式检查。先查看 `data.blocked` 与 `data.blockers`。
- 工程发现和组件解析在单次命令内复用结果，减少重复读盘和增量构建工作。工程校验和构建使用共享的解析逻辑。

## 兼容边界

继续使用现有 3.x 注册表和工程文件格式。新建、绑定和迁移的工程路径保存在本机注册表旁，不扫描整台电脑。旧脚本应先检查卸载预览，切换 active 后再尝试移除旧版。校验摘要用于检查文件完整性。断电或人工修改后，安装器无法安全判定的备份会留待检查。

CH32V103 支持仍为实验性。示例编译通过不能替代硬件验收，RTC 备份域修复仍待实机复测。本次候选版不增加实机验收结论。

详见[安装与升级指南](https://github.com/openecos-projects/embedded-sdk/blob/v3.2.0-rc.1/docs/install.md)、[命令参考](https://github.com/openecos-projects/embedded-sdk/blob/v3.2.0-rc.1/docs/cli.md)和 [v4 兼容性计划](https://github.com/openecos-projects/embedded-sdk/blob/v3.2.0-rc.1/docs/v4-development-plan.md)。
