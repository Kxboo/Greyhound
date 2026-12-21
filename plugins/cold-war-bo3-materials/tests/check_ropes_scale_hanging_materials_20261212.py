r"""(2026-12-12, mp_rush: 17 of 80 ropes "no rope record in the zone agrees", 14 naming their own material) three rope rules:
* a rope with no length key: its record's length is the SPAN x length_scale (16 ropes, 1.05 .. 1.2); the written length is the span (BO3 scales it)
* a rope tied at ONE point (its record's end is its start, rope 112, length 390): it hangs straight down by its length
* a rope's own material key: written as its BO3 rope material when one was made, else left off (the default rope material)
Synthetic 488-byte records in the layout ropes.py documents.
    <Greyhound>\tools\runtime\python.exe -I tests\check_ropes_scale_hanging_materials_20261212.py
"""
import struct
import sys
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN))
from cwbo3 import ropes          # noqa: E402

ok = bad = 0


def check(what, cond, detail=''):
    global ok, bad
    print(('ok   ' if cond else 'BAD  ') + what + ('' if cond else '   ' + str(detail)[:300]))
    ok, bad = ok + bool(cond), bad + (not cond)


def record(start, end, length):
    r = bytearray(ropes.REC)
    struct.pack_into('<3f', r, 0, *end)          # start - 12 = the end point: the record is laid out from 12 bytes before the start
    struct.pack_into('<3f', r, 12, *start)
    struct.pack_into('<f', r, 52, length)        # start + 40
    return bytes(r)


zone = b'\0' * 64 + record((100, 0, 300), (300, 0, 300), 200 * 1.1) + record((0, 500, 400), (0, 500, 400), 390) \
    + record((900, 0, 100), (1000, 0, 100), 100) + record((50, 50, 50), (150, 50, 50), 100 * 1.07)
ents = [dict(index=1, Position=dict(X=100, Y=0, Z=300), Properties=dict(length_scale='1.1', target='pf1_auto1')),
        dict(index=2, Position=dict(X=0, Y=500, Z=400), Properties=dict(length='390', material='techrope_powerlines_dark', target='pf2_auto1')),
        dict(index=3, Position=dict(X=900, Y=0, Z=100), Properties=dict(target='a')),
        dict(index=4, Position=dict(X=50, Y=50, Z=50), Properties=dict(length_scale='1.2', target='b'))]
out, lost = ropes.decode(zone, ents)


def block(text, i):
    return next(x for x in text.split('// entity') if '"target" "cw_rope_end_%d"' % i in x)
by = {r['index']: r for r in out}
check('no length key + length_scale: span x scale matches', 1 in by and abs(by[1]['length'] - 220) < 0.01 and by[1]['end'] == [300, 0, 300], by.get(1))
check('a plain straight rope still matches (scale 1)', 3 in by and abs(by[3]['length'] - 100) < 0.01, by.get(3))
check('tied at one point: hangs straight down by its length', 2 in by and by[2].get('hanging') and by[2]['end'] == [0, 500, 10.0], by.get(2))
check('a record whose length is NOT span x scale is still refused, and said', 4 not in by and len(lost) == 1 and 'rope 4' in lost[0], lost)
t = ropes.prefab_text(out, 'mp_x', 'cw_rope', {'techrope_powerlines_dark': 'cw_rope_techrope_powerlines_dark'})
r1 = block(t, 1)
check('no length key: the span is written, BO3 multiplies by length_scale', '"length" "200.0000"' in r1 and '"length_scale" "1.1"' in r1, r1)
check('the default rope material for a rope without its own', '"material" "cw_rope"' in r1, r1)
r2 = block(t, 2)
check('its own material, as its BO3 rope material', '"material" "cw_rope_techrope_powerlines_dark"' in r2 and '"length" "390"' in r2, r2)
t2 = ropes.prefab_text(out, 'mp_x', 'cw_rope', {})
r2b = block(t2, 2)
check('its own material not made: the default, never an undefined name', '"material" "cw_rope"' in r2b and 'techrope' not in r2b, r2b)

print('\n%d ok, %d bad' % (ok, bad))
sys.exit(1 if bad else 0)
