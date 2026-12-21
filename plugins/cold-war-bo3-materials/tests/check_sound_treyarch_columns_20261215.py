"""(2026-12-15 night, the user: "write probability from Cold War, decode curves and pans, and stop leaving cells to unknown defaults")
rules/cw_sound_globals.json + audio.treyarch_columns / decode: Pan from Cold War's pan index (alias byte 0xC8), Probability (u8 0xC2 / 255),
StopOnEntDeath / Timescale (flags u32 0x54 bits 8 / 9), curves + switches Cold War has no field for at Treyarch's usual values (curves on
3d rows only, as Treyarch). Synthetic settings blocks only (no game files)."""
import csv
import io
import json
import struct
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


g = audio.sound_globals()
text = (PLUG / 'rules' / 'cw_sound_globals.json').read_text(encoding='utf8')
ok(':\\' not in text and ':/' not in text, 'the rules name no folder of any PC')
pans = [p['name'] for p in g['pans']]
ok(len(pans) == 63 and pans[0] == 'default' and pans[25] == 'quad' and pans[8] == 'front' and pans[24] == 'lfe', 'Cold War pan table: 63, default / front / lfe / quad at 0 / 8 / 24 / 25')
ok(len(g['duck_groups']) == 40 and g['duck_groups'][0]['name'] == 'duk_ambience' and g['duck_groups'][0]['to_bo3'] == 'snp_ambience', 'duck groups: 40, duk_ambience -> snp_ambience')
ok(sum(1 for r in g['reverbs'] if r['name'] == 'mp_final_killcam' and r['near'][:2] == [0.2, 0.66]) == 1, 'reverb blocks: mp_final_killcam = BO3\'s near values')
hdr = audio.header()
cols = set(g['treyarch_usual']['all']) | set(g['treyarch_usual']['3d']) | set(g['treyarch_usual']['2d']) | {'Pan', 'Probability', 'StopOnEntDeath', 'Timescale'}
ok(cols <= set(hdr), 'every column written is in the BO3 alias header: %s' % sorted(cols - set(hdr)))
ok({g['treyarch_usual']['3d'][c] for c in ('DryMinCurve', 'DryMaxCurve', 'WetMinCurve', 'WetMaxCurve')} <= set(g['bo3_curves']), 'the curves named are BO3 curves')


def block(pan=0, prob=255, flags=0, d3=True):
    A = bytearray(0xd0)
    struct.pack_into('<I', A, 0x54, flags | (0x02 if d3 else 0))
    A[0xc8], A[0xc2], A[0xc1] = pan, prob, 255
    return bytes(A)


t, miss = audio.treyarch_columns(block(pan=25, prob=128, flags=(1 << 8) | (1 << 9)))
ok(t['Pan'] == 'quad' and miss is None, 'pan index 25 -> quad')
ok(t['Probability'] == '0.5', 'Probability 128 / 255 -> 0.5 (%s)' % t['Probability'])
ok(t['StopOnEntDeath'] == 'yes' and t['Timescale'] == 'yes', 'flags bits 8 / 9 -> StopOnEntDeath / Timescale yes')
t2, _ = audio.treyarch_columns(block(flags=0))
ok(t2['StopOnEntDeath'] == 'no' and t2['Timescale'] == 'no' and t2['Probability'] == '1', 'bits clear -> no / no, Probability 255 -> 1')
ok(t2['DryMinCurve'] == 'allon' and t2['WetMaxCurve'] == 'default' and t2['OcclusionLevel'] == '0.2', '3d: curves allon / default, occlusion 0.2')
t3, _ = audio.treyarch_columns(block(d3=False))
ok('DryMinCurve' not in t3 and t3['OcclusionLevel'] == '0.25' and t3['Pauseable'] == 'yes' and t3['IsBig'] == 'no', '2d: no curves (as Treyarch), occlusion 0.25, switches set')
unnamed = next(i for i, p in enumerate(pans) if not p)
t4, miss4 = audio.treyarch_columns(block(pan=unnamed))
ok(t4['Pan'] == 'default' and miss4 == 'index %d' % unnamed, 'a pan BO3 has no name for -> default, said (%s)' % miss4)
# decode() carries them and the csv writer drops the helper key
m = json.loads((PLUG / 'rules' / 'cw_sound_mapping.json').read_text(encoding='utf8'))
row, code = audio.decode(block(pan=8), '0', m)
ok(row['Pan'] == 'front' and row['PanType'] == '3d' and row['_pan_missing'] is None, 'decode(): Pan front on a 3d sound')
buf = io.StringIO()
w = csv.DictWriter(buf, fieldnames=hdr, lineterminator='\r\n', extrasaction='ignore')
w.writeheader()
r = dict.fromkeys(hdr, '')
r.update(row)
w.writerow(r)
written = next(csv.DictReader(io.StringIO(buf.getvalue())))
ok('_pan_missing' not in buf.getvalue() and written['Pan'] == 'front' and written['ContinuousPan'] == 'yes', 'the alias file gets the columns, not the helper key')
print('%d bad' % bad)
sys.exit(1 if bad else 0)
