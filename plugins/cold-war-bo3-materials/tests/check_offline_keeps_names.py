"""2026-12-05 regression (Express, offline route vs the live reference): the offline exporter renamed every model, material and picture whose
name a GDT of the BO3 install already has (<name>_cw), while the live route writes Cold War's own name and leaves the clash to the package
installer. fill.export_offline now hands the exporter an EMPTY list of the install's names (no renaming), unless CWBO3_OFFLINE_RENAME=1 or
the caller set CW_EXISTING_ASSETS itself."""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cwbo3 import fill

seen = {}


def fake_run(cmd, cwd=None, capture_output=None, text=None, errors=None, env=None):
    e = env or os.environ
    seen['env'] = e.get('CW_EXISTING_ASSETS')
    seen['list'] = json.loads(Path(e['CW_EXISTING_ASSETS']).read_text(encoding='utf8')) if e.get('CW_EXISTING_ASSETS') else None
    out = json.dumps(dict(set='s', set_folder='', asked=1, written=[], renamed={}, not_written=['m'], not_usable={}, seconds=0))
    return subprocess.CompletedProcess(cmd, 0, stdout=out + '\n', stderr='')


tmp = Path(tempfile.mkdtemp(prefix='offline_keeps_names_'))
(tmp / 'toolkit' / 'tools').mkdir(parents=True)
(tmp / 'toolkit' / 'tools' / 'export_models.py').write_text('', encoding='utf8')
real_run, real_tk = fill.subprocess.run, fill.toolkit_folder
fill.subprocess.run = fake_run
fill.toolkit_folder = lambda: tmp / 'toolkit'
checks = []
try:
    for k in ('CWBO3_OFFLINE_RENAME', 'CW_EXISTING_ASSETS'):
        os.environ.pop(k, None)
    fill.export_offline(['m'], 's', tmp / 'work', lambda s: None)
    checks.append(('default: an empty list of the install names is given (no renaming)', seen.get('list') == dict(names=[], images={})))
    os.environ['CWBO3_OFFLINE_RENAME'] = '1'
    seen.clear()
    fill.export_offline(['m'], 's', tmp / 'work2', lambda s: None)
    checks.append(('CWBO3_OFFLINE_RENAME=1: the exporter keeps its own rule', seen.get('env') is None))
    os.environ.pop('CWBO3_OFFLINE_RENAME')
    os.environ['CW_EXISTING_ASSETS'] = str(tmp / 'mine.json')
    (tmp / 'mine.json').write_text(json.dumps(dict(names=['xmodel|a'])), encoding='utf8')
    seen.clear()
    fill.export_offline(['m'], 's', tmp / 'work3', lambda s: None)
    checks.append(('a list the caller set is passed on unchanged', seen.get('env') == str(tmp / 'mine.json')))
finally:
    os.environ.pop('CW_EXISTING_ASSETS', None)
    fill.subprocess.run, fill.toolkit_folder = real_run, real_tk
for what, ok in checks:
    print('%s  %s' % ('ok  ' if ok else 'FAIL', what))
sys.exit(0 if all(ok for _, ok in checks) else 1)
