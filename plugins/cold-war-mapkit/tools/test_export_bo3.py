"""The export-bo3 command with a stand-in for the game and for the exporter: what it decides (name, new or resume, destination, messages).
No game is read. Run: python tools/test_export_bo3.py <the cold-war-mapkit folder>"""
import io, json, os, shutil, sys, tempfile
from argparse import Namespace
from pathlib import Path
tmp = Path(tempfile.mkdtemp(prefix='bo3map_'))
os.environ['GREYHOUND_EXPORT_ROOT'] = str(tmp / 'exports_root')
os.environ['GREYHOUND_PLUGIN_DATA'] = str(tmp / 'pd')
os.environ['GREYHOUND_DIR'] = str(tmp / 'gh')
os.environ['CW_MAPKIT_CACHE'] = str(tmp / 'cache')
(tmp / 'gh').mkdir(); (tmp / 'gh' / 'Greyhound.exe').write_bytes(b'x')
(tmp / 'gh' / 'greyhound.json').write_text('{}', encoding='utf8')          # the test's own settings: not the ones chosen in the real Greyhound
os.environ['GREYHOUND_EXE'] = str(tmp / 'gh' / 'Greyhound.exe')
sys.path.insert(0, sys.argv[1] if len(sys.argv) > 1 else str(Path(__file__).resolve().parents[1]))
from mapkit_core import bo3map, pipeline, export as mexport, common
from mapkit_core.cache import MapCache
FAILED = []


def check(what, ok, detail=''):
    print(('ok    ' if ok else 'FAIL  ') + what + ('' if ok else '   <- %s' % (detail,)))
    if not ok: FAILED.append(what)


fake = tmp / 'fake_cw_bo3.py'
fake.write_text('''import sys, pathlib
a = sys.argv; name = a[a.index('--name') + 1]; out = pathlib.Path(a[a.index('--out') + 1])
parts = ['models'] if '--gallery-only' in a else ['models', 'world', 'splines', 'terrain']
for p in parts:
    print('== ' + p); d = out / 'parts' / p / ('%s_%s_bo3_package' % (name, p))
    if d.is_dir(): print('   already made in this folder')
    d.mkdir(parents=True, exist_ok=True)
pk = out / (name + '_bo3_package'); pk.mkdir(exist_ok=True); (pk / 'install.bat').write_text('x')
print('ARGS ' + ' '.join(a[1:]))
print('COMPLETE: all 5 placements of the Cold War map are in this map')
''', encoding='utf8')
mexport.bo3_plugin = lambda: fake
real_popen = bo3map.subprocess.Popen


def popen(cmd, *k, **kw):          # no Explorer window in a test
    if cmd and cmd[0] == 'explorer':
        return object()
    return real_popen(cmd, *k, **kw)


bo3map.subprocess.Popen = popen


def run(status, **kw):
    pipeline.status = lambda: status
    buf = io.StringIO(); old = sys.stdout; sys.stdout = buf
    try:
        code = bo3map.run(Namespace(kind=kw.get('kind'), name=kw.get('name'), resume=kw.get('resume'), dest=kw.get('dest'), in_window=True, here=True, yes=True))
    finally:
        sys.stdout = old
    return code, buf.getvalue()


code, text = run(dict(game_running=False, error='no game'))
check('no game: not started, said plainly', code == 2 and 'NOT STARTED: Cold War is not running' in text, text)
H = '1139c7bf798a62b4'
st = dict(game_running=True, map_hash=H, map_id='cw_' + H, label='map 1139c7bf')
c = MapCache('cw_' + H); (c.dir / 'source').mkdir(parents=True); (c.dir / 'source' / 'instances.json').write_text('{}')
check('the default name is the map\'s own name, spaces as _', bo3map.default_name(H, 'map 1139c7bf') == 'mp_map_1139c7bf' and bo3map.default_name(H, 'zm_silver') == 'zm_silver' and bo3map.default_name(H, 'Game Show') == 'mp_game_show')
code, text = run(st)
root = common.EXPORT_ROOT / 'map_1139c7bf'
first = sorted(root.glob('*_bo3_map'))
check('a new full map gets the default name', '--name mp_map_1139c7bf' in text and 'Name in BO3:       mp_map_1139c7bf' in text, text)
check('a full map: all four parts, package and verdict at the end', code == 0 and len(first) == 1 and 'COMPLETE' in text and 'PACKAGE:' in text and 'part 4 of 4: TERRAIN' in text, text)
code, text = run(st, kind='resume')
check('resume with nothing unfinished: not started, says where it looked and what to do', code == 2 and 'NOTHING TO RESUME' in text and str(root) in text, text)
# an export that stopped after its models
half = root / '20200101_000000_bo3_map'
(half / 'parts' / 'models' / 'mp_gameshow_models_bo3_package').mkdir(parents=True)
shutil.rmtree(first[0])
code, text = run(st)
check('a NEW full map never continues an old one silently: it says an unfinished one exists and leaves it', 'starts a NEW one' in text and str(half) in text and '--name mp_map_1139c7bf' in text and len(list(root.glob('*_bo3_map'))) == 2, text)
shutil.rmtree([d for d in root.glob('*_bo3_map') if d != half][0])
code, text = run(st, kind='resume', name='zm_other')
check('resume continues the one found, under the name it was started with', 'RESUMING (name mp_gameshow)' in text and '--name mp_gameshow' in text and str(half) in text and 'already made: models' in text, text)
check('a typed name is not used for a resume, and that is said', 'the name you typed (zm_other) is not used' in text, text)
check('the plan is shown before the work', all(x in text for x in ('WHAT WILL HAPPEN', 'RESUME  -  world, splines, terrain still to do', 'Name in BO3:       mp_gameshow', 'Package folder:', 'Temporary files:', 'nothing is put there')) and text.index('WHAT WILL HAPPEN') < text.index('part 1 of 4'), text)
PLAN = text[text.index('-' * 78):text.index('part 1 of 4')]
check('no second folder was started', sorted(p.name for p in root.glob('*_bo3_map')) == ['20200101_000000_bo3_map'], sorted(p.name for p in root.glob('*_bo3_map')))
# resume from a folder the user gives (anywhere), also when they point at a folder inside it
other = tmp / 'elsewhere' / '20210101_000000_bo3_map'
(other / 'parts' / 'models' / 'zm_moved_models_bo3_package').mkdir(parents=True)
code, text = run(st, kind='resume', resume=str(other / 'parts'))
check('resume from a folder the user gives', '--name zm_moved' in text and '--out ' + str(other) in text, text)
code, text = run(st, kind='resume', resume=str(tmp / 'gh'))
check('a folder that is not an export: not started, said', code == 2 and 'not the folder of an export that can be resumed' in text, text)
code, text = run(st, kind='gallery', name='zm_show', dest=str(tmp / 'my_dest'))
check('gallery with a typed name, into a destination the user chose', '--gallery-only' in text and '--name zm_show' in text and len(list((tmp / 'my_dest' / 'map_1139c7bf').glob('*_bo3_gallery'))) == 1, text)
code, text = run(st, name='Bad Name')
check('a name that cannot be a map name: not started, said', code == 2 and 'cannot be a map name' in text, text)
# what the card in Greyhound asks for
pipeline.status = lambda: st
buf = io.StringIO(); old = sys.stdout; sys.stdout = buf
try:
    bo3map.status()
finally:
    sys.stdout = old
j = json.loads((tmp / 'pd' / 'export-status.json').read_text(encoding='utf8'))
check('export-status: the loaded map, the default name and every export with its state and folder',
      j['game_running'] and j['default_name'] == 'mp_map_1139c7bf' and any(e['name'] == 'mp_gameshow' and e['state'] == 'done' and e['this_map'] for e in j['exports']), j)
print(PLAN)
shutil.rmtree(tmp, ignore_errors=True)
print('%d failed' % len(FAILED)); sys.exit(1 if FAILED else 0)
