#!/usr/bin/env python3
"""Self-test for the skill's scripts. Run it after changing pulsar_check.py or build_api_index.py.

  python tests/run_tests.py

1. The checker reports exactly what tests/expected.txt lists for the fixtures. By default (legacy
   FiveM) every rule except the Lua 5.5 ones fires on tests/fixtures/bad_resource, nothing fires on
   tests/fixtures/lua55_cases, and the resource template is clean. With --lua55, L001/L002 fire on
   the HIT lines of lua55_cases and on bad_resource.
2. The bundled index is consistent: api-index.md, api-names.json and names-index.md exist and agree.

If you change a rule on purpose, check the new output by hand, then regenerate expected.txt:
  python tests/run_tests.py --update
Standard library only.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TESTS = ROOT / "tests"
TARGETS = [TESTS / "fixtures" / "bad_resource", TESTS / "fixtures" / "lua55_cases",
           ROOT / "assets" / "resource-template" / "pulsar_example"]


def run_checker(targets, extra=(), tag=""):
    out = subprocess.run([sys.executable, "-I", str(ROOT / "scripts" / "pulsar_check.py"), *map(str, targets),
                          "--no-local", *extra], capture_output=True, text=True, encoding="utf-8")
    found, res = [], None
    for line in out.stdout.splitlines():
        if line.startswith("== "):
            res = line.split()[1].rstrip(":")
        elif line[:5].strip() in ("ERROR", "WARN", "INFO"):
            parts = line.split()
            found.append(f"{tag}{res} {parts[1]} {parts[2]}")
    return found, out


def checker_findings():
    """Default run (legacy FiveM: no Lua 5.5 rules) over every fixture, then a --lua55 run over the
    fixtures that exercise those rules."""
    legacy, out1 = run_checker(TARGETS)
    lua55, out2 = run_checker(TARGETS[:2], ["--lua55"], "lua55: ")
    out1.stderr += out2.stderr
    return sorted(legacy + lua55), out1


def main():
    failures = 0
    found, raw = checker_findings()
    expected_file = TESTS / "expected.txt"
    if "--update" in sys.argv:
        expected_file.write_text("\n".join(found) + "\n", encoding="utf-8")
        print(f"wrote {len(found)} expected findings to {expected_file}")
        return 0
    expected = sorted(l for l in expected_file.read_text(encoding="utf-8").splitlines() if l.strip())
    missing = sorted(set(expected) - set(found))
    extra = sorted(set(found) - set(expected))
    if missing or extra:
        failures += 1
        print("FAIL checker findings differ from tests/expected.txt")
        for m in missing:
            print(f"  missing: {m}")
        for e in extra:
            print(f"  unexpected: {e}")
        if raw.stderr:
            print(raw.stderr)
    else:
        print(f"ok   checker: {len(found)} findings as expected")

    refs = ROOT / "references"
    try:
        data = json.loads((refs / "api-names.json").read_text(encoding="utf-8"))
        comps = data["components"]
        names = data["names"]
        md = (refs / "api-index.md").read_text(encoding="utf-8")
        nmd = (refs / "names-index.md").read_text(encoding="utf-8")
        assert len(comps) > 100, "fewer than 100 components"
        assert all(f"## {c}" in md for c in comps), "api-index.md is missing a component from api-names.json"
        assert len(names["callbacks"]) > 500 and len(names["items"]) > 500, "names look empty"
        assert "Characters:Client:Spawn" in names["events"] and "Characters:Client:Spawn" in nmd
        assert (refs / "upstream-files.json").exists(), "upstream-files.json missing"
        print(f"ok   index: {len(comps)} components, {len(names['callbacks'])} callbacks, "
              f"{len(names['events'])} events, {len(names['items'])} items")
    except (AssertionError, KeyError, OSError, ValueError) as e:
        failures += 1
        print(f"FAIL index: {e}")

    print("PASS" if not failures else f"{failures} FAILED")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
