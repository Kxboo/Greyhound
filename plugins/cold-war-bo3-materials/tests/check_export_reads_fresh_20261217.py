"""(2026-12-17, cp_ger_hub: an export took an earlier run's main-menu collision from the map's cache; the user: "the user never asked for it to be
cache") an export never builds anything from what an earlier export kept in the map's cache: parts, collision, decal materials and the floors
under the terrain are read fresh every export."""
import sys
from pathlib import Path
HERE = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(HERE)]
bad = 0


def check(ok, what):
    global bad
    print(('ok   ' if ok else 'BAD  ') + what)
    bad += 0 if ok else 1


src = {f: (HERE / 'cwbo3' / f).read_text(encoding='utf8') for f in ('mapexport.py', 'patch.py', 'voldecals.py', 'terrain_floors.py', 'clutter.py',
                                                              'colour_sets.py', 'skirts.py', 'splines.py', 'terrain_decals.py', 'minimap.py')}
check(not (HERE / 'cwbo3' / 'capture.py').exists(), 'the module that kept and reused earlier exports\' reads is gone')
for f, s in src.items():
    check('bo3_capture' not in s and 'capture.' not in s.replace('lights_capture', '').replace('fx_capture', ''),
          '%s reads nothing an earlier export kept in the cache' % f)
check("taken from the map's cache" not in src['mapexport.py'] + src['patch.py'], 'no collision is taken from the cache')
for f in ('clutter.py', 'colour_sets.py', 'skirts.py', 'splines.py', 'terrain_decals.py', 'minimap.py', 'voldecals.py'):
    check("kept in the map\\'s cache" not in src[f] and "kept in the map's cache" not in src[f] and '_paths_cached' not in src[f] and '_have_capture' not in src[f],
          '%s never takes what an earlier export kept' % f)
check(src['clutter.py'].count('f.unlink(missing_ok=True)') >= 1 and src['colour_sets.py'].count('f.unlink(missing_ok=True)') >= 1,
      'clutter and colour sets are read in this export or not at all')
check("os.environ['CWBO3_TERRAIN_REREAD'] = '1'" in src['mapexport.py'], 'an export reads the terrain from the game (saved reads are for patches)')
check('collision.make_package(zone' in src['mapexport.py'] and 'collision.make_package(zone' in src['patch.py'], 'the collision is read from the game files every time')
check("terrain_floors.apply(final, name, world_npz, say)" in src['mapexport.py'], 'the floors come from this export\'s own collision')
from cwbo3 import terrain_floors  # noqa: E402
said = []
rep = terrain_floors.apply(Path('no_such_package'), 'm', None, said.append)
check(rep.get('not_done') and said and said[0].startswith('!! terrain under floors: NOT checked'), 'no collision read: said, not taken from anywhere else')
print('bad: %d' % bad)
sys.exit(1 if bad else 0)
