# 可选运行环境

SDK 通过 `layout.environments` 查找可选组件和 `environments/<名称>/examples/` 中的示例。组件依赖仍由 `ecos-component.yml` 描述。示例使用全局唯一的 `name` 创建工程，模板应自包含，避免符号链接。未初始化的 AM 子模块没有可发现的资源。

## AM 启动路径

```text
Target Startup → main(void) → bsp_console_init() → am_main("") → halt(code)
```

`am-hello` 通过应用级 `defines` 将应用源码中的 `main` 编译成 `am_main`。`am-runtime` 保留 SDK 入口并调用 AM 程序。普通 `hello` 没有此定义，也无需链接 AM。

## 链接脚本堆区所有权

SDK 清单的 `build.exclusive_heap_components` 列出需要独占链接脚本堆区的组件。CLI 按实际依赖图确定 `build.exclusive_heap_owner`，包含间接依赖。未选中时该值为 `null`，同时选中多个所有者时配置失败。

选中 `am-runtime` 后，配置头定义 `ECOS_LINKER_HEAP_EXCLUSIVE`。AM 的 `Area heap` 独占 `[_heap_start, _heap_end)`。T1 Pico 和 T2 Pico 启动时跳过该片内池，SDK 也拒绝把与该区间重叠的内存注册到任一区。没有其他片内池时 `ecos_heap_malloc()` 返回 `NULL`。独立 SDRAM 池仍按板级配置注册，可通过 `ecos_heap_alloc(ECOS_HEAP_ZONE_EXTERNAL, size)` 申请。

## 支持范围

- 从 [初始化和构建步骤](../../environments/README.md) 开始。源码工作区支持 L4C1、L4C2、L4C3、L5、T1 Pico 和 T2 Pico 的 `am-hello` 构建。发布归档保留使用说明，不打包 AM 子模块。
- 首版提供 TRM、控制台 UART IOE 和 Klib 部分宏。Timer CONFIG 报告不可用。CTE、VME、MPE 和完整 Klib 尚未接入。
- 模拟测试从 L4 ELF 的 `main` 开始，替换 BSP 串口调用。实板需另行确认启动、串口物理收发和退出状态。

更新子模块时，在主仓库核对子模块提交可从[公开仓库](https://github.com/openecos-projects/ecos-abstract-machine)获取，并分别验证未初始化、已初始化和发布归档三个场景。
