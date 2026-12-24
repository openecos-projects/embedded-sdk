"""Shared build paths and Target output requirements. No filesystem access."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


MODEL_SCHEMA_VERSION = 1
DEFAULT_BUILD_OUTPUTS = ("elf", "bin", "txt", "hex", "map", "size", "compile_commands")
SUPPORTED_BUILD_OUTPUTS = frozenset(DEFAULT_BUILD_OUTPUTS)
REQUIRED_BUILD_OUTPUTS = SUPPORTED_BUILD_OUTPUTS - {"txt"}

BUILD_DIRECTORY = Path("build")
GENERATED_DIRECTORY = Path(".ecos") / "generated"
RESOLVED_PROJECT_FILE = "resolved-project.json"
RESOLVED_CMAKE_FILE = "resolved-project.cmake"
CONFIGURATION_FINGERPRINT_FILE = "configuration.fingerprint"
KCONFIG_ROOT_FILE = "Kconfig"
KCONFIG_CONFIG_FILE = ".config"
KCONFIG_HEADER_FILE = "sdkconfig.h"
KCONFIG_CMAKE_FILE = "sdkconfig.cmake"
BOARD_RESOURCES_HEADER_FILE = "include/ecos/board_resources.h"
PROJECT_CONFIG_FILE = Path(".ecos") / "project.config"
ARTIFACT_MANIFEST_NAME = "artifacts.json"


@dataclass(frozen=True)
class BuildLayout:
    """Paths relative to a canonical project root.

    Keep all suffixes lexical so clean can detect links below the root.
    """

    root: Path

    @property
    def build_dir(self) -> Path:
        return self.root / BUILD_DIRECTORY

    @property
    def cmake_cache(self) -> Path:
        return self.build_dir / "CMakeCache.txt"

    @property
    def artifact_manifest(self) -> Path:
        return self.build_dir / ARTIFACT_MANIFEST_NAME

    @property
    def incomplete_build(self) -> Path:
        return self.build_dir / ".ecos-incomplete"

    @property
    def user_config(self) -> Path:
        return self.root / PROJECT_CONFIG_FILE

    @property
    def generated_dir(self) -> Path:
        return self.root / GENERATED_DIRECTORY

    @property
    def resolved_cmake(self) -> Path:
        return self.generated_dir / RESOLVED_CMAKE_FILE

    @property
    def resolved_project(self) -> Path:
        return self.generated_dir / RESOLVED_PROJECT_FILE

    @property
    def fingerprint_file(self) -> Path:
        return self.generated_dir / CONFIGURATION_FINGERPRINT_FILE

    def generated_paths(self) -> dict[str, str]:
        directory = self.generated_dir
        return {
            "directory": str(directory),
            "kconfig": str(directory / KCONFIG_ROOT_FILE),
            "config": str(directory / KCONFIG_CONFIG_FILE),
            "header": str(directory / KCONFIG_HEADER_FILE),
            "cmake": str(directory / KCONFIG_CMAKE_FILE),
            "board_resources": str(directory / BOARD_RESOURCES_HEADER_FILE),
            "resolved_cmake": str(self.resolved_cmake),
            "resolved_project": str(self.resolved_project),
            "fingerprint": str(self.fingerprint_file),
        }

    def artifact_paths(self, firmware_name: str, outputs: list[str]) -> dict[str, Path]:
        directory = self.build_dir
        return {
            output: directory / (
                "compile_commands.json" if output == "compile_commands"
                else f"{firmware_name}.{output}"
            )
            for output in outputs
        }
