"""Plan verified 3.x updates. Only an explicit request may change the managed CLI."""

from __future__ import annotations

import tempfile
from contextlib import nullcontext
from pathlib import Path
from typing import Any, Optional

from . import __version__, host_cli, installer, release_source, sdk_manifest, sdk_payload
from .sdk_registry import SdkRegistry
from .sdk_resolver import SdkResolver
from .upgrade_preview import project_impact


SDK_ID = "ecos-embedded-sdk"


def _fetch(
    release: dict[str, Any], directory: Path, progress: Optional[release_source.DownloadProgress],
) -> Path:
    if progress is None:
        return release_source.unpack_release(release, directory)
    return release_source.unpack_release(release, directory, progress=progress)


def available(*, prerelease: bool = False) -> dict[str, Any]:
    releases = release_source.available_releases(include_prerelease=prerelease)
    return {
        "releases": [
            {key: item.get(key) for key in ("version", "tag", "prerelease", "archive_size")}
            for item in releases
        ],
    }


def _select(version: Optional[str], prerelease: bool) -> dict[str, Any]:
    releases = release_source.available_releases(include_prerelease=prerelease)
    for item in releases:
        if version is None or item["version"] == version:
            return item
    if version is None:
        raise installer.InstallerError("no compatible ECOS SDK release was found")
    raise installer.InstallerError(
        f"SDK release {version!r} is unavailable in the selected channel"
    )


def _validate_release(source: Path, version: str) -> dict[str, Any]:
    _, manifest = sdk_manifest.validate_sdk_root(source)
    if (
        manifest["sdk_id"] != SDK_ID
        or manifest["channel"] != "release"
        or manifest["sdk_version"] != version
    ):
        raise installer.InstallerError(
            f"release manifest does not identify {SDK_ID} {version} in the release channel"
        )
    return manifest


def _preview_destination(
    registry: SdkRegistry, target: Path, version: str, activate: bool, *, verify_files: bool,
) -> None:
    """Catch local conflicts before fetching a ZIP, including during online preview."""
    if target.is_symlink() or target.resolve() != target:
        raise installer.InstallerError(f"SDK destination is redirected: {target}")
    identity = {"sdk_id": SDK_ID, "sdk_version": version, "channel": "release"}
    if target.exists():
        sdk_payload.verify_existing(target, SDK_ID, version, check_files=verify_files)
    registry.preview_registration(target, identity, kind="release", activate=activate)


def _managed_host() -> Path:
    package = Path(__file__).resolve().parent
    host = package.parent.parent.parent.parent
    if package != host / host_cli.PACKAGE:
        raise installer.InstallerError(
            "no managed host CLI found, use the SDK installer to bootstrap the CLI"
        )
    return host


def _recovery_hint(host: Path) -> str:
    return (
        "Unfinished CLI installation. From the extracted SDK run "
        f'python tools/install.py --cli-only --host-prefix "{host}" --dry-run '
        "and repeat without --dry-run to recover."
    )


def _cli_plan(
    host: Path, *, source: Optional[Path] = None, release: Optional[dict[str, Any]] = None,
) -> dict[str, Any]:
    """Version metadata is sufficient for previews only."""
    if source is None:
        assert release is not None
        identity = release_source.cli_metadata(release)
        if identity is None:
            with tempfile.TemporaryDirectory(prefix="ecos-cli-preview-") as directory:
                package = _fetch(release, Path(directory), None)
                _validate_release(package, release["version"])
                return _cli_plan(host, source=package)
        required = {"major": int(identity[0].split(".")[0]), "schema_version": identity[1]}
        plan = installer.plan_cli_identity(host, identity, required)
    else:
        plan = installer.plan_host_cli(source, host)
    if plan.get("recovery_pending"):
        raise installer.InstallerError(_recovery_hint(host))
    if not plan["installed_version"]:
        raise installer.InstallerError("managed CLI package is missing, rerun the SDK installer")
    return plan


def _cli_impact(plan: dict[str, Any], *, applied: bool = False) -> dict[str, Any]:
    newer = plan["action"] == "upgrade"
    return {
        "current_version": plan["installed_version"],
        "version": plan["incoming_version"],
        "action": "upgrade" if newer else "keep",
        "update_available": newer,
        "changed": applied and newer,
    }


def _deploy(
    registry: SdkRegistry, state: dict[str, Any], source: Path, target: Path,
    version: str, activate: bool, dry_run: bool,
    cli_host: Optional[Path] = None,
) -> dict[str, Any]:
    identity = _validate_release(source, version)
    installer.validate_layout(source, target)
    if target.is_symlink() or target.resolve() != target:
        raise installer.InstallerError(f"SDK destination is redirected: {target}")
    registry.preview_registration(target, identity, kind="release", activate=activate)
    if dry_run:
        sdk_payload.preview_reuse(source, target, identity)
        return {"state": "planned", "changed": False}

    # The installed CLI owns dependencies and launchers. Never run the downloaded installer.
    plan = _cli_plan(cli_host, source=source) if cli_host else None
    publish = (
        installer._publish_cli(source, cli_host, plan)
        if cli_host and plan and plan["action"] == "upgrade" else nullcontext()
    )
    result = installer.install_sdk_core(source, target)
    # Registration is last. A failed health check or registry write unwinds both.
    with installer.sdk_registration_transaction(registry, result), publish:
        registered = registry.register(
            target, kind="release", activate=activate, expected_state=state
        )
    installation = result["sdk_installation"]
    return {
        "state": installation["state"],
        "digest": installation["digest"],
        "active": registered["active"],
        "changed": (
            installation["state"] == "installed" or registered["changed"]
            or (plan is not None and plan["action"] == "upgrade")
        ),
        **({"cli": _cli_impact(plan, applied=True)} if plan else {}),
    }


def install(
    registry: SdkRegistry,
    *,
    version: Optional[str] = None,
    prefix: Optional[Path] = None,
    prerelease: bool = False,
    activate: bool = True,
    dry_run: bool = False,
    check: bool = False,
    archive: Optional[Path] = None,
    sha256: Optional[str] = None,
    with_cli: bool = False,
    project: Optional[Path] = None,
    progress: Optional[release_source.DownloadProgress] = None,
) -> dict[str, Any]:
    """An explicit version installs side by side. An update only moves forward."""
    state = registry.load()
    current = state["active"]
    current_version = None
    release = None
    updating = version is None
    if (archive is None) != (sha256 is None) or (updating and archive is not None):
        raise installer.InstallerError("offline installation requires VERSION, --archive and --sha256")
    if with_cli and not updating:
        raise installer.InstallerError("--with-cli is only supported for sdk update")
    host = _managed_host() if with_cli else None
    if host:
        if host_cli.previous_files(host, installer._cli_paths()):
            raise installer.InstallerError(_recovery_hint(host))
        if not host_cli.installed_identity(host):
            raise installer.InstallerError("managed CLI package is missing, rerun the SDK installer")
    if updating:
        if current:
            context = SdkResolver(registry).resolve_registered(current, source="sdk.update")
            if context.sdk_id != SDK_ID:
                raise installer.InstallerError("the active SDK does not match the ECOS release feed")
            current_version = context.version
            if prefix is None and context.kind == "release" and context.root.name == context.version:
                prefix = context.root.parent
        release = _select(None, prerelease)
        version = release["version"]
    else:
        version = version.removeprefix("v")
        release_source.version_key(version)
        if archive is None:
            release = _select(version, prerelease)

    data: dict[str, Any] = {
        "active": current, "version": version, "changed": False, "dry_run": dry_run,
        "active_before": current,
        "active_after": version if activate else current,
        "source": "archive" if archive is not None else "github",
        "archive_size": release.get("archive_size") if release else None,
    }
    if updating:
        newer = current_version is None or (
            release_source.version_key(version) > release_source.version_key(current_version)
        )
        data.update(current_version=current_version, update_available=newer, check=check)
        if not newer:
            data["active_after"] = current
        if check or dry_run:
            next_default = version if newer and activate else current_version
            data["project"] = project_impact(registry, project, next_default)
            data["cli"] = {"current_version": __version__, "action": "keep", "changed": False}
            if host:
                from . import cli_rollback

                data["cli"] = {
                    **_cli_impact(_cli_plan(host, release=release)),
                    "compatibility": "identity-checked",
                    "rollback_available": cli_rollback.available(host),
                }
        if check or not newer:
            data["state"] = "available" if newer else "up-to-date"
            if host and not (check or dry_run):
                # SDK and CLI versions are independent. Never downgrade either.
                cli = _update_from_release(host, release, progress)
                data.update(cli=cli, changed=cli["changed"])
            return data

    base = prefix or installer.default_install_base()
    target = installer.versioned_install_path(base, version)
    data.update(root=str(target), activate=activate)
    _preview_destination(registry, target, version, activate, verify_files=dry_run and archive is None)
    if dry_run and archive is None:
        data["state"] = "planned"
        return data
    with tempfile.TemporaryDirectory(prefix="ecos-sdk-") as directory:
        if archive is not None and sha256 is not None:
            source = release_source.load_local_release(archive, sha256, Path(directory))
        else:
            assert release is not None
            source = _fetch(release, Path(directory), progress)
        data.update(_deploy(registry, state, source, target, version, activate, dry_run, host))
    return data


def _update_from_release(
    host: Path, release: dict[str, Any], progress: Optional[release_source.DownloadProgress],
) -> dict[str, Any]:
    with tempfile.TemporaryDirectory(prefix="ecos-cli-") as directory:
        source = _fetch(release, Path(directory), progress)
        _validate_release(source, release["version"])
        plan = _cli_plan(host, source=source)
        if plan["action"] == "upgrade":
            installer.install_host_cli(source, host, expected_plan=plan)
        return _cli_impact(plan, applied=True)


def update_cli(
    *, check: bool, dry_run: bool, prerelease: bool, rollback: bool = False,
    progress: Optional[release_source.DownloadProgress] = None,
) -> dict[str, Any]:
    """Check the local journal first, including when the release service is offline."""
    from . import cli_rollback

    host = _managed_host()
    previous = host_cli.previous_files(host, installer._cli_paths())
    preview = check or dry_run
    if previous:
        if not preview:
            raise installer.InstallerError(_recovery_hint(host))
        identity = host_cli.installed_identity(host, previous)
        return {
            "root": str(host), "source": "local", "current_version": identity[0] if identity else None,
            "version": None, "state": "recovery-pending", "recovery_pending": True,
            "suggestion": _recovery_hint(host), "changed": False, "update_available": None,
            "check": check, "dry_run": dry_run, "rollback_available": False,
        }
    if not host_cli.installed_identity(host):
        raise installer.InstallerError("managed CLI package is missing, rerun the SDK installer")
    if rollback:
        return cli_rollback.rollback(host, dry_run=dry_run)

    release = _select(None, prerelease)
    impact = (
        _cli_impact(_cli_plan(host, release=release)) if preview
        else _update_from_release(host, release, progress)
    )
    return {
        "root": str(host),
        "source": "github",
        "archive_size": release.get("archive_size"),
        **impact,
        "check": check,
        "dry_run": dry_run,
        "recovery_pending": False,
        "rollback_available": cli_rollback.available(host),
        "state": "updated" if impact["changed"] else (
            "available" if impact["update_available"] else "up-to-date"
        ),
    }
