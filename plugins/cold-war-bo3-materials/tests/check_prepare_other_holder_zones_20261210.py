r"""(2026-12-10) A zone that cannot be prepared: the other zones holding the same asset are tried.

A user's Cold War install had no campaign: preparing cp_nam_prisoner (for the rope material mc/rope) failed with "invalid media file length",
and the material stayed missing although mp_apocalypse holds it too. Here: campaign zones fail, multiplayer zones prepare -> mp_apocalypse
is prepared and nothing is left missing.
    <Greyhound>\tools\runtime\python.exe -I tests\check_prepare_other_holder_zones_20261210.py
"""
import sys
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN))
from cwbo3 import zones as Z          # noqa: E402

ok = bad = 0


def check(what, cond, detail=''):
    global ok, bad
    print(('ok   ' if cond else 'BAD  ') + what + ('' if cond else '   ' + str(detail)[:300]))
    ok, bad = ok + bool(cond), bad + (not cond)


ready, asked = set(), []
Z.is_prepared = lambda z: z in ready


def fake_ensure(zones, what, say=print):
    asked.append(list(zones))
    for z in zones:
        if not z.startswith('cp_'):
            ready.add(z)
    return [z for z in zones if z.startswith('cp_')]


Z.ensure_prepared = fake_ensure
holders = (Z.asset_zones().get('material') or {}).get('%015x' % Z.name_hash('mc/rope')) or []
check('the shipped index names the rope material in a campaign and a multiplayer zone', any(z.startswith('cp_') for z in holders) and any(z.startswith('mp_') for z in holders), holders)
left = Z.prepare_holders('material', ['mc/rope'], 'materials from the game files', say=lambda *a: None)
check('a multiplayer zone holding it is prepared after the campaign one failed', any(z.startswith('mp_') for z in ready), asked)
check('nothing is left missing', not left, left)
print('%d ok, %d bad' % (ok, bad))
sys.exit(1 if bad else 0)
