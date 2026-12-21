"""2026-12-09 (the user: Gas Station's oil drums are ORANGE in Cold War, black / white in BO3; Nuketown's mailbox blue / red): Cold War's
per-placement material overrides (static model record +0x20 -> override set, colorTint1 of the drum = 0.617 0.208 0.031 linear) become a model
copy + material copy per distinct colour, the placement repointed. Runs colour_sets.apply_root on a fake BO3-layout folder (nothing real is
touched). Run: python tests/check_colour_sets_20261209.py"""
import json
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cwbo3 import colour_sets as CS, material_conflicts as MC  # noqa: E402

ok = bad = 0


def check(name, cond, detail=''):
    global ok, bad
    if cond:
        ok += 1
        print('ok  ', name)
    else:
        bad += 1
        print('BAD ', name, str(detail)[-2000:])


def xbin(mats):
    raw = bytearray(b'\xb2\xa1' + bytes(6))
    for i, m in enumerate(mats):
        raw += b'\x00\xa7' + bytes([i, 0]) + MC._padded(m) + MC._padded('lit_micro_tile_blend_advanced') + MC._padded('color:x')
    return bytes(raw + bytes(8))


tmp = Path(tempfile.mkdtemp(prefix='colour_sets_'))
try:
    root, name = tmp / 'bo3', 'mp_test'
    sd = root / 'source_data' / 'cold_war' / name
    sd.mkdir(parents=True)
    md = root / 'model_export' / 'cold_war' / name / 'models' / 'drum'
    md.mkdir(parents=True)
    for i in range(2):
        MC.write_bin(md / ('LOD%d.xmodel_bin' % i), xbin(['mtl_drum', 'mtl_drum_inside']))
    gdt = ('{\r\n\t"drum" ( "xmodel.gdf" )\r\n\t{\r\n\t\t"filename" "cold_war\\\\mp_test\\\\models\\\\drum\\\\LOD0.xmodel_bin"\r\n'
           '\t\t"mediumLod" "cold_war\\\\mp_test\\\\models\\\\drum\\\\LOD1.xmodel_bin"\r\n\t\t"type" "rigid"\r\n\t}\r\n'
           '\t"mtl_drum" ( "material.gdf" )\r\n\t{\r\n\t\t"materialType" "lit_micro_tile_blend_advanced"\r\n\t\t"colorTint1" "0.195903 0.196080 0.199534 1"\r\n\t}\r\n'
           '\t"mtl_drum_inside" ( "material.gdf" )\r\n\t{\r\n\t\t"materialType" "no_such_type"\r\n\t}\r\n}\r\n')
    (sd / 'mp_test_models.gdt').write_bytes(gdt.encode('utf8'))
    pf = root / 'map_source' / '_prefabs' / 'cold_war' / name
    pf.mkdir(parents=True)
    ent = lambda n, o: '// entity %d\n{\nguid "{0000-%d}"\n"classname" "misc_model"\n"model" "drum"\n"origin" "%s"\n"static" "1"\n}\n' % (n, n, o)
    (pf / 'mp_test_cold_war.map').write_bytes(('iwmap 4\n// entity 0\n{\n"classname" "worldspawn"\n}\n' + ent(1, '-635.96 1242.9 -65.75') +
                                              ent(2, '-607.96 1234.4 -65.75') + ent(3, '100 100 0') + ent(4, '200 200 0')).encode('utf8'))
    orange = [0.616671, 0.207889, 0.030959, 1.0]
    doc = dict(schema=CS.SCHEMA, sets={'15': [dict(material_id='5713559e', material='mc/mtl_drum', constant='colorTint1', value=orange)],
                                      '32': [dict(material_id='5713559e', material='mc/mtl_drum', constant='colorTint1', value=[0.1992, 0.06088, 0.03417, 1]),
                                             dict(material_id='11111111', material='mc/mtl_drum_inside', constant='colorTint', value=[1, 0, 0, 1])],
                                      '40': [dict(material_id='22222222', material=None, constant='colorTint', value=[1, 1, 1, 1])]},
               placements=[dict(model='drum', origin=[-635.96, 1242.9, -65.75], slot=15), dict(model='drum', origin=[-607.96, 1234.4, -65.75], slot=15),
                           dict(model='drum', origin=[100, 100, 0], slot=32), dict(model='drum', origin=[999, 0, 0], slot=15),
                           dict(model='drum', origin=[200, 200, 0], slot=40)])
    mapping = dict(models={'drum': 'drum'}, materials={'mc/mtl_drum': 'mtl_drum', 'mc/mtl_drum_inside': 'mtl_drum_inside'})
    lines = []
    rep = CS.apply_root(root, name, doc, mapping, say=lines.append, backup=tmp / 'backup')
    out = '\n'.join(lines)
    text = (pf / 'mp_test_cold_war.map').read_text(encoding='utf8')
    g = (sd / 'mp_test_colour_sets.gdt').read_text(encoding='utf8')
    models = sorted(set(l.split('"')[3] for l in text.splitlines() if l.startswith('"model"')))
    check('two orange drums share ONE model copy, the third its own, the fourth (no carried constant) stays', len([m for m in models if m.startswith('drum_cv')]) == 2
          and text.count('"model" "drum"\n') == 1, models)
    check('orange written as BO3 writes tints (sRGB of the linear value)', '"colorTint1" "0.807531 0.493297 0.192978 1"' in g, g)
    check('the material copy keeps the other fields', '"materialType" "lit_micro_tile_blend_advanced"' in g)
    check('a field the material has not got is SAID, not written', any('has no field colorTint' in k for k in rep['not_carried']) and '!! colour sets: not carried' in out, rep)
    check('an unnamed material id is SAID', any('has no name' in k for k in rep['not_carried']), rep['not_carried'])
    check('a placement not in the prefab is SAID', rep['not_in_prefab'] == 1 and 'not in the prefab' in out, rep)
    cp = sorted((root / 'model_export' / 'cold_war' / name / 'colour_sets').rglob('*.xmodel_bin'))
    check('model copies written, both levels', len(cp) == 4, cp)
    m0 = [m for m in models if m.startswith('drum_cv')][0]
    mats = MC.read_bin(root / 'model_export' / 'cold_war' / name / 'colour_sets' / m0 / 'LOD0.xmodel_bin')
    check('the copy names the material copy, not the original', b'mtl_drum_cv' in mats and b'mtl_drum\x00' not in mats.replace(b'mtl_drum_inside', b''))
    check('the GDT has the xmodel copy with the copied files', ('"%s" ( "xmodel.gdf" )' % m0) in g and 'colour_sets\\\\%s\\\\LOD1.xmodel_bin' % m0 in g, g)
    check('the prefab was backed up first', (tmp / 'backup' / 'map_source' / '_prefabs' / 'cold_war' / name / 'mp_test_cold_war.map').is_file())
    check('copy names stay within 63 characters', len(CS.copy_name('x' * 80, 'k')) == 63)
    rep2 = CS.apply_root(root, name, doc, mapping, say=lambda s: None)
    check('a second run finds nothing left to repoint (placements already on copies)', rep2.get('carried', 0) == 0, rep2)
    doc['placements'].append(dict(model='drum', origin=[200, 200, 0], slot=32))
    CS.apply_root(root, name, doc, mapping, say=lambda s: None)
    g3 = (sd / 'mp_test_colour_sets.gdt').read_text(encoding='utf8')
    check('a later run keeps the copies of the earlier one', all(('"%s" ( "xmodel.gdf" )' % m) in g3 for m in models if m.startswith('drum_cv')), g3)
finally:
    shutil.rmtree(tmp, ignore_errors=True)
import zipfile  # noqa: E402
mk = Path(__file__).resolve().parents[2] / 'cold-war-mapkit' / 'offline_toolkit.zip'
if mk.is_file():
    with zipfile.ZipFile(mk) as z:
        check('the Map Kit offline_toolkit.zip ships cw_const_sets.py', 'cw_offline_probe/cw_const_sets.py' in z.namelist())
print('%d ok, %d bad' % (ok, bad))
sys.exit(1 if bad else 0)
