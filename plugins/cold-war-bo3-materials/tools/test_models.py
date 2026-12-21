"""Model entries: a made-up Greyhound export (XMODEL_EXPORT / XMODEL_BIN levels) must come out as xmodel.gdf entries with the
levels most detailed first, whatever number Greyhound gave them, and with the material names the material GDT uses."""
import json
import re
import sys
import tempfile
from pathlib import Path

import os
PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN))
os.environ['CWBO3_NO_EXPORT2BIN'] = '1'          # these checks read the model text the plugin writes; BO3's converter (when found) would replace it
from cwbo3 import convert  # noqa: E402

LONG = 'mtl_' + 'x' * 70                      # longer than a BO3 asset name: the GDT shortens it


def export_text(faces, materials, bones=1):
    lines = ['MODEL', 'VERSION 6', '', f'NUMBONES {bones}'] + [f'BONE {i} {-1 if not i else 0} "b{i}"' for i in range(bones)] + ['', 'NUMVERTS 3', f'NUMFACES {faces}']
    lines += ['TRI 0 0 0 0'] * faces + ['', f'NUMMATERIALS {len(materials)}'] + [f'MATERIAL {i} "{m}" "Lambert" "color"' for i, m in enumerate(materials)]
    return '\n'.join(lines) + '\n'


bad = []
def check(ok, what):
    if not ok:
        bad.append(what)


with tempfile.TemporaryDirectory() as td:
    src, out = Path(td) / 'export', Path(td) / 'out'
    a = src / 'p9_test_prop'
    a.mkdir(parents=True)
    # game-slot numbering: the highest number is the most detailed; LOD0 has no faces (an impostor level)
    for n, faces in ((0, 0), (1, 12), (2, 12), (3, 80), (4, 400)):
        (a / f'p9_test_prop_LOD{n}.XMODEL_EXPORT').write_text(export_text(faces, ['mtl_plain', LONG]))
    b = src / 'veh_test_bin_only'
    b.mkdir()
    for n, size in ((0, 900), (1, 300), (2, 300)):
        (b / f'veh_test_bin_only_LOD{n}.xmodel_bin').write_bytes(b'\0' * size)
    c = src / 'c_test_skinned'
    c.mkdir()
    (c / 'c_test_skinned_LOD0.XMODEL_EXPORT').write_text(export_text(50, ['mtl_plain'], bones=14))
    (c / 'c_test_skinned_LOD0.xmodel_bin').write_bytes(b'\0' * 64)
    # Greyhound's LOD data beside the levels (slot 0 the coarsest; file_lod = the _LOD<n> number): the impostor slot (no faces) is not written,
    # so BO3 cuts the model at its 12-triangle level (the farther of the two repeated slots: 2000) while Cold War draws it to 5000
    (a / 'p9_test_prop.lods.json').write_text(json.dumps({'schema': 'greyhound-lods-v1', 'lod_scale': 1.0, 'slots': [
        {'slot': 0, 'file_lod': 0, 'far_distance': 5000.0, 'faces': 0}, {'slot': 1, 'file_lod': 1, 'far_distance': 2000.0, 'faces': 12},
        {'slot': 2, 'file_lod': 2, 'far_distance': 1500.0, 'faces': 12}, {'slot': 3, 'file_lod': 3, 'far_distance': 900.25, 'faces': 80},
        {'slot': 4, 'file_lod': 4, 'far_distance': 300.0, 'faces': 400}]}))
    os.environ.pop('CWBO3_LOD_ZONE', None)          # no zone: a model without lods.json cannot be checked, and says so
    said = []
    res = convert.run([str(src)], out, 'test_set', say=said.append)
    gdt = (out / 'source_data' / 'test_set.gdt').read_text(encoding='utf8')
    rows = {r['name']: r for r in res['model_report']}

    check(res['models'] == 3, 'three models written')
    p = rows['p9_test_prop']
    check(p['faces'] == [400, 80, 12], 'levels ordered by faces, impostor and repeated level left out: %s' % p.get('faces'))
    check(sorted(n for n, _ in p['levels_left_out']) == [0, 1] or sorted(n for n, _ in p['levels_left_out']) == [0, 2], 'the empty and the repeated level are reported')
    entry = re.search(r'"p9_test_prop" \( "xmodel.gdf" \)\s*\{(.*?)\n\t\}', gdt, re.S)
    check(bool(entry), 'xmodel entry in the GDT')
    if entry:
        fields = dict(re.findall(r'"([^"]+)" "([^"]*)"', entry[1]))
        check(fields.get('filename') == 'test_set\\\\p9_test_prop\\\\LOD0.xmodel_export', 'filename: %s' % fields.get('filename'))
        check('mediumLod' in fields and 'lowLod' in fields and 'lowestLod' not in fields, 'three LOD fields')
        check(fields.get('type') == 'rigid', 'rigid')
        # BO3's linker ignores *LodDist: none is written (2026-12-03 9 pm)
        check(not any(k.endswith('Dist') for k in fields), 'no *LodDist written: %s' % {k: v for k, v in fields.items() if k.endswith('Dist')})
        # Cold War LOD scale 1.0 = 2^(5/4) x BO3's fixed 0.4204: LODBiasPercent -1.25 (BO3 sets +0x44 = 2^-b)
        check(fields.get('LODBiasPercent') == '-1.25', 'LODBiasPercent from Cold War\'s LOD scale: %s' % fields.get('LODBiasPercent'))
    check(p.get('lod_bias') == -1.25 and p.get('lod_scale') == 1.0, 'the report row keeps scale and bias: %s %s' % (p.get('lod_scale'), p.get('lod_bias')))
    check(p.get('cold_war_far') == [300.0, 900.2, 2000.0] and p.get('cold_war_cut') == 5000.0 and p.get('bo3_cut') == 2000.0 and p.get('lod_source') == 'Greyhound',
          'report row keeps Cold War\'s far distances and both cuts: %s' % {k: p.get(k) for k in ('cold_war_far', 'cold_war_cut', 'bo3_cut')})
    check(any(f.startswith('CUT EARLY') for f in p['flags']), 'the impostor slot left out makes an early cut, flagged: %s' % p['flags'])
    check(any(ln.startswith('!! 1 MODELS ARE CUT NEARER') for ln in said) and (out / 'lod_cut_early.txt').is_file()
          and 'p9_test_prop' in (out / 'lod_cut_early.txt').read_text(), 'and said loudly, and listed in lod_cut_early.txt')
    vb = rows['veh_test_bin_only']
    check(vb.get('lod_check') and not any(f.startswith('CUT EARLY') for f in vb['flags']), 'a model without lods.json and without a zone is not checked: %s' % vb.get('lod_check'))
    check(any(ln.startswith('!! 2 models could not be checked') for ln in said) and 'veh_test_bin_only' in (out / 'lod_not_checked.txt').read_text(),
          'and said, and listed in lod_not_checked.txt')
    lod0 = (out / 'model_export' / 'test_set' / 'p9_test_prop' / 'LOD0.xmodel_export').read_text()          # LOD<k>.<ext> in the model's folder (models._write, 260-character paths)
    check('NUMFACES 400' in lod0, 'LOD0 is the 400-face level')
    check(LONG not in lod0 and convert.short(LONG) in lod0, 'the long material name is rewritten to the GDT name')
    check(any('materials not in this GDT' in f for f in p['flags']), 'missing materials are flagged')
    v = rows['veh_test_bin_only']
    check(v['levels'] == 2 and any('file size' in f for f in v['flags']), 'bin-only model: ordered by size, repeated level left out, flagged')
    s = rows['c_test_skinned']
    # a model with a skeleton is written as a static prop by default (one bone, from the text level); CWBO3_KEEP_BONES=1 keeps it
    check('"type" "animated"' not in gdt, 'a model with bones becomes a static prop (rigid) by default')
    check(s['files'][0].endswith('.xmodel_export') and any('one bone' in f for f in s['flags']), 'its text level is rewritten with one bone and flagged: %s %s' % (s['files'], s['flags']))
    written = (Path(out) / 'model_export' / 'test_set' / 'c_test_skinned' / 'LOD0.xmodel_export').read_text()
    check(written.count('NUMBONES 1') == 1 and 'tag_origin' in written, 'the written text has one bone, tag_origin')
    from cwbo3 import models as _models
    _models.KEEP_BONES = True
    out2 = Path(str(out) + '_keep')
    res2 = convert.run([str(src)], out2, 'test_set', say=lambda *_: None)
    _models.KEEP_BONES = False
    gdt2 = (out2 / 'source_data' / 'test_set.gdt').read_text()
    s2 = {r['name']: r for r in json.loads((out2 / 'material_report.json').read_text())['model_report']}['c_test_skinned']
    check('"type" "animated"' in gdt2, 'with CWBO3_KEEP_BONES a model with bones is animated')
    check(s2['files'][0].endswith('.xmodel_bin'), 'and its binary level is used when no material name changes: %s' % s2['files'])


# LOD data on its own (models.far_ends / cut_check, reading a GDT, the level-file triangle count)
from cwbo3 import models as M  # noqa: E402
rec = {'slots': [{'slot': 0, 'far_distance': 1269.867, 'faces': 532}, {'slot': 1, 'far_distance': 1019.117, 'faces': 826},
                 {'slot': 2, 'far_distance': 831.77, 'faces': 1240}, {'slot': 3, 'far_distance': 668.441, 'faces': 1920},
                 {'slot': 4, 'far_distance': 538.718, 'faces': 2956}]}          # p9_usa_albatross_neon_sign_front_letters_01 in mp_miami's zone
d, why = M.far_ends([(None, 2956), (None, 1920), (None, 1240), (None, 826), (None, 532)], rec)
check(d['far'] == [538.7, 668.4, 831.8, 1019.1, 1269.9] and d['cut'] == d['bo3_cut'] == 1269.9 and not d['notes'], 'neon sign: every level, same cut: %s' % d)
fields, flags = M.cut_check([(None, 2956), (None, 1920), (None, 1240), (None, 826), (None, 532)], rec)
check(flags == [] and fields['bo3_cut'] == 1269.9 and fields['lod_bias'] is None, 'all of Cold War\'s levels written, no scale known: no flag, no bias: %s' % flags)
fields, flags = M.cut_check([(None, 2956), (None, 1920), (None, 1240), (None, 826)], rec)
check(len(flags) == 1 and flags[0].startswith('CUT EARLY') and fields['bo3_cut'] == 1019.1, 'its coarsest level left out: cut at 80%% of Cold War\'s, flagged: %s' % flags)
# Cold War's size floor: the coarsest slot far beyond its triangle rule (2.5x the next level or more) -> BO3 cuts it nearer, flagged
floor = {'lod_scale': 2 ** -1.25, 'slots': [{'slot': 0, 'far_distance': 8008, 'faces': 40}, {'slot': 1, 'far_distance': 642, 'faces': 80}, {'slot': 2, 'far_distance': 500, 'faces': 160}]}
fields, flags = M.cut_check([(None, 160), (None, 80), (None, 40)], floor)
check(len(flags) == 1 and flags[0].startswith('CUT EARLY') and 'size floor' in flags[0] and fields['lod_bias'] == 0.0, 'size floor flagged, default scale: bias 0: %s %s' % (flags, fields))
# LODBiasPercent from the scale: b = -log2(scale / 0.4204) in 0.25 steps, clamped to -4 .. 20 and flagged
check([M.lod_bias(s)[0] for s in (2 ** -1.25, 1.0, 2.0, 4.0, 0.5, 0.25, 0.0625)] == [0.0, -1.25, -2.25, -3.25, -0.25, 0.75, 2.75], 'bias from scale')
check(M.lod_bias(16.0) == (-4.0, -5.25) and M.lod_bias(None) == (None, None), 'scale 16 is clamped to -4 (wanted -5.25); no scale: none')
fields, flags = M.cut_check([(None, 2956), (None, 1920), (None, 1240), (None, 826), (None, 532)], dict(rec, lod_scale=16.0))
check(any(f.startswith('LOD BIAS CLAMPED') and '-5.25' in f for f in flags) and fields['lod_bias'] == -4.0, 'a clamped bias is flagged: %s' % flags)
check([M.bias_text(x) for x in (-1.25, 0.75, 3.0, -4.0)] == ['-1.25', '0.75', '3', '-4'], 'GDT text of a bias')
d, why = M.far_ends([(None, 2950), (None, 1920)], rec)
check(d['far'] == [538.7, 668.4], 'a level 6 triangles off its slot (the zone rounds some counts) still matches: %s' % d)
d, why = M.far_ends([(None, 3500), (None, 1920)], rec)
check(d['far'][0] is None and any('3500' in n for n in d['notes']), 'a level that is no Cold War slot has no distance, noted: %s' % d)
check(M.far_ends([(None, 10)], {'slots': []}) == (None, 'no Cold War LOD record'), 'no record: none')
# slots the zone gives no usable count for (0 / billions / out of order) are found by their place between found neighbours (Miami's pickup)
pick = {'slots': [{'slot': 0, 'far_distance': 4000, 'faces': 1384}, {'slot': 1, 'far_distance': 3000, 'faces': 10504},
                  {'slot': 2, 'far_distance': 2000, 'faces': 2186}, {'slot': 3, 'far_distance': 1000, 'faces': 1431650312},
                  {'slot': 4, 'far_distance': 500, 'faces': 0}]}
d, why = M.far_ends([(None, 9000), (None, 5000), (None, 2186), (None, 1734), (None, 1384)], pick)
check(d['far'] == [500.0, 1000.0, 2000.0, 3000.0, 4000.0] and len(d['notes']) == 3, 'levels placed by order where the zone count is unusable: %s' % d)
crlf = '{\r\n\t"m1" ( "xmodel.gdf" )\r\n\t{\r\n\t\t"filename" "a\\\\LOD0.xmodel_bin"\r\n\t\t"highLodDist" "250"\r\n\t\t"mediumLod" "a\\\\LOD1.xmodel_bin"\r\n\t}\r\n' \
       '\t"m2" ( "xmodel.gdf" )\r\n\t{\r\n\t\t"filename" "b\\\\LOD0.xmodel_bin"\r\n\t}\r\n}\r\n'
check(M.gdt_models(crlf) == [('m1', ['a\\\\LOD0.xmodel_bin', 'a\\\\LOD1.xmodel_bin']), ('m2', ['b\\\\LOD0.xmodel_bin'])], 'xmodel entries read from a GDT: %s' % M.gdt_models(crlf))
new, n = M.set_gdt_bias(crlf, {'m1': -1.25, 'm2': 0.0})
check(n == 1 and '\t\t"LODBiasPercent" "-1.25"\r\n\t}\r\n\t"m2"' in new and new.count('LODBiasPercent') == 1 and new.replace('\t\t"LODBiasPercent" "-1.25"\r\n', '') == crlf,
      'the bias line is added to m1 only (b 0 writes nothing), every other byte kept, CRLF: %r' % new[:220])
new2, n2 = M.set_gdt_bias(new, {'m1': -2.25})
check(n2 == 1 and new2.count('LODBiasPercent') == 1 and '"LODBiasPercent" "-2.25"\r\n' in new2, 'a second run changes the value in place')
check(M.set_gdt_bias(new2, {'m1': -2.25}) == (new2, 0), 'the same value again changes nothing')
import struct  # noqa: E402
blk = b'\x00' * 4 + b'\x92\xbe\x00\x00' + struct.pack('<I', 77)
lz = bytes([len(blk) << 4]) + blk          # an LZ4 block of literals only
check(M._lz4_block(lz) == blk, 'pure-Python LZ4 block')
with tempfile.TemporaryDirectory() as td:
    f = Path(td) / 'L.xmodel_bin'
    f.write_bytes(b'*LZ4*' + struct.pack('<I', len(blk)) + lz)
    check(M.level_faces(f) == 77, 'triangles of an XMODEL_BIN level: %s' % M.level_faces(f))
    f2 = Path(td) / 'L.xmodel_export'
    f2.write_text(export_text(9, ['m']))
    check(M.level_faces(f2) == 9, 'triangles of an XMODEL_EXPORT level')

print('model entries: %d checks failed' % len(bad))
for x in bad:
    print('  FAILED:', x)
sys.exit(bool(bad))
