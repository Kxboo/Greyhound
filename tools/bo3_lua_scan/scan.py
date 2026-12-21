#!/usr/bin/env python3
"""bo3_lua_scan: find Black Ops III Lua errors with no game running.

    python scan.py <file or folder> [...]            readable report
    python scan.py <file or folder> --json           machine readable, for scripts and agents
    python scan.py <file or folder> --static-only    syntax + globals only, no run pass

Exit code: 0 clean, 1 findings at or above --fail-on, 2 could not run. Standard library only. See README.md.
"""
import argparse
import codecs
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
LUA = os.path.join(HERE, "bin", "lua51.exe")
LUAC = os.path.join(HERE, "bin", "luac51.exe")
HARNESS = os.path.join(HERE, "runtime", "harness.lua")
MARK = "\x01BO3SCAN "
LUA_STD = {"assert", "collectgarbage", "dofile", "error", "gcinfo", "getfenv", "getmetatable", "ipairs", "load", "loadfile",
           "loadstring", "module", "newproxy", "next", "pairs", "pcall", "print", "rawequal", "rawget", "rawset", "require",
           "select", "setfenv", "setmetatable", "tonumber", "tostring", "type", "unpack", "xpcall", "_G", "_VERSION", "coroutine",
           "debug", "io", "math", "os", "package", "string", "table"}
# Exist in plain Lua, so the run pass can't see a problem, but L3akMod (the linker) fails on them with
# "attempt to index global 'ERR'" and never names the file. A local from require("io") is fine.
LINKER_BANNED = {"io", "os", "getmetatable", "setmetatable", "rawset"}
NOT_ELEMENT_METHODS = {"lower", "upper", "sub", "len", "find", "gsub", "gmatch", "match", "rep", "byte", "format", "reverse"}
NATIVE_VALUES = {"Dvar"}
# what the game has loaded before a mod's Lua runs (the stock HUD and lobby both start from these)
BOOT = ["ui.LUI.lui", "ui.T6.CoDBase", "ui.uieditor.conditions", "ui.uieditor.actions", "ui.uieditor.datasources"]
SEVERITY = {"linker_global": "error", "syntax": "error", "load": "error", "build": "error", "missing_require": "error", "callback": "warning",
            "undefined_global": "warning", "not_zoned": "warning", "new_global": "warning", "callback_nil": "warning", "pcall": "note"}
RANK = {"note": 0, "warning": 1, "error": 2}
EXPLAIN = {"callback": "while a model callback ran with fake data (number 1)",
           "callback_nil": "while a model callback ran with no data, which a real model can have",
           "build": "while building the widget or menu", "pcall": "a pcall caught this, so it stays silent in the game", "load": "while the file loaded"}
# data the scanner invented can cause these: the code may be fine in a game
FAKE_DATA = ("attempt to compare", "got table", "attempt to perform arithmetic on field '?'", "a number value",
             "got number")
# decompiled stock names: stock's own code failed, on a stand-in or on dump damage more often than on the mod's input
DUMP_NAME = re.compile(r"f\d+_(?:local|arg)\d+|field '\?'")
INDEX_VERSION = 2          # (2026-12-21 review) part of the index cache key: a scanner change that adds index fields rebuilds it
# Lua comments, blanked to their newlines so line numbers stay right: a commented-out require is not a require
LUA_COMMENT = re.compile(r"--\[(=*)\[.*?\]\1\]|--[^\n]*", re.S)


def strip_comments(source):
    return LUA_COMMENT.sub(lambda m: "\n" * m.group(0).count("\n"), source)


# (2026-12-21 review) lua51.exe and luac51.exe open files with Windows' ANSI functions, so a path with other characters
# (a mod folder "Zoë mod", a user name in %TEMP%) built nothing and said nothing. Such a path goes as its short 8.3 name,
# else in the Windows code page; LUA_NAMES maps short names back for the report.
LUA_NAMES = {}
ANSI = "mbcs" if os.name == "nt" else "utf8"
SEP = re.compile(r"[\\/]")
codecs.register_error("bo3scan_ansi", lambda e: (e.object[e.start:e.end].decode(ANSI, "replace"), e.end))


def lua_path(path):
    """the path as Lua can open it, or None when no form of it can be"""
    if os.name != "nt" or path.isascii():
        return path
    import ctypes
    buf = ctypes.create_unicode_buffer(32768)
    short = buf.value if ctypes.windll.kernel32.GetShortPathNameW(path, buf, 32768) else ""
    if short and short.isascii():
        LUA_NAMES[short] = path
        return short
    try:
        path.encode(ANSI)
        return path
    except UnicodeError:
        return None


def unshort(value):
    """every string of a record from Lua, with short names back to the real ones"""
    if isinstance(value, dict):
        return {k: unshort(v) for k, v in value.items()}
    if isinstance(value, list):
        return [unshort(v) for v in value]
    if isinstance(value, str):
        for short, real in LUA_NAMES.items():
            pattern = r"[\\/]".join(re.escape(part) for part in SEP.split(short))
            value = re.sub(pattern, lambda m: real.replace("\\", "/") if "/" in m.group(0) else real, value, flags=re.I)
    return value


def from_lua_bytes(raw):
    """Lua's output: UTF-8 (source text, messages), with any byte that isn't read in the Windows code page (a path)"""
    return raw.decode("utf8", "bo3scan_ansi")


def find_stock(start):
    env = os.environ.get("BO3_LUA_STOCK")
    if env:
        return env
    path = os.path.abspath(start)
    while True:
        dumps = os.path.join(path, "_extracted_source_files", "T7LuaRepo", "Dumps")
        if os.path.isdir(dumps):
            names = sorted(n for n in os.listdir(dumps) if n.startswith("PC_Ship"))
            if names:
                return os.path.join(dumps, names[-1])
        parent = os.path.dirname(path)
        if parent == path:
            return None
        path = parent


def find_root(path):
    """The folder a file's `require` paths start from: the parent of its ui/ or ui_mp/ folder."""
    path = os.path.abspath(path)
    probe = path
    while True:
        parent = os.path.dirname(probe)
        if parent == probe:
            return os.path.dirname(path) if os.path.isfile(path) else path
        if os.path.basename(probe).lower() in ("ui", "ui_mp", "lua"):
            return parent
        if os.path.isdir(os.path.join(probe, "ui")) and probe != path:
            return probe
        probe = parent


def missing_paths(paths):
    return [p for p in paths if not os.path.exists(p)]


def lua_files(paths):
    out = []
    for path in paths:
        if os.path.isdir(path):
            for d, _, names in os.walk(path):
                out += [os.path.join(d, n) for n in names if n.lower().endswith(".lua")]
        elif os.path.isfile(path):
            out.append(path)
    return sorted({os.path.abspath(p) for p in out})


def mod_files(root):
    return lua_files([os.path.join(root, d) for d in ("ui", "ui_mp", "lua") if os.path.isdir(os.path.join(root, d))])


def lua_string(s):
    return '"' + s.replace("\\", "/").replace('"', '\\"') + '"'


def compile_file(path):
    """(syntax error or None, [(op, name, line)]) for every global read and write, from the compiler's own listing."""
    lp = lua_path(path)
    if lp is None:
        return "%s:0: Lua can't open this path (characters outside the Windows code page, no short name): move or rename it" % path, []
    r = subprocess.run([LUAC, "-l", "-p", lp], capture_output=True)
    if r.returncode:
        return unshort(from_lua_bytes(r.stderr).strip()), []
    r.stdout = from_lua_bytes(r.stdout)
    out = []
    for line in r.stdout.splitlines():
        m = re.search(r"\[(\d+)\]\s+(GETGLOBAL|SETGLOBAL)\s+.*;\s*(\S+)", line)
        if m:
            out.append((m.group(2), m.group(3), int(m.group(1))))
    return None, out


def compile_all(files):
    with ThreadPoolExecutor(8) as pool:
        return dict(zip(files, pool.map(compile_file, files)))


def build_index(stock, cache_dir):
    """What stock Lua expects from the engine: names it uses and never defines. Cached per dump."""
    # (2026-12-21 review) the dump's path alone kept an old index after the dump or the scanner changed
    count, newest = 0, 0.0
    for d, _, names in os.walk(stock):
        for n in names:
            if n.lower().endswith(".lua"):
                count += 1
                newest = max(newest, os.path.getmtime(os.path.join(d, n)))
    key = hashlib.sha1(("%s|%d|%d|%d" % (stock.lower(), count, int(newest), INDEX_VERSION)).encode()).hexdigest()[:12]
    lua_path = os.path.join(cache_dir, "index_%s.lua" % key)
    json_path = os.path.join(cache_dir, "index_%s.json" % key)
    if os.path.exists(lua_path) and os.path.exists(json_path):
        with open(json_path, encoding="utf8") as f:
            return lua_path, json.load(f)
    os.makedirs(cache_dir, exist_ok=True)
    files = lua_files([stock])
    calls, defined, engine, called_words = set(), set(), set(), set()
    global_files, cod_files, lui_files, implicit = {}, {}, {}, {}
    indented = {"CoD": {}, "LUI": {}}
    def where(table, names, path):
        module = os.path.relpath(path, stock)[:-4].replace(os.sep, ".")
        for name in names:
            name = "".join(name) if isinstance(name, tuple) else name
            if "-" not in module and len(module) < len(table.get(name, module + "x")):
                table[name] = module
    for path in files:
        with open(path, encoding="utf8", errors="replace") as f:
            s = f.read()
        calls.update(re.findall(r":\s*([A-Za-z_]\w*)\s*\(", s))
        defined.update(re.findall(r"\.([A-Za-z_]\w*)\s*=\s*function", s))
        defined.update(re.findall(r"function\s+[\w.]*[.:]([A-Za-z_]\w*)\s*\(", s))
        engine.update(re.findall(r"\bEngine\.([A-Za-z_]\w*)", s))
        called_words.update(re.findall(r"(?<![.:\w])([A-Za-z_]\w*)\s*\(", s))
        for table, field in re.findall(r"^([A-Z]\w*)\.(\w+)\s*=", s, re.M):
            where(implicit.setdefault(table, {}), [field], path)
        where(global_files, re.findall(r"^(?:function\s+([A-Za-z_]\w*)\s*\(|([A-Za-z_]\w*)\s*=[^=])", s, re.M), path)
        for table, name in ((cod_files, "CoD"), (lui_files, "LUI")):
            # at the top of a file first; inside an `if not CoD.X then` only if nothing sets it at the top
            where(table, re.findall(r"^(?:function\s+%s\.(\w+)\s*\(|%s\.(\w+)\s*=[^=])" % (name, name), s, re.M), path)
            for found in re.findall(r"^\s+%s\.(\w+)\s*=[^=]" % name, s, re.M):
                indented[name].setdefault(found, os.path.relpath(path, stock)[:-4].replace(os.sep, "."))
    for table, name in ((cod_files, "CoD"), (lui_files, "LUI")):
        for found, module in indented[name].items():
            table.setdefault(found, module)
    reads, writes = set(), set()
    for _, entries in compile_all(files).values():
        for op, name, _ in entries:
            (reads if op == "GETGLOBAL" else writes).add(name)
    # native means stock calls it and nothing defines it. A value stock reads and never sets is a bug in stock (its
    # newChildElement crashes UIText.addElementBefore in the real game), so it stays nil here too
    native_globals = sorted(((reads - writes) & called_words) - LUA_STD - {"Engine", "Enum"} | NATIVE_VALUES)
    # all of them: a name stock defines on one class can still be native on another (UIImage's setImage). Anything
    # really defined on UIElement keeps its Lua version
    methods = sorted(calls - NOT_ELEMENT_METHODS)
    for name in list(implicit):
        if name in writes or name in ("CoD", "LUI", "Engine", "Enum"):
            del implicit[name]
    for name in ("function", "if", "for", "while", "local", "return", "end", "CoD", "LUI", "Engine", "Enum"):
        global_files.pop(name, None)
    data = {"methods": methods, "engine": sorted(engine), "native_globals": native_globals,
            "stock_globals": sorted(writes | set(implicit))}
    with open(lua_path, "w", encoding="utf8") as f:
        f.write("return {\n")
        for name in ("methods", "engine", "native_globals"):
            f.write("%s = {" % name)
            f.write(",".join("[%s]=true" % lua_string(n) for n in data[name]))
            f.write("},\n")
        f.write("implicit_tables = {")
        for name, table in sorted(implicit.items()):
            f.write("[%s]={%s}," % (lua_string(name), ",".join("[%s]=%s" % (lua_string(k), lua_string(v))
                                                              for k, v in sorted(table.items()))))
        f.write("},\n")
        for name, table in (("global_files", global_files), ("cod_files", cod_files), ("lui_files", lui_files)):
            f.write("%s = {" % name)
            f.write(",".join("[%s]=%s" % (lua_string(k), lua_string(v)) for k, v in sorted(table.items())))
            f.write("},\n")
        f.write("}\n")
    with open(json_path, "w", encoding="utf8") as f:
        json.dump(data, f)
    return lua_path, data


def finding(stage, file, line, func, message, frames=None):
    return {"severity": SEVERITY.get(stage, "warning"), "stage": stage, "file": file, "line": line, "function": func,
            "message": message, "frames": frames or []}


def static_pass(files, root, index):
    found = []
    # every global any file of the mod sets counts as defined: load order is the game's business
    compiled = compile_all(sorted(set(mod_files(root)) | set(files)))
    mod_writes = {name for _, entries in compiled.values() for op, name, _ in entries if op == "SETGLOBAL"}
    known = (LUA_STD | set(index["native_globals"]) | set(index["stock_globals"]) | mod_writes | {"Engine", "Enum"}) if index else None
    for path in files:
        error, entries = compiled[path]
        if error:
            m = re.search(r"\.lua:(\d+): (.*)$", error, re.I)
            found.append(finding("syntax", path, int(m.group(1)) if m else 0, None, m.group(2) if m else error))
        seen = set()
        for op, name, line in entries:
            if op == "GETGLOBAL" and name in LINKER_BANNED:
                found.append(finding("linker_global", path, line, None,
                                     "uses global '%s': the link fails with \"index global 'ERR'\" (README: linker_global)" % name))
            if known is not None and op == "GETGLOBAL" and name not in known and name not in seen:
                seen.add(name)
                found.append(finding("undefined_global", path, line, None,
                                     "reads global '%s', which nothing in the mod or stock Lua defines" % name))
    for path in files if index else []:
        with open(path, encoding="utf8", errors="replace") as f:
            source = strip_comments(f.read())
        for m in re.finditer(r"""\brequire\s*\(?\s*["']([\w.]+)["']\s*(?:\)|$)""", source, re.M):
            rel = m.group(1).replace(".", os.sep) + ".lua"
            if rel.lower() in ("io.lua", "os.lua", "debug.lua", "string.lua", "table.lua", "math.lua", "package.lua"):
                continue
            # a compiled .luac is there for the game, just not readable here
            if not any(os.path.isfile(os.path.join(r, rel)) for r in (root, index["stock_path"])) \
                    and not os.path.isfile(os.path.join(root, rel + "c")):
                found.append(finding("missing_require", path, source.count("\n", 0, m.start()) + 1, None,
                                     "requires '%s', which isn't in the mod or the stock dump" % m.group(1)))
                # indented: inside a function or a guard, so it only fails if that code runs
                if source[source.rfind("\n", 0, m.start()) + 1:m.start()][:1] in (" ", "\t"):
                    found[-1]["severity"] = "warning"
    return found


def zone_pass(files, root):
    """A mod file the game never sees: on disk but in no zone, so `require` fails only in the game."""
    zone_dir = os.path.join(root, "zone_source")
    if not os.path.isdir(zone_dir):
        return [], False
    listed = set()
    for name in os.listdir(zone_dir):
        if name.lower().endswith((".zone", ".zpkg")):
            with open(os.path.join(zone_dir, name), encoding="utf8", errors="replace") as f:
                text = re.sub(r"//[^\n]*", "", f.read())          # (2026-12-21 review) a //rawfile line is not zoned
                listed.update(m.lower().replace("\\", "/") for m in re.findall(r"rawfile,\s*([^\s,]+)", text))
    found = []
    for path in files:
        rel = os.path.relpath(path, root).replace("\\", "/").lower()
        if rel.startswith(("ui/", "ui_mp/")) and rel not in listed:
            found.append(finding("not_zoned", path, 0, None,
                                 "not listed as a rawfile in any zone or zpkg: the game won't find it"))
    return found, True


def run_pass(files, context, root, stock, index_path, fire, timeout):
    lp = {p: lua_path(p) for p in [root, stock, index_path, HARNESS] + list(files) + list(context)}
    lost = [p for p, q in lp.items() if q is None]
    if lost:          # said, never an empty run
        return [], "Lua can't open these paths (characters outside the Windows code page, no short name): " + ", ".join(lost[:5])
    config = ["return {", "root = %s," % lua_string(lp[root]), "stock = %s," % lua_string(lp[stock]),
              "index = %s," % lua_string(lp[index_path]), "fire = %s," % ("true" if fire else "false"), "boot = {"]
    config += [lua_string(m) + "," for m in BOOT]
    config += ["},", "targets = {"] + [lua_string(lp[p]) + "," for p in files]
    config += ["},", "context = {"] + [lua_string(lp[p]) + "," for p in context] + ["},", "}"]
    with tempfile.NamedTemporaryFile("w", suffix=".lua", delete=False, encoding=ANSI) as f:
        f.write("\n".join(config))
        config_path = f.name
    records, crash = [], None

    def read(out):
        for raw in (out or b"").split(b"\n"):
            line = from_lua_bytes(raw)
            at = line.find(MARK)
            if at >= 0:
                try:
                    records.append(unshort(json.loads(line[at + len(MARK):])))
                except ValueError:
                    pass
    try:
        r = subprocess.run([LUA, lp[HARNESS], lua_path(config_path) or config_path], capture_output=True, timeout=timeout, cwd=HERE)
        read(r.stdout)
        if r.returncode != 0:
            crash = r.stderr.decode("utf8", "replace").strip()[-600:] or "exit code %d" % r.returncode
    except subprocess.TimeoutExpired as e:
        read(e.stdout)          # (2026-12-21 review) what was found before the limit is kept
        crash = "the run pass passed its %d s limit" % timeout
    finally:
        os.unlink(config_path)
    return records, crash


def from_record(record):
    frames = [{"file": f.get("file"), "line": f.get("line"), "function": f.get("func"), "defined": f.get("defined"),
               "target": f.get("target")} for f in record.get("frames", [])]
    top = next((f for f in frames if f["target"]), None)
    file, line = (top["file"], top["line"]) if top else (record.get("target"), 0)
    if record["stage"] == "syntax":
        m = re.search(r":(\d+):", record["message"])
        line = int(m.group(1)) if m else 0
    out = finding(record["stage"], file, line, top["function"] if top else None, record["message"], frames)
    if any(text in record["message"] for text in FAKE_DATA):
        out["severity"] = "note" if record["stage"].startswith("callback") else "warning"
        out["note"] = "could come from the scanner's stand-in data: check it"
    elif frames and not frames[0]["target"] and DUMP_NAME.search(record["message"]):
        out["severity"] = "note"
        out["note"] = "failed inside stock code: more likely the stand-ins or the dump than this file"
    return out


def short(path, root):
    try:
        rel = os.path.relpath(path, root)
        return path if rel.startswith("..") else rel.replace("\\", "/")
    except (ValueError, TypeError):
        return str(path)


def clean_message(message):
    """The error text without Lua's own (often cut short) path: the file and line are printed already."""
    return re.sub(r"^.*?\.lua:\d+: ", "", str(message))


def print_report(result, root):
    for f in result["findings"]:
        where = short(f["file"], root)
        if f["line"]:
            where += ":%d" % f["line"]
        print("%-7s %s" % (f["severity"].upper(), where + (" in " + f["function"] if f["function"] else "")))
        print("        " + clean_message(f["message"]))
        if f["stage"] in EXPLAIN:
            print("        " + EXPLAIN[f["stage"]])
        if f.get("note"):
            print("        " + f["note"])
        for frame in f["frames"][:10]:
            print("          %s:%s  %s" % (short(frame["file"], root), frame["line"], frame["function"]))
        print()
    s = result["summary"]
    print("%d files: %d errors, %d warnings, %d notes" % (s["files"], s["error"], s["warning"], s["note"]))
    print("run pass: %s" % s["run"])
    if not s.get("stock_dump"):
        print("checked without a stock Lua dump: syntax, linker globals and zones only")
    print("not checked: real game data and timing, native engine behaviour, visuals, engine limits")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("paths", nargs="*", help="Lua files or folders")
    ap.add_argument("--files-from", help="a text file listing more paths, one per line")
    ap.add_argument("--root", help="folder that `require` paths start from (default: found from the paths)")
    ap.add_argument("--stock", help="stock Lua dump folder (default: BO3_LUA_STOCK, or a T7LuaRepo dump above the paths)")
    ap.add_argument("--json", action="store_true", help="print one JSON object")
    ap.add_argument("--static-only", action="store_true", help="syntax, globals, requires, zones: no run pass")
    ap.add_argument("--no-context", action="store_true", help="run only the given files, not the rest of the mod")
    ap.add_argument("--no-fire", action="store_true", help="don't fire model callbacks with fake data")
    ap.add_argument("--fail-on", choices=["error", "warning", "note"], default="error")
    ap.add_argument("--timeout", type=int, default=600)
    ap.add_argument("--cache", default=os.path.join(tempfile.gettempdir(), "bo3_lua_scan"))
    args = ap.parse_args()

    def fail(text):
        print(json.dumps({"fatal": text}) if args.json else "bo3_lua_scan: " + text)
        return 2

    lost = [os.path.basename(p) for p in (LUA, LUAC) if not os.path.exists(p)]
    if lost:
        return fail("bin\\%s missing: run build.bat" % (" and bin\\".join(lost) + (" are" if len(lost) > 1 else " is")))
    if args.files_from:
        with open(args.files_from, encoding="utf8") as f:
            args.paths += [line.strip() for line in f if line.strip()]
    gone = missing_paths(args.paths)          # (2026-12-21 review) a mistyped path was dropped without a word
    if gone:
        return fail("no such file or folder: " + ", ".join(gone))
    files = lua_files(args.paths)
    if not files:
        return fail("no .lua files in " + ", ".join(args.paths))
    root = os.path.abspath(args.root) if args.root else find_root(files[0])
    stock = args.stock or find_stock(files[0])
    if stock and not os.path.isdir(stock):
        return fail("no stock Lua dump in %s (--stock or BO3_LUA_STOCK)" % stock)
    # (2026-12-21) no stock dump (it isn't included, and not everyone has one): the checks that need none still run, and the
    # report says which were skipped
    no_stock = "skipped: no stock Lua dump (give --stock or set BO3_LUA_STOCK for the run pass, undefined globals and requires)"
    if stock:
        stock = os.path.abspath(stock)
        index_path, index = build_index(stock, args.cache)
        index["stock_path"] = stock
    else:
        index_path, index = None, None
    found = static_pass(files, root, index)
    zone_found, zones = zone_pass(files, root)
    found += zone_found

    run_state = "skipped (--static-only)" if args.static_only or stock else no_stock
    environment, boot_errors = [], []
    if not args.static_only and stock:
        targets = {os.path.normcase(p) for p in files}
        context = [] if args.no_context else [p for p in mod_files(root) if os.path.normcase(p) not in targets]
        records, crash = run_pass(files, context, root, stock, index_path, not args.no_fire, args.timeout)
        done = next((r for r in records if r["kind"] == "done"), None)
        for r in records:
            if r["kind"] == "finding":
                f = from_record(r)
                # the run pass finds syntax errors too: the static pass has them already
                if f["stage"] != "syntax":
                    found.append(f)
            elif r["kind"] == "environment":
                environment.append(r)
            elif r["kind"] == "boot":
                boot_errors.append(r)
        if crash:
            run_state = "STOPPED EARLY, results are partial: " + crash
        elif done:
            run_state = "built %d widgets and menus, %d model subscriptions" % (done["built"], done["subscriptions"])
        else:
            run_state = "ended without finishing"

    found.sort(key=lambda f: (-RANK[f["severity"]], str(f["file"]), f["line"] or 0))
    counts = {k: sum(1 for f in found if f["severity"] == k) for k in RANK}
    summary = dict(counts, files=len(files), run=run_state, environment=len(environment), boot_errors=len(boot_errors),
                   zones_checked=zones, stock_dump=bool(stock))
    result = {"root": root, "stock": stock, "summary": summary, "findings": found,
              "boot_errors": [{"module": b.get("module"), "message": b.get("message")} for b in boot_errors],
              "environment": [{"target": e.get("target"), "message": e.get("message")} for e in environment]}
    if args.json:
        print(json.dumps(result, indent=1))
    else:
        print_report(result, root)
    failed = any(RANK[f["severity"]] >= RANK[args.fail_on] for f in found)
    return 2 if run_state.startswith("STOPPED") and not failed else (1 if failed else 0)


if __name__ == "__main__":
    sys.exit(main())
