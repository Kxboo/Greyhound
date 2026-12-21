"""Checks map_script_check.py and forge_script_name.py on made-up data (2026-12-21). python test_gsc_tools.py

A made-up map: scripts/zm/a.gsc exports f1 f2 f3 f4, scripts/zm/b.gsc calls f1 with 2 arguments, f2, f3 with 3 and f4
with 5, and the map also ships scripts/zm/a.csc, scripts/zm/UP.GSCC and scripts/zm/up.cscc. A made-up mod zones its own
scripts/zm/a.gsc (f1 takes 1, no f2, f3( a = array( 1, 2 ), b ) takes 2, f4( ... ) any) and scripts/zm/up.gsc. The check
must say SPLIT (a.csc, UP.GSC whatever the case), MISSING (f2), PARAMS (f1 and f3: the commas inside a default value are
not parameters) and nothing for f4, and find the files whatever they are named.
"""
import pathlib
import struct
import subprocess
import sys
import tempfile

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import forge_script_name  # noqa: E402
import map_script_check as msc  # noqa: E402

fails = []


def ok(cond, what):
    print(('ok   ' if cond else 'FAIL ') + what)
    if not cond:
        fails.append(what)


def compiled(exports, imports):
    """a minimal T7 compiled script: the magic, the table offsets and counts, the export and import tables"""
    head = bytearray(0x40)
    head[:8] = msc.MAGIC
    ex = b''.join(struct.pack('<IIIII', 0, 0, name, ns, 0) for ns, name in exports)
    im = b''.join(struct.pack('<IIHBB', name, ns, 1, params, 0) + b'\0' * 4 for ns, name, params in imports)
    struct.pack_into('<II', head, 0x20, 0x40, 0x40 + len(ex))
    struct.pack_into('<HH', head, 0x3A, len(exports), len(imports))
    return bytes(head) + ex + im


NS = msc.script_hash('mymap')
F1, F2, F3, F4 = (msc.script_hash(n) for n in ('f1', 'f2', 'f3', 'f4'))
with tempfile.TemporaryDirectory() as td:
    td = pathlib.Path(td)
    m = td / 'map scripts' / 'scripts' / 'zm'
    m.mkdir(parents=True)
    (m / 'a.gscc').write_bytes(compiled([(NS, F1), (NS, F2), (NS, F3), (NS, F4)], []))
    (m / 'b.gscc').write_bytes(compiled([], [(NS, F1, 2), (NS, F2, 0), (NS, F3, 3), (NS, F4, 5)]))
    (m / 'UP.GSCC').write_bytes(compiled([], []))
    (m / 'up.cscc').write_bytes(compiled([], []))
    (m / 'a.csc').write_bytes(compiled([], []))          # another extractor's naming: found by its magic
    (m / 'notes.txt').write_text('not a script')
    (m / 'short.gscc').write_bytes(msc.MAGIC + b'\0' * 8)          # ends too early: said, not a crash
    mod = td / 'my mod'
    (mod / 'zone_source').mkdir(parents=True)
    (mod / 'zone_source' / 'zm_mod.zone').write_text('include,mine\n')
    (mod / 'zone_source' / 'mine.zpkg').write_text('scriptparsetree,scripts/zm/a.gsc\nscriptparsetree,scripts/zm/up.gsc\n')
    (mod / 'scripts' / 'zm').mkdir(parents=True)
    (mod / 'scripts' / 'zm' / 'a.gsc').write_text('function f1( x )\n{\n}\n/* function f2() */\n'
                                                  'function f3( a = array( 1, 2 ), b )\n{\n}\nfunction f4( ... )\n{\n}\n')
    (mod / 'scripts' / 'zm' / 'up.gsc').write_text('function nothing()\n{\n}\n')
    r = subprocess.run([sys.executable, '-I', '-B', str(HERE / 'map_script_check.py'), str(td / 'map scripts'), '--mod', str(mod)],
                       capture_output=True, text=True)
    out = r.stdout + r.stderr
    print(out)
    ok('5 map scripts' in out and 'zm_mod.zone' in out, 'a.gscc, b.gscc, a.csc, UP.GSCC and up.cscc are found by their magic (notes.txt is not), the mode is zm from the paths')
    ok('scripts/zm/short.gsc' in out and 'too early' in out, 'a cut-off script is said and left out')
    ok('SPLIT   scripts/zm/a.gsc' in out, 'SPLIT: the map ships a.csc, the mod zones only a.gsc')
    ok('MISSING scripts/zm/a.gsc' in out and 'func=%08x' % F2 in out, 'MISSING: f2 is only in the map\'s copy (the one in a comment does not count)')
    ok('PARAMS  scripts/zm/a.gsc f1 takes 1, called with more by scripts/zm/b.gsc (2)' in out, 'PARAMS: f1 takes 1, b.gsc passes 2')
    ok('PARAMS  scripts/zm/a.gsc f3 takes 2, called with more by scripts/zm/b.gsc (3)' in out, 'PARAMS: f3 takes 2 (array( 1, 2 ) is one default), b.gsc passes 3')
    ok(' f4 ' not in out, 'f4( ... ) takes any number: no PARAMS')
    ok('SPLIT   scripts/zm/UP.GSC' in out and 'scripts/zm/up.csc' in out, 'SPLIT whatever the case of the names: UP.GSC and up.csc')
    ok('5 function(s) to check' in out, 'five findings: 2 SPLIT, 1 MISSING, 2 PARAMS')
    r = subprocess.run([sys.executable, '-I', '-B', str(HERE / 'map_script_check.py'), str(td / 'map scripts'), '--mod', str(td / 'nope'),
                        '--bo3', str(td / 'nope')], capture_output=True, text=True)
    ok(r.returncode and 'no mod' in r.stderr, 'a wrong --mod says so in a sentence: %s' % r.stderr.strip()[:120])

name = forge_script_name.forge(0xef7f0034, 'mymod_cb_')
ok(name and name.startswith('mymod_cb_') and forge_script_name.script_hash(name) == 0xef7f0034, 'forge_script_name: %s hashes to ef7f0034' % name)
ok(msc.script_hash(name) == 0xef7f0034, 'both tools hash the same way')
print('%d bad' % len(fails))
sys.exit(1 if fails else 0)
