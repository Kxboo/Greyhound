r"""(2026-12-10) The export's terrain lift = the user's Nuketown: BAKED, written as depth at the drawn point, no parallax.

The user: "update lift for the export, I don't want parallax, how it is in my Nuketown right now is perfect". Proven 12-10 ~1 am: the shader the
installer writes compiles to the same code as the installed Nuketown one (3,186 / 3,188 instructions, cwLiftPage bound, depth written; Radiant
flat), and terrain_lift.make's bake of Nuketown matches the installed picture over the play area (median 0.03 units, 95 % under 0.22).
Here, without a graphics card: the square, and what install_bo3.py --lift baked writes (picture, material, surface copies, techset, shader).
    <Greyhound>\tools\runtime\python.exe -I tests\check_terrain_lift_baked_20261210.py
"""
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np
from PIL import Image

PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN))
sys.path.append(str(Path(__file__).resolve().parent))          # the tests folder (python -I leaves it out)
from _card_text import card_text  # noqa: E402  (2026-12-21) the Map Kit's own export card
from cwbo3 import terrain_lift as TL, tin_builder          # noqa: E402

ok = bad = 0


def check(what, cond, detail=''):
    global ok, bad
    print(('ok   ' if cond else 'BAD  ') + what + ('' if cond else '   ' + str(detail)[:300]))
    ok, bad = ok + bool(cond), bad + (not cond)


o, st, n = TL.square([-3232, -1753, 3200, 2338])          # Nuketown's play area
check('the square holds the play area + 2,048 units, 4,096 texels of 2 / 3 / 4 units', n == 4096 and st == 3.0 and o[0] <= -3232 - 2048 and o[0] + st * n >= 3200 + 2048, (o, st, n))
check('a small play area gets the finest texels', TL.square([-1000, -1000, 1000, 1000])[1] == 2.0)
check('the bake program ships with the plug-in', TL.HARNESS_EXE.is_file())

tmp = Path(tempfile.mkdtemp(prefix='cw_lift_'))
try:
    res = tmp / 'res'
    res.mkdir()
    for f, size in (('t_cw_colour_0.png', 8), ('t_cw_control_0.png', 4), ('t_cw_distortion.png', 4)):
        Image.fromarray(np.zeros((size, size, 4), np.uint8), 'RGBA').save(res / f)
    (res / 'resources.json').write_text(json.dumps({'atlases': [{'kind': 'colour', 'index': 0, 'file': 't_cw_colour_0.png', 'colour_space': 'srgb'}],
                                                    'controls': [{'slot': 0, 'file': 't_cw_control_0.png'}], 'distortion': {'file': 't_cw_distortion.png'}}), encoding='utf8')
    (res / 'cw_terrain_data.hlsli').write_text('// data\n', encoding='utf8')
    page = tmp / 'lift.png'
    Image.fromarray(np.full((16, 16, 4), 200, np.uint8), 'RGBA').save(page)
    bo3 = tmp / 'set'
    (bo3 / 'share' / 'raw' / 'shaders_stable').mkdir(parents=True)
    inst = PLUGIN / 'cwbo3' / 'terrain_shader' / 'install_bo3.py'
    code = 'import sys, runpy; sys.path[:0] = [%r]; sys.argv = sys.argv[1:]; runpy.run_path(sys.argv[0], run_name="__main__")' % str(inst.parent)
    r = subprocess.run([sys.executable, '-c', code, str(inst), str(res), '--map', 'mp_t_terrain', '--bo3', str(bo3), '--replace', '--lift', 'baked',
                        '--lift-page', str(page), '--lift-square', '-6160', '-5852', '12288'], capture_output=True, text=True)
    check('the installer runs in baked mode', r.returncode == 0, (r.stdout + r.stderr)[-400:])
    sh = (bo3 / 'share' / 'raw' / 'shaders_stable' / 'cw_terrain_mp_t_terrain.hlsl').read_text(encoding='utf8')
    check('the shader: lift 1, baked, the square as written', '#define CW_TERRAIN_LIFT 1' in sh and '#define CW_LIFT_BAKED 1' in sh
          and 'float4(-6160.0, -5852.0, ' in sh and 'CwBakedLift(world, 0.0)' in sh, [l for l in sh.splitlines() if 'kCwLiftPage =' in l])
    ts = (bo3 / 'share' / 'raw' / 'techsetdefs_stable' / 'geometry_custom' / 'cw_terrain_mp_t_terrain.techsetdef').read_text(encoding='utf8')
    check('the techset binds the picture', 'Texture( "cwLiftPage" )' in ts and '<causticMap>' in ts)
    gdt_dir = bo3 / 'source_data' / 'superterrain'
    g = (gdt_dir / 'cw_terrain_mp_t_terrain.gdt').read_text(encoding='utf8')
    check('the picture and the material\'s causticMap are in the GDT', '"cw_terrain_mp_t_terrain_liftpage" ( "image.gdf" )' in g and '"causticMap" "cw_terrain_mp_t_terrain_liftpage"' in g)
    check('the picture is copied with the terrain\'s pictures', (bo3 / 'texture_assets' / 'superterrain' / 'cw_terrain' / 'mp_t_terrain' / 'mp_t_terrain_cw_liftpage.png').is_file())
    surf = tin_builder.write_surface_materials(bo3 / 'source_data', 'mp_t_terrain_terrain', ['dirt', 'rock'])
    sg = surf.read_text(encoding='utf8')
    check('every surface copy names the picture too (the step missed by hand on Nuketown, 12-09)', sg.count('"causticMap" "cw_terrain_mp_t_terrain_liftpage"') == 2, sg[:300])
    r2 = subprocess.run([sys.executable, '-c', code, str(inst), str(res), '--map', 'mp_u_terrain', '--bo3', str(bo3), '--replace', '--lift', 'baked'], capture_output=True, text=True)
    sh2 = (bo3 / 'share' / 'raw' / 'shaders_stable' / 'cw_terrain_mp_u_terrain.hlsl').read_text(encoding='utf8')
    check('baked without a picture (a grid away from the play area, or the bake failed): the flat ground', r2.returncode == 0 and '#define CW_TERRAIN_LIFT 0' in sh2
          and '#define CW_LIFT_BAKED 0' in sh2 and 'causticMap' not in (gdt_dir / 'cw_terrain_mp_u_terrain.gdt').read_text(encoding='utf8'))
finally:
    shutil.rmtree(tmp, ignore_errors=True)
a = card_text()
if a:
    # (2026-12-11) On is the default now: the empty value, which the export reads as the baked lift (terrain.py)
    check('the card\'s Terrain lift "On" is the default (the baked lift)', '[["", "On (default)"], ["off", "Off"]]' in a)
print('%d ok, %d bad' % (ok, bad))
sys.exit(1 if bad else 0)
