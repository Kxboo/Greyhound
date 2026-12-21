r"""(2026-12-12, the user: "why isnt it included for maps") the Auto play area counts the static models the export writes besides the
placements (spline pieces, world pieces): Black Ops 3 counts them under the same 65,536. Before, only the 1,024 headroom covered them.
    <Greyhound>\tools\runtime\python.exe -I tests\check_play_area_counts_other_models_20261212.py
"""
import sys
import tempfile
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN))
from cwbo3 import playarea, mapexport          # noqa: E402

ok = bad = 0


def check(what, cond, detail=''):
    global ok, bad
    print(('ok   ' if cond else 'BAD  ') + what + ('' if cond else '   ' + str(detail)[:300]))
    ok, bad = ok + bool(cond), bad + (not cond)


names = ['p9_rock', 'p9_foliage_bush']
# 64,000 placements: under 65,536 - 1,024 = 64,512 on their own; 30,000 foliage far outside the play area to cut from
rows = [[0, (i % 100) * 10.0, (i // 100) * 10.0, 0] for i in range(34000)] + [[1, 50000.0 + i, 0.0, 0] for i in range(30000)]
rect = [0, 0, 1000, 3400]
p0 = playarea.plan(names, rows, 'auto', rect=rect)
check('without other models: 64,000 fit, nothing cut (the old behaviour)', not p0['cut'] and not p0['over'], (len(p0['cut']), p0['over']))
p1 = playarea.plan(names, rows, 'auto', rect=rect, other={'splines': 3000, 'world': 500})
check('with 3,500 spline / world models: 2,988 foliage cut so all fits under 64,512', len(p1['cut']) == 64000 + 3500 - 64512, len(p1['cut']))
check('only foliage was cut, farthest first', p1['foliage_cut'] == len(p1['cut']) and min(p1['cut']) >= 34000 + 30000 - len(p1['cut']))
check('not over', not p1['over'])
lines = playarea.report_lines(p1)
check('the limit line names the other models and the total', 'splines 3,000' in lines[0] and 'world 500' in lines[0] and '= 67,500' in lines[0], lines[0])
p2 = playarea.plan(names, rows, 'off', rect=rect, other={'splines': 3000})
check('Play area off: over the limit once the splines count', p2['over'] and any('OVER THE LIMIT by 1,464' in x for x in playarea.report_lines(p2)), playarea.report_lines(p2))
p3 = playarea.plan(names, rows[:1000], 'auto', rect=rect, other={'splines': 244})
check('free room says the other models too', any('fits: nothing cut (64,292 free)' in x for x in playarea.report_lines(p3)), playarea.report_lines(p3))
check('no other models: the line is as before', playarea.report_lines(playarea.plan(names, rows[:10], 'auto', rect=rect))[0].endswith('this map places 10.'))

with tempfile.TemporaryDirectory() as td:
    w = Path(td)
    for part, n in (('splines', 3), ('world', 2), ('models', 7)):
        d = w / part / ('mp_x_%s_bo3_package' % part) / 'bo3' / 'map_source' / '_prefabs'
        d.mkdir(parents=True)
        (d / 'a.map').write_text('\n'.join('{\n"classname" "misc_model"\n}' for _ in range(n)) + '\n{\n"classname" "script_struct"\n}\n')
    got = mapexport.other_static_models(w, 'mp_x')
    check('counts misc_models of the world / splines / terrain parts, not the models part', got == {'splines': 3, 'world': 2}, got)

print('\n%d ok, %d bad' % (ok, bad))
sys.exit(1 if bad else 0)
