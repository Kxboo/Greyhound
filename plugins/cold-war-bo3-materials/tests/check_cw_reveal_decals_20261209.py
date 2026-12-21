"""2026-12-09: Cold War reveal decals use the plug-in's cw_decal_reveal types (Cold War's soft reveal threshold) instead of BO3's stock reveal
decals, which cut the same reveal far harder (the user on Gas Station: the lot's tan dirt layer ended in a hard rocky line).
Run: python tests/check_cw_reveal_decals_20261209.py"""
import re
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from cwbo3 import package, revealbake  # noqa: E402

ok = bad = 0


def check(name, cond, detail=''):
    global ok, bad
    if cond:
        ok += 1
        print('ok  ', name)
    else:
        bad += 1
        print('BAD ', name, detail)


T = ROOT / 'bo3_techsets'
for t in ('cw_decal_reveal', 'cw_decal_reveal_plus', 'cw_decal_reveal_detail', 'cw_decal_reveal_detail_plus'):
    f = T / 'techsetdefs_stable' / 'decal' / (t + '.techsetdef')
    check('%s definition shipped' % t, f.is_file() and '\r' not in f.read_text(encoding='utf8') and 'cw_decal_reveal.hlsl' in f.read_text(encoding='utf8'))
sh = (T / 'shaders_stable' / 'cw_decal_reveal_shared.hlsl').read_text(encoding='utf8')
check('shader runs Cold War\'s threshold', 'inverse-alphaRevealSoftEdge*exp(log(v)*ramp)' in sh and 'inverse+alphaRevealSoftEdge*exp(log(max(inverse,1e-8))*ramp)' in sh)
check('shader entry files', (T / 'shaders_stable' / 'cw_decal_reveal.hlsl').is_file() and (T / 'shaders_stable' / 'cw_decal_reveal_unlit.hlsl').is_file())
types = package.custom_types()
check('package knows the four types', all(t in types for t in revealbake.CW_REVEAL_TYPES.values()), sorted(types))

tmp = Path(tempfile.mkdtemp())
try:
    g = tmp / 'mp_test'
    g.mkdir()
    gdt = ('{\r\n\t"t9_tkd_dirt_rocky_01_blend" ( "material.gdf" )\r\n\t{\r\n\t\t"materialCategory" "Decal"\r\n\t\t"materialType" "lit_decal_reveal"\r\n'
           '\t\t"alphaRevealMap" "i_t7_dirt_rocky_01_r"\r\n\t\t"alphaRevealSoftEdge" "0.35"\r\n\t}\r\n'
           '\t"white_one" ( "material.gdf" )\r\n\t{\r\n\t\t"materialType" "lit_decal_reveal"\r\n\t\t"alphaRevealMap" "$white_reveal"\r\n\t}\r\n'
           '\t"t9_tkd_dirt_rocky_01_blend_mp_test" ( "material.gdf" )\r\n\t{\r\n\t\t"materialType" "lit_detail_decal_reveal_plus"\r\n\t\t"alphaRevealMap" "x_r"\r\n\t}\r\n}\r\n')
    (g / 'a.gdt').write_bytes(gdt.encode('utf8'))
    lines = []
    r = revealbake.cw_reveal_types(g, tmp, say=lines.append)
    out = (g / 'a.gdt').read_bytes().decode('utf8')
    check('two swapped, the white reveal left for the plain twin', r == {'lit_decal_reveal': 1, 'lit_detail_decal_reveal_plus': 1}, r)
    check('types written', '"materialType" "cw_decal_reveal"' in out and '"materialType" "cw_decal_reveal_detail_plus"' in out and out.count('"lit_decal_reveal"') == 1)
    check('Cold War roughness from the database (by name, and by name without the map suffix)', out.count('"cg00_x" "0.57735"') == 2, re.findall(r'"cg00_x" "[^"]*"', out))
    check('CRLF kept everywhere', out.count('\n') == out.count('\r\n'))
    check('said', any('cw_decal_reveal types' in x for x in lines), lines)
finally:
    shutil.rmtree(tmp, ignore_errors=True)
print('%d ok, %d bad' % (ok, bad))
sys.exit(1 if bad else 0)
