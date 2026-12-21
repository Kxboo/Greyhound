"""(2026-12-13, Raid's black box) Cold War's shadow-only surfaces (techsets 9013bed4ac68a16, 9242f411519a3a6) draw NOTHING in BO3: lit_decal with the
fully transparent $blacktransparent_color (as tool_nodraw), never BO3's 'shadowcaster' type (on a model it draws opaque, black); other techsets untouched."""
import sys
from pathlib import Path
HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
from cwbo3 import convert
bad = 0
def check(ok, what):
    global bad
    print(('ok   ' if ok else 'BAD  ') + what)
    bad += 0 if ok else 1
for ts in ('9013bed4ac68a16', '9242f411519a3a6'):
    q = convert.shadow_only(dict(bo3_techset='lit_plus', bo3_category='Geometry', slots={'colorMap': {}}, constants={'colorTint': '0 0 0 1'}, notes=[]), dict(techset=ts, name='wc/shadowcaster'))
    check(q['bo3_techset'] == 'lit_decal' and q['bo3_category'] == 'Decal', '%s -> lit_decal (Decal)' % ts)
    check(q['slots']['colorMap']['cw_image'] == '$blacktransparent_color' and q['slots']['colorMap']['gdt_field'] == 'colorMap', '%s: colour = $blacktransparent_color' % ts)
    check(q['bo3_techset'] != 'shadowcaster' and not q['constants'], '%s: not the shadowcaster type, no constants' % ts)
q0 = dict(bo3_techset='lit_plus', slots={}, constants={}, notes=[])
check(convert.shadow_only(q0, dict(techset='3a0f595c7e72392')) is q0, 'the shared alpha-card techset is untouched')
src = Path(convert.__file__).read_text(encoding='utf8')
check("bo3_techset='shadowcaster'" not in src, 'the plug-in never writes the shadowcaster type')
print('%d bad' % bad)
sys.exit(1 if bad else 0)
