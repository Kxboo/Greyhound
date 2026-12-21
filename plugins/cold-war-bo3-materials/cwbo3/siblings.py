"""Other Greyhound plug-ins this one uses, found by their id (never by folder name) where Greyhound looks for plug-ins (2026-12-21).

    from cwbo3.siblings import plugin_dir, need, SiblingMissing
    plugin_dir('cold-war-mapkit')            -> its folder, or None
    need('cold-war-mapkit')                  -> its folder, put on sys.path AFTER this plug-in's own folders (append: a same-named folder of
                                                ours is never shadowed), or SiblingMissing with one line made from our plugin.json "needs"

Where: GREYHOUND_PLUGIN_DIR_<ID> (Greyhound sets it for every usable plug-in), else every folder in GREYHOUND_PLUGIN_ROOTS (Greyhound's own
search order), else the folder this plug-in is in plus GREYHOUND_PLUGIN_PATH (run without Greyhound). Each plug-in keeps its own copy of this
small file: a shared module would itself be a link between plug-ins.
"""
import json
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]          # this plug-in's folder


class SiblingMissing(RuntimeError):
    pass


def manifest(folder):
    try:
        d = json.loads((Path(folder) / 'plugin.json').read_text(encoding='utf-8-sig'))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def roots():
    r = [p for p in os.environ.get('GREYHOUND_PLUGIN_ROOTS', '').split(';') if p.strip()]
    if not r:
        r = [str(ROOT.parent)] + [p for p in os.environ.get('GREYHOUND_PLUGIN_PATH', '').split(';') if p.strip()]
    return [Path(p) for p in r]


_FOUND = {}


def plugin_dir(pid):
    """the folder of the plug-in whose plugin.json says "id": pid, or None (a folder found is kept for this process)"""
    if pid in _FOUND and (_FOUND[pid] / 'plugin.json').is_file():
        return _FOUND[pid]
    d = _find(pid)
    if d is not None:
        _FOUND[pid] = d
    return d


def _find(pid):
    env = os.environ.get('GREYHOUND_PLUGIN_DIR_' + re.sub(r'[^A-Z0-9]', '_', pid.upper()))
    if env and manifest(env).get('id') == pid:
        return Path(env)
    for r in roots():
        try:
            found = sorted(r.glob('*/plugin.json'))
        except OSError:
            continue
        for pj in found:
            if manifest(pj.parent).get('id') == pid:
                return pj.parent
    return None


def needs():
    """our plugin.json "needs" rows by id"""
    return {n['id']: n for n in (manifest(ROOT).get('needs') or []) if isinstance(n, dict) and n.get('id')}


def _v(s):
    return tuple(int(x) for x in re.findall(r'\d+', str(s or '0'))[:3])


def state(pid):
    """-> (folder or None, one line: what was found)"""
    n = needs().get(pid, {})
    d = plugin_dir(pid)
    if d is None:
        return None, 'not installed'
    have = str(manifest(d).get('version') or '?')
    if n.get('version') and _v(have) < _v(n['version']):
        return d, 'found %s, older than %s (%s)' % (have, n['version'], d)
    return d, 'found %s (%s)' % (have, d)


def missing_line(pid, what=None):
    n = needs().get(pid, {})
    return ('!! %s needs the plug-in %s%s for %s: it was not found where Greyhound looks for plug-ins (%s). Put its folder into Greyhound\'s '
            'plugins folder.' % (manifest(ROOT).get('name') or ROOT.name, pid, (' %s or newer' % n['version']) if n.get('version') else '',
                                 what or n.get('for') or 'this', '; '.join(str(r) for r in roots())))


def need(pid, what=None, path=True):
    d = plugin_dir(pid)
    if d is None:
        raise SiblingMissing(missing_line(pid, what)[3:])          # the line without its '!! ': callers add their own mark
    if path and str(d) not in sys.path:
        sys.path.append(str(d))
    return d


# ---- doctor (Greyhound's plug-in card: Check) -------------------------------------------------------------------------------------------------
def data_folder():
    """this plug-in's data folder: GREYHOUND_PLUGIN_DATA only when Greyhound started THIS plug-in (a sibling's process carries its own), else
    <GREYHOUND_PLUGIN_DATA_ROOT>\\<our id>, else plugin_data in this plug-in's folder (run by hand)"""
    pid = manifest(ROOT).get('id') or ROOT.name
    d = os.environ.get('GREYHOUND_PLUGIN_DATA')
    if d and os.environ.get('GREYHOUND_PLUGIN_ID', pid) == pid:
        return Path(d)
    root = os.environ.get('GREYHOUND_PLUGIN_DATA_ROOT') or (str(Path(d).parent) if d else '')
    return Path(root) / pid if root else ROOT / 'plugin_data'


def row(name, ok, detail, fix='', optional=False):
    return dict(name=name, ok=bool(ok), detail=str(detail), fix='' if ok else str(fix), optional=optional)


def module_rows(extra=()):
    """one row per Python module of plugin.json "requires" (really imported), then the optional ones: [(module, what it is for)]"""
    import importlib
    pip = {'PIL': 'pillow'}
    out = []
    for m, why in [(m, None) for m in manifest(ROOT).get('requires') or []] + list(extra):
        try:
            importlib.import_module(m)
            out.append(row('Python module %s' % m, True, 'imports' + (' (%s)' % why if why else '')))
        except Exception as e:          # noqa: BLE001 - the row says it
            out.append(row('Python module %s' % m, False, '%s: %s%s' % (type(e).__name__, e, ' (only for %s)' % why if why else ''),
                           'Run this plug-in through Greyhound (its own Python has it), or install it: "%s" -m pip install %s' % (sys.executable, pip.get(m, m)),
                           optional=bool(why)))
    return out


def sibling_rows():
    out = []
    for pid, n in needs().items():
        d, what = state(pid)
        req = n.get('required', True) is not False
        out.append(row('plug-in %s' % pid, d is not None and 'older' not in what, '%s; needed for %s%s' % (what, n.get('for') or '?', '' if req else ' (optional)'),
                       'Put the %s plug-in (%s or newer) into Greyhound\'s plugins folder (it comes with the Greyhound release zip)' % (pid, n.get('version') or '?'),
                       optional=not req))
    return out


def file_rows(files, fix):
    """[(relative path in this plug-in, what it is)] -> rows"""
    out = []
    for rel, what in files:
        p = ROOT / rel
        out.append(row(rel, p.exists(), what if p.exists() else '%s: missing (%s)' % (what, p), fix))
    return out


def finish(rows):
    """doctor.json into the data folder + the rows on screen -> 0 (also when rows fail: the rows say it)"""
    ok = all(r['ok'] or r['optional'] for r in rows)
    doc = dict(schema='greyhound-plugin-doctor-v1', ok=ok, rows=[{k: r[k] for k in ('name', 'ok', 'detail', 'fix')} for r in rows])
    f = data_folder() / 'doctor.json'
    try:
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(doc, indent=1), encoding='utf8')
    except OSError as e:
        print('!! doctor.json was not written (%s: %s)' % (type(e).__name__, e))
        f = None
    for r in rows:
        print('%-8s %s: %s' % ('ok' if r['ok'] else 'OPTIONAL' if r['optional'] else 'MISSING', r['name'], r['detail']))
        if not r['ok'] and r['fix']:
            print('         fix: ' + r['fix'])
    print('\n%s%s' % ('Everything this plug-in needs is there.' if ok else 'NOT READY: see the MISSING rows above.', '   (%s)' % f if f else ''))
    return 0


# ---- the offline side's folders (2026-12-21) --------------------------------------------------------------------------------------------------
_SAID = []


def offline_paths():
    """{cw_toolkit, cw_probe, offline_sets, bo3} as the Map Kit's offline setup wrote them down, read THROUGH the Map Kit (it owns them and keeps
    them in its own data folder: mapkit_core.offline.local_paths), over this plug-in's own tools\\local_paths.json (a developer's own keys:
    tin_python, tin_tools, custom_techsets). {} with CWBO3_NO_LOCAL_PATHS (behave as a fresh install).
    FALLBACK for one release: Map Kits before 0.2.0 wrote their keys into this plug-in's tools\\local_paths.json; those are still taken from there
    when the Map Kit has none. That fallback can go after the next release."""
    if os.environ.get('CWBO3_NO_LOCAL_PATHS'):
        return {}
    old = ROOT / 'tools' / 'local_paths.json'
    try:
        out = json.loads(old.read_text(encoding='utf8')) if old.is_file() else {}
    except (OSError, ValueError):
        out = {}
    out = out if isinstance(out, dict) else {}
    if plugin_dir('cold-war-mapkit') is not None:
        try:
            need('cold-war-mapkit')
            from mapkit_core import offline
            out.update({k: v for k, v in offline.local_paths()[1].items() if v})
        except Exception as e:          # noqa: BLE001 - said once; the old file alone is read
            if not _SAID:
                _SAID.append(1)
                print('!! the Map Kit\'s record of the offline folders could not be read (%s: %s): only tools\\local_paths.json is used' % (
                    type(e).__name__, e), file=sys.stderr, flush=True)
    return out
