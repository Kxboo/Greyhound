r"""(2026-12-13) Model UVs that are not numbers are repaired before they reach the linker.

mp_drive's link stopped on p9_rm_drv_projector_vintage: 377 tangent asserts (buildmds.cpp:2729..2733) because 4 of its 5 levels had UVs that
were NaN (LOD3: 13,860 corners). uv_repair gives such a corner its triangle's good UVs (0 0 when none is good) and changes nothing else.
Here: a hand-made XMODEL_BIN face list (one triangle with a broken corner, one all broken, one good), and the LZ4 file round trip.
    <Greyhound>\tools\runtime\python.exe -I tests\check_uv_repair_20261213.py
"""
import math
import shutil
import struct
import sys
import tempfile
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN))
from cwbo3 import uv_repair as U, material_conflicts as MC, patch          # noqa: E402

ok = bad = 0


def check(what, cond, detail=''):
    global ok, bad
    print(('ok   ' if cond else 'BAD  ') + what + ('' if cond else '   ' + str(detail)[:300]))
    ok, bad = ok + bool(cond), bad + (not cond)


def corner(vi, u, v):
    return (b'\x03\x8f' + struct.pack('<H', vi) + b'\xec\x89' + struct.pack('<3h', 0, 0, 32767) + b'\xd8\x6d\x00\x00' + b'\xff\xff\xff\xff'
            + b'\xd4\x1a' + struct.pack('<H', 1) + struct.pack('<2f', u, v))


nan = float('nan')
faces = [[(0, 0.25, 0.5), (1, nan, nan), (2, 0.75, 0.5)],
         [(0, nan, nan), (1, float('inf'), 0.0), (2, nan, 1.0)],
         [(0, 0.1, 0.2), (1, 0.3, 0.4), (2, 0.5, 0.6)]]
raw = b'HEADER--' + U.NUMFACES + b'\x01\x00\x00\x00\xff\xff' + U.NUMFACES + struct.pack('<I', len(faces)) + b''.join(b'\x2f\x56\x00\x00' + b''.join(corner(*c) for c in f) for f in faces) + b'TAIL'
new, n = U.repair(raw)
check('3 + 3 broken corners are repaired', n == 4, n)
tris = U._uv_records(new)
uv = lambda t, c: struct.unpack_from('<2f', new, tris[t][c][0])          # noqa: E731
check('   a broken corner gets the mean of its triangle\'s good corners (0.5 0.5)', uv(0, 1) == (0.5, 0.5), uv(0, 1))
check('   a triangle with no good corner gets 0 0', all(uv(1, c) == (0.0, 0.0) for c in range(3)), [uv(1, c) for c in range(3)])
check('   good corners are not touched', uv(0, 0) == (0.25, 0.5) and all(math.isclose(a, b, rel_tol=1e-6) for a, b in zip(uv(2, 2), (0.5, 0.6))))
check('   the length and everything outside the UVs is unchanged', len(new) == len(raw) and new[:8] == raw[:8] and new[-4:] == raw[-4:])
check('   a second pass finds nothing', U.repair(new)[1] == 0)
try:
    U._uv_records(b'x' + U.NUMFACES + struct.pack('<I', 1) + b'\x11\x22\x00\x00')
    check('an unknown face layout is refused, not guessed', False)
except ValueError:
    check('an unknown face layout is refused, not guessed', True)

tmp = Path(tempfile.mkdtemp(prefix='cw_uv_'))
try:
    f = tmp / 'model' / 'LOD0.xmodel_bin'
    f.parent.mkdir()
    MC.write_bin(f, raw)
    g = tmp / 'model' / 'LOD1.xmodel_bin'
    MC.write_bin(g, new)
    before_g = g.read_bytes()
    said = []
    done = U.repair_tree(tmp, said.append, backup_dir=tmp / 'backup')
    check('repair_tree repairs the broken file only, and says so', list(done) == [str(Path('model') / 'LOD0.xmodel_bin')] and said, (done, said))
    check('   the repaired file reads back with numbers only', U.repair(MC.read_bin(f))[1] == 0)
    check('   the original is kept in the backup', (tmp / 'backup' / 'model' / 'LOD0.xmodel_bin').is_file())
    check('   the good file is not rewritten', g.read_bytes() == before_g)
finally:
    shutil.rmtree(tmp, ignore_errors=True)
check('"uvs" is a patch step', 'uvs' in patch.STEPS)
print('%d ok, %d bad' % (ok, bad))
sys.exit(1 if bad else 0)
