r"""(2026-12-10, mp_tundra) Three siege fixes: 119 of 119 animated placements instead of 89.

1. a sanim whose positions are 32-bit floats (header[2] = 16 x nodes; p9_fxanim_mp_tundra_debris_metal_sanim) is read, not refused as
   "positions have a 4th value" (that reading as half floats gave NaN);
2. a per-placement colour copy (<model>_cv<hash>, colour_sets.py) is animated: its levels from colour_sets/<copy>, its weights from <model>;
3. the step run again (a patch) first puts the placements it moved into siege/<map>_siege_still.map back, so none are lost.
    <Greyhound>\tools\runtime\python.exe -I tests\check_siege_formats_20261210.py
"""
import struct
import sys
import tempfile
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cwbo3 import siege          # noqa: E402

ok = bad = 0


def check(what, cond):
    global ok, bad
    print(('ok   ' if cond else 'BAD  ') + what)
    ok, bad = ok + bool(cond), bad + (not cond)


def record(n, f, pos_bytes):
    """a synthetic sanim record as the reader expects it (positions as half floats: 8, or 32-bit floats: 16 bytes a node)"""
    head = bytearray(0x70)
    struct.pack_into('<IIf', head, 0x50, n, f, 30.0)
    name = b'test_sanim\0'
    hdr = len(head) + len(name) - 1 + 0x51
    rot_off = 256
    rot = np.tile(np.array([0, 0, 0, 1], '<f2'), (f, n, 1)).tobytes()
    pos_off = (rot_off + len(rot) + 255) // 256 * 256
    if pos_bytes == 16:
        p = np.zeros((f, n, 4), '<f4'); p[:, :, 0] = np.linspace(0, 0.8, f)[:, None]
    else:
        p = np.zeros((f, n, 4), '<f2'); p[:, :, 0] = np.linspace(0, 0.8, f)[:, None]
    pb = p.tobytes()
    h = struct.pack('<9I', 16 * n, 8 * n, pos_bytes * n, 0, rot_off, pos_off, n, f, pos_off + len(pb))
    b = bytearray(hdr + 0x30 + pos_off + len(pb) + 16)
    b[:len(head)] = head
    b[0x70:0x70 + len(name)] = name
    b[hdr:hdr + 36] = h
    base = hdr + 0x30
    b[base:base + 16 * n] = np.zeros((n, 4), '<f4').tobytes()
    b[base + rot_off:base + rot_off + len(rot)] = rot
    b[base + pos_off:base + pos_off + len(pb)] = pb
    return bytes(b)


for size in (8, 16):
    try:
        s = siege.read_sanim(record(6, 600, size))
        check('positions of %d bytes a node are read (%s)' % (size, 'half floats' if size == 8 else '32-bit floats'),
              s['offsets'].shape == (600, 6, 3) and np.isfinite(s['offsets']).all() and abs(s['offsets'][-1, 0, 0] - 0.8) < 1e-2)
    except Exception as e:
        check('positions of %d bytes a node are read: %s' % (size, e), False)

check('a colour copy animates with its Cold War model\'s weights', siege.source_model('p9_fxanim_gp_survey_marker_01_smod_cv5e6c4b') == 'p9_fxanim_gp_survey_marker_01_smod'
      and siege.source_model('p9_fxanim_gp_survey_marker_01_smod') == 'p9_fxanim_gp_survey_marker_01_smod')
with tempfile.TemporaryDirectory() as t:
    bo3 = Path(t)
    cs = bo3 / 'model_export' / 'cold_war' / 'mp_x' / 'colour_sets' / 'm_smod_cv5e6c4b'
    cs.mkdir(parents=True)
    (cs / 'LOD0.xmodel_bin').write_bytes(b'x')
    check('a colour copy\'s levels are found in colour_sets', [p.name for p in siege.model_levels(bo3, 'mp_x', 'm_smod_cv5e6c4b')] == ['LOD0.xmodel_bin'])
    pf = bo3 / 'mp_x_cold_war.map'
    pf.write_bytes(b'iwmap 4\r\n// entity 0\r\n{\r\n"classname" "worldspawn"\r\n}\r\n// entity 1\r\n{\r\nguid "{A}"\r\n"classname" "misc_model"\r\n}\r\n')
    (bo3 / 'siege').mkdir()
    (bo3 / 'siege' / 'mp_x_siege_still.map').write_text('iwmap 4\n// entity 0\n{\n"classname" "worldspawn"\n}\n// entity 1\n{\nguid "{B}"\n'
                                                       '"classname" "misc_model"\n"model" "m"\n}\n', encoding='utf8')
    back = siege.restore_still(pf, 'mp_x', lambda *a: None)
    txt = pf.read_bytes()
    check('a second run puts the earlier animated placements back, once, keeping CRLF', back == 1 and txt.count(b'{B}') == 1 and b'\n"model" "m"' not in txt.replace(b'\r\n', b'') and b'"model" "m"\r\n' in txt)
    check('and a third run adds nothing more', siege.restore_still(pf, 'mp_x', lambda *a: None) == 0 and pf.read_bytes().count(b'{B}') == 1)
print('%d ok, %d bad' % (ok, bad))
sys.exit(1 if bad else 0)
