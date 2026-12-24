"""Board and target validation independent of project selection and CLI output."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Optional

from . import schema_contract, selection
from .build_contract import DEFAULT_BUILD_OUTPUTS, REQUIRED_BUILD_OUTPUTS, SUPPORTED_BUILD_OUTPUTS
from .manifests import (
    ManifestValidationError,
    ProjectModelError,
    check_keys as _check_keys,
    string as _string,
    string_list as _string_list,
    validate_schema_for as _validate_schema,
)
from .project_inputs import (
    ProjectInputs as _Inputs,
    path_list as _path_list,
    resolved_path as _resolved_path,
)
from .selection import HardwareCatalog


GPIO_CONTROLLER_MAX = 3
GPIO_PIN_MAX = 255


class CapabilityMismatchError(ProjectModelError):
    """The selected hardware cannot satisfy an application requirement."""

    def __init__(
        self, message: str, *, excluded: bool = False, missing: tuple[str, ...] = ()
    ) -> None:
        super().__init__(message)
        self.excluded = excluded
        self.missing = missing


def missing_reasons(catalog: HardwareCatalog, missing: tuple[str, ...]) -> list[dict[str, str]]:
    """Use known declarations to suggest which manifest fields to check."""
    board_names = set(schema_contract.load_schema("board")["properties"]["resources"]["properties"])
    target_names: set[str] = set()
    for path in catalog.paths:
        try:
            resources = catalog.read_board(path).get("resources", {})
        except ManifestValidationError:
            continue  # Unrelated declarations are only hints.
        if isinstance(resources, dict):
            board_names.update(resources)
    for path in (catalog.context.resource("components") / "soc").glob("*/ecos-soc.yml"):
        try:
            _, target = catalog.read_target(path.parent.name)
        except (selection.TargetNotFound, ManifestValidationError):
            continue
        target_names.update(target.get("capabilities", []))

    reasons = []
    for name in missing:
        if name in board_names and name not in target_names:
            kind, check = "board_resource", "Board.resources"
        elif name in target_names and name not in board_names:
            kind, check = "target_capability", "Target.capabilities"
        else:
            kind, check = "requirement", "Board.resources / Target.capabilities"
        reasons.append({"kind": kind, "name": name, "check": check})
    return reasons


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


def _led_resource(value: dict[str, Any], path: Path) -> dict[str, Any]:
    field = "Board.resources.led"
    _check_keys(value, {"driver", "active_level", "instances"}, kind=field, path=path)
    driver = _string(value.get("driver"), f"{field}.driver", path)
    level = _string(value.get("active_level"), f"{field}.active_level", path)
    instances = value.get("instances")
    if driver != "driver-gpio" or level not in {"low", "high"}:
        raise ManifestValidationError(
            f"{field} requires driver-gpio and a low/high active_level in {path}"
        )
    if not isinstance(instances, list) or not 1 <= len(instances) <= 2:
        raise ManifestValidationError(f"{field}.instances must contain 1 or 2 LEDs in {path}")
    pins = []
    for index, item in enumerate(instances):
        item_field = f"{field}.instances[{index}]"
        declared = _mapping(item, item_field, path)
        _check_keys(
            declared, {"id", "controller", "pin"}, kind=item_field, path=path
        )
        led_id = _integer(declared.get("id"), f"{item_field}.id", path)
        controller = _integer(
            declared.get("controller"), f"{item_field}.controller", path
        )
        pin = _integer(declared.get("pin"), f"{item_field}.pin", path)
        if (led_id != index or not 0 <= controller <= GPIO_CONTROLLER_MAX or
                not 0 <= pin <= GPIO_PIN_MAX):
            raise ManifestValidationError(
                f"{item_field} must have sequential IDs and a valid GPIO pin in {path}"
            )
        pins.append({"id": led_id, "controller": controller, "pin": pin})
    return {"driver": driver, "active_level": level, "instances": pins}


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


def _resolve_board(
    catalog: HardwareCatalog, requested: str, expected_target: str, inputs: _Inputs
) -> dict[str, Any]:
    path = catalog.find(requested)
    value = catalog.read_board(path)
    if value.get("schema") != 2:
        _validate_schema(path, "Board", value)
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
    selection.validate_selection("board ID", board_id)
    aliases = _string_list(value.get("aliases"), "Board.aliases", path)
    for alias in aliases:
        selection.validate_selection("board alias", alias)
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
        selection.validate_selection("Board resource", resource_id)
        if not isinstance(resource, dict):
            raise ManifestValidationError(
                f"Board resource {resource_id!r} must be a mapping in {path}"
            )
        if resource_id == "gpio-demo":
            resources[resource_id] = _gpio_demo_resource(resource, path)
        elif resource_id in {"i2c-bus", "i2c0"}:
            resources[resource_id] = _i2c_bus_resource(resource, path, resource_id)
        elif resource_id == "led":
            resources[resource_id] = _led_resource(resource, path)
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
        selection.validate_selection("Board build component", component_id)
    default_profile = build.get("default_profile")
    if default_profile is not None:
        default_profile = _string(default_profile, "Board.build.default_profile", path)
        selection.validate_selection("profile", default_profile)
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
            selection.validate_selection("profile", profile_name)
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
        selection.validate_selection("Board flash artifact", flash_artifact)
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
    catalog: HardwareCatalog, target_id: str, inputs: _Inputs
) -> dict[str, Any]:
    path, value = catalog.read_target(target_id)
    root = path.parent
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
        selection.validate_selection("Target capability", capability)
    build = _mapping(value.get("build"), "Target.build", path)
    _check_keys(
        build,
        {
            "cmake",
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
    sdk_root = inputs.sdk_root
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
    linker_value = build.get("linker_script")
    linker_script = None
    if linker_value is not None:
        linker = _string(linker_value, "Target.build.linker_script", path)
        assert linker is not None
        linker_script = _resolved_path(
            root, linker, "Target.build.linker_script", path
        )

    sources = _path_list(
        root,
        build.get("sources"),
        "Target.build.sources",
        path,
        resolved_boundary=sdk_root,
    )
    fallback_sources: list[Path] = []
    for field in ("startup", "loader"):
        declared = build.get(field)
        if declared is not None:
            item = _string(declared, f"Target.build.{field}", path)
            assert item is not None
            fallback_sources.append(
                _resolved_path(root, item, f"Target.build.{field}", path)
            )
    if not sources:
        sources.extend(fallback_sources)
    include_dirs = _path_list(
        root,
        build.get("include_dirs"),
        "Target.build.include_dirs",
        path,
        resolved_boundary=sdk_root,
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
                resolved_boundary=sdk_root,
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
                resolved_boundary=sdk_root,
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
        outputs = list(DEFAULT_BUILD_OUTPUTS)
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
    for item in [cmake, toolchain_file, linker_script, *sources, *include_dirs, *kconfig_paths]:
        if isinstance(item, Path) and item.is_file():
            inputs.add(item)
    inputs.add_cmake_dependencies(cmake)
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
