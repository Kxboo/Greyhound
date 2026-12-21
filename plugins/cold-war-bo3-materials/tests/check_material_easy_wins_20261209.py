"""(2026-12-09) Two easy wins from the review of Nuketown's 3,099 materials ("authored Cold War pictures left out"):
1. the log line no longer counts what is not lost: the impostor cards' depth "reveal" (techset 4b433ddd3263182), detail colour on the types
   extras.py gives it later, skirt masks skirts.py uses; it says how many it left out of the count and why;
2. an alpha-tested material with an authored reveal map is planned as opaque_reveal_alphatest (stock lit_alphatest_reveal: rust / graffiti
   decals), not opaque_alphatest (which dropped the reveal); the impostor cards' depth picture stays out.
And: every switch the export card lists in Advanced options is one the export really reads."""
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.append(str(Path(__file__).resolve().parent))          # the tests folder (python -I leaves it out)
from _card_text import card_text  # noqa: E402  (2026-12-21) the Map Kit's own export card
from cwbo3.siblings import plugin_dir  # noqa: E402
os.environ.pop('CWBO3_EXTRAS', None)
os.environ.pop('CWBO3_SKIRTS', None)
from cwbo3 import convert, planner  # noqa: E402

ok = bad = 0


def check(name, cond, detail=''):
    global ok, bad
    if cond:
        ok += 1
        print('ok  ', name)
    else:
        bad += 1
        print('BAD ', name, detail)


rows = [dict(name='proxy', techset='4b433ddd3263182', type='lit_nocull_advanced', flags=['v2 authored textures without a BO3 slot: revealMap']),
        dict(name='rust', techset='4a8b75910a5f179', type='lit_alphatest_nocull', flags=['LOST: revealMap']),
        dict(name='lot', techset='x', type='lit_detail', flags=['LOST: detailColorMap (unk_semantic_0x3832C5B0)']),
        dict(name='decal', techset='y', type='lit_detail_decal', flags=['LOST: detailColorMap (unk_semantic_0x3832C5B0)']),
        dict(name='skirt', techset='z', type='lit', flags=['v2 authored textures without a BO3 slot: skirtBreakUpMask'])]
line = ' '.join(convert.loud_lines(rows, {}))
check('proxy depth pictures are not counted as lost', 'revealMap 1' in line and 'impostor-card depth' in line, line)
check('detail colour the detail-colour step adds is not counted, a decal\'s is', 'detailColorMap (unk_semantic_0x3832C5B0) 1' in line
      and '1 detail colours the detail-colour step adds' in line, line)
check('skirt masks are not counted', 'skirtBreakUpMask' not in line.split('(not counted')[0] and 'skirt masks' in line, line)
os.environ['CWBO3_EXTRAS'] = 'off'
line_off = ' '.join(convert.loud_lines(rows, {}))
check('with detail colour switched off it IS counted', 'detailColorMap (unk_semantic_0x3832C5B0) 2' in line_off, line_off)
os.environ.pop('CWBO3_EXTRAS', None)

planner.UNCOVERED['test_alpha'] = dict(family='alphatest', cls='alphatest')
fam = lambda images, ts='test_alpha': convert.family_for(dict(techset=ts, images=images, settings={}))[0]
check('alpha-test + authored reveal -> opaque_reveal_alphatest', fam({'colorMap': 'a', 'revealMap': 'r'}) == 'opaque_reveal_alphatest')
check('alpha-test without a reveal -> opaque_alphatest', fam({'colorMap': 'a'}) == 'opaque_alphatest')
check('a placeholder reveal is not authored', fam({'colorMap': 'a', 'revealMap': '$black'}) == 'opaque_alphatest')
planner.UNCOVERED['4b433ddd3263182'] = dict(family='alphatest', cls='alphatest')
check('the impostor cards\' depth picture is never a reveal', fam({'colorMap': 'a', 'revealMap': 'r'}, '4b433ddd3263182') == 'opaque_alphatest')

t = card_text()
if t:
    listed = re.findall(r'\["[^"]+", "((?:CWBO3|CW)_[A-Z0-9_]+)", "', t)
    # (2026-12-10) the Map Kit plug-in reads some switches too (CWBO3_LIGHT_GROUP_SCAN: mapkit_core\lighting.py)
    src = '\n'.join(p.read_text(encoding='utf8', errors='replace') for p in list((ROOT / 'cwbo3').rglob('*.py')) + (list(Path(plugin_dir('cold-war-mapkit')).rglob('*.py')) if plugin_dir('cold-war-mapkit') else []))
    missing = [s for s in listed if "'%s'" % s not in src]
    check('every switch the card lists is read by the export (%d listed)' % len(listed), listed and not missing, missing)
    check('the card: terrain lift is ON by default (12-11), Off as the choice', '["Terrain", "CWBO3_TERRAIN_LIFT", "Terrain lift", [["", "On (default)"], ["off", "Off"]]' in t)
    ts = (ROOT / 'cwbo3' / 'terrain.py').read_text(encoding='utf8')
    check('the export: an empty switch means the baked lift', "_os.environ.get('CWBO3_TERRAIN_LIFT') or 'baked'" in ts and "extra = ['--lift', 'off']" in ts)
print('%d ok, %d bad' % (ok, bad))
sys.exit(1 if bad else 0)
