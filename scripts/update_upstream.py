#!/usr/bin/env python3
"""Maintainers: refresh the bundled index from upstream PulsarFW.

Lists every pulsar_* repository of github.com/PulsarFW, shallow-clones (or updates) them into a
working folder, then rebuilds references/api-index.md, api-names.json, names-index.md and
upstream-files.json from them. Users never need this: they get a fresh index by updating the skill.

  python scripts/update_upstream.py <work-folder>     # e.g. ../pulsarfw-upstream (outside the skill)

Needs git on PATH. Uses the public GitHub API without a token (60 requests/hour is plenty).
After it runs: python tests/run_tests.py, review the diff, note the change in CHANGELOG.md.
"""
from __future__ import annotations

import json
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
ORG = "PulsarFW"


def list_repos():
    repos, page = [], 1
    while True:
        req = urllib.request.Request(f"https://api.github.com/orgs/{ORG}/repos?per_page=100&page={page}",
                                     headers={"Accept": "application/vnd.github+json", "User-Agent": "pulsar-skill-updater"})
        with urllib.request.urlopen(req, timeout=30) as r:
            batch = json.load(r)
        if not batch:
            return repos
        repos += [(b["name"], b["pushed_at"]) for b in batch if b["name"].startswith("pulsar_") and not b.get("archived")]
        page += 1


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    work = Path(sys.argv[1]).resolve()
    if HERE.parent in work.parents or work == HERE.parent:
        sys.exit("put the work folder outside the skill folder")
    work.mkdir(parents=True, exist_ok=True)
    repos = list_repos()
    print(f"{len(repos)} pulsar_* repos; latest push {max(p for _, p in repos)}")
    for name, _ in repos:
        dest = work / name
        if (dest / ".git").exists():
            subprocess.run(["git", "-C", str(dest), "pull", "--ff-only", "-q"], check=True)
        else:
            subprocess.run(["git", "clone", "-q", "--depth", "1", f"https://github.com/{ORG}/{name}", str(dest)], check=True)
    latest = max(p for _, p in repos)[:10]
    label = (f"PulsarFW upstream: {len(repos)} pulsar_* repos from github.com/{ORG} (latest commit {latest}), "
             f"indexed {time.strftime('%Y-%m-%d')}")
    subprocess.run([sys.executable, str(HERE / "build_api_index.py"), str(work), "--label", label, "--fingerprint"], check=True)
    print("done. Next: python tests/run_tests.py, then review `git diff references/`.")


if __name__ == "__main__":
    main()
