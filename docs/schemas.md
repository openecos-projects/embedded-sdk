# ECOS 4.0 资源清单 schema

Board、Target、Component、Example 和 SDK 清单使用随 Python CLI 离线分发的 JSON Schema。
原始契约分别是 [Board v2](../tools/ecos_cli/src/ecos_cli/resources/schemas/board.schema.json)、
[Target v1](../tools/ecos_cli/src/ecos_cli/resources/schemas/target.schema.json)、
[Component v1](../tools/ecos_cli/src/ecos_cli/resources/schemas/component.schema.json) 和
[Example v1](../tools/ecos_cli/src/ecos_cli/resources/schemas/example.schema.json)，以及
[SDK v1](../tools/ecos_cli/src/ecos_cli/resources/schemas/sdk.schema.json)。

```bash
ecos schema list --format json
ecos schema describe board --format json
ecos schema validate board boards/StarrySkyL3_1/ecos-board.yml --format json
```

`schema validate` 只检查单个 YAML/JSON 文件的结构、字段类型和取值范围；
`ecos validate --project PATH` 还检查文件是否存在、Board 到 Target 的映射、依赖、
能力和构建输入。四种清单的 `schema` 数字是清单格式版本，CLI 输出 envelope 的
`schema_version` 是机器接口版本，两者含义不同。未知字段会被拒绝；Board 中自定义
逻辑资源可以扩展，但必须是带 `driver` 的映射。

## Board v2

最小结构合法样例：

```yaml
schema: 2
id: demo-board
target: demo-soc
```

| 字段 | 含义 |
| --- | --- |
| `schema`, `id`, `target` | 必填；分别是格式版本、稳定 Board ID、Target ID。 |
| `name`, `aliases`, `category`, `arch` | 展示名、别名、产品分类和可选架构声明。 |
| `build.default_profile`, `build.profiles`, `build.components` | 默认 profile、profile 的 Kconfig 预设、板级构建单元 ID。 |
| `resources` | 逻辑资源映射；`console`、`gpio-demo`、`led`、`button`、`qspi-bus`、`soft-spi-bus`、`display` 等有专门字段约束。 |
| `kconfig.board` | Board 使用的板级 Kconfig 路径。 |
| `flash` | 显式烧录方式、固件类型及参数；`provider: mass-storage` 使用 `volume_label` 等字段，`provider: wlink` 使用 `chip`、`tool`、`unprotect`、`erase`。不声明时不自动推测。 |
| `monitor` | 串口参数（`baudrate`、可选的 `vid`/`pid`/`serial_number`）。 |
| `debug` | 可选 `cppdbg` 适配器、已运行调试服务器的 `server_address` 和入口暂停设置。 |

`flash.artifact` 选择 `artifacts.json` 中的产物，默认 `bin`。`wlink` provider 的
`chip` 是必填的芯片族（例如 `CH32V103`），`tool` 默认 `wlink`（优先使用 SDK
安装器安装的受管版本，其次查找 `PATH`），`unprotect` 和 `erase` 分别默认
`false` 和 `true`；`unprotect` 会全片擦除受保护的芯片。

典型错误：删除 `target` 后执行 `ecos schema validate board PATH --format json`，
返回 `ECOS_SCHEMA_INVALID`，`field` 为 `/`，错误信息指出缺少 `target`。

`soft-spi-bus` 资源要求 `driver: soft-spi`、`chip_select`、`clock`、`mosi`、`miso`
四个 `{controller, pin}` GPIO 对象（pin 为 0 到 31），以及 0 到 3 的 `mode`。
配置阶段会把它生成为 `ECOS_BOARD_SOFT_SPI_*` 宏；四个引脚重复时，工程解析阶段拒绝该 Board。

## Target v1

最小结构合法样例：

```yaml
schema: 1
id: demo-soc
arch: riscv
cpu:
  march: rv32imac
  abi: ilp32
```

| 字段 | 含义 |
| --- | --- |
| `schema`, `id`, `arch`, `cpu.march`, `cpu.abi` | 必填；Target 身份和编译器 ISA/ABI。 |
| `name`, `description` | 展示名和说明。 |
| `toolchain` | 可选 `id`、`release`、`prefix`、`triple`，必须与 SDK 锁定的工具链一致。 |
| `memory` | 内存区域的 `origin`、`size` 和可选 `attributes`；大小可用 K/M 后缀。 |
| `capabilities` | Target 提供的硬件能力 ID。 |
| `debug` | Target 默认调试服务器连接；Board 的 `debug` 可覆盖它。 |
| `build` | CMake、toolchain、linker、Kconfig、源码、include、能力源码和输出类型。 |

`build.linker_script`、`build.startup`、`build.loader` 可引用 `components/soc/`
内的共享文件，路径相对 Target 目录解析。`build.cmake_inputs` 是可选的文件路径列表，
使用相同的路径边界。将 CMake 引入的共享构建规则、固件输出脚本列在这里，CLI
会将文件内容纳入工程指纹。CMake 仍需通过 `include()` 或 `LINK_DEPENDS` 声明依赖。

完整工程校验还要求 Target 目录下存在 `CMakeLists.txt` 和 `toolchain.cmake`；
上面的最小样例只说明 schema 结构。典型错误：删除 `cpu.abi`，校验返回
`ECOS_SCHEMA_INVALID`，`field` 为 `/cpu`。

## Component v1

最小结构合法样例：

```yaml
schema: 1
id: driver-demo
```

| 字段 | 含义 |
| --- | --- |
| `schema`, `id` | 必填；格式版本和稳定构建单元 ID。 |
| `name`, `cmake_target` | 展示名和公开 CMake target，例如 `ecos::driver::demo`。 |
| `sources`, `include_dirs`, `defines` | 源码、公开头文件目录和编译宏。 |
| `dependencies`, `private_dependencies` | 向使用方传播的依赖和仅实现内部使用的依赖。 |
| `requires` | Target 或 Board 必须提供的能力；不是链接依赖。 |
| `optional_requires` | 可选的 Target 能力列表。只在选中该组件且 Target 声明相应能力时选择后端。缺失时不排除板卡，与 `requires` 不得重叠。 |

典型错误：把 `cmake_target` 写成 `demo-driver`，校验返回 `ECOS_SCHEMA_INVALID`，
`field` 为 `/cmake_target`。依赖环、重复 ID 和公开 CMake target 冲突由工程解析器检查。

## Example v1

最小结构合法样例：

```yaml
schema: 1
name: hello
sources:
  - main.c
```

| 字段 | 含义 |
| --- | --- |
| `schema`, `name`, `sources` | 必填；格式版本、稳定 Example 名和非空源码列表。 |
| `include_dirs`, `defines` | 应用头文件目录和编译宏。 |
| `requires` | 运行所需逻辑资源或 Target 能力，例如 `console`、`display`。 |
| `components` | 应用需要的构建单元 ID。 |
| `unsupported_boards` | 显式排除的 Board ID。 |
| `test` | 可选的自动化测试契约。声明后，`components` 必须包含 `test`。 |

测试套件沿用 Example 名称和现有板级能力筛选。`cases` 为非空且名称唯一的有序列表，名称使用字母、数字、点、下划线或连字符，以字母或数字开头。`backends` 从 `host`、`unicorn`、`serial`、`uart-echo`、`station` 选择至少一项，不能重复。`serial` 只读。`uart-echo` 和 `station` 用于专用双向测试固件，会发送数据。声明 `station` 时配置头额外定义字符串 `ECOS_STATION_BUILD_ID`，内容为本次工程配置指纹。工位协议 v1 用带序号的 DATA 报告各用例，暂不支持同时声明 `observations`。可选 `observations` 为非空有序列表，元素遵循用例名的字符规则。成功时主机按顺序逐条比对第一条 CASE 之前的 `ECOS_OBS <元素>`，漏报、多报或错序均不通过。仅声明能满足相应[执行约定](cli.md#71-测试套件)的后端。

可选 `test.benchmark: coremark` 启用[双轮基准校验](../examples/benchmark/coremark/README.md)。须显式引入 `coremark` 组件，`backends` 为 `[station]`，`cases` 为 `[performance, validation]`。`ecos test` 还检查参考源码摘要，`defines` 必须包含一个 `ECOS_COREMARK_ITERATIONS=N`，N 是无前导零的十进制整数，范围 1 至 2147483647。

```yaml
schema: 1
name: test-smoke
sources: [main.c]
components: [test]
requires: [console]
test:
  cases: [runtime_errors, overlapping_copy]
  backends: [host, unicorn, serial]
```

典型错误：`sources: main.c` 不是列表，校验返回 `ECOS_SCHEMA_INVALID`，
`field` 为 `/sources`，`actual` 是 `main.c`，`expected` 是 `array`。

## SDK v1

最小结构合法样例：

```json
{
  "schema_version": 1,
  "sdk_id": "ecos-embedded-sdk",
  "sdk_version": "4.0.0-dev.0",
  "channel": "development",
  "cli_compatibility": {"major": 4, "schema_version": "1.0"},
  "layout": {
    "boards": "boards", "components": "components", "drivers": "drivers",
    "devices": "devices", "docs": "docs", "examples": "examples",
    "arch": "arch", "hal": "hal", "cli": "tools/ecos_cli/src"
  },
  "toolchain": {"id": "xpack-riscv-none-elf-gcc", "release": "15.2.0-1"}
}
```

| 字段 | 含义 |
| --- | --- |
| `schema_version`, `sdk_id`, `sdk_version`, `channel` | 必填；清单格式、SDK 身份、版本和开发/发布通道。 |
| `cli_compatibility` | 必填；可使用的 CLI 主版本和机器接口 schema 版本。 |
| `layout` | 八类必填资源根路径，允许声明其他资源目录。 |
| `layout.arch` | 可选。架构组件根目录，当前提供 [arch-riscv](../arch/riscv/README.md)。新增此项的 SDK 需将对应目录纳入发布包。 |
| `layout.environments` | 可选。声明后该目录必须存在。各子目录可提供 Component 清单和 `examples/` 示例，名称在 SDK 内全局解析。 |
| `toolchain` | 必填；默认锁定的工具链 ID 和 Release。 |
| `build.core_components` | 可选；每个工程默认加入的构建单元 ID。 |
| `build.exclusive_heap_components` | 可选，独占链接脚本堆区的组件 ID 列表。仅实际选中时生效，含间接依赖。多个所有者冲突时配置失败。 |
| `build.kconfig` | 可选；4.0 工程共享的构建 Kconfig 文件，相对 SDK 根目录；声明后必须存在且进入发布包。 |
| `release.paths`, `release.exclude` | 发布通道必填的部署文件范围和可选排除路径。 |

`ecos schema validate sdk tools/sdk-manifest.json --format json` 检查结构；
SDK 注册和加载时还检查 CLI 兼容性、相对路径安全性及发布范围。
典型错误：把 `cli_compatibility.major` 设成 `true` 会返回
`ECOS_SCHEMA_INVALID`，`field` 为 `/cli_compatibility/major`，期望值为 `integer`。
