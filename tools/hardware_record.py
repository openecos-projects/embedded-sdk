#!/usr/bin/env python3
"""Verify local build artifacts and emit an unmeasured hardware/RTL record to stdout."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools/ecos_cli/src"))
from ecos_cli import artifacts  # noqa: E402


def draft(project: Path, case: str, image: str) -> dict:
    manifest = artifacts.load_manifest(project, verify=True)
    if image not in manifest["files"]:
        raise ValueError(f"no {image} artifact in {project}")
    return {
        "case": case, "status": "BLOCKED", "reason": "No measurement recorded",
        "sdk": manifest["sdk"], "toolchain": manifest["toolchain"],
        "project": manifest["project"], "source_fingerprint": manifest["source_fingerprint"],
        "configuration_fingerprint": manifest.get("configuration_fingerprint"),
        "isa": manifest["firmware"]["isa"], "abi": manifest["firmware"]["abi"],
        "entry": hex(manifest["firmware"]["entry"]), "image": manifest["files"][image],
        "elf_sha256": manifest["files"]["elf"]["sha256"],
        # The build manifest does not attest to Git HEAD or the attached device.
        "sdk_commit": None, "example_and_changes": None, "operator_and_date": None,
        "evidence_level": None, "board_revision_or_rtl_commit": None,
        "setup_and_wiring": None, "command_and_exit": None, "expected_and_timeout": None,
        "measurements_and_repetitions": None, "evidence_files": [], "recovery": None,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", type=Path, required=True)
    parser.add_argument("--case", required=True)
    parser.add_argument("--image", choices=("bin", "hex"), required=True)
    args = parser.parse_args()
    try:
        record = draft(args.project, args.case, args.image)
    except (artifacts.ArtifactError, ValueError, OSError) as exc:
        parser.error(str(exc))
    print(json.dumps(record, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
