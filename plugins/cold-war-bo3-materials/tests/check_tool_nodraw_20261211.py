r"""(2026-12-11) Cold War's no-draw tool material (nodraw_decal, picture i_nodraw_decal = the words DECAL NO-DRAW) showed in game on
Nuketown's stove and ceiling fan: it was converted as a visible material. Now it draws nothing (a fully transparent lit_decal). Other materials are left alone.
    <Greyhound>\tools\runtime\python.exe -I tests\check_tool_nodraw_20261211.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cwbo3 import convert          # noqa: E402

ok = bad = 0


def check(what, cond, detail=''):
    global ok, bad
    print(('ok   ' if cond else 'BAD  ') + what + ('' if cond else '   ' + str(detail)[:300]))
    ok, bad = ok + bool(cond), bad + (not cond)


q0 = dict(bo3_techset='emissive_add', status='approx', slots={'colorMap': dict(cw_image='i_nodraw_decal', gdt_field='colorMap')}, flags=[])
q = convert.tool_nodraw(q0, dict(name='mc/nodraw_decal', images={'colorMap': 'i_nodraw_decal'}))
check('nodraw_decal draws nothing (lit_decal + $blacktransparent_color)', q['bo3_techset'] == 'lit_decal' and q['slots']['colorMap']['cw_image'] == '$blacktransparent_color', q)
check('$blacktransparent_color is a built-in lit_decal takes', convert.builtin_ok('lit_decal', 'colorMap', '$blacktransparent_color'))
q2 = convert.tool_nodraw(dict(q0, slots={'colorMap': dict(cw_image='i_x_c')}), dict(name='mc/mtl_p9_stove_label', images={'colorMap': 'i_x_c'}))
check('an ordinary material is left as it is', q2['slots']['colorMap']['cw_image'] == 'i_x_c')
print('%d ok, %d bad' % (ok, bad))
sys.exit(1 if bad else 0)
