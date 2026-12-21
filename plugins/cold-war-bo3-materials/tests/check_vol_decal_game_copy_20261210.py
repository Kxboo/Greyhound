r"""(2026-12-10) The GAME copies of the cw_decal_reveal types send the volume-decal variant (vd/, MTL_TYPE_VOL_DECAL) to Treyarch's own
projection path, as their Radiant copies have since 12-09. Without it the game drew every misc_volume_decal as a solid box at its origin
(the user on Nuketown: "a square white-ish box popping in and out"); the mesh decals keep the Cold War shader.
    <Greyhound>\tools\runtime\python.exe -I tests\check_vol_decal_game_copy_20261210.py
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / 'bo3_techsets'
ok = bad = 0
for n in ('cw_decal_reveal', 'cw_decal_reveal_detail', 'cw_decal_reveal_detail_plus', 'cw_decal_reveal_plus'):
    for kind in ('techsetdefs_stable', 'techsetdefs_stable_toolsgfx'):
        t = (ROOT / kind / 'decal' / (n + '.techsetdef')).read_text(encoding='utf8')
        good = t.count('#if MTL_TYPE_VOL_DECAL == "1"') == 2 and 'cw_decal_reveal.hlsl' in t
        print(('ok   ' if good else 'BAD  ') + '%s (%s): volume decals use the stock projection, mesh decals the Cold War shader' % (n, kind))
        ok, bad = ok + good, bad + (not good)
print('%d ok, %d bad' % (ok, bad))
sys.exit(1 if bad else 0)
