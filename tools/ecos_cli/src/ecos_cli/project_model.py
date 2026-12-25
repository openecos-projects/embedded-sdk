"""Resolve an ECOS project into one validated, deterministic build model."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any, Iterable, Optional

import yaml

from . import project
from . import schema_contract
from . import toolchain as toolchain_support
from .sdk_context import SdkContext


MODEL_SCHEMA_VERSION = 1
SUPPORTED_BUILD_OUTPUTS = {
    "elf",
    "bin",
    "hex",
    "txt",
    "map",
    "size",
    "compile_commands",
}
REQUIRED_BUILD_OUTPUTS = {"elf", "bin", "hex", "map", "size", "compile_commands"}
COMPONENT_RESOURCE_NAMES = ("arch", "components", "hal", "drivers", "devices", "boards", "environments")
CMAKE_TARGET_PATTERN = re.compile(r"^ecos(?:::[a-z][a-z0-9_]*){2,}$")
GPIO_CONTROLLER_MAX = 3
GPIO_PIN_MAX = 255


class ProjectModelError(RuntimeError):
    """Base error for project model resolution."""


class ManifestValidationError(ProjectModelError):
    """A project resource manifest is malformed or unsafe."""


class CapabilityMismatchError(ProjectModelError):
    """The selected hardware cannot satisfy an application requirement."""


class ComponentResolutionError(ProjectModelError):
    """A component dependency cannot be resolved."""


class ToolchainResolutionError(ProjectModelError):
    """The Target toolchain declaration conflicts with the selected SDK."""


def _read_manifest(
    path: Path, kind: str, *, validate_schema: bool = True
) -> dict[str, Any]:
    try:
        value = yaml.safe_load(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise ManifestValidationError(f"cannot read {kind} manifest {path}: {exc}") from exc
    except yaml.YAMLError as exc:
        raise ManifestValidationError(f"invalid {kind} manifest YAML {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise ManifestValidationError(f"{kind} manifest must be a mapping: {path}")
    if validate_schema:
        try:
            schema_contract.validate_manifest(kind.lower(), value, path)
        except schema_contract.SchemaValidationError as exc:
            raise ManifestValidationError(str(exc)) from exc
    return value


def _check_keys(
    value: dict[str, Any], allowed: set[str], *, kind: str, path: Path
) -> None:
    unknown = sorted(set(value).difference(allowed))
    if unknown:
        raise ManifestValidationError(
            f"{kind} manifest contains unsupported fields at {path}: "
            + ", ".join(unknown)
        )


def _string(value: Any, field: str, path: Path, *, optional: bool = False) -> Optional[str]:
    if value is None and optional:
        return None
    if not isinstance(value, str) or not value:
        raise ManifestValidationError(
            f"{field} must be a non-empty string in {path}"
        )
    return value


def _string_list(value: Any, field: str, path: Path) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list) or not all(
        isinstance(item, str) and item for item in value
    ):
        raise ManifestValidationError(f"{field} must be a string list in {path}")
    if len(value) != len(set(value)):
        raise ManifestValidationError(f"{field} contains duplicate values in {path}")
    return list(value)


def _mapping(value: Any, field: str, path: Path) -> dict[str, Any]:
    if value is None:
        return {}
    if not isinstance(value, dict) or not all(isinstance(key, str) for key in value):
        raise ManifestValidationError(f"{field} must be a mapping in {path}")
    return dict(value)


def _debug_configuration(value: Any, field: str, path: Path) -> Optional[dict[str, Any]]:
    if value is None:
        return None
    debug = _mapping(value, field, path)
    _check_keys(debug, {"adapter", "server_address", "stop_at_entry"}, kind=field, path=path)
    if debug.get("adapter") != "cppdbg":
        raise ManifestValidationError(f"{field}.adapter must be cppdbg in {path}")
    address = _string(debug.get("server_address"), f"{field}.server_address", path)
    if not re.fullmatch(r"\S+:\d+", address or ""):
        raise ManifestValidationError(f"{field}.server_address must be HOST:PORT in {path}")
    stop = debug.get("stop_at_entry", False)
    if not isinstance(stop, bool):
        raise ManifestValidationError(f"{field}.stop_at_entry must be boolean in {path}")
    return {"adapter": "cppdbg", "server_address": address, "stop_at_entry": stop}


def _integer(value: Any, field: str, path: Path) -> int:
    if isinstance(value, bool):
        raise ManifestValidationError(f"{field} must be an integer in {path}")
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        text = value.strip().upper()
        multiplier = 1
        if text.endswith("K"):
            multiplier, text = 1024, text[:-1]
        elif text.endswith("M"):
            multiplier, text = 1024 * 1024, text[:-1]
        try:
            return int(text, 0) * multiplier
        except ValueError as exc:
            raise ManifestValidationError(
                f"{field} must be an integer in {path}: {value!r}"
            ) from exc
    raise ManifestValidationError(f"{field} must be an integer in {path}")


def _resolved_path(
    root: Path,
    value: str,
    field: str,
    manifest_path: Path,
    *,
    allowed_root: Optional[Path] = None,
    must_be_file: bool = True,
) -> Path:
    declared = Path(value)
    candidate = declared if declared.is_absolute() else root / declared
    resolved = candidate.resolve()
    boundary = (allowed_root or root).resolve()
    try:
        resolved.relative_to(boundary)
    except ValueError as exc:
        raise ManifestValidationError(
            f"{field} resolves outside {boundary}: {value!r} in {manifest_path}"
        ) from exc
    if must_be_file and not resolved.is_file():
        raise ManifestValidationError(
            f"{field} does not name an existing file: {resolved}"
        )
    if not must_be_file and not resolved.is_dir():
        raise ManifestValidationError(
            f"{field} does not name an existing directory: {resolved}"
        )
    return resolved


def _path_list(
    root: Path,
    values: Any,
    field: str,
    manifest_path: Path,
    *,
    allowed_root: Optional[Path] = None,
    directories: bool = False,
) -> list[Path]:
    declared = _string_list(values, field, manifest_path)
    return [
        _resolved_path(
            root,
            item,
            field,
            manifest_path,
            allowed_root=allowed_root,
            must_be_file=not directories,
        )
        for item in declared
    ]


def _gpio_demo_endpoint(
    value: Any,
    field: str,
    path: Path,
    *,
    level_field: str,
) -> dict[str, Any]:
    endpoint = _mapping(value, field, path)
    _check_keys(
        endpoint,
        {"controller", "pin", "label", level_field},
        kind=field,
        path=path,
    )
    controller = _integer(endpoint.get("controller"), f"{field}.controller", path)
    pin = _integer(endpoint.get("pin"), f"{field}.pin", path)
    label = _string(endpoint.get("label"), f"{field}.label", path)
    level = _string(endpoint.get(level_field), f"{field}.{level_field}", path)
    assert label is not None
    assert level is not None
    if not 0 <= controller <= GPIO_CONTROLLER_MAX:
        raise ManifestValidationError(
            f"{field}.controller must be between 0 and {GPIO_CONTROLLER_MAX} in {path}"
        )
    if not 0 <= pin <= GPIO_PIN_MAX:
        raise ManifestValidationError(
            f"{field}.pin must be between 0 and {GPIO_PIN_MAX} in {path}"
        )
    if any(ord(character) < 0x20 or ord(character) > 0x7E for character in label):
        raise ManifestValidationError(f"{field}.label must be printable ASCII in {path}")
    if level not in {"low", "high"}:
        raise ManifestValidationError(
            f"{field}.{level_field} must be 'low' or 'high' in {path}"
        )
    return {
        "controller": controller,
        "pin": pin,
        "label": label,
        level_field: level,
    }


def _gpio_demo_resource(value: dict[str, Any], path: Path) -> dict[str, Any]:
    field = "Board.resources.gpio-demo"
    _check_keys(value, {"driver", "input", "output"}, kind=field, path=path)
    driver = _string(value.get("driver"), f"{field}.driver", path)
    if driver != "driver-gpio":
        raise ManifestValidationError(
            f"{field}.driver must be 'driver-gpio' in {path}"
        )
    input_pin = _gpio_demo_endpoint(
        value.get("input"),
        f"{field}.input",
        path,
        level_field="idle_level",
    )
    output_pin = _gpio_demo_endpoint(
        value.get("output"),
        f"{field}.output",
        path,
        level_field="initial_level",
    )
    if input_pin["idle_level"] != output_pin["initial_level"]:
        raise ManifestValidationError(
            f"{field} input idle_level and output initial_level must match in {path}"
        )
    return {"driver": driver, "input": input_pin, "output": output_pin}


def _gpio_instances(value: dict[str, Any], path: Path, name: str) -> dict[str, Any]:
    field = f"Board.resources.{name}"
    keys = {"driver", "active_level", "instances"}
    if name == "button":
        keys.add("idle_level")
    _check_keys(value, keys, kind=field, path=path)
    driver = _string(value.get("driver"), f"{field}.driver", path)
    level = _string(value.get("active_level"), f"{field}.active_level", path)
    instances = value.get("instances")
    if driver != "driver-gpio" or level not in {"low", "high"}:
        raise ManifestValidationError(
            f"{field} requires driver-gpio and a low/high active_level in {path}"
        )
    if not isinstance(instances, list) or not 1 <= len(instances) <= 2:
        raise ManifestValidationError(f"{field}.instances must contain 1 or 2 entries in {path}")
    pins = []
    for index, item in enumerate(instances):
        item_field = f"{field}.instances[{index}]"
        declared = _mapping(item, item_field, path)
        _check_keys(
            declared, {"id", "controller", "pin"}, kind=item_field, path=path
        )
        instance_id = _integer(declared.get("id"), f"{item_field}.id", path)
        controller = _integer(
            declared.get("controller"), f"{item_field}.controller", path
        )
        pin = _integer(declared.get("pin"), f"{item_field}.pin", path)
        if (instance_id != index or not 0 <= controller <= GPIO_CONTROLLER_MAX or
                not 0 <= pin <= GPIO_PIN_MAX):
            raise ManifestValidationError(
                f"{item_field} must have sequential IDs and a valid GPIO pin in {path}"
            )
        if any(p["controller"] == controller and p["pin"] == pin for p in pins):
            raise ManifestValidationError(f"{item_field} duplicates a GPIO pin in {path}")
        pins.append({"id": instance_id, "controller": controller, "pin": pin})
    result = {"driver": driver, "active_level": level, "instances": pins}
    if name == "button":
        idle = value.get("idle_level")
        if idle not in ("low", "high") or idle == level:
            raise ManifestValidationError(f"{field}.idle_level must oppose active_level in {path}")
        result["idle_level"] = idle
    return result


def _qspi_bus_resource(
    value: dict[str, Any], path: Path, resource_id: str = "qspi-bus"
) -> dict[str, Any]:
    field = f"Board.resources.{resource_id}"
    _check_keys(
        value,
        {"driver", "controller", "clock_divider"},
        kind=field,
        path=path,
    )
    driver = _string(value.get("driver"), f"{field}.driver", path)
    controller = _integer(value.get("controller"), f"{field}.controller", path)
    clock_divider = _integer(
        value.get("clock_divider", 3), f"{field}.clock_divider", path
    )
    assert driver is not None
    if driver != "driver-qspi":
        raise ManifestValidationError(
            f"{field}.driver must be 'driver-qspi' in {path}"
        )
    if not 0 <= controller <= 255:
        raise ManifestValidationError(
            f"{field}.controller must be between 0 and 255 in {path}"
        )
    if not 0 <= clock_divider <= 0xFFFFFFFF:
        raise ManifestValidationError(
            f"{field}.clock_divider must be between 0 and 4294967295 in {path}"
        )
    return {
        "driver": driver,
        "controller": controller,
        "clock_divider": clock_divider,
    }


def _i2c_bus_resource(
    value: dict[str, Any], path: Path, resource_id: str = "i2c-bus"
) -> dict[str, Any]:
    field = f"Board.resources.{resource_id}"
    _check_keys(value, {"driver", "controller", "clock_divider"}, kind=field, path=path)
    driver = _string(value.get("driver"), f"{field}.driver", path)
    controller = _integer(value.get("controller"), f"{field}.controller", path)
    clock_divider = _integer(value.get("clock_divider", 100), f"{field}.clock_divider", path)
    assert driver is not None
    if driver != "driver-i2c":
        raise ManifestValidationError(f"{field}.driver must be 'driver-i2c' in {path}")
    if controller is None or not 0 <= controller <= 255:
        raise ManifestValidationError(f"{field}.controller is invalid in {path}")
    if clock_divider is None or not 1 <= clock_divider <= 0xFFFFFFFF:
        raise ManifestValidationError(f"{field}.clock_divider must be positive in {path}")
    return {"driver": driver, "controller": controller, "clock_divider": clock_divider}


def _spi_bus_resource(
    value: dict[str, Any], path: Path, resource_id: str = "spi-bus"
) -> dict[str, Any]:
    field = f"Board.resources.{resource_id}"
    _check_keys(
        value,
        {"driver", "controller", "clock_hz", "mode", "bit_order", "cs_gpio"},
        kind=field,
        path=path,
    )
    driver = _string(value.get("driver"), f"{field}.driver", path)
    controller = _integer(value.get("controller"), f"{field}.controller", path)
    clock_hz = _integer(value.get("clock_hz"), f"{field}.clock_hz", path)
    mode = _integer(value.get("mode"), f"{field}.mode", path)
    bit_order = _string(value.get("bit_order"), f"{field}.bit_order", path)
    cs_gpio = _mapping(value.get("cs_gpio"), f"{field}.cs_gpio", path)
    _check_keys(cs_gpio, {"controller", "pin"}, kind=f"{field}.cs_gpio", path=path)
    cs_controller = _integer(cs_gpio.get("controller"), f"{field}.cs_gpio.controller", path)
    cs_pin = _integer(cs_gpio.get("pin"), f"{field}.cs_gpio.pin", path)
    assert driver is not None and bit_order is not None
    if driver != "driver-spi":
        raise ManifestValidationError(f"{field}.driver must be 'driver-spi' in {path}")
    if not 0 <= controller <= 255 or not 1 <= clock_hz <= 100000000:
        raise ManifestValidationError(f"{field} controller/clock_hz is invalid in {path}")
    if not 0 <= mode <= 3:
        raise ManifestValidationError(f"{field}.mode must be between 0 and 3 in {path}")
    if bit_order not in {"msb-first", "lsb-first"}:
        raise ManifestValidationError(
            f"{field}.bit_order must be 'msb-first' or 'lsb-first' in {path}"
        )
    if (cs_controller is None or cs_pin is None or
            not 0 <= cs_controller <= GPIO_CONTROLLER_MAX or
            not 0 <= cs_pin <= GPIO_PIN_MAX):
        raise ManifestValidationError(f"{field}.cs_gpio is invalid in {path}")
    return {
        "driver": driver,
        "controller": controller,
        "clock_hz": clock_hz,
        "mode": mode,
        "bit_order": bit_order,
        "cs_gpio": {"controller": cs_controller, "pin": cs_pin},
    }


def _soft_spi_resource(
    value: dict[str, Any], path: Path, resource_id: str = "soft-spi-bus"
) -> dict[str, Any]:
    field = f"Board.resources.{resource_id}"
    _check_keys(
        value,
        {"driver", "chip_select", "clock", "mosi", "miso", "mode"},
        kind=field,
        path=path,
    )
    driver = _string(value.get("driver"), f"{field}.driver", path)
    mode = _integer(value.get("mode"), f"{field}.mode", path)
    if driver != "soft-spi":
        raise ManifestValidationError(
            f"{field}.driver must be 'soft-spi' in {path}"
        )
    if not 0 <= mode <= 3:
        raise ManifestValidationError(
            f"{field}.mode must be between 0 and 3 in {path}"
        )

    def gpio_pin(name: str) -> dict[str, int]:
        pin_field = f"{field}.{name}"
        gpio = _mapping(value.get(name), pin_field, path)
        _check_keys(gpio, {"controller", "pin"}, kind=pin_field, path=path)
        controller = _integer(gpio.get("controller"), f"{pin_field}.controller", path)
        pin = _integer(gpio.get("pin"), f"{pin_field}.pin", path)
        if not 0 <= controller <= GPIO_CONTROLLER_MAX:
            raise ManifestValidationError(
                f"{pin_field}.controller must be between 0 and {GPIO_CONTROLLER_MAX} in {path}"
            )
        if not 0 <= pin < 32:
            raise ManifestValidationError(
                f"{pin_field}.pin must be between 0 and 31 in {path}"
            )
        return {"controller": controller, "pin": pin}

    pins = {name: gpio_pin(name) for name in ("chip_select", "clock", "mosi", "miso")}
    if len({(pin["controller"], pin["pin"]) for pin in pins.values()}) != len(pins):
        raise ManifestValidationError(f"{field} GPIO pins must be distinct in {path}")
    return {"driver": driver, **pins, "mode": mode}


def _display_resource(
    value: dict[str, Any], path: Path, resource_id: str
) -> dict[str, Any]:
    field = f"Board.resources.{resource_id}"

    def gpio_pin(name: str, *, required: bool) -> Optional[dict[str, int]]:
        declared = value.get(name)
        if declared is None and not required:
            return None
        pin_field = f"{field}.{name}"
        gpio = _mapping(declared, pin_field, path)
        _check_keys(gpio, {"controller", "pin"}, kind=pin_field, path=path)
        controller = _integer(gpio.get("controller"), f"{pin_field}.controller", path)
        pin = _integer(gpio.get("pin"), f"{pin_field}.pin", path)
        if not 0 <= controller <= GPIO_CONTROLLER_MAX:
            raise ManifestValidationError(
                f"{pin_field}.controller must be between 0 and {GPIO_CONTROLLER_MAX} in {path}"
            )
        if not 0 <= pin <= GPIO_PIN_MAX:
            raise ManifestValidationError(
                f"{pin_field}.pin must be between 0 and {GPIO_PIN_MAX} in {path}"
            )
        return {"controller": controller, "pin": pin}

    _check_keys(
        value,
        {
            "driver",
            "bus",
            "chip_select",
            "dc_gpio",
            "reset_gpio",
            "backlight_gpio",
            "width",
            "height",
            "rotation",
            "horizontal_offset",
            "vertical_offset",
        },
        kind=field,
        path=path,
    )
    driver = _string(value.get("driver"), f"{field}.driver", path)
    bus = _string(value.get("bus"), f"{field}.bus", path)
    chip_select = _integer(value.get("chip_select"), f"{field}.chip_select", path)
    dc_gpio = gpio_pin("dc_gpio", required=True)
    reset_gpio = gpio_pin("reset_gpio", required=resource_id == "display-st7789")
    backlight_gpio = gpio_pin("backlight_gpio", required=False)
    width = _integer(value.get("width"), f"{field}.width", path)
    height = _integer(value.get("height"), f"{field}.height", path)
    rotation = _integer(value.get("rotation"), f"{field}.rotation", path)
    horizontal_offset = _integer(
        value.get("horizontal_offset", 0), f"{field}.horizontal_offset", path
    )
    vertical_offset = _integer(
        value.get("vertical_offset", 0), f"{field}.vertical_offset", path
    )
    assert driver is not None and bus is not None
    expected_driver = (
        "device-st7789" if resource_id == "display-st7789" else "device-st7735"
    )
    if driver not in {expected_driver, expected_driver.removeprefix("device-")}:
        raise ManifestValidationError(
            f"{field}.driver must be {expected_driver!r} in {path}"
        )
    if bus not in {"qspi-bus", "qspi0"}:
        raise ManifestValidationError(
            f"{field}.bus must name a QSPI bus resource in {path}"
        )
    if not 0 <= chip_select <= 3:
        raise ManifestValidationError(
            f"{field}.chip_select must be between 0 and 3 in {path}"
        )
    if not 1 <= width <= 65535 or not 1 <= height <= 65535:
        raise ManifestValidationError(
            f"{field}.width and height must be between 1 and 65535 in {path}"
        )
    if not 0 <= rotation <= 3:
        raise ManifestValidationError(
            f"{field}.rotation must be between 0 and 3 in {path}"
        )
    if not 0 <= horizontal_offset <= 255 or not 0 <= vertical_offset <= 255:
        raise ManifestValidationError(
            f"{field} offsets must be between 0 and 255 in {path}"
        )
    return {
        "driver": driver,
        "bus": bus,
        "chip_select": chip_select,
        "dc_gpio": dc_gpio,
        "reset_gpio": reset_gpio,
        "backlight_gpio": backlight_gpio,
        "width": width,
        "height": height,
        "rotation": rotation,
        "horizontal_offset": horizontal_offset,
        "vertical_offset": vertical_offset,
    }


class _Inputs:
    def __init__(
        self, project_root: Path, sdk_root: Path, user_bsp_root: Optional[Path] = None
    ) -> None:
        self.project_root = project_root.resolve()
        self.sdk_root = sdk_root.resolve()
        self.user_bsp_root = user_bsp_root.resolve() if user_bsp_root else None
        self._items: dict[str, dict[str, Any]] = {}

    def add(self, path: Path) -> None:
        resolved = path.resolve()
        try:
            relative = resolved.relative_to(self.project_root)
            identity = f"project:{relative.as_posix()}"
        except ValueError:
            try:
                relative = resolved.relative_to(self.sdk_root)
                identity = f"sdk:{relative.as_posix()}"
            except ValueError as exc:
                if self.user_bsp_root is None:
                    raise ManifestValidationError(
                        f"resolved input is outside the project and SDK: {resolved}"
                    ) from exc
                try:
                    relative = resolved.relative_to(self.user_bsp_root)
                except ValueError:
                    raise ManifestValidationError(
                        f"resolved input is outside the project, SDK, and user BSP: {resolved}"
                    ) from exc
                identity = f"user-bsp:{relative.as_posix()}"
        try:
            digest = hashlib.sha256(resolved.read_bytes()).hexdigest()
        except OSError as exc:
            raise ManifestValidationError(f"cannot hash project input {resolved}: {exc}") from exc
        self._items[identity] = {
            "identity": identity,
            "path": str(resolved),
            "sha256": digest,
        }

    def add_include_directory(self, path: Path) -> None:
        """Track headers that can affect compilation without hashing derived state."""

        directory = path.resolve()
        for candidate in sorted(directory.rglob("*")):
            if not candidate.is_file():
                continue
            try:
                relative = candidate.relative_to(self.project_root)
            except ValueError:
                relative = None
            if relative is not None and (
                relative.parts[:1] in {("build",), (".git",)}
                or relative.parts[:2] == (".ecos", "generated")
            ):
                continue
            if candidate.suffix.lower() in {".h", ".hh", ".hpp", ".hxx", ".inc"}:
                self.add(candidate)

    def values(self) -> list[dict[str, Any]]:
        return [self._items[key] for key in sorted(self._items)]

    def fingerprint(self) -> str:
        canonical = [
            {"identity": item["identity"], "sha256": item["sha256"]}
            for item in self.values()
        ]
        encoded = json.dumps(
            canonical, sort_keys=True, separators=(",", ":"), ensure_ascii=False
        ).encode("utf-8")
        return hashlib.sha256(encoded).hexdigest()


def _find_board_manifest(context: SdkContext, board_id: str) -> Path:
    matches: list[Path] = []
    for path in context.board_manifests():
        value = _read_manifest(path, "Board", validate_schema=False)
        if value.get("schema") == 2:
            value = _read_manifest(path, "Board")
        aliases = value.get("aliases", [])
        if value.get("id") == board_id or (
            isinstance(aliases, list) and board_id in aliases
        ):
            matches.append(path.resolve())
    if not matches:
        raise project.BoardNotFound(f"SDK Board does not exist: {board_id}")
    if len(matches) > 1:
        raise project.BoardManifestError(
            f"Board ID or alias is ambiguous in the SDK: {board_id}"
        )
    return matches[0]


def _resolve_board(
    context: SdkContext, requested: str, expected_target: str, inputs: _Inputs
) -> dict[str, Any]:
    path = _find_board_manifest(context, requested)
    value = _read_manifest(path, "Board")
    _check_keys(
        value,
        {
            "schema",
            "id",
            "name",
            "aliases",
            "category",
            "arch",
            "target",
            "build",
            "resources",
            "kconfig",
            "flash",
            "monitor",
            "debug",
        },
        kind="Board",
        path=path,
    )
    if value.get("schema") != 2:
        raise ManifestValidationError(f"unsupported Board schema in {path}")
    board_id = _string(value.get("id"), "Board.id", path)
    assert board_id is not None
    project.validate_selection("board ID", board_id)
    aliases = _string_list(value.get("aliases"), "Board.aliases", path)
    for alias in aliases:
        project.validate_selection("board alias", alias)
    if requested not in {board_id, *aliases}:
        raise ManifestValidationError(
            f"Board manifest {path} does not identify requested Board {requested!r}"
        )
    name = _string(value.get("name", board_id), "Board.name", path)
    arch = _string(value.get("arch"), "Board.arch", path, optional=True)
    target = _string(value.get("target"), "Board.target", path)
    if target != expected_target:
        raise CapabilityMismatchError(
            f"project Board {board_id!r} maps to {target!r}, not {expected_target!r}"
        )
    declared_resources = _mapping(value.get("resources"), "Board.resources", path)
    resources: dict[str, dict[str, Any]] = {}
    for resource_id, resource in declared_resources.items():
        project.validate_selection("Board resource", resource_id)
        if not isinstance(resource, dict):
            raise ManifestValidationError(
                f"Board resource {resource_id!r} must be a mapping in {path}"
            )
        if resource_id == "gpio-demo":
            resources[resource_id] = _gpio_demo_resource(resource, path)
        elif resource_id in {"i2c-bus", "i2c0"}:
            resources[resource_id] = _i2c_bus_resource(resource, path, resource_id)
        elif resource_id in {"led", "button"}:
            resources[resource_id] = _gpio_instances(resource, path, resource_id)
        elif resource_id == "console" and resource.get("driver") == "driver-uart":
            instance = _integer(resource.get("instance"), "Board.resources.console.instance", path)
            if not 0 <= instance <= 2:
                raise ManifestValidationError(f"Board.resources.console.instance must be 0..2 in {path}")
            resources[resource_id] = dict(resource)
        elif resource_id in {"qspi-bus", "qspi0"}:
            resources[resource_id] = _qspi_bus_resource(resource, path, resource_id)
        elif resource_id in {"spi-bus", "spi0"}:
            resources[resource_id] = _spi_bus_resource(resource, path, resource_id)
        elif resource_id == "soft-spi-bus":
            resources[resource_id] = _soft_spi_resource(resource, path)
        elif resource_id in {"display", "display-st7789"}:
            resources[resource_id] = _display_resource(resource, path, resource_id)
        else:
            resources[resource_id] = dict(resource)
    for resource_id in ("display", "display-st7789"):
        display = resources.get(resource_id)
        if display is not None and display["bus"] not in resources:
            raise ManifestValidationError(
                f"Board.resources.{resource_id}.bus refers to missing resource "
                f"{display['bus']!r} in {path}"
            )
    build = _mapping(value.get("build"), "Board.build", path)
    _check_keys(
        build,
        {"default_profile", "profiles", "components"},
        kind="Board build",
        path=path,
    )
    components = _string_list(build.get("components"), "Board.build.components", path)
    for component_id in components:
        project.validate_selection("Board build component", component_id)
    default_profile = build.get("default_profile")
    if default_profile is not None:
        default_profile = _string(default_profile, "Board.build.default_profile", path)
        project.validate_selection("profile", default_profile)
    profiles = build.get("profiles")
    if profiles is not None and not isinstance(profiles, (dict, list)):
        raise ManifestValidationError(
            f"Board.build.profiles must be a mapping or list in {path}"
        )
    profile_names: list[str] = []
    profile_configs: dict[str, dict[str, str]] = {}
    if isinstance(profiles, list):
        profile_names = _string_list(profiles, "Board.build.profiles", path)
    elif isinstance(profiles, dict):
        for profile_name, profile_value in profiles.items():
            project.validate_selection("profile", profile_name)
            if not isinstance(profile_value, dict):
                raise ManifestValidationError(
                    f"Board.build.profiles.{profile_name} must be a mapping in {path}"
                )
            _check_keys(
                profile_value,
                {"kconfig"},
                kind=f"Board.build.profiles.{profile_name}",
                path=path,
            )
            profile_kconfig = _mapping(
                profile_value.get("kconfig"),
                f"Board.build.profiles.{profile_name}.kconfig",
                path,
            )
            normalized_profile: dict[str, str] = {}
            for symbol, symbol_value in profile_kconfig.items():
                if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", symbol):
                    raise ManifestValidationError(
                        f"Board.build.profiles.{profile_name}.kconfig contains an "
                        f"invalid symbol {symbol!r} in {path}"
                    )
                if isinstance(symbol_value, bool):
                    normalized_profile[symbol] = "y" if symbol_value else "n"
                elif isinstance(symbol_value, (int, str)):
                    if isinstance(symbol_value, str) and not symbol_value:
                        raise ManifestValidationError(
                            f"Board.build.profiles.{profile_name}.kconfig.{symbol} "
                            f"must not be empty in {path}"
                        )
                    normalized_profile[symbol] = str(symbol_value)
                else:
                    raise ManifestValidationError(
                        f"Board.build.profiles.{profile_name}.kconfig.{symbol} "
                        f"must be a string, integer, or boolean in {path}"
                    )
            profile_configs[profile_name] = normalized_profile
        profile_names = list(profiles)
    if default_profile is not None:
        if profile_names and default_profile not in profile_names:
            raise ManifestValidationError(
                f"Board.build.default_profile is not declared in profiles: {path}"
            )
        if not profile_names:
            profile_names = [default_profile]

    kconfig = _mapping(value.get("kconfig"), "Board.kconfig", path)
    _check_keys(kconfig, {"board"}, kind="Board Kconfig", path=path)
    kconfig_paths: list[Path] = []
    board_kconfig = kconfig.get("board")
    if board_kconfig is not None:
        board_kconfig = _string(board_kconfig, "Board.kconfig.board", path)
        assert board_kconfig is not None
        kconfig_paths.append(
            _resolved_path(path.parent, board_kconfig, "Board.kconfig.board", path)
        )
    flash = _mapping(value.get("flash"), "Board.flash", path)
    if flash:
        _check_keys(
            flash,
            {
                "provider",
                "artifact",
                "volume_label",
                "copy_count",
                "settle_seconds",
                "chip",
                "tool",
                "unprotect",
                "erase",
            },
            kind="Board flash",
            path=path,
        )
        provider = _string(flash.get("provider"), "Board.flash.provider", path)
        flash_artifact = _string(
            flash.get("artifact", "bin"), "Board.flash.artifact", path
        )
        project.validate_selection("Board flash artifact", flash_artifact)
        if "volume_label" in flash:
            _string(flash["volume_label"], "Board.flash.volume_label", path)
        chip = flash.get("chip")
        if chip is not None:
            _string(chip, "Board.flash.chip", path)
        elif provider == "wlink":
            raise ManifestValidationError(
                f"Board.flash.chip is required for the wlink provider in {path}"
            )
        tool = flash.get("tool")
        if tool is not None:
            _string(tool, "Board.flash.tool", path)
        for flag in ("unprotect", "erase"):
            if flag in flash and not isinstance(flash[flag], bool):
                raise ManifestValidationError(
                    f"Board.flash.{flag} must be a boolean in {path}"
                )
        copy_count = flash.get("copy_count", 1)
        settle_seconds = flash.get("settle_seconds", 0)
        if not isinstance(copy_count, int) or isinstance(copy_count, bool) or copy_count < 1:
            raise ManifestValidationError(
                f"Board.flash.copy_count must be a positive integer in {path}"
            )
        if (
            not isinstance(settle_seconds, (int, float))
            or isinstance(settle_seconds, bool)
            or settle_seconds < 0
        ):
            raise ManifestValidationError(
                f"Board.flash.settle_seconds must be non-negative in {path}"
            )

    monitor = _mapping(value.get("monitor"), "Board.monitor", path)
    if monitor:
        _check_keys(
            monitor,
            {"baudrate", "vid", "pid", "serial_number"},
            kind="Board monitor",
            path=path,
        )
        baudrate = monitor.get("baudrate", 115200)
        if not isinstance(baudrate, int) or isinstance(baudrate, bool) or baudrate < 1:
            raise ManifestValidationError(
                f"Board.monitor.baudrate must be a positive integer in {path}"
            )
        for field in ("vid", "pid"):
            item = monitor.get(field)
            if item is not None and (
                not isinstance(item, int) or isinstance(item, bool) or not 0 <= item <= 0xFFFF
            ):
                raise ManifestValidationError(
                    f"Board.monitor.{field} must be a USB 16-bit integer in {path}"
                )
        if "serial_number" in monitor:
            _string(monitor["serial_number"], "Board.monitor.serial_number", path)

    debug = _debug_configuration(value.get("debug"), "Board.debug", path)

    inputs.add(path)
    for item in kconfig_paths:
        inputs.add(item)
    return {
        "id": board_id,
        "name": name,
        "manifest": str(path),
        "target": target,
        "arch": arch,
        "default_profile": default_profile,
        "profiles": profiles,
        "profile_names": profile_names,
        "profile_configs": profile_configs,
        "components": components,
        "resources": resources,
        "kconfig": [str(item) for item in kconfig_paths],
        "flash": flash or None,
        "monitor": monitor or None,
        "debug": debug,
    }


def _resolve_target(
    context: SdkContext, target_id: str, inputs: _Inputs
) -> dict[str, Any]:
    project.resolve_target(context, target_id)
    root = (context.resource("components") / "soc" / target_id).resolve()
    path = root / "ecos-soc.yml"
    value = _read_manifest(path, "Target")
    _check_keys(
        value,
        {
            "schema",
            "id",
            "name",
            "arch",
            "description",
            "cpu",
            "toolchain",
            "memory",
            "build",
            "capabilities",
            "debug",
        },
        kind="Target",
        path=path,
    )
    if value.get("schema") != 1 or value.get("id") != target_id:
        raise ManifestValidationError(f"Target schema or ID is invalid: {path}")
    name = _string(value.get("name", target_id), "Target.name", path)
    arch = _string(value.get("arch"), "Target.arch", path)
    cpu = _mapping(value.get("cpu"), "Target.cpu", path)
    _check_keys(cpu, {"march", "abi"}, kind="Target CPU", path=path)
    march = _string(cpu.get("march"), "Target.cpu.march", path)
    abi = _string(cpu.get("abi"), "Target.cpu.abi", path)
    toolchain = _mapping(value.get("toolchain"), "Target.toolchain", path)
    _check_keys(
        toolchain,
        {"id", "release", "prefix", "triple"},
        kind="Target toolchain",
        path=path,
    )
    for field, item in toolchain.items():
        _string(item, f"Target.toolchain.{field}", path)
    capabilities = _string_list(
        value.get("capabilities"), "Target.capabilities", path
    )
    debug = _debug_configuration(value.get("debug"), "Target.debug", path)
    for capability in capabilities:
        project.validate_selection("Target capability", capability)
    build = _mapping(value.get("build"), "Target.build", path)
    _check_keys(
        build,
        {
            "cmake",
            "cmake_inputs",
            "toolchain_file",
            "kconfig",
            "linker_script",
            "startup",
            "loader",
            "sources",
            "include_dirs",
            "capability_sources",
            "capability_include_dirs",
            "outputs",
        },
        kind="Target build",
        path=path,
    )
    sdk_root = context.root.resolve()
    cmake = _resolved_path(
        root,
        _string(build.get("cmake", "CMakeLists.txt"), "Target.build.cmake", path) or "",
        "Target.build.cmake",
        path,
    )
    toolchain_file = _resolved_path(
        root,
        _string(
            build.get("toolchain_file", "toolchain.cmake"),
            "Target.build.toolchain_file",
            path,
        )
        or "",
        "Target.build.toolchain_file",
        path,
    )
    # Family boot files and included CMake modules may be shared by sibling Targets.
    soc_root = context.resource("components") / "soc"
    cmake_inputs = _path_list(
        root, build.get("cmake_inputs"), "Target.build.cmake_inputs", path,
        allowed_root=soc_root,
    )
    linker_value = build.get("linker_script")
    linker_script = None
    if linker_value is not None:
        linker = _string(linker_value, "Target.build.linker_script", path)
        assert linker is not None
        linker_script = _resolved_path(
            root, linker, "Target.build.linker_script", path, allowed_root=soc_root
        )

    sources = _path_list(
        root,
        build.get("sources"),
        "Target.build.sources",
        path,
        allowed_root=sdk_root,
    )
    fallback_sources: list[Path] = []
    for field in ("startup", "loader"):
        declared = build.get(field)
        if declared is not None:
            item = _string(declared, f"Target.build.{field}", path)
            assert item is not None
            fallback_sources.append(
                _resolved_path(root, item, f"Target.build.{field}", path, allowed_root=soc_root)
            )
    if not sources:
        sources.extend(fallback_sources)
    include_dirs = _path_list(
        root,
        build.get("include_dirs"),
        "Target.build.include_dirs",
        path,
        allowed_root=sdk_root,
        directories=True,
    )
    capability_sources = _mapping(
        build.get("capability_sources"), "Target.build.capability_sources", path
    )
    capability_include_dirs = _mapping(
        build.get("capability_include_dirs"),
        "Target.build.capability_include_dirs",
        path,
    )
    resolved_capability_sources: dict[str, list[str]] = {}
    resolved_capability_includes: dict[str, list[str]] = {}
    for capability, declared in capability_sources.items():
        if capability not in capabilities:
            raise ManifestValidationError(
                f"Target build maps undeclared capability {capability!r} in {path}"
            )
        resolved_capability_sources[capability] = [
            str(item)
            for item in _path_list(
                root,
                declared,
                f"Target.build.capability_sources.{capability}",
                path,
                allowed_root=sdk_root,
            )
        ]
    for capability, declared in capability_include_dirs.items():
        if capability not in capabilities:
            raise ManifestValidationError(
                f"Target build maps undeclared capability {capability!r} in {path}"
            )
        resolved_capability_includes[capability] = [
            str(item)
            for item in _path_list(
                root,
                declared,
                f"Target.build.capability_include_dirs.{capability}",
                path,
                allowed_root=sdk_root,
                directories=True,
            )
        ]

    kconfig_paths: list[Path] = []
    if build.get("kconfig") is not None:
        kconfig_value = _string(build["kconfig"], "Target.build.kconfig", path)
        assert kconfig_value is not None
        kconfig_paths.append(
            _resolved_path(root, kconfig_value, "Target.build.kconfig", path)
        )
    outputs = _string_list(build.get("outputs"), "Target.build.outputs", path)
    if not outputs:
        outputs = ["elf", "bin", "txt", "hex", "map", "size", "compile_commands"]
    unsupported_outputs = sorted(set(outputs).difference(SUPPORTED_BUILD_OUTPUTS))
    if unsupported_outputs:
        raise ManifestValidationError(
            f"Target.build.outputs contains unsupported outputs in {path}: "
            + ", ".join(unsupported_outputs)
        )
    missing_outputs = sorted(REQUIRED_BUILD_OUTPUTS.difference(outputs))
    if missing_outputs:
        raise ManifestValidationError(
            f"Target.build.outputs omits required outputs in {path}: "
            + ", ".join(missing_outputs)
        )

    memory = _mapping(value.get("memory"), "Target.memory", path)
    for region, definition in memory.items():
        if not isinstance(definition, dict):
            raise ManifestValidationError(
                f"Target.memory.{region} must be a mapping in {path}"
            )
        if "origin" not in definition or "size" not in definition:
            raise ManifestValidationError(
                f"Target.memory.{region} must define origin and size in {path}"
            )
        unknown = sorted(set(definition).difference({"origin", "size", "attributes"}))
        if unknown:
            raise ManifestValidationError(
                f"Target.memory.{region} contains unsupported fields in {path}: "
                + ", ".join(unknown)
            )
        if "attributes" in definition:
            _string(definition["attributes"], f"Target.memory.{region}.attributes", path)
        origin = _integer(definition["origin"], f"Target.memory.{region}.origin", path)
        size = _integer(definition["size"], f"Target.memory.{region}.size", path)
        if origin < 0 or size <= 0:
            raise ManifestValidationError(
                f"Target.memory.{region} origin must be non-negative and size positive in {path}"
            )

    inputs.add(path)
    for item in [cmake, *cmake_inputs, toolchain_file, linker_script, *sources, *include_dirs, *kconfig_paths]:
        if isinstance(item, Path) and item.is_file():
            inputs.add(item)
    for items in resolved_capability_sources.values():
        for item in items:
            inputs.add(Path(item))
    for item in include_dirs:
        inputs.add_include_directory(item)
    for items in resolved_capability_includes.values():
        for item in items:
            inputs.add_include_directory(Path(item))
    return {
        "id": target_id,
        "name": name,
        "root": str(root),
        "manifest": str(path),
        "arch": arch,
        "cpu": {"march": march, "abi": abi},
        "toolchain": toolchain,
        "memory": memory,
        "capabilities": capabilities,
        "debug": debug,
        "build": {
            "cmake": str(cmake),
            "toolchain_file": str(toolchain_file),
            "linker_script": str(linker_script) if linker_script else None,
            "sources": [str(item) for item in sources],
            "include_dirs": [str(item) for item in include_dirs],
            "capability_sources": resolved_capability_sources,
            "capability_include_dirs": resolved_capability_includes,
            "kconfig": [str(item) for item in kconfig_paths],
            "outputs": outputs,
        },
    }


def _resolve_example(root: Path, expected_name: str, inputs: _Inputs) -> dict[str, Any]:
    path = root / "ecos-example.yml"
    value = _read_manifest(path, "Example")
    _check_keys(
        value,
        {"schema", "name", "sources", "include_dirs", "defines", "requires", "components", "unsupported_boards", "test"},
        kind="Example",
        path=path,
    )
    if value.get("schema") != 1:
        raise ManifestValidationError(f"unsupported Example schema in {path}")
    name = _string(value.get("name"), "Example.name", path)
    if name != expected_name:
        raise ManifestValidationError(
            f"project Example is {expected_name!r}, but {path} declares {name!r}"
        )
    sources = _path_list(root, value.get("sources"), "Example.sources", path)
    if not sources:
        raise ManifestValidationError(f"Example.sources must not be empty in {path}")
    include_dirs = _path_list(
        root,
        value.get("include_dirs", ["."]),
        "Example.include_dirs",
        path,
        directories=True,
    )
    requires = _string_list(value.get("requires"), "Example.requires", path)
    components = _string_list(value.get("components"), "Example.components", path)
    defines = _string_list(value.get("defines"), "Example.defines", path)
    unsupported_boards = _string_list(
        value.get("unsupported_boards"), "Example.unsupported_boards", path
    )
    if "test" in value and "test" not in components:
        raise ManifestValidationError(f"Example.test requires the test component in {path}")
    contract = value.get("test", {})
    if contract.get("benchmark") == "coremark" and (
        contract["backends"] != ["station"] or contract["cases"] != ["performance", "validation"]
        or "coremark" not in components
    ):
        raise ManifestValidationError(f"coremark requires the coremark component, station and both ordered runs in {path}")
    if "station" in contract.get("backends", []) and "observations" in contract:
        raise ManifestValidationError(f"station v1 does not support observations in {path}")
    for item in [*requires, *components]:
        project.validate_selection("Example dependency", item)
    for item in unsupported_boards:
        project.validate_selection("Example unsupported Board", item)
    inputs.add(path)
    for item in sources:
        inputs.add(item)
    for item in include_dirs:
        inputs.add_include_directory(item)
    return {
        "name": name,
        "manifest": str(path),
        "sources": [str(item) for item in sources],
        "include_dirs": [str(item) for item in include_dirs],
        "defines": defines,
        "requires": requires,
        "components": components,
        "unsupported_boards": unsupported_boards,
        **({"test": value["test"]} if "test" in value else {}),
    }


def _resolve_toolchain_requirement(
    context: SdkContext, target: dict[str, Any]
) -> dict[str, Any]:
    sdk_toolchain = context.manifest["toolchain"]
    target_toolchain = target["toolchain"]
    try:
        manifest = toolchain_support.load_manifest()
    except toolchain_support.ManifestError as exc:
        raise ToolchainResolutionError(str(exc)) from exc
    if (
        manifest["id"] != sdk_toolchain["id"]
        or manifest["release"] != sdk_toolchain["release"]
    ):
        raise ToolchainResolutionError(
            "SDK toolchain pin does not match the CLI toolchain manifest: "
            f"expected {sdk_toolchain['id']} {sdk_toolchain['release']}"
        )
    declared_id = target_toolchain.get("id")
    declared_release = target_toolchain.get("release")
    if declared_id is not None and declared_id != sdk_toolchain["id"]:
        raise ToolchainResolutionError(
            f"Target {target['id']!r} requires toolchain {declared_id!r}, "
            f"but SDK {context.version} pins {sdk_toolchain['id']!r}"
        )
    if declared_release is not None and declared_release != sdk_toolchain["release"]:
        raise ToolchainResolutionError(
            f"Target {target['id']!r} requires toolchain release "
            f"{declared_release!r}, but SDK {context.version} pins "
            f"{sdk_toolchain['release']!r}"
        )
    declared_prefix = target_toolchain.get("prefix")
    if declared_prefix is not None and declared_prefix != manifest["tool_prefix"]:
        raise ToolchainResolutionError(
            f"Target {target['id']!r} requires tool prefix {declared_prefix!r}, "
            f"but the SDK toolchain provides {manifest['tool_prefix']!r}"
        )
    declared_triple = target_toolchain.get("triple")
    if declared_triple is not None and declared_triple != manifest["target_triplet"]:
        raise ToolchainResolutionError(
            f"Target {target['id']!r} requires target triple {declared_triple!r}, "
            f"but the SDK toolchain provides {manifest['target_triplet']!r}"
        )
    cpu = target["cpu"]
    supported = any(
        item.get("isa") == cpu["march"] and item.get("abi") == cpu["abi"]
        for item in manifest.get("targets", [])
        if isinstance(item, dict)
    )
    if not supported:
        raise ToolchainResolutionError(
            f"SDK toolchain {manifest['id']!r} does not declare support for "
            f"{cpu['march']}/{cpu['abi']}"
        )
    return {
        "id": sdk_toolchain["id"],
        "release": sdk_toolchain["release"],
        "provider": manifest.get("provider"),
        "package_version": manifest.get("package_version"),
        "prefix": manifest["tool_prefix"],
        "triple": manifest["target_triplet"],
        "compiler": manifest["compiler"],
        "cmake_file": target["build"]["toolchain_file"],
    }


_ComponentCandidates = dict[str, list[tuple[Path, dict[str, Any]]]]


def _component_candidates(context: SdkContext) -> _ComponentCandidates:
    candidates: _ComponentCandidates = {}
    for resource_name in COMPONENT_RESOURCE_NAMES:
        if resource_name not in context.manifest["layout"]:
            continue
        if resource_name == "boards":
            resource_roots = context.board_roots()
        elif resource_name == "environments":
            resource_roots = context.environment_roots()
        else:
            resource_roots = (context.resource(resource_name),)
        for resource_root in resource_roots:
            for path in sorted(resource_root.rglob("ecos-component.yml")):
                if resource_name == "environments" and path.is_symlink():
                    continue
                value = _read_manifest(path, "Component")
                component_id = value.get("id")
                if isinstance(component_id, str) and component_id:
                    candidates.setdefault(component_id, []).append((path.resolve(), value))
    return candidates


def _resolve_components(
    context: SdkContext, requested: Iterable[str], inputs: _Inputs,
    *, candidates: Optional[_ComponentCandidates] = None,
) -> list[dict[str, Any]]:
    requested_list = list(requested)
    if not requested_list:
        return []
    if candidates is None:
        candidates = _component_candidates(context)
    resolved: dict[str, dict[str, Any]] = {}
    cmake_targets: dict[str, str] = {}
    visiting: list[str] = []
    sdk_root = context.root.resolve()

    def visit(component_id: str) -> None:
        if component_id in resolved:
            return
        if component_id in visiting:
            cycle = " -> ".join([*visiting, component_id])
            raise ComponentResolutionError(f"Component dependency cycle: {cycle}")
        matches = candidates.get(component_id, [])
        if not matches:
            raise ComponentResolutionError(f"SDK Component does not exist: {component_id}")
        if len(matches) > 1:
            locations = ", ".join(str(path) for path, _ in matches)
            raise ComponentResolutionError(
                f"SDK Component ID is ambiguous: {component_id} ({locations})"
            )
        path, value = matches[0]
        _check_keys(
            value,
            {
                "schema",
                "id",
                "name",
                "sources",
                "include_dirs",
                "defines",
                "cmake_target",
                "dependencies",
                "private_dependencies",
                "optional_requires",
                "requires",
            },
            kind="Component",
            path=path,
        )
        if value.get("schema") != 1 or value.get("id") != component_id:
            raise ManifestValidationError(f"Component schema or ID is invalid: {path}")
        name = _string(value.get("name", component_id), "Component.name", path)
        cmake_target = _string(
            value.get("cmake_target"), "Component.cmake_target", path, optional=True
        )
        if cmake_target is not None:
            if not CMAKE_TARGET_PATTERN.fullmatch(cmake_target):
                raise ManifestValidationError(
                    f"Component.cmake_target is invalid in {path}: {cmake_target!r}"
                )
            existing_component = cmake_targets.get(cmake_target)
            if existing_component is not None and existing_component != component_id:
                raise ComponentResolutionError(
                    f"Component CMake target is ambiguous: {cmake_target} "
                    f"({existing_component}, {component_id})"
                )
            cmake_targets[cmake_target] = component_id
        dependencies = _string_list(
            value.get("dependencies"), "Component.dependencies", path
        )
        private_dependencies = _string_list(
            value.get("private_dependencies"), "Component.private_dependencies", path
        )
        requirements = _string_list(value.get("requires"), "Component.requires", path)
        optional = _string_list(value.get("optional_requires"), "Component.optional_requires", path)
        if set(optional).intersection(requirements):
            raise ManifestValidationError(f"Component capability cannot be required and optional in {path}")
        overlapping_dependencies = sorted(set(dependencies).intersection(private_dependencies))
        if overlapping_dependencies:
            raise ManifestValidationError(
                f"Component dependencies cannot be both public and private in {path}: "
                + ", ".join(overlapping_dependencies)
            )
        for item in [*dependencies, *private_dependencies, *requirements, *optional]:
            project.validate_selection("Component dependency", item)
        visiting.append(component_id)
        for dependency in [*dependencies, *private_dependencies]:
            visit(dependency)
        visiting.pop()
        root = path.parent
        allowed_root = (
            context.user_bsp_root
            if path.is_relative_to(context.user_bsp_root)
            else sdk_root
        )
        sources = _path_list(
            root,
            value.get("sources"),
            "Component.sources",
            path,
            allowed_root=allowed_root,
        )
        include_dirs = _path_list(
            root,
            value.get("include_dirs"),
            "Component.include_dirs",
            path,
            allowed_root=allowed_root,
            directories=True,
        )
        inputs.add(path)
        for source in sources:
            inputs.add(source)
        for include_dir in include_dirs:
            inputs.add_include_directory(include_dir)
        resolved[component_id] = {
            "id": component_id,
            "name": name,
            "cmake_target": cmake_target,
            "manifest": str(path),
            "sources": [str(item) for item in sources],
            "include_dirs": [str(item) for item in include_dirs],
            "defines": _string_list(value.get("defines"), "Component.defines", path),
            "dependencies": dependencies,
            "private_dependencies": private_dependencies,
            "requires": requirements,
            **({"optional_requires": optional} if optional else {}),
        }

    for component_id in requested_list:
        visit(component_id)
    return list(resolved.values())


def validate_example_source(
    context: SdkContext, example_root: Path, expected_name: str,
    *, candidates: Optional[_ComponentCandidates] = None,
) -> dict[str, Any]:
    """Validate a source Example and its Component graph before project creation."""

    root = example_root.resolve()
    inputs = _Inputs(root, context.root, context.user_bsp_root)
    example = _resolve_example(root, expected_name, inputs)
    component_roots = list(
        dict.fromkeys(
            [
                *context.manifest.get("build", {}).get("core_components", []),
                *example["components"],
            ]
        )
    )
    components = _resolve_components(context, component_roots, inputs, candidates=candidates)
    return {
        "example": example,
        "components": components,
        "inputs": inputs.values(),
    }


def list_examples(context: SdkContext, *, tests_only: bool = False) -> dict[str, Any]:
    """Return validated SDK Examples and their compatible Boards."""

    examples_root = context.resource("examples").resolve()
    discovered: dict[str, Path] = {}
    test_names: set[str] = set()
    for _, manifest_path in context.example_manifests():
        value = _read_manifest(manifest_path, "Example")
        name = _string(value.get("name"), "Example.name", manifest_path)
        assert name is not None
        if "test" in value:
            test_names.add(name)
        try:
            project.normalize_example_name(name)
        except project.InvalidProjectArgument as exc:
            raise ManifestValidationError(
                f"Example.name is invalid in {manifest_path}: {exc}"
            ) from exc
        previous = discovered.get(name)
        if previous is not None:
            locations = ", ".join(
                str(path) for path in sorted((previous, manifest_path))
            )
            raise project.ExampleAmbiguous(
                f"SDK Example name is ambiguous: {name} ({locations})"
            )
        discovered[name] = manifest_path.parent.resolve()

    catalog_inputs = _Inputs(examples_root, context.root, context.user_bsp_root)
    targets: dict[str, dict[str, Any]] = {}
    boards: list[dict[str, Any]] = []
    board_ids: set[str] = set()
    for manifest_path in context.board_manifests():
        value = _read_manifest(manifest_path, "Board", validate_schema=False)
        if value.get("schema") != 2:
            continue
        value = _read_manifest(manifest_path, "Board")
        target_id = _string(value.get("target"), "Board.target", manifest_path)
        assert target_id is not None
        target_manifest = (
            context.resource("components") / "soc" / target_id / "ecos-soc.yml"
        )
        if not target_manifest.is_file():
            continue
        board_id = _string(value.get("id"), "Board.id", manifest_path)
        assert board_id is not None
        if board_id in board_ids:
            raise project.BoardManifestError(
                f"Board ID is ambiguous in the SDK: {board_id}"
            )
        board_ids.add(board_id)
        target = targets.get(target_id)
        if target is None:
            target = _resolve_target(context, target_id, catalog_inputs)
            targets[target_id] = target
        board = _resolve_board(context, board_id, target_id, catalog_inputs)
        if board["arch"] is not None and board["arch"] != target["arch"]:
            raise CapabilityMismatchError(
                f"Board {board_id!r} uses architecture {board['arch']!r}, "
                f"but Target {target_id!r} uses {target['arch']!r}"
            )
        if board["flash"] is not None:
            flash_artifact = board["flash"].get("artifact", "bin")
            if flash_artifact not in target["build"]["outputs"]:
                raise ManifestValidationError(
                    f"Board {board_id!r} requires flash artifact "
                    f"{flash_artifact!r}, but Target {target_id!r} does not produce it"
                )
        aliases = _string_list(value.get("aliases"), "Board.aliases", manifest_path)
        boards.append(
            {
                "id": board_id,
                "name": board["name"],
                "aliases": aliases,
                "target": target_id,
                "components": board["components"],
                "resources": sorted(board["resources"]),
            }
        )
    boards.sort(key=lambda item: item["id"])

    core_components = list(
        context.manifest.get("build", {}).get("core_components", [])
    )
    # Reuse manifest data only within this catalog. Each graph still gets its
    # own cycle checks, target names, dependency closure and input files.
    candidates = _component_candidates(context) if discovered else {}
    examples: list[dict[str, Any]] = []
    for name, example_root in sorted(discovered.items()):
        if tests_only and name not in test_names:
            continue
        validated = validate_example_source(context, example_root, name, candidates=candidates)
        example = validated["example"]
        effective_requirements = set(example["requires"])
        for component in validated["components"]:
            effective_requirements.update(component["requires"])

        supported_boards: list[str] = []
        for board in boards:
            component_roots = list(
                dict.fromkeys(
                    [
                        *core_components,
                        *example["components"],
                        *board["components"],
                    ]
                )
            )
            components = _resolve_components(
                context,
                component_roots,
                _Inputs(example_root, context.root, context.user_bsp_root),
                candidates=candidates,
            )
            requested = set(example["requires"])
            for component in components:
                requested.update(component["requires"])
            target = targets[board["target"]]
            available = set(target["capabilities"])
            available.update(board["resources"])
            if (
                requested.issubset(available)
                and board["id"] not in example["unsupported_boards"]
            ):
                supported_boards.append(board["id"])

        examples.append(
            {
                "name": name,
                "path": example_root.relative_to(
                    examples_root if example_root.is_relative_to(examples_root) else context.root
                ).as_posix(),
                "components": list(example["components"]),
                "requires": sorted(effective_requirements),
                "supported_boards": supported_boards,
                **(example["test"] if tests_only else {}),
            }
        )

    return {
        "sdk": {"id": context.sdk_id, "version": context.version},
        "boards": [
            {
                "id": board["id"],
                "name": board["name"],
                "aliases": board["aliases"],
                "target": board["target"],
            }
            for board in boards
        ],
        "examples": examples,
    }


def describe_board(context: SdkContext, requested: str) -> dict[str, Any]:
    board_id, target_id = project.resolve_board(context, requested)
    inputs = _Inputs(context.root, context.root, context.user_bsp_root)
    target = _resolve_target(context, target_id, inputs)
    board = _resolve_board(context, board_id, target_id, inputs)
    if board["arch"] is not None and board["arch"] != target["arch"]:
        raise CapabilityMismatchError(
            f"Board {board_id!r} uses architecture {board['arch']!r}, "
            f"but Target {target_id!r} uses {target['arch']!r}"
        )
    aliases = _string_list(
        _read_manifest(Path(board["manifest"]), "Board").get("aliases"),
        "Board.aliases",
        Path(board["manifest"]),
    )
    return {
        "id": board_id,
        "name": board["name"],
        "aliases": aliases,
        "target": target_id,
        "arch": target["arch"],
        "cpu": target["cpu"],
        "default_profile": board["default_profile"],
        "profiles": board["profile_names"],
        "components": board["components"],
        "resources": board["resources"],
        "capabilities": sorted(set(target["capabilities"]) | set(board["resources"])),
        "flash": board["flash"],
        "monitor": board["monitor"],
        "debug": board["debug"] or target["debug"],
    }


def list_boards(context: SdkContext) -> dict[str, Any]:
    boards = []
    for path in context.board_manifests():
        value = _read_manifest(path, "Board", validate_schema=False)
        if value.get("schema") != 2:
            continue
        value = _read_manifest(path, "Board")
        board_id = _string(value.get("id"), "Board.id", path)
        assert board_id is not None
        board = describe_board(context, board_id)
        boards.append(
            {key: board[key] for key in (
                "id", "name", "aliases", "target", "arch", "default_profile",
                "profiles", "capabilities",
            )}
        )
    return {
        "sdk": {"id": context.sdk_id, "version": context.version},
        "boards": boards,
    }


def describe_target(context: SdkContext, target_id: str) -> dict[str, Any]:
    target = _resolve_target(
        context, target_id, _Inputs(context.root, context.root, context.user_bsp_root)
    )
    return {
        key: target[key] for key in (
            "id", "name", "arch", "cpu", "toolchain", "memory", "capabilities", "build", "debug",
        )
    }


def list_targets(context: SdkContext) -> dict[str, Any]:
    targets = []
    for path in sorted((context.resource("components") / "soc").glob("*/ecos-soc.yml")):
        target_id = path.parent.name
        target = describe_target(context, target_id)
        targets.append(
            {key: target[key] for key in (
                "id", "name", "arch", "cpu", "capabilities",
            )}
        )
    return {
        "sdk": {"id": context.sdk_id, "version": context.version},
        "targets": targets,
    }


def describe_component(context: SdkContext, component_id: str) -> dict[str, Any]:
    components = _resolve_components(
        context, [component_id], _Inputs(context.root, context.root, context.user_bsp_root)
    )
    return next(item for item in components if item["id"] == component_id)


def list_components(context: SdkContext) -> dict[str, Any]:
    candidates = _component_candidates(context)
    components = _resolve_components(
        context, sorted(candidates), _Inputs(context.root, context.root, context.user_bsp_root),
        candidates=candidates,
    )
    return {
        "sdk": {"id": context.sdk_id, "version": context.version},
        "components": [
            {key: item[key] for key in (
                "id", "name", "cmake_target", "dependencies",
                "private_dependencies", "requires", "optional_requires",
            ) if key in item}
            for item in sorted(components, key=lambda entry: entry["id"])
        ],
    }


def _list_component_resource(
    context: SdkContext, resource_name: str
) -> dict[str, Any]:
    resource_root = context.resource(resource_name).resolve()
    candidates = _component_candidates(context)
    requested = sorted(
        component_id
        for component_id, matches in candidates.items()
        if any(path.is_relative_to(resource_root) for path, _ in matches)
    )
    resolved = _resolve_components(
        context, requested, _Inputs(context.root, context.root, context.user_bsp_root),
        candidates=candidates,
    )
    return {
        "sdk": {"id": context.sdk_id, "version": context.version},
        resource_name: [
            {key: item[key] for key in (
                "id", "name", "cmake_target", "dependencies",
                "private_dependencies", "requires", "optional_requires",
            ) if key in item}
            for item in sorted(resolved, key=lambda entry: entry["id"])
            if Path(item["manifest"]).is_relative_to(resource_root)
        ],
    }


def _describe_component_resource(
    context: SdkContext, resource_name: str, component_id: str
) -> dict[str, Any]:
    item = describe_component(context, component_id)
    if not Path(item["manifest"]).is_relative_to(context.resource(resource_name).resolve()):
        singular = resource_name[:-1].capitalize()
        raise ComponentResolutionError(f"SDK {singular} does not exist: {component_id}")
    return item


def list_drivers(context: SdkContext) -> dict[str, Any]:
    return _list_component_resource(context, "drivers")


def describe_driver(context: SdkContext, driver_id: str) -> dict[str, Any]:
    return _describe_component_resource(context, "drivers", driver_id)


def list_devices(context: SdkContext) -> dict[str, Any]:
    return _list_component_resource(context, "devices")


def describe_device(context: SdkContext, device_id: str) -> dict[str, Any]:
    return _describe_component_resource(context, "devices", device_id)


def resolve_project(
    context: SdkContext,
    *,
    project_root: Optional[Path] = None,
    metadata_override: Optional[dict[str, Any]] = None,
    example_source: Optional[Path] = None,
) -> dict[str, Any]:
    """Resolve all project inputs without writing or invoking external tools."""

    root = (example_source or project_root or Path.cwd()).expanduser().resolve()
    if example_source is not None:
        if metadata_override is None:
            raise ManifestValidationError("Example preview requires project metadata")
        metadata_path = root / "ecos-example.yml"
        metadata = dict(metadata_override)
    else:
        metadata_path, current_metadata = project.load_project_metadata(root)
        metadata = dict(metadata_override) if metadata_override is not None else current_metadata
    project_name = metadata.get("name")
    if not isinstance(project_name, str):
        raise ManifestValidationError("project name must be a string")
    project.validate_project_name(project_name)
    inputs = _Inputs(root, context.root, context.user_bsp_root)
    inputs.add(metadata_path)
    sdk_manifest_path = context.root / "tools" / "sdk-manifest.json"
    if sdk_manifest_path.is_file():
        inputs.add(sdk_manifest_path)
    toolchain_manifest_path = (
        context.resource("cli")
        / "ecos_cli"
        / "resources"
        / "toolchains"
        / toolchain_support.MANIFEST_NAME
    )
    if toolchain_manifest_path.is_file():
        inputs.add(toolchain_manifest_path)

    sdk = metadata["sdk"]
    if sdk.get("id") != context.sdk_id or sdk.get("version") != context.version:
        raise ManifestValidationError(
            "project SDK identity does not match the selected SDK: "
            f"expected {sdk.get('id')} {sdk.get('version')}, "
            f"got {context.sdk_id} {context.version}"
        )
    target_id = metadata.get("target")
    if not isinstance(target_id, str) or not target_id:
        raise ManifestValidationError(
            "project has no Target; run 'ecos project set-board BOARD' or "
            "'ecos project set-target TARGET'"
        )
    target_id = project.resolve_target(context, target_id)
    target = _resolve_target(context, target_id, inputs)
    toolchain_requirement = _resolve_toolchain_requirement(context, target)

    board_value = metadata.get("board")
    board = None
    if board_value is not None:
        if not isinstance(board_value, str) or not board_value:
            raise ManifestValidationError("project Board must be a non-empty string or null")
        board = _resolve_board(context, board_value, target_id, inputs)
        board_arch = board.get("arch")
        if board_arch is not None and board_arch != target["arch"]:
            raise CapabilityMismatchError(
                f"Board {board['id']!r} uses architecture {board_arch!r}, "
                f"but Target {target_id!r} uses {target['arch']!r}"
            )

    example_name = metadata.get("example")
    if not isinstance(example_name, str) or not example_name:
        raise ManifestValidationError("project Example must be a non-empty string")
    example = _resolve_example(root, example_name, inputs)
    if board is not None and board["id"] in example["unsupported_boards"]:
        raise CapabilityMismatchError(
            f"Example {example_name!r} does not support Board {board['id']!r}"
        )
    requested_components = list(
        context.manifest.get("build", {}).get("core_components", [])
    )
    requested_components.extend(example["components"])
    if board is not None:
        requested_components.extend(board["components"])
    component_roots = list(dict.fromkeys(requested_components))
    components = _resolve_components(context, component_roots, inputs)

    # Ownership follows the resolved graph, including transitive dependencies.
    # Merely installing an optional environment must not affect native projects.
    claimants = context.manifest.get("build", {}).get("exclusive_heap_components", [])
    owners = [item["id"] for item in components if item["id"] in claimants]
    if len(owners) > 1:
        raise ComponentResolutionError(
            "Conflicting exclusive linker heap owners: " + ", ".join(sorted(owners))
        )

    requested_capabilities = set(example["requires"])
    for component in components:
        requested_capabilities.update(component["requires"])
        # Optional backends are Target capabilities, never Board wiring.
        requested_capabilities.update(set(component.get("optional_requires", ())) & set(target["capabilities"]))
    available_capabilities = set(target["capabilities"])
    if board is not None:
        available_capabilities.update(board["resources"])
    missing = sorted(requested_capabilities.difference(available_capabilities))
    if missing:
        selected = board["id"] if board else target_id
        raise CapabilityMismatchError(
            f"{selected} cannot satisfy required capabilities: {', '.join(missing)}"
        )

    target_core_sources = list(target["build"]["sources"])
    target_capability_sources: list[str] = []
    target_includes = list(target["build"]["include_dirs"])
    target_capability_includes: list[str] = []
    for capability in sorted(requested_capabilities):
        target_capability_sources.extend(
            target["build"]["capability_sources"].get(capability, [])
        )
        target_capability_includes.extend(
            target["build"]["capability_include_dirs"].get(capability, [])
        )
    target_core_sources = list(dict.fromkeys(target_core_sources))
    target_capability_sources = list(dict.fromkeys(target_capability_sources))
    target_sources = [*target_core_sources, *target_capability_sources]
    target_includes = list(dict.fromkeys(target_includes))
    target_capability_includes = list(dict.fromkeys(target_capability_includes))
    for source in target_sources:
        inputs.add(Path(source))

    profile = metadata.get("profile")
    if profile is not None:
        if not isinstance(profile, str):
            raise ManifestValidationError("project profile must be a string or null")
        project.validate_selection("profile", profile)
    elif board is not None:
        profile = board["default_profile"]
    if board is not None and profile is not None:
        profile_names = board["profile_names"]
        if profile_names and profile not in profile_names:
            raise ManifestValidationError(
                f"profile {profile!r} is not supported by Board {board['id']!r}; "
                f"choose one of: {', '.join(profile_names)}"
            )

    selected_cmake = root / "CMakeLists.txt"
    if selected_cmake.is_file():
        inputs.add(selected_cmake)
    else:
        selected_cmake = Path(target["build"]["cmake"])

    if board is not None and board.get("flash") is not None:
        flash_artifact = board["flash"].get("artifact", "bin")
        if flash_artifact not in target["build"]["outputs"]:
            raise ManifestValidationError(
                f"Board {board['id']!r} requires flash artifact {flash_artifact!r}, "
                f"but Target {target_id!r} does not produce it"
            )

    kconfig_paths: list[str] = []
    if board is not None:
        kconfig_paths.extend(board["kconfig"])
    kconfig_paths.extend(target["build"]["kconfig"])
    common_kconfig = context.manifest.get("build", {}).get("kconfig")
    if common_kconfig is not None:
        kconfig_paths.append(str((context.root / common_kconfig).resolve()))
    for path_value in kconfig_paths:
        inputs.add(Path(path_value))
    user_config = root / ".ecos" / "project.config"
    if user_config.is_file():
        inputs.add(user_config)

    resolved_inputs = inputs.values()
    source_fingerprint = inputs.fingerprint()
    return {
        "schema_version": MODEL_SCHEMA_VERSION,
        "source_fingerprint": source_fingerprint,
        "project": {
            "root": str(root),
            "metadata": str(metadata_path),
            "name": project_name,
            "example": example_name,
            "board": board["id"] if board else None,
            "target": target_id,
            "profile": profile,
        },
        "sdk": {
            "root": str(context.root.resolve()),
            "id": context.sdk_id,
            "version": context.version,
            "kind": context.kind,
        },
        "example": example,
        "board": board,
        "target": target,
        "toolchain": toolchain_requirement,
        "components": components,
        "component_roots": component_roots,
        "requirements": {
            "requested": sorted(requested_capabilities),
            "available": sorted(available_capabilities),
        },
        "build": {
            "exclusive_heap_owner": owners[0] if owners else None,
            "application_sources": example["sources"],
            "application_include_dirs": example["include_dirs"],
            "application_defines": example["defines"],
            "target_sources": target_core_sources,
            "target_capability_sources": target_capability_sources,
            "target_include_dirs": target_includes,
            "target_capability_include_dirs": target_capability_includes,
            "linker_script": target["build"]["linker_script"],
            "cmake": str(selected_cmake.resolve()),
            "toolchain_file": target["build"]["toolchain_file"],
            "outputs": target["build"]["outputs"],
        },
        "kconfig": {
            "sources": kconfig_paths,
            "user_config": str(user_config) if user_config.is_file() else None,
        },
        "inputs": resolved_inputs,
    }
