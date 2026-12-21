"""(2026-12-10) the big red Stop button: stopping an export ends its window and EVERY helper; a closed window too; a finished export keeps
    what it leaves open on purpose. Fake exports in their own window and their own data folder (a real export is never touched).
    <Greyhound>\tools\runtime\python.exe -I tools\test_stop_export.py
"""
import json, os, subprocess, sys, time, tempfile
FAKE_SRC = '"""a fake export: ties itself to the Stop switch, starts helpers like a real export, writes their PIDs, then works until stopped (or finishes)"""\nimport json, os, subprocess, sys, time\nsys.path.insert(0, sys.argv[1])\nfrom mapkit_core import export_control\nmode, out = sys.argv[2], sys.argv[3]\nexport_control.register(\'fake_\' + mode, os.path.join(os.environ[\'GREYHOUND_PLUGIN_DATA\'], \'fake_log.txt\'))\npy = sys.executable\nnw = getattr(subprocess, \'CREATE_NO_WINDOW\', 0x08000000)\nkids = [subprocess.Popen([py, \'-c\', \'import time; time.sleep(900)\'], creationflags=nw),                 # like Greyhound: no console\n        subprocess.Popen([py, \'-c\', \'import time; time.sleep(900)\'], creationflags=0x00000008),         # DETACHED_PROCESS\n        subprocess.Popen([py, \'-c\', \'import time; time.sleep(900)\'])]                                     # a plain helper (pool worker)\njson.dump(dict(export=os.getpid(), window=os.getppid(), helpers=[k.pid for k in kids]), open(out, \'w\'))\nif mode == \'finish\':          # a finished export: release, leave one helper running on purpose (like the package folder window)\n    time.sleep(3)\n    for k in kids[1:]: k.kill()\n    export_control.release()\n    sys.exit(0)\ntime.sleep(900)\n'
MK = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PY = sys.executable
FAKE = os.path.join(tempfile.mkdtemp(prefix='stoptest_fake_'), 'fake_export.py')
open(FAKE, 'w', encoding='utf8').write(FAKE_SRC)
data = tempfile.mkdtemp(prefix='stoptest_data_')
env = dict(os.environ, GREYHOUND_PLUGIN_DATA=data)
def alive(pid):
    r = subprocess.run(['tasklist', '/FI', 'PID eq %d' % pid, '/FO', 'CSV', '/NH'], capture_output=True, text=True)
    return r.stdout.strip().startswith('"')
def start(mode):
    out = os.path.join(data, mode + '.json')
    line = 'cmd /c "%s %s %s %s %s"' % (PY, FAKE, MK, mode, out)
    # (2026-12-21, the user: "what are these cmd prompts popping up wth") a console of its own, as a real export has, but never shown
    hidden = subprocess.STARTUPINFO(dwFlags=subprocess.STARTF_USESHOWWINDOW, wShowWindow=subprocess.SW_HIDE)
    subprocess.Popen(line, env=env, creationflags=subprocess.CREATE_NEW_CONSOLE, startupinfo=hidden)
    for _ in range(60):
        if os.path.exists(out) and os.path.getsize(out): break
        time.sleep(0.5)
    time.sleep(1)
    return json.load(open(out))
ok = bad = 0
def check(what, cond, detail=''):
    global ok, bad
    print(('ok   ' if cond else 'BAD  ') + what + ('' if cond else '   ' + str(detail)))
    ok, bad = ok + bool(cond), bad + (not cond)

# A. the Stop button
p = start('stop')
st = subprocess.run([PY, os.path.join(MK, 'mapkit.py'), 'export-status'], env=env, capture_output=True, text=True, cwd=MK)
rec = json.load(open(os.path.join(data, 'export-status.json'))).get('running_export') if os.path.exists(os.path.join(data, 'export-status.json')) else None
check('the card sees the running export (the Stop button shows)', bool(rec), st.stdout[-300:] + st.stderr[-300:])
r = subprocess.run([PY, os.path.join(MK, 'mapkit.py'), 'stop-export'], env=env, capture_output=True, text=True, cwd=MK)
ans = json.load(open(os.path.join(data, 'stop-export.json')))
time.sleep(2)
left = [x for x in [p['export'], p['window']] + p['helpers'] if alive(x)]
check('Stop: the window, the export and ALL 3 helpers are gone', not left, left)
check('Stop: the answer says stopped', ans.get('stopped') is True, ans)
check('Stop: the export log says it was stopped', 'STOPPED with the Stop button' in open(os.path.join(data, 'fake_log.txt'), encoding='utf8').read() if os.path.exists(os.path.join(data, 'fake_log.txt')) else False)
subprocess.run([PY, os.path.join(MK, 'mapkit.py'), 'export-status'], env=env, capture_output=True, text=True, cwd=MK)
check('after Stop the card shows no running export', json.load(open(os.path.join(data, 'export-status.json'))).get('running_export') is None)

# B. the window closed / Ctrl+C (the export process ends abruptly)
p = start('close')
subprocess.run(['taskkill', '/PID', str(p['export']), '/F'], capture_output=True)          # only the export, not its tree
time.sleep(3)
left = [x for x in p['helpers'] if alive(x)]
check('window closed: every helper ends with the export (even the windowless and detached ones)', not left, left)
subprocess.run(['taskkill', '/PID', str(p['window']), '/T', '/F'], capture_output=True)

# C. a finished export keeps what it leaves open on purpose
p = start('finish')
time.sleep(6)
check('finished: the export itself ended', not alive(p['export']))
check('finished: the helper it leaves open on purpose STAYS', alive(p['helpers'][0]))
for x in [p['window']] + p['helpers']:
    if alive(x): subprocess.run(['taskkill', '/PID', str(x), '/T', '/F'], capture_output=True)
print('%d ok, %d bad' % (ok, bad))
sys.exit(1 if bad else 0)
