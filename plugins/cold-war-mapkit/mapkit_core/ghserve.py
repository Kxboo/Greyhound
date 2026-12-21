"""One Greyhound process for all the Greyhound calls of a run (`Greyhound.exe serve`), instead of one process per call.

Why: every separate call attached to the game, loaded the name database (about a million names) and listed every asset before it did
anything: ~30 s per call, ~450 s of a ~13 min live read of a small map. The server does that once and keeps it; a command whose load
settings differ, or a game that went away, makes it attach again by itself.

    run(exe, args, timeout, env=None) -> (exit code, stdout text, stderr text, how)       how = 'serve' / 'serve (new attach)' / 'process'

The first call starts the server. If this Greyhound has no serve mode, the server cannot start, or it dies, the call runs as its own
process exactly as before (and later calls do too): nothing is lost, it is only slower. Set GREYHOUND_SERVE=off to always use processes.
Only one command runs in the server at a time (calls from several threads queue); a call while the server is busy also queues.
The server is stopped when the Python process ends.
"""
import atexit
import json
import os
import subprocess
import tempfile
import threading
import time
from pathlib import Path

ENV_KEYS = ('CWBO3_', 'GREYHOUND_', 'CW_')          # the environment Greyhound and its plugins read: sent with every command

_lock = threading.Lock()
_srv = {}          # exe -> Popen
_dead = set()      # exe paths whose serve mode did not work: processes from now on
_attaches = {}     # exe -> attaches its server has made so far
_tmp = None
STATS = {'serve': 0, 'serve_new_attach': 0, 'process': 0, 'seconds_saved_estimate': 0.0}


def enabled():
    return os.environ.get('GREYHOUND_SERVE', 'on').lower() not in ('0', 'off', 'no', 'false')


def _env_now():
    return {k: v for k, v in os.environ.items() if k.startswith(ENV_KEYS)}


def has_serve(exe):
    """does this Greyhound.exe have the serve mode? (an older one would open its window for `serve`): its own text says so"""
    try:
        with open(exe, 'rb') as f:
            data = f.read()
        return b'serve runs assets, superterrain and placements commands' in data
    except OSError:
        return False


def _start(exe):
    global _tmp
    if not has_serve(exe):
        return None
    if _tmp is None:
        _tmp = Path(tempfile.mkdtemp(prefix='gh_serve_'))
    p = subprocess.Popen([str(exe), 'serve'], cwd=str(Path(exe).parent), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                         stderr=subprocess.DEVNULL, text=True, encoding='utf8', errors='replace', bufsize=1)
    _tie_to_this_process(p)
    ready = _read_reply(p, 60)          # {"serve": "ready", "pid": N}
    ok = bool(ready) and ready.get('serve') == 'ready'
    if not ok:
        try:
            p.kill()
        except OSError:
            pass
        return None
    return p


_jobs = []          # Windows job objects holding the servers: closed (by Windows) when this Python ends, however it ends


def _tie_to_this_process(p):
    """(2026-12-10, a user: "Folder In Use" moving the Greyhound folder) the server ends with this Python, however Python ends. atexit does not
    run when the export window is closed (Windows kills Python), and an orphaned 'Greyhound.exe serve' kept the Greyhound folder in use. A job
    object with KILL_ON_JOB_CLOSE: when Python's last handle to it goes, Windows ends every process in it. Best effort, said in nothing."""
    if os.name != 'nt':
        return
    try:
        import ctypes
        from ctypes import wintypes

        class _Basic(ctypes.Structure):
            _fields_ = [('PerProcessUserTimeLimit', ctypes.c_int64), ('PerJobUserTimeLimit', ctypes.c_int64), ('LimitFlags', wintypes.DWORD),
                        ('MinimumWorkingSetSize', ctypes.c_size_t), ('MaximumWorkingSetSize', ctypes.c_size_t), ('ActiveProcessLimit', wintypes.DWORD),
                        ('Affinity', ctypes.c_size_t), ('PriorityClass', wintypes.DWORD), ('SchedulingClass', wintypes.DWORD)]

        class _Io(ctypes.Structure):
            _fields_ = [(n, ctypes.c_ulonglong) for n in ('ReadOps', 'WriteOps', 'OtherOps', 'ReadBytes', 'WriteBytes', 'OtherBytes')]

        class _Ext(ctypes.Structure):
            _fields_ = [('BasicLimitInformation', _Basic), ('IoInfo', _Io), ('ProcessMemoryLimit', ctypes.c_size_t),
                        ('JobMemoryLimit', ctypes.c_size_t), ('PeakProcessMemoryUsed', ctypes.c_size_t), ('PeakJobMemoryUsed', ctypes.c_size_t)]

        k = ctypes.WinDLL('kernel32', use_last_error=True)
        k.CreateJobObjectW.restype = wintypes.HANDLE
        k.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
        k.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
        k.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        job = k.CreateJobObjectW(None, None)
        if not job:
            return
        info = _Ext()
        info.BasicLimitInformation.LimitFlags = 0x2000          # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if k.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info)) and \
                k.AssignProcessToJobObject(job, wintypes.HANDLE(int(p._handle))):
            _jobs.append(job)          # kept open for the life of this Python: the handle closing IS the signal
    except Exception:          # noqa: BLE001 - an older Windows / a job that forbids nesting: the old way (atexit) still stops it
        pass


def _stop_all():
    for p in list(_srv.values()):
        try:
            p.stdin.write(json.dumps({'quit': True}) + '\n')
            p.stdin.flush()
            p.wait(timeout=20)
        except Exception:          # noqa: BLE001
            try:
                p.kill()
            except OSError:
                pass
    _srv.clear()
    if _tmp is not None:          # the few output files of the commands: gone with the run
        import shutil
        shutil.rmtree(_tmp, ignore_errors=True)


atexit.register(_stop_all)


def _process(exe, args, timeout, env):
    p = subprocess.run([str(exe), *map(str, args)], cwd=str(Path(exe).parent), capture_output=True, text=True, timeout=timeout,
                       errors='replace', encoding='utf8', env=env)
    STATS['process'] += 1
    return p.returncode, p.stdout, p.stderr, 'process'


def run(exe, args, timeout=3600, env=None):
    """Greyhound <args> -> (exit, stdout, stderr, how). env: the environment for this call (default: this process's)."""
    exe = str(exe)
    env = dict(os.environ if env is None else env)
    if not enabled() or exe in _dead:
        return _process(exe, args, timeout, env)
    with _lock:
        p = _srv.get(exe)
        if p is not None and p.poll() is not None:          # it ended (crash): a new one
            p = None
        if p is None:
            p = _start(exe)
            if p is None:
                _dead.add(exe)
                return _process(exe, args, timeout, env)
            _srv[exe] = p
        n = int(time.time() * 1000)
        out_f, err_f = _tmp / ('%d.out' % n), _tmp / ('%d.err' % n)
        send_env = {k: env.get(k, '') for k in set(_env_now()) | {k for k in env if k.startswith(ENV_KEYS)}}
        req = dict(argv=[str(a) for a in args], stdout=str(out_f), stderr=str(err_f), env=send_env)
        try:
            p.stdin.write(json.dumps(req) + '\n')
            p.stdin.flush()
            reply = _read_reply(p, timeout)
        except Exception:          # noqa: BLE001 - the server is gone mid-command: this call runs as its own process
            reply = None
        if reply is None:
            try:
                p.kill()
            except OSError:
                pass
            _srv.pop(exe, None)
            return _process(exe, args, timeout, env)
        out = out_f.read_text(encoding='utf8', errors='replace') if out_f.is_file() else ''
        err = err_f.read_text(encoding='utf8', errors='replace') if err_f.is_file() else ''
        for f in (out_f, err_f):
            try:
                f.unlink()
            except OSError:
                pass
        att, n_att = float(reply.get('attach_s') or 0.0), int(reply.get('attaches') or 0)
        new = n_att > _attaches.get(exe, 0)
        _attaches[exe] = n_att
        how = ('serve: new attach %.1f s (attach no. %d of this server)' % (att, n_att) if new else
               'serve: kept attach' if reply.get('reused') else 'serve: no game attach needed')
        STATS['serve_new_attach' if new else 'serve'] += 1
        STATS['attach_seconds'] = STATS.get('attach_seconds', 0.0) + (att if new else 0.0)
        if reply.get('error'):
            err += '\n[serve] ' + str(reply['error'])
        return int(reply.get('exit', 1)), out, err, how


def _read_reply(p, timeout):
    box = {}

    def read():
        box['line'] = p.stdout.readline()

    th = threading.Thread(target=read, daemon=True)
    th.start()
    th.join(timeout)
    if th.is_alive() or not box.get('line'):
        return None
    try:
        return json.loads(box['line'])
    except ValueError:
        return None
