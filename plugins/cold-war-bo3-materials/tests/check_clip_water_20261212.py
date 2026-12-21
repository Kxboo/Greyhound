r"""(2026-12-12) Cold War's swim water becomes BO3 swim water: clip_water brushes + an underwater pbg_box each.

Cold War marks water as clip-map brushes of contents 0x20 (Raid: its pool in two brushes and the round jacuzzi, 3 brushes of exactly 0x20).
Before, the clip map left them out ("blocks nothing a BO3 clip stands for"), so no Cold War pool was swimmable. Now each is a clip_water brush
(BO3's own, art_assets\t6_legacy\texture_assets\clip.gdt) in the layer "<map> clip map/water (swim)", with the underwater box Treyarch uses for
zm_advanced's pool (map_source\zm\zm_advanced.map: its pbg_box has the water brush's x / y, bottom to top).
    <Greyhound>\tools\runtime\python.exe -I tests\check_clip_water_20261212.py
"""
import inspect
import re
import sys
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN))
from cwbo3 import clipmap_prefab as C, patch          # noqa: E402

ok = bad = 0


def check(what, cond, detail=''):
    global ok, bad
    print(('ok   ' if cond else 'BAD  ') + what + ('' if cond else '   ' + str(detail)[:400]))
    ok, bad = ok + bool(cond), bad + (not cond)


def box_planes(lo, hi, extra=()):
    return [((1, 0, 0), hi[0]), ((-1, 0, 0), -lo[0]), ((0, 1, 0), hi[1]), ((0, -1, 0), -lo[1]), ((0, 0, 1), hi[2]), ((0, 0, -1), -lo[2])] + list(extra)


# Raid's pool (brush 3970) as Cold War stores it: its bounds box, plus a sloped plane that does not cut it
lo, hi = C.axis_bounds(box_planes([1392, 4224, -112], [2344, 4816, -8], [((0.7071, 0.7071, 0), 99999)]))
check('a water brush\'s bounds come from its own box planes', [round(x) for x in lo] == [1392, 4224, -112] and [round(x) for x in hi] == [2344, 4816, -8], (lo, hi))
# a brush without all six axis planes: corners of its planes (a wedge)
lo2, hi2 = C.axis_bounds([((0, 0, -1), 0), ((1, 0, 0), 10), ((-1, 0, 0), 0), ((0, 1, 0), 10), ((0, -1, 0), 0), ((0.7071, 0, 0.7071), 7.071)])
check('   a brush without a top plane: its corners give the bounds (top 10)', abs(hi2[2] - 10) < 1e-3 and abs(lo2[2]) < 1e-3, (lo2, hi2))

check('contents 0x20 is the water bit', C.WATER == 0x20)
src = inspect.getsource(C.make)
check('the clip map makes water brushes clip_water (not left out)', "if contents & WATER and not contents & 0x1:" in src and "'clip_water'" in src)
check('   in their own layer, every one with a box', "layer = L_WATER" in src and "water.append(axis_bounds(planes))" in src and 'water_boxes_text(water' in src)

# Treyarch's pool, zm_advanced.map: clip_water x 632 .. 1280, y -1280 .. -376, z 936 .. 1020; its box origin 958 -832 960,
# size_min 326 448 24, size_max 322 456 48 -> x 632 .. 1280, y -1280 .. -376 (the brush's), z 936 .. 1008
t = C.water_boxes_text([([632, -1280, 936], [1280, -376, 1008])], 'mp_test clip map/water (swim)', 1)
kv = dict(re.findall(r'^"([^"]+)" "([^"]*)"', t, re.M))
o = [float(x) for x in kv['origin'].split()]
smin = [float(x) for x in kv['size_min'].split()]
smax = [float(x) for x in kv['size_max'].split()]
check('the box covers the water like Treyarch\'s (x 632 .. 1280, y -1280 .. -376)', [o[a] - smin[a] for a in range(3)] == [632, -1280, 936] and [o[a] + smax[a] for a in range(3)] == [1280, -376, 1008], (o, smin, smax))
check('   with Treyarch\'s underwater settings', kv.get('classname') == 'pbg_box' and kv.get('USE_UNDERWATER') == '1' and kv.get('bloom_lvi') == 'mp_freerun_04_water'
      and kv.get('underwater_absorptionRGB') == '0.5 0.032 0.011' and kv.get('spawnflags') == '106751' and all(kv.get('LIGHTSTATE_%d' % n) == '1' for n in (1, 2, 3, 4)), kv)
check('   in the water layer, numbered after the worldspawn', t.startswith('// entity 1\n{') and 'layer "000_Global/mp_test clip map/water (swim)"' in t)
check('no water, no boxes', C.water_boxes_text([], 'x', 1) == '')
check('"clipmap" is a patch step that prepares the game files', 'clipmap' in patch.STEPS and 'clipmap' in patch.GAME_FILE_STEPS)

# Raid's real clip map, when this PC has it read (the offline toolkit's cache): its 3 water brushes are found and become clip_water
try:
    from cwbo3 import collision
    import numpy as np
    probe = collision.probe_folder()
    f = Path(probe) / 'clipmap_cache' / 'mp_raid_rm_all_partitions.npz' if probe else None
except Exception:          # noqa: BLE001
    f = None
if f and f.is_file():
    d = np.load(f)
    BPf, BPm, BPp = d['brush_plane_first'], d['brush_plane_material'], d['brush_partition']
    n = sum(1 for i in range(len(BPf)) if (int(BPm[int(BPf[i])]) >> 10) & C.WATER and not (int(BPm[int(BPf[i])]) >> 10) & 1 and not int(BPp[i]))
    check('Raid (this PC\'s clip map cache): 3 water brushes (the pool in 2 pieces + the jacuzzi)', n == 3, n)
else:
    print('(Raid\'s clip map is not read on this PC: its check is skipped)')
print('%d ok, %d bad' % (ok, bad))
sys.exit(1 if bad else 0)
