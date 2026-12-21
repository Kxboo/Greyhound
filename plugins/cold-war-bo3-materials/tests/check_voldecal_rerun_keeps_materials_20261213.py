r"""(2026-12-13) Running the volume decal step again keeps the decal materials no other GDT defines.

mp_drive after `patch --steps volume_decals`: the linker reported 7 decal materials "not found in gdtDB" (xmaterial_34baac60620e28c ...):
the new set GDT (source_data/mp_drive_decals.gdt) and the package's earlier copy (source_data/cold_war/mp_drive/mp_drive_decals.gdt) had one
stem, fill.dedupe kept the earlier copy's definitions and cut the new one's, and the sorting moved the cut file over the earlier one.
voldecals.drop_stale_set takes the earlier copy out first. Here: a fake package, then fill.dedupe as the step runs it.
    <Greyhound>\tools\runtime\python.exe -I tests\check_voldecal_rerun_keeps_materials_20261213.py
"""
import shutil
import sys
import tempfile
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN))
from cwbo3 import fill, voldecals          # noqa: E402

ok = bad = 0


def check(what, cond, detail=''):
    global ok, bad
    print(('ok   ' if cond else 'BAD  ') + what + ('' if cond else '   ' + str(detail)[:300]))
    ok, bad = ok + bool(cond), bad + (not cond)


def gdt(*names):
    return '{\n' + ''.join('\t"%s" ( "material.gdf" )\n\t{\n\t\t"materialType" "lit_decal"\n\t}\n' % n for n in names) + '}\n'


tmp = Path(tempfile.mkdtemp(prefix='cw_vd_rerun_'))
try:
    bo3 = tmp / 'bo3'
    sd = bo3 / 'source_data'
    (sd / 'cold_war' / 'mp_test').mkdir(parents=True)
    (sd / 'cold_war' / 'mp_test' / 'mp_test_models.gdt').write_text(gdt('shared_decal'), encoding='utf8')
    (sd / 'cold_war' / 'mp_test' / 'mp_test_decals.gdt').write_text(gdt('shared_decal', 'xmaterial_only_here'), encoding='utf8')          # the earlier run
    (sd / 'mp_test_decals.gdt').write_text(gdt('shared_decal', 'xmaterial_only_here'), encoding='utf8')          # this run's set, just placed
    said = []
    gone = voldecals.drop_stale_set(bo3, 'mp_test_decals', said.append)
    check('the earlier copy of the set is taken out (and said)', [g.name for g in gone] == ['mp_test_decals.gdt'] and not (sd / 'cold_war' / 'mp_test' / 'mp_test_decals.gdt').exists() and said, (gone, said))
    check('   this run\'s copy stays', (sd / 'mp_test_decals.gdt').is_file())
    check('   other GDTs of the map stay', (sd / 'cold_war' / 'mp_test' / 'mp_test_models.gdt').is_file())
    fill.dedupe(bo3, first=['mp_test_models'])
    t = (sd / 'mp_test_decals.gdt').read_text(encoding='utf8')
    check('after the step\'s dedupe the material only this set defines is still defined', '"xmaterial_only_here"' in t, t)
    check('   and the one the models GDT defines is defined once (there)', '"shared_decal"' not in t and '"shared_decal"' in (sd / 'cold_war' / 'mp_test' / 'mp_test_models.gdt').read_text(encoding='utf8'))
    check('a first run (no earlier copy) removes nothing', voldecals.drop_stale_set(bo3, 'mp_test_decals', said.append) == [])
finally:
    shutil.rmtree(tmp, ignore_errors=True)
print('%d ok, %d bad' % (ok, bad))
sys.exit(1 if bad else 0)
