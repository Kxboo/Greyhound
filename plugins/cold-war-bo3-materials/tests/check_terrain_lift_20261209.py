"""2026-12-09: Cold War's ground lift in the terrain shader. Cold War's terrain domain shader adds the layers' push to the ground's z
(z = height map + push x fade); without it the BO3 ground met every world mesh along a straight line (the user on Gas Station). The terrain
shader installer writes it three ways: tess (BO3's hull / domain stages with Cold War's factors, the default), depth (SV_Depth only), off.
This runs the installer into a scratch folder in each mode and checks what it writes. No game, no BO3 folder, no fxc.
Run: python tests/check_terrain_lift_20261209.py"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TS = ROOT / 'cwbo3' / 'terrain_shader'

ok = bad = 0


def check(name, cond, detail=''):
    global ok, bad
    if cond:
        ok += 1
        print('ok  ', name)
    else:
        bad += 1
        print('BAD ', name, detail)


template = (TS / 'cw_terrain_ps.hlsl.in').read_text(encoding='utf8')
check('template: the three placeholders of the lift', all(k in template for k in ('@LIFT@', '@LIFT_FADE@', '@TESS_PIXELS@')))
check('template: Cold War\'s lift formula', '(c.vt2.y - 0.5) * 1280.0' in template and 'position.z += lift' in template)
check('template: Cold War\'s hull shader settings', 'partitioning("fractional_odd")' in template and 'outputtopology("triangle_cw")' in template
      and 'CW_TERRAIN_TESS_MAX 15.0' in template)
check('template: Cold War\'s binormal', 'normalize(float3(0, 1, 0) - normal * normal.y)' in template)
check('template: the lift is held between 0 and the cap (depth and tessellation)',
      '#define CW_TERRAIN_LIFT_CAP @LIFT_CAP@' in template
      and 'clamp(push * (1.0 - t * t * (3.0 - 2.0 * t)), 0.0, CW_TERRAIN_LIFT_CAP)' in template
      and 'clamp(CwTerrain_Push(position.xy - cwTerrainOrigin) * fade, 0.0, CW_TERRAIN_LIFT_CAP)' in template)
check('template: no path of one PC', not re.search(r'[A-Za-z]:\\\\(?!n)', template.replace('research\\terrain', '')), 'an absolute path')
tech = (TS / 'cw_terrain.techsetdef.in').read_text(encoding='utf8')
check('techset template: stage placeholders', '@TESS_STAGES@' in tech and '@GBUFFER_SHADERS@' in tech)

tmp = Path(tempfile.mkdtemp())
try:
    res = tmp / 'res'
    res.mkdir()
    (res / 'cw_terrain_data.hlsli').write_text('#define CW_TERRAIN_CELL 32.0\n', encoding='utf8')
    atlases = [dict(kind=k, index=0, file='t_%s.png' % k) for k in ('colour', 'normal', 'scalar')]
    controls = [dict(slot=i, file='t_control_%d.png' % i) for i in range(2)]
    (res / 'resources.json').write_text(json.dumps(dict(atlases=atlases, controls=controls, distortion=dict(file='t_dist.png'))), encoding='utf8')
    for f in [a['file'] for a in atlases] + [c['file'] for c in controls] + ['t_dist.png']:
        (res / f).write_bytes(b'')
    code = 'import sys, runpy; sys.path[:0] = [%r]; sys.argv = sys.argv[1:]; runpy.run_path(sys.argv[0], run_name="__main__")' % str(TS)

    def install(mode_env, extra=()):
        bo3 = tmp / ('bo3_' + (mode_env or 'default'))
        (bo3 / 'share' / 'raw' / 'shaders_stable').mkdir(parents=True, exist_ok=True)
        env = dict(os.environ)
        env.pop('CWBO3_TERRAIN_LIFT', None)
        env.pop('CWBO3_TERRAIN_LIFT_FADE', None)
        env.pop('CWBO3_TERRAIN_TESS_PIXELS', None)
        env.pop('CWBO3_TERRAIN_LIFT_CAP', None)
        if mode_env:
            env['CWBO3_TERRAIN_LIFT'] = mode_env
        r = subprocess.run([sys.executable, '-c', code, str(TS / 'install_bo3.py'), str(res), '--map', 'mp_test', '--bo3', str(bo3), '--replace', *extra],
                           capture_output=True, text=True, env=env)
        sh = (bo3 / 'share' / 'raw' / 'shaders_stable' / 'cw_terrain_mp_test.hlsl')
        td = (bo3 / 'share' / 'raw' / 'techsetdefs_stable' / 'geometry_custom' / 'cw_terrain_mp_test.techsetdef')
        return r, (sh.read_text(encoding='utf8') if sh.is_file() else ''), (td.read_text(encoding='utf8') if td.is_file() else ''), bo3

    r, sh, td, bo3 = install(None)
    check('default: installs', r.returncode == 0 and sh and td, (r.stderr or r.stdout)[-300:])
    # (2026-12-09 ~3:50 pm) the default is OFF (the user); Advanced options > Terrain lift: On sets CWBO3_TERRAIN_LIFT=depth
    check('default: the lift is OFF, no tessellation stages', '#define CW_TERRAIN_LIFT 0' in sh and 'LocalShader' not in td and 'HullShader' not in td
          and 'vs = "vs_generic"' in td)
    check('Radiant / APE always draw the flat ground', '#if TOOLSGFX\n#undef CW_TERRAIN_LIFT\n#define CW_TERRAIN_LIFT 0' in sh.replace('\r\n', '\n'))
    check('default: nothing left to fill in', not re.findall(r'@[A-Z_]+@', sh + td), re.findall(r'@[A-Z_]+@', sh + td))
    # (2026-12-09 3:15 pm) the lift fades out 300 - 900 units from the eye: moving up / away never adds lift
    check('default: the lift fades out 1024 - 2048 units from the eye', 'float2(1024.0, 2048.0)' in sh)
    check('default: said, with where to turn it on', 'OFF (the default; Advanced options > Terrain lift' in r.stdout, r.stdout[:300])
    r, sh, td, bo3 = install('tess')
    check('tess (test switch): the stages', '#define CW_TERRAIN_LIFT 2' in sh and 'ls = LocalShader() : "ls_cw_terrain" {}' in td
          and 'hs = HullShader() : "hs_cw_terrain" {}' in td and 'ds = DomainShader() : "ds_cw_terrain" {}' in td and 'primitiveType = "patch"' in td)
    check('tess: Radiant keeps the plain vertex shader', '#if TOOLSGFX == "1"\n    vs = VertexShader() : "vs_generic"' in td)
    check('tess: said loudly that it is a test switch, with what is ours',
          'TEST SWITCH, NOT PROVEN IN GAME' in r.stdout and 'TESSELLATION' in r.stdout and 'NOT read from Cold War' in r.stdout, r.stdout[:200])
    check('tess: both tool sets get the same files',
          (bo3 / 'share' / 'raw' / 'shaders_stable_toolsgfx' / 'cw_terrain_mp_test.hlsl').read_text(encoding='utf8') == sh
          and (bo3 / 'share' / 'raw' / 'techsetdefs_stable_toolsgfx' / 'geometry_custom' / 'cw_terrain_mp_test.techsetdef').read_text(encoding='utf8') == td)
    r, sh, td, _ = install('depth')
    check('depth: SV_Depth, no stages, said as seen in game', '#define CW_TERRAIN_LIFT 1' in sh and 'LocalShader' not in td and 'vs = "vs_generic"' in td
          and 'DEPTH' in r.stdout and 'Seen working in game' in r.stdout and 'TEST SWITCH' not in r.stdout)
    r, sh, td, _ = install('off')
    check('off: the flat ground, said', '#define CW_TERRAIN_LIFT 0' in sh and 'LocalShader' not in td and 'OFF' in r.stdout)
    r, sh, td, _ = install('yes')
    check('an unknown value is the default, never tessellation', '#define CW_TERRAIN_LIFT 1' in sh and 'LocalShader' not in td)
    r, sh, td, _ = install('tess', ('--lift-fade', '500', '900', '--tess-pixels', '12'))
    check('the fade distances and the segment length can be set', 'float2(500.0, 900.0)' in sh and '#define CW_TERRAIN_TESS_PIXELS 12.0' in sh)
    # (2026-12-09, about 3 pm) the lift held between 0 (below the drawn ground = holes) and a cap (default 2 units), said
    r, sh, td, _ = install('depth')
    check('lift cap: default none (the lift seen in game at 12:55 pm had none), said', '#define CW_TERRAIN_LIFT_CAP 1000000.0' in sh and 'no cap' in r.stdout, r.stdout[-300:])
    r, sh, td, _ = install('depth', ('--lift-cap', '2'))
    check('lift cap: 2 units on request', '#define CW_TERRAIN_LIFT_CAP 2.0' in sh and 'held between 0 and 2 units' in r.stdout)
    r, sh, td, _ = install('depth', ('--lift-cap', '1.5'))
    check('lift cap: can be set', '#define CW_TERRAIN_LIFT_CAP 1.5' in sh and 'held between 0 and 1.5 units' in r.stdout)
    r, sh, td, _ = install('depth', ('--lift-cap', '0'))
    check('lift cap: 0 = no cap, said', '#define CW_TERRAIN_LIFT_CAP 1000000.0' in sh and 'no cap' in r.stdout)
finally:
    shutil.rmtree(tmp, ignore_errors=True)

# the skirt / road blend types: ground = height map + the lift (Cold War's skirt shader 02a9f43f9023a092), and what goes with it
skirt = (ROOT / 'bo3_techsets' / 'templates' / 'cw_skirt.hlsl').read_text(encoding='utf8')
check('skirt template: the lift switch and its largest value', '#define CW_SKIRT_LIFT @LIFT@' in skirt and '#ifndef CW_TERRAIN_LIFT_MAX' in skirt)
check('skirt template: the push is read behind the largest-lift test, then the weight again',
      'saturate((above - CW_TERRAIN_LIFT_MAX) / ry)' in skirt and 'above -= CwSkirt_Push(world, skirtDx, skirtDy);' in skirt)
check('skirt template: screen derivatives taken outside the branches', skirt.index('ddx_fine(skirtWorld)') < skirt.index('if (up > 0.0)'))
src = (ROOT / 'cwbo3' / 'skirts.py').read_text(encoding='utf8')
check('skirts.py fills the switch from its own test switch', ".replace('@LIFT@', '1' if LIFT else '0')" in src and "'CWBO3_SKIRT_LIFT'" in src)
env = dict(os.environ)
env['CWBO3_TERRAIN_LIFT'] = 'depth'          # the terrain's switch no longer turns the skirts' lift on
for value, want in (('', False), ('off', False), ('0', False), ('1', True), ('on', True)):
    env['CWBO3_SKIRT_LIFT'] = value
    r = subprocess.run([sys.executable, '-c', 'import sys; sys.path.insert(0, %r); from cwbo3 import skirts; print(skirts.LIFT)' % str(ROOT)],
                       capture_output=True, text=True, env=env)
    check('CWBO3_SKIRT_LIFT=%r -> skirt lift %s (expected %s; the terrain\'s own lift set to depth)' % (value, 'ON' if want else 'off', want), r.stdout.strip() == str(want), (r.stdout + r.stderr)[-200:])
br = (TS / 'build_resources.py').read_text(encoding='utf8')
check('the data table names the largest push', "#define CW_TERRAIN_LIFT_MAX {lift_max:.3f}" in br and "struct.unpack_from('<e', layers, i + 64)" in br)
tp = (ROOT / 'cwbo3' / 'terrain.py').read_text(encoding='utf8')
check('tile hiding (layer flag 0x400) is said, not silent', "& 0x400]" in tp and 'TILE HIDING IS NOT TRANSLATED' in tp and 'REDUCED.append' in tp)
# (2026-12-09, about 6 pm, Gas Station) the depth the shader writes is in BO3's WORLD range (63/64): unsqueezed, the ground came distance / 64 nearer
check('the depth lift writes depth in BO3\'s world range (x 63/64)', '#define CW_WORLD_DEPTH_SCALE (63.0 / 64.0)' in template
      and 'output.Depth = saturate(liftedClip.z / liftedClip.w) * CW_WORLD_DEPTH_SCALE;' in template
      and 'output.Depth = saturate(liftedClip.z / liftedClip.w);' not in template)

print('%d ok, %d bad' % (ok, bad))
sys.exit(1 if bad else 0)
