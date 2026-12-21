r"""(2026-12-12, the user: "fix the volume decals so export does it itself!") a map cache made before volume decals were captured: the export
reads them from the running game itself (voldecals.fetch_from_game) when Cold War has THIS map loaded, saves them in the cache and goes on.
Another map loaded, or no game: not read, and the reason is said. The game reader is a stand-in here.
    <Greyhound>\tools\runtime\python.exe -I tests\check_voldecals_fetch_itself_20261212.py
"""
import json
import sys
import tempfile
import types
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN))
from cwbo3 import voldecals, world          # noqa: E402

ok = bad = 0


def check(what, cond, detail=''):
    global ok, bad
    print(('ok   ' if cond else 'BAD  ') + what + ('' if cond else '   ' + str(detail)[:300]))
    ok, bad = ok + bool(cond), bad + (not cond)


state = dict(hash='13f21b4d6ba78630', running=True, reads=0)
pkg = types.ModuleType('mapkit_core')
pipeline = types.ModuleType('mapkit_core.pipeline')
gh = types.ModuleType('mapkit_core.gh')
mk = types.ModuleType('mapkit_core.voldecals')
common = types.ModuleType('mapkit_core.common')


def peek_hash():
    if not state['running']:
        raise SystemExit('BlackOpsColdWar.exe is not running')
    return 'proc', state['hash']


def read(proc, pools, say=print):
    state['reads'] += 1
    return dict(schema='cw-volume-decals-v1', count=2, records=[{'material': 'a'}, {'material': 'b'}], atlas={})


pipeline.peek_hash = peek_hash
gh.list_pools = lambda work: {'pools': 1}
mk.read = read
common.write_json = lambda path, doc, indent=None: Path(path).write_text(json.dumps(doc), encoding='utf8')
pkg.pipeline, pkg.gh, pkg.voldecals, pkg.common = pipeline, gh, mk, common
sys.modules.update({'mapkit_core': pkg, 'mapkit_core.pipeline': pipeline, 'mapkit_core.gh': gh, 'mapkit_core.voldecals': mk, 'mapkit_core.common': common})
world._mapkit = lambda: (common, gh)

with tempfile.TemporaryDirectory() as td:
    cache = Path(td) / 'cw_13f21b4d6ba78630'
    (cache / 'source').mkdir(parents=True)
    said = []
    got, why = voldecals.fetch_from_game(cache, Path(td) / 'work', said.append)
    f = cache / 'source' / 'volume_decals.json'
    check('this map loaded: read once and saved in the cache', got and state['reads'] == 1 and f.is_file() and json.loads(f.read_text())['count'] == 2, (got, why))
    check('it says how many', '2 volume decals read from the running game' in why, why)
    f.unlink()
    state['hash'] = '2df23cd1db138ca6'
    got, why = voldecals.fetch_from_game(cache, Path(td) / 'work', said.append)
    check('another map loaded: not read, not saved, said which', not got and state['reads'] == 1 and not f.exists() and 'cw_2df23cd1db138ca6' in why, why)
    state.update(hash='13f21b4d6ba78630', running=False)
    got, why = voldecals.fetch_from_game(cache, Path(td) / 'work', said.append)
    check('Cold War not running: not read, said why', not got and 'not running' in why, why)
    # build(): the missing file is fetched, then the step goes on to the decals (no records -> "has none" after a fetch of an empty table)
    state['running'] = True
    mk.read = lambda proc, pools, say=print: dict(schema='cw-volume-decals-v1', count=0, records=[], atlas={})
    out = []
    made, not_yet, rep = voldecals.build(cache, 'mp_x', Path(td) / 'final', Path(td) / 'w2', None, out.append)
    check('build fetches a missing table itself and goes on', any('reading them from the running game' in s for s in out) and f.is_file()
          and not any('NOT MADE' in s for s in out), out)
    f.unlink()
    state['running'] = False
    out = []
    made, not_yet, rep = voldecals.build(cache, 'mp_x', Path(td) / 'final', Path(td) / 'w3', None, out.append)
    check('build cannot fetch: NOT MADE, with the reason and what to do', any('NOT MADE' in s and 'not running' in s and 'export again' in s for s in out), out)

print('\n%d ok, %d bad' % (ok, bad))
sys.exit(1 if bad else 0)
