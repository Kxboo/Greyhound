"""cw_mapkit viewer server (local only, 127.0.0.1).

    /                       launcher: game status, cached maps, prepare / open / clear
    /m/<map_id>/index.html  the viewer for one cached map; /m/<map_id>/data/* is served from that map's cache folder
    /mini                   redirect to the viewer (mini player) for the map loaded in the game
    /camera                 live game camera (read-only memory read)
    /api/status  GET        game + cache status
    /api/job     GET        progress of the running prepare
    /api/prepare POST       start a prepare (?force=1 to rebuild)
    /api/clear   POST       ?map=ID&confirm=yes  or  ?all=1&confirm=yes  (deletes the cache folder)
POST actions need the X-Viewer-Action header and a local Origin, so other websites cannot trigger them.
"""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent   # the bundled runtime's ._pth does not add the script folder to sys.path
for _p in (HERE / 'vendor', HERE):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))
import quiet_children  # noqa: E402,F401  (helper programs start without a console window flashing up)

import json  # noqa: E402
import math  # noqa: E402
import mimetypes  # noqa: E402
import os  # noqa: E402
import struct  # noqa: E402
import subprocess  # noqa: E402
import threading  # noqa: E402
import time  # noqa: E402
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer  # noqa: E402
from urllib.parse import parse_qs, unquote, urlparse  # noqa: E402

from mapkit_core import pipeline  # noqa: E402
from mapkit_core.cache import MapCache, clear_all, list_maps  # noqa: E402
from mapkit_core.common import (CACHE_ROOT, DATA_ROOT, EXPORT_FOLDER_HOME, EXPORT_ROOT, HOME, HOME_SOURCE, PY,  # noqa: E402
                                load_settings, process, save_settings)

VIEWER = HERE / 'viewer'
PREPARE_LOG = DATA_ROOT / 'prepare.log'   # GREYHOUND_PLUGIN_DATA, or the plugin folder


def find_native():
    """The native Rust viewer: a shipped build in bin\\, else a local `cargo build --release` of cw_view\\."""
    for p in (HERE / 'bin' / 'cw_view.exe', HERE / 'cw_view' / 'target' / 'release' / 'cw_view.exe'):
        if p.exists():
            return p
    return HERE / 'bin' / 'cw_view.exe'


NATIVE = find_native()   # looked up again on each use (a build may appear while the server runs)


def launch_native(map_id, mini=True):
    """Start cw_view.exe detached for one map. The cache folder is passed in CW_MAPKIT_CACHE so it finds the same cache."""
    exe = find_native()
    if not exe.exists():
        return False, 'cw_view.exe is not built yet (cd cw_view; cargo build --release, or put it in bin\\)'
    flags = getattr(subprocess, 'DETACHED_PROCESS', 0) | getattr(subprocess, 'CREATE_NEW_PROCESS_GROUP', 0)
    env = dict(os.environ, CW_MAPKIT_CACHE=str(CACHE_ROOT))
    subprocess.Popen([str(exe), '--map', map_id] + (['--mini'] if mini else []), cwd=str(exe.parent), creationflags=flags, env=env,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL)
    return True, None
# renderer frame pointer (newest Cold War build first: the update of 12-03 moved it +0x1C00) and the camera block in it
FRAME_ROOTS, CAMERA = (0x17c45298, 0x17c43698), 0x120
LOCK = threading.Lock()          # camera reads only
STATUS_LOCK = threading.Lock()   # game identification (about a second): must never block /camera
STATE = {'proc': None, 'status': None, 'status_at': 0.0}
JOB = {'proc': None, 'map_id': None, 'started': 0.0, 'log': None, 'clearing': False}


def read_camera():
    with LOCK:
        err = 'no game'
        for _ in (0, 1):
            try:
                if STATE['proc'] is None:
                    STATE['proc'] = process()
                p = STATE['proc']
                good = None
                for root in FRAME_ROOTS:          # the first frame pointer that holds a valid camera (either Cold War build)
                    try:
                        frame = p.u64(p.base + root)
                        f = struct.unpack('<16f', p.read(frame + CAMERA, 0x40)) if frame else None
                    except OSError:
                        f = None
                    if f and all(math.isfinite(v) for v in (*f[0:3], *f[4:7], f[8], f[13])) and abs(math.hypot(*f[4:7]) - 1) <= 0.05:
                        good = f
                        break
                if good is None:
                    return dict(ok=False, error='camera block not valid (loading screen or menu?)')
                f = good
                pos, fwd, sx, sy = f[0:3], f[4:7], f[8], f[13]
                return dict(ok=True, pos=list(pos), fwd=list(fwd), fov_y=math.degrees(2 * math.atan(1 / sy)) if sy > 0.1 else 50.0,
                            aspect=(sy / sx) if sx > 0.1 else 1.6)
            except Exception as exc:
                STATE['proc'] = None
                err = str(exc)
        return dict(ok=False, error=err)


def game_status(detect=False):
    """The game is only looked at when the user asks (Detect button, Prepare, mini window); polling just returns the last result."""
    if detect:
        with STATUS_LOCK:
            STATE['status'] = pipeline.status()
            STATE['status_at'] = time.time()
    st = STATE['status']
    s = dict(st) if st else dict(game_running=False, map_hash=None, map_id=None, label=None, cached=False, complete=False)
    s['checked'] = st is not None
    s['checked_at'] = STATE['status_at']
    # a saved map's progress may have changed since the last detect
    if s.get('map_id'):
        c = MapCache(s['map_id'])
        s['cached'] = c.exists()
        s['complete'] = c.complete() if s['cached'] else False
    s['caches'] = list_maps()
    s['job'] = job_info()
    s['cache_root'] = str(CACHE_ROOT)
    try:
        from mapkit_core.library import Library
        s['library'] = Library().info()
    except Exception:
        s['library'] = None
    s['native'] = find_native().exists()
    return s


def job_info():
    """A prepare may have been started here or from the command line; both write <cache>/viewer/prepare_status.json."""
    own = JOB['proc'] is not None and JOB['proc'].poll() is None
    info = dict(running=own, clearing=JOB['clearing'], map_id=JOB['map_id'], started=JOB['started'])
    ids = [JOB['map_id']] if JOB['map_id'] else []
    st = STATE.get('status') or {}
    if st.get('map_id') and st['map_id'] not in ids:
        ids.append(st['map_id'])
    for mid in ids:
        try:
            prog = json.loads((MapCache(mid).viewer / 'prepare_status.json').read_text())
        except Exception:
            continue
        fresh = time.time() - prog.get('updated', 0) < 900 and prog.get('phase') not in ('ready', 'paused')
        if fresh or (own and mid == JOB['map_id']):
            info.update(map_id=mid, progress=prog)
            info['pausing'] = (MapCache(mid).dir / 'pause.flag').exists()
            info['running'] = info['running'] or fresh
            break
    if JOB['proc'] is not None and not own:
        info['exit_code'] = JOB['proc'].returncode
        if JOB['proc'].returncode:   # it crashed before or outside the step log: show why
            try:
                info['error'] = '\n'.join(PREPARE_LOG.read_text(errors='replace').strip().splitlines()[-14:])
            except Exception:
                info['error'] = 'prepare stopped with exit code %s (no log)' % JOB['proc'].returncode
    return info


def start_prepare(force, models_only=False):
    if JOB['clearing']:
        return dict(started=False, reason='a cache is being deleted')
    if job_info()['running']:
        return dict(started=False, reason='a prepare is already running')
    s = game_status(True)
    if not s['game_running']:
        return dict(started=False, reason='Cold War is not running with a map loaded')
    args = [PY, str(HERE / 'mapkit.py'), 'prepare'] + (['--force'] if force else []) + (['--models-only'] if models_only else [])
    PREPARE_LOG.parent.mkdir(parents=True, exist_ok=True)
    log = open(PREPARE_LOG, 'w')
    JOB.update(proc=subprocess.Popen(args, cwd=str(HERE), stdout=log, stderr=subprocess.STDOUT), map_id=s['map_id'], started=time.time())
    return dict(started=True, map_id=s['map_id'])


def support_report():
    """One text block a person can paste to get help: versions, every map's steps and errors, the library, the game, a log tail."""
    import platform
    from mapkit_core.common import GREYHOUND
    from mapkit_core.library import Library
    L = [f"cw_mapkit support report  {time.strftime('%Y-%m-%d %H:%M:%S')}", f"python {sys.version.split()[0]} on {platform.platform()}"]
    try:
        L.append(f"Greyhound: {GREYHOUND}  (built {time.strftime('%Y-%m-%d %H:%M', time.localtime(GREYHOUND.stat().st_mtime))})")
    except Exception:
        L.append(f'Greyhound: {GREYHOUND} (not found)')
    st = STATE.get('status') or {}
    L.append(f"game: detected={bool(STATE.get('status'))} running={st.get('game_running')} map={st.get('map_id')} label={st.get('label')} error={st.get('error')}")
    j = job_info()
    L.append(f"job: running={j.get('running')} map={j.get('map_id')} exit_code={j.get('exit_code')}")
    if j.get('error'):
        L.append('job error:\n' + j['error'])
    lib = Library().info()
    L.append(f"model library: {lib.get('models')} models")
    newest = None
    for m in list_maps():
        steps = ', '.join(f'{k}={v}' for k, v in m['steps'].items())
        L.append(f"\n== {m['label']} ({m['map_id']})  {m['bytes'] / 1e6:.0f} MB  complete={m['complete']}\n   steps: {steps}")
        c = m.get('counts') or {}
        L.append('   counts: ' + ', '.join(f'{k}={c[k]}' for k in ('static', 'unique_models', 'models_failed', 'models_from_library', 'splines', 'collision_models', 'stand_in_models', 'unexported_placements', 'spline_bounds_median_error') if k in c))
        for k, v in (MapCache(m['map_id']).manifest().get('steps') or {}).items():
            if v.get('status') == 'failed':
                L.append(f"   {k} FAILED: {(v.get('error') or '')[:300]}")
        if newest is None or (m.get('updated') or 0) > (newest.get('updated') or 0):
            newest = m
    if newest:
        L.append(f"\n-- last 60 log lines of {newest['label']} --")
        L.append(pipeline.read_log(newest['map_id'], 'export', 60))
    return '\n'.join(L)


def prepare_pids():
    """Every running prepare of THIS copy (<plugin>\\mapkit.py prepare, as the launcher and Greyhound start it); other mapkit
    installs on the machine are left alone."""
    script = str(HERE / 'mapkit.py').replace("'", "''")
    ps = ("$s=[regex]::Escape('%s'); Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -match ($s + '\"?\\s+prepare') } "
          "| Select -Expand ProcessId") % script
    out = subprocess.run(['powershell', '-NoProfile', '-Command', ps], capture_output=True, text=True, timeout=20).stdout
    return [int(x) for x in out.split() if x.isdigit()]


def current_map_id():
    ids = [JOB['map_id']] if JOB['map_id'] else []
    st = STATE.get('status') or {}
    if st.get('map_id'):
        ids.append(st['map_id'])
    for mid in ids:
        if (MapCache(mid).viewer / 'prepare_status.json').exists():
            return mid
    return ids[0] if ids else None


SERVER = None
MOVE = dict(running=False, done=0, total=0, message='', error='')


def _count_maps(folder):
    try:
        return sum(1 for d in (Path(folder) / 'cache').iterdir() if d.is_dir() and d.name.startswith('cw_'))
    except Exception:
        return 0


def note_home():
    """Remember the previous storage folder when it changes (the export folder moved, or the user picked another one), so the launcher can offer to bring the maps along."""
    s = load_settings()
    if s.get('last_home') != str(HOME):
        if s.get('last_home'):
            s['previous_home'] = s['last_home']
        s['last_home'] = str(HOME)
        try:
            save_settings(s)
        except OSError:
            pass


def location_info():
    s = load_settings()
    others = []
    for f in dict.fromkeys([s.get('previous_home') or '', str(DATA_ROOT)]):
        if f and Path(f).resolve() != Path(HOME).resolve() and _count_maps(f):
            others.append(dict(folder=f, maps=_count_maps(f)))
    return dict(home=str(HOME), source=HOME_SOURCE, cache=str(CACHE_ROOT), exports=str(EXPORT_ROOT),
                export_default=str(EXPORT_FOLDER_HOME) if EXPORT_FOLDER_HOME else '', custom=s.get('folder') or '',
                other=others, move=dict(MOVE), maps_here=_count_maps(HOME))


def restart_server():
    """Start a fresh copy of this server (it re-reads the storage folder at start-up) and let this one finish."""
    def go():
        time.sleep(0.8)   # let the reply that asked for this reach the page
        flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0) | getattr(subprocess, 'CREATE_NEW_PROCESS_GROUP', 0)
        try:
            log = open(DATA_ROOT / 'plugin.log', 'a')
        except OSError:
            log = subprocess.DEVNULL
        # the new copy starts first and waits for the port (this process would exit before it could start anything)
        subprocess.Popen([sys.executable] + sys.argv, cwd=str(HERE), creationflags=flags, stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                         env=dict(os.environ, MAPKIT_RESTART='1'))
        try:
            SERVER.shutdown()
            SERVER.server_close()
        except Exception:
            pass
    threading.Thread(target=go, daemon=True).start()


def _move_children(src, dst, label):
    src, dst = Path(src), Path(dst)
    if not src.is_dir() or src.resolve() == dst.resolve():
        return
    dst.mkdir(parents=True, exist_ok=True)
    import shutil
    for item in sorted(src.iterdir()):
        target = dst / item.name
        MOVE['message'] = f'Moving {label}: {item.name}'
        if target.exists():
            continue   # never overwrite what is already in the new folder
        shutil.move(str(item), str(target))
        MOVE['done'] += 1


def change_location(mode, folder, move_from):
    """mode: 'custom' (use `folder`), 'default' (follow Greyhound's export folder), 'keep' (location unchanged, only bring maps over).
    move_from: a storage folder whose cache\\ and exports\\ are moved into the new one."""
    s = load_settings()
    if mode == 'custom':
        s['folder'] = folder
    elif mode == 'default':
        s.pop('folder', None)
    target = Path(folder) if mode == 'custom' else (HOME if mode == 'keep' else (EXPORT_FOLDER_HOME or DATA_ROOT))
    try:
        (target / 'cache').mkdir(parents=True, exist_ok=True)
        (target / 'exports').mkdir(parents=True, exist_ok=True)
        probe = target / '.write_test'
        probe.write_text('ok')
        probe.unlink()
    except OSError as e:
        MOVE.update(running=False, error=f'That folder cannot be used: {e}')
        return
    MOVE.update(running=True, done=0, total=0, message='Starting...', error='')
    try:
        if move_from:
            mf = Path(move_from)
            MOVE['total'] = sum(1 for sub in ('cache', 'exports') if (mf / sub).is_dir() for _ in (mf / sub).iterdir())
            _move_children(mf / 'cache', target / 'cache', 'saved maps')
            _move_children(mf / 'exports', target / 'exports', 'exports')
        s['last_home'] = str(target)
        if str(target) != str(HOME):
            s['previous_home'] = str(HOME)
        save_settings(s)
        MOVE.update(running=False, message='Done. Restarting Map Kit...')
    except Exception as e:
        MOVE.update(running=False, error=f'{type(e).__name__}: {e}')
        return
    if mode != 'keep' or str(target) != str(HOME):
        restart_server()


def pick_folder(initial=''):
    """The Windows folder dialog (this server runs on the same PC as the browser)."""
    ps = ("Add-Type -AssemblyName System.Windows.Forms;$d=New-Object System.Windows.Forms.FolderBrowserDialog;"
          "$d.Description='Where should Map Kit keep its cache and exports?';$d.ShowNewFolderButton=$true;"
          "if($env:MK_INITIAL -and (Test-Path $env:MK_INITIAL)){$d.SelectedPath=$env:MK_INITIAL};"
          "$f=New-Object System.Windows.Forms.Form;$f.TopMost=$true;if($d.ShowDialog($f) -eq 'OK'){[Console]::Out.Write($d.SelectedPath)}")
    try:
        r = subprocess.run(['powershell', '-NoProfile', '-STA', '-Command', ps], capture_output=True, text=True, timeout=600,
                           env=dict(os.environ, MK_INITIAL=initial), creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        return r.stdout.strip()
    except Exception:
        return ''


def pause_prepare():
    """Ask the running prepare to stop after the batches in flight; nothing is lost, Resume continues."""
    mid = current_map_id()
    if not mid or not job_info()['running']:
        return dict(paused=False, reason='nothing is being prepared')
    (MapCache(mid).dir / 'pause.flag').write_text('pause')
    return dict(paused=True, map_id=mid)


def stop_prepare():
    """Emergency stop (for example the game crashed): end the prepare processes now. Finished models stay saved; Resume continues."""
    mid = current_map_id()
    killed = []
    for pid in prepare_pids():
        subprocess.run(['taskkill', '/PID', str(pid), '/T', '/F'], capture_output=True, timeout=20)
        killed.append(pid)
    if mid:
        (MapCache(mid).dir / 'pause.flag').unlink(missing_ok=True)
        try:
            p = MapCache(mid).viewer / 'prepare_status.json'
            prog = json.loads(p.read_text()) if p.exists() else {}
            prog.update(updated=time.time(), phase='paused', message='Stopped. Everything finished so far is saved; press Resume to continue.')
            p.write_text(json.dumps(prog))
        except Exception:
            pass
    JOB['proc'] = None
    return dict(stopped=bool(killed), killed=killed, map_id=mid)


def clear(map_id, everything):
    if JOB['clearing']:
        return dict(cleared=False, reason='already deleting')
    if job_info()['running']:
        return dict(cleared=False, reason='a prepare is running; wait for it to finish')

    def work():
        try:
            if everything:
                clear_all()
            elif map_id:
                MapCache(map_id).clear()
        finally:
            JOB['clearing'] = False
            STATE['status_at'] = 0.0
    JOB['clearing'] = True
    threading.Thread(target=work, daemon=True).start()
    return dict(cleared=True, started=True)


class Handler(SimpleHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'   # keep-alive: the viewer polls /camera many times a second

    def log_message(self, *a):
        pass

    def send_json(self, obj, code=200):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def send_file(self, path):
        path = Path(path)
        if not path.is_file():
            self.send_error(404)
            return
        ctype = mimetypes.guess_type(str(path))[0] or 'application/octet-stream'
        if path.suffix == '.bin':
            ctype = 'application/octet-stream'
        data = path.read_bytes()
        self.send_response(200)
        self.send_header('Content-Type', ctype + ('; charset=utf-8' if ctype.startswith('text/') or ctype.endswith('json') else ''))
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control', 'no-store' if path.suffix in ('.json', '.html') else 'max-age=300')
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        u = urlparse(self.path)
        path = unquote(u.path)
        if path in ('/', '/index.html'):
            return self.send_file(HERE / 'launcher.html')
        if path == '/camera':
            return self.send_json(read_camera())
        if path == '/api/version':
            return self.send_json(dict(build=BUILD, pid=os.getpid()))
        if path == '/api/status':
            return self.send_json(game_status(bool(parse_qs(u.query).get('fresh'))))
        if path == '/api/maps':   # cheap: no game attach, no directory scan; the viewer's cache panel uses this
            from mapkit_core.library import Library
            return self.send_json(dict(caches=list_maps(), cache_root=str(CACHE_ROOT), job=job_info(), native=find_native().exists(), library=Library().info()))
        if path == '/api/location':
            return self.send_json(location_info())
        if path == '/api/report':
            body = support_report().encode('utf8', 'replace')
            self.send_response(200)
            self.send_header('Content-Type', 'text/plain; charset=utf-8')
            self.send_header('Cache-Control', 'no-store')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if path == '/api/verify':
            mid = parse_qs(u.query).get('map', [''])[0]
            if not mid.replace('_', '').isalnum():
                return self.send_error(400)
            return self.send_json(pipeline.verify(mid))
        if path == '/api/job':
            return self.send_json(job_info())
        if path == '/api/export_status':
            from mapkit_core import export as mexport
            return self.send_json(mexport.info())
        if path == '/api/packages':          # the Black Ops 3 packages made so far (the page's "Packages" list)
            from mapkit_core import export as mexport
            return self.send_json(dict(packages=mexport.packages(), bo3=mexport.chosen_bo3(), root=str(mexport.EXPORT_ROOT)))
        if path == '/api/log':
            q = parse_qs(u.query)
            mid = q.get('map', [''])[0]
            if not mid.replace('_', '').isalnum():
                return self.send_error(400)
            which = 'report' if q.get('which', ['export'])[0] == 'report' else 'export'
            body = pipeline.read_log(mid, which, min(int(q.get('tail', ['300'])[0]), 200000)).encode('utf8', 'replace')
            self.send_response(200)
            self.send_header('Content-Type', 'text/plain; charset=utf-8')
            self.send_header('Cache-Control', 'no-store')
            if q.get('download'):
                self.send_header('Content-Disposition', f'attachment; filename="{mid}_{which}.txt"')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if path.startswith('/api/'):
            return self.send_json(dict(error='use POST for actions'), 405)
        if path == '/mini':
            s = game_status(True)
            if s.get('map_id') and MapCache(s['map_id']).exists():
                self.send_response(302)
                self.send_header('Location', f"/m/{s['map_id']}/index.html?mini=1")
                self.send_header('Content-Length', '0')
                self.end_headers()
                return
            return self.send_error(404, 'no cache for the map loaded in the game; open http://127.0.0.1:8770/ and prepare it')
        if path.startswith('/m/'):
            parts = path.split('/', 3)    # '', 'm', id, rest
            if len(parts) < 4 or not parts[2].replace('_', '').isalnum():
                return self.send_error(404)
            map_id, rest = parts[2], parts[3]
            if rest.startswith('data/'):
                rel = rest[5:]
                base = MapCache(map_id).viewer
                if rel == 'manifest.json':
                    return self.send_file(MapCache(map_id).manifest_path)
                target = (base / rel).resolve()
                if base.resolve() not in target.parents:
                    return self.send_error(403)
                return self.send_file(target)
            target = (VIEWER / (rest or 'index.html')).resolve()
            if VIEWER.resolve() not in target.parents and target != VIEWER.resolve():
                return self.send_error(403)
            return self.send_file(target)
        self.send_error(404)

    def do_POST(self):
        origin = self.headers.get('Origin')
        port = self.server.server_address[1]
        ours = {f'http://127.0.0.1:{port}', f'http://localhost:{port}'}
        if self.headers.get('X-Viewer-Action') != '1' or (origin is not None and origin not in ours):
            return self.send_json(dict(error='forbidden'), 403)
        u = urlparse(self.path)
        q = parse_qs(u.query)
        body = {}
        try:
            n = int(self.headers.get('Content-Length') or 0)
            if 0 < n < 8_000_000:
                body = json.loads(self.rfile.read(n).decode('utf8'))
        except Exception:
            body = {}
        if u.path == '/api/export_models':
            from mapkit_core import export as mexport
            mid = str(body.get('map_id') or '')
            if not mid.replace('_', '').isalnum() or not MapCache(mid).exists():
                return self.send_json(dict(started=False, reason='unknown map'))
            if job_info()['running']:
                return self.send_json(dict(started=False, reason='a map is being prepared; wait for it to finish'))
            s = game_status(True)
            if not s.get('game_running') or s.get('map_id') != mid:
                have = s.get('label') or s.get('map_id') or 'no map'
                want = MapCache(mid).manifest().get('label') or mid
                return self.send_json(dict(started=False, reason=f'Models can only be exported while the game is on the same map. The game is on {have}; load {want} first.'))
            if body.get('bo3'):          # ready for Black Ops 3: the package the Cold War to BO3 plug-in makes (models in BO3's formats, materials, install script)
                ok, msg = mexport.start_bo3(mid, MapCache(mid).manifest().get('label'), 'models', body.get('names') or [])
            else:
                ok, msg = mexport.start(mid, MapCache(mid).manifest().get('label'), body.get('names') or [], reverse_lod=bool(body.get('reverse_lod', True)),
                                        layout='batch' if body.get('layout') == 'batch' else 'folders')
            return self.send_json(dict(started=ok, reason=None if ok else msg, folder=msg if ok else None))
        if u.path == '/api/export_bo3':          # world surfaces / spline models of the map the game is on -> a Black Ops 3 package
            from mapkit_core import export as mexport
            mid = str(body.get('map_id') or '')
            kind = str(body.get('kind') or '')
            if not mid.replace('_', '').isalnum() or not MapCache(mid).exists():
                return self.send_json(dict(started=False, reason='unknown map'))
            if job_info()['running']:
                return self.send_json(dict(started=False, reason='a map is being prepared; wait for it to finish'))
            s = game_status(True)
            if not s.get('game_running') or s.get('map_id') != mid:
                have = s.get('label') or s.get('map_id') or 'no map'
                want = MapCache(mid).manifest().get('label') or mid
                return self.send_json(dict(started=False, reason=f'This is read from the running game: it must be on the same map. The game is on {have}; load {want} first.'))
            label = MapCache(mid).manifest().get('label')
            map_name, dest = str(body.get('name') or ''), None
            if kind in ('map', 'gallery'):          # where it goes: an export to resume (the one found, or the folder the user gave), else a new folder in the destination
                from mapkit_core import bo3map
                if body.get('resume') and kind == 'map':
                    given = str(body.get('resume_folder') or '').strip().strip('"')
                    found = bo3map.unfinished(label, mid)
                    folder = bo3map.resume_folder(Path(given)) if given else (found[0] if found else None)
                    made = bo3map.parts_made(folder) if folder else {}
                    if folder is None or not made:
                        return self.send_json(dict(started=False, reason=('This is not the folder of an export that can be resumed (its name ends in _bo3_map and it has a "parts" folder with finished parts): ' + given) if given
                                                   else 'NOTHING TO RESUME: no unfinished full-map export of this map was found. Give its folder, or start a new export.'))
                    dest, map_name = folder, sorted(set(made.values()))[0]
                else:
                    root = str(body.get('dest') or '').strip().strip('"')
                    map_name = map_name or bo3map.default_name(mid[3:], label)
                    dest = (Path(root) if root else mexport.EXPORT_ROOT) / mexport._safe(label or mid) / (time.strftime('%Y%m%d_%H%M%S') + '_bo3_' + kind)
            ok, msg = mexport.start_bo3(mid, label, kind, body.get('names') or [], cache=MapCache(mid).dir, dest=dest, map_name=map_name, gallery=bool(body.get('gallery')), include_hidden=bool(body.get('include_hidden')))
            return self.send_json(dict(started=ok, reason=None if ok else msg, folder=msg if ok else None))
        if u.path == '/api/export_plan':          # before an export starts: where it would go, the name it would get, what can be resumed
            from mapkit_core import bo3map
            mid = str(body.get('map_id') or '')
            if not mid.replace('_', '').isalnum() or not MapCache(mid).exists():
                return self.send_json(dict(ok=False, reason='unknown map'))
            return self.send_json(dict(ok=True, **bo3map.plan(mid, MapCache(mid).manifest().get('label'), mid[3:], str(body.get('dest') or '').strip().strip('"') or None)))
        if u.path == '/api/model_preview':          # one model with its colour pictures, for "Show materials" in the viewer (kept small, per map)
            from mapkit_core import export as mexport, matpreview

            def busy():
                if job_info()['running']:
                    return 'A map is being prepared right now: materials can be shown when that has finished.'
                if mexport.JOB.get('state') == 'running':
                    return 'An export is running right now and is using the game: materials can be shown when it has finished.'
                return None
            return self.send_json(matpreview.get(str(body.get('map_id') or ''), str(body.get('name') or ''), body.get('max_texture') or matpreview.MAX_TEXTURE,
                                                 game_status=lambda: game_status(True), busy=busy))
        if u.path == '/api/model_preview_info':
            from mapkit_core import matpreview
            mid = str(body.get('map_id') or '')
            if not mid.replace('_', '').isalnum() or not MapCache(mid).exists():
                return self.send_json(dict(ok=False, reason='unknown map'))
            return self.send_json(dict(ok=True, **matpreview.info(mid)))
        if u.path == '/api/model_preview_clear':
            from mapkit_core import matpreview
            mid = str(body.get('map_id') or '')
            if not mid.replace('_', '').isalnum() or not MapCache(mid).exists():
                return self.send_json(dict(ok=False, reason='unknown map'))
            return self.send_json(dict(ok=True, **matpreview.clear(mid)))
        if u.path == '/api/pick_folder':          # a folder window, for the viewer's "Find..." buttons
            from mapkit_core import offline
            got = offline.pick_folder(str(body.get('title') or 'Choose a folder'))
            return self.send_json(dict(ok=bool(got), folder=got or ''))
        if u.path == '/api/export_open_folder':          # open a folder the viewer shows (the destination, or the export to resume) in Explorer
            folder = Path(str(body.get('folder') or '').strip().strip('"'))
            if not str(folder) or not folder.is_absolute():
                return self.send_json(dict(ok=False, reason='no folder'))
            try:
                folder.mkdir(parents=True, exist_ok=True)
                subprocess.Popen(['explorer', str(folder)])
            except OSError as e:
                return self.send_json(dict(ok=False, reason=str(e)))
            return self.send_json(dict(ok=True))
        if u.path == '/api/package':          # open / install / uninstall one package of the export folder
            from mapkit_core import export as mexport
            ok, msg = mexport.package_action(str(body.get('folder') or ''), str(body.get('action') or ''))
            return self.send_json(dict(ok=ok, message=msg))
        if u.path == '/api/export_install':          # the finished package's own installer, in a console window: the user picks the Black Ops III folder there
            from mapkit_core import export as mexport
            ok, msg = mexport.install_package()
            return self.send_json(dict(started=ok, reason=None if ok else msg))
        if u.path == '/api/label':
            mid = q.get('map', [''])[0]
            label = (q.get('label', [''])[0] or '').strip()[:60]
            if not mid.replace('_', '').isalnum() or not label or not MapCache(mid).exists():
                return self.send_json(dict(renamed=False, reason='need a saved map and a name'))
            pipeline.set_label(mid[3:], label)
            c = MapCache(mid)
            m = c.manifest()
            m['label'] = label
            c.save(m)
            return self.send_json(dict(renamed=True))
        if u.path == '/api/pick_folder':
            return self.send_json(dict(folder=pick_folder(q.get('initial', [''])[0])))
        if u.path == '/api/location':
            mode = q.get('mode', [''])[0]
            if mode not in ('custom', 'default', 'keep'):
                return self.send_json(dict(started=False, reason='bad mode'))
            folder = (q.get('folder', [''])[0] or '').strip()
            if mode == 'custom' and not (folder and Path(folder).is_absolute()):
                return self.send_json(dict(started=False, reason='choose a full folder path, for example D:\\MapKit'))
            if job_info()['running'] or MOVE['running'] or (mexport_running()):
                return self.send_json(dict(started=False, reason='wait until the running prepare or export has finished'))
            move_from = (q.get('move_from', [''])[0] or '').strip()
            threading.Thread(target=change_location, args=(mode, folder, move_from), daemon=True).start()
            return self.send_json(dict(started=True))
        if u.path == '/api/export_cancel':
            from mapkit_core import export as mexport
            return self.send_json(dict(cancelled=mexport.cancel()))
        if u.path == '/api/export_open':
            from mapkit_core import export as mexport
            f = mexport.info().get('folder')
            if f and Path(f).exists():
                subprocess.Popen(['explorer', str(f)])
            return self.send_json(dict(opened=bool(f)))
        if u.path == '/api/prepare':
            return self.send_json(start_prepare(q.get('force', ['0'])[0] == '1', q.get('models', ['0'])[0] == '1'))
        if u.path == '/api/clear_library':
            if q.get('confirm', [''])[0] != 'yes' or job_info()['running']:
                return self.send_json(dict(cleared=False, reason='confirm=yes required and no prepare may be running'))
            from mapkit_core.library import Library
            Library().clear()
            return self.send_json(dict(cleared=True))
        if u.path == '/api/pause':
            return self.send_json(pause_prepare())
        if u.path == '/api/stop':
            return self.send_json(stop_prepare())
        if u.path == '/api/native':
            mid = q.get('map', [''])[0]
            if not mid.replace('_', '').isalnum() or not MapCache(mid).viewable():
                return self.send_json(dict(started=False, reason='that map has no cache the viewer can open yet'))
            ok, reason = launch_native(mid)
            return self.send_json(dict(started=ok, reason=reason))
        if u.path == '/api/clear':
            if q.get('confirm', [''])[0] != 'yes':
                return self.send_json(dict(cleared=False, reason='confirm=yes required'))
            if q.get('all', ['0'])[0] == '1':
                return self.send_json(clear(None, True))
            mid = q.get('map', [''])[0]
            if not mid.replace('_', '').isalnum():
                return self.send_json(dict(cleared=False, reason='bad map id'))
            return self.send_json(clear(mid, False))
        return self.send_json(dict(error='unknown endpoint'), 404)


def mexport_running():
    try:
        from mapkit_core import export as mexport
        return mexport.info().get('state') == 'running'
    except Exception:
        return False


def build_stamp():
    """which build of the Map Kit this is: the newest change among its own files"""
    newest = 0.0
    for pat in ('*.py', 'mapkit_core/*.py', 'launcher.html', 'bin/cw_view.exe'):
        for f in HERE.glob(pat):
            try:
                newest = max(newest, f.stat().st_mtime)
            except OSError:
                pass
    return '%d' % newest


BUILD = build_stamp()


def running_copy(port):
    """the Map Kit that answers on this port -> (its build or None for a copy too old to say, is it busy), or None when none answers"""
    import urllib.request
    if not already_running(port):
        return None

    def ask(path):
        try:
            with urllib.request.urlopen(f'http://127.0.0.1:{port}{path}', timeout=4) as r:
                return json.loads(r.read().decode('utf8', 'replace'))
        except Exception:          # noqa: BLE001 - an old copy does not know the question
            return None
    v = ask('/api/version') or {}
    ex = ask('/api/export_status') or {}
    st = ask('/api/status') or {}
    busy = ex.get('state') == 'running' or bool((st.get('job') or {}).get('running'))
    return v.get('build'), busy


def stop_copy(port):
    """stop the Map Kit that listens on this port (an older build of this plugin): only a process whose command line is a Map Kit's"""
    ps = ("$c = Get-NetTCPConnection -LocalPort %d -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1; if ($c) { $p = Get-CimInstance Win32_Process -Filter \"ProcessId=$($c.OwningProcess)\"; "
          "if ($p -and ($p.CommandLine -match 'mapkit\\.py|viewer_server')) { Stop-Process -Id $p.ProcessId -Force; 'stopped ' + $p.ProcessId } else { 'not a Map Kit' } } else { 'none' }") % port
    try:
        return subprocess.run(['powershell', '-NoProfile', '-Command', ps], capture_output=True, text=True, timeout=30).stdout.strip()
    except (OSError, subprocess.TimeoutExpired) as e:
        return 'failed: %s' % e


class OneServer(ThreadingHTTPServer):
    # On Windows "reuse address" lets a second copy listen on the same port beside the first (every click on "Map Kit..." left one more
    # copy running). Off: one Map Kit per port, and a second start finds the first one instead.
    allow_reuse_address = False


def already_running(port):
    """True when a Map Kit already answers on this port (its launcher page)."""
    import urllib.request
    try:
        with urllib.request.urlopen(f'http://127.0.0.1:{port}/', timeout=3) as r:
            return b'Cold War Map Cache' in r.read(4096)
    except Exception:
        return False


def open_page(port):
    """Show the launcher page in the person's browser: starting the Map Kit from Greyhound's menu must put something on screen.
    Not for a copy that restarted itself (the page is open already), and MAPKIT_NO_BROWSER=1 turns it off (tests, development)."""
    if os.environ.get('MAPKIT_RESTART') or os.environ.get('MAPKIT_NO_BROWSER') or NO_BROWSER:
        return
    url = f'http://127.0.0.1:{port}/'
    try:
        os.startfile(url)
    except Exception:
        try:
            import webbrowser
            webbrowser.open(url)
        except Exception:
            print('open ' + url + ' in a browser')


NO_BROWSER = False


def main(port=8770, no_browser=False):
    global SERVER, NO_BROWSER
    NO_BROWSER = bool(no_browser)
    port = int(os.environ.get('VIEWER_PORT', port))
    note_home()
    replacing = False
    if not os.environ.get('MAPKIT_RESTART'):
        copy = running_copy(port)
        if copy is not None and copy[0] == BUILD:
            print(f'the Map Kit is already running: opening http://127.0.0.1:{port}/')
            open_page(port)
            return
        if copy is not None and copy[1]:
            print('!! AN OLDER Map Kit is running and is BUSY (preparing or exporting): it is left alone. Start the Map Kit again when it has finished, to get the updated one.')
            open_page(port)
            return
        if copy is not None:
            print('an older Map Kit was running (from before an update): replacing it. %s' % stop_copy(port))
            replacing = True
    server = None
    for attempt in range(40 if os.environ.get('MAPKIT_RESTART') or replacing else 1):   # a restarted copy waits for the old one to let go of the port
        try:
            server = SERVER = OneServer(('127.0.0.1', port), Handler)
            break
        except OSError:
            time.sleep(0.5)
    if server is None:
        raise SystemExit(f'port {port} is in use by another program (not a Map Kit). Close it, or set VIEWER_PORT to another port.')
    print(f'cw_mapkit viewer on http://127.0.0.1:{port}/')
    threading.Timer(0.4, open_page, args=(port,)).start()
    server.serve_forever()


if __name__ == '__main__':
    main()
