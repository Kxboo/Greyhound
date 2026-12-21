"""(2026-12-16, mp_hub: Cold War disconnected mid-export, dropped to its main menu, and the steps after it read that map's data) mapexport.
game_on_this_map: True when Cold War holds the export's map; False (CWBO3_NO_GAME set, said loudly) when it holds another map or none; True
when it cannot be checked (each step says itself that the game is missing). Made-up ids, no game."""
import os, sys, types
from pathlib import Path
HERE = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(HERE), str(HERE.parent / 'cold-war-mapkit')]
from cwbo3 import mapexport as ME  # noqa: E402
bad = 0


def check(ok, what):
    global bad
    print(('ok   ' if ok else 'BAD  ') + what)
    bad += 0 if ok else 1


fake = types.ModuleType('mapkit_core.pipeline')
answer = {}


def peek_hash():
    if isinstance(answer['v'], Exception):
        raise answer['v']
    return None, answer['v']


fake.peek_hash = peek_hash
fake.label_for = lambda h: 'Main menu' if h == '3632844f1e239ff3' else None
import mapkit_core  # noqa: E402
sys.modules['mapkit_core.pipeline'] = fake
mapkit_core.pipeline = fake
ME.world._mapkit = lambda: (None, None)
ME._game_pid = lambda: 1234
cache = Path('cache/cw_30e15d1b144dda3f')
for v, want, what in (('30e15d1b144dda3f', True, 'the export\'s own map: True'),
                      ('3632844f1e239ff3', False, 'the main menu (another map): False'),
                      (RuntimeError('no map is loaded yet'), False, 'no map loaded: False'),
                      (RuntimeError('BlackOpsColdWar.exe could not be read'), True, 'the check cannot be made: True (said)')):
    os.environ.pop('CWBO3_NO_GAME', None)
    answer['v'] = v
    said = []
    got = ME.game_on_this_map(cache, said.append, 'the splines part')
    loud = any('COLD WAR IS NOT ON THIS MAP' in x for x in said)
    check(got is want and (os.environ.get('CWBO3_NO_GAME') == '1') == (not want) and loud == (not want), '%s (%s)' % (what, ' | '.join(x.strip()[:90] for x in said) or 'nothing said'))
os.environ.pop('CWBO3_NO_GAME', None)
answer['v'] = '3632844f1e239ff3'
ME.game_on_this_map(cache, lambda s: None, 'first')
answer['v'] = RuntimeError('the game must not be asked again')
said = []
check(ME.game_on_this_map(cache, said.append, 'again') is False and not said, 'once refused, later checks refuse without asking the game again')
os.environ.pop('CWBO3_NO_GAME', None)
ME._game_pid = lambda: None
check(ME.game_on_this_map(cache, said.append, 'x') is True and not os.environ.get('CWBO3_NO_GAME'), 'Cold War not running: True (each step says the game is missing)')
src = (HERE / 'cwbo3' / 'mapexport.py').read_text(encoding='utf8')
check(src.count('game_on_this_map(cache, say,') >= 4, 'checked before each game-reading part, the package, the volume decals and the animated props')
print('%d bad' % bad)
sys.exit(1 if bad else 0)
