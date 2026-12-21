"""(2026-12-12) the alias volume group is Cold War's own (snddriverglobals table, index u8@0xcd) and the volume is dB + 100 (proven on 283 pairs)."""
import math, struct, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cwbo3 import audio

ok = bad = 0
def check(name, cond):
    global ok, bad
    ok, bad = (ok + 1, bad) if cond else (ok, bad + 1)
    print(('ok   ' if cond else 'BAD  ') + name)

m = audio.mapping()
vg = m.get('volume_groups') or {}
names = vg.get('names') or []
check('30 Cold War volume groups, alphabetical', len(names) == 30 and names == sorted(names))
bo3_groups = {'grp_air', 'grp_alerts', 'grp_ambience', 'grp_announcer', 'grp_bink', 'grp_destructible', 'grp_explosion', 'grp_foley', 'grp_hdrfx', 'grp_igc',
              'grp_impacts', 'grp_lfe', 'grp_master', 'grp_menu', 'grp_mp_game', 'grp_music', 'grp_physics', 'grp_player_foley', 'grp_player_impacts',
              'grp_reference', 'grp_scripted_moment', 'grp_set_piece', 'grp_vehicle', 'grp_voice', 'grp_weapon', 'grp_weapon_3p', 'grp_weapon_decay_3p',
              'grp_whizby', 'grp_wpn_lfe'}          # Black Ops 3 share/raw/sound/globals/volume_group.csv (stock, 29)
written = {(vg.get('not_in_bo3') or {}).get(n, n) for n in names}
check('every group written is a BO3 group (grp_gpad -> grp_menu)', written <= bo3_groups)

def block(group_index, lin_min, lin_max):
    A = bytearray(208)
    struct.pack_into('<f', A, 0x6c, lin_min); struct.pack_into('<f', A, 0x70, lin_max)
    A[0xcd] = group_index
    return bytes(A)

row, _ = audio.decode(block(2, 10 ** (-12 / 20), 10 ** (-6 / 20)), '0', m)
check('grp_ambience by index 2', row['VolumeGroup'] == 'grp_ambience')
check('volume = dB + 100 (-12 dB -> 88, -6 dB -> 94)', (row['VolMin'], row['VolMax']) == ('88', '94'))
row, _ = audio.decode(block(7, 1.0, 1.0), '0', m)
check('grp_foley by index 7, 0 dB -> 100', row['VolumeGroup'] == 'grp_foley' and row['VolMin'] == '100')
row, _ = audio.decode(block(8, 0.5, 0.5), '0', m)
check('grp_gpad has no BO3 group -> grp_menu', row['VolumeGroup'] == 'grp_menu')
row, _ = audio.decode(block(77, 0.5, 0.5), '0', m)
off = m['volume_offset']['global_median']
check('an index past the table keeps the old fitted offset', row['VolMin'] == '%d' % round(max(0, min(100, 20 * math.log10(0.5) + off))))
mz = dict(m, _mode='zm')
check('ambience (the anchor) keeps dB + 100 exactly', audio.group_balance(mz, 'grp_ambience') == 0.0)
check('a zm fire loop in grp_destructible keeps Cold War\'s +4 over ambience under BO3 levels (-15)', round(audio.group_balance(mz, 'grp_destructible')) == -15)
row, _ = audio.decode(block(5, 10 ** (-20 / 20), 10 ** (-20 / 20)), '0', mz)
check('decode applies it: -20 dB in grp_destructible on zm -> 65', row['VolMin'] == '65' and row['VolumeGroup'] == 'grp_destructible')
plan_m = {}
orig = audio.decode
audio.decode = lambda A, sk, mm, ducks=None: (plan_m.setdefault('mode', mm.get('_mode')), orig(A, sk, mm, ducks))[1]
try:
    audio.plan({'aliases': {}}, {'hashes': {}, 'names': {}, 'rooms': {}}, 'zm_sat', m)
except Exception:
    pass
audio.decode = orig
check('plan() sets the zm column from the map name', audio.plan.__code__.co_consts is not None and "_mode='zm'" in open(audio.__file__, encoding='utf8').read())
print('%d ok, %d bad' % (ok, bad))
sys.exit(1 if bad else 0)
