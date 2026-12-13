#!/usr/bin/env python3
"""Static checks for a Pulsar Framework resource.

Validates a resource (or several) against the generated API index and the
framework's conventions. Run it on anything you write or port before calling it
done.

Usage:
  python pulsar_check.py <resource-dir> [<resource-dir> ...] [--index api-names.json] [--quiet]

Exit code 1 if any ERROR was found, else 0.

Codes
  M001 ERROR  uses plsr but manifest lacks shared_script '@pulsar_core/core/sh_pulsar.lua'
  M002 WARN   manifest missing lua54 'yes' (Pulsar code uses `+=`, `?.`, integer division)
  M003 ERROR  server code uses MySQL.* but manifest lacks server_script '@oxmysql/lib/MySQL.lua'
  M004 INFO   manifest missing the standard cl_error / pwnzor client includes
  P001 ERROR  plsr.<Component> does not exist anywhere in the framework
  P002 ERROR  plsr.<Component>.<path> method does not exist
  P003 ERROR  method exists, but only on the other side (client vs server)
  P004 ERROR  `:` vs `.` mismatch with the definition - arguments shift by one
              (WARN when harmless: self-method with no other params called with `.`)
  P010 WARN   plsr accessed at file top level (outside any function) - plsr.X polls with
              Wait() until the component exists (5s timeout), stalling resource start; the
              convention is CreateThread / an event handler
  P020 WARN   foreign framework API (QBCore/ESX/ox/qbx/Mythic legacy) left in the code
  P021 WARN   direct exports["pulsar_core"]:FetchComponent / COMPONENTS.* outside pulsar_core
  P030 WARN   client-triggerable handler passes client-supplied data straight into a
              money/item grant - validate amounts/items server-side
  P040 ERROR  plsr.Execute:Client target must be a top-level client component + method
              (e.g. "Notification", "Error"); dotted paths like "Phone.Notification" don't work
  P041 ERROR  plsr.Execute:Client names a client component/method that doesn't exist
  P050 WARN   plsr.Callbacks:ServerCallback / ClientCallback names a callback nobody registers
  P051 WARN   an inventory call names an item that pulsar_inventory doesn't define
  P052 WARN   a handler for an event nothing fires, whose name is a near miss of one that is
              fired (a typo: "Characters:Client:Spwn")
  P053 WARN   TriggerServerEvent / TriggerClientEvent of an event no script on the other side
              registers, whose name is a near miss of one that is registered
              (P050-P053 accept anything the resource itself registers, fires or defines)
  Only with --lua55 (Pulsar targets legacy FiveM, Lua 5.4; these are for a planned move to the
  FiveM Enhanced server and are off by default):
  L001 WARN   a for loop assigns its control variable (the counter of `for i = ...`, or the
              first name of `for k, v in ...`). Fine on Lua 5.4; on Lua 5.5 (the FiveM
              Enhanced server) it is read-only and the whole file fails to load
  L002 WARN   `global` used as a name or field. It is a reserved word in Lua 5.5, so the
              file fails to load there (unless the runtime is built with LUA_COMPAT_GLOBAL)
"""
from __future__ import annotations

import argparse
import difflib
import fnmatch
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from build_api_index import tokenize, BLOCK_OPEN, BLOCK_CLOSE, file_side, blank_comments, event_refs  # noqa: E402
from pulsar_paths import BASE_NAMES, local_names, profile_path  # noqa: E402

DEFAULT_INDEX = BASE_NAMES
# The user's own server, read by pulsar_setup.py; stored outside the skill folder.
LOCAL_INDEX = local_names()

FOREIGN = [
    (re.compile(r"\bQBCore\b|exports\[['\"]qb-core['\"]\]|exports\.qb[-_]core"), "QBCore"),
    (re.compile(r"\bESX\b|exports\[['\"]es_extended['\"]\]|exports\.es_extended"), "ESX"),
    (re.compile(r"exports\[['\"]qbx_core['\"]\]|exports\.qbx_core"), "Qbox"),
    (re.compile(r"\blib\.callback\b"), "ox_lib callback (use plsr.Callbacks)"),
    (re.compile(r"exports\[['\"]ox_target['\"]\]|exports\.ox_target|exports\[['\"]qb-target['\"]\]"), "ox_target/qb-target (use plsr.Targeting)"),
    (re.compile(r"exports\[['\"]ox_inventory['\"]\]|exports\.ox_inventory|exports\[['\"]qb-inventory['\"]\]"), "ox/qb inventory (use plsr.Inventory)"),
    (re.compile(r"\bRetrieveComponents\b|\bRequestDependencies\b"), "legacy Mythic component loading (use plsr.X directly)"),
    (re.compile(r"\bSandbox\.\w+|exports\[['\"]sandbox-base['\"]\]|exports\[['\"]mythic-base['\"]\]"), "Sandbox/Mythic base"),
]

# function prefix -> 0-based argument positions that carry the amount / item / count
GRANT_ARGS = [
    ("Wallet:Modify", (1,)),
    ("Banking.Balance:", (1,)),
    ("Inventory:AddItem", (1, 2)),
    ("Inventory.Items:Remove", (2, 3)),
    ("Crypto.Exchange:", (1, 2)),
    ("Loot:", (1, 2)),
]
GRANTS = re.compile(r"plsr\.(Wallet:Modify|Banking\.Balance:(Deposit|Withdraw|Charge)|Inventory:AddItem|Inventory\.Items:Remove\w*|Crypto\.Exchange:\w+|Loot:\w+)")


NAMES = {"server_cbs": set(), "client_cbs": set(), "fired": set(), "net_server": set(), "net_client": set(),
         "prefixes": set(), "refs": set(), "items": set(), "namespaces": set()}


def load_index(path: Path, overlays=()):
    """Load the upstream index, then lay the user's server index over it.
    The server index is read from the whole framework folder, so for every component it contains it
    REPLACES the upstream entry: a method the server removed or renamed is then reported, not trusted.
    Components the server doesn't have keep their upstream entry. Names (callbacks, events, items) are
    the union of both."""
    data = json.loads(path.read_text(encoding="utf-8"))
    comps = data["components"]
    name_sets = [data.get("names")]
    for ov in overlays:
        if not ov.exists():
            continue
        odata = json.loads(ov.read_text(encoding="utf-8"))
        for name, oc in odata["components"].items():
            comps[name] = oc
        name_sets.append(odata.get("names"))
    for c in comps.values():
        for m in c["methods"].values():
            m["sides"] = set(m["sides"])
    for n in filter(None, name_sets):
        for cb, e in n.get("callbacks", {}).items():
            if "server" in e["sides"]:
                NAMES["server_cbs"].add(cb)
            if "client" in e["sides"]:
                NAMES["client_cbs"].add(cb)
        for ev, e in n.get("events", {}).items():
            NAMES["namespaces"].add(ev.split(":", 1)[0])
            if e["fired"]:
                NAMES["fired"].add(ev)
            if "server" in e["net"] or "shared" in e["net"]:
                NAMES["net_server"].add(ev)
            if "client" in e["net"] or "shared" in e["net"] or "?" in e["net"]:
                NAMES["net_client"].add(ev)
            if "?" in e["net"]:
                NAMES["net_server"].add(ev)
        NAMES["prefixes"].update(n.get("event_prefixes", []))
        NAMES["refs"].update(n.get("event_refs", []))
        NAMES["items"].update(n.get("items", {}))
    NAMES["namespaces"] = {ns for ns in NAMES["namespaces"] if ns and ":" not in ns and " " not in ns}
    return comps, data.get("usage", {})


# ------------------------------------------------------------------ names (P050-P053)

_Q = r"""["']([^"'\n]+)["'](?!\s*\.\.)"""  # a whole literal name, not the start of "Prefix:" .. id
_A = r"""[^,()"'\n]+"""  # one simple argument (no nested call)
SERVER_CB_CALL = re.compile(r"plsr\.Callbacks\s*:\s*ServerCallback\(\s*" + _Q)
CLIENT_CB_CALL = re.compile(r"plsr\.Callbacks\s*:\s*ClientCallback\(\s*" + _A + r",\s*" + _Q)
ITEM_CALLS = [
    re.compile(r"plsr\.Inventory\s*:\s*AddItem\(\s*" + _A + r",\s*" + _Q),
    re.compile(r"plsr\.Inventory\.Items\s*:\s*(?:Has|GetCount|Remove|RemoveAll)\(\s*" + _A + r",\s*" + _A + r",\s*" + _Q),
    re.compile(r"plsr\.Inventory\.Items\s*:\s*GetFirst\(\s*" + _A + r",\s*" + _Q),
    re.compile(r"plsr\.Inventory\.Items\s*:\s*(?:RegisterUse|GetData|Has|GetCount)\(\s*" + _Q),
    re.compile(r"plsr\.Inventory\.Check\.Player\s*:\s*HasItem\(\s*" + _Q),
]
HANDLE_CALL = re.compile(r"\b(AddEventHandler|RegisterNetEvent|RegisterServerEvent)\(\s*" + _Q)
FIRE_CALL = re.compile(r"\b(TriggerServerEvent|TriggerClientEvent|TriggerEvent|TriggerLatentClientEvent)\(\s*" + _Q)
LOCAL_FIRE = re.compile(r"\b(?:TriggerServerEvent|TriggerClientEvent|TriggerEvent|TriggerLatentClientEvent|event\s*=)\s*\(?\s*" + _Q)
LOCAL_CB_REG = re.compile(r"Register(Server|Client)Callback\(\s*" + _Q)
LOCAL_NET = re.compile(r"\bRegister(?:Net|Server)Event\(\s*" + _Q)
LOCAL_ITEM = re.compile(r"""\bname\s*=\s*["']([^"'\n]+)["']""")


def resource_names(texts):
    """Names the resource defines or fires itself: those are never reported."""
    own = {"server_cbs": set(), "client_cbs": set(), "fired": set(), "net": set(), "items": set(), "refs": set()}
    for t in texts.values():
        code = blank_comments(t)
        for m in LOCAL_CB_REG.finditer(code):
            own["server_cbs" if m.group(1) == "Server" else "client_cbs"].add(m.group(2))
        own["fired"].update(m.group(1) for m in LOCAL_FIRE.finditer(code))
        own["net"].update(m.group(1) for m in LOCAL_NET.finditer(code))
        own["items"].update(m.group(1) for m in LOCAL_ITEM.finditer(code))
        own["refs"].update(event_refs(code))
    return own


def check_names(rep, rel, src, own):
    if not NAMES["namespaces"]:
        return  # an index built before names were indexed
    code = blank_comments(src)

    def line(m):
        return code.count("\n", 0, m.start()) + 1

    for m in SERVER_CB_CALL.finditer(code):
        n = m.group(1)
        if n not in NAMES["server_cbs"] and n not in own["server_cbs"]:
            guess = difflib.get_close_matches(n, NAMES["server_cbs"], n=1, cutoff=0.84)
            rep.add("P050", "WARN", rel, line(m), f'server callback "{n}" is not registered anywhere, so the client '
                    "waits forever" + (f'. Did you mean "{guess[0]}"?' if guess else " (check names-index.md)"))
    for m in CLIENT_CB_CALL.finditer(code):
        n = m.group(1)
        if n not in NAMES["client_cbs"] and n not in own["client_cbs"]:
            guess = difflib.get_close_matches(n, NAMES["client_cbs"], n=1, cutoff=0.84)
            rep.add("P050", "WARN", rel, line(m), f'client callback "{n}" is not registered anywhere'
                    + (f'. Did you mean "{guess[0]}"?' if guess else " (check names-index.md)"))
    for rx in ITEM_CALLS:
        for m in rx.finditer(code):
            n = m.group(1)
            if n not in NAMES["items"] and n not in own["items"]:
                rep.add("P051", "WARN", rel, line(m), f'item "{n}" is not defined in pulsar_inventory/items '
                        "(fine if your server adds it in the custom_items table)")

    def framework(n):
        return ":" in n and n.split(":", 1)[0] in NAMES["namespaces"]

    def near(n, pool):
        """The real name n was probably meant to be: same namespace, a small spelling difference."""
        ns = n.split(":", 1)[0].lower()
        cands = [c for c in pool if c.split(":", 1)[0].lower() == ns] or pool
        hit = difflib.get_close_matches(n, cands, n=1, cutoff=0.84)
        return hit[0] if hit and hit[0] != n else None

    # P052/P053 only report a near miss of a real name: events are also fired from NUI, JS, menus and
    # other resources, which a static scan can't see, so "nothing fires it" alone would be noise.
    for m in HANDLE_CALL.finditer(code):
        n = m.group(2)
        if (framework(n) and n not in NAMES["fired"] and n not in own["fired"] and n not in NAMES["refs"]
                and n not in own["refs"] and not any(n.startswith(p) for p in NAMES["prefixes"])):
            guess = near(n, NAMES["fired"])
            if guess:
                rep.add("P052", "WARN", rel, line(m), f'nothing fires "{n}", so this handler never runs '
                        f'(a typo? closest fired event: "{guess}")')
    for m in FIRE_CALL.finditer(code):
        fn, n = m.group(1), m.group(2)
        if not framework(n) or n in own["net"]:
            continue
        pool = (NAMES["net_server"] if fn == "TriggerServerEvent" else
                NAMES["net_client"] if fn in ("TriggerClientEvent", "TriggerLatentClientEvent") else None)
        if pool is None or n in pool:
            continue
        guess = near(n, pool)
        if guess:
            side = "server" if fn == "TriggerServerEvent" else "client"
            rep.add("P053", "WARN", rel, line(m), f'no {side} script registers net event "{n}" '
                    f'(a typo? closest registered: "{guess}")')


# ------------------------------------------------------------------ manifest

def parse_manifest(text: str):
    """Return {'client': [...], 'server': [...], 'shared': [...]} glob lists + raw text."""
    out = {"client": [], "server": [], "shared": []}
    clean = re.sub(r"--[^\n]*", "", text)
    for m in re.finditer(r"\b(client|server|shared)_scripts?\s*(\(?\s*\{(.*?)\}\s*\)?|\(?\s*(['\"])(.*?)\4\s*\)?)", clean, re.S):
        kind = m.group(1)
        if m.group(3) is not None:
            out[kind] += re.findall(r"['\"]([^'\"]+)['\"]", m.group(3))
        else:
            out[kind].append(m.group(5))
    return out


def glob_match(rel: str, pattern: str) -> bool:
    if pattern.startswith("@"):
        return False
    pat = pattern.replace("\\", "/")
    # `**/` may match zero dirs
    variants = {pat, pat.replace("**/", "")}
    return any(fnmatch.fnmatchcase(rel, re.sub(r"\*\*", "*", v)) for v in variants)


def side_of(rel: str, globs) -> str:
    sides = [k for k in ("client", "server", "shared") if any(glob_match(rel, p) for p in globs[k])]
    if "shared" in sides or ("client" in sides and "server" in sides):
        return "shared"
    if sides:
        return sides[0]
    s = file_side(rel)
    return s if s != "?" else "unknown"


# ------------------------------------------------------------------ checks

class Report:
    def __init__(self):
        self.items = []

    def add(self, code, sev, file, line, msg):
        self.items.append((sev, code, file, line, msg))


def walk_plsr(toks):
    """Yield (index, depth_at_token, chain_tokens) for each plsr.X... chain.
    chain is list of (sep, name) where sep is '.' or ':'."""
    depth = 0
    i, n = 0, len(toks)
    while i < n:
        t = toks[i]
        if t.kind == "name":
            if t.val in BLOCK_OPEN:
                depth += 1
            elif t.val in BLOCK_CLOSE:
                depth -= 1
            elif t.val == "plsr" and (i == 0 or toks[i - 1].val not in (".", ":")):
                chain = []
                j = i
                while j + 2 < n and toks[j + 1].val in (".", ":") and toks[j + 2].kind == "name":
                    chain.append((toks[j + 1].val, toks[j + 2].val))
                    j += 2
                called = j + 1 < n and toks[j + 1].val in ("(", "{") or (j + 1 < n and toks[j + 1].kind == "string")
                noargs = called and j + 2 < n and toks[j + 1].val == "(" and toks[j + 2].val == ")"
                yield i, depth, chain, (called, noargs), j
                i = j + 1
                continue
        i += 1


def check_chain(rep, comps, rel, side, line, chain, call):
    called, noargs = call
    if not chain:
        return
    comp = chain[0][1]
    if comp not in comps:
        rep.add("P001", "ERROR", rel, line, f"plsr.{comp} is not a registered component")
        return
    if len(chain) < 2 or comps[comp].get("dynamic"):
        return
    methods = comps[comp]["methods"]
    names = [c[1] for c in chain[1:]]
    # longest prefix of the chain that is a known method
    for k in range(len(names), 0, -1):
        key = ".".join(names[:k])
        if key in methods:
            m = methods[key]
            if called and k == len(names) and m["colon"] is not None:
                sep = chain[k][0]
                shown = f"plsr.{comp}.{key}"
                if m["colon"] and sep == ".":
                    sev = "ERROR" if m["params"] and not noargs else "WARN"
                    rep.add("P004", sev, rel, line,
                            f"{shown} is defined with self - call it as {shown.rsplit('.', 1)[0]}:{names[k-1]}(...); "
                            "with `.` every argument shifts by one")
                elif not m["colon"] and sep == ":" and m["params"]:
                    rep.add("P004", "ERROR", rel, line,
                            f"{shown} has no self parameter - call it with `.`; with `:` the component is passed "
                            f"as `{m['params'][0]}`")
            if side in ("client", "server") and side not in m["sides"] and "shared" not in m["sides"] and "?" not in m["sides"]:
                rep.add("P003", "ERROR", rel, line,
                        f"plsr.{comp}.{key} exists only on {'/'.join(sorted(m['sides']))}, but this file runs on {side}")
            return
        # a namespace prefix (e.g. plsr.Inventory.Items) is fine if any method starts with it
        if any(mk.startswith(key + ".") for mk in methods):
            if k == len(names) and not called:
                return  # plsr.Jobs.Duty being passed around / indexed
            if k == len(names):
                if key + ".__call" not in methods:
                    rep.add("P002", "ERROR", rel, line, f"plsr.{comp}.{key} is a namespace, not a method")
                return
            continue
    if not called:
        # property reads like plsr.State.flags.loggedIn / plsr.Config.X
        return
    rep.add("P002", "ERROR", rel, line,
            f"plsr.{comp}.{'.'.join(names)} not found (component exists; check references/api-index.md)")


def find_handlers(toks):
    """Yield (data_param_names, start, end) for RegisterNetEvent/RegisterServerEvent/
    RegisterServerCallback/AddEventHandler(net) handler bodies."""
    n = len(toks)
    for i, t in enumerate(toks):
        if t.kind != "name" or t.val not in ("RegisterNetEvent", "RegisterServerEvent", "RegisterServerCallback"):
            continue
        j = i
        while j < n and toks[j].val != "function" and j - i < 12:
            j += 1
        if j >= n or toks[j].val != "function":
            continue
        k = j + 1
        while k < n and toks[k].val != "(":
            k += 1
        params = []
        k += 1
        while k < n and toks[k].val != ")":
            if toks[k].kind == "name":
                params.append(toks[k].val)
            k += 1
        depth, m = 1, k + 1
        while m < n and depth:
            if toks[m].kind == "name":
                if toks[m].val in BLOCK_OPEN:
                    depth += 1
                elif toks[m].val in BLOCK_CLOSE:
                    depth -= 1
            m += 1
        data = [p for p in params if p not in ("source", "src", "cb", "callback")]
        yield data, j, m


ASSIGN_OPS = {"=", "+=", "-=", "*=", "/="}


def loop_body(toks, i):
    """toks[i] is 'for'. Return (control variable, body start, body end) or None."""
    if i + 1 >= len(toks) or toks[i + 1].kind != "name":
        return None
    var = toks[i + 1].val
    j = i + 2
    while j < len(toks) and not (toks[j].kind == "name" and toks[j].val == "do"):
        j += 1
    start, depth, k = j + 1, 1, j + 1
    while k < len(toks):
        t = toks[k]
        if t.kind == "name":
            if t.val in BLOCK_OPEN:
                depth += 1
            elif t.val in BLOCK_CLOSE:
                depth -= 1
                if depth == 0:
                    return var, start, k
        k += 1
    return None


def declares(body, k):
    """True when body[k] is a name in a declaration list: `local a, x`, `for a, x`, `function f(a, x)`."""
    j = k - 1
    while j >= 1 and body[j].val == "," and body[j - 1].kind == "name":
        j -= 2
    if j < 0:
        return False
    before = body[j].val
    if before in ("local", "for"):
        return True
    if before == "(":
        # function(x) or function name.path:m(x)
        p = j - 1
        while p >= 0 and (body[p].kind == "name" and body[p].val != "function" or body[p].val in (".", ":")):
            p -= 1
        return p >= 0 and body[p].val == "function"
    return False


def lua55_checks(rep, rel, toks):
    """L001 / L002: code that loads on Lua 5.4 but not on Lua 5.5 (FiveM Enhanced)."""
    for i, t in enumerate(toks):
        if t.kind == "name" and t.val == "global":
            rep.add("L002", "WARN", rel, t.line,
                    "`global` is a reserved word in Lua 5.5 (FiveM Enhanced), even as a field (`t.global`): rename it "
                    "(`isGlobal`), or write a field as `t[\"global\"]` / `[\"global\"] = ...`")
        if not (t.kind == "name" and t.val == "for"):
            continue
        found = loop_body(toks, i)
        if not found:
            continue
        var, start, stop = found
        if var == "_":
            continue
        body = toks[start:stop]
        # A local, a parameter or an inner loop with the same name shadows it: skip the loop rather than guess.
        if any(b.kind == "name" and b.val == var and declares(body, k) for k, b in enumerate(body)):
            continue
        braces = 0
        for k, b in enumerate(body):
            if b.val == "{":
                braces += 1
            elif b.val == "}":
                braces -= 1
            elif (braces == 0 and b.kind == "name" and b.val == var and k + 1 < len(body)
                  and body[k + 1].val in ASSIGN_OPS and (k == 0 or body[k - 1].val not in (".", ":"))):
                rep.add("L001", "WARN", rel, b.line,
                        f"loop assigns its control variable `{var}`: read-only in Lua 5.5 (FiveM Enhanced), where the "
                        f"file won't load. Rename the loop variable (`for raw{var.capitalize()} ...`) and use "
                        f"`local {var} = ...` inside, or use a while loop")
                break


LUA55 = False  # set by --lua55: Pulsar targets legacy FiveM (Lua 5.4), so these rules are opt-in


def check_file(rep, comps, res_dir: Path, f: Path, side: str, own=None):
    rel = f.relative_to(res_dir).as_posix()
    src = f.read_text(encoding="utf-8", errors="replace")
    toks = tokenize(src)
    if LUA55:
        lua55_checks(rep, rel, toks)
    if own is not None:
        check_names(rep, rel, src, own)

    for i, depth, chain, called, end in walk_plsr(toks):
        line = toks[i].line
        if depth <= 0 and res_dir.name != "pulsar_core":
            rep.add("P010", "WARN", rel, line,
                    "plsr used at file top level - this blocks resource start until the component exists and "
                    "errors after 5s if its resource isn't running; the convention is CreateThread / event handler")
        check_chain(rep, comps, rel, side, line, chain, called)

        # Execute:Client target validation
        if [c[1] for c in chain] == ["Execute", "Client"] and called[0]:
            args = []
            k = end + 2
            while k < len(toks) and len(args) < 3 and toks[k].val != ")":
                if toks[k].val != ",":
                    args.append(toks[k])
                k += 1
            if len(args) >= 3 and args[1].kind == "string" and args[2].kind == "string":
                comp, meth = args[1].val[1:-1], args[2].val[1:-1]
                if "." in comp or "." in meth or ":" in meth:
                    rep.add("P040", "ERROR", rel, line,
                            f'Execute:Client("{comp}", "{meth}") - only top-level Component + Method are dispatched')
                elif comp not in comps:
                    rep.add("P041", "ERROR", rel, line, f'Execute:Client target component "{comp}" does not exist')
                else:
                    m = comps[comp]["methods"].get(meth)
                    if not m or not ({"client", "shared", "?"} & m["sides"]):
                        rep.add("P041", "ERROR", rel, line, f'Execute:Client target {comp}.{meth} is not a client method')

    for pat, label in FOREIGN:
        for m in pat.finditer(src):
            rep.add("P020", "WARN", rel, src.count("\n", 0, m.start()) + 1, f"foreign/legacy API: {label}")
    if res_dir.name != "pulsar_core":
        for m in re.finditer(r"exports\[['\"]pulsar_core['\"]\]:FetchComponent|\bCOMPONENTS\.\w+", src):
            rep.add("P021", "WARN", rel, src.count("\n", 0, m.start()) + 1,
                    "use plsr.X instead of FetchComponent/COMPONENTS (plsr caches and self-heals on restart)")

    if side in ("server", "shared"):
        for data, start, stop in find_handlers(toks):
            if not data:
                continue
            body = toks[start:stop]
            for idx, t in enumerate(body):
                if t.val != "plsr":
                    continue
                seg = "".join(x.val for x in body[idx: idx + 8])
                gm = GRANTS.match(seg)
                if not gm:
                    continue
                # split the call's top-level arguments
                k = idx
                while k < len(body) and body[k].val != "(":
                    k += 1
                depth, args, cur = 0, [], []
                while k < len(body):
                    v = body[k].val
                    if v in "({[":
                        depth += 1
                        if depth == 1:
                            k += 1
                            continue
                    elif v in ")}]":
                        depth -= 1
                        if depth == 0:
                            args.append(cur)
                            break
                    if depth == 1 and v == ",":
                        args.append(cur)
                        cur = []
                    else:
                        cur.append(body[k])
                    k += 1
                fn = seg.split("(")[0][len("plsr."):]
                positions = next((pos for prefix, pos in GRANT_ARGS if fn.startswith(prefix)), ())
                hit = set()
                for pos in positions:
                    if pos < len(args):
                        # first name of the expression, e.g. `data` in data.amount / tonumber(data.count)
                        names = [x.val for x in args[pos] if x.kind == "name"]
                        hit |= set(names) & set(data)
                if hit:
                    rep.add("P030", "WARN", rel, t.line,
                            f"plsr.{fn} amount/item comes from client-supplied `{'/'.join(sorted(hit))}` "
                            "- derive it server-side (config/price table) or validate it")


def check_manifest(rep, res_dir: Path, uses_plsr: bool, server_mysql: bool):
    mf = res_dir / "fxmanifest.lua"
    if not mf.exists():
        rep.add("M000", "ERROR", "fxmanifest.lua", 0, "no fxmanifest.lua")
        return {"client": [], "server": [], "shared": []}
    text = mf.read_text(encoding="utf-8", errors="replace")
    globs = parse_manifest(text)
    if uses_plsr and res_dir.name != "pulsar_core" and "@pulsar_core/core/sh_pulsar.lua" not in text:
        rep.add("M001", "ERROR", "fxmanifest.lua", 0, "add: shared_script '@pulsar_core/core/sh_pulsar.lua'")
    if not re.search(r"lua54\s*\(?\s*['\"]yes['\"]", text):
        rep.add("M002", "WARN", "fxmanifest.lua", 0, "add: lua54 'yes'")
    if server_mysql and "@oxmysql/lib/MySQL.lua" not in text:
        rep.add("M003", "ERROR", "fxmanifest.lua", 0, "add: server_script '@oxmysql/lib/MySQL.lua'")
    if uses_plsr and ("@pulsar_core/components/cl_error.lua" not in text or "@pulsar_pwnzor/client/check.lua" not in text):
        rep.add("M004", "INFO", "fxmanifest.lua", 0,
                "standard header also includes client_script '@pulsar_core/components/cl_error.lua' "
                "and client_script '@pulsar_pwnzor/client/check.lua'")
    return globs


def check_resource(res_dir: Path, comps) -> Report:
    rep = Report()
    files = [p for p in res_dir.rglob("*.lua")
             if not any(part in ("node_modules", "dist", ".git") for part in p.relative_to(res_dir).parts)
             and p.name != "fxmanifest.lua"]
    texts = {p: p.read_text(encoding="utf-8", errors="replace") for p in files}
    uses_plsr = any("plsr." in t for t in texts.values())
    mf = res_dir / "fxmanifest.lua"
    globs = parse_manifest(mf.read_text(encoding="utf-8", errors="replace")) if mf.exists() else {"client": [], "server": [], "shared": []}
    server_mysql = any("MySQL." in t and side_of(p.relative_to(res_dir).as_posix(), globs) in ("server", "shared")
                       for p, t in texts.items())
    check_manifest(rep, res_dir, uses_plsr, server_mysql)
    own = resource_names(texts)
    for p in files:
        check_file(rep, comps, res_dir, p, side_of(p.relative_to(res_dir).as_posix(), globs), own)
    return rep


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("resources", nargs="+", type=Path)
    ap.add_argument("--index", type=Path, default=DEFAULT_INDEX)
    ap.add_argument("--local-index", type=Path, default=LOCAL_INDEX,
                    help="the server profile's index, laid over --index (default: the profile pulsar_setup.py wrote)")
    ap.add_argument("--no-local", action="store_true", help="check against upstream PulsarFW only")
    ap.add_argument("--quiet", action="store_true", help="hide INFO")
    ap.add_argument("--lua55", action="store_true",
                    help="also report code that won't load on Lua 5.5 (FiveM Enhanced server). Off by default: "
                         "Pulsar targets legacy FiveM (Lua 5.4)")
    a = ap.parse_args()
    global LUA55
    LUA55 = a.lua55
    if not a.index.exists():
        sys.exit(f"index not found: {a.index} - run build_api_index.py first")
    overlays = [] if a.no_local else [a.local_index]
    comps, _ = load_index(a.index, overlays)
    used = [str(o) for o in overlays if o.exists()]
    print("index: upstream PulsarFW" + (f" + this server's profile ({used[0]})" if used else
          "" if a.no_local else " only. No server profile yet: run `python scripts/pulsar_setup.py` so the "
          "checker knows this server's changes"))

    errors = 0
    order = {"ERROR": 0, "WARN": 1, "INFO": 2}
    for res in a.resources:
        res = res.resolve()
        rep = check_resource(res, comps)
        items = sorted(set(rep.items), key=lambda x: (order[x[0]], x[2], x[3]))
        if a.quiet:
            items = [x for x in items if x[0] != "INFO"]
        print(f"== {res.name}: {sum(1 for x in items if x[0]=='ERROR')} errors, "
              f"{sum(1 for x in items if x[0]=='WARN')} warnings")
        for sev, code, file, line, msg in items:
            print(f"{sev:5} {code} {file}:{line}  {msg}")
        errors += sum(1 for x in items if x[0] == "ERROR")
    sys.exit(1 if errors else 0)


if __name__ == "__main__":
    main()
