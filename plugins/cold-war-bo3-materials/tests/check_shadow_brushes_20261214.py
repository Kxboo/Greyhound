"""(2026-12-14, the user: "for shadow caster and no draw are you using the correct tools material and techset for them?")
1. Cold War materials named like Black Ops 3's own tool / code materials (nodraw, nodraw_decal, shadowcaster, caulk ...) are written under cw_
   names (convert.bo3_material_name + rules/bo3_stock_material_names.json): no second definition of a BO3 tool material, no installer clash.
2. TEST switch: Cold War's shadow-only boxes become BO3 brushes with BO3's own `shadowcaster` material (shadow_brushes.py), moved with their
   placement (rotation + scale): a box gives an exact 6-plane brush whose corners are the box's, a flat card a thin slab; the prefab is placed
   by the map prefab; the report counts them. Built on a tiny package made here (no install, no game)."""
import json, math, re, struct, sys, tempfile
from pathlib import Path
import numpy as np
HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
from cwbo3 import convert as C, material_conflicts as MC, shadow_brushes as SB
bad = 0
def check(ok, what):
    global bad
    print(('ok   ' if ok else 'BAD  ') + what)
    bad += 0 if ok else 1

# 1. names
names = {n: C.bo3_material_name(n) for n in ('mc/nodraw', 'mc/nodraw_decal', 'wc/shadowcaster', 'mc/caulk_shadow_primary', 'mc/rope', 'mc/t9_brick_red')}
check(names == {'mc/nodraw': 'cw_nodraw', 'mc/nodraw_decal': 'cw_nodraw_decal', 'wc/shadowcaster': 'cw_shadowcaster', 'mc/caulk_shadow_primary':
                'cw_caulk_shadow_primary', 'mc/rope': 'cw_rope_mtl', 'mc/t9_brick_red': 't9_brick_red'}, 'BO3 tool names become cw_ names: %s' % names)
rules = json.loads((HERE / 'rules' / 'bo3_stock_material_names.json').read_text(encoding='utf8'))['names']
check(len(rules) > 300 and {'nodraw', 'nodraw_decal', 'shadowcaster', 'caulk', 'origin'} <= set(rules), 'the rules list BO3\'s %d tool / code names' % len(rules))

# 2. shadow brushes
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

def box_tris(lo, hi, m):
    x0, y0, z0 = lo; x1, y1, z1 = hi
    q = [[(x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0)], [(x0, y0, z1), (x0, y1, z1), (x1, y1, z1), (x1, y0, z1)],
         [(x0, y0, z0), (x0, y0, z1), (x1, y0, z1), (x1, y0, z0)], [(x0, y1, z0), (x1, y1, z0), (x1, y1, z1), (x0, y1, z1)],
         [(x0, y0, z0), (x0, y1, z0), (x0, y1, z1), (x0, y0, z1)], [(x1, y0, z0), (x1, y0, z1), (x1, y1, z1), (x1, y1, z0)]]
    out = []
    for a, b, c, d in q:          # every face its own corners (hard edges, as exported)
        out += [(m, [a, b, c]), (m, [a, c, d])]
    return out

def sides(text):
    out = []
    for m in re.finditer(r'\( ([^)]+) \) \( ([^)]+) \) \( ([^)]+) \) shadowcaster', text):
        p1, p2, p3 = (np.array([float(x) for x in g.split()]) for g in m.groups())
        n = np.cross(p3 - p1, p2 - p1); n /= np.linalg.norm(n)
        out.append((n, float(n @ p1)))
    return out

with tempfile.TemporaryDirectory() as td:
    final = Path(td) / 'mp_t_bo3_package'; name = 'mp_t'; bo3 = final / 'bo3'
    rep = final / 'report' / 'models'; rep.mkdir(parents=True)
    (rep / 'material_report.json').write_text(json.dumps(dict(materials=2, report=[
        dict(name='wc/shadowcaster', bo3='cw_shadowcaster', techset='9242f411519a3a6'), dict(name='mc/t9_brick_red', bo3='t9_brick_red', techset='abc')])), encoding='utf8')
    md = bo3 / 'model_export' / 'cold_war' / name / 'models'
    lo, hi = (-10, -20, 0), (10, 20, 30)
    (md / 'shadow_box').mkdir(parents=True)
    MC.write_bin(md / 'shadow_box' / 'LOD0.xmodel_bin', tiny_bin(['cw_shadowcaster', 't9_brick_red'], box_tris(lo, hi, 0) + [(1, [(50, 0, 0), (51, 0, 0), (50, 1, 0)])]))
    (md / 'shadow_card').mkdir(parents=True)
    MC.write_bin(md / 'shadow_card' / 'LOD0.xmodel_bin', tiny_bin(['cw_shadowcaster'], [(0, [(0, 0, 0), (40, 0, 0), (40, 0, 20)]), (0, [(0, 0, 0), (40, 0, 20), (0, 0, 20)])]))
    sd = bo3 / 'source_data' / 'cold_war' / name; sd.mkdir(parents=True)
    g = ['{']
    for mdl in ('shadow_box', 'shadow_card'):
        g += ['\t"%s" ( "xmodel.gdf" )' % mdl, '\t{', '\t\t"filename" "cold_war\\\\%s\\\\models\\\\%s\\\\LOD0.xmodel_bin"' % (name, mdl), '\t}']
    (sd / ('%s_models.gdt' % name)).write_text('\r\n'.join(g + ['}']) + '\r\n', encoding='utf8', newline='')
    mp = bo3 / 'map_source' / '_prefabs' / 'cold_war' / name; mp.mkdir(parents=True)
    ents = ['iwmap 4', '"000_Global" flags  active', '// entity 0', '{', '"classname" "worldspawn"', '}',
            '// entity 1', '{', 'guid "{A}"', '"classname" "misc_model"', '"model" "shadow_box"', '"origin" "100 0 0"', '"angles" "0 90 0"', '"modelscale" "2"', '}',
            '// entity 2', '{', 'guid "{B}"', '"classname" "misc_model"', '"model" "shadow_card"', '"origin" "0 0 0"', '}']
    master = mp / ('%s_cold_war.map' % name)
    master.write_text('\n'.join(ents) + '\n', encoding='utf8')
    said = []
    led = SB.apply(final, name, say=said.append)
    pf = mp / 'shadow' / ('%s_cw_shadow_brushes.map' % name)
    check(led and led['brushes'] == 2 and led['exact'] == 1 and led['slab'] == 1 and led['placements'] == 2, 'two brushes: the box exact, the card a slab (%s)' %
          ({k: led.get(k) for k in ('brushes', 'exact', 'hull', 'slab', 'placements')} if led else None))
    text = pf.read_text(encoding='utf8') if pf.is_file() else ''
    bl = text.split('// brush ')[1:]
    box = sides(bl[0]) if bl else []
    # the box's corners on the map: yaw 90 (x -> y, y -> -x), scale 2, at (100, 0, 0)
    R = np.array([[0, -1, 0], [1, 0, 0], [0, 0, 1]], float)
    corners = [R @ (2 * np.array([x, y, z], float)) + np.array([100, 0, 0]) for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])]
    inside = all(all(n @ c - d < 0.01 for n, d in box) for c in corners)
    on3 = all(sum(abs(n @ c - d) < 0.01 for n, d in box) == 3 for c in corners)
    check(len(box) == 6 and inside and on3, 'the box brush: 6 planes, every corner of the turned, scaled box on exactly 3 of them')
    card = sides(bl[1]) if len(bl) > 1 else []
    check(len(card) >= 6 and any(abs(abs(n[1]) - 1) < 1e-6 and abs(abs(d) - SB.HALF_THICK) < 1e-3 for n, d in card), 'the card: a slab %.1f thick around it' % (2 * SB.HALF_THICK))
    check('"model" "_prefabs/cold_war/mp_t/shadow/mp_t_cw_shadow_brushes.map"' in master.read_text(encoding='utf8') and
          'layer "000_Global/mp_t shadow casters (TEST)"' in text, 'the prefab is placed by the map prefab, in its own layer')
    check((final / 'report' / 'shadow_brushes.json').is_file() and not any('!!' in s for s in said), 'report written, nothing said as lost')
src = (HERE / 'cwbo3' / 'patch.py').read_text(encoding='utf8') + (HERE / 'cwbo3' / 'mapexport.py').read_text(encoding='utf8')
check("'shadow_brushes'," in src and 'shadow_brushes.wanted()' in src, 'patch step shadow_brushes + export switch CWBO3_SHADOW_BRUSHES')
print('%d bad' % bad)
sys.exit(1 if bad else 0)
