"""Translate domain failures at the CLI boundary without changing Python exceptions."""

from __future__ import annotations

from typing import NamedTuple, Optional, Sequence

from .cli_common import ExitCode, emit_error


class ErrorRule(NamedTuple):
    exception: type[Exception]
    code: str
    exit_code: ExitCode = ExitCode.CONFIG
    suggestion: Optional[str] = None


def report_error(
    command: str, output_format: str, exc: Exception, rules: Sequence[ErrorRule]
) -> int:
    """Match specific exceptions before their base classes. Propagate unexpected errors."""
    for rule in rules:
        if isinstance(exc, rule.exception):
            return emit_error(
                command, output_format, rule.code, str(exc), rule.exit_code,
                suggestion=rule.suggestion,
            )
    raise exc


def project_error(command: str, output_format: str, exc: Exception) -> int:
    from . import configuration, project, project_model

    # A bad command argument and an invalid selection read from a project have
    # distinct, established diagnostics even when they raise the same exception.
    rules: list[ErrorRule] = []
    if command.startswith("project."):
        rules.extend((
            ErrorRule(project.InvalidProjectArgument, "ECOS_PROJECT_INVALID_ARGUMENT", ExitCode.USAGE),
            ErrorRule(project.BoardNotFound, "ECOS_PROJECT_BOARD_NOT_FOUND"),
            ErrorRule(
                project.ExampleNotFound, "ECOS_PROJECT_EXAMPLE_NOT_FOUND",
                suggestion="Choose an Example name declared by the selected SDK.",
            ),
            ErrorRule(
                project.ExampleAmbiguous, "ECOS_PROJECT_EXAMPLE_AMBIGUOUS",
                suggestion="Give every SDK Example a globally unique manifest name.",
            ),
            ErrorRule(
                project.ProjectConflict, "ECOS_PROJECT_PATH_EXISTS",
                suggestion="Choose another --name or pass --force to replace the path.",
            ),
            ErrorRule(project.ProjectWriteError, "ECOS_PROJECT_CREATE_FAILED"),
        ))
    rules.extend((
        ErrorRule(project.ProjectNotFound, "ECOS_PROJECT_NOT_FOUND"),
        ErrorRule(project.ProjectMetadataError, "ECOS_PROJECT_METADATA_INVALID"),
        ErrorRule(project.BoardNotFound, "ECOS_PROJECT_BOARD_INVALID"),
        ErrorRule(project.BoardManifestError, "ECOS_PROJECT_BOARD_INVALID"),
        ErrorRule(project.TargetNotFound, "ECOS_PROJECT_TARGET_NOT_FOUND"),
        ErrorRule(project_model.CapabilityMismatchError, "ECOS_PROJECT_CAPABILITY_MISMATCH"),
        ErrorRule(project_model.ComponentResolutionError, "ECOS_PROJECT_COMPONENT_INVALID"),
        ErrorRule(project_model.ToolchainResolutionError, "ECOS_PROJECT_TOOLCHAIN_INVALID"),
        ErrorRule(configuration.ConfigurationDependencyError, "ECOS_CONFIG_DEPENDENCY_MISSING"),
        ErrorRule(configuration.ConfigurationTerminalError, "ECOS_CONFIG_TERMINAL_REQUIRED"),
        ErrorRule(project.ProjectError, "ECOS_PROJECT_MODEL_INVALID"),
        ErrorRule(project_model.ProjectModelError, "ECOS_PROJECT_MODEL_INVALID"),
        ErrorRule(configuration.ConfigurationError, "ECOS_PROJECT_MODEL_INVALID"),
    ))
    return report_error(command, output_format, exc, rules)


def build_error(command: str, output_format: str, exc: Exception) -> int:
    from . import build

    if command == "clean":
        return report_error(command, output_format, exc, (
            ErrorRule(build.BuildConfigurationError, "ECOS_CLEAN_UNRECOGNIZED_OUTPUT"),
            ErrorRule(build.BuildOutputError, "ECOS_CLEAN_FAILED", ExitCode.EXTERNAL_TOOL),
        ))
    return report_error(command, output_format, exc, (
        ErrorRule(build.BuildConfigurationError, "ECOS_BUILD_CONFIG_INVALID"),
        ErrorRule(build.BuildToolNotFound, "ECOS_BUILD_TOOL_NOT_FOUND", ExitCode.EXTERNAL_TOOL),
        ErrorRule(build.BuildCommandError, "ECOS_BUILD_FAILED", ExitCode.EXTERNAL_TOOL),
        ErrorRule(build.BuildOutputError, "ECOS_BUILD_OUTPUT_INVALID", ExitCode.EXTERNAL_TOOL),
    ))


def flash_error(output_format: str, exc: Exception) -> int:
    from . import flashing

    if isinstance(exc, flashing.FlashDriverError):
        return emit_error(
            "flash", output_format, "ECOS_FLASH_DRIVER_INCOMPATIBLE", str(exc),
            ExitCode.CONFIG, suggestion=exc.suggestion,
        )
    return report_error("flash", output_format, exc, (
        ErrorRule(flashing.FlashConfigurationError, "ECOS_FLASH_CONFIG_INVALID"),
        ErrorRule(flashing.FlashArtifactError, "ECOS_FLASH_ARTIFACT_INVALID"),
        ErrorRule(flashing.FlashDeviceNotFound, "ECOS_FLASH_DEVICE_NOT_FOUND", ExitCode.EXTERNAL_TOOL),
        ErrorRule(flashing.FlashWriteError, "ECOS_FLASH_FAILED", ExitCode.EXTERNAL_TOOL),
    ))


def monitor_error(output_format: str, exc: Exception) -> int:
    from . import monitoring

    return report_error("monitor", output_format, exc, (
        ErrorRule(monitoring.MonitorConfigurationError, "ECOS_MONITOR_CONFIG_INVALID"),
        ErrorRule(
            monitoring.MonitorDependencyError, "ECOS_MONITOR_DEPENDENCY_MISSING",
            ExitCode.EXTERNAL_TOOL,
        ),
        ErrorRule(monitoring.MonitorPortError, "ECOS_MONITOR_PORT_FAILED", ExitCode.EXTERNAL_TOOL),
        ErrorRule(
            monitoring.MonitorExpectationError, "ECOS_MONITOR_EXPECTATION_FAILED",
            ExitCode.EXTERNAL_TOOL,
        ),
    ))


def toolchain_error(command: str, output_format: str, exc: Exception) -> int:
    from . import toolchain

    return report_error(command, output_format, exc, (
        ErrorRule(
            toolchain.UnsupportedHostError, "ECOS_TOOLCHAIN_UNSUPPORTED_HOST", ExitCode.UNSUPPORTED,
            "Use a supported host or provide a validated custom toolchain.",
        ),
        ErrorRule(toolchain.ManifestError, "ECOS_TOOLCHAIN_MANIFEST_INVALID"),
        ErrorRule(
            toolchain.DownloadError, "ECOS_TOOLCHAIN_DOWNLOAD_FAILED", ExitCode.NETWORK,
            "Check network access or retry with --archive PATH.",
        ),
        ErrorRule(
            toolchain.IntegrityError, "ECOS_TOOLCHAIN_INTEGRITY_FAILED", ExitCode.EXTERNAL_TOOL,
            "Use the archive named by 'ecos toolchain detect'.",
        ),
        ErrorRule(toolchain.ToolchainError, "ECOS_TOOLCHAIN_INSTALL_FAILED", ExitCode.EXTERNAL_TOOL),
    ))
