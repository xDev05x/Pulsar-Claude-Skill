#!/usr/bin/env python3
"""Read a Pulsar server once, so the skill knows how it differs from upstream PulsarFW.

Every server drifts from upstream: edited stock resources, custom components, renamed methods,
extra items. This script reads the server's resources, builds a local index of everything it
finds, and writes differences.md: what was added, removed or changed compared with upstream.
pulsar_check.py then checks code against this server instead of against upstream alone.

The profile is stored OUTSIDE the skill folder (see pulsar_paths.py), so sharing the skill never
shares anything about your server.

Usage:
  python pulsar_setup.py                    status: is there a profile, and is it up to date?
  python pulsar_setup.py init [<folder>...] read the server (a server folder, its resources folder
                                            or its [pulsar] folder; default: search from here)
  python pulsar_setup.py refresh            read the same folders again (after you change code)
  python pulsar_setup.py find [<folder>]    only list the Pulsar installs found under a folder

Exit code (status): 0 up to date, 2 no profile, 3 out of date.
Standard library only, Python 3.9+.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from build_api_index import build, write_all, fingerprint_resource, lua_files  # noqa: E402
from pulsar_paths import BASE_NAMES, UPSTREAM_FILES, local_dir, profile_path  # noqa: E402

SKIP = {"node_modules", ".git", "dist", "stream", "cache", "logs", "data", "db", "ui", "html", "web"}
SRC_EXT = {".lua", ".js", ".ts", ".svelte"}


# ------------------------------------------------------------------ finding the server

def find_installs(start: Path, max_depth=8):
    """Folders that hold a pulsar_core resource, nearest first."""
    found = []
    start = start.resolve()
    base_depth = len(start.parts)
    for dirpath, dirnames, filenames in os.walk(start):
        p = Path(dirpath)
        if len(p.parts) - base_depth >= max_depth:
            dirnames[:] = []
            continue
        dirnames[:] = [d for d in dirnames if d.lower() not in SKIP and not d.startswith(".")]
        if p.name == "pulsar_core" and "fxmanifest.lua" in filenames:
            found.append(p)
            dirnames[:] = []
    return found


def resources_root(core: Path) -> Path:
    """The resources folder that contains pulsar_core (it may sit inside a [category] folder)."""
    for parent in core.parents:
        if parent.name.lower() == "resources":
            return parent
    parent = core.parent
    if parent.name.startswith("[") and parent.parent != parent:
        return parent.parent
    return parent


def resolve_targets(folders):
    roots = []
    for f in folders:
        f = Path(f).expanduser().resolve()
        if not f.is_dir():
            sys.exit(f"not a folder: {f}")
        cores = [f] if (f / "fxmanifest.lua").exists() and f.name == "pulsar_core" else find_installs(f)
        if not cores:
            sys.exit(f"no pulsar_core found under {f}. Point this at the server folder, its resources folder "
                     "or its [pulsar] folder.")
        if len({resources_root(c) for c in cores}) > 1:
            print("More than one Pulsar install found:")
            for c in cores:
                print(f"  {resources_root(c)}")
            sys.exit("Run init again with the one you want.")
        roots.append(resources_root(cores[0]))
    return sorted(set(roots))


# ------------------------------------------------------------------ freshness

def newest_source(roots):
    newest, count = 0.0, 0
    for root in roots:
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if d.lower() not in ("node_modules", ".git", "dist", "stream")]
            for fn in filenames:
                if Path(fn).suffix.lower() in SRC_EXT or fn == "fxmanifest.lua":
                    try:
                        newest = max(newest, os.path.getmtime(os.path.join(dirpath, fn)))
                        count += 1
                    except OSError:
                        pass
    return newest, count


def changed_since(roots, when):
    n = 0
    for root in roots:
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if d.lower() not in ("node_modules", ".git", "dist", "stream")]
            for fn in filenames:
                if Path(fn).suffix.lower() in SRC_EXT or fn == "fxmanifest.lua":
                    try:
                        if os.path.getmtime(os.path.join(dirpath, fn)) > when:
                            n += 1
                    except OSError:
                        pass
    return n


# ------------------------------------------------------------------ differences

def sig(comp, key, m):
    if m.get("colon") is None:
        return f"plsr.{comp}.{key}(...)"
    head, _, last = key.rpartition(".")
    path = f".{head}" if head else ""
    return f"plsr.{comp}{path}{':' if m['colon'] else '.'}{last}({', '.join(m['params'])})"


def cap(items, n=60):
    items = list(items)
    if len(items) <= n:
        return items
    return items[:n] + [f"... and {len(items) - n} more"]


def uses_pulsar(res: Path) -> bool:
    for f in lua_files(res):
        try:
            t = f.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if "plsr." in t or "pulsar_core" in t:
            return True
    man = res / "fxmanifest.lua"
    return man.exists() and "pulsar_core" in man.read_text(encoding="utf-8", errors="replace")


def differences(base, local, upstream_files, server_files, resources):
    out = []
    bc, lc = base["components"], local["components"]
    up_res = set(upstream_files)
    srv_res = set(resources)

    others = sorted(srv_res - up_res)
    custom = [r for r in others if r.startswith("pulsar_") or uses_pulsar(Path(resources[r]))]
    pulsar_custom = [r for r in custom if r.startswith("pulsar_")]
    missing = sorted(up_res - srv_res)
    edited = {}
    for r in sorted(up_res & srv_res):
        up, mine = upstream_files[r], server_files.get(r, {})
        ch = sorted(f for f in up.keys() & mine.keys() if up[f] != mine[f])
        add = sorted(mine.keys() - up.keys())
        rem = sorted(up.keys() - mine.keys())
        if ch or add or rem:
            edited[r] = (ch, add, rem)

    comp_custom = sorted(set(lc) - set(bc))
    comp_missing = sorted(c for c in set(bc) - set(lc) if set(bc[c]["resources"]) & srv_res)
    m_added, m_removed, m_changed = [], [], []
    for c in sorted(set(bc) & set(lc)):
        bm, lm = bc[c]["methods"], lc[c]["methods"]
        for k in sorted(set(lm) - set(bm)):
            m_added.append(f"`{sig(c, k, lm[k])}` ({'/'.join(lm[k]['sides'])})")
        for k in sorted(set(bm) - set(lm)):
            m_removed.append(f"`{sig(c, k, bm[k])}` ({'/'.join(bm[k]['sides'])})")
        for k in sorted(set(bm) & set(lm)):
            a, b = bm[k], lm[k]
            if a.get("params") != b.get("params") or a.get("colon") != b.get("colon") or set(a["sides"]) != set(b["sides"]):
                m_changed.append(f"`{sig(c, k, a)}` ({'/'.join(a['sides'])}) -> `{sig(c, k, b)}` ({'/'.join(b['sides'])})")

    bn, ln = base.get("names", {}), local.get("names", {})
    cb_added = sorted(set(ln.get("callbacks", {})) - set(bn.get("callbacks", {})))
    it_added = sorted(set(ln.get("items", {})) - set(bn.get("items", {})))
    it_removed = sorted(set(bn.get("items", {})) - set(ln.get("items", {}))) if "pulsar_inventory" in srv_res else []
    jb_added = sorted(set(ln.get("jobs", {})) - set(bn.get("jobs", {})))
    jb_removed = sorted(set(bn.get("jobs", {})) - set(ln.get("jobs", {}))) if "pulsar_jobs" in srv_res else []

    out += [
        "# How this server differs from upstream PulsarFW",
        "",
        "Written by `scripts/pulsar_setup.py`. Read this before writing code for this server. Where it",
        "differs from the skill's references, **this server wins**: its code is what runs.",
        "",
        "## Summary",
        "",
        f"- Stock resources edited on this server: **{len(edited)}**",
        f"- Resources not in upstream that use Pulsar: **{len(custom)}** ({len(pulsar_custom)} named `pulsar_*`; "
        f"{len(others) - len(custom)} others don't touch the framework and are left out)",
        f"- Upstream resources not installed: **{len(missing)}**",
        f"- Components: **{len(comp_custom)}** added, **{len(comp_missing)}** gone",
        f"- Methods: **{len(m_added)}** added, **{len(m_removed)}** removed, **{len(m_changed)}** changed",
        f"- Callbacks added: **{len(cb_added)}**; items added: **{len(it_added)}**, removed: **{len(it_removed)}**; "
        f"jobs added: **{len(jb_added)}**, removed: **{len(jb_removed)}**",
        "",
        "## How to use this",
        "",
        "- Before you change or call into an **edited stock resource** below, open the changed files: they no",
        "  longer match what the references describe.",
        "- **Removed** or **changed** methods: use this server's version (also in the local `api-index.md`).",
        "  Never call a removed method, even though upstream documents it.",
        "- **Added** components and methods are real on this server and fine to use. Read their source first:",
        "  nothing in the skill's references describes them.",
        "- Copy conventions from this server's code over upstream's where they differ.",
        "",
    ]
    out += ["## Stock resources edited on this server", ""]
    if not edited:
        out.append("None: every stock resource matches upstream.")
    for r, (ch, add, rem) in edited.items():
        out.append(f"### {r}")
        out.append("")
        if ch:
            out.append("Changed: " + ", ".join(f"`{f}`" for f in cap(ch)))
        if add:
            out.append("Added: " + ", ".join(f"`{f}`" for f in cap(add)))
        if rem:
            out.append("Removed: " + ", ".join(f"`{f}`" for f in cap(rem)))
        out.append("")
    out += ["## Resources not in upstream that use Pulsar", "",
            "Your own or third-party scripts built on Pulsar. Good examples of this server's conventions.", ""]
    out += [f"- `{r}` ({resources[r]})" for r in cap(custom, 200)] or ["None."]
    out += ["", "## Upstream resources not installed", "",
            "Don't call components these provide; they aren't running on this server.", ""]
    out += [f"- `{r}`" for r in missing] or ["None."]
    out += ["", "## Components", ""]
    out += [f"- added: `plsr.{c}` (by {', '.join(lc[c]['resources'])})" for c in comp_custom]
    out += [f"- gone: `plsr.{c}` (upstream: {', '.join(bc[c]['resources'])})" for c in comp_missing]
    if not comp_custom and not comp_missing:
        out.append("Same as upstream.")
    out += ["", "## Methods added", ""] + [f"- {m}" for m in cap(m_added, 300)] + (["None."] if not m_added else [])
    out += ["", "## Methods removed (don't call these here)", ""] + [f"- {m}" for m in m_removed] + (["None."] if not m_removed else [])
    out += ["", "## Methods with a different signature or side (upstream -> this server)", ""]
    out += [f"- {m}" for m in m_changed] + (["None."] if not m_changed else [])
    out += ["", "## Callbacks added", ""] + [f"- `{n}`" for n in cap(cb_added, 300)] + (["None."] if not cb_added else [])
    out += ["", "## Items", ""]
    out += [f"- added: `{n}`" for n in cap(it_added, 300)] + [f"- removed: `{n}`" for n in it_removed]
    if not it_added and not it_removed:
        out.append("Same as upstream (items in the custom_items table are not visible here).")
    out += ["", "## Jobs", ""]
    out += [f"- added: `{n}`" for n in jb_added] + [f"- removed: `{n}`" for n in jb_removed]
    if not jb_added and not jb_removed:
        out.append("Same as upstream default jobs.")
    out.append("")
    summary = dict(edited=len(edited), custom=len(custom), missing=len(missing), comp_added=len(comp_custom),
                   comp_gone=len(comp_missing), methods_added=len(m_added), methods_removed=len(m_removed),
                   methods_changed=len(m_changed))
    return "\n".join(out), summary


# ------------------------------------------------------------------ commands

def cmd_init(folders):
    roots = resolve_targets(folders or [Path.cwd()])
    out = local_dir()
    print(f"reading {', '.join(str(r) for r in roots)} ...")
    b = build(roots)
    if "pulsar_core" not in b["resources"]:
        sys.exit("pulsar_core was not found in what was read; nothing written")
    write_all(out, "this server: " + ", ".join(str(r) for r in roots), b)

    base = json.loads(BASE_NAMES.read_text(encoding="utf-8"))
    local = json.loads((out / "api-names.json").read_text(encoding="utf-8"))
    upstream_files = json.loads(UPSTREAM_FILES.read_text(encoding="utf-8")) if UPSTREAM_FILES.exists() else {}
    server_files = {r: fingerprint_resource(p) for r, p in b["resources"].items() if r in upstream_files}
    resources = {r: str(p) for r, p in b["resources"].items()}
    md, summary = differences(base, local, upstream_files, server_files, resources)
    (out / "differences.md").write_text(md, encoding="utf-8")

    newest, count = newest_source(roots)
    profile = {"roots": [str(r) for r in roots], "read_at": time.time(), "newest_source": newest,
               "source_files": count, "summary": summary}
    profile_path().write_text(json.dumps(profile, indent=1), encoding="utf-8")
    print(f"profile written to {out}")
    print_summary(profile)
    print(f"Next: read {out / 'differences.md'}")


def print_summary(p):
    s = p["summary"]
    print(f"  stock resources edited: {s['edited']}, other resources using Pulsar: {s['custom']}, "
          f"upstream resources missing: {s['missing']}")
    print(f"  components +{s['comp_added']} -{s['comp_gone']}; methods +{s['methods_added']} "
          f"-{s['methods_removed']} ~{s['methods_changed']}")


def cmd_status():
    pp = profile_path()
    if not pp.exists():
        print("PROFILE: none")
        print("This server hasn't been read yet. Run `python scripts/pulsar_setup.py init <server folder>` "
              "(the folder holding the server's resources; `find` lists candidates), then read differences.md.")
        return 2
    p = json.loads(pp.read_text(encoding="utf-8"))
    roots = [Path(r) for r in p["roots"]]
    gone = [str(r) for r in roots if not r.exists()]
    when = time.strftime("%Y-%m-%d %H:%M", time.localtime(p["read_at"]))
    if gone:
        print(f"PROFILE: stale (folder no longer exists: {', '.join(gone)})")
        print("Run `python scripts/pulsar_setup.py init <server folder>` again.")
        return 3
    n = changed_since(roots, p["read_at"])
    state = "up to date" if n == 0 else f"stale ({n} source file{'s' if n != 1 else ''} changed since it was read)"
    print(f"PROFILE: {state}")
    print(f"  server: {', '.join(p['roots'])}")
    print(f"  read: {when}")
    print_summary(p)
    print(f"  local index: {local_dir() / 'api-index.md'}")
    print(f"  names:       {local_dir() / 'names-index.md'}")
    print(f"  read first:  {local_dir() / 'differences.md'}")
    if n:
        print("Run `python scripts/pulsar_setup.py refresh` before relying on it.")
        return 3
    return 0


def cmd_refresh():
    pp = profile_path()
    if not pp.exists():
        sys.exit("no profile yet: run init first")
    p = json.loads(pp.read_text(encoding="utf-8"))
    cmd_init(p["roots"])


def cmd_find(folder):
    cores = find_installs(Path(folder or Path.cwd()))
    if not cores:
        print("no pulsar_core found")
        return 2
    for c in cores:
        print(resources_root(c))
    return 0


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", nargs="?", default="status", choices=["status", "init", "refresh", "find"])
    ap.add_argument("folders", nargs="*")
    a = ap.parse_args()
    if a.command == "init":
        cmd_init(a.folders)
        return 0
    if a.command == "refresh":
        cmd_refresh()
        return 0
    if a.command == "find":
        return cmd_find(a.folders[0] if a.folders else None)
    return cmd_status()


if __name__ == "__main__":
    sys.exit(main())
