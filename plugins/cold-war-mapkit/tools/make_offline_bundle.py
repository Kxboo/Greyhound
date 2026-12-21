"""Put the offline map toolkit inside the Map Kit plugin, so "Prepare Cold War maps for offline use" needs nothing but the user's game folders.

    python tools/make_offline_bundle.py <the toolkit's share zip>        (made by the toolkit: python export_map.py --share <folder>)

Writes offline_toolkit.zip and offline_toolkit.json beside mapkit.py. In the bundle: cw_map_export (the toolkit) and cw_offline_probe (the
reader with its helper programs, the zone layout profile, the asset names). Left out: the copy of the Cold War to BO3 plug-in (it is beside
the Map Kit already) and the package reader DLL (the bo4-offline-export plug-in beside the Map Kit has it; the toolkit finds it there).
Nothing of the PC it was made on is in it: the share zip is checked for that when it is made. Never in it either: backups (*.before_*, *.bak),
__pycache__ / *.pyc, logs, and wolff's GDT porting tables (profiles/t9/gdt; the zone walker does not read them). Third-party notices:
cw_offline_probe/SOURCES.txt with the wolff (GPL-3) and CascLib (MIT) licences, written by the toolkit's make_share.py.
"""
import hashlib
import json
import sys
import time
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]


def main():
    if len(sys.argv) != 2 or not Path(sys.argv[1]).is_file():
        sys.exit(__doc__)
    src = zipfile.ZipFile(sys.argv[1])
    out = HERE / 'offline_toolkit.zip'
    n = size = 0
    h = hashlib.sha256()
    with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for i in sorted(src.infolist(), key=lambda x: x.filename):
            name = i.filename
            if i.is_dir() or not name.startswith(('cw_map_export/', 'cw_offline_probe/')) or name.lower().endswith('/bin/bo4_reader.dll') or '..' in name.split('/'):
                continue
            parts = name.split('/')
            if (any(p == '__pycache__' or '.before_' in p for p in parts) or name.endswith(('.pyc', '.bak', '.log'))
                    or name.startswith('cw_offline_probe/bin/profiles/t9/gdt/')):          # backups, caches, logs; wolff's GDT porting tables (zonewalk / zonereads never read them)
                print('left out: %s' % name)
                continue
            data = src.read(i)
            z.writestr(zipfile.ZipInfo(name, date_time=i.date_time), data, compress_type=zipfile.ZIP_STORED if name.endswith('.xz') else zipfile.ZIP_DEFLATED)
            h.update(name.encode() + b'\0' + data)
            n += 1
            size += len(data)
    with zipfile.ZipFile(out) as z:
        names = set(z.namelist())
    for need, why in (('cw_offline_probe/SOURCES.txt', 'the third-party source notice'), ('cw_offline_probe/bin/WOLFF_LICENSE_GPL3.txt', 'the wolff licence (GPL-3)')):
        if need not in names and any(n.startswith(('cw_offline_probe/bin/zone', 'cw_offline_probe/cw_casc')) for n in names):
            print('WARNING: %s is not in the bundle (%s): make the share zip again with the current make_share.py' % (need, why))
    info = dict(id=h.hexdigest()[:16], made=time.strftime('%Y-%m-%d'), files=n, megabytes=round(size / 2 ** 20, 1), zip_megabytes=round(out.stat().st_size / 2 ** 20, 1))
    (HERE / 'offline_toolkit.json').write_text(json.dumps(info, indent=1) + '\n', encoding='utf8')
    print('%s: %d files, %.1f MB (%.1f MB unpacked), id %s' % (out.name, n, info['zip_megabytes'], info['megabytes'], info['id']))


if __name__ == '__main__':
    main()
