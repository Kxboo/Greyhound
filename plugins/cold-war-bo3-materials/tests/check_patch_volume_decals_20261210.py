r"""(2026-12-10) "cw_bo3.py patch <package> --steps volume_decals": the volume decals written again into a finished package.

A user's export lost its graffiti decals (Cold War was closed while the package was put together). Proven 12-10 ~5:40 am on a copy of
Nuketown's package with its decal GDT, decal prefab and decal pictures deleted: the step brought all 473 decals and 25 materials back,
the GDT and the prefab byte-identical to the original export's (the reveal follow-up included). Here: the step is wired as the export runs it.
    <Greyhound>\tools\runtime\python.exe -I tests\check_patch_volume_decals_20261210.py
"""
import sys
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN))
from cwbo3 import patch          # noqa: E402

ok = bad = 0


def check(what, cond, detail=''):
    global ok, bad
    print(('ok   ' if cond else 'BAD  ') + what + ('' if cond else '   ' + str(detail)[:300]))
    ok, bad = ok + bool(cond), bad + (not cond)


check('volume_decals is a patch step', 'volume_decals' in patch.STEPS)
src = (PLUGIN / 'cwbo3' / 'patch.py').read_text(encoding='utf8')
i = src.index("if 'volume_decals' in steps")
block = src[i:i + 2600]
check('it runs the export\'s own decal step', 'voldecals.build(cache, name, final' in block)
check('then the export\'s reveal follow-up on the sorted package', block.index('layout.apply(final, name, say)') < block.index('revealbake.run(final, name, say)'))
check('a map that never placed the decal prefab gets it placed', 'prefabs_new += made' in block)
# (2026-12-10, a user's package: the map pointed at the decal prefab's unsorted place) proven on Nuketown copies: the map naming the prefab
# keeps ONE reference; the map not naming it gets one, at the sorted place; no broken reference either way
check('the new prefab is named at its sorted place', "_prefabs/cold_war/%s/decals/%s" in block)
check('a prefab the map already names is not added again', 'name + voldecals.PREFAB_SUFFIX' in block and 'master.read_text' in block)
print('%d ok, %d bad' % (ok, bad))
sys.exit(1 if bad else 0)
