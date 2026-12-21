r"""Build rules/cw_sound_alias_zones.json.xz: for every Cold War sound alias defined in a MAP zone's sound bank, the zones that define it.
(2026-12-08, the user: the KGB outdoor wind "only IF its findable no matter what for any user") KGB's default room plays amb_kgb_ext_wind,
which KGB's own bank does not define (mp_kgb's and mp_sm_central's do). A fresh PC has only the map's own zone prepared, so the sound
reader cannot know where to look: with this index the sound pass prepares exactly the one zone that defines a missing room loop.
Shared zones (*_common, core_*) are left out: the reader always reads them. Read from the zones prepared on this PC (bank headers only).

    python tools/build_sound_alias_index.py [--probe <offline reader folder>]
"""
import json
import lzma
import os
import struct
import sys
import time
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN))
from cwbo3 import gamepictures  # noqa: E402

probe = Path(sys.argv[sys.argv.index('--probe') + 1]) if '--probe' in sys.argv else gamepictures.probe_folder()
if probe is None:
    sys.exit('the offline reader folder is not set up on this install')
sys.path.insert(0, str(probe))
from cw_pzones import all_zones  # noqa: E402
import cw_sound_banks as SB  # noqa: E402

t0 = time.time()
index, zones_read = {}, []
for name, zf, tsv in all_zones():
    if name.endswith('_common') or name.startswith('core_'):
        continue
    zp, tp = probe / zf, probe / 'patched' / tsv
    if not (zp.is_file() and tp.is_file()):
        continue
    banks, _sas = SB.tsv_rows(str(tp))
    n = 0
    with open(zp, 'rb') as z:
        for _bidx, s, e in banks:
            z.seek(s)
            b = z.read(min(e - s, 0x70 + 32 * 200000))
            if len(b) < 0x90:
                continue
            count = struct.unpack_from('<Q', b, 0x20)[0]
            if not 0 < count < 200000 or 0x70 + count * 32 > len(b):
                continue
            for i in range(count):
                h = struct.unpack_from('<Q', b, 0x70 + i * 32)[0] & ((1 << 63) - 1)
                index.setdefault('%016x' % h, []).append(name)
                n += 1
    zones_read.append(name)
    print('%-28s %6d aliases' % (name, n), flush=True)
names = sorted(zones_read)
pos = {z: i for i, z in enumerate(names)}
packed = {h: sorted({pos[z] for z in zs}) for h, zs in index.items()}
doc = {'schema': 'cw-sound-alias-zones-v1', 'made': time.strftime('%Y-%m-%d'), 'zones': names,
       'note': 'alias hash (63-bit, fnv1a64(lower(name)) & 0x7FFFFFFFFFFFFFFF, hex) -> indexes into zones: the map zones whose sound bank '
               'defines it (shared *_common / core_* zones left out)', 'aliases': packed}
out = PLUGIN / 'rules' / 'cw_sound_alias_zones.json.xz'
with lzma.open(out, 'wt', encoding='utf8') as f:
    json.dump(doc, f, separators=(',', ':'))
print('%d aliases from %d zones -> %s (%d KB) in %.0f s' % (len(packed), len(names), out, out.stat().st_size // 1024, time.time() - t0))
