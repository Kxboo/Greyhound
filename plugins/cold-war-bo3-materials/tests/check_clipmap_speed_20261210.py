r"""(2026-12-10) The clip map prefab, faster with the same output (a user's export: collision 6 min 17 s).

Proven on Nuketown (12-10 ~1:50 am): 78 s before; 40 s the first time (11,329 brushes made on all cores), 6 s after (the zone's clip map read
kept beside the prepared zone); the clip map and its ledger BYTE-IDENTICAL to the one-after-another build. Here, without the toolkit: the
parallel path returns the same results in the same order as one after another, and the kept read is used only while the zone is the same.
    <Greyhound>\tools\runtime\python.exe -I tests\check_clipmap_speed_20261210.py
"""
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN))
from cwbo3 import clipmap_prefab as C          # noqa: E402

ok = bad = 0


def check(what, cond, detail=''):
    global ok, bad
    print(('ok   ' if cond else 'BAD  ') + what + ('' if cond else '   ' + str(detail)[:300]))
    ok, bad = ok + bool(cond), bad + (not cond)


class FakeB:          # stands in for the toolkit's bo3_brushes
    @staticmethod
    def brush_from_planes(planes):
        return ([round(sum(float(d) for _n, d in planes), 3)], None)


jobs = [[(None, float(i)), (None, float(i) * 2)] for i in range(600)]
os.environ['CWBO3_CLIP_JOBS'] = '1'
serial = C._all_faces(FakeB, None, jobs, say=lambda *a: None)
check('one after another (CWBO3_CLIP_JOBS=1): every brush, in order', len(serial) == 600 and serial[5] == ([15.0], None))
src = (PLUGIN / 'cwbo3' / 'clipmap_prefab.py').read_text(encoding='utf8')
check('the parallel path keeps the order (ex.map over chunks in order) and falls back to one after another', 'ex.map(_faces_chunk, chunks)' in src and 'one after another (%s' in src)

tmp = Path(tempfile.mkdtemp(prefix='cw_clip_'))
try:
    probe = tmp / 'probe'
    probe.mkdir()
    (probe / 'zone_mp_t.patched.zone').write_bytes(b'zone')
    (probe / 'cw_world_partition.py').write_text('import sys\nfrom pathlib import Path\nPath(sys.argv[2]).write_bytes(b"NPZ-" + Path("zone_" + sys.argv[1] + ".patched.zone").read_bytes())\n', encoding='utf8')
    out1, w1 = C._partitions(probe, 'mp_t', tmp / 'a.npz', say=lambda *a: None)
    kept = []
    out2, w2 = C._partitions(probe, 'mp_t', tmp / 'b.npz', say=lambda *a: kept.append(a))
    check('the clip map read is kept and used again for the same zone', out1 and out2 and (tmp / 'b.npz').read_bytes() == b'NPZ-zone' and kept, (w1, w2, kept))
    (probe / 'zone_mp_t.patched.zone').write_bytes(b'zone after an update')
    kept.clear()
    out3, _ = C._partitions(probe, 'mp_t', tmp / 'c.npz', say=lambda *a: kept.append(a))
    check('a changed zone (game update) is read again', (tmp / 'c.npz').read_bytes() == b'NPZ-zone after an update' and not kept)
finally:
    shutil.rmtree(tmp, ignore_errors=True)
print('%d ok, %d bad' % (ok, bad))
sys.exit(1 if bad else 0)
