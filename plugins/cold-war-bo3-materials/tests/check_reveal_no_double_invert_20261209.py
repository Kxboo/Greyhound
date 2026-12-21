"""2026-12-09 (the user on Gas Station: "Road sign words not showing again", xmodel_d1b5579324734ea / mtl_p9_tkd_roadsign_atlas_01):
the planner already bakes Cold War's invertRevealMap into the reveal picture (reveal slot params invert=True -> images.py 255 - r), so
revealbake.cw_reveal_types must write cwInvertReveal (cg01_y) = 0; it wrote invertRevealMap (1) and the cw_decal_reveal shader inverted a
second time (the sign panel solid, the letters holes). Run: python tests/check_reveal_no_double_invert_20261209.py"""
import json
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cwbo3 import convert, planner, revealbake  # noqa: E402

ok = bad = 0


def check(name, cond, detail=''):
    global ok, bad
    if cond:
        ok += 1
        print('ok  ', name)
    else:
        bad += 1
        print('BAD ', name, str(detail)[-1500:])


row = convert.db_row('mc/mtl_p9_tkd_roadsign_atlas_01')[0]
check('Cold War inverts this reveal', row and row[2].get('invertRevealMap') == [1.0], row)
st = {k: dict(value=v, origin='db') for k, v in row[2].items()}
m = convert.finish_material('mc/mtl_p9_tkd_roadsign_atlas_01', row[0], dict(colorMap='$white_diffuse', revealMap='i_t9_micro_noise_bubbles_01_r',
                                                                               normalMap='$identitynormalmap'), st)
m['surface_class'] = row[1]
q = convert.plan(m)
rv = next((s for s in (q.get('slots') or {}).values() if s.get('cw_semantic') == 'revealMap'), None)
check('the planner bakes the inversion into the reveal picture', rv is not None and (rv.get('params') or {}).get('invert') is True, q.get('slots'))
tmp = Path(tempfile.mkdtemp(prefix='reveal_inv_'))
try:
    pkg, g = tmp / 'mp_t_bo3_package', tmp / 'gdt' / 'mp_t'
    (pkg / 'report' / 'models').mkdir(parents=True)
    (pkg / 'report' / 'models' / 'material_report.json').write_text(json.dumps(dict(report=[dict(name='mc/mtl_p9_tkd_roadsign_atlas_01', bo3='mtl_p9_tkd_roadsign_atlas_01')])), encoding='utf8')
    g.mkdir(parents=True)
    (g / 'mp_t_models.gdt').write_bytes(('{\r\n\t"mtl_p9_tkd_roadsign_atlas_01" ( "material.gdf" )\r\n\t{\r\n\t\t"materialType" "lit_detail_decal_reveal_plus"\r\n'
                                        '\t\t"alphaRevealMap" "i_t9_micro_noise_bubbles_01_r_reveal8cd8e5"\r\n\t}\r\n}\r\n').encode('utf8'))
    revealbake.cw_reveal_types(g, pkg, say=lambda s: None)
    t = (g / 'mp_t_models.gdt').read_bytes().decode('utf8')
    check('switched to the cw_decal_reveal type', '"materialType" "cw_decal_reveal_detail_plus"' in t, t)
    check('cwInvertReveal 0: the picture is inverted already', '"cg01_y" "0"' in t and '"cg01_y" "1"' not in t, t)
    check('line endings kept', '\r\n' in t and '\n\n' not in t.replace('\r\n', ''), repr(t[:200]))
finally:
    shutil.rmtree(tmp, ignore_errors=True)
print('%d ok, %d bad' % (ok, bad))
sys.exit(1 if bad else 0)
