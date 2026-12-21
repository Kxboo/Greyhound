"""Every material of a package has a surface type (mp_hijacked_rm 2026-12-20: the link stopped, "doesn't have surfacetype set in Asset Manager").
    python check_surface_types_20261220.py [package folder]        with a package: its GDTs (copied to a temp folder) are completed and checked too"""
import re
import shutil
import sys
import tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cwbo3 import bo3_limits, matdb, surface_types  # noqa: E402
bad = 0


def check(ok, what):
    global bad
    bad += not ok
    print('%s  %s' % ('ok  ' if ok else 'FAIL', what))


db = matdb.load(Path(matdb.__file__).resolve().parents[1] / 'rules' / 'cw_material_db.json.xz')
words = [db.surface_of(i) for i in range(len(db))]
check(all(words), 'the shipped database says a type for all %d materials' % len(words))
check('paper' in words and len(set(words)) > 30, 'paper is a type, not "unknown" (%d different types)' % len(set(words)))
from cwbo3 import bo3find  # noqa: E402
bo3 = next((Path(p) for p in (getattr(bo3find, 'folders', lambda: [])() or []) if (Path(p) / 'deffiles' / 'material.awi').is_file()), None) or Path(r'C:\Program Files (x86)\Steam\steamapps\common\Call of Duty Black Ops III')
awi = bo3 / 'deffiles' / 'material.awi'
if awi.is_file():
    lst = {x.strip() for x in re.search(r'SurfaceTypeEntries =[^"]*"""(.*?)"""', awi.read_text(encoding='utf8', errors='replace'), re.S).group(1).split('|')}
    check(set(matdb.SURFACE_TYPES) | {'<error>'} == lst, 'our 40 words + <error> are Black Ops 3\'s list')
row = matdb.MaterialDB(matdb.pack({'mc/a': ['1', 'opaque', {}, None], 'mc/b': ['1', 'opaque', {}, None], 'mc/c': ['1', 'opaque', {}, None]}, surface={'mc/a': 15, 'mc/b': 0}))
check([row.surface_of(i) for i in range(3)] == ['paper', '<none>', None], 'pack and read back: paper, none, not read')
GDT = ('{\n\t"mtl_veh_t9_mil_boat_tactical_raft_hull_blk" ( "material.gdf" )\n\t{\n\t\t"template" "material.template"\n\t\t"usage" "x"\n\t}\n'
       '\t"has_one" ( "material.gdf" )\n\t{\n\t\t"surfaceType" "wood"\n\t}\n\t"error_one" ( "material.gdf" )\n\t{\n\t\t"surfaceType" "<error>"\n\t}\n'
       '\t"child" [ "has_one" ]\n\t{\n\t\t"usage" "y"\n\t}\n\t"a_model" ( "xmodel.gdf" )\n\t{\n\t\t"filename" "x"\n\t}\n'
       '\t"mtl_veh_t9_mil_boat_tactical_raft_hull_blk_cv0a48ad" ( "material.gdf" )\n\t{\n\t\t"template" "material.template"\n\t}\n}\n')
for eol in ('\n', '\r\n'):
    with tempfile.TemporaryDirectory() as t:
        g = Path(t) / 'bo3' / 'source_data' / 'cold_war' / 'm' / 'm.gdt'
        g.parent.mkdir(parents=True)
        src = GDT.replace('\n', eol).encode()
        g.write_bytes(src)
        check(len(bo3_limits.check_surface_types(t)) == 1, 'G3 sees the GDT in source_data/cold_war/<map> (%r)' % eol)
        r = surface_types.complete(t, lambda *a: None)
        b = g.read_bytes()
        check(r['given'] == 3 and r['unknown'] == ['error_one'] and b.count(b'"surfaceType" "plastic"') == 2 and b.count(b'"<none>"') == 1 and b'<error>' not in b, 'complete(): the raft hull and its colour copy are plastic, an unknown one is <none> and said')
        check(not bo3_limits.check_surface_types(t) and (b.count(b'\r\n') == b.count(b'\n')) == (eol == '\r\n') and surface_types.complete(t)['given'] == 0, 'G3 is clean, line ends kept, a second run changes nothing')
        g.write_bytes(src)
        p = bo3_limits.check_package(t)
        n = bo3_limits.fix_package(t, p, lambda *a: None)
        b2 = g.read_bytes()
        check(n == 1 and not bo3_limits.check_package(t) and b2.count(b'"surfaceType" "<none>"') == 3 and b'"wood"' in b2 and [x for x in b2.splitlines(True) if b'surfaceType' not in x] == [x for x in src.splitlines(True) if b'surfaceType' not in x], '--fix (an old package at install): <none> on the three, nothing else touched')
if len(sys.argv) > 1:
    with tempfile.TemporaryDirectory() as t:
        for f in Path(sys.argv[1]).rglob('*'):
            if f.is_file() and f.suffix in ('.gdt',) or f.name == 'material_report.json':
                d = Path(t) / f.relative_to(sys.argv[1])
                d.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(f, d)
        for g in Path(t).rglob('*.gdt'):          # as a package made before the step: without the field
            g.write_bytes(b''.join(x for x in g.read_bytes().splitlines(True) if b'"surfaceType"' not in x))
        r = surface_types.complete(t)
        check(not bo3_limits.check_surface_types(t) and len(r['unknown']) <= r['given'] * 0.1, 'package %s: %d given, %d unknown' % (Path(sys.argv[1]).name, r['given'], len(r['unknown'])))
        print('   unknown:', r['unknown'][:30])
print('%s' % ('ALL OK' if not bad else '%d FAILED' % bad))
sys.exit(1 if bad else 0)
