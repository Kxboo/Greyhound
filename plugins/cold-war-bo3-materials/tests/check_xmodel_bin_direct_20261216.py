"""(2026-12-16, the user: the export's bottlenecks FIXED) world and spline pieces are written as XMODEL_BIN straight from their arrays
(cwbo3/xmodel_bin.py) instead of XMODEL_EXPORT text that export2bin converts. Here, on made-up pieces full of hard numbers (6th-decimal ties,
normals on half steps of 1/32767, negative zeros, a piece past 65,535 vertices, both windings, several materials):
- with Black Ops 3's mod tools on this PC: export2bin's output from the text and the direct file unpack to the SAME bytes;
- always: the info file gives the faces / materials / bones the text gives (models.read_export) and its bounds (cast.export_bounds);
- world.write_level writes the binary by default and the text with CWBO3_DIRECT_BIN=0;
- write_bin packs with LZ4 (smaller files), reads back the same.
Real pieces: research\\export_speed_20261216\\direct_bin (156 of 156 identical; models.run end to end: GDT, report, 188 files identical)."""
import os, shutil, subprocess, sys, tempfile
from pathlib import Path
import numpy as np
HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
from cwbo3 import world, xmodel_bin as XB, models, cast, bo3find, material_conflicts as MC  # noqa: E402
bad = 0


def check(ok, what):
    global bad
    print(('ok   ' if ok else 'BAD  ') + what)
    bad += 0 if ok else 1


rng = np.random.default_rng(3)


def piece(nv, nt):
    k = (np.arange(nv * 3) * 7919 % 2000001 - 1000000) / 1e6
    nrm = k.reshape(nv, 3)          # every component within +-1, as export2bin requires (a unit normal's are)
    u = rng.normal(size=(nv // 3, 3))
    nrm[: nv // 3] = u / np.linalg.norm(u, axis=1, keepdims=True)
    pos = np.concatenate([rng.normal(0, 3, (nv // 2, 3)), rng.normal(0, 3000, (nv - nv // 2, 3))])
    pos[:5] = [[0.0078125, -0.0000001, 1234.5], [-0.0, 0.0, 15.9999995], [1e-7, -1e-7, 0.5e-6], [8.000001, -8.000001, 65536.25], [0, 0, 0]]
    uv = rng.normal(0, 40, (nv, 2))
    uv[:3] = [[0.0078125, -0.0078125], [100.125, 0.333333], [-0.0, 1e-7]]
    return dict(pos=pos.astype(np.float32), nrm=nrm.astype(np.float32), uv=uv.astype(np.float32), col=rng.integers(0, 256, (nv, 4)).astype(np.uint8),
                tri=rng.integers(0, nv, (nt, 3)).astype('<u4'), tri_mat=rng.integers(0, 3, nt).astype(np.int32), tri_bm=np.zeros(nt, np.int32))


tmp = Path(tempfile.mkdtemp(prefix='cw_xbin_'))
mats = ['m_short', 'mtl_p9_some_longer_material_name_01', 'x']
big_piece = piece(70002, 23334)
big_piece['tri'] = np.random.default_rng(5).permutation(70002).reshape(-1, 3).astype('<u4')          # every vertex used: past 65,535 (VERT32)
cases = [('small', piece(400, 600), False), ('small_flip', piece(400, 600), True), ('big', big_piece, False)]
conv = bo3find.export2bin()
for tag, arrays, flip in cases:
    ids = np.arange(len(arrays['tri']))
    raw, names, nv, bb, info = XB.model_bin(arrays, ids, mats, flip)
    text, tnames, tnv, tbb = world.model_text(arrays, ids, mats, flip)
    (tmp / (tag + '.xmodel_export')).write_text(text, encoding='utf8', newline='\n')
    XB.write(tmp / (tag + '_d.XMODEL_BIN'), raw, info)
    check(MC.read_bin(tmp / (tag + '_d.XMODEL_BIN')) == raw, '%s: the file unpacks to what was written' % tag)
    check((names, nv, bb) == (tnames, tnv, tbb), '%s: material names, vertices and bounds as model_text returns them' % tag)
    rf = models.read_export(tmp / (tag + '.xmodel_export'))
    check(rf == (info['faces'], info['bones'], info['materials'], info['top_bone_index'], info['most_weights'])
          and models.level_info(str(tmp / (tag + '_d.XMODEL_BIN')))[:5] == rf, '%s: info = what the text gives the model step %s' % (tag, rf[:3]))
    check(list(cast.export_bounds(tmp / (tag + '.xmodel_export'))) == [info['mins'], info['maxs']], '%s: bounds as the text gives them (with the bone\'s 0 0 0)' % tag)
    if conv is not None:
        subprocess.run([str(conv), tag + '.xmodel_export'], cwd=str(tmp), capture_output=True)
        check(MC.read_bin(tmp / (tag + '.XMODEL_BIN')) == raw, '%s (%d vertices%s): export2bin of the text = the direct file, unpacked' % (
            tag, nv, ', VERT32' if nv > 0xFFFF else ''))
    else:
        print('SKIP %s: no Black Ops 3 mod tools here (export2bin), the comparison with it is skipped' % tag)
os.environ.pop('CWBO3_DIRECT_BIN', None)
a = cases[0][1]
world.write_level(tmp / 'w1', 'p_world_x0_y0', a, np.arange(len(a['tri'])), mats, False)
os.environ['CWBO3_DIRECT_BIN'] = '0'
world.write_level(tmp / 'w2', 'p_world_x0_y0', a, np.arange(len(a['tri'])), mats, False)
os.environ.pop('CWBO3_DIRECT_BIN')
check(sorted(os.listdir(tmp / 'w1')) == ['p_world_x0_y0_LOD0.XMODEL_BIN', 'p_world_x0_y0_LOD0.modelinfo.json'] and os.listdir(tmp / 'w2') == ['p_world_x0_y0_LOD0.xmodel_export'],
      'write_level: binary + info by default, text with CWBO3_DIRECT_BIN=0')
b = piece(50, 40)
b['nrm'][7] = [1.5, 0.0, 0.0]
b['tri'][0] = [7, 8, 9]          # a triangle that uses it
try:
    XB.model_bin(b, np.arange(40), mats, False)
    check(False, 'a normal past +-1 is refused by the direct writer')
except XB.NotLikeText:
    check(True, 'a normal past +-1 is refused by the direct writer (export2bin refuses its text too)')
world.write_level(tmp / 'w3', 'p_world_x1_y1', b, np.arange(40), mats, False)
check(os.listdir(tmp / 'w3') == ['p_world_x1_y1_LOD0.xmodel_export'], 'write_level writes such a piece as text, so the model step treats it as before')
world.write_level(tmp / 'w3', 'p_world_x1_y1', a, np.arange(len(a['tri'])), mats, False)
check(sorted(os.listdir(tmp / 'w3')) == ['p_world_x1_y1_LOD0.XMODEL_BIN', 'p_world_x1_y1_LOD0.modelinfo.json'],
      'written again into the same folder: the earlier text is gone, only the new level and its info (review 12-16)')
for empty in (np.arange(0), ):
    try:
        XB.model_bin(a, empty, mats, False)
        check(False, 'an empty piece goes to the text route')
    except XB.NotLikeText:
        check(True, 'an empty piece goes to the text route (not a crash)')
many = dict(a, tri_mat=np.arange(len(a['tri'])) % 300)
try:
    XB.model_bin(many, np.arange(len(a['tri'])), ['m%d' % i for i in range(300)], False)
    check(False, 'a piece with more than 255 materials goes to the text route')
except XB.NotLikeText:
    check(True, 'a piece with more than 255 materials goes to the text route (a face stores its material in one byte)')
big = bytes(range(256)) * 4000
MC.write_bin(tmp / 'wb.xmodel_bin', big)
check(MC.read_bin(tmp / 'wb.xmodel_bin') == big and (tmp / 'wb.xmodel_bin').stat().st_size < len(big) // 4, 'write_bin packs (%d bytes for %d) and reads back the same' % (
    (tmp / 'wb.xmodel_bin').stat().st_size, len(big)))
shutil.rmtree(tmp, ignore_errors=True)
print('%d bad' % bad)
sys.exit(1 if bad else 0)
