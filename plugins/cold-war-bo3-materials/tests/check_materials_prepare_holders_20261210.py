r"""(2026-12-10) A material only another zone holds gets that zone prepared (a user's export: the rope material mc/rope "in no prepared zone").

Cold War's rope material is held by mp_apocalypse / cp_nam_prisoner (rules/cw_asset_zones.json.xz). On the author's PC one was prepared; on a
fresh PC neither was, so ropes drew BO3's default rope. Pictures already prepared their holders (12-08); materials now do too.
Here: a fresh PC (nothing prepared), the prepare is recorded, not run.
    <Greyhound>\tools\runtime\python.exe -I tests\check_materials_prepare_holders_20261210.py
"""
import sys
import tempfile
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN))
from cwbo3 import gamepictures as GP, zones as Z          # noqa: E402

ok = bad = 0


def check(what, cond, detail=''):
    global ok, bad
    print(('ok   ' if cond else 'BAD  ') + what + ('' if cond else '   ' + str(detail)[:300]))
    ok, bad = ok + bool(cond), bad + (not cond)


asked = []
Z.is_prepared = lambda z: False
Z.ensure_prepared = lambda zones, what, say=print: (asked.append(list(zones)), [])[1]
tmp = Path(tempfile.mkdtemp(prefix='cw_mat_'))
probe = tmp / 'probe'
probe.mkdir()
(probe / 'cw_pictures.py').write_text('', encoding='utf8')
(probe / 'cw_world_materials.py').write_text('import sys, json, pathlib\np = pathlib.Path(sys.argv[2]); p.mkdir(parents=True, exist_ok=True)\n'
                                             '(p / "world_materials.json").write_text(json.dumps(dict(written=0)))\n', encoding='utf8')
GP.probe_folder = lambda: probe
GP.materials(['mc/rope'], tmp / 'out', say=lambda *a: None)
check('the rope material\'s holder zone is prepared on a fresh PC', asked and any(z in ('mp_apocalypse', 'cp_nam_prisoner') for z in asked[0]), asked)
print('%d ok, %d bad' % (ok, bad))
sys.exit(1 if bad else 0)
