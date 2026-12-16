"""Deterministic SDK selection and project pin handling."""

from __future__ import annotations

import json
import os
import stat
import tempfile
from dataclasses import replace
from pathlib import Path
from typing import Any, Mapping, Optional

from . import sdk_manifest
from .sdk_context import SdkContext
from .sdk_registry import (
    SdkRegistrationNotFound,
    SdkRegistry,
    SdkRegistryError,
    find_registration,
    matches_registration,
    registered_context,
)


PROJECT_PIN_RELATIVE_PATH = Path(".ecos") / "sdk.json"
PROJECT_PIN_SCHEMA_VERSION = 1


class SdkResolutionError(RuntimeError):
    """No valid SDK can be selected from the configured sources."""


def _read_project_pin(path: Path) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise SdkResolutionError(f"cannot read project SDK pin {path}: {exc}") from exc
    except (ValueError, RecursionError) as exc:
        raise SdkResolutionError(f"cannot parse project SDK pin {path}: {exc}") from exc
    return validate_project_pin(path, payload)


def validate_project_pin(path: Path, payload: Any) -> dict[str, Any]:
    if (
        not isinstance(payload, dict)
        or payload.get("schema_version") != PROJECT_PIN_SCHEMA_VERSION
    ):
        raise SdkResolutionError(f"unsupported project SDK pin schema: {path}")
    required = {"registration", "sdk_id", "sdk_version"}
    missing = sorted(required - payload.keys())
    if missing:
        raise SdkResolutionError(
            f"project SDK pin {path} is missing: {', '.join(missing)}"
        )
    invalid = [
        field
        for field in sorted(required)
        if not isinstance(payload[field], str) or not payload[field]
    ]
    if invalid:
        raise SdkResolutionError(
            f"project SDK pin {path} fields must be non-empty strings: "
            f"{', '.join(invalid)}"
        )
    return payload


def find_project_pin(start: Path) -> Optional[tuple[Path, dict[str, Any]]]:
    current = start.expanduser().resolve()
    if current.is_file():
        current = current.parent
    for directory in (current, *current.parents):
        candidate = directory / PROJECT_PIN_RELATIVE_PATH
        if candidate.is_file():
            return candidate, _read_project_pin(candidate)
    return None


def project_pin_payload(context: SdkContext) -> dict[str, Any]:
    if not context.registration_name:
        raise SdkResolutionError("project pin requires a registered SDK")
    return {
        "schema_version": PROJECT_PIN_SCHEMA_VERSION,
        "registration": context.registration_name,
        "sdk_id": context.sdk_id,
        "sdk_version": context.version,
    }


def write_project_pin(project: Path, context: SdkContext) -> dict[str, Any]:
    from .project_index import publish_pin

    with publish_pin(project.expanduser().resolve(), context):
        return _write_pin_file(project, context)


def _write_pin_file(project: Path, context: SdkContext) -> dict[str, Any]:
    project_root = project.expanduser().resolve()
    if not project_root.is_dir():
        raise SdkResolutionError(f"project directory does not exist: {project_root}")
    payload = project_pin_payload(context)
    if os.path.lexists(project_root / ".ecos" / "project.yml"):
        from .project_metadata import (
            ProjectMetadataError,
            ProjectNotFound,
            load_project_metadata,
        )

        try:
            _, metadata = load_project_metadata(project_root)
        except (ProjectMetadataError, ProjectNotFound, UnicodeError) as exc:
            raise SdkResolutionError(str(exc)) from exc
        sdk = metadata["sdk"]
        if sdk["id"] != context.sdk_id or sdk["version"] != context.version:
            raise SdkResolutionError(
                f"Project requires SDK {sdk['id']} {sdk['version']}, "
                f"selected {context.sdk_id} {context.version}. "
                "Run 'ecos project migrate' to change the project SDK."
            )
    path = project_root / PROJECT_PIN_RELATIVE_PATH
    content = json.dumps(payload, indent=2, ensure_ascii=False, sort_keys=True) + "\n"
    if path.parent.resolve() != path.parent or path.is_symlink():
        raise SdkResolutionError(f"refusing a redirected project pin: {path}")
    try:
        existing = path.read_text(encoding="utf-8") if path.is_file() else None
    except UnicodeError as exc:
        raise SdkResolutionError(f"invalid encoding in project SDK pin {path}") from exc
    if existing == content:
        changed = False
    else:
        path.parent.mkdir(parents=True, exist_ok=True)
        previous_mode = stat.S_IMODE(path.stat().st_mode) if path.exists() else 0o644
        temporary_path = None
        try:
            with tempfile.NamedTemporaryFile(
                prefix=f".{path.name}.", dir=path.parent, delete=False
            ) as temporary:
                temporary_path = Path(temporary.name)
                temporary.write(content.encode("utf-8"))
            temporary_path.chmod(previous_mode)
            temporary_path.replace(path)
        finally:
            if temporary_path is not None:
                temporary_path.unlink(missing_ok=True)
        changed = True
    return {
        "path": str(path),
        "changed": changed,
        "pin": payload,
    }


class SdkResolver:
    def __init__(
        self,
        registry: Optional[SdkRegistry] = None,
        *,
        environ: Optional[Mapping[str, str]] = None,
        checkout_hint: Optional[Path] = None,
    ) -> None:
        self.registry = registry or SdkRegistry()
        self.environ = os.environ if environ is None else environ
        self.checkout_hint = checkout_hint

    def _registered_context(
        self, name: str, entry: dict[str, Any], source: str
    ) -> SdkContext:
        try:
            return replace(
                registered_context(name, entry, source=source), registry_path=self.registry.path
            )
        except SdkRegistryError as exc:
            raise SdkResolutionError(str(exc)) from exc

    def resolve_registered(
        self, selector: str, *, source: str = "explicit"
    ) -> SdkContext:
        """Select a registered SDK by name, version or ID without path fallback."""
        try:
            name, entry = self.registry.find(selector)
        except SdkRegistryError as exc:
            raise SdkResolutionError(str(exc)) from exc
        return self._registered_context(name, entry, source)

    def _selector_context(self, selector: str) -> SdkContext:
        try:
            registrations = self.registry.registrations()
            name, entry = find_registration(registrations, selector)
        except SdkRegistrationNotFound:
            pass
        except SdkRegistryError as exc:
            raise SdkResolutionError(str(exc)) from exc
        else:
            return self._registered_context(name, entry, "explicit")

        candidate = Path(selector).expanduser()
        if not candidate.exists():
            raise SdkResolutionError(
                f"SDK selected by --sdk is not registered and is not a path: {selector}"
            )
        try:
            context = sdk_manifest.context_from_root(
                candidate, kind="checkout", source="explicit-path"
            )
        except (sdk_manifest.SdkManifestError, UnicodeError) as exc:
            raise SdkResolutionError(
                f"SDK selected by --sdk path is invalid: {exc}"
            ) from exc

        # Several versions can have been registered from the same checkout.
        stale = []
        for name, entry in registrations.items():
            if Path(entry["root"]).expanduser().resolve() != context.root:
                continue
            if matches_registration(context, entry):
                return replace(
                    context, kind=entry["kind"], registration_name=name,
                    registry_path=self.registry.path,
                )
            stale.append(name)
        if stale:
            raise SdkResolutionError(
                f"SDK selected by explicit-path no longer matches registration {', '.join(stale)}"
            )
        return context

    def resolve(
        self,
        *,
        explicit: Optional[str] = None,
        project: Optional[Path] = None,
    ) -> SdkContext:
        if explicit:
            return self._selector_context(explicit)

        project_pin = find_project_pin(project or Path.cwd())
        if project_pin:
            path, pin = project_pin
            try:
                name, entry = self.registry.find(pin["registration"], exact=True)
            except SdkRegistryError as exc:
                raise SdkResolutionError(
                    f"SDK selected by project pin {path} is unavailable: {exc}"
                ) from exc
            context = self._registered_context(name, entry, f"project:{path}")
            if context.sdk_id != pin["sdk_id"] or context.version != pin["sdk_version"]:
                raise SdkResolutionError(
                    f"SDK selected by project pin {path} does not match its recorded identity"
                )
            return context

        configured = self.environ.get("ECOS_SDK_HOME")
        if configured:
            try:
                return sdk_manifest.context_from_root(
                    Path(configured),
                    kind="checkout",
                    source="environment:ECOS_SDK_HOME",
                )
            except sdk_manifest.SdkManifestError as exc:
                raise SdkResolutionError(
                    f"SDK selected by ECOS_SDK_HOME is invalid: {exc}"
                ) from exc

        try:
            registry = self.registry.load()
        except SdkRegistryError as exc:
            raise SdkResolutionError(f"cannot use SDK registry: {exc}") from exc
        active = registry["active"]
        if active:
            return self._registered_context(
                active, registry["sdks"][active], "active-registration"
            )

        if self.checkout_hint and (
            self.checkout_hint / sdk_manifest.MANIFEST_RELATIVE_PATH
        ).is_file():
            try:
                context = sdk_manifest.context_from_root(
                    self.checkout_hint,
                    kind="checkout",
                    source="checkout-entry",
                )
            except sdk_manifest.SdkManifestError as exc:
                raise SdkResolutionError(
                    f"SDK checkout inferred from CLI entry is invalid: {exc}"
                ) from exc
            if context.channel == "development":
                return context

        raise SdkResolutionError(
            "no SDK is selected; register one with 'ecos sdk register PATH --activate'"
        )
