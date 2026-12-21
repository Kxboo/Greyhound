r"""Build rules/cw_techset_cull.json: Cold War techset name hash -> 1 (back faces culled) / 0 (two-sided).

Source: the techset records of the game's patched techset zones, read by the offline zone reader (cw_matconst.MatConst.tech_records; the toolkit's
'cw_probe' folder). The flag is bit 0 of byte +0x12 of the techset record (2026-11-29, 7,518 techsets of every zone): set on 91,428 opaque materials
(0.8 % of them foliage), clear on 3,375 (50 % foliage, curtains / paper / wires over-represented) and on every alpha-tested techset; mp_sm_vault's
chain-link sheet (a single 48-triangle layer, seen from both sides in Cold War) has it clear, the stair railing metal set.
usage: python -I build_techset_cull.py [techsets pickle made by the reader step] [out]
   or: python -I build_techset_cull.py --from-zones [out]     (loads every techset zone: ~10 min from a USB disk)"""
import json, os, sys, pickle
from pathlib import Path
out = Path(__file__).resolve().parents[1] / 'rules' / 'cw_techset_cull.json'
args = [a for a in sys.argv[1:] if not a.startswith('--')]
if '--from-zones' in sys.argv:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from _local import folder  # noqa: E402
    here = folder('cw_probe', None, 'the offline reader folder'); os.chdir(here); sys.path.insert(0, str(here))
    import cw_matconst as cm
    mc = cm.MatConst(); mc._load_techsets()
    table = {}
    for h, lst in mc.tech.items():
        tz, R = ([x for x in lst if x[0].tier == 0] or lst)[0]
        table['%x' % h] = int(tz.raw[R + 0x12] & 1)
    if args: out = Path(args[0])
else:
    T = pickle.load(open(args[0], 'rb'))
    table = {h: int(v['hdr'][0x12] & 1) for h, v in T.items()}
    if len(args) > 1: out = Path(args[1])
doc = dict(schema='cw-techset-cull-v1', note='Cold War techset hash -> 1 back faces culled, 0 two-sided (techset record byte +0x12 bit 0)',
           count=len(table), two_sided=sum(1 for v in table.values() if v == 0), techsets=dict(sorted(table.items())))
out.write_text(json.dumps(doc, separators=(',', ':')), encoding='utf8')
print(json.dumps({k: v for k, v in doc.items() if k != 'techsets'}), '->', out)
