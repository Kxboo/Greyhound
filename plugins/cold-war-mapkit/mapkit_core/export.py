"""Export chosen models straight from the running game through Greyhound: all LODs, materials and an _images folder.

This is separate from the map cache, which never holds a texture. Images are only written here, when the user asks for a
specific export, into a folder outside the cache (<plugin data>/exports/<map>/<time>/, GREYHOUND_PLUGIN_DATA or the plugin folder), so clearing a map's cache never touches it.

The game must be on the same map the names came from: models only exist in Greyhound while the game has them loaded.
"""
import json
import re
import subprocess
import threading
import time
from pathlib import Path

from . import gh
from .common import window_line, EXPORT_ROOT, GREYHOUND, GREYHOUND_FOUND, GREYHOUND_MISSING, NAME_DB  # noqa: F401  (EXPORT_ROOT: <plugin data>/exports)
JOB = dict(state='idle', id=None, map_id=None, total=0, done=0, failed=0, folder=None, message='', started=0.0, finished=0.0, failed_names=[])
_LOCK = threading.Lock()
_PROC = {'p': None}


def _safe(s):
    return re.sub(r'[^A-Za-z0-9_.-]+', '_', s)[:60] or 'map'


def info():
    return dict(JOB)


def cancel():
    p = _PROC['p']
    if p is not None and p.poll() is None:
        subprocess.run(['taskkill', '/PID', str(p.pid), '/T', '/F'], capture_output=True, timeout=20)
        JOB.update(state='cancelled', message='Cancelled. Models finished so far are kept in the export folder.', finished=time.time())
        return True
    return False


def start(map_id, label, names, reverse_lod=True, layout='folders', jobs=8, dest=None):
    """Begin an export in the background. Returns (ok, message). The caller has already checked that the game is on `map_id`."""
    names = [n for n in dict.fromkeys(names) if isinstance(n, str) and n and len(n) < 400]
    if not names:
        return False, 'no models chosen'
    if JOB['state'] == 'running':
        return False, 'an export is already running'
    if not GREYHOUND.exists():
        return False, f'Greyhound.exe not found at {GREYHOUND}' if GREYHOUND_FOUND else GREYHOUND_MISSING
    stamp = time.strftime('%Y%m%d_%H%M%S')
    folder = Path(dest) if dest else EXPORT_ROOT / _safe(label or map_id) / stamp
    folder.mkdir(parents=True, exist_ok=True)
    nf = folder / '_names.json'
    nf.write_text(json.dumps(names))
    JOB.update(state='running', id=stamp, map_id=map_id, total=len(names), done=0, failed=0, folder=str(folder), message='Starting Greyhound...', started=time.time(), finished=0.0, failed_names=[])
    threading.Thread(target=_run, args=(folder, nf, names, reverse_lod, layout, jobs), daemon=True).start()
    return True, str(folder)


def _run(folder, nf, names, reverse_lod, layout, jobs):
    args = [str(GREYHOUND), 'assets', 'export', '--type', 'model', '--names-file', str(nf), '--bo4-name-database', NAME_DB,
            '--model-format', 'cast', '--all-lods', '--vertex-colors', '--export-root', str(folder), '--jobs', str(max(1, min(16, jobs)))]
    if reverse_lod:
        args.append('--reverse-lod-numbering')   # LOD0 = most detailed, the way BO3 and the game number it
    if layout == 'batch':
        args += ['--model-batch-root', str(folder / 'batch')]   # one folder per model with _images and _mat_info inside
    args.append('--json')
    try:
        with _LOCK:
            p = subprocess.Popen(args, cwd=str(GREYHOUND.parent), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, errors='replace')
            _PROC['p'] = p
            out = []
            threading.Thread(target=lambda: out.append(p.stdout.read()), daemon=True).start()
            for line in p.stderr:
                line = line.strip()
                if line.startswith('exporting model:'):
                    JOB['done'] = min(JOB['total'], JOB['done'] + 1)
                    JOB['message'] = f"Exporting {JOB['done']} of {JOB['total']}: {line[len('exporting model:'):]}"
            p.wait()
        if JOB['state'] == 'cancelled':
            return
        root = folder / 'batch' if layout == 'batch' else folder / 'black_ops_cw' / 'xmodels'
        got = {d.name for d in root.iterdir() if d.is_dir()} if root.exists() else set()
        failed = [n for n in names if n.replace('/', '_') not in got]
        imgs = sum(1 for _ in root.rglob('*.png')) if root.exists() else 0
        (folder / 'export_info.json').write_text(json.dumps(dict(
            map_id=JOB['map_id'], time=time.strftime('%Y-%m-%d %H:%M:%S'), requested=len(names), exported=len(names) - len(failed), failed=failed,
            lod_numbering='LOD0 = most detailed' if reverse_lod else "Greyhound default (LOD0 = simplest)", layout=layout, image_files=imgs,
            greyhound_exit=p.returncode), indent=1))
        JOB.update(state='done' if len(failed) < len(names) else 'failed', done=len(names), failed=len(failed), failed_names=failed[:50], finished=time.time(),
                   message=f'Exported {len(names) - len(failed)} of {len(names)} models ({imgs} image files)' + (f'; {len(failed)} could not be exported' if failed else ''))
    except Exception as e:
        JOB.update(state='failed', message=f'Export failed: {e}', finished=time.time())


# ---- ready for Black Ops 3 (2026-11-26): the same job, made by the Cold War to BO3 plug-in that sits beside this one ---------------------------------
BO3_KINDS = dict(models='the chosen models', world='the world surfaces', splines='the spline models', terrain='the terrain (TIN method)',
                 map='the whole map (models at their places, world surfaces, splines, terrain)',
                 gallery='a gallery map (every placed model once, in rows)')


def bo3_plugin():
    """cw_bo3.py of the Cold War to BO3 plug-in, or None. The ONE door of the Map Kit into that plug-in (2026-12-21): found by its id where
    Greyhound looks for plug-ins (siblings.py), never by its folder name"""
    from .siblings import plugin_dir
    d = plugin_dir('cold-war-bo3-materials')
    p = d / 'cw_bo3.py' if d is not None else None
    return p if p is not None and p.is_file() else None


def bo3_missing(what=None):
    """the one line said when that plug-in is not there (from plugin.json "needs"): '!! ... needs the plug-in cold-war-bo3-materials ...'"""
    from .siblings import missing_line
    return missing_line('cold-war-bo3-materials', what)


def start_bo3(map_id, label, kind, names=None, cache=None, dest=None, map_name=None, gallery=False, resume=False, include_hidden=False):
    """Begin an export that ends in a drag-and-drop Black Ops 3 package. kind: 'models' (names), 'world', 'splines'. Returns (ok, message)."""
    import sys
    if kind not in BO3_KINDS:
        return False, 'unknown kind of export'
    plug = bo3_plugin()
    if plug is None:
        return False, 'NOT EXPORTABLE YET on this install: ' + bo3_missing('Export to BO3')[3:]
    names = [n for n in dict.fromkeys(names or []) if isinstance(n, str) and n and len(n) < 400]
    if kind == 'models' and not names:
        return False, 'no models chosen'
    map_name = (map_name or '').strip().lower()
    if kind in ('map', 'gallery') and not re.fullmatch(r'(zm|mp)_[a-z0-9_]{1,24}', map_name):
        return False, 'the map needs a name that starts with zm_ or mp_ (letters, digits and _), for example zm_ubahn'
    if JOB['state'] == 'running':
        return False, 'an export is already running'
    if not GREYHOUND.exists():
        return False, f'Greyhound.exe not found at {GREYHOUND}' if GREYHOUND_FOUND else GREYHOUND_MISSING
    stamp = time.strftime('%Y%m%d_%H%M%S')
    folder = Path(dest) if dest else EXPORT_ROOT / _safe(label or map_id) / (stamp + '_bo3_' + kind)
    if resume and not dest:          # continue the newest export of this map and name that did not finish: what it made is kept, only the rest is done
        old = unfinished(label or map_id, kind, map_name)
        if old is not None:
            folder = old
    folder.mkdir(parents=True, exist_ok=True)
    try:
        (folder / 'job.json').write_text(json.dumps(dict(map_id=map_id, kind=kind, name=map_name, started=stamp)), encoding='utf8')
    except OSError:
        pass
    set_name = ('cw_' + re.sub(r'[^a-z0-9]+', '_', (label or map_id).lower()).strip('_'))[:28] + '_' + kind
    cmd = [sys.executable, '-u', str(plug)]
    if kind == 'models':
        nf = folder / '_names.json'
        nf.write_text(json.dumps(names))
        cmd += ['live', '--names-file', str(nf), '--set', set_name, '--out', str(folder), '--greyhound', str(GREYHOUND), '--name-db', NAME_DB]
    elif kind == 'world':
        cmd += ['world', '--set', set_name, '--out', str(folder)]
    elif kind == 'terrain':
        cmd += ['terrain', '--set', set_name, '--out', str(folder)]
    elif kind in ('map', 'gallery'):
        set_name = map_name          # the package is named after the map: <name>_bo3_package
        cmd += ['map', '--name', map_name, '--out', str(folder), '--greyhound', str(GREYHOUND)] + (['--cache', str(cache)] if cache else [])
        cmd += ['--gallery-only'] if kind == 'gallery' else (['--gallery'] if gallery else [])
        cmd += ['--include-hidden'] if include_hidden else []
    else:
        cmd += ['splines', '--set', set_name, '--out', str(folder)] + (['--cache', str(cache)] if cache else [])
    JOB.update(state='running', id=stamp, map_id=map_id, total=len(names) if kind == 'models' else 0, done=0, failed=0, folder=str(folder),
               message='Starting: %s for Black Ops 3...' % BO3_KINDS[kind], started=time.time(), finished=0.0, failed_names=[])
    threading.Thread(target=_run_bo3, args=(cmd, folder, set_name, kind), daemon=True).start()
    return True, str(folder)


def _run_bo3(cmd, folder, set_name, kind):
    import os
    try:
        env = dict(os.environ, GREYHOUND_EXE=str(GREYHOUND), PYTHONIOENCODING='utf-8')
        with _LOCK:
            p = subprocess.Popen(cmd, cwd=str(Path(cmd[2]).parent), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors='replace', env=env)
            _PROC['p'] = p
            lines = []
            models_dir = folder / 'greyhound_export' / 'black_ops_cw' / 'xmodels'

            part = {'no': 0, 'name': '', 'line': '', 'since': time.time()}          # the whole-map export: which of its parts is running, and since when
            try:          # the log is written line by line with the clock time: an export that is cancelled, or whose game crashes, still leaves it
                log_file = open(folder / 'export_log.txt', 'a', encoding='utf8')
                log_file.write('\n---- %s  %s\n' % (time.strftime('%Y-%m-%d %H:%M:%S'), ' '.join(str(c) for c in cmd[2:])))
                log_file.flush()
            except OSError:
                log_file = None
            part_names = dict(models='placed models (every model on the map read from the game, with levels of detail, materials and textures)',
                              world='world surfaces (walls, floors and other geometry that is not a model, cut into pieces)',
                              splines='splines (cables, pipes and rails baked into their bent shape)',
                              terrain='terrain, TIN method (the ground as triangles fitted to the collision heights)')
            def map_models_dir():          # the export may keep its working files on a faster disk: it leaves a note saying where
                ptr = folder / 'parts' / 'working_files_are_here.txt'
                try:
                    base = Path(ptr.read_text(encoding='utf8').strip()) if ptr.is_file() else folder / 'parts'
                except OSError:
                    base = folder / 'parts'
                return base / 'models' / 'greyhound_export' / 'black_ops_cw' / 'xmodels'

            def elapsed():
                t = time.time() - JOB['started']
                return '%d s' % t if t < 90 else '%d min' % round(t / 60)

            def watch():          # Greyhound prints nothing while it works: count what it has written, and keep the clock moving
                while p.poll() is None:
                    if kind == 'models' and models_dir.is_dir():
                        JOB['done'] = min(JOB['total'], sum(1 for d in models_dir.iterdir() if d.is_dir()))
                        JOB['message'] = f"Greyhound is exporting models {JOB['done']} of {JOB['total']} ({elapsed()} so far)..."
                    elif kind in ('map', 'gallery') and part['no']:
                        extra = part['line']
                        if part['name'] == 'models' and map_models_dir().is_dir() and not extra.startswith(('Greyhound:', 'package', '%d' % 0)):
                            extra = '%d models read from the game so far' % sum(1 for d in map_models_dir().iterdir() if d.is_dir())
                        mins = (time.time() - part['since']) / 60
                        JOB['message'] = ('Part %d of 4, %s: %s (%s in this part, %s in all)' % (part['no'], part_names.get(part['name'], part['name']), extra or 'working',
                                                                                              '%d s' % (mins * 60) if mins < 1.5 else '%d min' % round(mins), elapsed()))[:340]
                    elif kind != 'models' and JOB['message'] and 'so far)' not in JOB['message'][-12:]:
                        JOB['message'] = JOB['message'][:190] + ' (%s so far)' % elapsed()
                    time.sleep(1.0)
            threading.Thread(target=watch, daemon=True).start()
            for line in p.stdout:
                line = line.strip()
                if not line:
                    continue
                lines.append(line)
                if log_file is not None:
                    try:
                        log_file.write('[%s +%5ds] %s\n' % (time.strftime('%H:%M:%S'), time.time() - JOB['started'], line))
                        log_file.flush()
                    except OSError:
                        pass
                if kind in ('map', 'gallery') and line.startswith('== '):
                    part.update(no=part['no'] + 1, name=line[3:].strip(), line='', since=time.time())
                    JOB['total'], JOB['done'] = (1 if kind == 'gallery' else 4), part['no'] - 1          # the bar: parts finished
                elif kind in ('map', 'gallery'):
                    part['line'] = line[:150]
                elif kind != 'models' or not line.startswith('Greyhound'):
                    JOB['message'] = line[:200]
            p.wait()
            if log_file is not None:
                try:
                    log_file.write('[%s] ---- ended: exit %s%s\n' % (time.strftime('%H:%M:%S'), p.returncode, ' (cancelled)' if JOB['state'] == 'cancelled' else ''))
                    log_file.close()
                except OSError:
                    pass
        if JOB['state'] == 'cancelled':
            return
        pkg = folder / (set_name + '_bo3_package')
        not_yet = [ln for ln in lines if ln.upper().startswith('NOT EXPORTABLE')]
        if pkg.is_dir():
            last = next((ln for ln in reversed(lines) if ln.startswith(('map ', 'height error', 'terrain (', 'world:', 'splines:', 'package:'))), 'package written')
            head = next((ln for ln in reversed(lines) if ln.startswith(('INCOMPLETE:', 'COMPLETE:'))), '')          # the whole-map export's count of placements
            times = next((ln for ln in reversed(lines) if ln.startswith('TIME: ')), '')          # how long each part took
            JOB.update(state='done', done=JOB['total'], folder=str(pkg), finished=time.time(), incomplete=head.startswith('INCOMPLETE'),
                       message=(head[:210] + '. ' if head else '') + (times[:230] + '. ' if times else '') + 'Ready for Black Ops 3: ' + last[:170] + ('. ' + not_yet[0][:110] if not_yet else '') + '. Press Install (it asks which Black Ops III folder to use) or run install.bat in the folder.')
        else:
            JOB.update(state='failed', finished=time.time(), message=(not_yet[0] if not_yet else (lines[-1] if lines else 'the export made no package'))[:260])
    except Exception as e:
        JOB.update(state='failed', message=f'Export failed: {e}', finished=time.time())


def unfinished(label, kind, map_name):
    """the newest export folder of this map, kind and name that has parts but no finished package, or None"""
    base = EXPORT_ROOT / _safe(label)
    for d in sorted((x for x in base.glob('*_bo3_' + kind) if x.is_dir()), reverse=True) if base.is_dir() else []:
        try:
            j = json.loads((d / 'job.json').read_text(encoding='utf8'))
        except (OSError, ValueError):
            j = {}
        if (j.get('name') or '') == (map_name or '') and (d / 'parts').is_dir() and not any(d.glob('*_bo3_package/install.bat')):
            return d
    return None


def chosen_bo3():
    """the Black Ops III folder chosen in Greyhound (one setting, used everywhere), or None"""
    import os
    for base in (os.environ.get('GREYHOUND_DIR'), Path(__file__).resolve().parents[3]):
        f = Path(base) / 'greyhound.json' if base else None
        if f is not None and f.is_file():
            try:
                v = (json.loads(f.read_text(encoding='utf-8-sig', errors='replace')).get('bo3root') or '').strip()
            except ValueError:
                v = ''
            return v if v and (Path(v) / 'BlackOps3.exe').is_file() else None
    return None


def _inside_exports(folder):
    try:
        f = Path(folder).resolve()
        return f if f.is_dir() and EXPORT_ROOT.resolve() in f.parents else None
    except OSError:
        return None


def packages():
    """every Black Ops 3 package under the export folder, newest first: what it is, whether it is complete, whether it was installed from here"""
    out = []
    root = EXPORT_ROOT
    for bat in sorted(root.glob('*/*/*_bo3_package/install.bat'), key=lambda x: x.stat().st_mtime, reverse=True) if root.is_dir() else []:
        d = bat.parent

        def pf(n):          # a package file: sorted into installer\ or notes\ (packages from 2026-11-27 on), or at the top (older ones)
            return next((d / s / n for s in ('installer', 'notes', '') if (d / s / n).is_file()), d / n)
        maps = []
        try:
            mj = json.loads(pf('map.json').read_text(encoding='utf-8-sig')) if pf('map.json').is_file() else {}
            maps = [m.get('name') for m in mj.get('maps') or [] if m.get('name')]
        except ValueError:
            mj = {}
        log = pf('installed_files.txt')
        notes = [n for n, f in (('placements missing', 'missing_placements.txt'), ('A PART WAS NOT MADE', 'missing_parts.txt'), ('hidden things left out', 'left_out_on_purpose.txt'),
                                ('has collision', 'COLLISION READ ME.txt')) if pf(f).is_file()]
        out.append(dict(name=d.name[:-len('_bo3_package')], folder=str(d), made=d.stat().st_mtime, maps=maps, notes=notes,
                        incomplete=pf('missing_placements.txt').is_file() or pf('missing_parts.txt').is_file(),
                        installed=log.is_file() and log.stat().st_size > 0, map_label=d.parent.parent.name))
    return out


def package_action(folder, action):
    """open / install / uninstall one package of the export folder. Install and uninstall open their own console window, where every step is shown."""
    import sys
    d = _inside_exports(folder)
    if d is None or not (d / 'install.bat').is_file():
        return False, 'not a package of the export folder'
    if action == 'open':
        subprocess.Popen(['explorer', str(d)])
        return True, str(d)
    if action == 'install':
        bo3 = chosen_bo3()
        subprocess.Popen(window_line(subprocess.list2cmdline([str(d / 'install.bat')] + ([bo3] if bo3 else [])), pause=False), cwd=str(d),
                         creationflags=getattr(subprocess, 'CREATE_NEW_CONSOLE', 0))
        return True, 'The installer opened in its own window' + (' on ' + bo3 if bo3 else ': it asks which Black Ops III folder to use')
    if action == 'uninstall':
        plug = bo3_plugin()
        if plug is None:
            return False, 'the Cold War to BO3 plug-in is not beside the Map Kit'
        bo3 = chosen_bo3()
        cmd = [sys.executable, str(plug), 'uninstall', str(d), '--ask'] + (['--bo3', bo3] if bo3 else [])
        subprocess.Popen(window_line(subprocess.list2cmdline(cmd)), cwd=str(d), creationflags=getattr(subprocess, 'CREATE_NEW_CONSOLE', 0))
        return True, 'A window opened: it lists what would be removed and asks before it removes anything'
    return False, 'unknown action'


def install_package():
    """Open the finished package's installer in its own console window, on the Black Ops III folder chosen in Greyhound when there is one;
    otherwise it shows the folders it found and the user picks one there."""
    f = Path(JOB.get('folder') or '')
    if JOB.get('state') != 'done' or not (f / 'install.bat').is_file():
        return False, 'there is no finished Black Ops 3 package to install'
    bo3 = chosen_bo3()
    subprocess.Popen(window_line(subprocess.list2cmdline([str(f / 'install.bat')] + ([bo3] if bo3 else [])), pause=False), cwd=str(f),
                     creationflags=getattr(subprocess, 'CREATE_NEW_CONSOLE', 0))
    return True, str(f)
