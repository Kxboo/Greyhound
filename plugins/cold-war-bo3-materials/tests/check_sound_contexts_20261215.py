"""(2026-12-15) Cold War sound contexts (a user's Nuketown: Halloween whispers and Christmas / Dark Aether wind beds among the normal sounds):
rules/cw_sound_contexts.json + audio.variant_context / plan(). On the installed Nuketown (zm_nuke_c, 269 rows) the filter left out exactly the
85 rows the audit listed (48 ltm=halloween, 27 ltm=xmas, 10 dark_aether=active): research audio_fx_audit_20261215. Here: synthetic banks only."""
import json
import sys
from pathlib import Path

PLUG = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUG))
from cwbo3 import audio  # noqa: E402

bad = 0


def ok(cond, what):
    global bad
    print(('ok   ' if cond else 'BAD  ') + what)
    bad += 0 if cond else 1


t = audio.contexts()
by = {c['name']: c for c in t['contexts']}
ok(len(t['contexts']) == 34 and by['ltm']['index'] == 5 and by['ltm']['values'][0] == 'xmas' and by['ltm']['values'][4] == 'halloween',
   'Cold War\'s table: 34 contexts, ltm = 5 (1 xmas .. 5 halloween)')
ok(by['dark_aether']['index'] == 26 and by['dark_aether']['values'] == ['active', 'inactive'] and by['dark_aether']['default_always_play'],
   'dark_aether = 26 (active, inactive), DefaultAlwaysPlay')
ok(set(t['bo3']) >= {'perspective', 'water', 'ringoff_plr', 'plr_impact', 'movement'} and 'ltm' not in t['bo3'] and 'dark_aether' not in t['bo3'],
   'Black Ops 3 has perspective / water / ringoff_plr / plr_impact / movement, not ltm or dark_aether')
ok(not any(':\\' in json.dumps(t) or ':/' in v for v in [json.dumps(t)]), 'the table names no folder of any PC')

N = audio.context_state('')
B = lambda *pairs: bytes(sum(pairs, ()) + (0,) * (8 - 2 * len(pairs))).hex()
k, out, cw, why = audio.variant_context(B((5, 5)), N)
ok(not k and why == 'ltm=halloween', 'normal play: a Halloween variant is left out')
ok(audio.variant_context(B((5, 1), (26, 2)), N)[0] is False, 'normal play: a Christmas variant is left out')
ok(audio.variant_context(B((26, 1)), N)[0] is False and audio.variant_context(B((26, 2)), N)[0] is True, 'Dark Aether active left out, inactive kept')
ok(audio.variant_context(B((5, 5)), audio.context_state('ltm:halloween'))[0] is True and audio.variant_context(B((5, 1)), audio.context_state('ltm:halloween'))[0] is False,
   'CWBO3_SOUND_CONTEXT "ltm:halloween": the Halloween version kept, Christmas left out')
k, out, cw, why = audio.variant_context(B((6, 1), (16, 2), (4, 1)), N)
ok(k and out == [('perspective', 'player'), ('plr_impact', 'veh'), ('water', 'under')], 'contexts BO3 has are written (plr_impact vehicle -> veh, water_global -> water): %s' % out)
ok(audio.variant_context(B((12, 3)), N)[:2] == (True, []) and audio.variant_context('', N)[:2] == (True, []), 'an unnamed context or no block: a plain variant')

A = '00' * 0x100
bank = dict(aliases={
    '%016x' % (audio.fnv63('amb_wind_gust') & ((1 << 60) - 1)): dict(name='amb_wind_gust', zone='z', variants=[
        dict(file_hash='0a', A=A, B=B((26, 2)), path='mpl/wind/sand_dune_gusts_00.wav'),
        dict(file_hash='0b', A=A, B=B((26, 1)), path='mpl/alt/amb_alt_wind_gust_00.wav'),
        dict(file_hash='0c', A=A, B=B((5, 5)), path='mpl/halloween/whisper_00.wav'),
        dict(file_hash='0d', A=A, B=B((6, 2)), path='mpl/wind/sand_dune_gusts_01.wav')]),
    '%016x' % (audio.fnv63('amb_owl') & ((1 << 60) - 1)): dict(name='amb_owl', zone='z', variants=[
        dict(file_hash='0e', A=A, B=B((5, 1)), path='mpl/xmas/owl_00.wav')])})
need = dict(hashes={}, names={'amb_wind_gust': ['emitter'], 'amb_owl': ['emitter']}, rooms={})
try:
    p = audio.plan(bank, need, 'mp_test', state=N)
    a = {x['name']: x for x in p['aliases']}
    shorts = [v['short'] for v in a['amb_wind_gust']['variants']]
    ok(shorts == ['sand_dune_gusts_00', 'sand_dune_gusts_01'], 'plan: amb_wind_gust keeps the two desert gusts only: %s' % shorts)
    ok(sorted(x['context'] for x in p['context_left']) == ['dark_aether=active', 'ltm=halloween', 'ltm=xmas'], 'plan: every left-out variant listed: %s' % p['context_left'])
    ok('amb_owl' not in a and any('amb_owl' in s and 'plays only in ltm=xmas' in s for s in p['left']), 'plan: an alias that only plays at Christmas is said, not silent')
    row = a['amb_wind_gust']['variants'][1]['row']
    ok(row.get('ContextType') == 'perspective' and row.get('ContextValue') == 'npc', 'plan: the perspective pair is in the row\'s ContextType / ContextValue')
    ok(set(p['files']) == {'0a', '0d'}, 'plan: only the kept variants\' files are exported: %s' % sorted(p['files']))
except Exception as e:
    import traceback
    traceback.print_exc()
    ok(False, 'plan ran: %s' % e)
print('%d bad' % bad)
sys.exit(1 if bad else 0)
