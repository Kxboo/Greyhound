"""A patch whose steps read Cold War's own files sets the offline side up first, as the export does (patch.ensure_game_files).

(2026-12-10) a user ran the clutter patch with a newly extracted Greyhound: "the offline toolkit with cw_clutter.py is not set up on this
install" - the export would have set it up by itself, the patch did not. No game, no toolkit: the Map Kit's offline module is stood in for.
usage: python -I tests/check_patch_sets_up_game_files_20261210.py"""
import json
import sys
import tempfile
import types
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cwbo3 import gamepictures, patch, world  # noqa: E402

ok = True


def check(what, cond):
    global ok
    ok &= bool(cond)
    print(('ok   ' if cond else 'FAIL ') + what)


state = dict(ready=False, zone='mp_nuketown6', cw='X:\\cw', why='mp_nuketown6 is not prepared on this PC yet', toolkit='T')
calls = []
fake = types.ModuleType('mapkit_core.offline')
fake.state_for_map = lambda h: dict(state)


def prepare(zone, cw):
    calls.append((zone, cw))
    if fake.works:
        state.update(ready=True, why='')
        probe['now'] = Path('P')
    return 0 if fake.works else 2


fake.prepare_for_export = prepare
pkg = types.ModuleType('mapkit_core')
pkg.offline = fake
sys.modules['mapkit_core'] = pkg
sys.modules['mapkit_core.offline'] = fake
world._mapkit = lambda: (None, None)
probe = dict(now=None)
gamepictures.probe_folder = lambda: probe['now']

with tempfile.TemporaryDirectory() as d:
    cache = Path(d)
    (cache / 'manifest.json').write_text(json.dumps(dict(map_hash='74e4b4665632b5be')), encoding='utf8')
    said = []
    check('steps that need no game files: nothing done', patch.ensure_game_files(cache, ['minimap', 'fx_brightness'], said.append) == '' and not calls)
    fake.works = True
    line = patch.ensure_game_files(cache, ['clutter', 'minimap'], said.append)
    check('clutter with the game files not set up: set up FIRST for this map', calls == [('mp_nuketown6', 'X:\\cw')] and 'set up for mp_nuketown6' in line)
    check('and said in the window', any('NOT READY for this map' in s for s in said) and any('The patch goes on' in s for s in said))
    calls.clear()
    check('already ready: nothing done again', patch.ensure_game_files(cache, ['clutter'], said.append) == '' and not calls)
    state.update(ready=False, why='not prepared'); probe['now'] = None; fake.works = False; said.clear()
    line = patch.ensure_game_files(cache, ['sounds'], said.append)
    check('setup failed: LOUD, and the steps are named', 'NOT ready' in line and any(s.startswith('!! GAME FILES ARE NOT READY') and 'sounds' in s for s in said))
    (cache / 'manifest.json').write_text('{}', encoding='utf8'); said.clear()
    line = patch.ensure_game_files(cache, ['clutter'], said.append)
    check('no map id in the cache: said, nothing guessed', 'no map id' in line and any('map id' in s for s in said))
print('PASS' if ok else 'FAILED')
sys.exit(0 if ok else 1)
