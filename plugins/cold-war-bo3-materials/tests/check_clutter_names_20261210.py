"""Clutter names come from Greyhound's bundled name tables, and a list cached without names is never final.

(2026-12-10, a user's clutter patch placed 0 of 88,643: no name-db download on that PC, and clutter_instances.json had been cached from a run
without names, so every later run reused the empty list.) The toolkit now keeps a model it cannot name as '#<hash>' (hashed=True); the plug-in
names those with the bundled tables (clutter.resolve) every time it reads the list; an older list that DROPPED them is read again.
usage: python -I tests/check_clutter_names_20261210.py"""
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cwbo3 import clutter, gamepictures, vehicles  # noqa: E402

ok = True


def check(what, cond):
    global ok
    ok &= bool(cond)
    print(('ok   ' if cond else 'FAIL ') + what)


INST = lambda m, x: [m, x, 0.0, 0.0, 0.0, 0.0, 0.0, 1.0, 1.0]
with tempfile.TemporaryDirectory() as d:
    cache = Path(d) / 'cache'
    (cache / 'source').mkdir(parents=True)
    f = cache / 'source' / clutter.FILE
    clutter._MODEL_NAMES = {0xabc: 'p7_trash_named_by_table'}
    real_probe, real_zone = gamepictures.probe_folder, vehicles.zone_for
    probe = Path(d) / 'probe'
    probe.mkdir()
    (probe / 'cw_pictures.py').write_text('', encoding='utf8')
    vehicles.zone_for = lambda cache, say: ('zm_test', '')

    def reader(doc):          # a stand-in for the toolkit's cw_clutter.py: writes this list as its read of the game files
        (probe / 'cw_clutter.py').write_text('import json, sys\nout = sys.argv[sys.argv.index("--out") + 1]\njson.dump(%r, open(out, "w"))\n' % doc,
                                             encoding='utf8')

    # 1. a hashed read: '#abc' named by the tables, '#def' unknown -> placed as xmodel_def (2026-12-13), the hashless one counted
    reader(dict(schema=clutter.SCHEMA, hashed=True, unnamed=3, unnamed_hashless=1, models=['p7_named', '#abc', '#def'],
                instances=[INST(0, 1), INST(1, 2), INST(1, 3), INST(2, 4)]))
    gamepictures.probe_folder = lambda: probe
    doc, line = clutter.build(cache, say=lambda *_: None)
    check('a hashed model is named from the tables', doc['models'][1] == 'p7_trash_named_by_table')
    check('unnamed = hashless + instances of models still unknown (1 + 1)', doc['unnamed'] == 2)
    check('the line counts the named instances (3), the hash-named one placed as xmodel_def, the hashless one said', line.startswith('clutter: 3 placed instances of 2 models') and 'placed as xmodel_def' in line and '!! 1 instances' in line)
    names = []
    rows, led = clutter.rows(cache, names, [])
    check('rows place the named ones and the hash-named one (4), named first', len(rows) == 4 and '#def' not in names and names[int(rows[-1][0])] == 'xmodel_def' and 'p7_trash_named_by_table' in names)
    check('the ledger says how many can never be placed (no name, no hash: 1) and how many are hash-named (1)', led.get('unnamed') == 1 and led.get('hash_named') == 1)
    check('this run\'s list keeps the hashes', json.loads(f.read_text(encoding='utf8'))['models'][1] == '#abc')

    # 2. (2026-12-17, the user: "the user never asked for it to be cache") a list an earlier export left in the cache is NEVER used:
    # without a reader there is no clutter, said loudly, and the old list is gone
    f.write_text(json.dumps(dict(schema=clutter.SCHEMA, unnamed=5, models=['p7_named'], instances=[INST(0, 1)])), encoding='utf8')
    gamepictures.probe_folder = lambda: None
    doc, line = clutter.build(cache, say=lambda *_: None)
    check('an earlier export\'s list is not used: no reader -> no clutter, said loudly', doc is None and line.startswith('!! clutter') and not f.is_file())

    # 3. with the reader: this export's own read is used, not the old list
    f.write_text(json.dumps(dict(schema=clutter.SCHEMA, unnamed=5, models=['p7_stale'], instances=[INST(0, 1)])), encoding='utf8')
    reader(dict(schema=clutter.SCHEMA, hashed=True, unnamed=1, unnamed_hashless=0, models=['#abc'], instances=[[0, 1, 0, 0, 0, 0, 0, 1, 1]]))
    gamepictures.probe_folder = lambda: probe
    doc, line = clutter.build(cache, say=lambda *_: None)
    check('this export\'s read is used and named from the tables, never the old list',
          doc['models'] == ['p7_trash_named_by_table'] and doc['unnamed'] == 0 and json.loads(f.read_text(encoding='utf8'))['models'] == ['#abc'])
    gamepictures.probe_folder, vehicles.zone_for = real_probe, real_zone

# 4. the real tables Greyhound ships (only where this runs beside a Greyhound with package_index)
clutter._MODEL_NAMES = None
n = len(clutter.model_names())
if n:
    check('Greyhound\'s bundled model names load (%d)' % n, n > 10000)
else:
    print('skip (no Greyhound package_index found from here)')
print('PASS' if ok else 'FAILED')
sys.exit(0 if ok else 1)
