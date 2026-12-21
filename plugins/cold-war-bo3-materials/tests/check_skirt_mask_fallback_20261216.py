"""(2026-12-16, Drive's dirt road mtl_p9_wz_road_dirt_mud_01_skirt was LEFT OUT: "its breakup mask picture i_t9_micro_dust_decal_r.png was not
exported") Greyhound's export of a skirt material can fail a picture (image_data_unavailable) that the map's model export DID write under the same
Cold War name: skirts.apply now uses the package's own copy, says so, and the material blends. With no copy anywhere it is still left out, said.
A tiny package; the material database, the terrain material and Greyhound's export are stood in for."""
import json
import sys
import tempfile
from pathlib import Path

PLUG = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUG))
from cwbo3 import skirts, convert  # noqa: E402

bad = 0


def ok(cond, what):
    global bad
    print(('ok   ' if cond else 'BAD  ') + what)
    bad += 0 if cond else 1


def package(with_copy):
    root = Path(tempfile.mkdtemp())
    final, bo3 = root / 'pkg', root / 'pkg' / 'bo3'
    lib = bo3 / 'share' / 'raw' / 'shaders_stable' / 'lib'
    lib.mkdir(parents=True)
    (lib / 'cw_terrain_mp_x_terrain_data.hlsl').write_text('// data\n')
    sd = bo3 / 'source_data' / 'cold_war' / 'mp_x'
    sd.mkdir(parents=True)
    (sd / 'mp_x_splines.gdt').write_text('{\n\t"road_skirt" ( "material.gdf" )\n\t{\n\t\t"materialType" "lit_plus"\n\t\t"colorMap" "i_road_c"\n\t}\n}\n')
    (sd / 'mp_x_terrain.gdt').write_text('{\n\t"mp_x_terrain" ( "material.gdf" )\n\t{\n\t\t"materialType" "cw_terrain_mp_x_terrain"\n\t\t"detailMap" "t_d"\n\t}\n}\n')
    rep = final / 'report' / 'splines'
    rep.mkdir(parents=True)
    (rep / 'material_report.json').write_text(json.dumps({'report': [{'name': 'splm/road_skirt', 'bo3': 'road_skirt', 'type': 'lit_plus'}]}))
    if with_copy:
        tm = bo3 / 'texture_assets' / 'cold_war' / 'mp_x' / 'models'
        tm.mkdir(parents=True)
        (tm / 'i_dust_r.png').write_bytes(b'\x89PNG fake')
    gh = root / 'gh' / 'splm' / 'road_skirt'
    gh.mkdir(parents=True)
    (gh / 'road_skirt.txt').write_text('Name: splm/road_skirt\nskirtBreakUpMask,i_dust_r\n')          # the picture itself failed
    return final, root, gh / 'road_skirt.txt'


class DB:
    index = {'splm/road_skirt': 0}

    def hash_of(self, i):
        return 0x1234

    def get(self, cw):
        return None


skirts.constants = lambda cw: dict(range=[1.0, 2.3], edge=0.5, ramp=0.5, tile=[2.0, 4.0], morph_range=[8.0, 5.0], morph_offset=0.0, morph_up=1.0,
                                   blend=True, bend=True)
convert.material_db = lambda: DB()
for with_copy in (True, False):
    final, root, txt = package(with_copy)
    skirts._materials_export = lambda cache, wanted, work, say: (root / 'gh', 'stood in', None)
    skirts._texts = lambda r, _t=txt: {'splm/road_skirt': str(_t)}
    said = []
    rep, nyet = skirts.apply(final, 'mp_x', root / 'cache', root / 'work', say=said.append)
    names = [m['material'] for m in rep.get('materials') or []]
    if with_copy:
        ok(names == ['road_skirt'], 'the map\'s own copy of the mask is used: the material blends (%s)' % names)
        ok((final / 'bo3' / 'texture_assets' / 'cold_war' / 'mp_x' / 'skirts' / 'i_dust_r.png').is_file(), 'the mask is copied to the skirts folder')
        ok(any('was not in the material export; the copy the map exported (texture_assets/cold_war/mp_x/models/i_dust_r.png) is used' in s for s in said),
           'said where it came from')
    else:
        ok(not names and any('i_dust_r.png was not exported' in (r.get('why') or '') for r in rep.get('left') or []),
           'no copy anywhere: still left out, said')
print('%d bad' % bad)
sys.exit(1 if bad else 0)
