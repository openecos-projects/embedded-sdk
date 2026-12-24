# RTL 验收清单

本页针对 **SDK 源码工作区**。内部测试、仿真脚本与外部 SoC RTL 不随 SDK 发布。以下命令从源码根目录运行，不烧录设备。编译和生成映像属于 V1；Unicorn 启动检查属于 V2；只有使用实际 RTL 和相应模型并记录终态才能判 V3。缺少依赖记 `BLOCKED`。

## CL1-2606：无板卡 ISRAM 预载

### CL1-PREP：准备与检查

- [ ] 记录 SDK、外部 CL1 RTL、testbench 和 EEPROM 模型提交，工具链与 Verilator 版本；保存配置、编译列表及变更。核对 `rv32imc_zicsr_zifencei`、`ilp32`，不使用 A 扩展。
- [ ] 用独立目录构建默认 `rtl_smoke`。仅使用仿真镜像，**禁止用于实板**。不启用 EEPROM 写测试或 PLL 直通开关。

```sh
set -eu
mkdir -p testdir
work=$(mktemp -d testdir/rtl-check.XXXXXX)
app="$work/rtl"
cp -R components/soc/cl1-2606/tests/rtl_smoke "$app"
python3 tools/ecos.py --sdk . validate --project "$app"
python3 tools/ecos.py --sdk . build --project "$app"
python3 tools/hardware_record.py --project "$app" --case CL1-RTL --image bin > "$work/rtl.json"
python3 - "$app/build/retrosoc_fw.bin" "$work/app.mem" <<'PY'
import hashlib, struct, sys
from pathlib import Path
src, dst = map(Path, sys.argv[1:])
raw = src.read_bytes()
if not raw or len(raw) % 4 or len(raw) > 65536 - 4096:
    raise SystemExit('expected a word-aligned ISRAM image with at least 4 KiB left for stack')
dst.write_bytes(''.join(f'{w:08x}\n' for w, in struct.iter_unpack('<I', raw)).encode('ascii'))
print(len(raw) // 4, 'words; mem SHA-256:', hashlib.sha256(dst.read_bytes()).hexdigest())
PY
```

- [ ] 在 `build/artifacts.json`、ELF 和 MAP 核对 `_start = 0x01000000`，`_stack_top = 0x01010000`、至少 4 KiB 栈空间，数据在 `0x01800000` 起的 DSRAM，`_heap_end = 0x01803fe0`。该上界仅用于 `rtl_smoke`，不能让堆覆盖邮箱。确认 `.ecos/generated/sdkconfig.h` 为 ISRAM、24 MHz。
- [ ] 对照 [CL1 Target 的 RTL 条件](../../components/soc/cl1-2606/README.md#rtl-测试条件)，使用外部 `run/verilator_cl1_soc_tb_isram.sh` 的 FULL 配置。设置 `CL1_I2C_EEPROM_MODEL_ON_LITE`、`CL1_NO_FLASH_PAD_MODEL`；编译列表以 `run/i2c_eeprom_model/eeprom/at24c64_verilator_model.sv` **替换** `run/at24c64_stub.sv`，不能共存。`MEM_FILE` 使用 `app.mem` 的绝对路径，确认每行对应从 ISRAM 基址开始的一个小端 32 位字。

### CL1-RTL：启动与终态

建议在编译完成后为仿真设置 300 秒墙钟上限，按宿主性能在运行前确认并记录周期上限。复位前记录初始邮箱，禁止将上次残留的成功码当成本次结果。至少做两次完整复位和重新预载。

| 观察点 | 通过条件 |
| --- | --- |
| 复位及内存 | PC 从 ISRAM 入口取指，完成 `.data` 搬运和 BSS 清零；`RESULT` 本轮写入 `0x13579bdf`。 |
| CPU 与计时 | `misa = 0x40001104`，CPU 查询 24 MHz、CLINT 6 MHz；四个 Timer 延时后 `mtime` 低字增量至少 240。 |
| GPIO / PLIC | GPIO 方向和电平正确；非法参数及占用冲突返回预期错误；移除回调后可继续运行。 |
| UART / SSI | UART1 7E2 内部回环收到 `Z`，UART0 发 `ok\n`。SSI 的分频、帧宽、片选、FIFO 边界检查通过。UART 文本并非最终 PASS。 |
| I2C / Timer3 | `0x56` NACK、`0x57` ACK；默认不写 EEPROM。Timer3 回调使 `count == 3`（一次回调加 3，不是三次中断），完成注销。 |
| 结果邮箱 | `0x01803ff0` 本轮最终写入 `0x5a5ac0de`，无仿真器错误。`0xdeadc0de` 为失败；读取 `0x01803fec` 对应同一提交 `smoke.c` 的检查行。 |

若超时或陷入异常，保留最后 PC、两处邮箱、异常 CSR、时钟和 IRQ 波形，按最后一次检查定位。上述结果不覆盖 Flash 取指、动态 PLL 切换、真实 UART 引脚、SDRAM 或 SD 卡读写。

### 其余无板卡用例

| 工程 | 单独验收的内容 |
| --- | --- |
| `driver_smoke` | 默认 Flash XIP `0x20000000`，另建副本测试 ISRAM。检查 `.isram.text`、Timer0/PLIC、串口 `PASS\r\n` 与最终成功码；不是 `rtl_smoke` 的 `ok\n`。 |
| `ip_smoke` | 固定本轮外设模型、DMA 路径和目标缓冲区；按源码逐个核对返回码及数据，不以初始化代替传输。 |
| `pll_smoke` / `pll_sweep` | 需要可响应 N/OD 的时钟模型及可恢复的参考时钟。正常切换、故障回退、扫频分项记录；直通时钟不能验证真实锁定。 |

## L5：YSYX-2611 / ECOS_SoC2609

- [ ] 核对外部 `ECOS_SoC2609` revision、filelist、PSRAM 和 PLL 模型；准备 Verilator、C++ 编译器和 make。参考 [Target 说明](../../components/soc/ysyx-2611/README.md)。以下先构建 HEX，随后在具备 RTL 条件的宿主运行。

```sh
set -eu
mkdir -p testdir
work=$(mktemp -d testdir/l5-check.XXXXXX)
app="$work/ysyx-2611-smoke"
python3 tools/ecos.py --sdk . project create ysyx-2611-smoke --board starrysky-l5 --path "$work"
python3 tools/ecos.py --sdk . build --project "$app"
python3 tools/hardware_record.py --project "$app" --case L5-RTL --image hex > "$work/l5.json"
```

```sh
python3 components/soc/ysyx-2611/tests/run_verilator.py \
  --soc-root "${SOC_ROOT:?set SOC_ROOT}" --core 0 \
  --firmware "$app/build/retrosoc_fw.hex" --build-dir "$work/verilator"
```

- [ ] 先测 core 0、25 MHz bypass，再加 `--pll` 单独测 100 MHz；其他 core 逐个另记。脚本构建超时 600 秒，执行超时 300 秒。需同时满足退出码 0、`[TB][SDK2609] PASS` 且 core 和 pll 参数匹配；保留 `build.log`、`run-core*-pll*.log`。
- [ ] 说明 UART0 的时钟配置与实际解码率；25 MHz 下标称 115200，实际约 111607 baud。不能将测试平台提供的回环或 SPI 响应装置作为实板连接证据。旧提交的仿真记录不能替代本次记录。
