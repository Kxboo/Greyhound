"""(2026-12-13) effect sounds turned on for a package exported with them muted: audio.restore_fx_placeholders puts each element's Cold War sound
back from the map cache's decoded effects, by element name; empty blocks only; line endings kept; spinning slices keep their element's sound."""
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from cwbo3 import audio  # noqa: E402

ok = bad = 0


def check(cond, what):
    global ok, bad
    if cond:
        ok += 1
    else:
        bad += 1
        print('BAD', what)


def el(name, spawn=(), follow=(), nl='\n'):
    b = lambda xs: ''.join('\t\t"%s"%s' % (x, nl) for x in xs)
    return ('{' + nl + '\tname "%s";' % name + nl + '\tflags spawnRelative;' + nl + '\telemSpawnSound' + nl + '\t{' + nl + b(spawn) + '\t};' + nl +
            '\telemFollowSound' + nl + '\t{' + nl + b(follow) + '\t};' + nl + '}' + nl)


with tempfile.TemporaryDirectory() as td:
    td = Path(td)
    cache, final = td / 'cache', td / 'pkg'
    src = cache / 'source' / 'fx_effects'
    fx = final / 'bo3' / 'share' / 'raw' / 'fx' / 'cold_war' / 'zm_x'
    src.mkdir(parents=True)
    fx.mkdir(parents=True)
    (src / 'fx_aaaa.efx').write_text('iwfx 2\n' + el('spark', spawn=['44c3bd57229df85b']) + el('fire', follow=['abc']) + el('smoke'), encoding='utf8', newline='')
    (src / 'fx_bbbb.efx').write_text('iwfx 2\n' + el('beam', spawn=['1234']), encoding='utf8', newline='')
    (src / 'fx_cccc.efx').write_text('iwfx 2\n' + el('gone', spawn=['99']), encoding='utf8', newline='')
    # the package: muted (empty blocks), CRLF; one block already filled; a spinning copy with sliced elements; an element the package lost
    (fx / 'fx_aaaa.efx').write_bytes(('iwfx 2\r\n' + el('spark', nl='\r\n') + el('fire', follow=['cw_keep'], nl='\r\n') + el('smoke', nl='\r\n')).encode('utf8'))
    (fx / 'fx_bbbb_spin3800.efx').write_text('iwfx 2\n' + el('beam_s00') + el('beam_s01'), encoding='utf8', newline='')
    (fx / 'fx_cccc.efx').write_text('iwfx 2\n' + el('other'), encoding='utf8', newline='')
    said = []
    n = audio.restore_fx_placeholders(final, cache, said.append)
    a = (fx / 'fx_aaaa.efx').read_bytes().decode('utf8')
    check('"cwsnd_44c3bd57229df85b"\r\n' in a, 'spark spawn sound put back with CRLF')
    check('cw_keep' in a and 'cwsnd_0000000000000abc' not in a, 'a block that already names a sound is left alone')
    check('\n' not in a.replace('\r\n', ''), 'line endings kept (CRLF only)')
    b = (fx / 'fx_bbbb_spin3800.efx').read_text(encoding='utf8')
    check(b.count('"cwsnd_0000000000001234"') == 2, 'each spinning slice keeps its element\'s sound')
    check(n == 3, 'three sounds put back (%d)' % n)
    check(any('not in the package' in s and 'gone' in s for s in said), 'an element the package lost is said')
    check(audio.fx_sound_hashes(final).get('44c3bd57229df85b') == ['fx_aaaa.efx'], 'the sound step finds the restored placeholder')
    n2 = audio.restore_fx_placeholders(final, cache, said.append)
    check(n2 == 0, 'safe to repeat: nothing put back twice')
    empty = td / 'nocache'
    check(audio.restore_fx_placeholders(final, empty, said.append) == 0 and any('no decoded effects' in s for s in said), 'no cache: said, nothing done')
print('%d ok, %d bad' % (ok, bad))
sys.exit(1 if bad else 0)
