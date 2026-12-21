r"""Freeze what the LIVE route made for one map, as the reference an OFFLINE route must reproduce byte for byte.

    python tools\freeze_reference.py --cache <Map Kit cache folder of the map> --package <its BO3 package folder> --out <reference folder>
    python tools\freeze_reference.py --compare <reference folder> --cache <cache> --package <package>      (what differs, file by file)

--out gets:
    cache\              a COPY of the cache's live data (source\ and manifest.json): a later read of the map replaces the cache, never this
    manifest.json       every file of the cache copy and of the package: size + SHA-256, by path (the package itself is not copied: it stays
                        where the export put it, in its own dated folder, and is named here)
    READ ME.txt         what this is
Nothing here names a folder of this PC except what was given on the command line, and the manifest stores paths relative to them.
"""
import argparse
import hashlib
import json
import os
import shutil
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

SKIP = {'_work', 'viewer', 'logs', '__pycache__'}


def sha(f):
    h = hashlib.sha256()
    with open(f, 'rb') as fh:
        for b in iter(lambda: fh.read(1 << 20), b''):
            h.update(b)
    return h.hexdigest()


def files(root, skip=SKIP):
    root = Path(root)
    for dp, dns, fns in os.walk(root):
        dns[:] = [d for d in dns if d not in skip and not d.startswith('backup_')]
        for fn in fns:
            yield Path(dp) / fn


def manifest(root, skip=SKIP):
    root = Path(root)
    fl = sorted(files(root, skip))
    with ThreadPoolExecutor(4) as ex:          # D: is a USB disk: a few readers, not many
        hs = list(ex.map(sha, fl))
    return {f.relative_to(root).as_posix(): dict(size=f.stat().st_size, sha256=h) for f, h in zip(fl, hs)}


def freeze(a):
    cache, pkg, out = Path(a.cache), Path(a.package), Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    dst = out / 'cache'
    if dst.exists():
        sys.exit('%s already has a frozen cache: a reference is never overwritten (give another --out)' % out)
    shutil.copytree(cache, dst, ignore=lambda d, names: [n for n in names if n in SKIP])
    print('cache copied in %.0f s' % (time.time() - t0))
    doc = dict(schema='cw-live-reference-v1', made=time.strftime('%Y-%m-%d %H:%M'), map_id=cache.name, package_name=pkg.name,
               cache=manifest(dst), package=manifest(pkg, SKIP | {'report'}))
    (out / 'manifest.json').write_text(json.dumps(doc, indent=1), encoding='utf8')
    (out / 'READ ME.txt').write_text(
        'LIVE reference of the Cold War map %s, made %s with the game running on the map.\n\n'
        'cache\\          the Map Kit cache as the live read left it (placements, lights, effects, pictures, models)\n'
        'manifest.json   size and SHA-256 of every file of that cache and of the Black Ops 3 package (%s)\n\n'
        'An OFFLINE route (no game) is right for this map when it makes the same files: compare with\n'
        '   python tools\\freeze_reference.py --compare <this folder> --cache <offline cache> --package <offline package>\n' % (cache.name, doc['made'], pkg.name),
        encoding='utf8')
    print('reference frozen: %d cache files, %d package files -> %s (%.0f s)' % (len(doc['cache']), len(doc['package']), out, time.time() - t0))


def _same_name(k):
    """a model level file is named LOD<n> inside its model's folder since 2026-11-27 (it was <model>_LOD<n>): both spell the same file"""
    import re
    return re.sub(r'(?i)/([^/]+)/\1_(LOD\d+)\.(xmodel_bin|xmodel_export)$', lambda m: '/%s/%s.%s' % (m.group(1), m.group(2), m.group(3).lower()),
                  k).replace('.XMODEL_BIN', '.xmodel_bin')


def compare(a):
    ref = json.loads((Path(a.compare) / 'manifest.json').read_text(encoding='utf8'))
    rows = []
    for kind, root, skip in (('cache', a.cache, SKIP), ('package', a.package, SKIP | {'report'})):
        if not root:
            continue
        now = {_same_name(k): v for k, v in manifest(root, skip).items()}
        want = {_same_name(k): v for k, v in ref[kind].items()}
        same = sum(1 for k in want if k in now and now[k]['sha256'] == want[k]['sha256'])
        diff = sorted(k for k in want if k in now and now[k]['sha256'] != want[k]['sha256'])
        miss = sorted(k for k in want if k not in now)
        extra = sorted(k for k in now if k not in want)
        rows.append(dict(kind=kind, files=len(want), identical=same, different=diff, missing=miss, extra=extra))
        print('%-8s %6d files in the reference: %6d byte-identical, %5d different, %5d missing, %5d extra' % (kind, len(want), same, len(diff), len(miss), len(extra)))
        by = {}
        for k in diff + miss:
            top = '/'.join(k.split('/')[:3])
            by[top] = by.get(top, 0) + 1
        for top, c in sorted(by.items(), key=lambda kv: -kv[1])[:15]:
            print('      %5d not identical in %s' % (c, top))
    if a.report:
        Path(a.report).write_text(json.dumps(rows, indent=1), encoding='utf8')


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--cache')
    p.add_argument('--package')
    p.add_argument('--out')
    p.add_argument('--compare', metavar='REFERENCE')
    p.add_argument('--report', metavar='FILE.json')
    a = p.parse_args()
    if a.compare:
        compare(a)
    elif a.cache and a.package and a.out:
        freeze(a)
    else:
        p.error('give --cache, --package and --out (or --compare)')


if __name__ == '__main__':
    main()
