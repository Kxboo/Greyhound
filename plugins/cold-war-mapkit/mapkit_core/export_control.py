"""The running Black Ops 3 export, and the big red Stop button on Greyhound's export card (2026-12-10).

The user: "add a big red stop button, it stops all". Closing the export window or Ctrl+C stopped the export itself, but Greyhound.exe is a
Windows program (no console): a Greyhound started for one job (exporting the models, ~1 min) kept working after the window closed.

register()  in the export window, at its start: the export (and everything it starts after this) goes into a Windows job object that ends
            every process in it when the export ends (KILL_ON_JOB_CLOSE; break-away allowed, so the install windows a step opens on purpose
            stay), and export_running.json in the plug-in's data folder names the window and the export.
running()   for the card: the export that is running now, or None (a record whose window is gone is cleared).
stop()      the Stop button: ends the window, the export and every helper it started; the log says so. Only processes the record names
            are ended, and only while they still are the window / Python of that export (a PID Windows gave to another program is left).
"""
import ctypes
import json
import os
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
_JOB = [None]          # the job handle: held for the life of the export (closing it ends everything in the job)


def _file():
    return Path(os.environ.get('GREYHOUND_PLUGIN_DATA') or HERE / 'plugin_data') / 'export_running.json'


def _image(pid):
    """the program name of a running process (lower case), or '' when no process has this PID"""
    try:
        r = subprocess.run(['tasklist', '/FI', 'PID eq %d' % int(pid), '/FO', 'CSV', '/NH'], capture_output=True, text=True, timeout=15,
                           creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    except (OSError, subprocess.SubprocessError, ValueError):
        return ''
    line = (r.stdout or '').strip().splitlines()
    return line[0].split('","')[0].strip('"').lower() if line and line[0].startswith('"') else ''


def _job_for_me():
    """this process into a new job that ends all its processes when the last handle closes (when this export ends, however it ends)"""
    if os.name != 'nt':
        return False
    try:
        from ctypes import wintypes
        k = ctypes.WinDLL('kernel32', use_last_error=True)

        class IO(ctypes.Structure):
            _fields_ = [(n, ctypes.c_ulonglong) for n in ('r', 'w', 'o', 'rb', 'wb', 'ob')]

        class BASIC(ctypes.Structure):
            _fields_ = [('PerProcessUserTimeLimit', ctypes.c_longlong), ('PerJobUserTimeLimit', ctypes.c_longlong), ('LimitFlags', wintypes.DWORD),
                        ('MinimumWorkingSetSize', ctypes.c_size_t), ('MaximumWorkingSetSize', ctypes.c_size_t), ('ActiveProcessLimit', wintypes.DWORD),
                        ('Affinity', ctypes.c_size_t), ('PriorityClass', wintypes.DWORD), ('SchedulingClass', wintypes.DWORD)]

        class EXT(ctypes.Structure):
            _fields_ = [('BasicLimitInformation', BASIC), ('IoInfo', IO), ('ProcessMemoryLimit', ctypes.c_size_t), ('JobMemoryLimit', ctypes.c_size_t),
                        ('PeakProcessMemoryUsed', ctypes.c_size_t), ('PeakJobMemoryUsed', ctypes.c_size_t)]
        k.CreateJobObjectW.restype = wintypes.HANDLE
        k.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
        k.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
        k.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        k.GetCurrentProcess.restype = wintypes.HANDLE
        job = k.CreateJobObjectW(None, None)
        if not job:
            return False
        info = EXT()
        info.BasicLimitInformation.LimitFlags = 0x2000 | 0x800          # KILL_ON_JOB_CLOSE | BREAKAWAY_OK (install windows a step opens stay)
        if k.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info)) and k.AssignProcessToJobObject(job, k.GetCurrentProcess()):
            def calm():          # a finished export: what it leaves open on purpose (its package folder, an install window) stays
                info.BasicLimitInformation.LimitFlags = 0x800
                k.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info))
            _JOB[0] = (job, calm)
            return True
    except (OSError, AttributeError, ValueError):
        pass
    return False


def register(label='', log=''):
    """in the export window, at its start -> True when every helper is tied to the export (said in the log either way)"""
    tied = _job_for_me()
    rec = dict(python_pid=os.getpid(), window_pid=os.getppid(), started=time.time(), label=label or '', log=str(log or ''), tied=tied)
    try:
        f = _file()
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(rec, indent=1), encoding='utf8')
    except OSError:
        pass
    import atexit
    atexit.register(clear, os.getpid())
    return tied


def release():
    """the export FINISHED (not stopped): the job no longer ends its processes when the export ends. Not called on Ctrl+C, a closed window
    or the Stop button, so those still end every helper."""
    if _JOB[0]:
        try:
            _JOB[0][1]()
        except (OSError, ValueError):
            pass
    clear(os.getpid())


def clear(pid=None):
    """the record goes (only this export's own record when pid is given)"""
    f = _file()
    try:
        if pid is not None and json.loads(f.read_text(encoding='utf8')).get('python_pid') != pid:
            return
        f.unlink()
    except (OSError, ValueError):
        pass


def running():
    """the export running now -> dict(label, started, minutes, log) or None"""
    f = _file()
    try:
        rec = json.loads(f.read_text(encoding='utf8'))
    except (OSError, ValueError):
        return None
    if not _image(rec.get('python_pid', 0)).startswith('python'):
        clear()          # the export ended without clearing it (window closed): nothing runs
        return None
    return dict(label=rec.get('label') or '', started=rec.get('started'), minutes=round((time.time() - float(rec.get('started') or time.time())) / 60, 1),
                log=rec.get('log') or '')


def stop(say=print):
    """the Stop button: the window, the export and everything it started -> 0 when stopped (or nothing was running), 1 when something stayed"""
    f = _file()
    try:
        rec = json.loads(f.read_text(encoding='utf8'))
    except (OSError, ValueError):
        say('No export is running.')
        return 0
    py, win = int(rec.get('python_pid') or 0), int(rec.get('window_pid') or 0)
    if not _image(py).startswith('python'):
        clear()
        say('No export is running (its window was already closed).')
        return 0
    try:          # said in the export's own log first, while it can still be written
        if rec.get('log'):
            with open(rec['log'], 'a', encoding='utf8') as fh:
                fh.write('\n!! STOPPED with the Stop button on the export card at %s. What was finished is kept; "Resume an export" continues it.\n'
                         % time.strftime('%I:%M %p').lstrip('0').lower())
    except OSError:
        pass
    flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
    if win and _image(win) == 'cmd.exe':          # the window and all under it
        subprocess.run(['taskkill', '/PID', str(win), '/T', '/F'], capture_output=True, timeout=60, creationflags=flags)
    if _image(py).startswith('python'):          # no window (run from a command line), or it outlived the window
        subprocess.run(['taskkill', '/PID', str(py), '/T', '/F'], capture_output=True, timeout=60, creationflags=flags)
    for _ in range(20):
        if not _image(py).startswith('python'):
            break
        time.sleep(0.5)
    left = _image(py).startswith('python')
    if not left:
        clear()
    say('!! The export could NOT be stopped (process %d still runs): close its window, or end it in Task Manager.' % py if left else
        'Stopped: the export window and everything it started. What was finished is kept; "Resume an export" continues it.')
    return 1 if left else 0


if __name__ == '__main__':          # python export_control.py stop | status
    if (sys.argv[1:] or ['status'])[0] == 'stop':
        sys.exit(stop())
    print(json.dumps(running()))
