"""Plan and install verified 3.x SDK releases without changing the host CLI."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path
from typing import Any, Optional

from . import installer, release_source, sdk_manifest
from .sdk_registry import SdkRegistry
from .sdk_resolver import SdkResolver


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
    registry: SdkRegistry, target: Path, version: str, activate: bool,
) -> None:
    """Catch local conflicts before fetching a ZIP, including during online preview."""
    if target.is_symlink() or target.resolve() != target:
        raise installer.InstallerError(f"SDK destination is redirected: {target}")
    identity = {"sdk_id": SDK_ID, "sdk_version": version, "channel": "release"}
    if target.exists():
        marker = target / installer.INSTALL_MARKER
        if marker.is_symlink() or not marker.is_file():
            raise installer.InstallerError(f"missing or unsafe SDK installation marker: {marker}")
        try:
            record = json.loads(marker.read_text(encoding="utf-8"))
        except (ValueError, RecursionError) as exc:
            raise installer.InstallerError(f"invalid SDK installation marker: {marker}") from exc
        if (
            not isinstance(record, dict) or record.get("sdk_id") != SDK_ID
            or record.get("sdk_version") != version
        ):
            raise installer.InstallerError(f"SDK installation marker does not match {version}: {marker}")
    registry.preview_registration(target, identity, kind="release", activate=activate)


def _deploy(
    registry: SdkRegistry, state: dict[str, Any], source: Path, target: Path,
    version: str, activate: bool, dry_run: bool,
) -> dict[str, Any]:
    identity = _validate_release(source, version)
    installer.validate_layout(source, target)
    if target.is_symlink() or target.resolve() != target:
        raise installer.InstallerError(f"SDK destination is redirected: {target}")
    registry.preview_registration(target, identity, kind="release", activate=activate)
    if dry_run:
        return {"state": "planned", "changed": False}

    # The installed CLI owns dependencies and launchers. Never run the downloaded installer.
    result = installer.install_sdk_core(source, target)
    with installer.sdk_registration_transaction(registry, result):
        registered = registry.register(
            target, kind="release", activate=activate, expected_state=state
        )
    installation = result["sdk_installation"]
    return {
        "state": installation["state"],
        "digest": installation["digest"],
        "active": registered["active"],
        "changed": installation["state"] == "installed" or registered["changed"],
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
        if check or not newer:
            data["state"] = "available" if newer else "up-to-date"
            return data

    base = prefix or installer.default_install_base()
    target = installer.versioned_install_path(base, version)
    data.update(root=str(target), activate=activate)
    _preview_destination(registry, target, version, activate)
    if dry_run and archive is None:
        data["state"] = "planned"
        return data
    with tempfile.TemporaryDirectory(prefix="ecos-sdk-") as directory:
        if archive is not None and sha256 is not None:
            source = release_source.load_local_release(archive, sha256, Path(directory))
        else:
            assert release is not None
            source = _fetch(release, Path(directory), progress)
        data.update(_deploy(registry, state, source, target, version, activate, dry_run))
    return data


def update_cli(
    *, check: bool, dry_run: bool, prerelease: bool,
    progress: Optional[release_source.DownloadProgress] = None,
) -> dict[str, Any]:
    """Compare the bundled Python version independently of the SDK version."""
    # Only replace the managed CLI that imported this file. A source checkout,
    # pip installation or a redirected environment must never target a different CLI.
    package = Path(__file__).resolve().parent
    host = package.parent.parent.parent.parent
    if (
        package != host / "lib/ecos/cli/ecos_cli"
        or not (host / installer.HOST_LAUNCH_RELATIVE_PATH).is_file()
    ):
        raise installer.InstallerError(
            "no managed host CLI found, use the SDK installer to bootstrap the CLI"
        )
    release = _select(None, prerelease)
    with tempfile.TemporaryDirectory(prefix="ecos-cli-") as directory:
        source = _fetch(release, Path(directory), progress)
        _validate_release(source, release["version"])
        plan = installer.plan_host_cli(source, host)
        if not plan["installed_version"]:
            raise installer.InstallerError("managed CLI package is missing, rerun the SDK installer")
        newer = plan["action"] == "upgrade"
        changed = newer and not (check or dry_run)
        if changed:
            installer.install_host_cli(source, host, expected_plan=plan)
        return {
            "root": str(host),
            "source": "github",
            "archive_size": release.get("archive_size"),
            "current_version": plan["installed_version"],
            "version": plan["incoming_version"],
            "update_available": newer,
            "check": check,
            "dry_run": dry_run,
            "changed": changed,
            "state": "updated" if changed else ("available" if newer else "up-to-date"),
        }
