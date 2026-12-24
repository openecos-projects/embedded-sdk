import importlib.util
import json
import os
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path


SOURCE_ROOT = Path(__file__).parents[1] / "src"
SDK_ROOT = Path(__file__).parents[3]
sys.path.insert(0, str(SOURCE_ROOT))

from ecos_cli import dependencies, toolchain  # noqa: E402
from ecos_cli.cli import ExitCode, main  # noqa: E402


REQUIRED_TOOLS = (
    "cmake",
    "ninja",
)


def host_tool_is_ready(name: str) -> bool:
    spec = next(
        item
        for item in dependencies.HOST_TOOL_DEPENDENCIES
        if item["name"] == name
    )
    return bool(
        dependencies.managed_host_tool(
            dependencies.host_dependency_root(SDK_ROOT), name
        )
        or shutil.which(spec["executable"])
    )


def sdk_toolchain_is_ready() -> bool:
    try:
        manifest = toolchain.load_manifest()
        host = toolchain.detect_host()
        status = toolchain.compatible_installation_status(
            manifest,
            toolchain.default_prefix(),
            host,
            legacy_roots=(toolchain.legacy_prefix(),),
        )
    except toolchain.ToolchainError:
        return False
    return status["state"] == "installed"


@unittest.skipUnless(
    all(host_tool_is_ready(tool) for tool in REQUIRED_TOOLS)
    and sdk_toolchain_is_ready()
    and importlib.util.find_spec("kconfiglib") is not None,
    "SDK Python/CMake/Ninja dependencies or the SDK toolchain is not installed",
)
class StarrySkyL4C1BuildTest(unittest.TestCase):
    def test_build_rejects_stale_native_inputs_and_outputs(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "hello"
            output = StringIO()

            def run(*args):
                output.seek(0)
                output.truncate()
                with redirect_stdout(output), redirect_stderr(output):
                    rc = main(["--sdk", str(SDK_ROOT), *args, "--format", "json"])
                self.assertEqual(rc, ExitCode.OK, output.getvalue())
                return json.loads(output.getvalue())["data"]

            def build():
                data = run("build", "--project", str(root))
                return Path(data["outputs"]["bin"]).read_bytes()

            def built():
                return run("project", "info", "--project", str(root))["built"]

            def edit(path, old, new):
                stat = path.stat()
                content = path.read_bytes()
                self.assertIn(old, content)
                path.write_bytes(content.replace(old, new))
                os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))

            run("project", "create", "hello", "--path", directory, "--board", "starrysky-l4-c1")
            source = root / "main.c"
            source.write_bytes(
                b'#include "message.def"\n' +
                source.read_bytes().replace(b'"Hello, World!"', b'"Hello, " WORD "!"')
            )
            # One transitive header with a non-standard extension, and one
            # included CMake fragment not declared in the project manifest.
            header = root / "message.def"
            header.write_text('#include "word.value"\n', encoding="utf-8")
            value = root / "word.value"
            value.write_text('#define WORD "World"\n', encoding="utf-8")
            fragment = root / "extra.cmake"
            fragment.write_text("# first\n", encoding="utf-8")
            with (root / "CMakeLists.txt").open("a", encoding="utf-8") as file:
                file.write('\ninclude("${CMAKE_CURRENT_LIST_DIR}/extra.cmake")\n')

            first = build()
            self.assertNotIn(root.as_posix().encode(), first)
            self.assertIn(b"project/main.c", first)
            self.assertTrue(built())
            stable = [root / "build" / p for p in ("artifacts.json", "compile_commands.json")]
            stamps = [p.stat().st_mtime_ns for p in stable]
            self.assertEqual(build(), first)
            self.assertEqual([p.stat().st_mtime_ns for p in stable], stamps)

            edit(source, b"Hello, ", b"Howdy, ")
            self.assertFalse(built())
            second = build()
            self.assertNotEqual(second, first)
            output_bin = root / "build" / "retrosoc_fw.bin"
            output_bin.write_bytes(first)
            self.assertFalse(built())
            self.assertEqual(build(), second)
            self.assertTrue(built())

            edit(value, b"World", b"Earth")
            self.assertFalse(built())
            third = build()
            self.assertNotEqual(third, second)
            edit(header, b'#include "word.value"', b'#define WORD "Third"')
            self.assertFalse(built())
            self.assertNotEqual(build(), third)
            self.assertTrue(built())
            edit(fragment, b"first", b"other")
            self.assertFalse(built())
            build()
            self.assertTrue(built())

    def test_hello_size_optimized_build_links_libc(self):
        with tempfile.TemporaryDirectory() as directory:
            output = StringIO()
            project_root = Path(directory) / "hello"
            with redirect_stdout(output), redirect_stderr(output):
                create_result = main(
                    [
                        "--sdk", str(SDK_ROOT), "project", "create", "hello",
                        "--path", directory, "--board", "starrysky-l4-c1",
                    ]
                )
                (project_root / ".ecos" / "project.config").write_text(
                    "CONFIG_BUILD_OPT_SIZE=y\n", encoding="utf-8"
                )
                build_result = main(
                    ["--sdk", str(SDK_ROOT), "build", "--project", str(project_root)]
                )

            self.assertEqual(create_result, ExitCode.OK, output.getvalue())
            self.assertEqual(build_result, ExitCode.OK, output.getvalue())
            build_root = project_root / "build"
            self.assertEqual((build_root / "retrosoc_fw.elf").read_bytes()[:4], b"\x7fELF")
            self.assertIn("<memcpy>", (build_root / "retrosoc_fw.txt").read_text(encoding="utf-8"))
            self.assertIn("-Os", (build_root / "compile_commands.json").read_text(encoding="utf-8"))

    def test_i2c_scan_build_links_i2c_probe_stack(self):
        with tempfile.TemporaryDirectory() as directory:
            output = StringIO()
            with redirect_stdout(output), redirect_stderr(output):
                create_result = main(
                    [
                        "--sdk",
                        str(SDK_ROOT),
                        "project",
                        "create",
                        "i2c-scan",
                        "--path",
                        directory,
                        "--board",
                        "starrysky-l4-c1",
                    ]
                )
                project_root = Path(directory) / "i2c-scan"
                build_result = main(
                    [
                        "--sdk",
                        str(SDK_ROOT),
                        "build",
                        "--project",
                        str(project_root),
                    ]
                )

            self.assertEqual(create_result, ExitCode.OK, output.getvalue())
            self.assertEqual(build_result, ExitCode.OK, output.getvalue())
            firmware = project_root / "build" / "retrosoc_fw"
            self.assertEqual(
                firmware.with_suffix(".elf").read_bytes()[:4], b"\x7fELF"
            )
            compile_commands = project_root / "build" / "compile_commands.json"
            compiled_sources = {
                Path(item["file"]).resolve()
                for item in json.loads(compile_commands.read_text(encoding="utf-8"))
            }
            self.assertIn(
                (SDK_ROOT / "drivers/i2c/src/i2c.c").resolve(), compiled_sources
            )
            self.assertIn(
                (SDK_ROOT / "components/soc/ysyx-2512-1/hal/i2c/i2c.c").resolve(),
                compiled_sources,
            )
            text = firmware.with_suffix(".txt").read_text(encoding="utf-8")
            for symbol in (
                "<main>",
                "<ecos_i2c_get_instance_count>",
                "<ecos_i2c_init>",
                "<ecos_i2c_probe>",
                "<ecos_i2c_deinit>",
                "<hal_i2c_get_instance_count>",
                "<hal_i2c_init>",
                "<hal_i2c_probe>",
                "<hal_i2c_deinit>",
            ):
                self.assertIn(symbol, text)

    def test_st7735_build_links_qspi_display_stack(self):
        with tempfile.TemporaryDirectory() as directory:
            output = StringIO()
            with redirect_stdout(output), redirect_stderr(output):
                create_result = main(
                    [
                        "--sdk",
                        str(SDK_ROOT),
                        "project",
                        "create",
                        "spi-master-st7735",
                        "--path",
                        directory,
                        "--board",
                        "starrysky-l4-c1",
                    ]
                )
                project_root = Path(directory) / "spi-master-st7735"
                build_result = main(
                    [
                        "--sdk",
                        str(SDK_ROOT),
                        "build",
                        "--project",
                        str(project_root),
                    ]
                )

            self.assertEqual(create_result, ExitCode.OK, output.getvalue())
            self.assertEqual(build_result, ExitCode.OK, output.getvalue())
            firmware = project_root / "build" / "retrosoc_fw"
            self.assertEqual(
                firmware.with_suffix(".elf").read_bytes()[:4], b"\x7fELF"
            )
            resources = (
                project_root / ".ecos/generated/include/ecos/board_resources.h"
            ).read_text(encoding="utf-8")
            self.assertIn("#define ECOS_BOARD_HAS_QSPI_BUS 1", resources)
            self.assertIn("#define ECOS_BOARD_HAS_DISPLAY 1", resources)
            self.assertIn(
                "#define ECOS_BOARD_DISPLAY_CHIP_SELECT ECOS_QSPI_CS_0", resources
            )
            self.assertIn("#define ECOS_BOARD_DISPLAY_DC_PORT ECOS_GPIO_PORT_0", resources)
            self.assertIn("#define ECOS_BOARD_DISPLAY_DC_PIN 29u", resources)
            self.assertIn("#define ECOS_BOARD_DISPLAY_RESET_PIN 30u", resources)
            self.assertIn("#define ECOS_BOARD_DISPLAY_BACKLIGHT_PIN 31u", resources)
            compile_commands = project_root / "build" / "compile_commands.json"
            compiled_sources = {
                Path(item["file"]).resolve()
                for item in json.loads(compile_commands.read_text(encoding="utf-8"))
            }
            for source in (
                SDK_ROOT / "drivers/qspi/src/qspi.c",
                SDK_ROOT / "devices/st7735/src/ecos_st7735.c",
                SDK_ROOT / "components/soc/ysyx-2512-1/hal/qspi/qspi.c",
            ):
                self.assertIn(source.resolve(), compiled_sources)
            text = firmware.with_suffix(".txt").read_text(encoding="utf-8")
            for symbol in (
                "<main>",
                "<ecos_st7735_init>",
                "<ecos_st7735_fill>",
                "<ecos_qspi_init>",
                "<ecos_qspi_write_32_cs>",
                "<hal_qspi_init>",
                "<hal_qspi_write_32_cs>",
                "<hal_gpio_configure>",
                "<hal_timer_delay_us>",
            ):
                self.assertIn(symbol, text)

    def test_pwm_basic_build_links_pwm_control_and_timer_stack(self):
        with tempfile.TemporaryDirectory() as directory:
            output = StringIO()
            with redirect_stdout(output), redirect_stderr(output):
                create_result = main(
                    [
                        "--sdk",
                        str(SDK_ROOT),
                        "project",
                        "create",
                        "pwm-basic",
                        "--path",
                        directory,
                        "--board",
                        "starrysky-l4-c1",
                    ]
                )
                project_root = Path(directory) / "pwm-basic"
                build_result = main(
                    [
                        "--sdk",
                        str(SDK_ROOT),
                        "build",
                        "--project",
                        str(project_root),
                    ]
                )

            self.assertEqual(create_result, ExitCode.OK, output.getvalue())
            self.assertEqual(build_result, ExitCode.OK, output.getvalue())
            firmware = project_root / "build" / "retrosoc_fw"
            self.assertEqual(
                firmware.with_suffix(".elf").read_bytes()[:4], b"\x7fELF"
            )
            compile_commands = project_root / "build" / "compile_commands.json"
            compiled_sources = {
                Path(item["file"]).resolve()
                for item in json.loads(compile_commands.read_text(encoding="utf-8"))
            }
            self.assertIn(
                (SDK_ROOT / "drivers/pwm/src/pwm.c").resolve(), compiled_sources
            )
            self.assertIn(
                (SDK_ROOT / "components/soc/ysyx-2512-1/hal/pwm/pwm.c").resolve(),
                compiled_sources,
            )
            text = firmware.with_suffix(".txt").read_text(encoding="utf-8")
            for symbol in (
                "<main>",
                "<ecos_pwm_init>",
                "<ecos_pwm_set_duty_cycle>",
                "<ecos_pwm_start>",
                "<ecos_pwm_stop>",
                "<hal_pwm_init>",
                "<hal_pwm_set_duty_cycle>",
                "<hal_pwm_start>",
                "<hal_pwm_stop>",
                "<ecos_timer_delay_ms>",
            ):
                self.assertIn(symbol, text)

    def test_gpio_basic_build_links_gpio_input_and_output_stack(self):
        with tempfile.TemporaryDirectory() as directory:
            output = StringIO()
            with redirect_stdout(output), redirect_stderr(output):
                create_result = main(
                    [
                        "--sdk",
                        str(SDK_ROOT),
                        "project",
                        "create",
                        "gpio-basic",
                        "--path",
                        directory,
                        "--board",
                        "starrysky-l4-c1",
                    ]
                )
                project_root = Path(directory) / "gpio-basic"
                build_result = main(
                    [
                        "--sdk",
                        str(SDK_ROOT),
                        "build",
                        "--project",
                        str(project_root),
                    ]
                )

            self.assertEqual(create_result, ExitCode.OK, output.getvalue())
            self.assertEqual(build_result, ExitCode.OK, output.getvalue())
            firmware = project_root / "build" / "retrosoc_fw"
            self.assertEqual(
                firmware.with_suffix(".elf").read_bytes()[:4], b"\x7fELF"
            )
            resources = (
                project_root / ".ecos/generated/include/ecos/board_resources.h"
            ).read_text(encoding="utf-8")
            self.assertIn("{ ECOS_GPIO_PORT_1, 7u }", resources)
            self.assertIn("{ ECOS_GPIO_PORT_1, 5u }", resources)
            self.assertIn(
                '#define ECOS_BOARD_GPIO_DEMO_INPUT_LABEL "GPIO1[7]"', resources
            )
            source = (project_root / "main.c").read_text(encoding="utf-8")
            self.assertNotIn("CONFIG_STARRYSKY_L4", source)
            self.assertNotIn("CONFIG_STARRYSKY_T1_PICO", source)
            text = firmware.with_suffix(".txt").read_text(encoding="utf-8")
            for symbol in (
                "<main>",
                "<bsp_console_init>",
                "<ecos_gpio_configure>",
                "<ecos_gpio_get_level>",
                "<ecos_gpio_set_level>",
                "<hal_gpio_configure>",
                "<hal_gpio_get_level>",
                "<hal_gpio_set_level>",
            ):
                self.assertIn(symbol, text)

    def test_blink_build_links_bsp_gpio_and_timer_stack(self):
        with tempfile.TemporaryDirectory() as directory:
            output = StringIO()
            with redirect_stdout(output), redirect_stderr(output):
                create_result = main(
                    [
                        "--sdk",
                        str(SDK_ROOT),
                        "project",
                        "create",
                        "blink",
                        "--path",
                        directory,
                        "--board",
                        "starrysky-l4-c1",
                    ]
                )
                project_root = Path(directory) / "blink"
                build_result = main(
                    [
                        "--sdk",
                        str(SDK_ROOT),
                        "build",
                        "--project",
                        str(project_root),
                    ]
                )

            self.assertEqual(create_result, ExitCode.OK, output.getvalue())
            self.assertEqual(build_result, ExitCode.OK, output.getvalue())
            firmware = project_root / "build" / "retrosoc_fw"
            self.assertEqual(firmware.with_suffix(".elf").read_bytes()[:4], b"\x7fELF")
            self.assertGreater(firmware.with_suffix(".bin").stat().st_size, 0)
            compile_commands = project_root / "build" / "compile_commands.json"
            compiled_sources = {
                Path(item["file"]).resolve()
                for item in json.loads(compile_commands.read_text(encoding="utf-8"))
            }
            self.assertIn(
                (SDK_ROOT / "drivers/timer/src/timer.c").resolve(), compiled_sources
            )
            self.assertIn(
                (SDK_ROOT / "components/soc/ysyx-2512-1/hal/timer/timer.c").resolve(),
                compiled_sources,
            )
            self.assertIn(
                (SDK_ROOT / "components/core/src/error.c").resolve(),
                compiled_sources,
            )
            self.assertIn(
                (SDK_ROOT / "components/core/src/log.c").resolve(),
                compiled_sources,
            )
            text = firmware.with_suffix(".txt").read_text(encoding="utf-8")
            for symbol in (
                "<main>",
                "<bsp_console_init>",
                "<bsp_led_init>",
                "<bsp_led_set_state>",
                "<ecos_log_set_writer>",
                "<ecos_log_write>",
                "<ecos_log_error>",
                "<ecos_gpio_configure>",
                "<ecos_gpio_set_level>",
                "<ecos_timer_get_instance_count>",
                "<ecos_timer_delay_ms>",
                "<hal_gpio_configure>",
                "<hal_gpio_set_level>",
                "<hal_timer_get_instance_count>",
                "<hal_timer_delay_us>",
            ):
                self.assertIn(symbol, text)

    def test_hello_build_produces_executable_bin_and_disassembly(self):
        with tempfile.TemporaryDirectory() as directory:
            output = StringIO()
            with redirect_stdout(output), redirect_stderr(output):
                create_result = main(
                    [
                        "--sdk",
                        str(SDK_ROOT),
                        "project",
                        "create",
                        "hello",
                        "--path",
                        directory,
                        "--board",
                        "starrysky-l4-c1",
                    ]
                )
                project_root = Path(directory) / "hello"
                build_result = main(
                    [
                        "--sdk",
                        str(SDK_ROOT),
                        "build",
                        "--project",
                        str(project_root),
                    ]
                )

            self.assertEqual(create_result, ExitCode.OK, output.getvalue())
            self.assertEqual(build_result, ExitCode.OK, output.getvalue())
            firmware = project_root / "build" / "retrosoc_fw"
            elf = firmware.with_suffix(".elf")
            binary = firmware.with_suffix(".bin")
            disassembly = firmware.with_suffix(".txt")
            memory_map = firmware.with_suffix(".map")
            size_report = firmware.with_suffix(".size")
            self.assertEqual(elf.read_bytes()[:4], b"\x7fELF")
            self.assertGreater(binary.stat().st_size, 0)
            self.assertTrue(memory_map.is_file())
            self.assertTrue(size_report.is_file())
            compile_commands = project_root / "build" / "compile_commands.json"
            self.assertTrue(compile_commands.is_file())
            compiled_sources = {
                Path(item["file"]).resolve()
                for item in json.loads(compile_commands.read_text(encoding="utf-8"))
            }
            self.assertIn(
                (SDK_ROOT / "drivers/gpio/src/gpio.c").resolve(), compiled_sources
            )
            self.assertIn(
                (SDK_ROOT / "components/soc/ysyx-2512-1/hal/gpio/gpio.c").resolve(),
                compiled_sources,
            )
            self.assertIn(
                (SDK_ROOT / "boards/StarrySkyL4_C1/bsp/button.c").resolve(),
                compiled_sources,
            )
            self.assertIn(
                (SDK_ROOT / "boards/StarrySkyL4_C1/bsp/led.c").resolve(),
                compiled_sources,
            )
            self.assertIn(
                (SDK_ROOT / "components/core/src/error.c").resolve(),
                compiled_sources,
            )
            self.assertIn(
                (SDK_ROOT / "components/core/src/log.c").resolve(),
                compiled_sources,
            )
            text = disassembly.read_text(encoding="utf-8")
            for symbol in (
                "<_start>",
                "<main>",
                "<bsp_console_init>",
                "<ecos_log_set_writer>",
                "<ecos_log_write>",
                "<ecos_result_failed>",
                "<ecos_log_error>",
                "<ecos_panic>",
                "<hal_uart_init>",
            ):
                self.assertIn(symbol, text)


if __name__ == "__main__":
    unittest.main()
