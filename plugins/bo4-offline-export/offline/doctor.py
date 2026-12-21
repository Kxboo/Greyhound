r"""bo4_offline.py doctor: what this plug-in needs and whether this PC has it (2026-12-21). Greyhound's plug-in card runs it (Check): the rows
go into <plugin data>\doctor.json (schema greyhound-plugin-doctor-v1) and onto the screen; the exit code is 0 also when rows fail (the rows say
it). Small checks only: no game file is read, nothing is exported. This plug-in needs no other plug-in."""
import importlib
import json
import os
import sys
from pathlib import Path

PLUGIN = Path(__file__).resolve().parent.parent
REZIP = 'Unpack the Greyhound release zip again: this plug-in folder is incomplete'
BINFIX = ('Release zip: extract the whole zip again. GitHub clone: run tools\\fetch_plugin_bins.ps1 (or build it: %s)')


def data_folder():
    """GREYHOUND_PLUGIN_DATA when Greyhound started THIS plug-in, else <GREYHOUND_PLUGIN_DATA_ROOT>\\bo4-offline-export, else plugin_data here"""
    pid = 'bo4-offline-export'
    d = os.environ.get('GREYHOUND_PLUGIN_DATA')
    if d and os.environ.get('GREYHOUND_PLUGIN_ID', pid) == pid:
        return Path(d)
    root = os.environ.get('GREYHOUND_PLUGIN_DATA_ROOT') or (str(Path(d).parent) if d else '')
    return Path(root) / pid if root else PLUGIN / 'plugin_data'


def row(name, ok, detail, fix=''):
    return dict(name=name, ok=bool(ok), detail=str(detail), fix='' if ok else fix)


def main():
    rows = []
    try:
        req = json.loads((PLUGIN / 'plugin.json').read_text(encoding='utf-8-sig')).get('requires') or []
    except (OSError, ValueError):
        req = []
    for m in req:
        try:
            importlib.import_module(m)
            rows.append(row('Python module %s' % m, True, 'imports'))
        except Exception as e:          # noqa: BLE001 - the row says it
            rows.append(row('Python module %s' % m, False, '%s: %s' % (type(e).__name__, e), 'Run this plug-in through Greyhound (its own Python has it), '
                            'or install it: "%s" -m pip install %s' % (sys.executable, {'PIL': 'pillow'}.get(m, m))))
    for rel, what in (('bin/bo4_reader.dll', 'the game package reader'), ('rules/bo3_rules.json', 'the material rules'),
                      ('rules/known_names.txt.gz', 'the asset names'), ('selector.html', 'the map and model selector')):
        p = PLUGIN / rel
        rows.append(row(rel, p.is_file(), what if p.is_file() else '%s: missing (%s)' % (what, p),
                        BINFIX % 'not buildable: binary only, no source in this repo' if rel.startswith('bin/') else REZIP))
    try:
        from . import settings
        s = settings.load()
        rows.append(row('Black Ops 4 folder', settings.is_install(s.get('install')), s.get('install') or 'not found',
                        'Set it: Greyhound.exe plugin run bo4-offline-export folders --install "<the folder with .build.info>"'))
        rows.append(row('Black Ops III folder', settings.is_bo3(s.get('bo3')), s.get('bo3') or 'not found (with the Mod Tools: bin\\export2bin.exe)',
                        'Set it: Greyhound.exe plugin run bo4-offline-export folders --bo3 "<your Black Ops III folder>" (the Mod Tools must be installed)'))
    except Exception as e:          # noqa: BLE001 - a check that cannot run is a row
        rows.append(row('folders', False, 'the check could not run (%s: %s)' % (type(e).__name__, e), 'bo4_offline.py folders shows and sets them'))
    ok = all(r['ok'] for r in rows)
    f = data_folder() / 'doctor.json'
    try:
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(dict(schema='greyhound-plugin-doctor-v1', ok=ok, rows=rows), indent=1), encoding='utf8')
    except OSError as e:
        print('!! doctor.json was not written (%s: %s)' % (type(e).__name__, e))
        f = None
    for r in rows:
        print('%-8s %s: %s' % ('ok' if r['ok'] else 'MISSING', r['name'], r['detail']))
        if r['fix']:
            print('         fix: ' + r['fix'])
    print('\n%s%s' % ('Everything this plug-in needs is there.' if ok else 'NOT READY: see the MISSING rows above.', '   (%s)' % f if f else ''))
    return 0
