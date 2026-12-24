#!/usr/bin/env python3
"""Exercise the installed SDK and optionally build/package the full example matrix."""

from __future__ import annotations

import argparse
import json
import os
import platform
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Callable

try:
    from ci_firmware import FirmwarePackage
    import ci_sizes
except ModuleNotFoundError:  # Support importing this script as tools.ci_host_smoke.
    from tools.ci_firmware import FirmwarePackage
    from tools import ci_sizes


SDK_ROOT = Path(__file__).resolve().parent.parent
CLI_SOURCE = SDK_ROOT / "tools/ecos.py"
PYTHON_SOURCE = SDK_ROOT / "tools/ecos_cli/src"
sys.path.insert(0, str(PYTHON_SOURCE))
from ecos_cli.artifacts import inspect_elf  # noqa: E402

# Same input projects across runners, covering the three SDK ABIs.
REPRO_CASES = (("starrysky-l4-c1", "hello"), ("starrysky-t1-pico", "mini-os"),
               ("starrysky-l3-1", "hello"), ("starrysky-t2-pico", "sdram-init"),
               ("starrysky-c2", "fcc"), ("ch32v103c8t6", "gpio-basic"))


def _check_warnings(stderr: str, project: Path) -> None:
    warnings = [line for line in stderr.splitlines() if re.search(r"\bwarning:", line, re.I)]
    if not warnings:
        return
    artifact = json.loads((project / "build/artifacts.json").read_text(encoding="utf-8"))
    # The CLI has already validated C2's isolated .fcc_exec NOLOAD buffer.
    if (artifact["project"]["target"] == "ysyx-c2" and len(warnings) == 1
            and any(s["flags"] & 3 == 3 for s in artifact["elf"]["segments"])
            and re.search(r"\bld(?:\.exe)?: warning: .+\.elf has a LOAD segment with RWX permissions$",
                          warnings[0])):
        print(f"Reviewed FCC execution buffer: {warnings[0]}", flush=True)
        return
    raise RuntimeError(f"unreviewed firmware warnings in {project.name}:\n" + "\n".join(warnings))


def _json_command(
    cli: Path, sdk_root: Path, args: list[str], environment: dict[str, str]
) -> dict[str, Any]:
    if cli.suffix.lower() == ".cmd":
        descriptor_path = cli.parent.parent / "share" / "ecos" / "cli-launch.json"
        descriptor = json.loads(descriptor_path.read_text(encoding="utf-8"))
        command = [
            descriptor["python_executable"], descriptor["script"],
            "--sdk", str(sdk_root), *args, "--format", "json",
        ]
    else:
        command = [
            sys.executable, str(cli), "--sdk", str(sdk_root),
            *args, "--format", "json",
        ]
    result = subprocess.run(
        command, cwd=SDK_ROOT, env=environment, capture_output=True,
        text=True, check=False,
    )
    try:
        payload = json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        raise RuntimeError(
            f"{' '.join(args)} returned invalid JSON:\n{result.stdout}\n{result.stderr}"
        ) from exc
    if result.returncode or payload.get("status") != "ok":
        raise RuntimeError(
            f"{' '.join(args)} failed ({result.returncode}):\n"
            f"{result.stdout}\n{result.stderr}"
        )
    if args[0] == "build":
        _check_warnings(result.stderr, Path(args[args.index("--project") + 1]))
    data = payload.get("data")
    if not isinstance(data, dict):
        raise RuntimeError(f"{' '.join(args)} returned no data")
    return data


def _install(host_prefix: Path, workspace: Path) -> Path:
    command = [
        sys.executable, str(SDK_ROOT / "tools/install.py"),
        "--shell", "none", "--prefix", str(workspace / "SDKs"),
        "--host-prefix", str(host_prefix),
        "--cache-dir", str(workspace / "cache"),
        "--registry", str(workspace / "sdks.json"),
        "--format", "json",
    ]
    result = subprocess.run(
        command, cwd=SDK_ROOT, capture_output=True, text=True, check=False
    )
    if result.returncode:
        raise RuntimeError(
            f"SDK installation failed ({result.returncode}):\n"
            f"{result.stdout}\n{result.stderr}"
        )
    payload = json.loads(result.stdout)
    if payload.get("status") != "ok":
        raise RuntimeError(f"SDK installation returned {payload!r}")
    return Path(payload["data"]["prefix"])


def _environment(host_prefix: Path) -> dict[str, str]:
    environment = os.environ.copy()
    python_paths = [
        str(PYTHON_SOURCE), str(host_prefix / "lib/ecos/python"),
    ]
    if environment.get("PYTHONPATH"):
        python_paths.append(environment["PYTHONPATH"])
    environment["PYTHONPATH"] = os.pathsep.join(python_paths)
    host_paths = [
        str(host_prefix / "lib/ecos/host/cmake/data/bin"),
        str(host_prefix / "lib/ecos/host/bin"),
    ]
    environment["PATH"] = os.pathsep.join([*host_paths, environment.get("PATH", "")])
    return environment


def _tests(environment: dict[str, str]) -> None:
    subprocess.run(
        [sys.executable, "-m", "unittest", "discover", "-s", "tools/ecos_cli/tests", "-q"],
        cwd=SDK_ROOT, env=environment, check=True,
    )


def _smoke(
    cli: Path, sdk_root: Path, environment: dict[str, str], workspace: Path,
    board: str, example: str, *, profile: str | None = None,
    config: dict[str, str] | None = None,
) -> dict[str, Any]:
    project_parent = workspace / "ECOS 工程 with spaces"
    project_parent.mkdir(parents=True, exist_ok=True)
    name = f"{board}-{example}"
    project = project_parent / name
    _json_command(cli, sdk_root, [
        "project", "create", example, "--name", name,
        "--path", str(project_parent), "--board", board,
        *(["--profile", profile] if profile else []),
    ], environment)
    if config:
        (project / ".ecos/project.config").write_text(
            "".join(f"CONFIG_{key}={value}\n" for key, value in config.items()), encoding="utf-8"
        )
    _json_command(cli, sdk_root, ["configure", "--project", str(project)], environment)
    _json_command(cli, sdk_root, ["build", "--project", str(project)], environment)
    info = _json_command(
        cli, sdk_root, ["project", "info", "--project", str(project)], environment
    )
    if not info.get("built") or not Path(info["outputs"]["elf"]).is_file():
        raise RuntimeError("Unicode-path smoke project did not produce a verified ELF")
    print(f"Host smoke build passed: {ascii(str(project))}", flush=True)
    record = _build_record(project, example)
    if record["board"] != board or (profile and record["profile"] != profile):
        raise RuntimeError(f"Unexpected board or profile for {name}")
    if config or profile:
        _check_variant(project, record, config or {})
    return record


def _check_variant(project: Path, record: dict[str, Any], config: dict[str, str]) -> None:
    resolved = json.loads((project / ".ecos/generated/resolved-project.json").read_text(encoding="utf-8"))
    artifact = json.loads((project / "build/artifacts.json").read_text(encoding="utf-8"))
    values = resolved["configuration"]["values"]
    expected = dict(config)
    if record["profile"] == "mem":
        expected["LINK_TARGET_MEM"] = "y"
        application = inspect_elf(project / "build/app.elf")
        # Section and RAM sizes describe the application; flash includes its loader.
        record["sizes"] = ci_sizes.measure(artifact, application["sections"])
        payload = (project / "build/app.bin").read_bytes()
        if not payload or payload not in (project / record["bin"]["path"]).read_bytes():
            raise RuntimeError("MEM loader is missing its application payload")
    for key, value in expected.items():
        if values.get(key) != value:
            raise RuntimeError(f"{project.name} expected {key}={value}, got {values.get(key)}")
    if "BUILD_DEBUG" in config:
        debug_info = any(s["name"] == ".debug_info" and s["size"] for s in artifact["elf"]["sections"])
        if debug_info != (config["BUILD_DEBUG"] == "y"):
            raise RuntimeError(f"Debug sections do not match BUILD_DEBUG in {project.name}")
        if config.get("ECOS_LOG_LEVEL") == "5" and b"Hello, World!" in (project / record["bin"]["path"]).read_bytes():
            raise RuntimeError(f"Disabled log string remains in {project.name}")
    symbols = artifact["elf"]["symbols"]
    am = record["example"] == "am-hello"
    if ("am_main" in symbols) != am or resolved["build"]["exclusive_heap_owner"] != ("am-runtime" if am else None):
        raise RuntimeError(f"Unexpected AM entry or heap owner in {project.name}")
    if "BOARD_SDRAM_HEAP" in config and ("hal_sdram_init" in symbols) != (config["BOARD_SDRAM_HEAP"] == "y"):
        raise RuntimeError(f"Unexpected SDRAM initialization in {project.name}")
    record["settings"] = expected


def _variants(cli: Path, sdk_root: Path, environment: dict[str, str], workspace: Path) -> list[dict[str, Any]]:
    cases = [
        ("debug", "starrysky-l4-c1", "hello", "memory",
         {"BUILD_DEBUG": "y", "BUILD_OPT_NONE": "y", "ECOS_LOG_SOURCE_LOCATION": "y"}),
        ("release-no-log", "starrysky-l4-c1", "hello", "memory",
         {"BUILD_DEBUG": "n", "BUILD_OPT_SIZE": "y", "ECOS_LOG_LEVEL": "5", "ECOS_LOG_SOURCE_LOCATION": "n"}),
        ("xip", "starrysky-l3-1", "hello", "flash-xip", {"LINK_TARGET_XIP": "y"}),
        ("loader", "starrysky-l3-1", "hello", "mem", {}),
        ("internal", "starrysky-t2-pico", "hello", "flash_xip", {"BOARD_SDRAM_HEAP": "n"}),
        ("external", "starrysky-t2-pico", "hello", "flash_xip", {"BOARD_SDRAM_HEAP": "y"}),
        ("am-external", "starrysky-t2-pico", "am-hello", "flash_xip", {"BOARD_SDRAM_HEAP": "y"}),
    ]
    rows = []
    for label, board, example, profile, config in cases:
        row = _smoke(cli, sdk_root, environment, workspace / label, board, example,
                     profile=profile, config=config)
        rows.append({**row, "variant": label})
    return rows


def _build_record(project: Path, example: str) -> dict[str, Any]:
    artifact = json.loads(
        (project / "build/artifacts.json").read_text(encoding="utf-8")
    )
    return {
        "board": artifact["project"]["board"],
        "example": example,
        "target": artifact["project"]["target"],
        "profile": artifact["project"]["profile"],
        "isa": artifact["firmware"]["isa"],
        "abi": artifact["firmware"]["abi"],
        "sizes": ci_sizes.measure(artifact),
        "image_size_limit": artifact["firmware"].get("size_limit"),
        "sdk": artifact["sdk"],
        "toolchain": artifact["toolchain"],
        "source_fingerprint": artifact["source_fingerprint"],
        "configuration_fingerprint": artifact.get("configuration_fingerprint"),
        "elf": artifact["files"]["elf"],
        "bin": artifact["files"]["bin"],
        "hex": artifact["files"]["hex"],
    }


def _build_matrix(
    cli: Path, sdk_root: Path, environment: dict[str, str], workspace: Path,
    selected_boards: list[str] | None,
    artifact_callback: Callable[[Path, dict[str, Any]], None] | None = None,
) -> list[dict[str, Any]]:
    boards = _json_command(cli, sdk_root, ["board", "list"], environment)["boards"]
    examples = _json_command(cli, sdk_root, ["project", "list"], environment)["examples"]
    board_ids = sorted(item["id"] for item in boards)
    if selected_boards:
        unknown = sorted(set(selected_boards) - set(board_ids))
        if unknown:
            raise RuntimeError(f"unknown Board in CI matrix: {', '.join(unknown)}")
        board_ids = sorted(set(selected_boards))
    if not examples or any(not item["supported_boards"] for item in examples):
        raise RuntimeError("an SDK Example has no compatible Board")

    records: list[dict[str, Any]] = []
    parent = workspace / "matrix"
    parent.mkdir(parents=True)
    for board_id in board_ids:
        board = _json_command(cli, sdk_root, ["board", "describe", board_id], environment)
        for example in examples:
            if board_id not in example["supported_boards"]:
                continue
            name = f"{board_id}-{example['name']}"
            project = parent / name
            _json_command(cli, sdk_root, [
                "project", "create", example["name"], "--name", name,
                "--path", str(parent), "--board", board_id,
            ], environment)
            if example["name"] == "llm-chat":
                # The external model is runtime data; one byte tests .incbin and linking.
                for filename in ("stories260k_q8.bin", "tok512.bin"):
                    (project / filename).write_bytes(b"\0")
            _json_command(cli, sdk_root, ["build", "--project", str(project)], environment)
            artifact = json.loads(
                (project / "build/artifacts.json").read_text(encoding="utf-8")
            )
            cpu = board["cpu"]
            expected_class = "ELF32" if cpu["march"].startswith("rv32") else "ELF64"
            if (
                artifact["project"]["board"] != board_id
                or artifact["project"]["target"] != board["target"]
                or artifact["firmware"]["isa"] != cpu["march"]
                or artifact["firmware"]["abi"] != cpu["abi"]
                or artifact["elf"]["class"] != expected_class
            ):
                raise RuntimeError(f"artifact target contract mismatched: {name}")
            record = _build_record(project, example["name"])
            if artifact_callback is not None:
                artifact_callback(project, record)
            records.append(record)
            print(f"[{len(records)}] {board_id} / {example['name']} ({cpu['abi']})", flush=True)
    if not records:
        raise RuntimeError("Board/Example matrix contained no builds")
    print(f"Board/Example matrix passed: {len(records)} builds", flush=True)
    return records


def compare_reports(paths: list[Path]) -> None:
    """Compare deployment images, not path-dependent host metadata."""
    if len(paths) < 2:
        raise RuntimeError("need at least two host reports")
    reference = {}
    for path in paths:
        rows = json.loads(path.read_text(encoding="utf-8"))["reproducibility"]
        cases = {(r["board"], r["example"]): r for r in rows}
        if len(rows) != len(REPRO_CASES) or set(cases) != set(REPRO_CASES):
            raise RuntimeError(f"unexpected reproducibility cases in {path}")
        for key, row in cases.items():
            for field in ("sdk", "toolchain", "target", "profile", "isa", "abi", "bin", "hex"):
                value = row[field]
                if field in ("bin", "hex"):
                    value = value["sha256"]
                    if not re.fullmatch(r"[0-9a-f]{64}", value):
                        raise RuntimeError(f"invalid {field} digest for {key} in {path}")
                expected = reference.setdefault((key, field), value)
                if expected != value:
                    raise RuntimeError(f"{key} {field} differs: {paths[0]}={expected}, {path}={value}")
    print(f"Reproduced {len(REPRO_CASES)} BIN/HEX pairs across {len(paths)} reports")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compare-reports", type=Path, nargs="+", help="only compare host smoke reports")
    parser.add_argument("--check-variants", action="store_true", help="exercise non-default configs (requires AM)")
    parser.add_argument("--size-baseline", type=Path, help="compare a full matrix against a reviewed CSV")
    parser.add_argument("--write-size-baseline", type=Path, help="export full matrix sizes as CSV")
    parser.add_argument("--skip-install", action="store_true")
    parser.add_argument("--skip-tests", action="store_true")
    parser.add_argument("--report", type=Path, help="write a JSON build record outside the temporary workspace")
    parser.add_argument(
        "--firmware-dir", type=Path,
        help="package matrix .bin files and metadata under this directory",
    )
    group = parser.add_mutually_exclusive_group()
    group.add_argument(
        "--all-examples", action="store_true",
        default=os.environ.get("ECOS_CI_ALL_EXAMPLES") == "true",
    )
    group.add_argument(
        "--board", action="append", dest="boards", metavar="BOARD_ID",
        help="build all compatible examples for this Board (repeat for multiple Boards)",
    )
    args = parser.parse_args()
    if args.compare_reports:
        compare_reports(args.compare_reports)
        return 0
    if (args.size_baseline or args.write_size_baseline) and (not args.all_examples or args.boards):
        parser.error("size comparison and export require --all-examples")
    if args.firmware_dir is not None and not (args.all_examples or args.boards):
        parser.error("--firmware-dir requires --all-examples or --board")

    with tempfile.TemporaryDirectory(prefix="ecos-ci-") as directory:
        workspace = Path(directory)
        host_prefix = workspace / "host"
        sdk_root = SDK_ROOT if args.skip_install else _install(host_prefix, workspace)
        environment = _environment(host_prefix)
        cli = CLI_SOURCE if args.skip_install else (
            host_prefix / "bin/ecos.cmd" if os.name == "nt" else host_prefix / "bin/ecos"
        )
        if not args.skip_tests:
            _tests(environment)
        probes = [_smoke(cli, sdk_root, environment, workspace, board, example)
                  for board, example in REPRO_CASES]
        variants = _variants(cli, sdk_root, environment, workspace) if args.check_variants else []
        matrix: list[dict[str, Any]] = []
        firmware: FirmwarePackage | None = None
        firmware_summary: dict[str, Any] | None = None
        if args.all_examples or args.boards:
            if args.firmware_dir is not None:
                firmware_dir = args.firmware_dir
                if not firmware_dir.is_absolute():
                    firmware_dir = SDK_ROOT / firmware_dir
                firmware = FirmwarePackage(firmware_dir)
            matrix = _build_matrix(
                cli, sdk_root, environment, workspace, args.boards,
                firmware.add if firmware is not None else None,
            )
            if firmware is not None:
                firmware_summary = firmware.finalize()
        comparison = None
        if args.size_baseline:
            comparison = ci_sizes.compare_sizes(args.size_baseline, matrix)
            text = ci_sizes.summary(comparison, matrix)
            print(text, flush=True)
            if os.environ.get("GITHUB_STEP_SUMMARY"):
                with Path(os.environ["GITHUB_STEP_SUMMARY"]).open("a", encoding="utf-8") as stream:
                    stream.write(text)
        if args.write_size_baseline:
            ci_sizes.write_baseline(args.write_size_baseline, matrix)
        if args.report is not None:
            report = {
                "schema_version": 1,
                "host": {"system": platform.system(), "machine": platform.machine()},
                "smoke": probes[0],
                "reproducibility": probes,
                "variants": variants,
                "matrix": matrix,
            }
            if comparison is not None:
                report["size_comparison"] = comparison
            if firmware_summary is not None:
                report["firmware"] = firmware_summary
            args.report.parent.mkdir(parents=True, exist_ok=True)
            args.report.write_text(
                json.dumps(report, indent=2, ensure_ascii=False, sort_keys=True) + "\n",
                encoding="utf-8",
            )
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, RuntimeError, subprocess.CalledProcessError) as exc:
        print(f"ECOS CI smoke failed: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc
