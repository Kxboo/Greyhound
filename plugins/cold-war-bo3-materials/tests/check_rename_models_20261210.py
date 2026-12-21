r"""(2026-12-10) Make a ZM copy / cw_bo3.py rename: models whose material names carry the map name are renamed inside, not refused.

A user's copy of mp_map_74e4b466 stopped with "NOT RENAMED: 74 binary file(s) hold the old map name": the package's own per-map material copies
(mtl_..._x_<map>) are named inside the LZ4-packed XMODEL_BIN files. rename._rename_packed unpacks them, swaps the name byte for byte (same
length only: mp_ <-> zm_ always is) and packs them again. No game, no package: a small made-up model file.
    <Greyhound>\tools\runtime\python.exe -I tests\check_rename_models_20261210.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cwbo3 import rename, vehicle_poses          # noqa: E402

ok = bad = 0


def check(what, cond, detail=''):
    global ok, bad
    print(('ok   ' if cond else 'BAD  ') + what + ('' if cond else '   ' + str(detail)[:300]))
    ok, bad = ok + bool(cond), bad + (not cond)


body = b'\x00' * 64 + b'mtl_p9_bomb_site_destroyed_edge_x_mp_map_74e4b466\x00\x00' + b'\x11\x22' * 200 + b'mtl_p9_awning_x_mp_map_74e4b466\x00' + b'\x00' * 32
packed = vehicle_poses.pack(body)
out = rename._rename_packed(packed, b'mp_map_74e4b466', b'zm_map_74e4b466')
check('a packed model naming the map is renamed inside (same length)', out is not None and vehicle_poses.unpack(out) == body.replace(b'mp_map_74e4b466', b'zm_map_74e4b466'))
check('nothing else in it changes (same size unpacked)', out is not None and len(vehicle_poses.unpack(out)) == len(body))
check('a different-length name is refused (offsets inside would move)', rename._rename_packed(packed, b'mp_map_74e4b466', b'zm_nuketown') is None)
check('a file that is not a packed model is refused', rename._rename_packed(b'DDS \x00\x01mp_map_74e4b466', b'mp_map_74e4b466', b'zm_map_74e4b466') is None)
plain = vehicle_poses.pack(b'\x00' * 300)
check('a model that does not name the map is kept as it is', rename._rename_packed(plain, b'mp_map_74e4b466', b'zm_map_74e4b466') == plain)
src = (Path(rename.__file__)).read_text(encoding='utf8')
check('the copy loop uses it before refusing a binary file', 'packed = _rename_packed(data, ob, nb)' in src and 'refused.append(str(rel))' in src)
print('%d ok, %d bad' % (ok, bad))
sys.exit(1 if bad else 0)
