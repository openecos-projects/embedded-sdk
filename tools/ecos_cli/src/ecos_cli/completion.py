"""Shell completion generators for the ECOS command-line interface."""

from __future__ import annotations

from typing import Callable

from .resources.schemas import SCHEMA_KINDS

SUPPORTED_SHELLS = ("bash", "zsh", "fish", "powershell")
COMPLETION_FILENAMES = {
    "bash": "ecos.bash",
    "zsh": "_ecos",
    "fish": "ecos.fish",
    "powershell": "ecos.ps1",
}

ROOT_COMMANDS = (
    "sdk",
    "self",
    "toolchain",
    "project",
    "board",
    "target",
    "component",
    "driver",
    "device",
    "schema",
    "validate",
    "configure",
    "menuconfig",
    "build",
    "clean",
    "doctor",
    "flash",
    "monitor",
    "completion",
    "help",
)
TOOLCHAIN_COMMANDS = ("detect", "status", "install")
SDK_COMMANDS = (
    "available", "install", "update", "register", "list", "current", "use", "pin",
    "unregister", "uninstall", "doctor",
)
PROJECT_COMMANDS = ("list", "info", "create", "explain", "set-board", "set-target", "set-profile", "migrate")
RESOURCE_COMMANDS = ("list", "describe")
SCHEMA_COMMANDS = ("list", "describe", "validate")


def _bash() -> str:
    roots = " ".join(ROOT_COMMANDS)
    toolchains = " ".join(TOOLCHAIN_COMMANDS)
    sdks = " ".join(SDK_COMMANDS)
    projects = " ".join(PROJECT_COMMANDS)
    resources = " ".join(RESOURCE_COMMANDS)
    schemas = " ".join(SCHEMA_COMMANDS)
    schema_kinds = " ".join(SCHEMA_KINDS)
    return f'''# ECOS completion for Bash
_ecos_complete() {{
    local cur cmd sub candidates
    cur="${{COMP_WORDS[COMP_CWORD]}}"
    cmd="${{COMP_WORDS[1]-}}"
    sub="${{COMP_WORDS[2]-}}"

    if (( COMP_CWORD == 1 )); then
        candidates="{roots}"
    elif [[ "$cmd" == "toolchain" && $COMP_CWORD -eq 2 ]]; then
        candidates="{toolchains}"
    elif [[ "$cmd" == "self" && $COMP_CWORD -eq 2 ]]; then
        candidates="update"
    elif [[ "$cmd" == "self" && "$cur" == -* ]]; then
        candidates="--check --dry-run --rollback --prerelease --format --help"
    elif [[ "$cmd" == "sdk" && $COMP_CWORD -eq 2 ]]; then
        candidates="{sdks}"
    elif [[ "$cmd" == "project" && $COMP_CWORD -eq 2 ]]; then
        candidates="{projects}"
    elif [[ "$cmd" == "schema" && $COMP_CWORD -eq 2 ]]; then
        candidates="{schemas}"
    elif [[ "$cmd" == "schema" && ( "$sub" == "describe" || "$sub" == "validate" ) && $COMP_CWORD -eq 3 ]]; then
        candidates="{schema_kinds}"
    elif [[ "$cmd" == "schema" && "$cur" == -* ]]; then
        candidates="--format --help"
    elif [[ "$cmd" == "board" || "$cmd" == "target" || "$cmd" == "component" || "$cmd" == "driver" || "$cmd" == "device" ]]; then
        if (( COMP_CWORD == 2 )); then
            candidates="{resources}"
        elif [[ "$cur" == -* ]]; then
            candidates="--format --help"
        fi
    elif [[ "$cmd" == "completion" && $COMP_CWORD -eq 2 ]]; then
        candidates="bash zsh fish powershell"
    elif [[ "$cmd" == "build" && "$cur" == -* ]]; then
        candidates="--project --clean --format --help"
    elif [[ "$cmd" == "clean" && "$cur" == -* ]]; then
        candidates="--project --dry-run --format --help"
    elif [[ "$cmd" == "doctor" && "$cur" == -* ]]; then
        candidates="--project --format --help"
    elif [[ "$cmd" == "validate" && "$cur" == -* ]]; then
        candidates="--project --format --help"
    elif [[ "$cmd" == "configure" && "$cur" == -* ]]; then
        candidates="--project --dry-run --format --help"
    elif [[ "$cmd" == "menuconfig" && "$cur" == -* ]]; then
        candidates="--project --help"
    elif [[ "$cmd" == "flash" && "$cur" == -* ]]; then
        candidates="--project --device --format --help"
    elif [[ "$cmd" == "monitor" && "$cur" == -* ]]; then
        candidates="--project --port --baudrate --timeout --expect --format --help"
    elif [[ "$cmd" == "toolchain" && "$cur" == -* ]]; then
        case "$sub" in
            detect) candidates="--format --help" ;;
            status) candidates="--format --prefix --custom --help" ;;
            install) candidates="--format --prefix --cache-dir --archive --force --dry-run --help" ;;
        esac
    elif [[ "$cmd" == "sdk" && "$cur" == -* ]]; then
        case "$sub" in
            available) candidates="--prerelease --format --help" ;;
            install) candidates="--archive --sha256 --prefix --no-activate --dry-run --prerelease --format --help" ;;
            update) candidates="--check --dry-run --with-cli --project --prefix --no-activate --prerelease --format --help" ;;
            register) candidates="--name --kind --activate --replace --format --help" ;;
            list) candidates="--details --project --format --help" ;;
            current) candidates="--project --sdk --format --help" ;;
            pin) candidates="--project --format --help" ;;
            uninstall) candidates="--project --allow-pinned --dry-run --format --help" ;;
            *) candidates="--format --help" ;;
        esac
    elif [[ "$cmd" == "project" && "$cur" == -* ]]; then
        case "$sub" in
            explain) candidates="--board --format --help" ;;
            list) candidates="--example --format --help" ;;
            create) candidates="--name --path --board --target --profile --dry-run --force --format --help" ;;
            migrate) candidates="--project --rollback --dry-run --format --help" ;;
            info) candidates="--project --format --help" ;;
            set-board|set-target|set-profile) candidates="--project --dry-run --format --help" ;;
        esac
    else
        return 0
    fi
    COMPREPLY=( $(compgen -W "$candidates" -- "$cur") )
}}
complete -F _ecos_complete ecos
'''


def _zsh() -> str:
    roots = " ".join(ROOT_COMMANDS)
    toolchains = " ".join(TOOLCHAIN_COMMANDS)
    sdks = " ".join(SDK_COMMANDS)
    projects = " ".join(PROJECT_COMMANDS)
    resources = " ".join(RESOURCE_COMMANDS)
    schemas = " ".join(SCHEMA_COMMANDS)
    schema_kinds = " ".join(SCHEMA_KINDS)
    return f'''#compdef ecos
# ECOS completion for Zsh
_ecos() {{
    local -a candidates
    if (( CURRENT == 2 )); then
        candidates=({roots})
    elif [[ "$words[2]" == "toolchain" && $CURRENT -eq 3 ]]; then
        candidates=({toolchains})
    elif [[ "$words[2]" == "self" && $CURRENT -eq 3 ]]; then
        candidates=(update)
    elif [[ "$words[2]" == "self" && "$PREFIX" == -* ]]; then
        candidates=(--check --dry-run --rollback --prerelease --format --help)
    elif [[ "$words[2]" == "sdk" && $CURRENT -eq 3 ]]; then
        candidates=({sdks})
    elif [[ "$words[2]" == "project" && $CURRENT -eq 3 ]]; then
        candidates=({projects})
    elif [[ "$words[2]" == "schema" && $CURRENT -eq 3 ]]; then
        candidates=({schemas})
    elif [[ "$words[2]" == "schema" && ( "$words[3]" == "describe" || "$words[3]" == "validate" ) && $CURRENT -eq 4 ]]; then
        candidates=({schema_kinds})
    elif [[ "$words[2]" == "schema" && "$PREFIX" == -* ]]; then
        candidates=(--format --help)
    elif [[ "$words[2]" == "board" || "$words[2]" == "target" || "$words[2]" == "component" || "$words[2]" == "driver" || "$words[2]" == "device" ]]; then
        if (( CURRENT == 3 )); then
            candidates=({resources})
        elif [[ "$PREFIX" == -* ]]; then
            candidates=(--format --help)
        fi
    elif [[ "$words[2]" == "completion" && $CURRENT -eq 3 ]]; then
        candidates=(bash zsh fish powershell)
    elif [[ "$words[2]" == "build" && "$PREFIX" == -* ]]; then
        candidates=(--project --clean --format --help)
    elif [[ "$words[2]" == "clean" && "$PREFIX" == -* ]]; then
        candidates=(--project --dry-run --format --help)
    elif [[ "$words[2]" == "doctor" && "$PREFIX" == -* ]]; then
        candidates=(--project --format --help)
    elif [[ "$words[2]" == "validate" && "$PREFIX" == -* ]]; then
        candidates=(--project --format --help)
    elif [[ "$words[2]" == "configure" && "$PREFIX" == -* ]]; then
        candidates=(--project --dry-run --format --help)
    elif [[ "$words[2]" == "menuconfig" && "$PREFIX" == -* ]]; then
        candidates=(--project --help)
    elif [[ "$words[2]" == "flash" && "$PREFIX" == -* ]]; then
        candidates=(--project --device --format --help)
    elif [[ "$words[2]" == "monitor" && "$PREFIX" == -* ]]; then
        candidates=(--project --port --baudrate --timeout --expect --format --help)
    elif [[ "$words[2]" == "toolchain" && "$PREFIX" == -* ]]; then
        case "$words[3]" in
            detect) candidates=(--format --help) ;;
            status) candidates=(--format --prefix --custom --help) ;;
            install) candidates=(--format --prefix --cache-dir --archive --force --dry-run --help) ;;
        esac
    elif [[ "$words[2]" == "sdk" && "$PREFIX" == -* ]]; then
        case "$words[3]" in
            available) candidates=(--prerelease --format --help) ;;
            install) candidates=(--archive --sha256 --prefix --no-activate --dry-run --prerelease --format --help) ;;
            update) candidates=(--check --dry-run --with-cli --project --prefix --no-activate --prerelease --format --help) ;;
            register) candidates=(--name --kind --activate --replace --format --help) ;;
            list) candidates=(--details --project --format --help) ;;
            current) candidates=(--project --sdk --format --help) ;;
            pin) candidates=(--project --format --help) ;;
            uninstall) candidates=(--project --allow-pinned --dry-run --format --help) ;;
            *) candidates=(--format --help) ;;
        esac
    elif [[ "$words[2]" == "project" && "$PREFIX" == -* ]]; then
        case "$words[3]" in
            explain) candidates=(--board --format --help) ;;
            list) candidates=(--example --format --help) ;;
            create) candidates=(--name --path --board --target --profile --dry-run --force --format --help) ;;
            migrate) candidates=(--project --rollback --dry-run --format --help) ;;
            info) candidates=(--project --format --help) ;;
            set-board|set-target|set-profile) candidates=(--project --dry-run --format --help) ;;
        esac
    else
        return 0
    fi
    compadd -- $candidates
}}
compdef _ecos ecos
'''


def _fish() -> str:
    root_lines = "\n".join(
        f"complete -c ecos -f -n '__fish_use_subcommand' -a {command}"
        for command in ROOT_COMMANDS
    )
    toolchain_lines = "\n".join(
        f"complete -c ecos -f -n '__fish_seen_subcommand_from toolchain' -a {command}"
        for command in TOOLCHAIN_COMMANDS
    )
    sdk_lines = "\n".join(
        f"complete -c ecos -f -n '__fish_seen_subcommand_from sdk' -a {command}"
        for command in SDK_COMMANDS
    )
    project_lines = "\n".join(
        f"complete -c ecos -f -n '__fish_seen_subcommand_from project' -a {command}"
        for command in PROJECT_COMMANDS
    )
    resource_lines = "\n".join(
        f"complete -c ecos -f -n '__fish_seen_subcommand_from {resource}' -a {command}"
        for resource in ("board", "target", "component", "driver", "device")
        for command in RESOURCE_COMMANDS
    )
    schema_lines = "\n".join(
        f"complete -c ecos -f -n '__fish_seen_subcommand_from schema' -a {command}"
        for command in SCHEMA_COMMANDS
    )
    completion_lines = "\n".join(
        f"complete -c ecos -f -n '__fish_seen_subcommand_from completion' -a {shell}"
        for shell in SUPPORTED_SHELLS
    )
    return f'''# ECOS completion for Fish
{root_lines}
{toolchain_lines}
{sdk_lines}
complete -c ecos -f -n '__fish_seen_subcommand_from self' -a update
complete -c ecos -f -n '__fish_seen_subcommand_from self' -l format -a 'text json'
complete -c ecos -f -n '__fish_seen_subcommand_from sdk; and __fish_seen_subcommand_from install' -l archive -r
complete -c ecos -f -n '__fish_seen_subcommand_from sdk; and __fish_seen_subcommand_from install' -l sha256 -r
complete -c ecos -f -n '__fish_seen_subcommand_from sdk; and __fish_seen_subcommand_from install update' -l prefix -r
complete -c ecos -f -n '__fish_seen_subcommand_from sdk; and __fish_seen_subcommand_from install update' -l no-activate
complete -c ecos -f -n '__fish_seen_subcommand_from sdk self; and __fish_seen_subcommand_from available update install' -l prerelease
complete -c ecos -f -n '__fish_seen_subcommand_from sdk self; and __fish_seen_subcommand_from install update' -l dry-run
complete -c ecos -f -n '__fish_seen_subcommand_from update' -l check
complete -c ecos -f -n '__fish_seen_subcommand_from self; and __fish_seen_subcommand_from update' -l rollback
complete -c ecos -f -n '__fish_seen_subcommand_from sdk; and __fish_seen_subcommand_from update' -l with-cli
complete -c ecos -f -n '__fish_seen_subcommand_from sdk; and __fish_seen_subcommand_from list' -l details
complete -c ecos -f -n '__fish_seen_subcommand_from sdk; and __fish_seen_subcommand_from update list' -l project -r
complete -c ecos -f -n '__fish_seen_subcommand_from migrate' -l rollback
{project_lines}
{resource_lines}
{schema_lines}
{completion_lines}
complete -c ecos -f -n '__fish_seen_subcommand_from sdk; and __fish_seen_subcommand_from available install update register list current use pin unregister uninstall doctor' -l format -a 'text json'
complete -c ecos -f -n '__fish_seen_subcommand_from register' -l name -r
complete -c ecos -f -n '__fish_seen_subcommand_from register' -l kind -a 'checkout release'
complete -c ecos -f -n '__fish_seen_subcommand_from register' -l activate
complete -c ecos -f -n '__fish_seen_subcommand_from register' -l replace
complete -c ecos -f -n '__fish_seen_subcommand_from current pin' -l project -r
complete -c ecos -f -n '__fish_seen_subcommand_from current' -l sdk -r
complete -c ecos -f -n '__fish_seen_subcommand_from uninstall' -l dry-run
complete -c ecos -f -n '__fish_seen_subcommand_from uninstall' -l project -r
complete -c ecos -f -n '__fish_seen_subcommand_from uninstall' -l allow-pinned
complete -c ecos -f -n '__fish_seen_subcommand_from create' -l name -r
complete -c ecos -f -n '__fish_seen_subcommand_from create' -l path -r
complete -c ecos -f -n '__fish_seen_subcommand_from create' -l board -r
complete -c ecos -f -n '__fish_seen_subcommand_from create' -l target -r
complete -c ecos -f -n '__fish_seen_subcommand_from create' -l profile -r
complete -c ecos -f -n '__fish_seen_subcommand_from create' -l dry-run
complete -c ecos -f -n '__fish_seen_subcommand_from create' -l force
complete -c ecos -f -n '__fish_seen_subcommand_from create' -l format -a 'text json'
complete -c ecos -f -n '__fish_seen_subcommand_from project; and __fish_seen_subcommand_from list' -l example -r
complete -c ecos -f -n '__fish_seen_subcommand_from project; and __fish_seen_subcommand_from list explain' -l format -a 'text json'
complete -c ecos -f -n '__fish_seen_subcommand_from project; and __fish_seen_subcommand_from explain' -l board -r
complete -c ecos -f -n '__fish_seen_subcommand_from board target component driver device; and __fish_seen_subcommand_from list describe' -l format -a 'text json'
complete -c ecos -f -n '__fish_seen_subcommand_from schema; and __fish_seen_subcommand_from describe validate' -a '{" ".join(SCHEMA_KINDS)}'
complete -c ecos -f -n '__fish_seen_subcommand_from schema; and __fish_seen_subcommand_from list describe validate' -l format -a 'text json'
complete -c ecos -f -n '__fish_seen_subcommand_from info set-board set-target set-profile migrate' -l project -r
complete -c ecos -f -n '__fish_seen_subcommand_from set-board set-target set-profile migrate' -l dry-run
complete -c ecos -f -n '__fish_seen_subcommand_from info set-board set-target set-profile migrate' -l format -a 'text json'
complete -c ecos -f -n '__fish_seen_subcommand_from build' -l project -r
complete -c ecos -f -n '__fish_seen_subcommand_from build' -l clean
complete -c ecos -f -n '__fish_seen_subcommand_from build' -l format -a 'text json'
complete -c ecos -f -n '__fish_seen_subcommand_from clean' -l project -r
complete -c ecos -f -n '__fish_seen_subcommand_from clean' -l dry-run
complete -c ecos -f -n '__fish_seen_subcommand_from clean' -l format -a 'text json'
complete -c ecos -f -n '__fish_seen_subcommand_from doctor' -l project -r
complete -c ecos -f -n '__fish_seen_subcommand_from doctor' -l format -a 'text json'
complete -c ecos -f -n '__fish_seen_subcommand_from validate configure flash monitor' -l project -r
complete -c ecos -f -n '__fish_seen_subcommand_from validate configure flash monitor' -l format -a 'text json'
complete -c ecos -f -n '__fish_seen_subcommand_from menuconfig' -l project -r
complete -c ecos -f -n '__fish_seen_subcommand_from configure' -l dry-run
complete -c ecos -f -n '__fish_seen_subcommand_from flash' -l device -r
complete -c ecos -f -n '__fish_seen_subcommand_from monitor' -l port -r
complete -c ecos -f -n '__fish_seen_subcommand_from monitor' -l baudrate -r
complete -c ecos -f -n '__fish_seen_subcommand_from monitor' -l timeout -r
complete -c ecos -f -n '__fish_seen_subcommand_from monitor' -l expect -r
complete -c ecos -f -n '__fish_seen_subcommand_from toolchain; and __fish_seen_subcommand_from detect status install' -l format -a 'text json'
complete -c ecos -f -n '__fish_seen_subcommand_from status install' -l prefix -r
complete -c ecos -f -n '__fish_seen_subcommand_from status' -l custom -r
complete -c ecos -f -n '__fish_seen_subcommand_from install' -l cache-dir -r
complete -c ecos -f -n '__fish_seen_subcommand_from install' -l archive -r
complete -c ecos -f -n '__fish_seen_subcommand_from install' -l force
complete -c ecos -f -n '__fish_seen_subcommand_from install' -l dry-run
'''


def _powershell() -> str:
    roots = ", ".join(f"'{value}'" for value in ROOT_COMMANDS)
    toolchains = ", ".join(f"'{value}'" for value in TOOLCHAIN_COMMANDS)
    sdks = ", ".join(f"'{value}'" for value in SDK_COMMANDS)
    projects = ", ".join(f"'{value}'" for value in PROJECT_COMMANDS)
    resources = ", ".join(f"'{value}'" for value in RESOURCE_COMMANDS)
    schemas = ", ".join(f"'{value}'" for value in SCHEMA_COMMANDS)
    schema_kinds = ", ".join(f"'{value}'" for value in SCHEMA_KINDS)
    return f'''# ECOS completion for PowerShell
Register-ArgumentCompleter -Native -CommandName ecos -ScriptBlock {{
    param($wordToComplete, $commandAst, $cursorPosition)

    $words = @($commandAst.CommandElements | ForEach-Object {{ $_.Extent.Text }})
    $command = if ($words.Count -gt 1) {{ $words[1] }} else {{ '' }}
    $subcommand = if ($words.Count -gt 2) {{ $words[2] }} else {{ '' }}
    $candidates = @()

    if ($words.Count -le 2) {{
        $candidates = @({roots})
    }} elseif ($command -eq 'toolchain' -and $words.Count -le 3) {{
        $candidates = @({toolchains})
    }} elseif ($command -eq 'self' -and $words.Count -le 3) {{
        $candidates = @('update')
    }} elseif ($command -eq 'self' -and $wordToComplete.StartsWith('-')) {{
        $candidates = @('--check', '--dry-run', '--rollback', '--prerelease', '--format', '--help')
    }} elseif ($command -eq 'sdk' -and $words.Count -le 3) {{
        $candidates = @({sdks})
    }} elseif ($command -eq 'project' -and $words.Count -le 3) {{
        $candidates = @({projects})
    }} elseif ($command -eq 'schema' -and $words.Count -le 3) {{
        $candidates = @({schemas})
    }} elseif ($command -eq 'schema' -and $subcommand -in @('describe', 'validate') -and $words.Count -le 4) {{
        $candidates = @({schema_kinds})
    }} elseif ($command -eq 'schema' -and $wordToComplete.StartsWith('-')) {{
        $candidates = @('--format', '--help')
    }} elseif ($command -in @('board', 'target', 'component', 'driver', 'device') -and $words.Count -le 3) {{
        $candidates = @({resources})
    }} elseif ($command -in @('board', 'target', 'component', 'driver', 'device') -and $wordToComplete.StartsWith('-')) {{
        $candidates = @('--format', '--help')
    }} elseif ($command -eq 'completion' -and $words.Count -le 3) {{
        $candidates = @('bash', 'zsh', 'fish', 'powershell')
    }} elseif ($command -eq 'build' -and $wordToComplete.StartsWith('-')) {{
        $candidates = @('--project', '--clean', '--format', '--help')
    }} elseif ($command -eq 'clean' -and $wordToComplete.StartsWith('-')) {{
        $candidates = @('--project', '--dry-run', '--format', '--help')
    }} elseif ($command -eq 'doctor' -and $wordToComplete.StartsWith('-')) {{
        $candidates = @('--project', '--format', '--help')
    }} elseif ($command -eq 'validate' -and $wordToComplete.StartsWith('-')) {{
        $candidates = @('--project', '--format', '--help')
    }} elseif ($command -eq 'configure' -and $wordToComplete.StartsWith('-')) {{
        $candidates = @('--project', '--dry-run', '--format', '--help')
    }} elseif ($command -eq 'menuconfig' -and $wordToComplete.StartsWith('-')) {{
        $candidates = @('--project', '--help')
    }} elseif ($command -eq 'flash' -and $wordToComplete.StartsWith('-')) {{
        $candidates = @('--project', '--device', '--format', '--help')
    }} elseif ($command -eq 'monitor' -and $wordToComplete.StartsWith('-')) {{
        $candidates = @('--project', '--port', '--baudrate', '--timeout', '--expect', '--format', '--help')
    }} elseif ($command -eq 'toolchain' -and $wordToComplete.StartsWith('-')) {{
        $candidates = switch ($subcommand) {{
            'detect' {{ '--format', '--help' }}
            'status' {{ '--format', '--prefix', '--custom', '--help' }}
            'install' {{ '--format', '--prefix', '--cache-dir', '--archive', '--force', '--dry-run', '--help' }}
        }}
    }} elseif ($command -eq 'sdk' -and $wordToComplete.StartsWith('-')) {{
        $candidates = switch ($subcommand) {{
            'available' {{ '--prerelease', '--format', '--help' }}
            'install' {{ '--archive', '--sha256', '--prefix', '--no-activate', '--dry-run', '--prerelease', '--format', '--help' }}
            'update' {{ '--check', '--dry-run', '--with-cli', '--project', '--prefix', '--no-activate', '--prerelease', '--format', '--help' }}
            'register' {{ '--name', '--kind', '--activate', '--replace', '--format', '--help' }}
            'list' {{ '--details', '--project', '--format', '--help' }}
            'current' {{ '--project', '--sdk', '--format', '--help' }}
            'pin' {{ '--project', '--format', '--help' }}
            'uninstall' {{ '--project', '--allow-pinned', '--dry-run', '--format', '--help' }}
            default {{ '--format', '--help' }}
        }}
    }} elseif ($command -eq 'project' -and $wordToComplete.StartsWith('-')) {{
        $candidates = switch ($subcommand) {{
            'list' {{ '--example', '--format', '--help' }}
            'create' {{ '--name', '--path', '--board', '--target', '--profile', '--dry-run', '--force', '--format', '--help' }}
            'explain' {{ '--board', '--format', '--help' }}
            'migrate' {{ '--project', '--rollback', '--dry-run', '--format', '--help' }}
            'info' {{ '--project', '--format', '--help' }}
            'set-board' {{ '--project', '--dry-run', '--format', '--help' }}
            'set-target' {{ '--project', '--dry-run', '--format', '--help' }}
            'set-profile' {{ '--project', '--dry-run', '--format', '--help' }}
        }}
    }}

    $candidates |
        Where-Object {{ $_ -like "$wordToComplete*" }} |
        ForEach-Object {{
            [System.Management.Automation.CompletionResult]::new($_, $_, 'ParameterValue', $_)
        }}
}}
'''


GENERATORS: dict[str, Callable[[], str]] = {
    "bash": _bash,
    "zsh": _zsh,
    "fish": _fish,
    "powershell": _powershell,
}


def generate(shell: str) -> str:
    try:
        content = GENERATORS[shell]()
    except KeyError as exc:
        supported = ", ".join(SUPPORTED_SHELLS)
        raise ValueError(f"unsupported completion shell {shell}; choose: {supported}") from exc
    return content.rstrip() + "\n"
