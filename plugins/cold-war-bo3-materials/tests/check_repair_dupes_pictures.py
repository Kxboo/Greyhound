"""2026-12-05 (Express): cw_bo3.py patch --steps dupes, pictures.
dupes: the fill's second copy of a model the models part made (one Cold War model listed under two letter cases) goes; its placements use the
models part's model; what only that copy used (material, picture) goes too, into the backup.
pictures: a picture a source has under the same name at a bigger size, same shape, replaces the package's; smaller / same / other shape do not."""
import json
import shutil
import struct
import sys
import tempfile
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cwbo3 import renames as R
from cwbo3 import repair


def png(w, h):
    raw = b''.join(b'\0' + b'\x80' * (w * 3) for _ in range(h))
    chunk = lambda t, d: struct.pack('>I', len(d)) + t + d + struct.pack('>I', zlib.crc32(t + d) & 0xffffffff)
    return b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', w, h, 8, 2, 0, 0, 0)) + chunk(b'IDAT', zlib.compress(raw)) + chunk(b'IEND', b'')


def xmb(mat):
    def s(t):
        b = t.encode() + b'\0'
        return b + b'\0' * (((len(b) + 3) & ~3) - len(b))
    d = struct.pack('<I', 0x46C8) + struct.pack('<Hh', 0xA1B2, 1) + struct.pack('<Hh', 0xA700, 0) + s(mat) + s('lambert') + s('color')
    d += struct.pack('<I4B', 0x6DD8, 255, 255, 255, 255)          # the COLOR block every material block is followed by
    return b'*LZ4*' + struct.pack('<I', len(d)) + R.lz4block().compress(d, store_size=False)


tmp = Path(tempfile.mkdtemp(prefix='repair_dupes_'))
checks = []
try:
    pkg = tmp / 'zm_t_bo3_package'
    bo3 = pkg / 'bo3'
    h = R.fnv60('realname')
    live = 'xmodel_%x' % h
    sd = bo3 / 'source_data' / 'cold_war' / 'zm_t'
    sd.mkdir(parents=True)
    (sd / 'zm_t_models.gdt').write_bytes(('{\r\n\t"%s" ( "xmodel.gdf" )\r\n\t{\r\n\t\t"filename" "cold_war\\\\zm_t\\\\models\\\\%s\\\\LOD0.xmodel_bin"\r\n\t}\r\n'
                                          '\t"shared_mat" ( "material.gdf" )\r\n\t{\r\n\t\t"colorMap" "shared_img"\r\n\t}\r\n}\r\n' % (live, live)).encode())
    (sd / 'zm_t_models_offline.gdt').write_bytes(('{\r\n\t"realname" ( "xmodel.gdf" )\r\n\t{\r\n\t\t"filename" "cold_war\\\\zm_t\\\\recovered\\\\realname\\\\realname_LOD0.XMODEL_BIN"\r\n\t}\r\n'
                                                  '\t"only_filled_mat" ( "material.gdf" )\r\n\t{\r\n\t\t"colorMap" "only_filled_img"\r\n\t}\r\n'
                                                  '\t"only_filled_img" ( "image.gdf" )\r\n\t{\r\n\t\t"baseImage" "texture_assets/cold_war/zm_t/recovered/only_filled_img.png"\r\n\t}\r\n}\r\n').encode())
    for rel, mat in (('model_export/cold_war/zm_t/models/%s/LOD0.xmodel_bin' % live, 'shared_mat'), ('model_export/cold_war/zm_t/recovered/realname/realname_LOD0.XMODEL_BIN', 'only_filled_mat')):
        (bo3 / rel).parent.mkdir(parents=True, exist_ok=True)
        (bo3 / rel).write_bytes(xmb(mat))
    pic = bo3 / 'texture_assets/cold_war/zm_t/recovered/only_filled_img.png'
    pic.parent.mkdir(parents=True)
    pic.write_bytes(png(4, 4))
    pf = bo3 / 'map_source/_prefabs/cold_war/zm_t/zm_t_cold_war.map'
    pf.parent.mkdir(parents=True)
    pf.write_bytes(('// entity 0\r\n{\r\n"model" "realname"\r\n}\r\n// entity 1\r\n{\r\n"model" "realname"\r\n}\r\n// entity 2\r\n{\r\n"model" "%s"\r\n}\r\n' % live).encode())
    (pkg / 'report').mkdir()
    (pkg / 'report' / 'map_report.json').write_text(json.dumps(dict(models_exported_offline_for_this_map=['XMODEL_%X' % h], models_from_earlier_exported_sets=[])))
    pairs = repair.dupes_plan(pkg, 'zm_t', print)
    checks.append(('the second copy is found by its hash', pairs == [('realname', live)]))
    c = repair.Copy(bo3, 'zm_t', 'package')
    ops, led = repair.dupes_ops(c, pairs, print)
    repair.commit(ops, tmp / 'backup', 'dupes', print)
    t = pf.read_text()
    g = (sd / 'zm_t_models_offline.gdt').read_text()
    checks.append(('its placements use the kept model', t.count('"model" "%s"' % live) == 3 and '"realname"' not in t and led['placements'] == 2))
    checks.append(('its definition and what only it used go', '"realname"' not in g and 'only_filled_mat' not in g and 'only_filled_img' not in g))
    checks.append(('what the kept model uses stays', 'shared_mat' in (sd / 'zm_t_models.gdt').read_text()))
    checks.append(('its files are moved to the backup, not deleted', not pic.exists() and (tmp / 'backup/package/taken_out/texture_assets/cold_war/zm_t/recovered/only_filled_img.png').is_file()
                   and (tmp / 'backup/package/taken_out/model_export/cold_war/zm_t/recovered/realname/realname_LOD0.XMODEL_BIN').is_file()))
    # pictures
    pd = bo3 / 'texture_assets/cold_war/zm_t/world'
    pd.mkdir(parents=True)
    for n, (w, h_) in dict(small=(8, 8), same=(8, 8), shape=(8, 8), big=(16, 16)).items():
        (pd / (n + '.png')).write_bytes(png(w, h_))
    src = tmp / 'src'
    src.mkdir()
    for n, (w, h_) in dict(small=(32, 32), same=(8, 8), shape=(32, 16), big=(8, 8)).items():
        (src / (n + '.png')).write_bytes(png(w, h_))
    ops, led = repair.pictures_ops(c, [src], print)
    checks.append(('only the bigger picture of the same shape is taken', sorted(Path(r).stem for r in ops.write) == ['small'] and led['replaced'] == 1))
finally:
    shutil.rmtree(tmp, ignore_errors=True)
for what, ok in checks:
    print('%s  %s' % ('ok  ' if ok else 'FAIL', what))
sys.exit(0 if all(ok for _, ok in checks) else 1)
