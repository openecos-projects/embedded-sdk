#!/usr/bin/env python3
"""Verify local build artifacts and emit an unmeasured hardware/RTL record to stdout."""
from __future__ import annotations

import argparse
import hashlib
import json
import struct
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


def cl1_preload(project: Path, record: dict, output: Path) -> dict:
    """Convert only the boardless RTL smoke image, without running a simulator."""
    if (record["case"] != "CL1-RTL" or record["project"]["board"] is not None
            or record["project"]["target"] != "cl1-2606" or record["entry"] != "0x1000000"
            or record["isa"] != "rv32imc_zicsr_zifencei" or record["abi"] != "ilp32"):
        raise ValueError("expected the boardless CL1-2606 RTL smoke image")
    resolved = json.loads((project / ".ecos/generated/resolved-project.json").read_text(encoding="utf-8"))
    config = resolved["configuration"]
    values = config["values"]
    if (resolved["project"]["example"] != "cl1-2606-rtl-smoke"
            or resolved["source_fingerprint"] != record["source_fingerprint"]
            or config["fingerprint"] != record["configuration_fingerprint"]
            or values["CL1_2606_ISRAM_BOOT"] != "y" or values["CL1_2606_OSC_HZ"] != "24000000"
            or values["CL1_2606_SIM_PLL_PASSTHROUGH"] != "n"):
        raise ValueError("expected matching rtl_smoke configuration (ISRAM, 24 MHz, no PLL passthrough)")
    manifest = artifacts.load_manifest(project, verify=True)
    if record["image"] != manifest["files"]["bin"] or record["elf_sha256"] != manifest["files"]["elf"]["sha256"]:
        raise ValueError("RTL preload requires the matching BIN and ELF")
    symbols = artifacts.inspect_elf(project / manifest["files"]["elf"]["path"])["symbols"]
    raw = (project / record["image"]["path"]).read_bytes()
    if (not raw or len(raw) % 4 or len(raw) > 65536 - 4096
            or hashlib.sha256(raw).hexdigest() != record["image"]["sha256"]
            or symbols["_start"] != 0x01000000 or symbols["_stack_top"] != 0x01010000
            or not 0x01000000 + len(raw) <= symbols["_stack_bottom"] <= 0x0100f000
            or symbols["_data_start"] != 0x01800000 or symbols["_heap_end"] != 0x01803fe0):
        raise ValueError("unexpected CL1 RTL image, stack or mailbox layout")
    payload = b"".join(b"%08x\n" % word for word, in struct.iter_unpack("<I", raw))
    with output.open("xb") as stream:
        stream.write(payload)
    return {"file": output.name, "words": len(raw) // 4, "sha256": hashlib.sha256(payload).hexdigest()}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", type=Path, required=True)
    parser.add_argument("--case", required=True)
    parser.add_argument("--image", choices=("bin", "hex"), required=True)
    parser.add_argument("--cl1-preload", type=Path, help="create a new RTL-only ISRAM .mem file")
    args = parser.parse_args()
    try:
        record = draft(args.project, args.case, args.image)
        if args.cl1_preload is not None:
            record["preload"] = cl1_preload(args.project, record, args.cl1_preload)
    except (artifacts.ArtifactError, ValueError, OSError, KeyError, TypeError) as exc:
        parser.error(str(exc))
    print(json.dumps(record, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
