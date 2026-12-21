"""Black Ops 4 offline export: models, materials and images read from the game's files (the game does not run) and
written as Black Ops 3 mod-tools source (XMODEL_BIN, PNG, GDT with material types).

    python bo4_offline.py open                      the selector (http://127.0.0.1:8771/)
    python bo4_offline.py maps [--json]             the maps found in the install
    python bo4_offline.py scan MAP [--json]         read a map; list what was opened and its models
    python bo4_offline.py export MAP [--count N] [--filter TEXT] [--models FILE] [--prefix P] [--set NAME]
                                     [--no-gallery] [--install-to-bo3] [--out DIR]
    python bo4_offline.py folders [--install DIR] [--bo3 DIR] [--out DIR]      show / set the folders

As a Greyhound plugin: Greyhound.exe plugin run bo4-offline-export <command> [args]
"""
import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent   # the bundled runtime's ._pth does not add the script folder to sys.path
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

import argparse  # noqa: E402
import json  # noqa: E402

from offline import settings  # noqa: E402

# the maps this was checked on carry their names; everything else is listed by its zone name
MAP_NAMES = {'zm_zodt8': 'Voyage of Despair', 'zm_towers': 'IX', 'zm_escape': 'Blood of the Dead', 'zm_office': 'Classified', 'zm_mansion': 'Dead of the Night',
             'zm_red': 'Ancient Evil', 'zm_white': 'Alpha Omega', 'zm_orange': 'Tag der Toten'}


def _reader(a=None):
    from offline.reader import Reader
    s = settings.load()
    install = getattr(a, 'install', None) or s['install']
    return Reader(install), s


def cmd_maps(a):
    reader, _ = _reader(a)
    maps = reader.list_maps()
    if a.json:
        print(json.dumps({'install': reader.install, 'maps': maps, 'names': MAP_NAMES}))
    else:
        print('Install:', reader.install)
        for kind, label in (('zm', 'Zombies'), ('mp', 'Multiplayer'), ('wz', 'Blackout')):
            print(f'{label}:', ', '.join(f'{m} ({MAP_NAMES[m]})' if m in MAP_NAMES else m for m in maps[kind]) or '(none)')
    return 0


def _load(a):
    from offline.export import model_rows
    from offline.rules import load_names
    reader, s = _reader(a)
    print(f'Reading {a.map} from {reader.install} (about a minute; the game is not needed)...', file=sys.stderr, flush=True)
    info = reader.load(a.map)
    names = load_names()
    return reader, s, info, names, model_rows(reader, names)


def cmd_scan(a):
    reader, s, info, names, rows = _load(a)
    ok = [r for r in rows if not r['skip']]
    if a.json:
        print(json.dumps({'map': a.map, 'read': info, 'models': rows}))
        return 0
    print(f"{a.map}: read in {info['seconds']} s: {info['models']} models, {info['placements']} placements, {info['materials']} materials")
    print('Opened:', ', '.join(f"{z['zone']} ({z['why']})" for z in info['zones']))
    print(f"Exportable models: {len(ok)} ({sum(1 for r in ok if r['named'])} with a known name); not exportable: {len(rows) - len(ok)}")
    return 0


def cmd_export(a):
    from offline.export import Exporter, install_to_bo3
    from offline.rules import Rules
    reader, s, info, names, rows = _load(a)
    rows = [r for r in rows if not r['skip']]
    if a.models:
        wanted = {line.strip().lower() for line in Path(a.models).read_text(encoding='utf-8').splitlines() if line.strip()}
        rows = [r for r in rows if r['name'].lower() in wanted or r['key'].lower() in wanted]
    if a.filter:
        rows = [r for r in rows if a.filter.lower() in r['name'].lower()]
    if a.count:
        rows = sorted(rows, key=lambda r: -r['placements'])[:a.count]
    if not rows:
        print('No model matches.')
        return 1
    set_name = a.set or ((a.prefix + a.map) if a.prefix else 'bo4_' + a.map)
    out = Path(a.out or s['out']) / set_name
    last = [None]

    def progress(stage, done, total, text=''):
        step = (stage, done * 20 // max(1, total))
        if step != last[0]:
            last[0] = step
            print(f'  {stage}: {done}/{total}', file=sys.stderr, flush=True)
    summary = Exporter(reader, Rules(), names, out, set_name, a.prefix, s['bo3'] if settings.is_bo3(s['bo3']) else None, progress).export(
        [r['key'] for r in rows], gallery=not a.no_gallery)
    if a.install_to_bo3:
        summary['install'] = install_to_bo3(out, s['bo3'], set_name)
    print(json.dumps(summary, indent=1))
    return 0


def cmd_folders(a):
    s = settings.load()
    changed = False
    for key in ('install', 'bo3', 'out'):
        if getattr(a, key):
            s[key] = getattr(a, key)
            changed = True
    if changed:
        settings.save(s)
    d = settings.describe(s)
    print('Black Ops 4 install:', d['install'] or '(not found)', '' if d['install_ok'] else '  <- not a Black Ops 4 install')
    print('Black Ops 3 mod tools:', d['bo3'] or '(not found)', '' if d['bo3_ok'] else '  <- models stay XMODEL_EXPORT without bin\\export2bin.exe')
    print('Exports:', d['out'])
    return 0 if d['install_ok'] else 1


def cmd_open(a):
    from offline import server
    return server.main(a.port, not a.no_browser)


def cmd_worker(a):
    from offline import worker
    return worker.main(a.install, a.map)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest='cmd', required=True)
    p = sub.add_parser('open')
    p.add_argument('--port', type=int, default=8771)
    p.add_argument('--no-browser', action='store_true')
    p.set_defaults(fn=cmd_open)
    p = sub.add_parser('maps')
    p.add_argument('--json', action='store_true')
    p.add_argument('--install')
    p.set_defaults(fn=cmd_maps)
    p = sub.add_parser('scan')
    p.add_argument('map')
    p.add_argument('--json', action='store_true')
    p.set_defaults(fn=cmd_scan)
    p = sub.add_parser('export')
    p.add_argument('map')
    p.add_argument('--count', type=int, help='only the N most placed models')
    p.add_argument('--filter', help='only models whose name contains this')
    p.add_argument('--models', help='a text file of model names (or bo4_sm_<hash> keys), one per line')
    p.add_argument('--prefix', default='', help='asset-name prefix (none by default: assets keep their BO4 names)')
    p.add_argument('--set', help='folder / GDT name of this export (default bo4_<map>)')
    p.add_argument('--no-gallery', action='store_true', help='do not write the gallery prefab')
    p.add_argument('--install-to-bo3', action='store_true', help='copy the result into the Black Ops 3 folder and run gdtdb')
    p.add_argument('--out', help='export folder (default: the one in the settings)')
    p.set_defaults(fn=cmd_export)
    p = sub.add_parser('folders')
    p.add_argument('--install')
    p.add_argument('--bo3')
    p.add_argument('--out')
    p.set_defaults(fn=cmd_folders)
    p = sub.add_parser('doctor', help='what this plug-in needs and whether this PC has it (doctor.json for the plug-in card)')
    p.set_defaults(fn=lambda a: __import__('offline.doctor', fromlist=['main']).main())
    p = sub.add_parser('worker')   # internal: the selector's reading process
    p.add_argument('--install', required=True)
    p.add_argument('--map', required=True)
    p.set_defaults(fn=cmd_worker)
    a = ap.parse_args()
    try:
        sys.exit(a.fn(a))
    except Exception as error:   # a plain sentence, not a traceback, for the things a user can fix
        from offline.reader import ReaderError
        if isinstance(error, ReaderError):
            print(str(error), file=sys.stderr)
            sys.exit(2)
        raise


if __name__ == '__main__':
    main()
