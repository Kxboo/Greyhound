"""2026-12-05 / 12-06: Cold War's sun record holds a COMPASS-LIKE DIRECTION (+0x00) and the sun's HEIGHT (+0x04), not BO3's pitch / yaw (sky.py
"SUN DIRECTION"). 12-06, checked in game: +0x00 is the direction the light TRAVELS, the sun is toward +0x00 + 180. The user in Nuketown saw
the sun at compass 220; BO3's compass.gsc: north = (cos northyaw, sin northyaw), headings clockwise, so map yaw = northyaw - heading =
90 - 220 = 230; Nuketown's record says 50 = 230 - 180. Express (357 / 45; its sky picture's sun 45.4 degrees up in the centre column):
BO3 ssi pitch 135 / yaw 177, the sky turned by skyRotation 267 (toward + 90, BO3's lat-long shader: the centre column faces skyRotation - 90).
CWBO3_SUN_FLIP=0 gives the old reading (toward 357). Also: the reading before 12-05 (pitch 357) put the light travelling UPWARD."""
import math
import os
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cwbo3 import sky


def record(direction, height):
    raw = bytearray(sky.BLOCK0 + 0x824)
    struct.pack_into('<ff', raw, sky.BLOCK0, direction, height)
    struct.pack_into('<3ff', raw, sky.BLOCK0 + 0x10, 1.0, 0.964, 0.8055, 5401.86)
    struct.pack_into('<ff', raw, sky.BLOCK0 + 0x7C, 12.5, 14.5)
    raw[sky.BLOCK0 + 0x28:sky.BLOCK0 + 0x28 + 26] = b'skybox_mp_express_override'
    return sky.states(bytes(raw))[0]


def travel(pitch, yaw):          # IW angles -> forward vector (the direction BO3's ssi light travels)
    a, b = math.radians(pitch), math.radians(yaw)
    return (math.cos(a) * math.cos(b), math.cos(a) * math.sin(b), -math.sin(a))


os.environ.pop('CWBO3_SUN_FLIP', None)
s = record(357.0, 45.0)          # Express, as the game stores it
p, y, toward = sky.sun_direction(s)
f = travel(p, y)
centre_faces = (sky.sky_rotation(toward) - 90.0) % 360.0          # BO3's shader: the picture's centre column faces skyRotation - 90
n = record(50.0, 30.0)          # Nuketown, as the game stores it
pn, yn, tn = sky.sun_direction(n)
heading = (90.0 - tn) % 360.0          # BO3 compass.gsc with Nuketown's northyaw 90
os.environ['CWBO3_SUN_FLIP'] = '0'
po, yo, to = sky.sun_direction(s)
del os.environ['CWBO3_SUN_FLIP']
checks = [
    ('fields read as direction 357 / height 45', s['azimuth'] == 357.0 and s['elevation'] == 45.0),
    ('Express: BO3 pitch 135, yaw 177 (the sun toward 357 + 180)', abs(p - 135.0) < 1e-6 and abs(y - 177.0) < 1e-6),
    ('the light travels DOWN at 45 degrees, away from 177 (the sun is up at 177)', abs(f[2] + math.sin(math.radians(45))) < 1e-6 and abs(math.degrees(math.atan2(-f[1], -f[0])) % 360 - 177.0) < 1e-6),
    ('the sky is turned by 267 so its centre (Cold War\'s painted sun) faces 177', abs(sky.sky_rotation(toward) - 267.0) < 1e-6 and abs(centre_faces - 177.0) < 1e-6),
    ('Nuketown: the sun toward map yaw 230 = compass %.0f with northyaw 90 (the user saw 220)' % heading, abs(tn - 230.0) < 1e-6 and abs(heading - 220.0) < 1e-6 and abs(pn - 150.0) < 1e-6),
    ('CWBO3_SUN_FLIP=0: the old reading, toward 357, pitch still 135', abs(to - 357.0) < 1e-6 and abs(po - 135.0) < 1e-6),
    ('the reading before 12-05 (pitch 357) had the light going UP', travel(357.0, 45.0)[2] > 0),
]
for name, ok in checks:
    print('%s %s' % ('ok  ' if ok else 'FAIL', name))
if not all(ok for _, ok in checks):
    sys.exit(1)
print('all ok')
