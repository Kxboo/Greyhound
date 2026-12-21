"""(2026-12-13, Raid pool + jacuzzi in game: jagged stepped reflections; Miami 12-04 the same) BO3 water takes screen-space reflections off by
default (convert.water_ssr); CWBO3_WATER_SSR=1 keeps Cold War's; non-water and the ocean types are untouched; the card has the switch."""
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
os.environ.pop('CWBO3_WATER_SSR', None)
q = dict(bo3_techset='lit_transparent_water_flow', constants={'useScreenspaceReflection': '1', 'useLoopedScreenspaceReflection': '1', 'zFeather': '1'}, notes=[])
r = convert.water_ssr(q)
check(r['constants']['useScreenspaceReflection'] == '0' and r['constants']['useLoopedScreenspaceReflection'] == '0', 'flowing water: SSR + looped SSR off by default')
check(r['constants']['zFeather'] == '1', 'other constants kept')
check(any('screen-space reflections off' in n for n in r['notes']), 'said in the notes')
check(q['constants']['useScreenspaceReflection'] == '1', 'the input is not changed in place')
r = convert.water_ssr(dict(bo3_techset='lit_water_sim_flow_normal_color', constants={}))
check(r['constants'].get('useScreenspaceReflection') == '0', 'water sim without the keys: written off')
for t in ('water_shore_nonflat', 'lit_plus', 'glass', 'lit_transparent'):
    r = convert.water_ssr(dict(bo3_techset=t, constants={'useScreenspaceReflection': '1'}))
    check(r['constants']['useScreenspaceReflection'] == '1', '%s untouched' % t)
os.environ['CWBO3_WATER_SSR'] = '1'
r = convert.water_ssr(dict(q))
check(r['constants']['useScreenspaceReflection'] == '1', 'CWBO3_WATER_SSR=1 keeps them')
os.environ.pop('CWBO3_WATER_SSR')
src = Path(convert.__file__).read_text(encoding='utf8')
check('water_ssr(water_stock(' in src, 'plan() runs it (last, with water_refraction)')
app = card_text()
check(bool(app) and '"CWBO3_WATER_SSR", "Water screen-space reflections", [["", "Off (default)"], ["1", "On"]]' in app, 'card switch: Off (default) / On')
print('%d bad' % bad)
sys.exit(1 if bad else 0)
