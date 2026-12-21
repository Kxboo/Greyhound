"""(2026-12-13, the user: "if the rule works the rule works ... as long as we properly expand on it") glass lit from inside its fixture, decided
PER PLACEMENT (glow_glass.apply / apply_split), on a tiny package made here (no install, no Cold War):
  - a material whose placements ALL have a light inside glows itself, as before (its GDT entry turned emissive);
  - a material lit in only SOME placements gets a glowing COPY, a model copy naming it, and only the lit placements repointed; the material
    itself stays backlit, so the unlit lamp does not glow (before: a majority vote lit all of them, mp_drive 5 of 16 ceiling lights);
  - a package an EARLIER run lit everywhere (report/glow_glass_report.json) is decided again: the material goes back to backlit, the copy glows."""
import json, re, struct, sys, tempfile
from pathlib import Path
import numpy as np
HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
from cwbo3 import glow_glass as GG, material_conflicts as MC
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
    out += b'\x00' * (-(len(out) + 6) % 4)          # material records 4-aligned, as export2bin writes them
    out += b'\x00\x00\xb2\xa1' + struct.pack('<H', len(mats))
    for i, n in enumerate(mats):
        out += b'\x00\xa7' + struct.pack('<H', i) + MC._padded(n) + bytes(range(192))
    return bytes(out)

class Light:          # what glow_glass reads of a Cold War light: position, frame, colour, falloff, shape
    def __init__(self, p):
        self.pos, self.frame, self.rgb = np.array(p, float), np.eye(3), np.array([50.0, 40.0, 30.0])
    def att(self, P):
        return np.ones(len(P))
    def inbox(self, P):
        return np.ones(len(P))

LAMP = [(0, [(-5, -5, 0), (5, -5, 0), (-5, 5, 0)]), (1, [(-5, -5, 2), (5, -5, 2), (-5, 5, 2)])]          # glass at z 0, housing at z 2
PLACES = {'lamp_a': [(0, 0, 0), (100, 0, 0), (200, 0, 0)], 'lamp_b': [(0, 100, 0), (100, 100, 0)]}
LIGHTS = [(0, 0, 1), (100, 0, 1), (0, 100, 1), (100, 100, 1)]          # lamp_a: 2 of 3 lit; lamp_b: both lit

def make(root, name, glass_a_type='lit_backlit_plus', lod1=False):
    bo3 = root / 'bo3'
    for mdl, glass in (('lamp_a', 'glass_a'), ('lamp_b', 'glass_b')):
        d = bo3 / 'model_export' / 'cold_war' / name / 'models' / mdl
        d.mkdir(parents=True)
        MC.write_bin(d / 'LOD0.XMODEL_BIN', tiny_bin([glass, 'housing'], LAMP))
        if lod1:          # (2026-12-16) a far level that dropped the glass, as Cold War's lamps do
            MC.write_bin(d / 'LOD1.XMODEL_BIN', tiny_bin(['housing'], LAMP[1:]))
    sd = bo3 / 'source_data' / 'cold_war' / name
    sd.mkdir(parents=True)
    g = ['{']
    for mdl in ('lamp_a', 'lamp_b'):
        g += ['\t"%s" ( "xmodel.gdf" )' % mdl, '\t{', '\t\t"filename" "cold_war\\\\%s\\\\models\\\\%s\\\\LOD0.XMODEL_BIN"' % (name, mdl)]
        g += (['\t\t"mediumLod" "cold_war\\\\%s\\\\models\\\\%s\\\\LOD1.XMODEL_BIN"' % (name, mdl)] if lod1 else []) + ['\t}']
    for m, t in (('glass_a', glass_a_type), ('glass_b', 'lit_backlit_plus'), ('housing', 'lit_plus')):
        g += ['\t"%s" ( "material.gdf" )' % m, '\t{', '\t\t"materialType" "%s"' % t, '\t\t"backlightScatterColor" "1 1 1 1"', '\t}']
    (sd / ('%s_models.gdt' % name)).write_text('\r\n'.join(g + ['}']) + '\r\n', encoding='utf8', newline='')
    ms = bo3 / 'map_source' / 'cold_war' / name
    ms.mkdir(parents=True)
    ents, n = ['// entity 0', '{', '"classname" "worldspawn"', '}'], 1
    for mdl, spots in PLACES.items():
        for o in spots:
            ents += ['// entity %d' % n, '{', '"classname" "misc_model"', '"model" "%s"' % mdl, '"origin" "%g %g %g"' % o, '"angles" "0 0 0"', '}']
            n += 1
    (ms / ('%s_models.map' % name)).write_text('\n'.join(['iwmap 4'] + ents) + '\n', encoding='utf8')
    cache = root / 'cache'
    (cache / 'source').mkdir(parents=True)
    (cache / 'source' / 'lights_capture.json').write_text('{}', encoding='utf8')
    return bo3, sd / ('%s_models.gdt' % name), ms / ('%s_models.map' % name), cache

def entry_type(gdt, m):
    t = gdt.read_text(encoding='utf8')
    return re.search(r'"%s" \( "material\.gdf" \)\s*\{.*?"materialType" "([^"]*)"' % re.escape(m), t, re.S).group(1)

GG.cw_lights = lambda capture: ([Light(p) for p in LIGHTS], 0)
said = []
with tempfile.TemporaryDirectory() as td:
    root = Path(td); name = 'mp_test'
    bo3, gdt, mp, cache = make(root, name)
    rep, _ = GG.apply(root, name, cache, root / 'work', say=said.append)
    check(entry_type(gdt, 'glass_b') == 'lit_emissive_plus', 'all placements lit: the material itself glows (as before)')
    check(entry_type(gdt, 'glass_a') == 'lit_backlit_plus', 'lit in 2 of 3: the material itself stays backlit')
    sg = bo3 / 'source_data' / 'cold_war' / name / (GG.SPLIT_GDT % name)
    st = sg.read_text(encoding='utf8') if sg.is_file() else ''
    cm = re.findall(r'"(glass_a_cv\w+)" \( "material\.gdf" \)', st)
    cx = re.findall(r'"(lamp_a_cv\w+)" \( "xmodel\.gdf" \)', st)
    check(len(cm) == 1 and len(cx) == 1 and '"materialType" "lit_emissive_plus"' in st, 'a glowing copy %s + model copy %s' % (cm, cx))
    models = re.findall(r'"model" "([^"]+)"\n"origin" "([^"]+)"', mp.read_text(encoding='utf8'))
    a_spots = {o: m for m, o in models if m.startswith('lamp_a')}
    check(cx and a_spots == {'0 0 0': cx[0], '100 0 0': cx[0], '200 0 0': 'lamp_a'}, 'only the two lit lamps point at the copy: %s' % a_spots)
    check(all(m == 'lamp_b' for m, _o in models if m.startswith('lamp_b')), 'the fully lit lamp keeps its own model')
    if cx:
        f = next((bo3 / 'model_export').rglob('*%s*/LOD0.XMODEL_BIN' % cx[0]), None)
        _t, names, _P = GG.material_triangles(f) if f else (None, [], None)
        check(cm and names[:1] == [cm[0]], 'the model copy names the glowing copy: %s' % names)
    rp = json.loads((root / 'report' / 'glow_glass_report.json').read_text(encoding='utf8'))
    check([x['material'] for x in rp['materials']] == ['glass_b'] and [x['material'] for x in rp.get('split', [])] == ['glass_a']
          and rp['split'][0]['repointed'] == 2 and rp['split'][0]['not_found'] == 0, 'report: glass_b whole, glass_a split (2 repointed)')
with tempfile.TemporaryDirectory() as td:          # an older package: an earlier run lit glass_a everywhere
    root = Path(td); name = 'mp_old'
    bo3, gdt, mp, cache = make(root, name, glass_a_type='lit_emissive_plus')
    (root / 'report').mkdir()
    (root / 'report' / 'glow_glass_report.json').write_text(json.dumps(dict(materials=[dict(material='glass_a', was='lit_backlit_plus', now='lit_emissive_plus')])), encoding='utf8')
    GG.apply(root, name, cache, root / 'work', say=said.append, backup=root / 'backup')
    check(entry_type(gdt, 'glass_a') == 'lit_backlit_plus', 'run again on an older package: the material goes back to backlit')
    models = re.findall(r'"model" "([^"]+)"\n"origin" "([^"]+)"', mp.read_text(encoding='utf8'))
    check(sum(1 for m, o in models if m.startswith('lamp_a_cv')) == 2 and ('lamp_a', '200 0 0') in models, 'and only its two lit placements glow')
    check((root / 'backup' / 'bo3' / 'source_data' / 'cold_war' / name / ('%s_models.gdt' % name)).is_file(), 'the GDT was backed up first')
with tempfile.TemporaryDirectory() as td:          # (2026-12-16, Amsterdam's wall lamps) the lit lamp's far level has no glass
    root = Path(td); name = 'mp_lod'
    bo3, gdt, mp, cache = make(root, name, lod1=True)
    said.clear()
    GG.apply(root, name, cache, root / 'work', say=said.append)
    st = (bo3 / 'source_data' / 'cold_war' / name / (GG.SPLIT_GDT % name)).read_text(encoding='utf8')
    cx = re.findall(r'"(lamp_a_cv\w+)" \( "xmodel\.gdf" \)', st)
    models = re.findall(r'"model" "([^"]+)"\n"origin" "([^"]+)"', mp.read_text(encoding='utf8'))
    check(len(cx) == 1 and sum(1 for m, o in models if m == cx[0]) == 2, 'a far level without the glass: the model is still copied, its 2 lit lamps glow (%s)' % cx)
    lv1 = next((bo3 / 'model_export').rglob('*%s*/LOD1.XMODEL_BIN' % cx[0]), None) if cx else None
    check(lv1 is not None and GG.material_triangles(lv1)[1] == ['housing'], 'that level is copied as it is (housing only)')
    check(not any('NOT copied' in x for x in said), 'nothing is said as NOT copied')
print('%d bad' % bad)
sys.exit(1 if bad else 0)
