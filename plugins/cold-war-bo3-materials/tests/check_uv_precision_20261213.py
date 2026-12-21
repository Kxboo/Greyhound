"""(2026-12-13, Raid's terrace tiles jogged in game, right in Radiant) BO3 keeps model UVs as half floats: uv_repair.recentre moves triangles whose UVs
are 4 or more by whole multiples of the material's period toward 0; only the UV bytes change; a detail scale of 0.5 makes the step 2; small UVs and
other materials are untouched; the export and the patch step run it; the card has the switch."""
import os, struct, sys
from pathlib import Path
import numpy as np
HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
sys.path.append(str(Path(__file__).resolve().parent))          # the tests folder (python -I leaves it out)
from _card_text import card_text  # noqa: E402  (2026-12-21) the Map Kit's own export card
from cwbo3 import uv_repair as U, material_conflicts as MC
bad = 0
def check(ok, what):
    global bad
    print(('ok   ' if ok else 'BAD  ') + what)
    bad += 0 if ok else 1

def tiny(mats, tris):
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
    out += bytes(-len(out) % 4)          # as in the game's files: the material list (A1B2 + count) and its records on 4-byte boundaries
    out += b'\xb2\xa1' + struct.pack('<H', len(mats))
    for i, n in enumerate(mats):
        out += b'\x00\xa7' + struct.pack('<H', i) + MC._padded(n) + bytes(192)
    return bytes(out)

P3 = [(0, 0, 0), (1, 0, 0), (0, 1, 0)]
tris = [(0, P3, [(113.2, 40.1), (113.7, 40.1), (113.2, 40.6)]),       # far, material period 1
        (1, P3, [(57.3, -21.9), (57.8, -21.9), (57.3, -21.4)]),       # far, detail scale 0.5 -> period 2
        (0, P3, [(0.2, 0.3), (0.7, 0.3), (0.2, 0.8)])]                # near 0: untouched
raw = tiny(['t9_rai_ground_marble', 't9_detail_half'], tris)
period = {'t9_rai_ground_marble': 1, 't9_detail_half': U.material_period({'detailScaleX': '0.5', 'detailScaleY': '0.5'})}
check(period['t9_detail_half'] == 2, 'a 0.5 detail scale gives period 2')
check(U.material_period({'materialType': 'cw_lit_extra_dc', 'cg00_x': '0.0125', 'cg00_y': '0.0125'}) == 80, 'Cold War detail colour 0.0125 gives period 80')
new, rep = U.recentre(raw, lambda n: period.get(n, 1))
co, mats = U._corner_uv_offsets(new)
uv = np.array([[struct.unpack_from('<2f', new, int(o)) for o in row] for row in co])
check(rep['moved'] == 2 and len(new) == len(raw), 'two far triangles moved, size kept (%s)' % rep)
check(np.abs(uv[:2]).max() < 2.5, 'far UVs now near 0 (max %.2f)' % np.abs(uv[:2]).max())
d0 = np.array(tris[0][2]) - uv[0]; d1 = np.array(tris[1][2]) - uv[1]
check(np.allclose(d0, np.round(d0), atol=1e-3) and np.allclose(d1 / 2, np.round(d1 / 2), atol=1e-3), 'moved by whole repeats (period 1) and by even repeats (period 2)')
check(np.allclose(uv[2], tris[2][2], atol=1e-6), 'a triangle near 0 is untouched')
diff = [i for i in range(len(raw)) if raw[i] != new[i]]
uvbytes = {int(o) + k for row in co[:2] for o in row for k in range(8)}
check(set(diff) <= uvbytes, 'only UV bytes changed')
new2, rep2 = U.recentre(new, lambda n: period.get(n, 1))
check(new2 == new and rep2['moved'] == 0, 'run again: nothing to move')
# (2026-12-13, the user: "ensure that's true for future exports no matter what world piece") three guards, each must stay
for f, what in (('mapexport.py', 'the map export, after its last model-writing step'), ('patch.py', 'the end of every model-writing patch'),
                ('package.py', 'package.build: every package (world, splines, terrain, live, the map parts)')):
    src_ = (HERE / 'cwbo3' / f).read_text(encoding='utf8')
    # (2026-12-16) both checks now run as ONE read of each file (uv_repair.check_tree = repair_tree then recentre_tree)
    check('uv_repair.check_tree(' in src_ or ('uv_repair.recentre_tree(' in src_ and 'uv_repair.repair_tree(' in src_),
          'runs in %s (UVs that are not numbers repaired too: Hybs, linker tangent asserts)' % what)
from cwbo3 import patch as PT
check(all(s not in PT.NO_MODEL_STEPS for s in ('lods', 'vehicle_poses', 'sea', 'siege', 'scenes', 'clutter', 'terrain', 'attached', 'colour_sets', 'uvs')),
      'every model-writing patch step triggers the pass')
app = card_text()
check(bool(app) and '"CWBO3_UV_PRECISION"' in app, 'card switch')
print('%d bad' % bad)
sys.exit(1 if bad else 0)
