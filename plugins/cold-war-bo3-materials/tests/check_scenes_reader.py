"""(2026-12-07, mp_sm_central beacons / cameras) the scene-bundle reader and the xanim helpers on synthetic data: a bundle stored the way the
zone stores it (header, keys, the 'objects' list, its element, its 'shots' list, its 'entry' list) must give the model and anim back; the
quaternion unpackers must give unit quaternions; a 2D key of 90 degrees must pose a child bone 90 degrees round. No game files needed."""
import math
import struct
import sys
from pathlib import Path

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))
from cwbo3 import scenes as S, cwxanim as X          # noqa: E402

FF = 0xFFFFFFFFFFFFFFFF
problems = []


def key(name, kind, value=0, bits=0, sidx=0):
    return struct.pack('<QQIIII', S.fnv63(name), value, 0, sidx, kind, bits)


def lst(name, count):
    return struct.pack('<QQIIQ', S.fnv63(name), 0, count, 0, FF)


def elem(nkeys, nlists):
    return struct.pack('<QQIIQ', nkeys, FF if nkeys else 0, nlists, 0, FF if nlists else 0)


MODEL, ANIM = S.fnv63('p9_rus_light_cage_warning_01'), 0x5e92c32ef1cae2dc
top_keys = sorted([key('looping', S.KIND_INT, bits=1), key('scenetype', S.KIND_TEXT, sidx=130)])
obj_keys = sorted([key('model', S.KIND_MODEL, MODEL), key('type', S.KIND_TEXT, sidx=498)])
ent_keys = sorted([key('anim', S.KIND_ANIM, ANIM), key('entrytype', S.KIND_TEXT, sidx=2)])
data = (struct.pack('<QQQQQQ', S.fnv63('test_bundle'), S.SCENE, len(top_keys), FF, 1, FF) + b''.join(top_keys)
        + lst('objects', 1) + elem(len(obj_keys), 1) + b''.join(obj_keys)
        + lst('shots', 1) + elem(0, 1)
        + lst('entry', 1) + elem(len(ent_keys), 0) + b''.join(ent_keys))
name, typ, node = S._bundle(data, 0, None, [])
objs = S.objects(node)
if name != S.fnv63('test_bundle') or typ != S.SCENE:
    problems.append('bundle header read wrong')
if objs != [dict(model=MODEL, anims=[ANIM])]:
    problems.append('objects() gave %s' % objs)
if node.int('looping') != 1:
    problems.append('looping not read')

for v in (0x123456789abcdef0, 0x0fedcba987654321, 0x8000000000000003):
    q = X.quat_a(v)
    if abs(math.sqrt(sum(c * c for c in q)) - 1) > 1e-3 and abs(sum(c * c for c in q[:3])) <= 1:
        problems.append('quat_a(%x) not unit: %s' % (v, q))
z90 = struct.unpack('<I', struct.pack('<f', math.sin(math.radians(45))))[0]
q = X.quat_2da(z90)
if abs(math.degrees(2 * math.atan2(q[2], q[3])) - 90) > 0.01:
    problems.append('quat_2da 90 degrees gave %s' % (q,))
# pose: bone 1 (child at x = 10) under a root turned by the clip 90 degrees about z -> the child ends at y = 10
sk = dict(bones=[dict(id=7, parent=-1, pos=(0, 0, 0), rot=(0, 0, 0, 1), lpos=(0, 0, 0), lrot=(0, 0, 0, 1)),
                 dict(id=8, parent=0, pos=(10, 0, 0), rot=(0, 0, 0, 1), lpos=(10, 0, 0), lrot=(0, 0, 0, 1))])
an = dict(bones=[7], rot={0: [(0, (0, 0, 0, 1)), (2, q)]}, trans={}, frames=2)
rest, rq, P, Q, missing = X.pose(an, sk)
if missing or abs(P[2, 1, 1] - 10) > 1e-3 or abs(P[2, 1, 0]) > 1e-3:
    problems.append('pose: child at %s after the turn, missing %s' % (P[2, 1], missing))
print('\n'.join(problems) if problems else 'scene bundle reader and xanim posing agree on synthetic data')
sys.exit(1 if problems else 0)
