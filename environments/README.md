# ECOS 可选运行环境

源码工作区的 `environments/<名称>/` 可以提供 `ecos-component.yml` 组件和 `examples/` 下的示例。CLI 按示例名发现工程，只有组件被选中时才参与构建。

## Abstract Machine

AM 适配位于公开的 [ecos-abstract-machine](https://github.com/openecos-projects/ecos-abstract-machine) 子模块。普通 ECOS 工程无需拉取子模块。SDK 发布归档不含此可选模块。在 `4.0-dev` 源码根目录执行以下命令，使用主仓库固定的 AM 提交。

```sh
git submodule update --init -- environments/abstract-machine
mkdir -p testdir
python3 tools/ecos.py --sdk "$PWD" project create am-hello --board starrysky-l4-c2 --path testdir
python3 tools/ecos.py --sdk "$PWD" validate --project testdir/am-hello
python3 tools/ecos.py --sdk "$PWD" configure --project testdir/am-hello
python3 tools/ecos.py --sdk "$PWD" build --project testdir/am-hello
```

预期串口输出为 `Hello from ECOS AM`。首版实现 TRM 和控制台 UART IOE。计时、异常与上下文切换等功能尚未接入，详见子模块 README。
