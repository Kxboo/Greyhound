r"""Build rules/cw_asset_zones.json.xz: which Cold War MAP zones hold each picture, model, material and sound file (by name hash).
(2026-12-08, the standard "anything that requires a prepare": a fresh PC has only the map's own zone and the shared zones prepared; a
picture / model / material / sound file the map uses that lives in ANOTHER zone is then found through this index, and exactly that one zone
is prepared - zones.prepare_holders.) Shared zones (*_common, core_*) are left out: they are prepared for every map anyway.
Read from the zones prepared on this PC: the first 8 bytes (the 60-bit name hash) of every image / xmodel / material / sound_asset record
in each zone's asset list (patched/<zone>.tsv). Checked on a sample: a name's FNV-1a 64 & 2^60-1 is that value.

    python tools/build_asset_zone_index.py [--probe <offline reader folder>]
"""
import json
import lzma
import struct
import sys
import time
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN))
from cwbo3 import gamepictures  # noqa: E402

KINDS = ('image', 'xmodel', 'material', 'sound_asset')
M60 = (1 << 60) - 1
probe = Path(sys.argv[sys.argv.index('--probe') + 1]) if '--probe' in sys.argv else gamepictures.probe_folder()
if probe is None:
    sys.exit('the offline reader folder is not set up on this install')
sys.path.insert(0, str(probe))
from cw_pzones import all_zones  # noqa: E402


def fnv60(n):
    v = 0xcbf29ce484222325
    for c in n.lower().encode():
        v = ((v ^ c) * 0x100000001b3) & 0xffffffffffffffff
    return v & M60


t0 = time.time()
index = {k: {} for k in KINDS}
names = []
for name, zf, tsv in all_zones():
    if name.endswith('_common') or name.startswith('core_'):
        continue
    zp, tp = probe / zf, probe / 'patched' / tsv
    if not (zp.is_file() and tp.is_file()):
        continue
    rows = []
    for line in open(tp, encoding='utf-8', errors='replace'):
        r = line.rstrip('\r\n').split('\t')
        if len(r) > 4 and r[1] in KINDS:
            try:
                rows.append((int(r[3]), r[1]))
            except ValueError:
                pass
    rows.sort()
    zi = len(names)
    names.append(name)
    n = 0
    with open(zp, 'rb') as z:
        for s, kind in rows:
            z.seek(s)
            b = z.read(8)
            if len(b) == 8:
                h = struct.unpack('<Q', b)[0] & M60
                if h:
                    lst = index[kind].setdefault('%015x' % h, [])
                    if not lst or lst[-1] != zi:
                        lst.append(zi)
                    n += 1
    print('%-28s %6d records' % (name, n), flush=True)
# sanity: names known to be in these zones
for kind, nm in (('image', 'i_t7_asphalt_plain_01_g'), ('xmodel', 'p8_usa_light_fluorescent_hanging'), ('material', 'mc/mtl_p8_usa_light_fluorescent_hanging_glass01')):
    zs = [names[i] for i in index[kind].get('%015x' % fnv60(nm), [])]
    print('check %-8s %-50s -> %s' % (kind, nm, zs[:6] or 'NOT FOUND'))
doc = {'schema': 'cw-asset-zones-v1', 'made': time.strftime('%Y-%m-%d'), 'zones': names,
       'note': 'kind -> name hash (FNV-1a 64 of the lower-case name & 2^60-1, 15 hex; ximage_<hex> / xmodel_<hex> names are the hash) -> '
               'indexes into zones: the map zones that hold such a record (shared *_common / core_* zones left out)', 'kinds': index}
out = PLUGIN / 'rules' / 'cw_asset_zones.json.xz'
with lzma.open(out, 'wt', encoding='utf8', preset=9) as f:
    json.dump(doc, f, separators=(',', ':'))
print('%s from %d zones -> %s (%d KB) in %.0f s' % (', '.join('%s %d' % (k, len(v)) for k, v in index.items()), len(names), out,
                                                     out.stat().st_size // 1024, time.time() - t0))
