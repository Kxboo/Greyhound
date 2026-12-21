"""(2026-12-13) the Map Kit unpacks its bundled offline toolkit again only when offline_toolkit.json's id changes (offline.py): the id must be the
hash of the zip's contents (tools/make_offline_bundle.py), or a user who unpacked an older bundle keeps the old readers (the world-surface colour
reader cw_const_sets v2 was put in the zip with the 12-12 id: users with that bundle would never get it)."""
import hashlib, json, sys, zipfile
from pathlib import Path
KIT = Path(__file__).resolve().parents[2] / 'cold-war-mapkit'
z = zipfile.ZipFile(KIT / 'offline_toolkit.zip')
h = hashlib.sha256()
for i in sorted(z.infolist(), key=lambda x: x.filename):
    if not i.is_dir():
        h.update(i.filename.encode() + b'\0' + z.read(i))
got, want = json.loads((KIT / 'offline_toolkit.json').read_text(encoding='utf8')).get('id'), h.hexdigest()[:16]
ok = got == want and "SCHEMA = 'cw-const-sets-v2'" in z.read('cw_offline_probe/cw_const_sets.py').decode('utf8')
print(('ok   ' if ok else 'BAD  ') + 'offline_toolkit.json id %s matches the zip (%s); the zip carries the world-surface colour reader' % (got, want))
sys.exit(0 if ok else 1)
