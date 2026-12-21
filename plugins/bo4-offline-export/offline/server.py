"""The selector: a page on http://127.0.0.1:<port>/ (this PC only). It never loads the reader itself; it runs
`bo4_offline.py maps` for the map list and one `bo4_offline.py worker` process per map that is read."""
import json
import os
import subprocess
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.request import urlopen

from . import settings
from .worker import MARK

PLUGIN = Path(__file__).resolve().parent.parent
ENTRY = PLUGIN / 'bo4_offline.py'
NO_WINDOW = 0x08000000


class State:
    def __init__(self):
        self.lock = threading.Lock()
        self.settings = settings.load()
        self.maps, self.map_names, self.maps_error = None, {}, ''
        self.worker = None
        self.reset()

    def reset(self):
        self.phase = 'idle'          # idle | reading | ready | exporting | failed
        self.map, self.started, self.read = '', 0.0, None
        self.models, self.models_version = [], 0
        self.progress, self.result, self.message = None, None, ''
        self.log = []

    def public(self):
        with self.lock:
            return {'settings': settings.describe(self.settings), 'maps': self.maps, 'map_names': self.map_names, 'maps_error': self.maps_error,
                    'phase': self.phase, 'map': self.map, 'elapsed': round(time.time() - self.started, 1) if self.phase in ('reading', 'exporting') else 0,
                    'read': self.read, 'model_count': len(self.models), 'models_version': self.models_version, 'progress': self.progress,
                    'result': self.result, 'message': self.message, 'log': self.log[-8:]}


S = State()


def refresh_maps():
    with S.lock:
        install = S.settings.get('install')
        S.maps, S.maps_error = None, ''
    if not settings.is_install(install):
        with S.lock:
            S.maps, S.maps_error = {'zm': [], 'mp': [], 'wz': []}, 'Choose the Black Ops 4 folder (the one that holds BlackOps4.exe and Data).'
        return
    try:
        r = subprocess.run([sys.executable, str(ENTRY), 'maps', '--json', '--install', install], capture_output=True, text=True, timeout=180, creationflags=NO_WINDOW)
        line = next((x for x in reversed(r.stdout.splitlines()) if x.startswith('{')), '')
        data = json.loads(line) if line else None
        with S.lock:
            if data:
                S.maps, S.map_names = data['maps'], data['names']
                if not any(data['maps'].values()):
                    S.maps_error = 'The install opened, but it lists no maps.'
            else:
                S.maps, S.maps_error = {'zm': [], 'mp': [], 'wz': []}, (r.stderr.strip().splitlines() or ['The install did not open.'])[-1]
    except (OSError, subprocess.TimeoutExpired, ValueError) as error:
        with S.lock:
            S.maps, S.maps_error = {'zm': [], 'mp': [], 'wz': []}, f'The install did not open: {error}'


def stop_worker():
    w = S.worker
    S.worker = None
    if w and w.poll() is None:
        try:
            w.stdin.close()
            w.wait(timeout=3)
        except (OSError, subprocess.TimeoutExpired):
            w.kill()


def pump(w, game_map):
    for line in w.stdout:
        if not line.startswith(MARK):
            if line.strip():
                with S.lock:
                    S.log.append(line.strip()[:300])
            continue
        e = json.loads(line[len(MARK):])
        with S.lock:
            if S.worker is not w:
                return
            kind = e['event']
            if kind == 'loaded':
                S.phase, S.read, S.models = 'ready', e['read'], e['models']
                S.models_version += 1
            elif kind == 'failed':
                S.phase, S.message = 'failed', e['message']
            elif kind == 'progress':
                S.progress = {k: e[k] for k in ('stage', 'done', 'total')}
            elif kind == 'exported':
                S.phase, S.result, S.progress = 'ready', e['summary'], None
            elif kind == 'export_failed':
                S.phase, S.message, S.progress = 'ready', 'The export stopped: ' + e['message'], None
    with S.lock:
        if S.worker is w and S.phase in ('reading', 'exporting'):
            code = w.poll()
            S.phase = 'failed'
            S.message = f'The reading process ended unexpectedly while it had {game_map} open' + (f' (exit code {code}).' if code is not None else '.')


def load_map(game_map):
    with S.lock:
        known = [m for group in (S.maps or {}).values() for m in group]
        if game_map not in known:
            return {'ok': False, 'message': 'That map is not in the install.'}
        stop_worker()
        S.reset()
        S.phase, S.map, S.started = 'reading', game_map, time.time()
        settings.DATA.mkdir(parents=True, exist_ok=True)
        errors = open(settings.DATA / 'reader.log', 'w', encoding='utf-8', errors='replace')
        w = S.worker = subprocess.Popen([sys.executable, '-u', str(ENTRY), 'worker', '--install', S.settings['install'], '--map', game_map],
                                        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=errors, text=True, encoding='utf-8', errors='replace',
                                        creationflags=NO_WINDOW)
    threading.Thread(target=pump, args=(w, game_map), daemon=True).start()
    return {'ok': True}


def send(command):
    w = S.worker
    if not w or w.poll() is not None:
        return False
    w.stdin.write(json.dumps(command) + '\n')
    w.stdin.flush()
    return True


def start_export(body):
    with S.lock:
        if S.phase != 'ready':
            return {'ok': False, 'message': 'Read a map first.'}
        valid = {m['key'] for m in S.models if not m['skip']}
        keys = [k for k in body.get('keys', []) if k in valid]
        if not keys:
            return {'ok': False, 'message': 'No exportable model is selected.'}
        prefix = ''.join(ch for ch in str(body.get('prefix', '')) if ch.isalnum() or ch == '_')[:24]
        set_name = ''.join(ch for ch in str(body.get('set', '')) if ch.isalnum() or ch == '_')[:48]
        S.phase, S.started, S.result, S.message = 'exporting', time.time(), None, ''
        S.progress = {'stage': 'models', 'done': 0, 'total': len(keys)}
        ok = send({'cmd': 'export', 'keys': keys, 'prefix': prefix, 'set': set_name, 'gallery': bool(body.get('gallery')), 'install': bool(body.get('install')),
                   'out': S.settings['out'], 'bo3': S.settings.get('bo3', '')})
        if not ok:
            S.phase, S.message = 'failed', 'The reading process is gone; read the map again.'
        return {'ok': ok, 'message': S.message}


def set_folders(body):
    with S.lock:
        before = S.settings.get('install')
        for key in ('install', 'bo3', 'out'):
            if isinstance(body.get(key), str):
                S.settings[key] = body[key].strip().strip('"')
        if not S.settings.get('out'):
            S.settings['out'] = settings.default_out()
        settings.save(S.settings)
        changed = S.settings.get('install') != before
        if changed:
            stop_worker()
            S.reset()
    if changed or S.maps is None:
        threading.Thread(target=refresh_maps, daemon=True).start()
    return {'ok': True}


def open_folder():
    with S.lock:
        folder = (S.result or {}).get('folder') or S.settings.get('out')
    if folder and Path(folder).is_dir():
        os.startfile(folder)
        return {'ok': True}
    return {'ok': False, 'message': 'That folder does not exist yet.'}


class Handler(BaseHTTPRequestHandler):
    server_version = 'bo4-offline-export'

    def log_message(self, *args):
        pass

    def _local(self):
        # this PC only, and only this page: a request from any other site is refused
        host = (self.headers.get('Host') or '').split(':')[0]
        origin = self.headers.get('Origin')
        return host in ('127.0.0.1', 'localhost') and (not origin or origin.split('//')[-1].split(':')[0] in ('127.0.0.1', 'localhost'))

    def _json(self, data, code=200):
        body = json.dumps(data).encode()
        self.send_response(code)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if not self._local():
            return self._json({'ok': False}, 403)
        path = self.path.split('?')[0]
        if path == '/':
            body = (PLUGIN / 'selector.html').read_bytes()
            self.send_response(200)
            self.send_header('Content-Type', 'text/html; charset=utf-8')
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            self.wfile.write(body)
        elif path == '/api/state':
            self._json(S.public())
        elif path == '/api/models':
            with S.lock:
                data = {'version': S.models_version, 'models': S.models}
            self._json(data)
        elif path == '/api/ping':
            self._json({'app': 'bo4-offline-export'})
        else:
            self._json({'ok': False}, 404)

    def do_POST(self):
        if not self._local():
            return self._json({'ok': False}, 403)
        try:
            body = json.loads(self.rfile.read(int(self.headers.get('Content-Length') or 0)) or b'{}')
        except ValueError:
            return self._json({'ok': False, 'message': 'bad request'}, 400)
        path = self.path.split('?')[0]
        if path == '/api/folders':
            self._json(set_folders(body))
        elif path == '/api/load':
            self._json(load_map(str(body.get('map', ''))))
        elif path == '/api/export':
            self._json(start_export(body))
        elif path == '/api/cancel':
            self._json({'ok': send({'cmd': 'cancel'})})
        elif path == '/api/close-map':
            with S.lock:
                stop_worker()
                S.reset()
            self._json({'ok': True})
        elif path == '/api/open-folder':
            self._json(open_folder())
        elif path == '/api/quit':
            self._json({'ok': True})
            threading.Thread(target=self.server.shutdown, daemon=True).start()
        else:
            self._json({'ok': False}, 404)


def main(port=8771, browser=True):
    url = f'http://127.0.0.1:{port}/'
    try:
        server = ThreadingHTTPServer(('127.0.0.1', port), Handler)
    except OSError:
        # already open (the button was pressed twice): show that one
        try:
            if json.loads(urlopen(url + 'api/ping', timeout=3).read()).get('app') == 'bo4-offline-export':
                if browser:
                    webbrowser.open(url)
                print('Already running at', url)
                return 0
        except (OSError, ValueError):
            pass
        print(f'Port {port} is taken by another program; try: bo4_offline.py open --port {port + 1}', file=sys.stderr)
        return 1
    threading.Thread(target=refresh_maps, daemon=True).start()
    print('Black Ops 4 offline export:', url, flush=True)
    if browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        with S.lock:
            stop_worker()
    return 0
