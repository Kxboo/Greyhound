"""(2026-12-15, the user on mp_drive: "fix that issue") the exporter writes one OBJECT per material (object n = material n, "surf_<n>"); the world
colour step moved faces to a copy material but left them in the original material's object. colour_sets.copy_objects / world_apply now give every
copy's faces an object of their own: a new copy (first run), a piece an earlier run left (second run), refused when another material is out of its
object (nothing guessed), and a second pass changes nothing. Built from tiny XMODEL_BINs made here (no install needed)."""
import json, struct, sys, tempfile
from pathlib import Path
HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
from cwbo3 import colour_sets as CS, material_conflicts as MC, siege
bad = 0
def check(ok, what):
    global bad
    print(('ok   ' if ok else 'BAD  ') + what)
    bad += 0 if ok else 1

def tiny_bin(mats, tris, nobj=None):
    """vertices + faces + object list (tag 0x62AF, records 0x87D4 'surf_<n>') + material list; tris = [(object, material, 3 points)]"""
    verts = [p for _o, _m, pts in tris for p in pts]
    out = bytearray(b'\x0d\x95' + struct.pack('<H', len(verts)))
    for i, p in enumerate(verts):
        out += b'\x03\x8f' + struct.pack('<H', i) + b'\x83\x93\x00\x00' + struct.pack('<3f', *p)
    out += b'\x92\xbe\x00\x00' + struct.pack('<I', len(tris))
    for t, (o, m, _pts) in enumerate(tris):
        out += b'\x2f\x56' + bytes([o, m])
        for k in range(3):
            out += b'\x03\x8f' + struct.pack('<H', 3 * t + k) + b'\xec\x89' + struct.pack('<3h', 0, 0, 32767)
            out += b'\xd8\x6d\x00\x00' + bytes([255, 255, 255, 255]) + b'\xd4\x1a\x01\x00' + struct.pack('<2f', 0, 0)
    nobj = len(mats) if nobj is None else nobj
    out += b'\xaf\x62' + struct.pack('<H', nobj)
    for k in range(nobj):
        out += b'\xd4\x87' + struct.pack('<H', k) + MC._padded('surf_%d' % k)
    out += b'\xb2\xa1' + struct.pack('<H', len(mats))
    for i, n in enumerate(mats):
        out += b'\x00\xa7' + struct.pack('<H', i) + MC._padded(n) + bytes(range(192))
    return bytes(out)

def objects_and_mats(raw):
    blk = CS._material_block(raw)
    offs, _v = CS._face_materials(raw)
    ob = CS._object_block(raw, blk[0])
    return ob, [raw[o - 1] for o in offs], [raw[o] for o in offs], [n for _o, _k, n in blk[1]]

A = [(0, 0, [(0, 0, 0), (3, 0, 0), (0, 3, 0)]), (0, 0, [(10, 10, 0), (13, 10, 0), (10, 13, 0)]), (1, 1, [(20, 0, 0), (23, 0, 0), (20, 3, 0)])]
with tempfile.TemporaryDirectory() as td:
    root = Path(td); name = 'mp_test'
    md = root / 'model_export' / 'cold_war' / name / 'world'
    def piece(p, raw):
        (md / ('mp_test_world_%s' % p)).mkdir(parents=True, exist_ok=True)
        MC.write_bin(md / ('mp_test_world_%s' % p) / 'LOD0.XMODEL_BIN', raw)
    def read(p):
        return MC.read_bin(md / ('mp_test_world_%s' % p) / 'LOD0.XMODEL_BIN')
    piece('a', tiny_bin(['t9_corrugated_x', 't9_plaster'], A))
    # b = the state a run before 12-15 left: copy appended as material 2, its face still in object 0, 2 objects
    piece('b', tiny_bin(['t9_corrugated_x', 't9_plaster', 't9_corrugated_x_cv0a1b2c'], [(0, 2, A[0][2]), (0, 0, A[1][2]), (1, 1, A[2][2])], nobj=2))
    # c = not the exporter's layout: a plain material's face in another object -> refused, untouched
    piece('c', tiny_bin(['t9_corrugated_x', 't9_plaster', 't9_corrugated_x_cv0a1b2c'], [(0, 2, A[0][2]), (0, 0, A[1][2]), (0, 1, A[2][2])], nobj=2))
    sd = root / 'source_data' / 'cold_war' / name; sd.mkdir(parents=True)
    gdt = ['{']
    for p in 'abc':
        gdt += ['\t"mp_test_world_%s" ( "xmodel.gdf" )' % p, '\t{', '\t\t"filename" "cold_war\\\\%s\\\\world\\\\mp_test_world_%s\\\\LOD0.XMODEL_BIN"' % (name, p), '\t}']
    for m in ('t9_corrugated_x', 't9_plaster'):
        gdt += ['\t"%s" ( "material.gdf" )' % m, '\t{', '\t\t"materialType" "lit_plus"', '\t\t"colorTint" "0.925490 0.925490 0.901961 1"', '\t}']
    (sd / 'mp_test_world.gdt').write_text('\n'.join(gdt + ['}']) + '\n', encoding='utf8')
    entries = CS.gdt_entries(sd)
    raw_c = read('c')
    c0 = [sum(x) / 3 for x in zip(*A[0][2])]
    doc = dict(sets={'56': [dict(material_id='1', material='wc/t9_corrugated_x', constant='colorTint', value=[0.118, 0.119, 0.13, 1.0])]},
               surfaces=[dict(surface=425, slot=56, centroids=[[round(x, 2) for x in c0]])])
    mapping = dict(models={}, materials={'wc/t9_corrugated_x': 't9_corrugated_x'})
    pos_a = siege.bin_positions(read('a'))
    used, rep = CS.world_apply(root, name, doc, mapping, entries, say=lambda *x: None)
    new = next(iter(used))
    ob, objs, mats, names = objects_and_mats(read('a'))
    check(names == ['t9_corrugated_x', 't9_plaster', new] and mats == [2, 0, 1], 'a: the copy appended, overridden face on it (%s, %s)' % (names, mats))
    check(ob is not None and ob[1] == 3 and objs == mats, 'a (new copy): 3 objects, every face in its material\'s object (objects %s)' % objs)
    raw_a = read('a')
    check(raw_a[ob[2] - 12:ob[2]] == b'\xd4\x87\x02\x00' + MC._padded('surf_2'), 'a: object 2 written as the exporter does (surf_2)')
    check((siege.bin_positions(raw_a) == pos_a).all(), 'a: vertices unchanged')
    ob, objs, mats, names = objects_and_mats(read('b'))
    check(ob[1] == 3 and objs == mats == [2, 0, 1], 'b (left by an earlier run): fixed, objects %s = materials %s' % (objs, mats))
    check(read('c') == raw_c and any('mp_test_world_c' in r for r in rep['objects_refused']), 'c: other material out of its object -> refused + said, file untouched')
    check(rep['objects_added'] == 2 and rep['object_faces'] == 2, 'report: 2 objects added, 2 faces moved (%s)' % json.dumps({k: rep[k] for k in ('objects_added', 'object_faces')}))
    before = {p: read(p) for p in 'abc'}
    _u2, rep2 = CS.world_apply(root, name, doc, mapping, entries, say=lambda *x: None)
    check(all(read(p) == before[p] for p in 'abc') and rep2['object_faces'] == 0, 'second run: nothing changes')
    same, added, nf, why = CS.copy_objects(tiny_bin(['x', 'y'], A))
    check(added == 0 and nf == 0 and why is None, 'a piece the exporter wrote (no copies) is left as it is')
print('%d bad' % bad)
sys.exit(1 if bad else 0)
