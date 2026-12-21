#!/usr/bin/env python3
"""Every bug the scanner must keep catching, and code it must keep passing. python tests/run_tests.py

A bug the game found and the scan missed gets a case here (a small folder in tests/cases) when the scanner is fixed.
Each case: (folder, expected error messages and the functions that must be on their stacks; [] = must pass clean).
"""
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SCAN = os.path.join(HERE, "..", "scan.py")
sys.path.insert(0, os.path.join(HERE, ".."))
from scan import find_stock  # noqa: E402

# (2026-12-21) these pass or fail on syntax and linker globals alone: they run without a stock Lua dump too
NO_DUMP = {"cases/syntax_error", "cases/linker_banned_global", "cases/havok_syntax", "cases/clean_widget"}
# (2026-12-21 review) the run pass's own behaviour, against a stand-in dump (tests/stub_stock, no game code): always run
STUB = os.path.join(HERE, "stub_stock")
STUB_CASES = [
    ("stub_cases/hang_in_pcall", [("hang: gave up", ["CoD.TestHang.new"])]),
    ("stub_cases/dll_loader", [("attempt to call local 'loader'", ["CoD.TestDll.new"])]),
    ("stub_cases/utf8_message", [("Zo\u00eb's widget broke", ["CoD.TestName.new"])]),
    # the same widget in a folder whose name Lua's ANSI file functions can't take as UTF-8 (copied there at run time)
    ("Zo\u00eb mod", [("Zo\u00eb's widget broke", ["CoD.TestName.new"])]),
]

CASES = [
    # in game 2026-11-04: UI Error 90768. Stock UIText.addElementBefore reads an undefined global
    ("samples/skin_bug", [("newChildElement", ["LUI.UIText.addElementBefore", "skin", "H.Compass", "CoD.AetheriumCompass.new"])]),
    ("cases/uitext_add_before", [("newChildElement", ["LUI.UIText.addElementBefore", "CoD.TestUIText.new"])]),
    # in game 2026-11-04: an empty model gives no value at all, so tonumber() has no argument. Subscribing calls back at once
    ("cases/empty_model_tonumber", [("bad argument #1 to 'tonumber'", ["CoD.TestEmptyModel.new"])]),
    ("cases/syntax_error", [("expected", [])]),
    ("cases/typo_function", [("NotARealFunction", ["CoD.TestTypo.new"])]),
    # link 2026-11-08: "index global 'ERR'" from getmetatable. The linker rejects it, plain Lua is happy
    ("cases/linker_banned_global", [("uses global 'getmetatable'", [])]),
    ("cases/clean_widget", []),
    # HavokScript syntax plain Lua 5.1 refuses, and a UTF-8 BOM
    ("cases/havok_syntax", []),
]


def main():
    import shutil
    import tempfile
    import time
    failed = 0
    have_stock = bool(find_stock(HERE))
    skipped = [folder for folder, _ in CASES if not have_stock and folder not in NO_DUMP]
    temp = tempfile.mkdtemp(prefix="bo3_lua_scan_test_")
    shutil.copytree(os.path.join(HERE, "stub_cases", "utf8_message"), os.path.join(temp, "Zo\u00eb mod"))
    runs = [(folder, expected, []) for folder, expected in CASES if folder not in skipped]
    runs += [(folder, expected, ["--stock", STUB]) for folder, expected in STUB_CASES]
    for folder, expected, extra in runs:
        path = os.path.normpath(os.path.join(temp if folder.startswith("Zo") else HERE, folder))
        started = time.time()
        r = subprocess.run([sys.executable, SCAN, path, "--json"] + extra, capture_output=True, text=True, errors="replace")
        try:
            result = json.loads(r.stdout)
        except ValueError:
            result = {"fatal": (r.stdout + r.stderr).strip()[-300:] or "no output"}
        if "fatal" in result:          # (2026-12-21 review) the scan could not run: a FAIL, not a crash of this script
            print("FAIL  %s\n      could not run: %s" % (folder, result["fatal"]))
            failed += 1
            continue
        errors = [f for f in result["findings"] if f["severity"] == "error"]
        problems = []
        for text, functions in expected:
            match = [f for f in errors if text in str(f["message"])]
            if not match:
                problems.append("missed: " + text)
                continue
            stack = [frame["function"] for frame in match[0]["frames"]]
            problems += ["%r not on the stack %r" % (name, stack) for name in functions if name not in stack]
        if not expected and errors:
            problems += ["false alarm: %s" % f["message"] for f in errors]
        if folder.endswith("hang_in_pcall") and time.time() - started > 60:
            problems.append("the hang took %.0f s to be called one" % (time.time() - started))
        if folder.startswith("Zo") and not any("Zo\u00eb mod" in str(f["file"]) for f in errors):
            problems.append("the report does not name the real folder: %s" % [f["file"] for f in errors])
        print("%-5s %s" % ("FAIL" if problems else "ok", folder))
        for problem in problems:
            print("      " + problem)
        failed += bool(problems)
    if skipped:
        print("!! no stock Lua dump (BO3_LUA_STOCK, or a T7LuaRepo dump above this folder): skipped %d cases that need the run pass: %s"
              % (len(skipped), ", ".join(skipped)))
    shutil.rmtree(temp, ignore_errors=True)
    print("%d of %d failed" % (failed, len(runs)))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
