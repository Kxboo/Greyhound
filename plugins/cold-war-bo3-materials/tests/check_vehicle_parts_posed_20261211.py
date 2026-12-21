r"""(2026-12-11) Nuketown's semi: the cab_graffiti overlay's yellow wheel paint sat half inside the tyre. Cold War's keys turn the wheel
steer / spin bones; the posed overlay followed them, the wheel models (own placements on those bones) stayed in the resting pose.
vehicle_poses.pose_parts poses every part hung on a moved bone, once (marked "cw_posed").
    <Greyhound>\tools\runtime\python.exe -I tests\check_vehicle_parts_posed_20261211.py
"""
import sys
from pathlib import Path
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cwbo3 import vehicle_poses as VP          # noqa: E402

ok = bad = 0


def check(what, cond, detail=''):
    global ok, bad
    print(('ok   ' if cond else 'BAD  ') + what + ('' if cond else '   ' + str(detail)[:300]))
    ok, bad = ok + bool(cond), bad + (not cond)


def T(x, y, z):
    m = np.eye(4); m[:3, 3] = (x, y, z); return m


# tag_origin -> wheel (100, 40, 0) -> steer (100, 40, 24) -> wheel_d0 (100, 40, 24)
sk = dict(names=['tag_origin', 'tag_wheel_fl', 'tag_wheel_fl_steer_d0', 'tag_wheel_fl_d0'], parents=[-1, 0, 1, 2],
          W=[T(0, 0, 0), T(100, 40, 0), T(100, 40, 24), T(100, 40, 24)])
keys = {'tag_wheel_fl_steer_d0': {'r': (0.0, 90.0, 0.0), 't': None}}
text = ('// entity 1\n{\n"classname" "misc_model"\n"model" "wheel"\n"origin" "100 40 24"\n"angles" "0 0 0"\n}\n'
        '// entity 2\n{\n"classname" "misc_model"\n"model" "far_prop"\n"origin" "0 0 0"\n"angles" "0 0 0"\n}\n')
new, done = VP.pose_parts(text, [0, 0, 0], [0, 0, 0], sk, keys)
check('the wheel on the steered bone is posed', len(done) == 1 and done[0][0] == 'wheel', done)
check('it keeps its spot (turned about its own bone)', '"origin" "100.0000 40.0000 24.0000"' in new, new)
check('it is turned 90 degrees (yaw)', '"angles" "0 90 0"' in new, new)
check('a part on an unposed bone is left alone', '"model" "far_prop"\n"origin" "0 0 0"' in new)
check('posed parts are marked', '"cw_posed"' in new)
new2, done2 = VP.pose_parts(new, [0, 0, 0], [0, 0, 0], sk, keys)
check('a second run poses nothing again', not done2 and new2 == new, done2)
src = (Path(VP.__file__)).read_text(encoding='utf8')
check('the export pose step calls pose_parts', 'text_new, done = pose_parts(' in src)
print('%d ok, %d bad' % (ok, bad))
sys.exit(1 if bad else 0)
