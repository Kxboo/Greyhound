"""(2026-12-16, mp_drive entrance slab wet / plastic: research\terrain_cover_models_20261215) lit_decal has no gloss picture slot; BO3 reads
its gloss from glossRangeMax alone and a missing range is BO3's default 0..13. planner.GLOSS_FROM_RANGE / gloss_of_roughness now write Cold
War's roughness on lit_decal; patch step 'gloss_range' (gloss_range.apply_root) fills only the two keys into existing GDT entries, by the
package report's Cold War name (colour copies and the installer's <name>_<map> copies included), CRLF kept, nothing else touched."""
import json
import sys
import tempfile
from pathlib import Path

PLUG = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUG))
from cwbo3 import gloss_range, planner  # noqa: E402

bad = 0


def ok(cond, what):
    global bad
    print(('ok   ' if cond else 'BAD  ') + what)
    bad += 0 if cond else 1


ok('lit_decal' in planner.GLOSS_FROM_RANGE and 'lit' in planner.GLOSS_FROM_RANGE, 'lit and lit_decal take their gloss from the range')
ok(abs(planner.gloss_of_roughness(0.76) - 2.0) < 0.05, 'roughness 0.76 -> gloss 2.0 (%.2f)' % planner.gloss_of_roughness(0.76))
ok(planner.gloss_of_roughness(0.9) < 1.0 and planner.gloss_of_roughness(0.01) == 17.0, 'rough -> near 0, smooth -> capped at 17')

with tempfile.TemporaryDirectory() as td:
    td = Path(td)
    pkg = td / 'pkg'
    (pkg / 'report' / 'models').mkdir(parents=True)
    (pkg / 'report' / 'models' / 'material_report.json').write_text(json.dumps({'report': [
        dict(name='mc/soil_decal', bo3='soil_decal', type='lit_decal'),
        dict(name='mc/glossy_decal', bo3='glossy_decal', type='lit_decal'),
        dict(name='mc/norange_decal', bo3='norange_decal', type='lit_decal')]}), encoding='utf8')
    root = td / 'bo3'
    g = root / 'source_data' / 'cold_war' / 'mp_test' / 'mp_test_models.gdt'
    g.parent.mkdir(parents=True)
    e = '\t"%s" ( "material.gdf" )\r\n\t{\r\n\t\t"colorMap" "x"\r\n\t\t"materialType" "%s"\r\n%s\t}\r\n'
    old = ('{\r\n' + e % ('soil_decal', 'lit_decal', '') + e % ('soil_decal_cv0a1b2c', 'lit_decal', '') + e % ('glossy_decal_mp_test', 'lit_decal', '')
           + e % ('norange_decal', 'lit_decal', '') + e % ('done_decal', 'lit_decal', '\t\t"glossRangeMax" "5"\r\n\t\t"glossRangeMin" "0"\r\n')
           + e % ('plain_plus', 'lit_plus', '') + '}\r\n')
    g.write_bytes(old.encode('utf8'))
    real = gloss_range._roughness
    gloss_range._roughness = lambda cw: {'mc/soil_decal': (0.76, None), 'mc/glossy_decal': (0.2, None)}.get(cw, (None, 'no roughness range in the material database'))
    rep = gloss_range.apply_root(root, pkg, say=lambda *a: None, backup=td / 'bk', name='mp_test')
    gloss_range._roughness = real
    new = g.read_bytes().decode('utf8')
    ok(rep['written'] == 3, 'three decals given a range: own, colour copy, installer copy (%d)' % rep['written'])
    ok(new.count('"glossRangeMax" "2.00"') == 2 and '"glossRangeMax" "%.2f"' % planner.gloss_of_roughness(0.2) in new, 'Cold War\'s roughness -> the gloss of each')
    ok('norange_decal' in ' '.join(rep['no_range']) and new.count('"glossRangeMax" "5"') == 1, 'no Cold War range: left as it is and said; an entry with a range untouched')
    ok(new.count('lit_plus') == 1 and '"plain_plus" ( "material.gdf" )\r\n\t{\r\n\t\t"colorMap" "x"\r\n\t\t"materialType" "lit_plus"\r\n\t}' in new, 'other types untouched')
    ok(new.count('\n') == new.count('\r\n'), 'line endings kept (CRLF)')
    ok((td / 'bk' / 'source_data' / 'cold_war' / 'mp_test' / 'mp_test_models.gdt').read_bytes() == old.encode('utf8'), 'the old GDT saved in the backup folder')
    rep2 = gloss_range.apply_root(root, pkg, say=lambda *a: None, name='mp_test')
    ok(rep2['written'] == 0 and g.read_bytes().decode('utf8') == new, 'second run: nothing changes')
print('%d bad' % bad)
sys.exit(1 if bad else 0)
