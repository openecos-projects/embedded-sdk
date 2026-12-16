"""Argument parsing, exit codes and rendering shared by all ECOS commands."""

from __future__ import annotations

import argparse
import json
from enum import IntEnum
from typing import Any, Optional, Sequence

from . import __schema_version__, __version__
from .diagnostics import diagnostic
from .progress import ConsoleProgress


CONTRACT_VERSION = __schema_version__


class ExitCode(IntEnum):
    OK = 0
    USAGE = 2
    CONFIG = 3
    UNSUPPORTED = 4
    EXTERNAL_TOOL = 5
    NETWORK = 6


class UsageError(ValueError):
    """Raised instead of exiting when command arguments are invalid."""


class EcosArgumentParser(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        raise UsageError(message)


def envelope(
    command: str,
    status: str,
    data: Any,
    diagnostics: Optional[list[dict[str, Any]]] = None,
) -> dict[str, Any]:
    return {
        "cli_version": __version__,
        "schema_version": CONTRACT_VERSION,
        "command": command,
        "status": status,
        "data": data,
        "diagnostics": diagnostics or [],
    }


def emit_json(payload: dict[str, Any]) -> None:
    # Keep machine-readable output ASCII-safe for Windows consoles using legacy code pages.
    print(json.dumps(payload, indent=2, ensure_ascii=True))


def emit_error(
    command: str,
    output_format: str,
    code: str,
    message: str,
    exit_code: ExitCode,
    *,
    suggestion: Optional[str] = None,
) -> int:
    item = diagnostic(code, "error", message, suggestion=suggestion)
    return emit_diagnostic(command, output_format, item, exit_code)


def emit_diagnostic(
    command: str,
    output_format: str,
    item: dict[str, Any],
    exit_code: ExitCode,
    *,
    show_suggestion: bool = True,
) -> int:
    if output_format == "json":
        emit_json(envelope(command, "error", None, [item]))
    else:
        console = ConsoleProgress()
        console.error(f"[{item['code']}] {item['message']}")
        if show_suggestion and item.get("suggestion"):
            console.info(f"Suggestion: {item['suggestion']}")
    return int(exit_code)


def add_output_format(parser: argparse.ArgumentParser, *, help_text: Optional[str] = None) -> None:
    parser.add_argument(
        "--format", choices=("text", "json"), default="text", dest="output_format",
        help=help_text,
    )


def requested_output_format(arguments: Sequence[str]) -> str:
    """Use the last explicit format, as argparse does, even before dispatch."""
    selected = "text"
    for index, value in enumerate(arguments):
        if value == "--":
            break
        if value == "--format" and index + 1 < len(arguments):
            selected = arguments[index + 1]
        elif value.startswith("--format="):
            selected = value.split("=", 1)[1]
    return "json" if selected == "json" else "text"


def subcommand_name(group: str, arguments: Sequence[str]) -> str:
    """Keep the requested command in error envelopes before dispatch."""
    while group == "sdk" and arguments:
        if arguments[0] == "--registry":
            arguments = arguments[2:]
        elif arguments[0].startswith("--registry="):
            arguments = arguments[1:]
        else:
            break
    if arguments and not arguments[0].startswith("-"):
        return f"{group}.{arguments[0]}"
    return group


def usage_error(
    command: str, argv: Sequence[str], exc: UsageError, *, suggestion: Optional[str] = None
) -> int:
    return emit_error(
        command, requested_output_format(argv), "ECOS_USAGE_INVALID_ARGUMENTS",
        str(exc), ExitCode.USAGE, suggestion=suggestion,
    )
