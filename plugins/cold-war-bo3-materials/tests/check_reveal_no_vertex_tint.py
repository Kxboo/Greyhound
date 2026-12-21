"""(2026-12-07, mp_kgb bulletin board: papers BLACK in game and Radiant) cw_lit_detail_alphatest_reveal must not multiply the colour by the vertex RGB:
Cold War stores 0 0 0 0 on those papers and draws them white. The vertex alpha must still reveal. And a Cold War spot wider than any BO3 spot
(KGB's 336 degree sconces) must be able to become an omni (lights.WIDEST_SPOT and the omni candidate in fit())."""
import re
import sys
from pathlib import Path

root = Path(__file__).resolve().parents[1]
problems = []
hlsl = (root / 'bo3_techsets' / 'shaders_stable' / 'cw_lit_detail_alphatest_reveal.hlsl').read_text(encoding='utf8')
code = '\n'.join(ln.split('//', 1)[0] for ln in hlsl.splitlines())
if re.search(r'albedo\.rgb\s*\*=.*p\.color\.rgb', code):
    problems.append('cw_lit_detail_alphatest_reveal.hlsl multiplies the colour by the vertex RGB again (black papers on KGB)')
if 'CwRevealReveal(hit.xy,p.color.a)' not in code:
    problems.append('cw_lit_detail_alphatest_reveal.hlsl: the vertex alpha no longer reveals')
lights = (root / 'cwbo3' / 'lights.py').read_text(encoding='utf8')
if 'WIDEST_SPOT' not in lights or not re.search(r"if c\.spot and not c\.box and c\.fov > WIDEST_SPOT:\s*\n(?:\s*#.*\n)*\s*consider\('omni'", lights):
    problems.append('lights.py: a Cold War spot wider than any BO3 spot no longer gets an omni candidate (KGB sconces: hard cut at the bulb)')
print('\n'.join(problems) if problems else 'reveal shader ignores vertex RGB, keeps vertex alpha; wide spots may become omnis')
sys.exit(1 if problems else 0)
