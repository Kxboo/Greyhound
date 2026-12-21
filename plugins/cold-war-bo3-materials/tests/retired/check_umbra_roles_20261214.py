"""(2026-12-14, the user: "rethinking how world pieces are baked ... by occluders") umbra_roles: thin parts whose gaps are smaller than Umbra's
smallest hole are false walls (Umbra closes the gaps and hides what is seen through them). On a tiny package made here:
  - a slatted fence (boards 4 units wide, 4-unit gaps) is found and its material moved to an alpha-test twin copy (<material>_ut, lit_detail ->
    lit_detail_alphatest), in the model file and in <map>_umbra_roles.gdt; the same fence CURVING is found too (measured in short lengths);
  - a solid panel, and a fence with gaps wider than the hole, are left alone;
  - a fence whose picture has see-through alpha (an alpha test would cut it) and one of a type with no twin are listed, not changed."""
import json, math, struct, sys, tempfile
from pathlib import Path
import numpy as np
from PIL import Image
HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
from cwbo3 import umbra_roles as U, material_conflicts as MC, glow_glass as GG
bad = 0
def check(ok, what):
    global bad
    print(('ok   ' if ok else 'BAD  ') + what)
    bad += 0 if ok else 1

def tiny_bin(mats, tris):
    verts = [p for _m, pts in tris for p in pts]
    out = bytearray(b'\x0d\x95' + struct.pack('<H', len(verts)))
    for i, p in enumerate(verts):
        out += b'\x03\x8f' + struct.pack('<H', i) + b'\x83\x93\x00\x00' + struct.pack('<3f', *p)
    out += b'\x92\xbe\x00\x00' + struct.pack('<I', len(tris))
    for t, (m, _pts) in enumerate(tris):
        out += b'\x2f\x56' + bytes([0, m])
        for k in range(3):
            out += b'\x03\x8f' + struct.pack('<H', 3 * t + k) + b'\xec\x89' + struct.pack('<3h', 0, 0, 32767)
            out += b'\xd8\x6d\x00\x00' + bytes([255, 255, 255, 255]) + b'\xd4\x1a\x01\x00' + struct.pack('<2f', 0, 0)
    out += b'\x00' * (-(len(out) + 6) % 4)
    out += b'\x00\x00\xb2\xa1' + struct.pack('<H', len(mats))
    for i, n in enumerate(mats):
        out += b'\x00\xa7' + struct.pack('<H', i) + MC._padded(n) + bytes(range(192))
    return bytes(out)

def boards(m, length=240.0, height=48.0, w=4.0, gap=4.0, curve=0.0):
    """vertical boards along x (or along an arc of radius curve), one quad (2 triangles) each, facing y"""
    out, x = [], 0.0
    while x + w <= length:
        def at(s):
            if not curve:
                return (s, 0.0)
            a = s / curve
            return (curve * math.sin(a), curve * (1 - math.cos(a)))
        (x0, y0), (x1, y1) = at(x), at(x + w)
        a, b, c, d = (x0, y0, 0), (x1, y1, 0), (x1, y1, height), (x0, y0, height)
        out += [(m, [a, b, c]), (m, [a, c, d])]
        x += w + gap
    return out

with tempfile.TemporaryDirectory() as td:
    final = Path(td) / 'mp_t_bo3_package'; name = 'mp_t'; bo3 = final / 'bo3'
    md = bo3 / 'model_export' / 'cold_war' / name / 'models'
    tex = bo3 / 'texture_assets' / 'cold_war' / name
    tex.mkdir(parents=True)
    Image.new('RGB', (8, 8), (90, 60, 30)).save(tex / 'wood_c.png')
    Image.new('RGBA', (8, 8), (90, 60, 30, 0)).save(tex / 'cut_c.png')
    models = {
        'fence': (['fence_wood'], boards(0)),
        'fence_curved': (['fence_wood'], boards(0, length=480, curve=300.0)),
        'panel': (['fence_wood'], boards(0, w=50.0, gap=0.0)),
        'fence_wide_gaps': (['fence_wood'], boards(0, w=3.0, gap=20.0)),
        'fence_cut': (['fence_cut'], boards(0)),
        'fence_blend': (['fence_blend'], boards(0)),
    }
    g = ['{']
    for mdl, (mats, tris) in models.items():
        (md / mdl).mkdir(parents=True)
        MC.write_bin(md / mdl / 'LOD0.xmodel_bin', tiny_bin(mats, tris))
        g += ['\t"%s" ( "xmodel.gdf" )' % mdl, '\t{', '\t\t"filename" "cold_war\\\\%s\\\\models\\\\%s\\\\LOD0.xmodel_bin"' % (name, mdl), '\t}']
    for mat, typ, pic in (('fence_wood', 'lit_detail', 'i_wood_c'), ('fence_cut', 'lit_detail', 'i_cut_c'), ('fence_blend', 'lit_micro_tile_blend_plus', 'i_wood_c')):
        g += ['\t"%s" ( "material.gdf" )' % mat, '\t{', '\t\t"materialType" "%s"' % typ, '\t\t"colorMap" "%s"' % pic, '\t}']
    for img, f in (('i_wood_c', 'wood_c.png'), ('i_cut_c', 'cut_c.png')):
        g += ['\t"%s" ( "image.gdf" )' % img, '\t{', '\t\t"baseImage" "texture_assets\\\\cold_war\\\\%s\\\\%s"' % (name, f), '\t}']
    sd = bo3 / 'source_data' / 'cold_war' / name; sd.mkdir(parents=True)
    (sd / ('%s_models.gdt' % name)).write_text('\r\n'.join(g + ['}']) + '\r\n', encoding='utf8', newline='')
    said = []
    rep = U.apply(final, name, say=said.append)
    names = lambda mdl: GG.material_triangles(md / mdl / 'LOD0.xmodel_bin')[1]
    fw = {r['model'] for r in rep['false_walls']}
    check(fw == {'fence', 'fence_curved'}, 'false walls found: %s (%s)' % (sorted(fw), [(r['model'], round(r['coverage'], 2), round(r['closed_at_hole'], 2)) for r in rep['false_walls']]))
    check(names('fence') == ['fence_wood_ut'] and names('fence_curved') == ['fence_wood_ut'], 'their boards use the twin copy fence_wood_ut')
    check(names('panel') == ['fence_wood'] and names('fence_wide_gaps') == ['fence_wood'], 'the solid panel and the wide-gap fence keep their material')
    gt = (sd / ('%s_umbra_roles.gdt' % name)).read_text(encoding='utf8') if (sd / ('%s_umbra_roles.gdt' % name)).is_file() else ''
    check('"fence_wood_ut" ( "material.gdf" )' in gt and '"materialType" "lit_detail_alphatest"' in gt and '"colorMap" "i_wood_c"' in gt,
          'the twin copy: lit_detail_alphatest, the same picture')
    check([r['model'] for r in rep['picture_cut']] == ['fence_cut'] and names('fence_cut') == ['fence_cut'], 'a picture with see-through alpha: listed, not changed')
    check([r['model'] for r in rep['no_twin']] == ['fence_blend'] and names('fence_blend') == ['fence_blend'], 'a type without a twin: listed, not changed')
    check((final / 'report' / 'umbra_roles.json').is_file() and any('!!' in s for s in said), 'report written; what is left is said loudly')
src = (HERE / 'cwbo3' / 'patch.py').read_text(encoding='utf8') + (HERE / 'cwbo3' / 'mapexport.py').read_text(encoding='utf8')
check("'umbra_roles'," in src and 'umbra_roles.wanted()' in src, 'patch step umbra_roles + export switch CWBO3_UMBRA_ROLES')
print('%d bad' % bad)
sys.exit(1 if bad else 0)
