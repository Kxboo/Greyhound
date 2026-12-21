"""(2026-12-16, the user: Amsterdam's export sat 20+ minutes on one silent line, "make the code better for that part with the same results and
make it clear") uv_repair.repair checks the common face layout in ONE read of all corners; only triangles with a broken corner go through the
per-triangle arithmetic it had before, so the bytes are the same (real files: research\\uv_check_speed_20261216, 600 of 600 the same, 11x faster).
Here: the fast read and the face-by-face walk give the same bytes; a layout the fast read does not take (a long vertex tag) still goes the old way;
the passes say what they do (a start line, a line a minute, the time at the end)."""
import struct
import sys
import tempfile
from pathlib import Path

PLUG = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUG))
from cwbo3 import uv_repair as U, material_conflicts as MC  # noqa: E402

bad = 0


def ok(cond, what):
    global bad
    print(('ok   ' if cond else 'BAD  ') + what)
    bad += 0 if cond else 1


def corner(vi, u, v, long_tag=False):
    vt = (b'\x97\xb0\x00\x00' + struct.pack('<I', vi)) if long_tag else (b'\x03\x8f' + struct.pack('<H', vi))
    return (vt + b'\xec\x89' + struct.pack('<3h', 0, 0, 32767) + b'\xd8\x6d\x00\x00' + b'\xff\xff\xff\xff'
            + b'\xd4\x1a' + struct.pack('<H', 1) + struct.pack('<2f', u, v))


def model(faces, long_tag=False):
    return (b'HEADER--' + U.NUMFACES + b'\x01\x00\x00\x00\xff\xff' + U.NUMFACES + struct.pack('<I', len(faces)) +
            b''.join(b'\x2f\x56\x00\x00' + b''.join(corner(*c, long_tag=long_tag) for c in f) for f in faces) + b'TAIL')


nan, inf = float('nan'), float('inf')
faces = [[(0, 0.25, 0.5), (1, nan, nan), (2, 0.75, 0.5)], [(0, nan, nan), (1, inf, 0.0), (2, nan, 1.0)], [(0, 0.1, 0.2), (1, 0.3, 0.4), (2, 0.5, 0.6)],
         [(3, 1e9, -2.5), (4, -inf, 3.0), (5, 0.125, nan)]]
raw = model(faces)
ok(U._fast_faces(raw, U._face_list(raw)) is not None, 'the common layout is read in one go')
fast = U.repair(raw)
keep = U._fast_faces
U._fast_faces = lambda r, j: None          # the face-by-face walk, as before 12-16
slow = U.repair(raw)
U._fast_faces = keep
ok(fast == slow and fast[1] == 6, 'one read and the face-by-face walk give the same bytes and count (%d corners repaired)' % fast[1])
ok(U.repair(model([f[2:] + f[:2] for f in faces[2:3]]))[1] == 0 and U.repair(model(faces[2:3]))[0] == model(faces[2:3]), 'a good file comes back as it was')
lraw = model(faces, long_tag=True)
ok(U._fast_faces(lraw, U._face_list(lraw)) is None and U.repair(lraw)[1] == 6, 'a long vertex tag is not taken by the one read: the old walk repairs it')
ok(U.repair(b'no faces here')[1] == 0, 'a file with no face list is left alone')

tmp = Path(tempfile.mkdtemp(prefix='cw_uvfast_'))
for i, r in enumerate((raw, model(faces[2:3]), lraw)):
    f = tmp / ('m%d' % i) / 'LOD0.xmodel_bin'
    f.parent.mkdir()
    MC.write_bin(f, r)
said = []
U._Progress.__init__.__defaults__ = (0.0,)          # a line every file here (a minute in an export)
got = U.repair_tree(tmp, say=said.append)
ok(len(got) == 2, 'repair_tree: the two broken files repaired (%s)' % sorted(got))
ok(said[0].startswith('UV check: 3 model files'), 'it says what it is about to do first: %s' % said[0][:60])
ok(any('of 3 model files' in s for s in said), 'and how far it is while it runs')
ok(any(s.startswith('UV check: 3 model files read in') for s in said), 'and the time at the end')
said.clear()
U.recentre_tree(tmp, {}, say=said.append)
ok(any('files read in' in s for s in said) and any('UV precision (half floats): ' in s and 'of 3 model files' in s for s in said),
   'the half-float pass says how far it is and its time too')
print('%d bad' % bad)
sys.exit(1 if bad else 0)
