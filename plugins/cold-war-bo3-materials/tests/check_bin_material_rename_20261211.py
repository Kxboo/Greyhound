r"""(2026-12-11, zm_raid: missing materials on p9_rm_rai_foliage_cactus_star_med_01, p9_rus_floor_mat_01) a model level that exists only as
XMODEL_BIN was copied as it is, so a material the GDT renamed (mtl_p7_* -> cw_mtl_p7_*) kept its old, undefined name inside it. models._write
now renames inside the binary (material_conflicts.rename_material) and never writes through a hard link into Greyhound's own file.
    <Greyhound>\tools\runtime\python.exe -I tests\check_bin_material_rename_20261211.py
"""
import os
import re
import struct
import sys
import tempfile
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN))
from cwbo3 import models, material_conflicts as MC, convert          # noqa: E402

ok = bad = 0


def check(what, cond, detail=''):
    global ok, bad
    print(('ok   ' if cond else 'BAD  ') + what + ('' if cond else '   ' + str(detail)[:300]))
    ok, bad = ok + bool(cond), bad + (not cond)


def names(raw):
    return [m.group(2).decode() for m in re.finditer(rb'\x00\xa7(..)([A-Za-z0-9_/\-\.]{2,128})\x00', raw, re.S)]


def rec(i, name):
    return b'\x00\xa7' + struct.pack('<H', i) + MC._padded(name) + MC._padded('lit') + MC._padded('i_colour')


old = 'mtl_p7_soc_foliage_cactus_star_01'
new = convert.bo3_material_name(old)
check('the GDT name of a p7 material is the cw_ one', new == 'cw_' + old, new)
raw = b'HEAD' + struct.pack('<I', 0xA1B2) + rec(0, old) + rec(1, 'p9_other_mat') + b'TAIL'
with tempfile.TemporaryDirectory() as t:
    t = Path(t)
    src = t / 'gh' / 'LOD0.xmodel_bin'
    src.parent.mkdir()
    MC.write_bin(src, raw)
    before = src.read_bytes()
    dst = t / 'out'
    dst.mkdir()
    os.link(src, dst / 'LOD0.xmodel_bin')          # an earlier run's hard link to Greyhound's file
    kept = [dict(bin=str(src), export=None)]
    files, _nc, left = models._write((kept, [{old: new}], False, str(dst), 'm', 'set', None))
    out = MC.read_bin(dst / 'LOD0.xmodel_bin')
    check('the binary level names the renamed material', names(out) == [new, 'p9_other_mat'], names(out))
    check('nothing left to report', left == [], left)
    check("Greyhound's own file is untouched (no write through the hard link)", src.read_bytes() == before)
    files, _nc, left = models._write((kept, [{}], False, str(dst), 'm', 'set', None))
    check('no rename: the file is placed as it is', (dst / 'LOD0.xmodel_bin').read_bytes() == before)
    files, _nc, left = models._write((kept, [{'not_in_this_model': 'x'}], False, str(dst), 'm', 'set', None))
    check('a name the binary does not hold stays reported', left == ['not_in_this_model'], left)

print('\n%d passed, %d failed' % (ok, bad))
sys.exit(1 if bad else 0)
