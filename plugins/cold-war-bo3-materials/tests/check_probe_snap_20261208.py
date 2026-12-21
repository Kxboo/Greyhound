"""2026-12-08 (KGB: light leaking from a ceiling was a probe whose box went through the ceiling slab): probe_snap moves a probe box face onto
the room's surface only in the edge case (one flat surface, a small overshoot, the box keeps 80%), never a child box, never where a child joins.
A synthetic room: floor z 0, ceiling z 136, slab top 148; walls at x +-100."""
import sys
import tempfile
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cwbo3 import probe_snap as S          # noqa: E402


def quad(a, b, c, d):
    return [a, b, c], [a, c, d]


def room_npz(path):
    V, T = [], []

    def add(pts):
        for tri in quad(*pts):
            T.append([len(V), len(V) + 1, len(V) + 2])
            V.extend(tri)
    big = 400
    add([(-big, -big, 0), (big, -big, 0), (big, big, 0), (-big, big, 0)])          # floor
    add([(-big, -big, 136), (big, -big, 136), (big, big, 136), (-big, big, 136)])          # ceiling
    add([(-big, -big, 148), (big, -big, 148), (big, big, 148), (-big, big, 148)])          # slab top
    add([(100, -big, 0), (100, big, 0), (100, big, 200), (100, -big, 200)])          # wall +x
    add([(-100, -big, 0), (-100, big, 0), (-100, big, 200), (-100, -big, 200)])          # wall -x
    np.savez(path, vertices=np.array(V, np.float32), triangles=np.array(T, np.uint32))


ENT = '''// entity %d
{
"classname" "reflection_probe"
"origin" "%s"
"size_min" "%s"
"size_max" "%s"
%s}
'''


def test_snap():
    with tempfile.TemporaryDirectory() as d:
        npz = Path(d) / 'room.npz'
        room_npz(npz)
        pf = Path(d) / 'p.map'
        pf.write_text('iwmap 4\n' + ENT % (1, '0 0 72', '100 100 72', '100 100 76', '"targetname" "cw_probe_1"\n')          # top 148: slab overshoot 12
                      + ENT % (2, '0 0 72', '10 4 72', '10 4 76', '"target" "cw_probe_1"\n')          # a child: left
                      + ENT % (3, '0 0 72', '130 100 72', '130 100 40', '')          # walls overshoot 30: more than MAX_GAP, left
                      + ENT % (4, '50 0 72', '2 41 72', '14 41 -24', '"subtract" "1"\n"target" "cw_probe_1"\n'), encoding='utf8')
        out = Path(d) / 'o.map'
        rep = S.snap_prefab(pf, out, npz, say=lambda s: None)
        t = out.read_text(encoding='utf8')
    ch = {c['probe']: c for c in rep['changes']}
    assert rep['faces_moved'] == 1, rep
    assert '"size_max" "100 100 64"' in t, t          # probe 1: top 148 -> 136
    assert '"size_min" "10 4 72"' in t and '"size_max" "10 4 76"' in t          # the child as it was
    assert '"size_min" "130 100 72"' in t          # probe 3 as it was
    assert rep['recentred'] == 1 and '"origin" "56 0 24"' in t and '"size_max" "8 41 24"' in t, t          # the subtract box: the same box (x 48..64, z 0..48), centred


if __name__ == '__main__':
    test_snap()
    print('probe snap (edge cases only): ok')
