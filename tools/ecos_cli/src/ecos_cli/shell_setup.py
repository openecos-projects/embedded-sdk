"""Plan and update shell activation without deploying SDK files."""

from __future__ import annotations

import os
import shlex
import shutil
import stat
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Optional

from . import completion, dependencies, toolchain
from .host_cli import InstallerError


SHELL_CONFIG_BEGIN = "# >>> ECOS SDK >>>"
SHELL_CONFIG_END = "# <<< ECOS SDK <<<"
COMPLETION_RELATIVE_ROOT = Path("share") / "ecos" / "completions"


def detect_shell(requested: str) -> str:
    if requested != "auto":
        return requested
    if os.name == "nt":
        return "powershell"
    shell_name = Path(os.environ.get("SHELL", "bash")).name.lower()
    aliases = {
        "bash": "bash",
        "zsh": "zsh",
        "fish": "fish",
        "pwsh": "powershell",
        "powershell": "powershell",
        "powershell.exe": "powershell",
    }
    return aliases.get(shell_name, "bash")


def _powershell_profile(home: Path, query_runtime: bool) -> Path:
    if query_runtime:
        executable = shutil.which("pwsh") or shutil.which("powershell")
        if executable:
            try:
                result = subprocess.run(
                    [executable, "-NoProfile", "-Command", "$PROFILE.CurrentUserCurrentHost"],
                    check=True,
                    capture_output=True,
                    text=True,
                    timeout=5,
                )
                configured = result.stdout.strip()
                if configured:
                    return Path(configured).expanduser()
            except (OSError, subprocess.SubprocessError):
                pass
    return home / "Documents" / "PowerShell" / "Microsoft.PowerShell_profile.ps1"


def shell_config_path(shell: str, home: Optional[Path] = None) -> Optional[Path]:
    if shell == "none":
        return None
    home_root = (home or Path.home()).expanduser()
    paths = {
        "bash": home_root / ".bashrc",
        "zsh": home_root / ".zshrc",
        "fish": home_root / ".config" / "fish" / "config.fish",
    }
    if shell == "powershell":
        return _powershell_profile(home_root, query_runtime=home is None)
    try:
        return paths[shell]
    except KeyError as exc:
        raise InstallerError(f"unsupported shell: {shell}") from exc


def _fish_quote(value: str) -> str:
    return "'" + value.replace("\\", "\\\\").replace("'", "\\'") + "'"


def _powershell_quote(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def shell_configuration_block(prefix: Path, shell: str) -> str:
    prefix = prefix.expanduser().resolve()
    completion_file = prefix / COMPLETION_RELATIVE_ROOT / completion.COMPLETION_FILENAMES[shell]
    bin_dir = str(prefix / "bin")
    host_bin_dir = str(dependencies.host_dependency_bin(prefix))
    cmake_bin_dir = str(dependencies.host_dependency_paths(prefix)[0])
    legacy_sdk_home = str(toolchain.legacy_prefix().expanduser().resolve())
    migrate_legacy_environment = prefix.expanduser().resolve() != Path(legacy_sdk_home)
    if shell in {"bash", "zsh"}:
        lines = [
            f"_ecos_sdk_bin={shlex.quote(bin_dir)}",
            f"_ecos_sdk_host_bin={shlex.quote(host_bin_dir)}",
            f"_ecos_sdk_cmake_bin={shlex.quote(cmake_bin_dir)}",
            "_ecos_sdk_path_remainder=$(",
            "    IFS=:",
            "    set -f",
            "    _ecos_sdk_filtered_path=",
            "    for _ecos_sdk_path_entry in ${PATH-}; do",
            "        case \"$_ecos_sdk_path_entry\" in",
            '            "$_ecos_sdk_bin"|"$_ecos_sdk_host_bin"|"$_ecos_sdk_cmake_bin") ;;',
            "            *) _ecos_sdk_filtered_path=\"${_ecos_sdk_filtered_path}${_ecos_sdk_filtered_path:+:}${_ecos_sdk_path_entry}\" ;;",
            "        esac",
            "    done",
            "    printf '%s' \"$_ecos_sdk_filtered_path\"",
            ")",
            'if [ -n "$_ecos_sdk_path_remainder" ]; then',
            '    PATH="$_ecos_sdk_bin:$_ecos_sdk_cmake_bin:$_ecos_sdk_host_bin:$_ecos_sdk_path_remainder"',
            'else',
            '    PATH="$_ecos_sdk_bin:$_ecos_sdk_cmake_bin:$_ecos_sdk_host_bin"',
            'fi',
            "export PATH",
            "unset _ecos_sdk_bin _ecos_sdk_host_bin _ecos_sdk_cmake_bin _ecos_sdk_path_remainder _ecos_sdk_filtered_path _ecos_sdk_path_entry",
        ]
        if migrate_legacy_environment:
            lines.extend(
                [
                    f'if [ "${{ECOS_SDK_HOME-}}" = {shlex.quote(legacy_sdk_home)} ]; then',
                    "    unset ECOS_SDK_HOME",
                    "fi",
                ]
            )
        if shell == "zsh":
            lines.extend(
                [
                    "autoload -Uz compinit",
                    "(( $+functions[compdef] )) || compinit",
                ]
            )
        lines.append(f"source {shlex.quote(str(completion_file))}")
        return "\n".join(lines)
    if shell == "fish":
        lines = [
            f"fish_add_path {_fish_quote(bin_dir)} {_fish_quote(cmake_bin_dir)} {_fish_quote(host_bin_dir)}"
        ]
        if migrate_legacy_environment:
            lines.extend(
                [
                    f"if test \"$ECOS_SDK_HOME\" = {_fish_quote(legacy_sdk_home)}",
                    "    set -e ECOS_SDK_HOME",
                    "end",
                ]
            )
        lines.append(f"source {_fish_quote(str(completion_file))}")
        return "\n".join(lines)
    if shell == "powershell":
        lines = [
            f"$ecosSdkBin = {_powershell_quote(bin_dir)}",
            f"$ecosHostBin = {_powershell_quote(host_bin_dir)}",
            f"$ecosCMakeBin = {_powershell_quote(cmake_bin_dir)}",
            "$ecosPathSeparator = [IO.Path]::PathSeparator",
            "$ecosManagedPaths = @($ecosSdkBin, $ecosCMakeBin, $ecosHostBin)",
            "$ecosCurrentPaths = @($env:PATH -split $ecosPathSeparator | Where-Object { $_ -and ($_ -notin $ecosManagedPaths) })",
            "$env:PATH = ($ecosManagedPaths + $ecosCurrentPaths) -join $ecosPathSeparator",
        ]
        if migrate_legacy_environment:
            lines.extend(
                [
                    f"if ($env:ECOS_SDK_HOME -eq {_powershell_quote(legacy_sdk_home)}) {{",
                    "    Remove-Item Env:ECOS_SDK_HOME",
                    "}",
                ]
            )
        lines.extend(
            [
                f". {_powershell_quote(str(completion_file))}",
                "Remove-Variable ecosSdkBin, ecosHostBin, ecosCMakeBin, ecosPathSeparator, ecosManagedPaths, ecosCurrentPaths -ErrorAction SilentlyContinue",
            ]
        )
        return "\n".join(lines)
    raise InstallerError(f"unsupported shell: {shell}")


def _updated_config_content(existing: str, block: str, path: Path) -> str:
    start = existing.find(SHELL_CONFIG_BEGIN)
    end = existing.find(SHELL_CONFIG_END)
    if (start < 0) != (end < 0) or (start >= 0 and end < start):
        raise InstallerError(f"incomplete ECOS configuration block in {path}")
    managed = f"{SHELL_CONFIG_BEGIN}\n{block.rstrip()}\n{SHELL_CONFIG_END}"
    if start >= 0:
        end += len(SHELL_CONFIG_END)
        return existing[:start] + managed + existing[end:]
    separator = "" if not existing else ("\n" if existing.endswith("\n") else "\n\n")
    return f"{existing}{separator}{managed}\n"


def _remove_legacy_shell_configuration(existing: str, prefix: Path) -> str:
    sdk = str(prefix)
    legacy_lines = {
        f"export PATH={sdk}/bin:$PATH",
        f"export PATH={sdk}/toolchain/riscv/bin:$PATH",
        f"export PATH={sdk}/toolchain/riscv_unknown/bin:$PATH",
        f"export ECOS_SDK_HOME={sdk}",
        f"source {sdk}/bin/ecos-completion.zsh",
    }
    lines = existing.splitlines(keepends=True)
    removed_completion = any(
        line.strip() == f"source {sdk}/bin/ecos-completion.zsh" for line in lines
    )
    filtered = [line for line in lines if line.strip() not in legacy_lines]
    if removed_completion:
        filtered = [
            line for line in filtered if line.strip() != "# ECOS command completion"
        ]
    return "".join(filtered)


def _write_config_atomic(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    previous_mode = stat.S_IMODE(path.stat().st_mode) if path.exists() else 0o600
    with tempfile.NamedTemporaryFile(
        prefix=f".{path.name}.ecos-", dir=path.parent, delete=False
    ) as temporary:
        temporary_path = Path(temporary.name)
        temporary.write(content.encode("utf-8"))
    try:
        temporary_path.chmod(previous_mode)
        temporary_path.replace(path)
    finally:
        temporary_path.unlink(missing_ok=True)


def shell_reload_command(path: Path, shell: str) -> str:
    if shell in {"bash", "zsh", "fish"}:
        return f"source {shlex.quote(str(path))}"
    if shell == "powershell":
        return f". {_powershell_quote(str(path))}"
    raise InstallerError(f"unsupported shell: {shell}")


def configure_shell(
    prefix: Path,
    shell: str,
    *,
    home: Optional[Path] = None,
    profile: Optional[Path] = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    if shell == "none":
        return {
            "shell": "none",
            "state": "disabled",
            "changed": False,
            "config_file": None,
            "completion_file": None,
            "reload_command": None,
        }
    config_path = (profile or shell_config_path(shell, home)).expanduser().resolve()
    completion_file = prefix / COMPLETION_RELATIVE_ROOT / completion.COMPLETION_FILENAMES[shell]
    try:
        existing = config_path.read_text(encoding="utf-8") if config_path.is_file() else ""
    except UnicodeDecodeError as exc:
        raise InstallerError(f"shell configuration is not UTF-8: {config_path}") from exc
    migrated = (
        _remove_legacy_shell_configuration(existing, prefix)
        if shell in {"bash", "zsh"}
        else existing
    )
    legacy_prefix = toolchain.legacy_prefix().expanduser().resolve()
    if shell in {"bash", "zsh"} and legacy_prefix != prefix:
        migrated = _remove_legacy_shell_configuration(migrated, legacy_prefix)
    updated = _updated_config_content(
        migrated, shell_configuration_block(prefix, shell), config_path
    )
    changed = updated != existing
    if changed and not dry_run:
        _write_config_atomic(config_path, updated)
    return {
        "shell": shell,
        "state": "planned" if dry_run else "configured",
        "changed": changed,
        "config_file": str(config_path),
        "completion_file": str(completion_file),
        "reload_command": shell_reload_command(config_path, shell),
    }


def environment_commands(prefix: Path, shell: str) -> list[str]:
    if shell == "none":
        return []
    bin_dir = str(prefix / "bin")
    host_paths = [str(path) for path in dependencies.host_dependency_paths(prefix)]
    if shell in {"bash", "zsh"}:
        return [
            f"export PATH={shlex.quote(host_paths[1])}:$PATH",
            f"export PATH={shlex.quote(host_paths[0])}:$PATH",
            f"export PATH={shlex.quote(bin_dir)}:$PATH",
            f"source {shlex.quote(str(prefix / COMPLETION_RELATIVE_ROOT / completion.COMPLETION_FILENAMES[shell]))}",
        ]
    if shell == "fish":
        return [
            "fish_add_path "
            f"{_fish_quote(bin_dir)} {_fish_quote(host_paths[0])} {_fish_quote(host_paths[1])}",
            f"source {_fish_quote(str(prefix / COMPLETION_RELATIVE_ROOT / completion.COMPLETION_FILENAMES[shell]))}",
        ]
    if shell == "powershell":
        managed_paths = ", ".join(
            _powershell_quote(path)
            for path in (bin_dir, host_paths[0], host_paths[1])
        )
        return [
            f"$ecosManagedPaths = @({managed_paths})",
            "$ecosCurrentPaths = @($env:PATH -split [IO.Path]::PathSeparator | "
            "Where-Object { $_ -and ($_ -notin $ecosManagedPaths) })",
            "$env:PATH = ($ecosManagedPaths + $ecosCurrentPaths) -join "
            "[IO.Path]::PathSeparator",
            "Remove-Variable ecosManagedPaths, ecosCurrentPaths "
            "-ErrorAction SilentlyContinue",
            f". {_powershell_quote(str(prefix / COMPLETION_RELATIVE_ROOT / completion.COMPLETION_FILENAMES[shell]))}",
        ]
    raise InstallerError(f"unsupported shell format: {shell}")
