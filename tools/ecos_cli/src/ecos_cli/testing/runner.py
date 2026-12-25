"""Discovery, preparation and execution for `ecos test`."""
from __future__ import annotations

import math
import subprocess
import tempfile
from pathlib import Path

from .. import artifacts, build, configuration, monitoring, project, project_model
from . import backends, coremark, protocol, station, uart_echo


class OptionsError(ValueError):
    pass


def options(parser):
    actions = parser.add_subparsers(dest="action", required=True)
    for name, help_text in (("list", "discover declared test suites"),
                            ("build", "compile a host suite or create and build a firmware project"),
                            ("run", "execute a trusted suite or collect serial output without flashing")):
        cmd = actions.add_parser(name, help=help_text, description=help_text)
        cmd.add_argument("--format", choices=("text", "json"), default="text")
        cmd.add_argument("--board", help="Board ID or alias")
        cmd.add_argument("--backend", choices=("host", "unicorn", "serial", "uart-echo", "station"))
        if name == "list":
            continue
        cmd.add_argument("--dry-run", action="store_true", help="validate the plan without writing or executing")
        cmd.add_argument("suite", nargs="?", help="test Example name (omit with --project)")
        cmd.add_argument("--project", type=Path, help="existing test project directory")
        if name == "build":
            cmd.add_argument("--path", type=Path, help="parent of a new suite directory (default: cwd)")
        else:
            cmd.add_argument("--timeout", type=float, help="execution or capture seconds (10, CoreMark 120)")
            cmd.add_argument("--port", help="explicit port (serial reads only, station and uart-echo transmit)")
            cmd.add_argument("--station", type=Path, help="station JSON with board, asset, port and optional adapter_serial")
            cmd.add_argument("--evidence", type=Path, help="new station session JSON, including raw bytes")
            cmd.add_argument("--retest-of", type=Path, help="link prior station evidence for the same asset and suite")
            cmd.add_argument("--junit", type=Path, help="write a new JUnit XML file")


def check_options(args):
    if args.action == "list":
        return
    if bool(args.suite) == bool(args.project):
        raise OptionsError("select one suite name or --project DIRECTORY")
    if args.project and (args.board or getattr(args, "path", None)):
        raise OptionsError("--project uses its existing Board and directory")
    if not args.backend:
        args.backend = "unicorn" if args.board or args.project else "host"
    if args.backend == "host" and args.board:
        raise OptionsError("host execution does not select a Board")
    if args.action == "run":
        if args.timeout is not None and (not math.isfinite(args.timeout) or not 0 < args.timeout <= 86400):
            raise OptionsError("--timeout must be positive and at most 86400 seconds")
        if args.backend in ("serial", "uart-echo", "station"):
            if not args.project or not args.port or not args.port.strip():
                raise OptionsError(f"{args.backend} requires --project and --port")
        elif args.port is not None:
            raise OptionsError("--port requires --backend serial, uart-echo or station")
        if args.backend == "station":
            if not args.station or not args.evidence:
                raise OptionsError("station requires --station FILE and --evidence FILE")
            if (args.evidence.exists() or args.evidence.is_symlink() or not args.evidence.parent.is_dir()
                    or (args.junit and args.junit.parent.resolve() / args.junit.name ==
                        args.evidence.parent.resolve() / args.evidence.name)):
                raise OptionsError("--evidence requires a distinct new file in an existing directory")
        elif args.station or args.evidence or args.retest_of:
            raise OptionsError("--station, --evidence and --retest-of require --backend station")
        if args.junit and (args.junit.exists() or not args.junit.parent.is_dir()):
            raise OptionsError("--junit requires a new file in an existing directory")
    if args.backend != "host" and not (args.project or args.board):
        raise OptionsError("firmware requires --board or --project")
    if args.action == "build" and args.project and args.backend == "host":
        raise OptionsError("use test build NAME for host binaries or test run --project DIR --backend host")


def discover(context, args):
    board = project.resolve_board(context, args.board)[0] if args.board else None
    catalog = project_model.list_examples(context, tests_only=True)
    suites = [item for item in catalog["examples"]
              if (not board or board in item["supported_boards"])
              and (not args.backend or args.backend in item["backends"])]
    return {"sdk": catalog["sdk"], "board": board, "backend": args.backend, "suites": suites}


def _verified(context, root):
    current = configuration.configure_project(context, project_root=root, dry_run=True).data
    manifest = artifacts.load_manifest(root, verify=True)
    if (any(manifest.get(key) != current[key] for key in ("source_fingerprint", "configuration_fingerprint"))
            or any(manifest["project"].get(key) != current[key] for key in ("board", "target", "profile"))):
        raise artifacts.ArtifactManifestError(
            "test firmware is stale or mismatched; rebuild with 'ecos test build --project DIR'"
        )
    return manifest


def _capture(context, root, args, data):
    serial = monitoring.monitor_project(context, project_root=root, port=args.port,
                                       timeout=args.timeout, stream=None)
    data["capture"] = {key: serial[key] for key in ("port", "baudrate", "bytes_received", "elapsed_seconds")}
    data["output"] = serial["output"]
    data["device_identity_verified"] = False
    if serial["interrupted"] or serial["bytes_received"] > protocol.MAX_OUTPUT or "\ufffd" in serial["output"]:
        raise ValueError("interrupted, truncated or invalid UTF-8 serial capture")
    if not serial["output"].endswith("\n"):
        raise TimeoutError("capture ended without a complete line")


def _prepare(context, args, parent, data):
    if args.project:
        root = args.project.expanduser().resolve()
        resolved = project_model.resolve_project(context, project_root=root)
        example = resolved["example"]
        if args.backend != "host":
            data.update({k: resolved["project"][k] for k in ("board", "target", "profile")})
    else:
        name = project.normalize_example_name(args.suite)
        source = project.resolve_example(context, name)
        example = project_model.validate_example_source(context, source, name)["example"]
        root = parent / name
    data["suite"] = example["name"]
    contract = example.get("test")
    if not contract or args.backend not in contract["backends"]:
        raise project_model.CapabilityMismatchError(
            f"{example['name']} does not declare a {args.backend} test suite"
        )
    data["expected"] = contract["cases"]
    if contract.get("benchmark") == "coremark":
        data["benchmark"] = "coremark"
        if args.project:
            data["iterations"] = coremark.verify_inputs(resolved)
    if args.action == "run":
        if args.timeout is None:
            args.timeout = 120 if contract.get("benchmark") == "coremark" else 10
        data["timeout"] = args.timeout
    if "observations" in contract:
        data["expected_observations"] = contract["observations"]
    if args.dry_run:
        if args.action == "build" or args.project:
            data["path"] = str(root)
        if args.action == "run":
            data.update(timeout=args.timeout, port=args.port, junit=str(args.junit) if args.junit else None)
    if args.backend == "host":
        if args.action == "build":
            if not parent.is_dir() or root.exists() or root.is_symlink():
                raise project.ProjectConflict(f"expected a new suite directory under an existing parent: {root}")
            if not args.dry_run:
                root.mkdir()
        else:
            root = parent
        if args.dry_run:
            return None
        executable = backends.compile_host(context, example, root)
        data["sha256"] = artifacts.sha256(executable)
        if args.action == "build":
            data["path"] = str(executable)
        return executable

    if not args.project:
        if args.dry_run:
            board, target = project.resolve_board(context, args.board)
            metadata = project.project_metadata(context, example_name=args.suite, project_name=args.suite,
                                                board=board, target=target, profile=None)
            plan = project_model.resolve_project(context, example_source=source, metadata_override=metadata)
            if data.get("benchmark"):
                data["iterations"] = coremark.verify_inputs(plan)
            data.update(board=board, target=target, profile=plan["project"]["profile"])
            if args.action == "build":
                project.create_project(context, args.suite, board=board, parent=parent, dry_run=True)
            return None
        project.create_project(context, args.suite, board=args.board, parent=parent,
                               validator=lambda p: project_model.resolve_project(context, project_root=p))
    if not args.project and data.get("benchmark"):
        data["iterations"] = coremark.verify_inputs(project_model.resolve_project(context, project_root=root))
    if args.action == "build" or not args.project:
        if args.dry_run:
            return None
        build.build_project(context, project_root=root, json_output=True)
    manifest = _verified(context, root)
    data.update(manifest["project"])
    if args.action == "build" or args.project:
        data["path"] = str(root)
    data["images"] = {key: manifest["files"][key]["sha256"] for key in ("elf", "bin", "hex")
                      if key in manifest["files"]}
    if args.backend == "station":
        data.update(build_id=manifest["configuration_fingerprint"], source_fingerprint=manifest["source_fingerprint"])
        if args.action == "run":
            station.prepare(args, data, resolved["board"])
        return root
    if args.backend in ("serial", "uart-echo"):
        return root
    return root / manifest["files"]["elf"]["path"]


def execute(context, args, data):
    data["dry_run"] = args.dry_run
    if args.action == "build" or args.dry_run:
        _prepare(context, args, (getattr(args, "path", None) or Path.cwd()).expanduser().resolve(), data)
        return
    with tempfile.TemporaryDirectory(prefix="ecos-test-") as tmp:
        path = _prepare(context, args, Path(tmp), data)
        code = None
        if args.backend == "station":
            station.capture(args, data)
            return
        if args.backend == "serial":
            _capture(context, path, args, data)
        elif args.backend == "uart-echo":
            uart_echo.capture(context, path, args, data)
        else:
            run = backends.run_host if args.backend == "host" else backends.run_unicorn
            code, raw = run(path, args.timeout)
            data["returncode"] = code
            if len(raw) > protocol.MAX_OUTPUT:
                raise ValueError("test output exceeds 64 KiB")
            data["output"] = raw.decode("utf-8")
    data.update(protocol.evaluate(data["expected"], data["output"], code, data.get("expected_observations")))


CONFIG_ERRORS = (project.ProjectError, project_model.ProjectModelError, configuration.ConfigurationError,
                 artifacts.ArtifactError, build.BuildConfigurationError, monitoring.MonitorConfigurationError)
TOOL_ERRORS = (ValueError, build.BuildError, monitoring.MonitorError, subprocess.SubprocessError, OSError)
