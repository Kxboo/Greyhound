"""(2026-12-13, mp_drive's projector conduit white in BO3, dark grey in Cold War) Cold War's per-WORLD-SURFACE material overrides: colour_sets.world_apply
moves an overridden surface's triangles (found by centre + material) to a material copy record appended to the piece's material list; the other
triangles keep theirs; the GDT gets the copy; a piece without the material is not touched. Built from a tiny XMODEL_BIN made here (no install needed)."""
import json, os, struct, sys, tempfile
from pathlib import Path
HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
from cwbo3 import colour_sets as CS, material_conflicts as MC, siege
bad = 0
def check(ok, what):
    global bad
    print(('ok   ' if ok else 'BAD  ') + what)
    bad += 0 if ok else 1

def tiny_bin(mats, tris):
    """vertices + faces (fixed 32-byte corners) + material list; tris = [(material index, 3 points)]"""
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
    out += b'\x00\x00\xb2\xa1' + struct.pack('<H', len(mats))
    for i, n in enumerate(mats):
        out += b'\x00\xa7' + struct.pack('<H', i) + MC._padded(n) + bytes(range(192))
    return bytes(out)

with tempfile.TemporaryDirectory() as td:
    root = Path(td); name = 'mp_test'
    md = root / 'model_export' / 'cold_war' / name / 'world'
    a = [(0, [(0, 0, 0), (3, 0, 0), (0, 3, 0)]), (0, [(10, 10, 0), (13, 10, 0), (10, 13, 0)]), (1, [(20, 0, 0), (23, 0, 0), (20, 3, 0)])]
    (md / 'mp_test_world_a').mkdir(parents=True); MC.write_bin(md / 'mp_test_world_a' / 'LOD0.XMODEL_BIN', tiny_bin(['t9_corrugated_x', 't9_plaster'], a))
    (md / 'mp_test_world_b').mkdir(parents=True); MC.write_bin(md / 'mp_test_world_b' / 'LOD0.XMODEL_BIN', tiny_bin(['t9_plaster'], [(0, a[2][1])]))
    sd = root / 'source_data' / 'cold_war' / name; sd.mkdir(parents=True)
    gdt = ['{']
    for p in ('a', 'b'):
        gdt += ['\t"mp_test_world_%s" ( "xmodel.gdf" )' % p, '\t{', '\t\t"filename" "cold_war\\\\%s\\\\world\\\\mp_test_world_%s\\\\LOD0.XMODEL_BIN"' % (name, p), '\t}']
    for m in ('t9_corrugated_x', 't9_plaster'):
        gdt += ['\t"%s" ( "material.gdf" )' % m, '\t{', '\t\t"materialType" "lit_plus"', '\t\t"colorTint" "0.925490 0.925490 0.901961 1"', '\t}']
    (sd / 'mp_test_world.gdt').write_text('\n'.join(gdt + ['}']) + '\n', encoding='utf8')
    entries = CS.gdt_entries(sd)
    raw0 = MC.read_bin(md / 'mp_test_world_b' / 'LOD0.XMODEL_BIN')
    c0 = [sum(x) / 3 for x in zip(*a[0][1])]
    doc = dict(sets={'56': [dict(material_id='1', material='wc/t9_corrugated_x', constant='colorTint', value=[0.118, 0.119, 0.13, 1.0])]},
               surfaces=[dict(surface=425, slot=56, centroids=[[round(x, 2) for x in c0]])])
    mapping = dict(models={}, materials={'wc/t9_corrugated_x': 't9_corrugated_x'})
    used, rep = CS.world_apply(root, name, doc, mapping, entries, say=lambda *x: None)
    check(len(used) == 1 and rep['faces_moved'] == 1 and rep['faces_wanted'] == 1 and rep['pieces_changed'] == 1, 'one triangle moved in one piece: %s' % json.dumps({k: rep[k] for k in ('faces_moved', 'faces_wanted', 'pieces_changed')}))
    new = next(iter(used))
    check(new.startswith('t9_corrugated_x_cv') and used[new][1]['colorTint'].startswith('0.3'), 'copy %s with the dark tint in sRGB (%s)' % (new, used[new][1].get('colorTint')))
    raw = MC.read_bin(md / 'mp_test_world_a' / 'LOD0.XMODEL_BIN')
    blk = CS._material_block(raw); offs, vidx = CS._face_materials(raw)
    names = [n for _o, _k, n in blk[1]]
    mats = [raw[o] for o in offs]
    check(names == ['t9_corrugated_x', 't9_plaster', new], 'material list + the copy: %s' % names)
    check(mats == [2, 0, 1], 'faces: overridden -> copy, same material elsewhere kept, other material kept (%s)' % mats)
    check(blk[2] == 192 and raw[blk[1][2][0] + 4 + len(MC._padded(new)):][:192] == bytes(range(192)), 'the copy record carries the base record data')
    check(siege.bin_positions(raw).shape == (9, 3), 'vertices read back')
    check(MC.read_bin(md / 'mp_test_world_b' / 'LOD0.XMODEL_BIN') == raw0, 'a piece without the material is untouched')
    used2, rep2 = CS.world_apply(root, name, doc, mapping, entries, say=lambda *x: None)
    raw2 = MC.read_bin(md / 'mp_test_world_a' / 'LOD0.XMODEL_BIN')
    check(len(CS._material_block(raw2)[1]) == 3, 'run again: the copy is reused, not added twice')
print('%d bad' % bad)
sys.exit(1 if bad else 0)
