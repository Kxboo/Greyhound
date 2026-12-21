r"""(2026-12-13) Clutter of models known only by their hash is placed (as xmodel_<hash>), after the named clutter.

mp_drive: 873 clutter instances of 3 models with no name in any table ('#8d03ae6a382d15b' ...) were never placed ("no known name"). The offline
exporter makes them from the game files under Greyhound's name for an unnamed model, xmodel_<hash> (3 of 3, foliage cards). Now they are
placed by that name, AFTER the named rows, so an older package keeps its clutter places (guids by row index) and a patch adds only them.
    <Greyhound>\tools\runtime\python.exe -I tests\check_clutter_hash_named_20261213.py
"""
import json
import shutil
import sys
import tempfile
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN))
from cwbo3 import clutter          # noqa: E402

ok = bad = 0


def check(what, cond, detail=''):
    global ok, bad
    print(('ok   ' if cond else 'BAD  ') + what + ('' if cond else '   ' + str(detail)[:300]))
    ok, bad = ok + bool(cond), bad + (not cond)


def row(m, x):
    return [m, float(x), 0.0, 0.0, 0.0, 0.0, 0.0, 1.0, 1.0]


clutter.model_names = lambda: {}          # no name table: the hashes stay unnamed
tmp = Path(tempfile.mkdtemp(prefix='cw_clutter_hash_'))
try:
    src = tmp / 'cache' / 'source'
    src.mkdir(parents=True)
    doc = dict(schema=clutter.SCHEMA, models=['p_named_bush', '#8d03ae6a382d15b'], hashed=True, unnamed=3, unnamed_hashless=0,
               instances=[row(0, 0), row(1, 100), row(0, 200), row(1, 300), row(0, 400), row(1, 500)])
    (src / clutter.FILE).write_text(json.dumps(doc), encoding='utf8')
    names = ['p_existing']
    rows, led = clutter.rows(tmp / 'cache', names, [])
    got = [(names[int(r[0])], r[1]) for r in rows]
    check('named clutter first, in its own order (its places stay as an older export gave them)', got[:3] == [('p_named_bush', 0), ('p_named_bush', 200), ('p_named_bush', 400)], got)
    check('   then the hash-only model, placed as xmodel_<hash>', got[3:] == [('xmodel_8d03ae6a382d15b', 100), ('xmodel_8d03ae6a382d15b', 300), ('xmodel_8d03ae6a382d15b', 500)], got)
    check('   the ledger counts them, and nothing is left unnamed', led['hash_named'] == 3 and led['unnamed'] == 0 and led['added'] == 6, led)
    names2 = ['p_named_bush', 'xmodel_8d03ae6a382d15b']          # what an earlier export already placed
    rows2, led2 = clutter.rows(tmp / 'cache', names2, [[1, 100.5, 0, 0], [0, 0.0, 0, 0]])
    check('an instance already placed by the map (same model, same spot) is not placed twice, by hash name too', led2['already_placed'] == 2, led2)
    s = clutter.summary(clutter.resolve(json.loads((src / clutter.FILE).read_text(encoding='utf8'))), 'test')
    check('the export line says they are placed (not "NOT placed")', 'placed as xmodel_8d03ae6a382d15b' in s and 'NOT placed' not in s, s)
    doc['unnamed_hashless'] = 4
    (src / clutter.FILE).write_text(json.dumps(doc), encoding='utf8')
    s2 = clutter.summary(clutter.resolve(json.loads((src / clutter.FILE).read_text(encoding='utf8'))), 'test')
    check('instances with no name AND no hash are still said loudly', '!! 4 instances of models with no name and no hash are NOT placed' in s2, s2)
finally:
    shutil.rmtree(tmp, ignore_errors=True)
print('%d ok, %d bad' % (ok, bad))
sys.exit(1 if bad else 0)
