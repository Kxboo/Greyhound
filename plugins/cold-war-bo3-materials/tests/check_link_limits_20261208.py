"""2026-12-08 (mp_diesel link): three Black Ops 3 limits the installer / converter now keep.
1. swapped material / picture names at most 63 characters (the linker cuts the rest and then cannot find the material);
2. a material this map places as a VOLUME DECAL, borrowed from a GDT whose definition is not a decal type, is SERIOUS even from Treyarch's
   folders (vd/ + a non-decal type stopped the link: "One or more shaders failed to compile");
3. pictures whose sides are not powers of two are resized to the nearest power of two (BO3 makes no mip maps for them and drops them)."""
import sys
import tempfile
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cwbo3 import images, material_conflicts as mc          # noqa: E402


def test_swap_names_fit():
    for n in ('short_name', 'mtl_p8_zm_zod_toilet_first_class_bathroom_paper_holder', 'mtl_p8_zm_zod_toilet_first_class_bathroom_paper_holder_decal_01',
              'x' * 120):
        s = mc.swap_name(n, '_mp_diesel')
        assert len(s) <= mc.NAME_MAX and s.endswith('_mp_diesel'), (n, s)
    assert mc.swap_name('short_name', '_mp_diesel') == 'short_name_mp_diesel'
    a = mc.swap_name('mtl_p8_zm_zod_toilet_first_class_bathroom_paper_holder', '_mp_diesel')
    b = mc.swap_name('mtl_p8_zm_zod_toilet_first_class_bathroom_paper_holder_decal_01', '_mp_diesel')
    assert a != b, 'two long names that share their start must not meet'


def test_volume_decal_materials():
    with tempfile.TemporaryDirectory() as d:
        pf = Path(d) / 'bo3' / 'map_source' / '_prefabs' / 'cold_war' / 'm' / 'decals'
        pf.mkdir(parents=True)
        (pf / 'm_cw_volume_decals.map').write_text(
            'iwmap 4\n// entity 0\n{\n"classname" "worldspawn"\n}\n// entity 1\n{\nguid "{X}"\n"classname" "misc_volume_decal"\n"model" "vol_decal_cube"\n'
            '"modeloverridematerial" "T7_dlc1_decal_grunge_dirt_leak_01"\n"origin" "0 0 0"\n}\n// entity 2\n{\n"classname" "misc_model"\n'
            '"modeloverridematerial" "not_a_decal"\n}\n', encoding='utf8')
        assert mc.volume_decal_materials(Path(d)) == {'t7_dlc1_decal_grunge_dirt_leak_01'}


def test_pow2():
    assert images.to_pow2(Image.new('RGB', (1024, 512))) is None
    assert images.to_pow2(Image.new('L', (960, 540))).size == (1024, 512)
    assert images.to_pow2(Image.new('RGBA', (32, 4))) is None          # a padded ramp stays as it is
    assert images.to_pow2(Image.new('RGB', (1500, 3))).size == (2048, 4)


if __name__ == '__main__':
    test_swap_names_fit(); test_volume_decal_materials(); test_pow2()
    print('link limits 12-08: ok')
