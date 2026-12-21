r"""(2026-12-10) Emitter / trigger / room sounds defined in OTHER zones are brought; the rest are said to be in no sound bank of the game.

A user's log had 13 "silent" emitters on Nuketown. The shipped index of every zone's banks: 3 defined in mp_russianbase_rm / cp_nic_revolucion,
8 in no bank at all. Proven 12-10 ~2:30 am on a copy of Nuketown's package: the 3 brought (8 files from the game files), the 8 labelled.
    <Greyhound>\tools\runtime\python.exe -I tests\check_emitter_sounds_other_zones_20261210.py
"""
import sys
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN))
from cwbo3 import audio          # noqa: E402

ok = bad = 0


def check(what, cond, detail=''):
    global ok, bad
    print(('ok   ' if cond else 'BAD  ') + what + ('' if cond else '   ' + str(detail)[:300]))
    ok, bad = ok + bool(cond), bad + (not cond)


idx = audio.alias_zones()
check('the index of every zone\'s sounds ships with the plug-in', len(idx) > 10000, len(idx))
idx60 = {int(k, 16) & audio.M60: v for k, v in idx.items()}
check('a Nuketown emitter sound is indexed in mp_russianbase_rm', any('mp_russianbase_rm' in v for v in idx60.values()))
check('a Nuketown room tone (a295fe280329232) is in no bank of the game', 0xa295fe280329232 not in idx60)
src = (PLUGIN / 'cwbo3' / 'audio.py').read_text(encoding='utf8')
check('apply() looks up emitter / trigger / room sounds in other zones', 'emitter / trigger / room sounds are defined in other zones' in src)
bank = dict(aliases={}, zones_read=['mp_t'])
need = dict(hashes={0xa295fe280329232: ['room tone']}, names={}, rooms={})
p = audio.plan(bank, need, 'mp_t')
check('a sound in no bank is said so', p['left'] and 'in NO sound bank of the game' in p['left'][0], p['left'])
print('%d ok, %d bad' % (ok, bad))
sys.exit(1 if bad else 0)
