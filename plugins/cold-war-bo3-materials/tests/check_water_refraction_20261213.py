"""(2026-12-13, Raid in game: pool / river showed stairs and ground copied sideways; the user: "make refraction default to 0") BO3 water takes
refraction (cg02_z, Treyarch's default 0) off by default (convert.water_refraction); CWBO3_WATER_REFRACTION=1 keeps Cold War's; other types
untouched; plan() runs it; the card has the switch."""
import os, sys
from pathlib import Path
HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
sys.path.append(str(Path(__file__).resolve().parent))          # the tests folder (python -I leaves it out)
from _card_text import card_text  # noqa: E402  (2026-12-21) the Map Kit's own export card
from cwbo3 import convert
bad = 0
def check(ok, what):
    global bad
    print(('ok   ' if ok else 'BAD  ') + what)
    bad += 0 if ok else 1
os.environ.pop('CWBO3_WATER_REFRACTION', None)
q = dict(bo3_techset='lit_transparent_water_flow', constants={'cg02_z': '32', 'cg02_x': '1.5'}, notes=[])
r = convert.water_refraction(q)
check(r['constants']['cg02_z'] == '0', 'flowing water: refraction 0 by default')
check(r['constants']['cg02_x'] == '1.5', 'other constants kept')
check(any('refraction off (Cold War had 32)' in n for n in r['notes']), 'said in the notes')
check(q['constants']['cg02_z'] == '32', 'the input is not changed in place')
r = convert.water_refraction(dict(bo3_techset='lit_water_sim_flow_normal_color', constants={}))
check(r['constants'].get('cg02_z') == '0', 'water sim without the key: written 0')
r = convert.water_refraction(dict(bo3_techset='lit_transparent_water_flow_nocull', constants={'cg02_z': '0'}, notes=[]))
check(r['constants']['cg02_z'] == '0' and not r['notes'], 'already 0: no note')
for t in ('water_shore_nonflat', 'lit_plus', 'glass', 'lit_transparent', 'cw_decal_flow'):
    r = convert.water_refraction(dict(bo3_techset=t, constants={'cg02_z': '32'}))
    check(r['constants']['cg02_z'] == '32', '%s untouched' % t)
os.environ['CWBO3_WATER_REFRACTION'] = '1'
r = convert.water_refraction(dict(q))
check(r['constants']['cg02_z'] == '32', 'CWBO3_WATER_REFRACTION=1 keeps it')
os.environ.pop('CWBO3_WATER_REFRACTION')
src = Path(convert.__file__).read_text(encoding='utf8')
check('return water_refraction(water_ssr(water_stock(' in src, 'plan() runs it last')
app = card_text()
check(bool(app) and '"CWBO3_WATER_REFRACTION", "Water refraction", [["", "Off (default)"], ["1", "On"]]' in app, 'card switch: Off (default) / On')
print('%d bad' % bad)
sys.exit(1 if bad else 0)
