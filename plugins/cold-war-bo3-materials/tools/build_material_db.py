r"""Build rules/cw_material_db.json.xz: per Cold War material name -> [techset hash, surface class, {shader constant: [floats]}, material hash],
packed by cwbo3/matdb.py (shared constant sets, hashes derived from the names; 2.4 MB for 174,846 materials).

Source: the offline zone reader's side files (shared_mats\patched_constants.json and patched_surface.json in the reader folder, written by
cw_matconst.py --catalog from the patched zones of the game install). Greyhound's own material text carries about five constants; with this file
cwbo3.convert.enrich() gives a live capture the same inputs an offline export has (layer scales, second-layer tint, roughness ranges, reveal ...).
Only decoded rows are taken (status 'decoded' / 'decoded_cb'); a material without constants still gets its techset and class.
The file written names no folder of this PC.
usage: python build_material_db.py [shared_mats folder] [out file]"""
import gzip, json, os, re, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _local import folder  # noqa: E402
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cwbo3 import matdb  # noqa: E402
src = Path(sys.argv[1]) if len(sys.argv) > 1 else folder('cw_probe', None, 'the offline reader folder') / 'shared_mats'
out = Path(sys.argv[2] if len(sys.argv) > 2 else Path(__file__).resolve().parents[1] / 'rules' / 'cw_material_db.json.xz')
C = json.load(open(src / 'patched_constants.json'))['materials']
S = json.load(open(src / 'patched_surface.json')); S = S.get('materials', S)
db = {}; skipped = 0
RENAME = {'const_54b415b9': 'colorTintColorLight'}          # names found after the catalog was written (the name's hash is the number)
for name, row in C.items():
    if not isinstance(row, dict) or re.fullmatch(r'[0-9a-f]{6,16}', name):          # the files also key rows by bare hash: names only
        continue
    consts = row.get('constants') or {}
    if row.get('status') not in (None, 'decoded', 'decoded_cb', 'no_serialized_constants') and consts:
        skipped += 1; consts = {}
    clean = {}
    for k, v in consts.items():
        if isinstance(v, list) and v and all(isinstance(x, (int, float, bool)) for x in v):
            clean[RENAME.get(k, k)] = [round(float(x), 7) for x in v]
    cls = (S.get(name) or {}).get('family')
    db[name] = [row.get('techset_hash'), cls, clean, row.get('material_hash')]          # the hash: Greyhound names a material it has no name for xmaterial_<hash>
# keys the catalog does not list for a material, from the older zm_silver capture (the offline exporter fills the same way: catalog first)
TINTS = ('colorTint', 'colorTintSoftLight', 'colorTintColorLight')
OLD = Path(sys.argv[3] if len(sys.argv) > 3 else src.parent / 'continuation-20261112' / 'constants-extended.json'); filled = 0
if OLD.is_file():
    for name, row in json.load(open(OLD))['materials'].items():
        if name in db:
            for k, v in (row.get('constants') or {}).items():
                k = RENAME.get(k, k)
                if k in TINTS and any(t in db[name][2] for t in TINTS): continue          # the old file calls the soft-light / colour-light tint 'colorTint'
                if k not in db[name][2] and isinstance(v, list) and v and all(isinstance(x, (int, float, bool)) for x in v):
                    db[name][2][k] = [round(float(x), 7) for x in v]; filled += 1
print('constants filled from', OLD, ':', filled)
by_hash = {int(r['material_hash'], 16): r for r in S.values() if r.get('material_hash')}          # some rows are keyed by their hash only
surface = {n: (int(r['surface_flags'], 16) >> 20) & 0x3F for n, r in ((n, S.get(n) or by_hash.get(int(db[n][3], 16)) or {}) for n in db) if r.get('surface_flags')}          # (2026-12-20) record +0x20, bits 20..25
n_json = matdb.dump(db, out, note='Cold War materials of one install (every zone, final game version): techset, surface class, shader constants, surface type', surface=surface)
check = matdb.load(out); wrong = sum(1 for n, row in db.items() if check[n][:3] != [row[0], row[1], row[2]])          # read it back: every row as it was given
if wrong: sys.exit('%d rows read back differently: the file is not usable' % wrong)
print(json.dumps(dict(out=str(out), materials=len(db), with_constants=sum(1 for v in db.values() if v[2]), with_class=sum(1 for v in db.values() if v[1]), rows_not_trusted=skipped,
                      json_mb=round(n_json / 2**20, 1), file_mb=round(os.path.getsize(out) / 2**20, 2), read_back='same')))
