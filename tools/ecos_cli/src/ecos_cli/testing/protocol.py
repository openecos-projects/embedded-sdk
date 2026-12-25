"""Check one complete, ordered test session and render its JUnit evidence."""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path

CASE = re.compile(r"ECOS_TEST CASE ([A-Za-z0-9][A-Za-z0-9_.-]*) (PASS|FAIL|SKIP)")
END = re.compile(r"ECOS_TEST END passed=([0-9]+) failed=([0-9]+) skipped=([0-9]+) result=([01])")
MAX_OUTPUT = 65536


def evaluate(expected: list[str], output: str, returncode: int | None,
             observations: list[str] | None = None) -> dict:
    """Serial has no process return code. Never accept a matching substring alone."""
    if not output.endswith("\n"):
        raise ValueError("incomplete final test line")
    cases = []
    end = None
    observed = []
    for line in output.split("\n"):
        line = line.rstrip("\r")
        if observations is not None and "ECOS_OBS" in line:
            if cases or not line.startswith("ECOS_OBS "):
                raise ValueError("misplaced observation record")
            observed.append(line[len("ECOS_OBS "):])
            continue
        if "ECOS_TEST " in line and not line.startswith("ECOS_TEST "):
            raise ValueError("unexpected prefix before test record")
        if not line.startswith("ECOS_TEST"):
            continue
        if end is not None:
            raise ValueError("extra test record after END")
        match = CASE.fullmatch(line)
        if match:
            name, status = match.groups()
            if len(cases) >= len(expected) or name != expected[len(cases)]:
                raise ValueError(f"unexpected or out-of-order case: {name}")
            cases.append({"name": name, "status": status})
        else:
            end = END.fullmatch(line)
            if not end:
                raise ValueError("malformed ECOS_TEST record")
    if not end or len(cases) != len(expected):
        raise ValueError("incomplete test session: missing CASE or END")
    counts = Counter(case["status"] for case in cases)
    result = int(counts["FAIL"] != 0)
    totals = (counts["PASS"], counts["FAIL"], counts["SKIP"], result)
    if end.groups() != tuple(map(str, totals)):
        raise ValueError("END disagrees with observed cases")
    if returncode is not None and returncode != result:
        raise ValueError(f"process returned {returncode}, expected {result}")
    if observations is not None and not counts["FAIL"] and counts["PASS"] and observed != observations:
        raise ValueError("observations do not match the declared sequence")
    return {**({"observations": observed} if observations is not None else {}),
            "cases": cases, "passed": counts["PASS"], "failed": counts["FAIL"],
            "skipped": counts["SKIP"], "result": result if counts["PASS"] else 1}


def write_junit(path: Path, data: dict) -> None:
    # XML 1.0 cannot encode console control bytes such as ANSI ESC.
    def clean(text):
        return re.sub(r"[^\t\n\r\x20-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]", "\ufffd", text)

    cases = data.get("cases", [])
    error = data.get("error")
    if cases and not data["passed"] and not data["failed"]:
        error = "all test cases skipped"
    root = ET.Element("testsuite", name=clean(data["suite"]), tests=str(len(cases) + int(bool(error))),
                      failures=str(data.get("failed", 0)), skipped=str(data.get("skipped", 0)),
                      errors=str(int(bool(error))))
    for case in cases:
        node = ET.SubElement(root, "testcase", classname=data["suite"], name=case["name"])
        if case["status"] == "FAIL":
            ET.SubElement(node, "failure", message="ECOS assertion failed")
        elif case["status"] == "SKIP":
            ET.SubElement(node, "skipped")
    if error:
        node = ET.SubElement(root, "testcase", name="execution")
        ET.SubElement(node, "error", message=clean(error))
    ET.SubElement(root, "system-out").text = clean(data.get("output", ""))
    with path.open("xb") as stream:
        ET.ElementTree(root).write(stream, encoding="utf-8", xml_declaration=True)
