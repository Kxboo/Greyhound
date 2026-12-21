"""(2026-12-12) micro materials: the blend of baseColor and colorMap comes from the decoded techset (rules/cw_micro_blends.json).
zm_sat p9_ang_rock_cliff_west_07 (techset 89bf6ec164c44c6) was baked as a multiply and came out 3.5x too dark; Cold War's shader uses a soft light
weighted by the normal's flatness. Checks: the table, the planner parameters (multiply materials keep their old picture names), the maths."""
import copy
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from cwbo3 import convert, images  # noqa: E402

ok = bad = 0


def check(cond, what):
    global ok, bad
    if cond:
        ok += 1
    else:
        bad += 1
        print('BAD', what)


B = convert.BASE_COLOR


def mat(techset, normal=True):
    im = {B: 'i_base_c', 'colorMap': 'i_micro_c', 'detailMap': 'i_micro_n'}
    if normal:
        im['normalMap'] = 'i_base_n'
    st = {'detailScale': {'value': [2.0, 2.0]}, 'baseTexScale': {'value': [1.0, 1.0]}, 'blendStrength': {'value': [1.0]},
          'baseNormalHeight': {'value': [1.0]}, 'detailScaleHeight': {'value': [0.5]}}
    return dict(name='m', techset=techset, images=im, settings=st)


def plan(techset, normal=True):
    q = dict(status='approx', flags=[], notes=[], slots={'colorMap': dict(cw_semantic='colorMap', cw_image='i_micro_c', recipe='color')})
    return convert.micro_material(q, mat(techset, normal))


# 1. the table
check((convert.micro_blend('89bf6ec164c44c6') or {}).get('squared') == 'micro', '89bf is soft light, micro squared')
check((convert.micro_blend('0d1330417660242e') or {}).get('weight') == 'flatness', 'd133 found with a leading zero, flatness weight')
check((convert.micro_blend('F269D9BA2265575') or {}).get('weight') == 'constant', 'f269 found in capitals, constant weight')
check((convert.micro_blend('6dc84c77c6ac7484') or {}).get('blend') == 'multiply', 'the Nuketown techset stays multiply')
check(convert.micro_blend('123456789abcdef') is None, 'an unknown techset is not decoded')

# 2. planner parameters
q = plan('89bf6ec164c44c6')
p = q['slots']['colorMap']['params']
check(p.get('blend_mode') == 'soft_light' and p.get('squared') == 'micro' and p.get('weight') == 'flatness', '89bf params: %s' % p)
check(p.get('normal_image') == 'i_base_n' and p.get('detail_image') == 'i_micro_n' and p.get('detail_scale_height') == 0.5, '89bf normal inputs')
check(any("soft light" in n for n in q['notes']), 'the note says soft light')
old = dict(micro_image='i_micro_c', micro_scale=[2.0, 2.0], base_scale=[1.0, 1.0], rotation=0.0, blend=1.0)
qm = plan('6dc84c77c6ac7484')
check(qm['slots']['colorMap']['params'] == old, 'a multiply techset keeps the old parameters: %s' % qm['slots']['colorMap']['params'])
check(convert.image_name('i_base_c', 'micro_color', qm['slots']['colorMap']['params']) == convert.image_name('i_base_c', 'micro_color', old),
      'so its picture name is unchanged')
check(not any('not decoded' in f for f in qm['flags']), 'a decoded multiply techset is not flagged')
qu = plan('123456789abcdef')
check(qu['slots']['colorMap']['params'] == old and any('not decoded' in f and 'multiply assumed' in f for f in qu['flags']),
      'an unknown techset keeps the multiply and is flagged')
qn = plan('d1330417660242e', normal=False)
check(qn['slots']['colorMap']['params'].get('weight') == 'constant' and any('no normal map' in f for f in qn['flags']),
      'flatness without a normal map falls back to blendStrength, flagged')
check(convert.image_name('i_base_c', 'micro_color', p) != convert.image_name('i_base_c', 'micro_color', old), 'a soft-light bake gets a new picture name')

# 3. the maths (linear light)
lin, srgb = images.to_linear, images.to_srgb


def solid(rgb, n=8):
    a = np.zeros((n, n, 4), np.uint8)
    a[..., :3] = rgb
    a[..., 3] = 255
    return a


bc, mc = np.array([150, 130, 110]), np.array([200, 120, 80])
bl, ml = lin(bc / 255.0), lin(mc / 255.0)
pp = dict(micro_image='x', micro_scale=[2.0, 2.0], base_scale=[1.0, 1.0], rotation=0.0, blend=1.0)
o = images.micro_color(solid(bc), solid(mc), pp)
check(np.abs(o[..., :3].astype(float) - np.rint(srgb(bl * ml) * 255)).max() <= 1, 'multiply unchanged')
for sq, want in (('micro', (1 - 2 * bl) * ml * ml + 2 * bl * ml), ('base', (1 - 2 * ml) * bl * bl + 2 * ml * bl)):
    o = images.micro_color(solid(bc), solid(mc), dict(pp, blend_mode='soft_light', squared=sq, weight='constant'))
    check(np.abs(o[..., :3].astype(float) - np.rint(srgb(want) * 255)).max() <= 1, 'soft light, %s squared, constant weight' % sq)
flat_n, steep_n = solid([128, 128, 255]), solid([255, 128, 128])
pf = dict(pp, blend_mode='soft_light', squared='micro', weight='flatness', base_normal_height=1.0, detail_scale_height=0.5)
s_micro = (1 - 2 * bl) * ml * ml + 2 * bl * ml
o = images.micro_color(solid(bc), solid(mc), pf, (flat_n, flat_n))
check(np.abs(o[..., :3].astype(float) - np.rint(srgb(s_micro) * 255)).max() <= 1, 'a flat normal takes the whole soft light')
x = 255 / 255.0 * 1.99219 - 1 + (128 / 255.0 * 1.99219 - 1) * 0.5
yv = (128 / 255.0 * 1.99219 - 1) * 1.5
xy2 = x * x + yv * yv
w = 1 - np.sqrt(xy2 / (xy2 + (1 - 0.6 * xy2) ** 2))
o = images.micro_color(solid(bc), solid(mc), pf, (steep_n, flat_n))
check(np.abs(o[..., :3].astype(float) - np.rint(srgb(bl + (s_micro - bl) * w) * 255)).max() <= 1, 'a steep normal weights it by its flatness (w %.3f)' % w)
o2 = images.micro_color(solid(bc), solid(mc), pf, None)
check(np.abs(o2[..., :3].astype(float) - np.rint(srgb(s_micro) * 255)).max() <= 1, 'no normals given: weight = blendStrength')
print('%d ok, %d bad' % (ok, bad))
sys.exit(1 if bad else 0)
