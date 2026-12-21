"""2026-12-06: vehicles posed by their map entry (br.<bone> / bt.<bone> keys on vehicleassembly entities, e.g. Nuketown's semi trailer
with its side doors open and tailgate dropped). THE RULE: a key turns the bone RELATIVE TO ITS PARENT about its own origin
(rotation' = key x rest). Checked on the real trailer (research\\vehicle_poses_20261206): in the bone's own frame the right-hand doors,
whose bones are mirrored twice, swing INTO the trailer. Here: a door hinge mirrored twice (180 about X at the hinge and at the door), a
vertex 5 units along the door, key yaw 90: the parent-frame rule puts it at (0, 5, 0); the bone-frame rule would give (0, 15, 0).
Also: key parsing, hashed bone names, and that a static / vista vehicle the static list already places is not placed twice."""
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cwbo3 import vehicle_poses as vp  # noqa: E402
from cwbo3 import vehicles  # noqa: E402

ok = True


def check(cond, what):
    global ok
    print(('ok   ' if cond else 'FAIL ') + what)
    ok = ok and cond


def rx180():
    return np.diag([1.0, -1.0, -1.0])


M1 = np.eye(4); M1[:3, :3] = rx180(); M1[:3, 3] = [0, 10, 0]          # the hinge, mirrored
M2 = np.eye(4); M2[:3, 3] = [0, 10, 0]          # the door: mirrored again = world axes again
W = [np.eye(4), M1, M2]
S, matched, unmatched = vp.skin_matrices(['tag_origin', 'tag_hinge', 'tag_door_d0'], [-1, 0, 1], W, {'tag_door_d0': {'r': (0, 90, 0), 't': None}})
v = S[2] @ np.array([5.0, 10.0, 0.0, 1.0])
check(np.allclose(v[:3], [0, 5, 0], atol=1e-6), 'mirrored door, key yaw 90: vertex at (0, 5, 0) (parent-frame rule), got %s' % np.round(v[:3], 4))
check(matched == {'tag_door_d0': 2} and not unmatched, 'the key found its bone')
keys = vp.pose_keys({'br.tag_door_left_back_d0': '0.000000 175.000000 0.000000', 'bt.tag_wheel_front_left': '-6 0 0', 'origin': '1 2 3'})
check(keys == {'tag_door_left_back_d0': {'r': (0.0, 175.0, 0.0), 't': None}, 'tag_wheel_front_left': {'r': None, 't': (-6.0, 0.0, 0.0)}}, 'br. / bt. keys parsed, other keys ignored')
check(vp.find_bone(['tag_origin', 'xstring_%x' % vp.fnv60('tag_windshield_fold_animate')], 'tag_windshield_fold_animate') == 1, 'a hashed bone name is matched by its fnv1a-60 hash')
spots = np.array([[179.59, 110.55, -68.75]])
check(vehicles.already_static({'role': 'static', 'origin': [180, 111, -69]}, spots), 'a static vehicle the static list already places counts as placed')
check(not vehicles.already_static({'role': 'dest', 'origin': [180, 111, -69]}, spots), 'a dest vehicle (spawned by the game) is never skipped')
check(not vehicles.already_static({'role': 'static', 'origin': [900, 111, -69]}, spots), 'a static vehicle with no static model on its spot is not skipped')
src = (Path(__file__).resolve().parents[1] / 'cwbo3' / 'mapexport.py').read_text(encoding='utf8')
check('vehicle_poses.apply(final, name, cache, say)' in src, 'new map exports run the pose step')
from cwbo3 import patch  # noqa: E402
check('vehicle_poses' in patch.STEPS, "patch step 'vehicle_poses' exists")
sys.exit(0 if ok else 1)
