"""2026-12-09, Nuketown (t9_nt6_dirt_rocky_03_orange_blend, 129 volume decals "look like a block in radiant"): Radiant draws a misc_volume_decal as the
vol_decal_cube model with the vd/ variant of its material (MTL_TYPE_VOL_DECAL "1"). The cw_decal_reveal types sent every variant to Cold War's
mesh shader, which painted the cube's faces. Their Radiant copies (bo3_techsets/techsetdefs_stable_toolsgfx) send the vd/ variant to Treyarch's
own volume-decal path (the stock twin's defines); the game's copy is untouched. The package puts the Radiant copy into _toolsgfx only.
Run: python tests/check_vol_decal_radiant_20261209.py"""
import re
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from cwbo3 import package  # noqa: E402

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
TWIN = {'cw_decal_reveal': 'BASE_TEXTURES', 'cw_decal_reveal_plus': 'BASE_SPEC', 'cw_decal_reveal_detail': 'BASE_TEXTURES', 'cw_decal_reveal_detail_plus': 'BASE_SPEC'}
for t, base in TWIN.items():
    game = (T / 'techsetdefs_stable' / 'decal' / (t + '.techsetdef')).read_text(encoding='utf8')
    tools_f = T / 'techsetdefs_stable_toolsgfx' / 'decal' / (t + '.techsetdef')
    tools = tools_f.read_text(encoding='utf8') if tools_f.is_file() else ''
    # (2026-12-10) the game copy got the same branch: the game drew every volume decal as a box too (check_vol_decal_game_copy_20261210)
    check('%s: the game copy has the volume-decal branch too (since 12-10)' % t, 'MTL_TYPE_VOL_DECAL' in game)
    for tech in ('unlit', 'gbuffer'):
        m = re.search(r'Technique\( "%s" \)[^{]*\{(.*?)\n\}' % tech, tools, re.S)
        body = m.group(1) if m else ''
        vol, _, rest = body.partition('#else')
        check('%s %s: vd/ variant -> stock volume-decal shader, mesh variant -> Cold War shader' % (t, tech),
              '#if MTL_TYPE_VOL_DECAL == "1"' in vol and 'source' not in vol and 'USE_REVEAL_MAP' in vol and 'cw_decal_reveal' in rest
              and (tech == 'unlit' or base in vol), body)
    strip = lambda s: re.sub(r'(?m)^//.*\n', '', re.sub(r'(?s)Technique\(.*', '', s))
    check('%s: the Radiant copy has the same fields as the game copy' % t, strip(game) == strip(tools))
    check('%s: LF line endings like the game copy' % t, '\r' not in tools_f.read_bytes().decode('utf8') if tools_f.is_file() else False)

tmp = Path(tempfile.mkdtemp())
try:
    bo3 = tmp / 'bo3'
    gdt = '\t"m" ( "material.gdf" )\n\t{\n\t\t"materialType" "cw_decal_reveal_plus"\n\t}\n'
    package.place_techsets(bo3, [gdt])
    raw = bo3 / 'share' / 'raw'
    g = (raw / 'techsetdefs_stable' / 'decal' / 'cw_decal_reveal_plus.techsetdef').read_bytes()
    r = (raw / 'techsetdefs_stable_toolsgfx' / 'decal' / 'cw_decal_reveal_plus.techsetdef').read_bytes()
    check('package: the game gets the game copy', g == (T / 'techsetdefs_stable' / 'decal' / 'cw_decal_reveal_plus.techsetdef').read_bytes())
    check('package: Radiant gets the Radiant copy', r == (T / 'techsetdefs_stable_toolsgfx' / 'decal' / 'cw_decal_reveal_plus.techsetdef').read_bytes())
    check('package: the Cold War shaders still shipped for both', all((raw / d / 'cw_decal_reveal_shared.hlsl').is_file() for d in ('shaders_stable', 'shaders_stable_toolsgfx')))
    f = T / 'techsetdefs_stable' / 'geometry_custom' / 'cw_lit_extra_vc.techsetdef'
    check('a type without a Radiant copy: both get the same file', f.is_file() and package.tools_copy(T, f) == f)
finally:
    shutil.rmtree(tmp, ignore_errors=True)
print('%d ok, %d bad' % (ok, bad))
sys.exit(1 if bad else 0)
