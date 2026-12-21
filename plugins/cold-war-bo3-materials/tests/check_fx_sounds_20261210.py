r"""(2026-12-10) The sounds effects play are brought (a user's log: "10 sounds the effects play: sounds are not brought: the effects are silent").

fxmaterials keeps an effect's sound as "cwsnd_<16 hex>"; the sound step (audio.apply) brings it like the map's own sounds and swaps in the
alias name; at the end of the export any placeholder left is taken out, so an effect never names a missing alias. Proven on a copy of
Nuketown (12-10): the effects play 10 sounds, 30 slots, all brought, 0 left. Here: the placeholder logic on made-up files, no game.
    <Greyhound>\tools\runtime\python.exe -I tests\check_fx_sounds_20261210.py
"""
import shutil
import sys
import tempfile
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN))
from cwbo3 import audio          # noqa: E402

ok = bad = 0


def check(what, cond, detail=''):
    global ok, bad
    print(('ok   ' if cond else 'BAD  ') + what + ('' if cond else '   ' + str(detail)[:300]))
    ok, bad = ok + bool(cond), bad + (not cond)


tmp = Path(tempfile.mkdtemp(prefix='cw_fxsnd_'))
try:
    fx = tmp / 'bo3' / 'share' / 'raw' / 'fx' / 'cold_war' / 'mp_test'
    fx.mkdir(parents=True)
    body = ('\telemSpawnSound\r\n\t{\r\n\t\t"cwsnd_04b1e982689f19c9"\r\n\t};\r\n\telemFollowSound\r\n\t{\r\n\t\t"cwsnd_0accd04815649710"\r\n\t};\r\n')
    (fx / 'a.efx').write_bytes(body.encode('utf8'))
    hs = audio.fx_sound_hashes(tmp)
    check('the effects\' sounds are found as sounds the map needs', set(hs) == {'04b1e982689f19c9', '0accd04815649710'}, hs)
    written = {int('04b1e982689f19c9', 16) & audio.M60: 'amb_fire_crackle'}
    sw, left = audio.resolve_fx_sounds(tmp, written)
    t = (fx / 'a.efx').read_text(encoding='utf8')
    check('a brought sound gets its alias name in the effect', sw == 1 and left == 1 and '"amb_fire_crackle"' in t, t)
    n = audio.empty_fx_placeholders(tmp, say=lambda *a: None)
    t = (fx / 'a.efx').read_bytes().decode('utf8')          # raw: the line endings must be kept
    check('one not brought is taken out at the end (the effect still links), the brought one stays', n == 1 and 'cwsnd_' not in t and '"amb_fire_crackle"' in t
          and 'elemFollowSound' in t and '\r\n' in t, t)
finally:
    shutil.rmtree(tmp, ignore_errors=True)
src = (PLUGIN / 'cwbo3' / 'fxmaterials.py').read_text(encoding='utf8')
check('the effect writer keeps sounds as placeholders (no longer empties them)', "keep = ['cwsnd_%s'" in src)
m = (PLUGIN / 'cwbo3' / 'mapexport.py').read_text(encoding='utf8')
check('the export takes out placeholders the sound step did not fill', '_au.empty_fx_placeholders(final, say)' in m)
# (2026-12-10, Satellite) in a full export the clean-up must run AFTER the sound step, or every effect sound is emptied before it is fetched
_me = (PLUGIN / 'cwbo3' / 'mapexport.py').read_text(encoding='utf8')
check('mapexport empties leftover effect sounds only AFTER the sound step brought them', _me.index('audio.apply(final') < _me.index('empty_fx_placeholders(final'))
print('%d ok, %d bad' % (ok, bad))
sys.exit(1 if bad else 0)
