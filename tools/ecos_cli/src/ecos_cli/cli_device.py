"""Firmware flashing and serial monitoring commands."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Sequence

from .cli_common import (
    EcosArgumentParser,
    ExitCode,
    UsageError,
    add_output_format,
    emit_error,
    emit_json,
    envelope,
    usage_error,
)
from .cli_errors import flash_error, monitor_error, project_error
from .progress import ConsoleProgress
from .sdk_context import SdkContext


def run_flash(argv: Sequence[str], sdk_context: SdkContext) -> int:
    from . import flashing, project, project_model

    parser = EcosArgumentParser(
        prog="ecos flash",
        description="Flash the current firmware using the selected Board provider.",
    )
    parser.add_argument("--project", type=Path, default=Path.cwd(), metavar="DIRECTORY")
    parser.add_argument(
        "--device",
        dest="device",
        type=Path,
        metavar="DIRECTORY",
        help="mass-storage programmer mount directory (auto-detected by volume label by default)",
    )
    parser.add_argument(
        "--tool",
        type=Path,
        default=None,
        metavar="PATH",
        help="flash programmer executable for the wlink provider (overrides Board.flash.tool)",
    )
    parser.add_argument(
        "--unprotect",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="allow the wlink provider to disable chip read protection (mass erase)",
    )
    add_output_format(parser)
    try:
        args = parser.parse_args(list(argv))
    except UsageError as exc:
        return usage_error("flash", argv, exc)
    try:
        data = flashing.flash_project(
            sdk_context,
            project_root=args.project,
            device=args.device,
            tool=args.tool,
            unprotect=args.unprotect,
        )
        if args.output_format == "json":
            emit_json(envelope("flash", "ok", data))
        else:
            console = ConsoleProgress()
            console.info(f"Firmware flashed: {data['artifact']}")
            if data.get("probe"):
                console.info(f"Probe: {data['probe']}")
            if data.get("attached_chip"):
                console.info(f"Chip: {data['attached_chip']}")
            if data.get("device"):
                console.info(f"Device: {data['device']}")
            console.info(f"SHA-256: {data['sha256']}")
            if data.get("unprotected"):
                console.info("Read protection disabled (chip mass-erased).")
        return int(ExitCode.OK)
    except (project.ProjectError, project_model.ProjectModelError) as exc:
        return project_error("flash", args.output_format, exc)
    except flashing.FlashError as exc:
        return flash_error(args.output_format, exc)


def run_monitor(argv: Sequence[str], sdk_context: SdkContext) -> int:
    from . import monitoring, project, project_model

    parser = EcosArgumentParser(
        prog="ecos monitor",
        description="Monitor the selected Board console through a serial port.",
    )
    parser.add_argument("--project", type=Path, default=Path.cwd(), metavar="DIRECTORY")
    parser.add_argument("--port", help="serial port (auto-detected by default)")
    parser.add_argument("--baudrate", type=int, help="override the Board baudrate")
    parser.add_argument("--timeout", type=float, help="stop after this many seconds")
    parser.add_argument("--expect", help="succeed after observing this UTF-8 text")
    add_output_format(parser)
    try:
        args = parser.parse_args(list(argv))
    except UsageError as exc:
        return usage_error("monitor", argv, exc)
    if args.output_format == "json" and args.timeout is None and args.expect is None:
        return emit_error(
            "monitor",
            args.output_format,
            "ECOS_USAGE_INVALID_ARGUMENTS",
            "JSON monitoring requires --timeout or --expect so a final result is produced",
            ExitCode.USAGE,
        )
    timeout = 10.0 if args.expect is not None and args.timeout is None else args.timeout
    try:
        if args.output_format == "text":
            ConsoleProgress().info(
                f"Opening serial monitor{f' on {args.port}' if args.port else ''}"
            )
        data = monitoring.monitor_project(
            sdk_context,
            project_root=args.project,
            port=args.port,
            baudrate=args.baudrate,
            timeout=timeout,
            expect=args.expect,
            stream=None if args.output_format == "json" else sys.stdout,
        )
        if args.output_format == "json":
            emit_json(envelope("monitor", "ok", data))
        else:
            console = ConsoleProgress()
            console.info(f"Serial monitor closed: {data['port']}")
            if args.expect is not None:
                console.info(f"Expected output observed: {args.expect}")
        return int(ExitCode.OK)
    except (project.ProjectError, project_model.ProjectModelError) as exc:
        return project_error("monitor", args.output_format, exc)
    except monitoring.MonitorError as exc:
        return monitor_error(args.output_format, exc)
