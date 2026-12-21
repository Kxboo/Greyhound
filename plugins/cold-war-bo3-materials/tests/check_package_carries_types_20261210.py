r"""(2026-12-10) A package carries EVERY custom material type its GDTs use, whichever step added the type.

A user's Nuketown log: "2 custom material types the package uses but does not bring: cw_lit_extra_dc, cw_lit_extra_vc" (the extras step gave
materials those types AFTER the types were copied in); the author's packages also lacked the cw_decal_reveal types. On a PC without them the
materials do not work. Now extras.py ships its types and the export's final check copies in any type still missing. No game needed.
    <Greyhound>\tools\runtime\python.exe -I tests\check_package_carries_types_20261210.py
"""
import shutil
import sys
import tempfile
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN))
from cwbo3 import package          # noqa: E402

ok = bad = 0


def check(what, cond, detail=''):
    global ok, bad
    print(('ok   ' if cond else 'BAD  ') + what + ('' if cond else '   ' + str(detail)[:300]))
    ok, bad = ok + bool(cond), bad + (not cond)


tmp = Path(tempfile.mkdtemp(prefix='cw_types_'))
try:
    bo3 = tmp / 'bo3'
    gdt = bo3 / 'source_data' / 'cold_war' / 'mp_test' / 'test.gdt'
    gdt.parent.mkdir(parents=True)
    gdt.write_text('{\n\t"m1" ( "material.gdf" )\n\t{\n\t\t"materialType" "cw_lit_extra_dc"\n\t}\n'
                   '\t"m2" ( "material.gdf" )\n\t{\n\t\t"materialType" "cw_decal_reveal_plus"\n\t}\n'
                   '\t"m3" ( "material.gdf" )\n\t{\n\t\t"materialType" "lit"\n\t}\n}\n', encoding='utf8')
    before = package.material_types(bo3)
    check('a package whose GDTs use custom types it does not carry is caught', {x['type'] for x in before['not_shipped'] + before['unknown']} >= {'cw_lit_extra_dc', 'cw_decal_reveal_plus'}, before)
    package.place_techsets(bo3, [gdt.read_text(encoding='utf8')])
    after = package.material_types(bo3)
    check('after the final step every custom type is carried (definition + shader, game and Radiant copies)',
          not after['not_shipped'] and not after['unknown'] and {x['type'] for x in after['shipped']} >= {'cw_lit_extra_dc', 'cw_decal_reveal_plus'}, after)
    raw = bo3 / 'share' / 'raw'
    check('the shaders they compile come too', (raw / 'shaders_stable' / 'cw_lit_extra.hlsl').is_file() and (raw / 'shaders_stable' / 'cw_decal_reveal.hlsl').is_file()
          and (raw / 'techsetdefs_stable_toolsgfx' / 'geometry_custom' / 'cw_lit_extra_dc.techsetdef').is_file())
finally:
    shutil.rmtree(tmp, ignore_errors=True)
m = (PLUGIN / 'cwbo3' / 'mapexport.py').read_text(encoding='utf8')
e = (PLUGIN / 'cwbo3' / 'extras.py').read_text(encoding='utf8')
check('the export\'s final check copies in any missing type; extras ships its own', "package.place_techsets(final / 'bo3', [g.read_text" in m and "_pk.place_techsets(bo3, [gdt.read_text" in e)
print('%d ok, %d bad' % (ok, bad))
sys.exit(1 if bad else 0)
