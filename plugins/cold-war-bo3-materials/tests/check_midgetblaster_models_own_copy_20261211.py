r"""(2026-12-11) Moscow's 31 trash bags warped: Cold War reuses BO3's model name p7_fxanim_gp_trash_bag_small_01_white_s3_mod_mp, which the
_midgetblaster pack also defines (an animated bag set rigid, its file its LOD5) and BO3 uses the FIRST definition. install.bat's own-copy step
kept every _midgetblaster definition as "BO3's own"; a MODEL from it now gets the map's own copy; its materials / pictures stay kept.
    <Greyhound>\tools\runtime\python.exe -I tests\check_midgetblaster_models_own_copy_20261211.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cwbo3 import material_conflicts as M          # noqa: E402

ok = bad = 0


def check(what, cond, detail=''):
    global ok, bad
    print(('ok   ' if cond else 'BAD  ') + what + ('' if cond else '   ' + str(detail)[:300]))
    ok, bad = ok + bool(cond), bad + (not cond)


mb = 'source_data\\_midgetblaster\\mp_rise_fxanim.gdt'
check('a _midgetblaster MODEL is not kept over the map\'s own', M.model_never_stock(mb))
check('_midgetblaster materials / pictures are still kept (is_stock)', M.is_stock(mb))
check('Treyarch\'s own model files are still kept', not M.model_never_stock('model_export\\t7_props\\x.xmodel_bin') and M.is_stock('model_export\\t7_props\\x.xmodel_bin'))
src = Path(M.__file__).read_text(encoding='utf8')
check('package_wins uses the rule for models', "not (key[0] == 'xmodel' and model_never_stock(rel))" in src)
print('%d ok, %d bad' % (ok, bad))
sys.exit(1 if bad else 0)
