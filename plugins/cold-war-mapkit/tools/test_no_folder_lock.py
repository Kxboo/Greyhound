r"""(2026-12-10) Nothing we start may keep the Greyhound folder "in use" after the work.

A user could not move the Greyhound folder ("Folder In Use"): the Prepare / Export windows ended at a cmd /k prompt inside it, and the background
'Greyhound.exe serve' outlived an export window that was closed (Windows kills Python before atexit runs). Now the windows close after
'Press any key' (common.window_line) and the server is in a job object that Windows ends with its Python (ghserve._tie_to_this_process).
    <Greyhound>\tools\runtime\python.exe -I tools\test_no_folder_lock.py
"""
import os
import subprocess
import sys
import time
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN))
ok = bad = 0


def check(what, cond, detail=''):
    global ok, bad
    print(('ok   ' if cond else 'BAD  ') + what + ('' if cond else '   ' + str(detail)[:300]))
    ok, bad = ok + bool(cond), bad + (not cond)


def alive(pid):
    return str(pid) in subprocess.run(['tasklist', '/FI', 'PID eq %d' % pid, '/NH'], capture_output=True, text=True).stdout


from mapkit_core.common import window_line  # noqa: E402

line = window_line(subprocess.list2cmdline([sys.executable, '-c', 'print("ran: " + "ok")']))
r = subprocess.run(line, input='x\n', capture_output=True, text=True, cwd=os.path.expanduser('~'))
check('a window runs its command, then waits for a key and closes (cmd /c, no prompt left behind)',
      line.startswith('cmd /c "') and 'ran: ok' in r.stdout and 'Press any key' in r.stdout, r.stdout[-300:])
check('install.bat windows do not pause twice (it pauses itself)', 'pause' not in window_line('x', pause=False))

if os.name == 'nt':
    parent = subprocess.Popen([sys.executable, '-I', '-c', '''
import sys, subprocess, time
sys.path.insert(0, %r)
from mapkit_core import ghserve
c = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])
ghserve._tie_to_this_process(c)
print(c.pid, len(ghserve._jobs), flush=True)
time.sleep(120)
''' % str(PLUGIN)], stdout=subprocess.PIPE, text=True)
    child, jobs = (int(x) for x in parent.stdout.readline().split())
    before = alive(child)
    subprocess.run(['taskkill', '/F', '/PID', str(parent.pid)], capture_output=True)          # a closed window: Python killed, no atexit
    time.sleep(2)
    after = alive(child)
    if after:
        subprocess.run(['taskkill', '/F', '/PID', str(child)], capture_output=True)
    check('the background Greyhound ends with the Python that started it, however that Python ends', jobs == 1 and before and not after,
          (jobs, before, after))

src = '\n'.join((PLUGIN / 'mapkit_core' / f).read_text(encoding='utf8') for f in ('bo3map.py', 'offline.py', 'export.py'))
check('no window is opened with cmd /k any more', "cmd /k" not in src)
print('%d ok, %d bad' % (ok, bad))
sys.exit(1 if bad else 0)
