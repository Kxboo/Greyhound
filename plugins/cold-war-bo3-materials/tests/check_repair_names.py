"""2026-12-05 (Express): cw_bo3.py patch --steps names. Hashed names become real names only where the real name's own hash (computed) equals the
hash in the name; a name with no such candidate, or a wrong one, stays hashed; a name the Black Ops 3 install already defines gets the map's suffix;
the GDT, the prefab, the model file's material block, the picture file and the model folder all change together, in the package and in an
installed copy (its installer record too); --undo puts every file back."""
import json
import shutil
import struct
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cwbo3 import renames as R
from cwbo3 import repair

lz4_block = R.lz4block()


def xmb(mat):
    """a tiny XMODEL_BIN: MODEL, VERSION, NUMMATERIALS 1, MATERIAL, COLOR"""
    def s(t):
        b = t.encode() + b'\0'
        return b + b'\0' * (((len(b) + 3) & ~3) - len(b))
    d = struct.pack('<I', 0x46C8) + struct.pack('<Hh', 0x24D1, 7) + struct.pack('<Hh', 0xA1B2, 1)
    d += struct.pack('<Hh', 0xA700, 0) + s(mat) + s('lambert') + s('color') + struct.pack('<I4B', 0x6DD8, 255, 255, 255, 255)
    return b'*LZ4*' + struct.pack('<I', len(d)) + lz4_block.compress(d, store_size=False)


h_mat, h_img, h_model, h_none, h_wrong, h_taken = (R.fnv60('wc/test_glass'), R.fnv60('i_test_glass_c'), R.fnv60('test_model'), 0x123456789abcde,
                                                   0xabcdef12345678, R.fnv60('wc/stock_thing'))


def build(root):
    bo3 = root / 'bo3'
    gdt = bo3 / 'source_data' / 'cold_war' / 'zm_t' / 'zm_t_world.gdt'
    gdt.parent.mkdir(parents=True)
    ents = [('xmaterial_%x' % h_mat, 'material', {'materialType': 'lit', 'colorMap': 'ximage_%x' % h_img}),
            ('ximage_%x' % h_img, 'image', {'baseImage': 'texture_assets/cold_war/zm_t/world/ximage_%x.png' % h_img}),
            ('xmaterial_%x' % h_none, 'material', {'materialType': 'lit'}),
            ('xmaterial_%x' % h_wrong, 'material', {'materialType': 'lit'}),
            ('xmaterial_%x' % h_taken, 'material', {'materialType': 'lit'}),
            ('xmodel_%x' % h_model, 'xmodel', {'filename': 'cold_war\\\\zm_t\\\\models\\\\xmodel_%x\\\\LOD0.xmodel_bin' % h_model})]
    text = '{\r\n' + ''.join('\t"%s" ( "%s.gdf" )\r\n\t{\r\n%s\t}\r\n' % (n, g, ''.join('\t\t"%s" "%s"\r\n' % kv for kv in kv.items())) for n, g, kv in ents) + '}\r\n'
    gdt.write_bytes(text.encode('utf8'))
    pic = bo3 / 'texture_assets' / 'cold_war' / 'zm_t' / 'world' / ('ximage_%x.png' % h_img)
    pic.parent.mkdir(parents=True)
    pic.write_bytes(b'\x89PNG fake')
    md = bo3 / 'model_export' / 'cold_war' / 'zm_t' / 'models' / ('xmodel_%x' % h_model)
    md.mkdir(parents=True)
    (md / 'LOD0.xmodel_bin').write_bytes(xmb('xmaterial_%x' % h_mat))
    pf = bo3 / 'map_source' / '_prefabs' / 'cold_war' / 'zm_t' / 'zm_t_cold_war.map'
    pf.parent.mkdir(parents=True)
    pf.write_bytes(('iwmap 4\r\n// entity 0\r\n{\r\n"classname" "misc_model"\r\n"model" "xmodel_%x"\r\n}\r\n' % h_model).encode())
    work = bo3 / 'map_source' / 'zm' / 'zm_t.map'          # the user's working map: never changed
    work.parent.mkdir(parents=True)
    work.write_bytes(b'"model" "xmodel_%x"\n' % h_model)
    return bo3


tmp = Path(tempfile.mkdtemp(prefix='repair_names_'))
checks = []
try:
    pkg = tmp / 'pkg'
    bo3 = build(pkg)
    inst = tmp / 'bo3_install'
    shutil.copytree(bo3, inst)
    rec = tmp / 'installed_files.txt'
    files = sorted(str(f.relative_to(inst)) for f in inst.rglob('*') if f.is_file())
    rec.write_bytes(b'\xef\xbb\xbf' + '\r\n'.join(files).encode() + b'\r\n')
    tabs = {'material': [('test', {h_mat: 'wc/test_glass', h_wrong: 'wc/not_this_one', h_taken: 'wc/stock_thing'})],
            'image': [('test', {h_img: 'i_test_glass_c'})], 'model': [('test', {h_model: 'test_model'})]}
    said = []
    mapping, merged, rows = repair.names_plan(pkg, 'zm_t', tabs, {'stock_thing': {'material'}}, said.append)
    by = {r['old']: r for r in rows}
    checks.append(('a name whose hash matches is used', mapping.get('xmaterial_%x' % h_mat) == 'test_glass' and mapping.get('ximage_%x' % h_img) == 'i_test_glass_c'
                   and mapping.get('xmodel_%x' % h_model) == 'test_model'))
    checks.append(('no candidate: stays hashed, said', by['xmaterial_%x' % h_none]['new'] is None and 'STAYS HASHED' in by['xmaterial_%x' % h_none]['why']))
    checks.append(('a candidate with another hash: stays hashed', by['xmaterial_%x' % h_wrong]['new'] is None and 'hashes to' in by['xmaterial_%x' % h_wrong]['why']))
    checks.append(('a name the install defines: the map suffix', mapping.get('xmaterial_%x' % h_taken) == 'stock_thing_zm_t'))
    backup = tmp / 'backup'
    for c in (repair.Copy(bo3, 'zm_t', 'package'), repair.Copy(inst, 'zm_t', 'installed', rec)):
        ops, led = repair.names_ops(c, mapping, merged, said.append)
        repair.commit(ops, backup, 'names', said.append)
    for root, label in ((bo3, 'package'), (inst, 'installed')):
        g = (root / 'source_data' / 'cold_war' / 'zm_t' / 'zm_t_world.gdt').read_bytes()
        checks.append(('%s GDT: renamed, references and paths too, CRLF kept' % label, b'"test_glass" ( "material.gdf" )' in g and b'"colorMap" "i_test_glass_c"' in g
                       and b'world/i_test_glass_c.png' in g and b'models\\\\test_model\\\\LOD0' in g and b'\r\n' in g and b'xmaterial_%x' % h_mat not in g))
        checks.append(('%s picture and model folder renamed' % label, (root / 'texture_assets/cold_war/zm_t/world/i_test_glass_c.png').is_file()
                       and (root / 'model_export/cold_war/zm_t/models/test_model/LOD0.xmodel_bin').is_file()))
        mats = R.xmb_materials((root / 'model_export/cold_war/zm_t/models/test_model/LOD0.xmodel_bin').read_bytes())
        checks.append(('%s model file names the new material' % label, mats == ['test_glass']))
        pf = (root / 'map_source/_prefabs/cold_war/zm_t/zm_t_cold_war.map').read_bytes()
        checks.append(('%s prefab places the new model name' % label, b'"model" "test_model"' in pf))
        checks.append(('%s working map untouched' % label, (root / 'map_source/zm/zm_t.map').read_bytes() == b'"model" "xmodel_%x"\n' % h_model))
    r = rec.read_bytes()
    checks.append(('installer record follows the renames (BOM, CRLF kept)', r.startswith(b'\xef\xbb\xbf') and b'i_test_glass_c.png' in r and b'test_model\\LOD0' in r
                   and b'ximage_%x' % h_img not in r and b'\r\n' in r))
    # the clash scan reads both forms of a GDT entry: "name" ( "x.gdf" ) and Treyarch's DERIVED "name" [ "parent" ] (texture_assets\t7_*.gdt)
    fake = tmp / 'fake_bo3' / 'texture_assets'
    fake.mkdir(parents=True)
    (fake / 't7_x.gdt').write_bytes(b'{\r\n\t"t7_base" ( "material.gdf" )\r\n\t{\r\n\t}\r\n\t"t7_derived_one" [ "t7_base" ]\r\n\t{\r\n\t}\r\n}\r\n')
    names = R.install_names(tmp / 'fake_bo3', 'zm_t', said.append)
    checks.append(('the clash scan sees derived entries too', 't7_derived_one' in names and 't7_base' in names))
    repair.undo(backup, said.append)
    checks.append(('undo puts every file back', (bo3 / ('texture_assets/cold_war/zm_t/world/ximage_%x.png' % h_img)).is_file()
                   and (bo3 / ('model_export/cold_war/zm_t/models/xmodel_%x/LOD0.xmodel_bin' % h_model)).is_file()
                   and b'xmaterial_%x' % h_mat in (bo3 / 'source_data/cold_war/zm_t/zm_t_world.gdt').read_bytes()
                   and b'ximage_%x' % h_img in rec.read_bytes()))
finally:
    shutil.rmtree(tmp, ignore_errors=True)
for what, ok in checks:
    print('%s  %s' % ('ok  ' if ok else 'FAIL', what))
sys.exit(0 if all(ok for _, ok in checks) else 1)
