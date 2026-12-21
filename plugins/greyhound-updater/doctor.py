r"""updater_main.py doctor: what the Greyhound Updater needs and whether this PC has it (2026-12-21). Greyhound's plug-in card runs it (Check):
the rows go into <plugin data>\doctor.json (schema greyhound-plugin-doctor-v1) and onto the screen; the exit code is 0 also when rows fail.
Small checks only: nothing is downloaded, no GitHub call, no window."""
import json
import os
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
REZIP = 'Unpack the Greyhound release zip again: the Greyhound Updater folder is incomplete'


def row(name, ok, detail, fix='', optional=False):
    return dict(name=name, ok=bool(ok), detail=str(detail), fix='' if ok else str(fix), optional=optional)


def rows():
    out = [row('Python', sys.version_info >= (3, 8), '%d.%d.%d (%s)' % (sys.version_info[:3] + (sys.executable,)),
               'Run this plug-in through Greyhound (it has its own Python)')]
    conf = HERE / 'update.json'
    try:
        repo = json.loads(conf.read_text(encoding='utf-8-sig')).get('repo')
        out.append(row('update.json', bool(repo), 'releases are read from github.com/%s' % repo if repo else 'no "repo" in it', REZIP))
    except (OSError, ValueError) as e:
        out.append(row('update.json', False, 'not readable (%s)' % e, REZIP))
    swap = HERE / 'tools' / 'update_swap.ps1'
    out.append(row('tools\\update_swap.ps1', swap.is_file(), 'the helper that swaps the folder' if swap.is_file() else 'missing (%s)' % swap, REZIP))
    ps = shutil.which('powershell') or shutil.which('powershell.exe')
    sysps = Path(os.environ.get('SystemRoot', r'C:\Windows')) / 'System32' / 'WindowsPowerShell' / 'v1.0' / 'powershell.exe'
    ps = ps or (str(sysps) if sysps.is_file() else None)
    out.append(row('Windows PowerShell', ps is not None, ps or 'not found', 'The update swap runs in Windows PowerShell 5.1 (part of Windows)'))
    gh = Path(os.environ.get('GREYHOUND_DIR') or ROOT)
    man = gh / 'RELEASE-MANIFEST.json'
    out.append(row('RELEASE-MANIFEST.json', man.is_file(), 'this Greyhound is a release build' if man.is_file() else
                   'not found in %s: this folder is never replaced by the updater (a developer build)' % gh,
                   'Unzip the Greyhound release from GitHub to get updates in place', optional=True))
    return out


def main():
    rs = rows()
    ok = all(r['ok'] or r['optional'] for r in rs)
    doc = dict(schema='greyhound-plugin-doctor-v1', ok=ok, rows=[{k: r[k] for k in ('name', 'ok', 'detail', 'fix')} for r in rs])
    d = Path(os.environ.get('GREYHOUND_PLUGIN_DATA') or HERE / 'plugin_data')
    f = d / 'doctor.json'
    try:
        d.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(doc, indent=1), encoding='utf8')
    except OSError as e:
        print('!! doctor.json was not written (%s: %s)' % (type(e).__name__, e))
        f = None
    for r in rs:
        print('%-8s %s: %s' % ('ok' if r['ok'] else 'OPTIONAL' if r['optional'] else 'MISSING', r['name'], r['detail']))
        if not r['ok'] and r['fix']:
            print('         fix: ' + r['fix'])
    print('\n%s%s' % ('Everything this plug-in needs is there.' if ok else 'NOT READY: see the MISSING rows above.', '   (%s)' % f if f else ''))
    return 0
