#!/usr/bin/env python3
"""Build the Pulsar component API index from a live resources folder.

Scans every resource that registers or extends a component with pulsar_core
(RegisterComponent / ExtendComponent / COMPONENTS.X = {...}), parses the Lua
table that backs it, and records every method with its real parameter list,
side (client/server/shared), and source location. It also counts how often each
`plsr.X...` path is called across the codebase.

Outputs (default: ../references/ next to this script):
  api-index.md    human/Claude-readable reference, one section per component
  api-names.json  machine-readable list used by pulsar_check.py

Usage:
  python build_api_index.py <resources-dir> [--out <dir>]

<resources-dir> is the server's resources folder (the one holding [pulsar],
[standalone], ...). Standard library only, Python 3.9+.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections import defaultdict
from pathlib import Path

# --------------------------------------------------------------------------- #
# Minimal Lua tokenizer: enough to walk table constructors and skip bodies.
# --------------------------------------------------------------------------- #

TOKEN_RE = re.compile(
    r"""
    (?P<ws>\s+)
  | (?P<lcomment>--\[(?P<leq>=*)\[.*?\](?P=leq)\])
  | (?P<comment>--[^\n]*)
  | (?P<lstring>\[(?P<seq>=*)\[.*?\](?P=seq)\])
  | (?P<string>"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*')
  | (?P<number>0[xX][0-9a-fA-F]+|\d+\.?\d*(?:[eE][+-]?\d+)?)
  | (?P<name>[A-Za-z_][A-Za-z0-9_]*)
  | (?P<op>\.\.\.|\.\.|==|~=|<=|>=|//|::|\+=|-=|\*=|/=|[-+*/%^#&~|<>=(){}\[\];:,.?])
  | (?P<other>.)
    """,
    re.S | re.X,
)

BLOCK_OPEN = {"function", "if", "do", "repeat"}
# calls whose result is a plain value, not a generated method
NOT_FACTORIES = {"setmetatable", "function", "nil", "true", "false", "GetConvar", "GetConvarInt", "vector2",
                 "vector3", "vector4", "vec2", "vec3", "vec4", "tonumber", "tostring", "json", "math", "string",
                 "table", "LoadResourceFile", "GetHashKey", "joaat", "load", "promise", "GetCurrentResourceName",
                 "GetResourceMetadata", "os", "type", "require", "Config", "config"}
BLOCK_CLOSE = {"end", "until"}


class Tok:
    __slots__ = ("kind", "val", "line")

    def __init__(self, kind, val, line):
        self.kind, self.val, self.line = kind, val, line

    def __repr__(self):
        return f"{self.kind}:{self.val}@{self.line}"


def tokenize(src: str) -> list[Tok]:
    toks: list[Tok] = []
    line = 1
    for m in TOKEN_RE.finditer(src):
        kind = m.lastgroup
        text = m.group(0)
        if kind in ("leq", "seq"):
            kind = "lcomment" if text.startswith("--") else "lstring"
        if kind not in ("ws", "comment", "lcomment"):
            if kind == "lstring":
                kind = "string"
            toks.append(Tok(kind, text, line))
        line += text.count("\n")
    return toks


def skip_function(toks, i):
    """toks[i] is 'function'. Return (params, index after matching 'end')."""
    j = i + 1
    # optional name (function a.b:c(...)) - skip until '('
    while j < len(toks) and toks[j].val != "(":
        j += 1
    params = []
    j += 1
    while j < len(toks) and toks[j].val != ")":
        if toks[j].kind == "name" or toks[j].val == "...":
            params.append(toks[j].val)
        j += 1
    depth = 1  # the 'function' itself
    j += 1
    while j < len(toks) and depth > 0:
        t = toks[j]
        if t.kind == "name":
            if t.val in BLOCK_OPEN:
                depth += 1
            elif t.val in BLOCK_CLOSE:
                depth -= 1
        j += 1
    return params, j


def norm_self(params):
    """Some files name the receiver `this`; it is still a `:` method."""
    if params and params[0] in ("this", "_"):
        return ["self"] + list(params[1:])
    return params


def skip_expr(toks, i):
    """Skip one table-field value expression; stop at ',' ';' or the closing '}'."""
    depth = 0
    while i < len(toks):
        t = toks[i]
        if t.kind == "name" and t.val == "function":
            _, i = skip_function(toks, i)
            continue
        if t.kind == "op":
            if t.val in "({[":
                depth += 1
            elif t.val in ")}]":
                if depth == 0:
                    return i
                depth -= 1
            elif t.val in (",", ";") and depth == 0:
                return i
        i += 1
    return i


def parse_table(toks, i, path, out, file, side):
    """toks[i] is '{'. Record methods into out; return index after matching '}'."""
    i += 1
    while i < len(toks):
        t = toks[i]
        if t.val == "}":
            return i + 1
        if t.val in (",", ";"):
            i += 1
            continue
        if t.kind == "name" and i + 1 < len(toks) and toks[i + 1].val == "=":
            key = t.val
            v = toks[i + 2] if i + 2 < len(toks) else None
            if v is not None and v.val == "function":
                params, i = skip_function(toks, i + 2)
                params = norm_self(params)
                out.append((path + [key], params, file, t.line, side))
                continue
            if v is not None and v.val == "{" and not key.startswith("_"):
                i = parse_table(toks, i + 2, path + [key], out, file, side)
                continue
            if (v is not None and v.kind == "name" and v.val not in NOT_FACTORIES
                    and i + 3 < len(toks) and toks[i + 3].val == "(" and not key.startswith("_")):
                # Key = factory(...) - a generated method (e.g. Database Query = wrap("query"))
                out.append((path + [key], ("?",), file, t.line, side))
                i = skip_expr(toks, i + 2)
                continue
            if (v is not None and v.val == "setmetatable" and i + 4 < len(toks)
                    and toks[i + 3].val == "(" and toks[i + 4].val == "{" and not key.startswith("_")):
                parse_table(toks, i + 4, path + [key], out, file, side)
                out.append((path + [key, "__call"], ("...",), file, t.line, side))
                i = skip_expr(toks, i + 2)
                continue
            i = skip_expr(toks, i + 2)
            continue
        i = skip_expr(toks, i)
    return i


# --------------------------------------------------------------------------- #
# Resource discovery
# --------------------------------------------------------------------------- #

def file_side(rel: str) -> str:
    p = rel.replace("\\", "/").lower()
    name = p.rsplit("/", 1)[-1]
    parts = p.split("/")
    if "client" in parts or name.startswith("cl_") or name.startswith("client"):
        return "client"
    if "server" in parts or name.startswith("sv_") or name.startswith("server"):
        return "server"
    if name.startswith("sh_") or "shared" in parts:
        return "shared"
    return "?"


def find_resources(root: Path):
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in ("node_modules", ".git", "dist", "ui", "web", "html")]
        if "fxmanifest.lua" in filenames:
            yield Path(dirpath)
            dirnames[:] = []  # resources don't nest


def lua_files(res: Path):
    for dirpath, dirnames, filenames in os.walk(res):
        dirnames[:] = [d for d in dirnames if d not in ("node_modules", ".git", "dist", "ui", "web", "html")]
        for f in filenames:
            if f.endswith(".lua"):
                yield Path(dirpath) / f


REG_RE = re.compile(r"""RegisterComponent\(\s*["'](\w+)["']\s*,\s*([A-Za-z_][\w.]*)""")
EXT_RE = re.compile(r"""ExtendComponent\(\s*(?:["'](\w+)["']|component)\s*,\s*([A-Za-z_]\w*)""")
EXT_GUARD_RE = re.compile(r"""component\s*==\s*["'](\w+)["']""")
CORE_RE = re.compile(r"""^\s*COMPONENTS\.(\w+)\s*=(?!=)""", re.M)
# components whose table lives in a differently named variable inside pulsar_core
CORE_ALIASES = {"Database": "DATABASE"}
PLSR_ASSIGN_RE = re.compile(r"^\s*plsr\.[A-Z]\w*(?:\.\w+)+\s*=[^=]", re.M)
USE_RE = re.compile(r"plsr\.([A-Z]\w*)((?:\s*[.:]\s*[A-Za-z_]\w*)*)")


def record_assign(toks, j, path, out, rel, side, line):
    """toks[j+1] is '='. Record whatever table/function is assigned to `path`."""
    n = len(toks)
    k = j + 2
    # VAR = VAR or { ... }
    if k + 2 < n and toks[k].kind == "name" and toks[k + 1].val == "or":
        k += 2
    if k >= n:
        return
    v = toks[k]
    if v.val == "{":
        parse_table(toks, k, path, out, rel, side)
    elif v.val == "setmetatable" and k + 2 < n and toks[k + 1].val == "(" and toks[k + 2].val == "{":
        parse_table(toks, k + 2, path, out, rel, side)
        if path:
            out.append((path + ["__call"], ("...",), rel, line, side))
    elif v.val == "function" and path:
        params, _ = skip_function(toks, k)
        out.append((path, norm_self(params), rel, line, side))


def walk_path(toks, i):
    """From a name token at i, consume .a.b:c ; return (path, last_index)."""
    n = len(toks)
    j, path = i, []
    while j + 2 < n and toks[j + 1].val in (".", ":") and toks[j + 2].kind == "name":
        path.append(toks[j + 2].val)
        j += 2
    return path, j


def collect_var(var, files, out):
    """Find every definition of global/local table `var` across a resource's files."""
    head = re.escape(var)
    for f, rel, side, src, toks in files:
        n = len(toks)
        for i, t in enumerate(toks):
            # VAR = {   /  local VAR = {
            if t.val == var and t.kind == "name":
                prev = toks[i - 1].val if i else ""
                if prev in (".", ":"):
                    continue
                # VAR = {...} / VAR = VAR or {...} / VAR.a.b = { ... } / VAR.a.b = function
                path, j = walk_path(toks, i)
                if j + 2 < n and toks[j + 1].val == "=":
                    record_assign(toks, j, path, out, rel, side, t.line)
                # function VAR.a.b(self, ...) / function VAR:b(...)
                if prev == "function" and path:
                    params, _ = skip_function(toks, i - 1)
                    if toks[j - 1].val == ":":
                        params = ["self"] + params
                    params = norm_self(params)
                    out.append((path, params, rel, t.line, side))


# --------------------------------------------------------------------------- #
# Names: callbacks, events, items, jobs
# --------------------------------------------------------------------------- #

_Q = r"""["']([^"'\n]+)["']"""
CB_SERVER_RE = re.compile(r"RegisterServerCallback\(\s*" + _Q)
CB_CLIENT_RE = re.compile(r"RegisterClientCallback\(\s*" + _Q)
NET_RE = re.compile(r"\bRegister(?:Net|Server)Event\(\s*" + _Q)
HANDLER_RE = re.compile(r"AddEventHandler\(\s*" + _Q)
FIRE_RE = re.compile(r"\b(TriggerEvent|TriggerServerEvent|TriggerClientEvent|TriggerLatentClientEvent|"
                     r"TriggerLatentServerEvent)\(\s*" + _Q)
# "Prefix:" .. id  -> the event name is built at run time; record its literal prefix
FIRE_PREFIX_RE = re.compile(r"\b(?:TriggerEvent|TriggerServerEvent|TriggerClientEvent|TriggerLatentClientEvent)\(\s*"
                            r"""["']([^"'\n]+)["']\s*\.\.""")
FIRE_FORMAT_RE = re.compile(r"\b(?:TriggerEvent|TriggerServerEvent|TriggerClientEvent|TriggerLatentClientEvent)\(\s*"
                            r"""string\.format\(\s*["']([^"'%\n]*)%""")
# Menu entries name an event that the menu fires with TriggerEvent: { event = "Res:Client:Thing" }
MENU_EVENT_RE = re.compile(r"""\bevent\s*=\s*["']([^"'\n]+:[^"'\n]+)["']""")
ITEM_NAME_RE = re.compile(r"""\bname\s*=\s*["']([^"'\n]+)["']""")
LINE_COMMENT_RE = re.compile(r"--\[(=*)\[.*?\]\1\]|--[^\n]*", re.S)


def blank_comments(src: str) -> str:
    """Comments replaced by spaces (newlines kept) so commented-out code isn't indexed and lines still match."""
    return LINE_COMMENT_RE.sub(lambda m: re.sub(r"[^\n]", " ", m.group(0)), src)


STRING_RE = re.compile(r""""([^"\n]{3,120})"|'([^'\n]{3,120})'""")
EVENT_LIKE = re.compile(r"^[A-Za-z_][\w]*(?::[\w-]+)+$")


def new_names():
    return {"callbacks": {}, "events": {}, "event_prefixes": set(), "event_refs": set(), "items": {}, "jobs": {}}


def event_refs(code):
    """Event-shaped strings used anywhere except as the name in a handler registration. Menus, Confirm,
    Input and minigames take an event name as an argument and fire it later, so these count as fired."""
    refs = set()
    for m in STRING_RE.finditer(code):
        name = m.group(1) or m.group(2)
        if not EVENT_LIKE.match(name):
            continue
        before = code[max(0, m.start() - 40):m.start()]
        if re.search(r"(AddEventHandler|RegisterNetEvent|RegisterServerEvent)\(\s*$", before):
            continue
        refs.add(name)
    return refs


def collect_names(names, resname, rel, side, src):
    code = blank_comments(src)

    def where(m):
        return f"{resname}/{rel}:{code.count(chr(10), 0, m.start()) + 1}"

    for rx, cb_side in ((CB_SERVER_RE, "server"), (CB_CLIENT_RE, "client")):
        for m in rx.finditer(code):
            e = names["callbacks"].setdefault(m.group(1), {"sides": set(), "where": where(m)})
            e["sides"].add(cb_side)
    for m in NET_RE.finditer(code):
        e = names["events"].setdefault(m.group(1), {"handled": set(), "fired": set(), "net": set(), "where": where(m)})
        e["net"].add(side)
        e["handled"].add(side)
    for m in HANDLER_RE.finditer(code):
        e = names["events"].setdefault(m.group(1), {"handled": set(), "fired": set(), "net": set(), "where": where(m)})
        e["handled"].add(side)
    for m in FIRE_RE.finditer(code):
        fn, name = m.group(1), m.group(2)
        e = names["events"].setdefault(name, {"handled": set(), "fired": set(), "net": set(), "where": where(m)})
        e["fired"].add({"TriggerEvent": side}.get(fn, "server" if "Server" in fn else "client"))
    for m in MENU_EVENT_RE.finditer(code):
        e = names["events"].setdefault(m.group(1), {"handled": set(), "fired": set(), "net": set(), "where": where(m)})
        e["fired"].add("client")
    names["event_refs"].update(event_refs(code))
    for rx in (FIRE_PREFIX_RE, FIRE_FORMAT_RE):
        for m in rx.finditer(code):
            if ":" in m.group(1):
                names["event_prefixes"].add(m.group(1))
    if resname == "pulsar_inventory" and rel.startswith("items/"):
        category = rel[len("items/"):].rsplit(".", 1)[0]
        for m in ITEM_NAME_RE.finditer(code):
            names["items"].setdefault(m.group(1), category)
    if resname == "pulsar_jobs":
        # each job is `table.insert(_defaultJobData, { ... Id = "x", Name = "y", ... })`: its first Id and Name
        starts = [m.end() for m in re.finditer(r"table\.insert\(\s*_defaultJobData", code)] + [len(code)]
        for a, z in zip(starts, starts[1:]):
            block = code[a:z]
            jid = re.search(r"""\bId\s*=\s*["'](\w+)["']""", block)
            jname = re.search(r"""\bName\s*=\s*["']([^"'\n]+)["']""", block)
            if jid:
                names["jobs"].setdefault(jid.group(1), jname.group(1) if jname else "")


def names_to_json(names):
    def plain(d):
        return {k: {kk: sorted(vv) if isinstance(vv, set) else vv for kk, vv in v.items()} for k, v in sorted(d.items())}
    return {
        "callbacks": plain(names["callbacks"]),
        "events": plain(names["events"]),
        "event_prefixes": sorted(names["event_prefixes"]),
        "event_refs": sorted(names["event_refs"]),
        "items": dict(sorted(names["items"].items())),
        "jobs": dict(sorted(names["jobs"].items())),
    }


def write_names_md(path, source_label, names):
    nj = names_to_json(names)
    lines = [
        "# Pulsar names index: callbacks, events, items, jobs",
        "",
        f"Source: {source_label}",
        "",
        "Generated by `scripts/build_api_index.py`. Do not hand-edit. Grep it to confirm a name exists before",
        "you use it in `plsr.Callbacks`, `TriggerEvent` / `TriggerServerEvent` / `AddEventHandler`, or an",
        "inventory call. Names built at run time (string concatenation, string.format) are not listed, except",
        "event prefixes such as `Keybinds:Client:KeyUp:`.",
        "",
        "## Server callbacks",
        "",
        "Call from the client with `plsr.Callbacks:ServerCallback(name, data, cb)`.",
        "",
    ]
    for n, e in nj["callbacks"].items():
        if "server" in e["sides"]:
            lines.append(f"- `{n}` ({e['where']})")
    lines += ["", "## Client callbacks", "", "Call from the server with `plsr.Callbacks:ClientCallback(source, name, data, cb)`.", ""]
    for n, e in nj["callbacks"].items():
        if "client" in e["sides"]:
            lines.append(f"- `{n}` ({e['where']})")
    lines += ["", "## Events", "",
              "`handled` = sides with a handler (AddEventHandler / RegisterNetEvent), `fired` = sides that trigger it",
              "(menus count as client TriggerEvent), `net` = sides that accept it from the network.", ""]
    for n, e in nj["events"].items():
        bits = []
        for k in ("handled", "fired", "net"):
            if e[k]:
                bits.append(f"{k}: {'/'.join(e[k])}")
        lines.append(f"- `{n}` {'; '.join(bits)} ({e['where']})")
    lines += ["", "## Event prefixes (names completed at run time)", ""]
    lines += [f"- `{p}...`" for p in nj["event_prefixes"]]
    lines += ["", "## Items", "", "`name` (category file in pulsar_inventory/items/). Servers can add more in the "
              "`custom_items` table, which this index can't see.", ""]
    by_cat = defaultdict(list)
    for n, c in nj["items"].items():
        by_cat[c].append(n)
    for c in sorted(by_cat):
        lines.append(f"- **{c}**: " + ", ".join(f"`{n}`" for n in sorted(by_cat[c])))
    lines += ["", "## Jobs", "", "Default jobs seeded by pulsar_jobs (`config/defaultJobs`). Id, then display name.", ""]
    lines += [f"- `{j}` {name}" for j, name in nj["jobs"].items()]
    lines.append("")
    path.write_text("\n".join(lines), encoding="utf-8")


# --------------------------------------------------------------------------- #
# File fingerprint: which stock files a server has edited
# --------------------------------------------------------------------------- #

FP_EXT = {".lua", ".js", ".ts", ".tsx", ".jsx", ".svelte", ".vue", ".sql", ".html", ".css", ".json"}
FP_SKIP_DIRS = {"node_modules", "dist", ".git", "build", "stream"}


def fingerprint_resource(res: Path):
    """{relative path: short hash} of a resource's source files, line endings and trailing spaces normalised."""
    import hashlib
    out = {}
    for dirpath, dirnames, filenames in os.walk(res):
        dirnames[:] = [d for d in dirnames if d not in FP_SKIP_DIRS]
        for f in filenames:
            p = Path(dirpath) / f
            if p.suffix.lower() not in FP_EXT or f in ("package-lock.json", "bun.lock") or f.startswith("vite.config.ts.timestamp"):
                continue
            try:
                raw = p.read_bytes()
            except OSError:
                continue
            text = b"\n".join(line.rstrip() for line in raw.replace(b"\r\n", b"\n").split(b"\n")).strip()
            out[p.relative_to(res).as_posix()] = hashlib.sha1(text).hexdigest()[:12]
    return out


# --------------------------------------------------------------------------- #
# Build
# --------------------------------------------------------------------------- #

def build(roots):
    """Index every resource under the given folders. Returns a dict with methods, providers, usage,
    dynamic, names and resources (resource name -> folder)."""
    # component -> list of (path, params, file, line, side, resource)
    methods: dict[str, list] = defaultdict(list)
    providers: dict[str, set] = defaultdict(set)
    usage: dict[str, int] = defaultdict(int)
    dynamic: set[str] = set()
    names = new_names()
    resources = {}

    all_res = [res for root in roots for res in find_resources(root)]
    for res in all_res:
        resname = res.name
        resources[resname] = res
        files = []
        for f in lua_files(res):
            try:
                src = f.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            rel = f.relative_to(res).as_posix()
            files.append((f, rel, file_side(rel), src, None))
            collect_names(names, resname, rel, file_side(rel), src)
            for m in USE_RE.finditer(src):
                key = m.group(1) + re.sub(r"\s+", "", m.group(2))
                usage[key] += 1
        for jf in res.rglob("*.js"):
            if any(part in ("node_modules", "dist", "ui", "web", "html") for part in jf.relative_to(res).parts):
                continue
            try:
                jsrc = jf.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            for m in re.finditer(r"""RegisterComponent\(\s*['"](\w+)['"]""", jsrc):
                providers[m.group(1)].add((resname, file_side(jf.relative_to(res).as_posix())))
                methods.setdefault(m.group(1), [])
                dynamic.add(m.group(1))
        if not any(("RegisterComponent" in s or "ExtendComponent" in s or "COMPONENTS." in s
                    or PLSR_ASSIGN_RE.search(s)) for _, _, _, s, _ in files):
            continue
        files = [(f, rel, side, src, tokenize(src)) for f, rel, side, src, _ in files]

        # plsr.Comp.Sub = { ... } written from inside a resource extends that resource's view
        for f, rel, side, src, toks in files:
            if not PLSR_ASSIGN_RE.search(src):
                continue
            for i, t in enumerate(toks):
                if t.val == "plsr" and (i == 0 or toks[i - 1].val not in (".", ":")):
                    path, j = walk_path(toks, i)
                    if len(path) >= 2 and j + 2 < len(toks) and toks[j + 1].val == "=":
                        ext = []
                        record_assign(toks, j, path[1:], ext, rel, side, t.line)
                        for pth, params, r, ln, sd in ext:
                            methods[path[0]].append((tuple(pth), tuple(params), r, ln, sd, resname))

        targets = []  # (component, var, side_hint)
        for f, rel, side, src, toks in files:
            for m in REG_RE.finditer(src):
                targets.append((m.group(1), m.group(2), side))
            for m in EXT_RE.finditer(src):
                comp = m.group(1)
                if not comp:
                    g = EXT_GUARD_RE.search(src)
                    comp = g.group(1) if g else None
                if comp:
                    targets.append((comp, m.group(2), side))
            if resname == "pulsar_core":
                for m in CORE_RE.finditer(src):
                    name = m.group(1)
                    targets.append((name, CORE_ALIASES.get(name, "COMPONENTS." + name), "server" if name in CORE_ALIASES else side))

        seen = set()
        for comp, var, side_hint in targets:
            if (comp, var, side_hint) in seen:
                continue
            seen.add((comp, var, side_hint))
            found = []
            if var.startswith("COMPONENTS."):
                name = var.split(".", 1)[1]
                for f, rel, side, src, toks in files:
                    for i, t in enumerate(toks):
                        if (t.val == "COMPONENTS" and i + 4 < len(toks) and toks[i + 1].val == "."
                                and toks[i + 2].val == name):
                            path, j = walk_path(toks, i + 2)
                            if j + 2 < len(toks) and toks[j + 1].val == "=":
                                record_assign(toks, j, path, found, rel, side, t.line)
            else:
                collect_var(var.split(".")[0], files, found)
            for path, params, rel, line, side in found:
                if any(p.startswith("_") and p != "__call" for p in path):
                    continue
                if side == "?":
                    side = side_hint
                methods[comp].append((tuple(path), tuple(params), rel, line, side, resname))
            providers[comp].add((resname, side_hint))
            methods.setdefault(comp, [])

    # de-duplicate
    for comp in methods:
        uniq = {}
        for p in methods[comp]:
            uniq.setdefault((p[0], p[4]), p)
        methods[comp] = sorted(uniq.values(), key=lambda p: (p[0], p[4]))

    return {"methods": methods, "providers": providers, "usage": usage, "dynamic": dynamic,
            "names": names, "resources": resources}


def write_all(out: Path, label: str, b):
    out.mkdir(parents=True, exist_ok=True)
    write_md(out / "api-index.md", label, b["methods"], b["providers"], b["usage"])
    write_json(out / "api-names.json", b["methods"], b["providers"], b["usage"], b["dynamic"], b["names"])
    write_names_md(out / "names-index.md", label, b["names"])


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("resources", type=Path, nargs="+")
    ap.add_argument("--out", type=Path, default=Path(__file__).resolve().parent.parent / "references")
    ap.add_argument("--label", default=None,
                    help="where the code came from, recorded in the index header "
                         "(e.g. 'PulsarFW upstream 2026-12-05')")
    ap.add_argument("--fingerprint", action="store_true",
                    help="also write upstream-files.json (per-file hashes), used by pulsar_setup.py to find "
                         "stock files a server has edited. Only for the upstream build.")
    args = ap.parse_args()

    roots = [r.resolve() for r in args.resources]
    for r in roots:
        if not r.is_dir():
            sys.exit(f"not a directory: {r}")
    b = build(roots)
    write_all(args.out, args.label or ", ".join(str(r) for r in roots), b)
    if args.fingerprint:
        fp = {name: fingerprint_resource(res) for name, res in sorted(b["resources"].items())}
        (args.out / "upstream-files.json").write_text(json.dumps(fp, indent=0, sort_keys=True), encoding="utf-8")
    total = sum(len(v) for v in b["methods"].values())
    n = b["names"]
    print(f"indexed {len(b['methods'])} components, {total} methods, {len(n['callbacks'])} callbacks, "
          f"{len(n['events'])} events, {len(n['items'])} items, {len(n['jobs'])} jobs -> {args.out}")


def sig(path, params, sep):
    if tuple(params) == ("?",):
        return f"{sep}{''.join('.' + h for h in path[:-1])}:{path[-1]}(...)  -- generated; read the source for args"
    ps = list(params)
    colon = bool(ps) and ps[0] == "self"
    if colon:
        ps = ps[1:]
    head = "".join("." + h for h in path[:-1])
    joiner = ":" if colon else "."
    return f"{sep}{head}{joiner}{path[-1]}({', '.join(ps)})"


def write_md(path, source_label, methods, providers, usage):
    lines = [
        "# Pulsar component API index",
        "",
        f"Source: {source_label}",
        "",
        "Generated by `scripts/build_api_index.py` from the framework source. Do not hand-edit;",
        "regenerate after framework updates. Each line is a real method with its real parameter",
        "names. `uses` is how many call sites exist across all resources (0 = defined but unused,",
        "treat with suspicion). Side tells you where the method exists: a client method cannot be",
        "called from server code and vice versa.",
        "",
        "Calling convention: methods whose first parameter is `self` are called with `:`",
        "(`plsr.Inventory:AddItem(...)`); the `self` is not shown below.",
        "",
        "## Components",
        "",
    ]
    comps = sorted(set(methods) | set(providers))
    for c in comps:
        sides = sorted({s for _, s in providers[c]} | {m[4] for m in methods[c]})
        res = sorted({r for r, _ in providers[c]})
        lines.append(f"- [{c}](#{c.lower()}) ({', '.join(res)}; {'/'.join(sides)})")
    lines.append("")
    for c in comps:
        res = sorted({r for r, _ in providers[c]})
        lines.append(f"## {c}")
        lines.append("")
        lines.append(f"Provided by: {', '.join(res)}")
        lines.append("")
        if not methods[c]:
            lines.append("_No Lua methods indexed: either a data-only component (read fields, e.g. `plsr.%s.SomeKey`) "
                         "or one implemented in JavaScript - read its source._" % c)
            lines.append("")
        by_side = defaultdict(list)
        for m in methods[c]:
            by_side[m[4]].append(m)
        for side in ("server", "client", "shared", "?"):
            if side not in by_side:
                continue
            lines.append(f"**{side}**")
            lines.append("")
            for pth, params, rel, line, s, resname in by_side[side]:
                s_ = sig(pth, params, f"plsr.{c}")
                base = f"{c}" + ("." + ".".join(pth[:-1]) if len(pth) > 1 else "")
                n = usage.get(base + ":" + pth[-1], 0) + usage.get(base + "." + pth[-1], 0)
                lines.append(f"- `{s_}` uses:{n} ({resname}/{rel}:{line})")
            lines.append("")
    path.write_text("\n".join(lines), encoding="utf-8")


def write_json(path, methods, providers, usage, dynamic, names=None):
    data = {"components": {}, "usage": dict(sorted(usage.items()))}
    if names is not None:
        data["names"] = names_to_json(names)
    for c, ms in methods.items():
        entry = {"resources": sorted({r for r, _ in providers[c]} | {m[5] for m in ms}),
                 "dynamic": c in dynamic, "methods": {}}
        for pth, params, rel, line, side, resname in ms:
            key = ".".join(pth)
            unknown = tuple(params) == ("?",)
            e = entry["methods"].setdefault(key, {"sides": [], "params": [] if unknown else [p for p in params if p != "self"],
                                                  "colon": None if unknown else (bool(params) and params[0] == "self")})
            if side not in e["sides"]:
                e["sides"].append(side)
        data["components"][c] = entry
    path.write_text(json.dumps(data, indent=1, sort_keys=True), encoding="utf-8")


if __name__ == "__main__":
    main()
