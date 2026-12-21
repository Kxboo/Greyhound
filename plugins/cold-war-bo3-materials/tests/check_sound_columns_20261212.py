r"""(2026-12-12) four more alias columns from Cold War's 208-byte settings block (cwbo3/audio.py decode / plan / column_report; the rules and
their numbers in rules/cw_sound_mapping.json "columns"; research notes sound_decode). Made-up blocks, no game, no toolkit:
- Duck (u64@0x08 = FNV-1a 64 of the lower-case name, 60-bit compare): written only when Black Ops 3 has <name>.duk; a duck BO3 lacks, an
  unnamed duck and a missing BO3 folder leave it EMPTY and are said (the report's lost lines, with Cold War's name when the name db has it);
- FluxType = bits 15-18 of u32@0x54 in snd_convert's order (1 left_player, 3 right_player, 6 center_shot, 8 random_direction ...), a number
  past 8 is written as none and said; FluxTime = u16@0x90 ms;
- PriorityThresholdMin / Max = u8@0xc0 / u8@0xc1 / 255 to 2 decimals (0, 0.15, 0.25, 0.7, 1); a min above the max is held at the max (BO3
  refuses it) and said;
- the CSV has them in BO3's own column order, and bo3_limits finds nothing to stop a link.
With CWBO3_SOUND_PAIRS=<calibration_pairs.csv> (research audio_20261206\out) the rules are also measured on the 283 pairs both games share.
    <Greyhound>\tools\runtime\python.exe -I tests\check_sound_columns_20261212.py
"""
import csv
import io
import os
import struct
import sys
import tempfile
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN))
from cwbo3 import audio, bo3_limits  # noqa: E402

ok = bad = 0


def check(what, cond, detail=''):
    global ok, bad
    print(('ok   ' if cond else 'BAD  ') + what + ('' if cond else '   ' + str(detail)[:300]))
    ok, bad = ok + bool(cond), bad + (not cond)


def fnv64(text):
    h = 0xcbf29ce484222325
    for b in text.lower().encode('utf8'):
        h = ((h ^ b) * 0x100000001b3) & 0xFFFFFFFFFFFFFFFF
    return h


def block(duck=0, flux=0, flux_ms=0, thr=(0, 255), d3=True):
    A = bytearray(0xD0)
    struct.pack_into('<3H', A, 0x98, 25, 200, 375)
    struct.pack_into('<2f', A, 0x6c, 0.0178, 0.0251)
    struct.pack_into('<2H', A, 0x94, 32767, 32767)
    A[0x54] = 0x02 if d3 else 0
    A[0x56] = 0x38          # the bits above the flux number, as most Cold War blocks have them
    struct.pack_into('<I', A, 0x54, struct.unpack_from('<I', A, 0x54)[0] | (flux << 15))
    struct.pack_into('<Q', A, 0x08, duck)
    struct.pack_into('<H', A, 0x90, flux_ms)
    A[0xc0], A[0xc1] = thr
    A[0xc5], A[0xc6] = 40, 80          # PriorityMin / Max (a 3D priority-limited alias with equal ones is bo3_limits S8)
    A[0xcd] = 0x07
    return bytes(A)


m = audio.mapping()
with tempfile.TemporaryDirectory() as td:
    bo3 = Path(td) / 'bo3'
    dk = bo3 / 'share' / 'raw' / 'sound' / 'ducks'
    dk.mkdir(parents=True)
    for n in ('prj_impact', 'exp_grenade', 'cp_aquifer_pip_HeroLocation'):
        (dk / (n + '.duk')).write_text('{ "Name" : "%s" }' % n, encoding='utf8')
    (dk / 'dummy').write_text('', encoding='utf8')
    ducks, ddir = audio.bo3_ducks(bo3)
    check('BO3 ducks: every .duk of the ducks folder, nothing else', ddir == dk and sorted(ducks.values()) == ['cp_aquifer_pip_HeroLocation', 'exp_grenade', 'prj_impact'], ducks)
    check('no BO3 folder: no ducks, said by the folder being None', audio.bo3_ducks(Path(td) / 'nothing') == ({}, None))

    # Duck: Cold War sets top bits the name's hash does not have (8 forms seen); the compare is on 60 bits
    impact = (fnv64('prj_impact') & audio.M60) | (0x6 << 60)
    row, _c = audio.decode(block(duck=impact), '0', m, ducks)
    check('Duck: the hash of a duck BO3 has -> its name (top bits ignored)', row['Duck'] == 'prj_impact', row['Duck'])
    row, _c = audio.decode(block(duck=fnv64('cp_aquifer_pip_herolocation')), '0', m, ducks)
    check('Duck: written as BO3 spells the file (hash of the lower-case name)', row['Duck'] == 'cp_aquifer_pip_HeroLocation', row['Duck'])
    over = fnv64('cmn_duck_override')
    row, _c = audio.decode(block(duck=over), '0', m, ducks)
    check('Duck: a duck BO3 does not have -> empty', row['Duck'] == '', row['Duck'])
    row, _c = audio.decode(block(duck=impact), '0', m, None)
    check('Duck: no BO3 duck list -> empty', row['Duck'] == '', row['Duck'])
    row, _c = audio.decode(block(), '0', m, ducks)
    check('Duck: no duck -> empty', row['Duck'] == '', row['Duck'])

    # Flux
    rows = {n: audio.decode(block(flux=n, flux_ms=4500), '0', m, ducks)[0] for n in range(10)}
    check('FluxType: 0 none (empty, as BO3\'s own rows), 1 left_player, 3 right_player (the pairs)',
          (rows[0]['FluxType'], rows[1]['FluxType'], rows[3]['FluxType']) == ('', 'left_player', 'right_player'), [rows[k]['FluxType'] for k in range(10)])
    check('FluxType: snd_convert\'s order 2 center_player, 4 random_player, 5 left_shot, 6 center_shot, 7 right_shot, 8 random_direction',
          [rows[k]['FluxType'] for k in (2, 4, 5, 6, 7, 8)] == ['center_player', 'random_player', 'left_shot', 'center_shot', 'right_shot', 'random_direction'])
    check('FluxType: a number past 8 is written as none', rows[9]['FluxType'] == '', rows[9]['FluxType'])
    A = bytearray(block())
    A[0x55] |= 0x80
    A[0x56] = (A[0x56] & 0xF8) | 0x3
    check('FluxType: bit 7 of u8@0x55 is the LOW bit, the low 3 bits of u8@0x56 the rest (0x55 bit 7 + 0x56 = 3 -> 7 right_shot)',
          audio.decode(bytes(A), '0', m, ducks)[0]['FluxType'] == 'right_shot')
    A[0x55] &= 0x7F
    A[0x56] = (A[0x56] & 0xF8) | 0x4
    check('FluxType: 8 has bit 7 CLEAR and is on (zm_sat amb_hawk / amb_gust_sand_dunes): random_direction',
          audio.decode(bytes(A), '0', m, ducks)[0]['FluxType'] == 'random_direction')
    check('FluxTime: u16@0x90 in ms as it is', rows[1]['FluxTime'] == '4500' and audio.decode(block(), '0', m, ducks)[0]['FluxTime'] == '0')

    # thresholds
    got = [audio.decode(block(thr=t), '0', m, ducks)[0] for t in ((0, 255), (38, 178), (63, 191), (127, 204), (89, 230))]
    check('PriorityThresholdMin / Max: u8 / 255 to 2 decimals, written as BO3 writes them (0 / 1, 0.15 / 0.7, 0.25 / 0.75, 0.5 / 0.8, 0.35 / 0.9)',
          [(g['PriorityThresholdMin'], g['PriorityThresholdMax']) for g in got] == [('0', '1'), ('0.15', '0.7'), ('0.25', '0.75'), ('0.5', '0.8'), ('0.35', '0.9')],
          [(g['PriorityThresholdMin'], g['PriorityThresholdMax']) for g in got])
    held = audio.decode(block(thr=(204, 178)), '0', m, ducks)[0]
    check('a threshold min above the max is held at the max (snd_convert refuses min > max)', (held['PriorityThresholdMin'], held['PriorityThresholdMax']) == ('0.7', '0.7'),
          (held['PriorityThresholdMin'], held['PriorityThresholdMax']))
    check('the volume columns are not touched by the new ones', audio.decode(block(), '0', m, ducks)[0]['VolMin'] == audio.decode(block(), '0', m)[0]['VolMin'])

    # plan -> rows -> report
    def alias(name, *blocks):
        return {'%016x' % audio.fnv63(name): {'name': name, 'variants': [
            {'file_hash': '%015x' % (audio.fnv63(name + str(i)) & audio.M60), 'path': 'amb/x/%s_%d.snd' % (name, i), 'frames': 9000, 'rate': 48000,
             'channels': 1, 'stream_key': '0', 'A': b.hex()} for i, b in enumerate(blocks)]}}
    unnamed = 0x0123456789abcde
    bank = {'zone': 'mp_t', 'zones_read': ['mp_t'], 'rooms': [], 'aliases': {}}
    bank['aliases'].update(alias('prj_bullet_impact', block(duck=impact), block(duck=impact)))
    bank['aliases'].update(alias('wpn_grenade_bounce', block(duck=over), block(duck=unnamed)))
    bank['aliases'].update(alias('amb_hawk', block(flux=8, flux_ms=7000, thr=(0, 204))))
    bank['aliases'].update(alias('amb_odd', block(flux=11, flux_ms=100, thr=(230, 178))))
    need = dict(hashes={audio.fnv63(n) & audio.M60: ['looper'] for n in ('prj_bullet_impact', 'wpn_grenade_bounce', 'amb_hawk', 'amb_odd')}, names={}, rooms={})
    p = audio.plan(bank, need, 'mp_t', m, ducks)
    files_ok = {fh: 'cw\\mp_t\\x\\%s.wav' % fh for fh in p['files']}

    def lookup(hs):
        return {h: 'cmn_duck_override' for h in hs if h == over & audio.M60}, 'test name db'
    cr = audio.column_report(p, files_ok, dk, lookup)
    check('report: ducks written by name and rows', cr['ducks']['written'] == {'prj_impact': 2}, cr['ducks']['written'])
    left = cr['ducks']['left']
    e_over, e_un = left.get('%016x' % (over & audio.M60)), left.get('%016x' % unnamed)
    check('report: a Cold War duck BO3 lacks is named (name db) and why', e_over is not None and e_over['cw_name'] == 'cmn_duck_override'
          and 'no cmn_duck_override.duk' in e_over['why'] and e_over['aliases'] == ['wpn_grenade_bounce'], e_over)
    check('report: a duck nobody names is left out with its hash', e_un is not None and e_un['cw_name'] is None and 'no duck name' in e_un['why'], e_un)
    lost = ' | '.join(cr['lost'])
    check('report: the lost list says the ducks left EMPTY (2 rows, both named)', '2 sound rows start a duck Black Ops 3 does not have' in lost
          and 'cmn_duck_override x1' in lost and 'duck #%016x x1' % unnamed in lost, lost)
    check('report: flux on counted by type; a number past 8 said', cr['flux']['on'] == {'random_direction': 1} and '11' in cr['flux']['unknown']
          and 'flux number past the 8 BO3 names' in lost, cr['flux'])
    check('report: a threshold min held at the max is said', cr['threshold_held'] == ['amb_odd'] and 'PriorityThresholdMin above the max' in lost, cr['threshold_held'])
    cr0 = audio.column_report(p, files_ok, None, None)
    check('report: no BO3 ducks folder -> every duck left out says so', all('folder' in e['why'] for e in cr0['ducks']['left'].values()))
    cr1 = audio.column_report(p, {}, dk, lookup)
    check('report: only rows that are written count (no files -> nothing)', not cr1['ducks']['written'] and not cr1['ducks']['left'] and not cr1['lost'])

    text, written = audio.alias_rows(p, 'mp_t', files_ok)
    rd = list(csv.DictReader(io.StringIO(text)))
    hdr = text.split('\r\n')[0].split(',')
    order = [hdr.index(c) for c in ('Duck', 'PriorityThresholdMin', 'PriorityThresholdMax', 'FluxType', 'FluxTime')]
    check('CSV: the columns in BO3\'s order (Duck .. PriorityThreshold .. FluxType, FluxTime)', order == sorted(order) and hdr[order[3] + 1] == 'FluxTime', order)
    hawk = next(r for r in rd if r['Name'] == 'amb_hawk')
    check('CSV: the hawk row carries random_direction / 7000 / 0 / 0.8', (hawk['FluxType'], hawk['FluxTime'], hawk['PriorityThresholdMin'], hawk['PriorityThresholdMax'])
          == ('random_direction', '7000', '0', '0.8'), hawk)
    check('CSV: Duck written on the 2 prj_impact rows only', [r['Duck'] for r in rd].count('prj_impact') == 2 and sum(1 for r in rd if r['Duck']) == 2)
    pkg = Path(td) / 'pkg'
    f = pkg / 'bo3' / 'share' / 'raw' / 'sound' / 'aliases' / 'mp_t_cw.csv'
    f.parent.mkdir(parents=True)
    f.write_bytes(text.encode('utf8'))
    probs = bo3_limits.check_aliases(pkg)
    check('bo3_limits finds nothing to stop a link in the new columns (S6 min / max)', not probs, probs)

# BO3's own column order, when Black Ops 3 is on this PC
from cwbo3 import templates  # noqa: E402
g = templates.bo3_folder()
if g is not None and (g / 'share' / 'raw' / 'sound' / 'aliases').is_dir():
    ours = audio.header()
    hs = {}
    for f in (g / 'share' / 'raw' / 'sound' / 'aliases').glob('*.csv'):
        h = next(csv.reader(io.StringIO(f.read_text(encoding='utf8', errors='replace'))), None)
        if h and 'FluxType' in h:
            hs[tuple(h)] = hs.get(tuple(h), 0) + 1
    top = max(hs, key=hs.get) if hs else ()
    check('our alias header = the header most of Treyarch\'s alias CSVs use (%d of %d files)' % (hs.get(top, 0), sum(hs.values())), list(top) == ours)
    real, _d = audio.bo3_ducks(g)
    check('this PC\'s BO3 has prj_impact / exp_medium / exp_grenade ducks and no cmn_duck_override', {'prj_impact', 'exp_medium', 'exp_grenade'} <= set(real.values())
          and 'cmn_duck_override' not in real.values(), len(real))
else:
    print('skip BO3 header / ducks check: no Black Ops III folder found on this PC')

# the rules file carries every new column with its numbers
cols = m['columns']
check('rules/cw_sound_mapping.json has the 5 columns with field, status, evidence and the pair numbers',
      all(k in cols and cols[k].get('field') and cols[k].get('status') and cols[k].get('evidence') and cols[k].get('pairs_all') == 283
          for k in ('Duck', 'FluxType', 'FluxTime', 'PriorityThresholdMin', 'PriorityThresholdMax')))
check('rules: the FluxType table is the one the writer uses', [cols['FluxType']['table'][str(i)] for i in range(9)] == list(audio.FLUX_TYPES))
src = (PLUGIN / 'cwbo3' / 'audio.py').read_text(encoding='utf8')
check('apply() reads BO3\'s ducks, passes them to plan, reports the columns (log, lost, report/sounds.json)',
      'ducks, ducks_dir = bo3_ducks()' in src and 'plan(bank, need, name, ducks=ducks)' in src and 'column_report(p, files_ok, ducks_dir, cw_sound_names)' in src
      and "ducks=rep['columns_new']['ducks']" in src)

# measured on the pairs (author's research data; any PC that has it)
pairs = os.environ.get('CWBO3_SOUND_PAIRS')
if pairs and Path(pairs).is_file():
    rows = list(csv.DictReader(open(pairs, encoding='utf8')))
    n = len(rows)
    agree = dict(Duck=0, FluxType=0, FluxTime=0, PriorityThresholdMin=0, PriorityThresholdMax=0)
    real = audio.bo3_ducks(g)[0] if g is not None else {}          # the rule as the export runs it: this PC's BO3 ducks
    for r in rows:
        rr = audio.decode(bytes.fromhex(r['cw_A_hex']), '0', m, real)[0]
        for k in agree:
            want = r['bo3_' + k] or {'FluxTime': '0'}.get(k, '')
            agree[k] += (rr[k] == want) if k in ('Duck', 'FluxType') else (abs(float(rr[k]) - float(want)) < 1e-9)
    print('   pairs: ' + ', '.join('%s %d of %d' % (k, v, n) for k, v in agree.items()))
    check('the pairs: Duck >= 277, FluxType 283, FluxTime >= 281, threshold min >= 215, max >= 245 of 283',
          agree['Duck'] >= 277 and agree['FluxType'] == 283 and agree['FluxTime'] >= 281 and agree['PriorityThresholdMin'] >= 215
          and agree['PriorityThresholdMax'] >= 245 and n == 283, agree)
else:
    print('skip the pairs: set CWBO3_SOUND_PAIRS=<calibration_pairs.csv> to measure the rules on them')

print('\n%d ok, %d bad' % (ok, bad))
sys.exit(1 if bad else 0)
