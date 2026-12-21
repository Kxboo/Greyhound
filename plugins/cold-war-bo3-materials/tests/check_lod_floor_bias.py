"""2026-12-05: Cold War's size floor fixed with LODBiasPercent (models.py "LOD distances"), checked on REAL numbers from zm_miami.ff (linked
12-04 6 pm, read back 12-05): the linker's thresholds of two models and the biases that were linked for them (+0x44 = 3444.31 = 2^11.75 for the
clover, 724.08 = 2^9.5 for the potted plant). Cold War's far distances are rebuilt from BO3's thresholds (both follow the triangle rule; the
coarsest is Cold War's size floor, its cut). Also: a model whose last level BO3 already draws far enough gets NO bias (the old x1.3 guess
flagged 78 such models on zm_express), and CWBO3_LOD_FLOOR=off only flags."""
import math
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cwbo3 import models as M

K = 134362.0          # BO3: a level is drawn while dist^2 <= K x threshold x 2^-b


def case(thr_coarsest_first, tris, scale, cw_cut):
    thr = list(reversed(thr_coarsest_first))          # most detailed first, as the export's levels
    factor = scale / M.CW_DEFAULT_SCALE
    far = [math.sqrt(K * t * factor) for t in thr]
    far[-1] = cw_cut          # the coarsest slot carries Cold War's size floor
    n = len(far)
    rec = dict(lod_scale=scale, slots=[dict(slot=n - 1 - k, far_distance=far[k], faces=tris[k], file_lod=k) for k in range(n)])
    return M.cut_check([(k, tris[k]) for k in range(n)], rec)


checks = []
out, flags = case([1.45444, 1.2008, 0.980109, 0.908115, 0.780431, 0.573798, 0.439387, 0.31119], [1748, 1238, 948, 697, 599, 555, 453, 374], 0.420448, 25027.9)
checks.append(('clover: BO3 cut without the fix = the fastfile\'s 442.1', abs(out.get('bo3_cut_without_fix', 0) - 442.1) < 0.5))
checks.append(('clover: LODBiasPercent -11.75, as linked (2^11.75 = 3444.31)', out.get('lod_bias') == -11.75 and any(f.startswith(M.LOD_FLOOR_FIXED) for f in flags)))
checks.append(('clover: the cut reaches Cold War\'s 25,028', out.get('bo3_cut', 0) >= 25027.9))
out, flags = case([3.94811, 3.65935, 3.14136, 2.2246, 1.51783, 1.07577, 0.561713, 0.413685], [6652, 4899, 2558, 1813, 1237, 876, 752, 697], 2.0, 18764.6)
checks.append(('potted plant (Cold War LOD scale 2.0): LODBiasPercent -9.5, as linked (2^9.5 = 724.08)', out.get('lod_bias') == -9.5))
# a last level with very few triangles: BO3's own rule already reaches the floor -> nothing to fix, no flag
out, flags = case([2.0, 0.15, 0.1], [400, 200, 15], 0.420448, math.sqrt(K * 2.0))
checks.append(('few-triangle last level: no bias, no flag', not flags and not out.get('lod_bias')))
os.environ['CWBO3_LOD_FLOOR'] = 'off'
out, flags = case([1.45444, 1.2008, 0.980109, 0.908115, 0.780431, 0.573798, 0.439387, 0.31119], [1748, 1238, 948, 697, 599, 555, 453, 374], 0.420448, 25027.9)
checks.append(('CWBO3_LOD_FLOOR=off: flagged CUT EARLY at 442, no bias', any(f.startswith(M.CUT_EARLY) for f in flags) and not out.get('lod_bias') and abs(out.get('bo3_cut', 0) - 442.1) < 0.5))
del os.environ['CWBO3_LOD_FLOOR']
for n, ok in checks:
    print('%s %s' % ('ok  ' if ok else 'FAIL', n))
if not all(ok for _, ok in checks):
    sys.exit(1)
print('all ok')
