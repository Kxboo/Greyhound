"""(2026-12-10, mp_moscow) attached models are checked by their MESH centre: a bus seat modelled at its place in the bus (140 units from its own
origin) is right where the game draws it and must not be reported as outside its bounds; a really misplaced one still is."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from cwbo3 import attachments as A          # noqa: E402

ok = bad = 0


def check(what, cond, info=''):
    global ok, bad
    if cond:
        ok += 1; print('ok  ', what)
    else:
        bad += 1; print('BAD ', what, info)


I = [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]
# the wet bus front seat, as mp_moscow has it: bone at x -40 z 13.9, the seat mesh 135..157 / 11.7..45.8 / 28.2..62.8 in its own space
row = dict(child='seat', child_hash='1', bone=2435, bind=[[-40.0, 0.0, 13.9], I], offset=[0.0, 0.0, 0.0], angles=[0.0, 0.0, 0.0], why='',
           child_bounds=[[135.1, 11.7, 28.2], [156.7, 45.8, 62.8]])
names = ['bus', 'seat']


def run(seat_bounds, with_mesh=True):
    r = dict(row)
    if not with_mesh:
        r.pop('child_bounds')
    rows = {'static': [[0, 1000.0, 2000.0, 100.0, 0, 0, 0, 1, 1.0], [1, 1000.0, 2000.0, 100.0, 0, 0, 0, 1, 1.0]]}
    bounds = {'static': [[800, 1950, 100, 1200, 2050, 220], seat_bounds]}
    led = A.apply('.', names, rows, tables={'bus': dict(entry=1, rows=[r])}, bounds=bounds)
    return led, rows


game = [1000 + 135.1 - 40, 2000 + 11.7, 100 + 13.9 + 28.2, 1000 + 156.7 - 40, 2000 + 45.8, 100 + 13.9 + 62.8]          # where the game draws it
led, rows = run(game)
check('the seat is moved to bone * offset (its origin)', [round(v, 2) for v in rows['static'][1][1:4]] == [960.0, 2000.0, 113.9], rows['static'][1][1:4])
check('a seat whose mesh is where the game draws it is NOT reported', not led['outside_bounds'], led['outside_bounds'])
check('it is counted as checked by its mesh centre', led.get('checked_mesh_centre') == 1)
far = [v + (300 if k < 2 or 3 <= k < 5 else 0) for k, v in enumerate(game)]
led, _ = run(far)
check('a seat whose mesh is 300 units from the game\'s box IS reported', len(led['outside_bounds']) == 1 and led['outside_bounds'][0].get('what') == 'mesh centre')
led, _ = run(game, with_mesh=False)
check('without model bounds the old origin rule still runs (no crash)', isinstance(led['outside_bounds'], list))
lines = A.summary(dict(led, available=True, checked_mesh_centre=3))
check('the summary says how many were checked by mesh centre', any('mesh centre inside' in ln for ln in lines))
print('%d ok, %d bad' % (ok, bad))
sys.exit(1 if bad else 0)
