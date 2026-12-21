"""material_conflicts.left_out reads every asset the installer left out, including the materials it noted as DIFFERING.

(2026-12-06, zm_nuke_b road missing textures) it read two-word lines only, so all 438 lines '<kind> <name> DIFFERS from the one in use (...)'
were skipped: the materials known to differ were never compared or offered (the road asphalt borrowed another port's splined decal).
usage: python -I tests/check_material_conflicts_left_out.py"""
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'cwbo3'))
import material_conflicts as mc  # noqa: E402

LINES = [
    '\ufeffimage i_t8_cloth_rope_01_c',
    'material mtl_p9_sidewalk_edge_02',
    'material mtl_p9_wz_road_asphalt_01 DIFFERS from the one in use (c:\\program files (x86)\\steam\\steamapps\\common\\call of duty black ops iii'
    '\\source_data\\superterrain\\cw_decals_zm_zoo.gdt): colorMap mtl_p9_wz_road_asphalt_01_c -> i_mtl_p9_wz_road_asphalt_01_c',
    'renamed image i_mt_crate_rope_c -> i_mt_crate_rope_c_zm_nuke_b (another file uses the name as diffuseMap)',
    'xmodel Some_Model',
    '',
]
ok = True
with tempfile.TemporaryDirectory() as d:
    inst = Path(d) / 'installer'
    inst.mkdir()
    (inst / 'already_defined.txt').write_text('\r\n'.join(LINES) + '\r\n', encoding='utf-8')
    got = mc.left_out(Path(d))
want = {('image', 'i_t8_cloth_rope_01_c'), ('material', 'mtl_p9_sidewalk_edge_02'), ('material', 'mtl_p9_wz_road_asphalt_01'), ('xmodel', 'some_model')}
for what, cond in (('a two-word line is read (BOM and case handled)', ('image', 'i_t8_cloth_rope_01_c') in got and ('xmodel', 'some_model') in got),
                   ('a material with the DIFFERS note is read', ('material', 'mtl_p9_wz_road_asphalt_01') in got),
                   ('a renamed line is not left out (ours is kept under the map name)', not any(k[0] == 'renamed' for k in got)),
                   ('exactly the expected set', got == want)):
    ok &= bool(cond)
    print(('ok   ' if cond else 'FAIL ') + what)
print('PASS' if ok else 'FAILED')
sys.exit(0 if ok else 1)
