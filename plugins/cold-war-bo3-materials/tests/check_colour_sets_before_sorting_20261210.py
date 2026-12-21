r"""(2026-12-10) Per-placement colours are carried DURING AN EXPORT (the package not sorted yet).

The step looked only at the sorted layout (_prefabs/cold_war/<map>/, source_data/cold_war/<map>/), but the export runs it before sorting:
every export since 12-09 said "no prefab or GDT folder" and carried none (Nuketown: 1,042 placements). Proven 12-10 on a Nuketown copy:
419 placements carried, 186 model + 127 material copies, 15 s. Here: apply_root finds the map in the unsorted layout.
    <Greyhound>\tools\runtime\python.exe -I tests\check_colour_sets_before_sorting_20261210.py
"""
import shutil
import sys
import tempfile
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN))
from cwbo3 import colour_sets as CS          # noqa: E402

ok = bad = 0


def check(what, cond, detail=''):
    global ok, bad
    print(('ok   ' if cond else 'BAD  ') + what + ('' if cond else '   ' + str(detail)[:300]))
    ok, bad = ok + bool(cond), bad + (not cond)


tmp = Path(tempfile.mkdtemp(prefix='cw_cs_'))
try:
    root = tmp / 'bo3'
    (root / 'map_source' / '_prefabs' / 'mp_t').mkdir(parents=True)
    (root / 'map_source' / '_prefabs' / 'mp_t' / 'mp_t_cold_war.map').write_text('{\n}\n', encoding='utf8')
    (root / 'source_data' / 'mp_t_models').mkdir(parents=True)
    (root / 'source_data' / 'mp_t_models' / 'mp_t_models.gdt').write_text('{\n}\n', encoding='utf8')
    said = []
    rep = CS.apply_root(root, 'mp_t', dict(sets=[], placements=[]), dict(models={}, materials={}), say=said.append)
    check('the unsorted layout (export) is found: no "no prefab or GDT folder"', rep.get('error') is None and not any('no prefab or GDT' in s for s in said), (rep, said))
    shutil.rmtree(root / 'map_source')
    said.clear()
    rep = CS.apply_root(root, 'mp_t', dict(sets=[], placements=[]), dict(models={}, materials={}), say=said.append)
    check('no prefab at all: still said loudly', rep.get('error') and any('no prefab or GDT' in s for s in said))
finally:
    shutil.rmtree(tmp, ignore_errors=True)
# (2026-12-10, Satellite) in an export the step must run AFTER the map prefab is written (before it, there was nothing to recolour)
_me = (PLUGIN / 'cwbo3' / 'mapexport.py').read_text(encoding='utf8')
check('mapexport recolours only AFTER the map prefab is written', _me.index('cold_war_prefab(master') < _me.index('colour_sets.apply(final'))
print('%d ok, %d bad' % (ok, bad))
sys.exit(1 if bad else 0)
