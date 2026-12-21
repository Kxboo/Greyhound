r"""Repack the material database: rules\cw_material_db.json.gz (v1) -> rules\cw_material_db.json.xz (v2, cwbo3\matdb.py), and prove the two say the same.

    python tools\pack_material_db.py [v1 file] [v2 file]      write the v2 file, then compare every row and every hash lookup with the v1 file
    python tools\pack_material_db.py --verify [v1 file] [v2 file]      only compare

build_material_db.py writes v2 directly; this is for a v1 file that already exists.
"""
import gzip
import json
import os
import sys
import time
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN))
from cwbo3 import matdb  # noqa: E402


def same(v1, db):
    """every v1 row and every '#hash' lookup of the v1 reader against the packed database -> (rows that differ, hash lookups that differ)"""
    bad = 0
    for n, row in v1.items():
        got = db.get(n)
        want = [row[0], row[1], {k: [float(x) for x in v] for k, v in (row[2] or {}).items()}, row[3].lstrip('0') if len(row) > 3 and row[3] else None]
        if got is None or got[:3] != want[:3] or (want[3] and got[3] != want[3]):
            bad += 1
            if bad <= 5:
                print('   differs:', n, json.dumps(got)[:200], '|', json.dumps(want)[:200])
    first = {}
    for n, row in v1.items():          # the v1 reader: the first name in file order with a hash answers for that hash
        if len(row) > 3 and row[3]:
            first.setdefault(row[3].lstrip('0'), n)
    bad_h, twice = 0, len(v1) - len(first)
    for h, n in first.items():
        got = db.by_hash(h)
        if got != n and (got is None or v1[got][:3] != v1[n][:3]):          # another name with the same hash and the same row is the same answer
            bad_h += 1
            if bad_h <= 5:
                print('   hash differs:', h, got, n)
    return bad, bad_h, twice


def main():
    a = [x for x in sys.argv[1:] if not x.startswith('--')]
    src = Path(a[0]) if a else PLUGIN / 'rules' / 'cw_material_db.json.gz'
    dst = Path(a[1]) if len(a) > 1 else PLUGIN / 'rules' / 'cw_material_db.json.xz'
    v1 = json.loads(gzip.open(src, 'rb').read())['materials']
    if '--verify' not in sys.argv:
        t = time.time()
        n = matdb.dump(v1, dst, note='Cold War materials of one install (every zone, final game version): techset, surface class, shader constants')
        print('written %s: %d materials, %.1f MB of JSON -> %.2f MB (%.0f s); the v1 file is %.2f MB' % (dst.name, len(v1), n / 2 ** 20, os.path.getsize(dst) / 2 ** 20, time.time() - t, os.path.getsize(src) / 2 ** 20))
    t = time.time()
    db = matdb.load(dst)
    t_load = time.time() - t
    t = time.time()
    db.by_hash('1')
    t_hash = time.time() - t
    bad, bad_h, twice = same(v1, db)
    print('load %.2f s, hash index %.2f s; %d materials; rows that differ from v1: %d; hash lookups that differ: %d (%d names share a hash with an earlier name)' % (t_load, t_hash, len(db), bad, bad_h, twice))
    print('rows whose hash does not follow from the name (stored):', len(db.d['hashes']))
    return 1 if bad or bad_h else 0


if __name__ == '__main__':
    sys.exit(main())
