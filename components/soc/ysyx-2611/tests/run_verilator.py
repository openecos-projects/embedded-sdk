#!/usr/bin/env python3
"""Run the SDK smoke firmware against an external ECOS_SoC2609 RTL checkout."""
import argparse
from pathlib import Path
import shutil
import subprocess


def verify_result(output, core, pll):
    expected = f"[TB][SDK2609] PASS core={core} pll={int(pll)}"
    verdicts = [line.strip() for line in output.splitlines()
                if line.strip().startswith(("[TB][SDK2609] PASS", "[TB][SDK2609] FAIL"))]
    if verdicts != [expected]:
        raise SystemExit(f"Expected exactly one matching simulation verdict: {expected}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--soc-root", type=Path, required=True)
    parser.add_argument("--firmware", type=Path, required=True, help="SDK .hex artifact")
    parser.add_argument("--build-dir", type=Path, required=True)
    parser.add_argument("--verilator", default="verilator")
    parser.add_argument("--core", type=int, choices=range(10), default=0)
    parser.add_argument("--pll", action="store_true")
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--no-build", action="store_true")
    args = parser.parse_args()
    soc = args.soc_root.resolve()
    build = args.build_dir.resolve()
    firmware = args.firmware.resolve(strict=True)
    build.mkdir(parents=True, exist_ok=True)
    testbench = Path(__file__).with_name("ecos2609_tb.sv")
    sources = [soc / "top/core_wrapper.sv", soc / "top/soc_top.sv"]
    for name in ("core.f", "amba.f", "ip.f"):
        for line in (soc / "filelist" / name).read_text().splitlines():
            line = line.split("//")[0].strip()
            if line:
                sources.append((soc / "run" / line).resolve())
    sources += [soc / "lib/tc_clk.sv",
                soc / "new_ip/ics55_ecos_pll/verilog/PLL_TOP.behavioral.v",
                soc / "new_ip/psram/model/ESP_PSRAM64H.sv", testbench]
    includes = {p.parent for p in sources}
    includes.update((soc / "new_ip/common/rtl/interface", soc / "new_ip/common/rtl"))
    includes.update(p.parent for p in (soc / "new_ip").rglob("*_define.sv"))
    includes.update(p.parent for p in (soc / "new_ip").rglob("*_define.svh"))
    for line in (soc / "filelist/amba_incdir.f").read_text().splitlines():
        if line.startswith("+incdir+"):
            includes.add((soc / "run" / line.removeprefix("+incdir+")).resolve())
    simulator = build / "Vecos2609_tb"
    if not args.no_build:
        verilator = shutil.which(args.verilator)
        if verilator is None:
            parser.error("Verilator executable not found")
        command = [verilator, "--binary", "--timing", "--top-module", "ecos2609_tb",
                   "--Mdir", str(build), "-j", str(args.jobs), "-Wno-fatal",
                   "+define+SYNTHESIS", "+define+PDK_BEHAV", "+define+PLL_BEHAVIORAL_POWER",
                   "+define+SVA_OFF"]
        command += ["+incdir+" + str(p) for p in sorted(includes)]
        command += [str(p) for p in sources]
        with (build / "build.log").open("w") as log:
            subprocess.run(command, stdout=log, stderr=subprocess.STDOUT,
                           check=True, timeout=600)
    command = [str(simulator), "+firmware=" + str(firmware), f"+core={args.core}"]
    if args.pll:
        command.append("+pll")
    # Nonzero exit and a missing explicit PASS both fail the runner.
    log_path = build / f"run-core{args.core}-pll{int(args.pll)}.log"
    with log_path.open("w") as log:
        result = subprocess.run(command, stdout=log, stderr=subprocess.STDOUT,
                                text=True, timeout=300)
    output = log_path.read_text()
    print(output, end="")
    result.check_returncode()
    verify_result(output, args.core, args.pll)


if __name__ == "__main__":
    main()
