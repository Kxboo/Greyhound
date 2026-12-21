"""(2026-12-16, the user: "yes" to reading each model file once; Takedown read its 19,273 files twice, 9.6 + 7.5 minutes, mostly disk and LZ4)
uv_repair.check_tree = repair_tree then recentre_tree in ONE read: on a tree of model files with UVs that are not numbers, far UVs, both, and
neither, the files, the returned counts, the backups and the result lines are the same as the two passes one after the other; the export, every
package and the end of a model-writing patch use it. Real files: research\\uv_check_speed_20261216\\compare_one_read.py."""
import filecmp, shutil, struct, sys, tempfile
from pathlib import Path
HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
from cwbo3 import uv_repair as U, material_conflicts as MC  # noqa: E402
bad = 0


def check(ok, what):
    global bad
    print(('ok   ' if ok else 'BAD  ') + what)
    bad += 0 if ok else 1


def tiny(mats, tris):          # as check_uv_precision_20261213.py
    verts = [p for _m, pts, _uv in tris for p in pts]
    out = bytearray(b'\x0d\x95' + struct.pack('<H', len(verts)))
    for i, p in enumerate(verts):
        out += b'\x03\x8f' + struct.pack('<H', i) + b'\x83\x93\x00\x00' + struct.pack('<3f', *p)
    out += b'\x92\xbe\x00\x00' + struct.pack('<I', len(tris))
    for t, (m, _p, uvs) in enumerate(tris):
        out += b'\x2f\x56' + bytes([0, m])
        for k in range(3):
            out += b'\x03\x8f' + struct.pack('<H', 3 * t + k) + b'\xec\x89' + struct.pack('<3h', 0, 0, 32767)
            out += b'\xd8\x6d\x00\x00' + bytes([255] * 4) + b'\xd4\x1a\x01\x00' + struct.pack('<2f', *uvs[k])
    out += bytes(-len(out) % 4)
    out += b'\xb2\xa1' + struct.pack('<H', len(mats))
    for i, n in enumerate(mats):
        out += b'\x00\xa7' + struct.pack('<H', i) + MC._padded(n) + bytes(192)
    return bytes(out)


nan = float('nan')
P3 = [(0, 0, 0), (1, 0, 0), (0, 1, 0)]
near = (0, P3, [(0.2, 0.3), (0.7, 0.3), (0.2, 0.8)])
far = (0, P3, [(113.2, 40.1), (113.7, 40.1), (113.2, 40.6)])
far2 = (1, P3, [(57.3, -21.9), (57.8, -21.9), (57.3, -21.4)])
broken = (0, P3, [(0.2, 0.3), (nan, nan), (0.2, 0.8)])
broken_far = (1, P3, [(80.25, 12.5), (nan, 12.0), (80.75, 12.5)])
models = {'clean': [near], 'far': [far, far2, near], 'broken': [broken, near], 'both': [broken_far, far, near], 'both2': [broken, far2]}
mats = ['t9_rai_ground_marble', 't9_detail_half']
entries = {('material', 't9_detail_half'): ('t9_detail_half', {'detailScaleX': '0.5', 'detailScaleY': '0.5'}, 'x.gdt')}
tmp = Path(tempfile.mkdtemp(prefix='cw_uv_one_read_'))
for tag in ('old', 'new'):
    for name, tris in models.items():
        f = tmp / tag / 'tree' / name / (name + '_LOD0.XMODEL_BIN')
        f.parent.mkdir(parents=True)
        MC.write_bin(f, tiny(mats, tris))
    (tmp / tag / 'tree' / 'notabin').mkdir()
    (tmp / tag / 'tree' / 'notabin' / 'x_LOD0.XMODEL_BIN').write_bytes(b'not an lz4 model')
U._Progress.__init__.__defaults__ = (1e9,)          # no minute lines here
said_old, said_new = [], []
r_old = U.repair_tree(tmp / 'old' / 'tree', said_old.append, backup_dir=tmp / 'old' / 'bk')
m_old = U.recentre_tree(tmp / 'old' / 'tree', entries, said_old.append, backup_dir=tmp / 'old' / 'bk' / 'precision')
r_new, m_new = U.check_tree(tmp / 'new' / 'tree', entries, said_new.append, backup_dir=tmp / 'new' / 'bk', precision_backup_dir=tmp / 'new' / 'bk' / 'precision')


def tree(root):
    return sorted(str(p.relative_to(root)) for p in root.rglob('*') if p.is_file())


check(r_old == r_new and len(r_new) == 3, 'the same files repaired, same corners (%s)' % r_new)
check(m_old == m_new and len(m_new) == 3, 'the same files moved, same reports (%s)' % sorted(m_new))
same = tree(tmp / 'old' / 'tree') == tree(tmp / 'new' / 'tree') and all(
    filecmp.cmp(tmp / 'old' / 'tree' / r, tmp / 'new' / 'tree' / r, shallow=False) for r in tree(tmp / 'old' / 'tree'))
check(same, 'every model file byte for byte the same as the two passes')
bk = tree(tmp / 'old' / 'bk') == tree(tmp / 'new' / 'bk') and all(
    filecmp.cmp(tmp / 'old' / 'bk' / r, tmp / 'new' / 'bk' / r, shallow=False) for r in tree(tmp / 'old' / 'bk'))
check(bk and len(tree(tmp / 'new' / 'bk')) == 6, 'the same backups: originals of the repaired ones, the files before the move (%d)' % len(tree(tmp / 'new' / 'bk')))


def results(lines):          # the result lines, without times and the start / minute lines
    import re
    return [re.sub(r'in \d+ s|\(\d+ files read in \d+ s\)', '', s) for s in lines if not s.startswith('UV check: ') or 'read in' in s]


ro, rn = results(said_old), results(said_new)
check([s for s in ro if 'not read' not in s] == [s for s in rn if 'not read' not in s], 'the same result lines')
check(sum('not read' in s for s in rn) == 1 and sum('not read' in s for s in ro) == 2, 'a file that is not a model is said once (the two passes said it twice)')
r2, m2 = U.check_tree(tmp / 'new' / 'tree', entries, lambda s: None)
check(r2 == {} and m2 == {}, 'run again: nothing to repair or move')
for f, what in (('mapexport.py', 'the map export'), ('patch.py', 'the end of a model-writing patch'), ('package.py', 'every package')):
    src_ = (HERE / 'cwbo3' / f).read_text(encoding='utf8')
    check('uv_repair.check_tree(' in src_ and 'uv_repair.recentre_tree(' not in src_, '%s reads each file once (check_tree)' % what)
shutil.rmtree(tmp, ignore_errors=True)
print('%d bad' % bad)
sys.exit(1 if bad else 0)
