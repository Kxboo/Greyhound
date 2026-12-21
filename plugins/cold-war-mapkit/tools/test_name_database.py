r"""(2026-12-10) The name database for every user: Greyhound's bundled names when echo000 is not installed, and the echo000 install.

A user's first export stopped ("NOT STARTED: the placed models of this map could not be listed (prepared)"): the Map Kit forced the echo000 name
list, which only the author had, Greyhound refused it (exit 99) and reading superterrain_cli.log then failed with "Permission denied", which hid
why. No game, no network: a made-up Greyhound folder and a small cod-name-db zip shaped like GitHub's download.
    <Greyhound>\tools\runtime\python.exe -I tools\test_name_database.py
"""
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
ok = bad = 0


def check(what, cond, detail=''):
    global ok, bad
    print(('ok   ' if cond else 'BAD  ') + what + ('' if cond else '   ' + str(detail)[:400]))
    ok, bad = ok + bool(cond), bad + (not cond)


def fnv(b):
    v = 0xCBF29CE484222325
    for x in b:
        v = ((v ^ x) * 0x100000001B3) & ((1 << 64) - 1)
    return v & ((1 << 60) - 1)


here = Path(sys.executable).resolve().parents[2]          # <Greyhound>\tools\runtime\python.exe -> <Greyhound>
tmp = Path(tempfile.mkdtemp(prefix='cw_namedb_test_'))
try:
    gh = tmp / 'Greyhound'
    (gh / 'package_index').mkdir(parents=True)
    (gh / 'Greyhound.exe').write_bytes(b'')
    for rel in ('tools/tool_bootstrap.py', 'tools/shared/name_db', 'plugins/cold-war-bo3-materials/vendor/lz4'):
        src = here / rel
        if not src.exists():
            src = PLUGIN.parents[1] / rel if not rel.startswith('plugins') else PLUGIN.parent / rel[len('plugins/'):]
        dst = gh / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        (shutil.copytree if src.is_dir() else shutil.copy2)(src, dst)
    names = {'fnv1a_xanims': ['ai_zombie_walk'], 'fnv1a_ximages': ['i_t9_concrete_c'], 'fnv1a_xmaterials': ['mtl_t9_concrete_floor', 'mtl_bad'],
             'fnv1a_xmodels': ['p9_vcr_retro_01'], 'fnv1a_xsounds': ['amb_wind']}
    z = tmp / 'cod-name-db-main.zip'
    with zipfile.ZipFile(z, 'w') as zf:
        for stem, ns in names.items():
            rows = ''.join('%x,%s\n' % (fnv(n.encode()), n) for n in ns if n != 'mtl_bad') + ('%x,%s\n' % (123, 'mtl_bad') if 'mtl_bad' in ns else '')
            zf.writestr('cod-name-db-main/csv/%s.csv' % stem, rows)
    code = r'''
import sys, json
sys.path.insert(0, %r)
from mapkit_core import common, namedb, gh
out = dict(before=common.NAME_DB, ready0=common.echo000_ready(), gh0=gh.NAME_DB)
lines = []
out['installed'] = namedb.install(say=lines.append, source=%r)
out['ready1'] = common.echo000_ready()
out['offer'] = namedb.offer(say=lines.append, ask=False)
out['gh1'] = gh.NAME_DB
out['lines'] = lines
print(json.dumps(out))
''' % (str(PLUGIN), str(z))
    env = dict(os.environ, GREYHOUND_EXE=str(gh / 'Greyhound.exe'))
    env.pop('CW_NAME_DB', None)
    r = subprocess.run([sys.executable, '-I', '-c', code], capture_output=True, text=True, env=env, cwd=str(PLUGIN))
    import json
    try:
        res = json.loads(r.stdout.strip().splitlines()[-1])
    except Exception:          # noqa: BLE001
        res = {}
    check('a fresh Greyhound without echo000 uses the bundled names (never the missing echo000)', res.get('before') == 'bundled' and res.get('gh0') == 'bundled'
          and res.get('ready0') is False, (res, r.stderr[-400:]))
    check('echo000 installs from a GitHub-shaped zip with Greyhound\'s own importer', res.get('installed') is True and res.get('ready1') is True,
          (res.get('lines'), r.stderr[-400:]))
    check('once installed the export uses it without asking, in every module', res.get('offer') == 'echo000' and res.get('gh1') == 'echo000', res)
    check('the tables are all there, nothing half-built left beside them', all((gh / 'package_index/echo000_bo4' / f).is_file() for f in (
        'fnv1a_xanims.wni', 'fnv1a_ximages.wni', 'fnv1a_xmaterials.wni', 'fnv1a_xmodels.wni', 'fnv1a_xsounds.wni', 'source.json'))
          and not (gh / 'package_index/echo000_bo4.new').exists())
finally:
    shutil.rmtree(tmp, ignore_errors=True)

g = (PLUGIN / 'mapkit_core' / 'gh.py').read_text(encoding='utf8')
check('a failed pool listing says Greyhound\'s own words and never dies reading its log', 'said = ((err or' in g and 'except OSError as e:' in g)
b = (PLUGIN / 'mapkit_core' / 'bo3map.py').read_text(encoding='utf8')
check('the export window offers echo000 and the NOT STARTED line names the failed step, why and the log', 'namedb.offer(' in b and "print('   Why: %s'" in b
      and 'The full log of that step' in b)
sys.path.insert(0, str(PLUGIN))
from mapkit_core.siblings import plugin_dir  # noqa: E402
m = (plugin_dir('cold-war-bo3-materials') / 'cwbo3' / 'mapexport.py').read_text(encoding='utf8')
check('the BO3 plug-in no longer defaults to echo000', "os.environ.get('CW_NAME_DB', 'echo000')" not in m)
print('%d ok, %d bad' % (ok, bad))
sys.exit(1 if bad else 0)
