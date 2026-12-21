"""(2026-12-16, Amsterdam: 9.5 minutes of collision with no line in the log) collision.make_package reads the reader's output as it comes:
each step is said when it starts with the time the one before took, what it left out is said as before, the total at the end, and a failing
reader still gives its last lines as the reason. Here with a stand-in reader (no game files needed)."""
import sys, tempfile
from pathlib import Path
HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
from cwbo3 import collision as C  # noqa: E402
bad = 0


def check(ok, what):
    global bad
    print(('ok   ' if ok else 'BAD  ') + what)
    bad += 0 if ok else 1


tmp = Path(tempfile.mkdtemp(prefix='cw_coll_loud_'))
probe = tmp / 'probe'
probe.mkdir()
(probe / 'cw_collision_package.py').write_text('''import os, sys, time
zone, out = sys.argv[1], sys.argv[2]
print('LEVEL COLLISION: 3 brushes, 9 triangles of the level itself are in the package', flush=True)
for step in ('extract_zone.py', 'make_offline_capture.py', 'export_adapter.py'):
    print('== %s' % step, flush=True); time.sleep(0.2)
print('LEFT OUT ON PURPOSE: 2 of 5 collision placements lie outside the play area', flush=True)
if zone == 'broken':
    sys.stderr.write('Traceback: something went wrong\\n'); sys.exit(2)
os.makedirs(os.path.join(out, 'output'), exist_ok=True)
open(os.path.join(out, 'output', zone + '-world-collision.npz'), 'wb').write(b'npz')
''', encoding='utf8')
said = []
C.probe_folder = lambda: probe
npz, why = C.make_package('mp_test', tmp / 'out', said.append)
check(npz is not None and npz.is_file() and why is None, 'the package is made (%s)' % why)
steps = [s for s in said if s.startswith('   collision: ') and ' now ' in s]
check([s.split(' now ')[1] for s in steps] == ['extract_zone.py', 'make_offline_capture.py', 'export_adapter.py'], 'each step said as it starts (%d)' % len(steps))
check(any('!! collision LEVEL COLLISION' in s for s in said) and any('!! collision LEFT OUT ON PURPOSE' in s for s in said), 'what it left out is said as before')
check(said[-1].startswith('   collision: export_adapter.py took') and 'in all' in said[-1], 'the last step and the total at the end: %s' % said[-1].strip())
said.clear()
npz, why = C.make_package('broken', tmp / 'out2', said.append)
check(npz is None and 'something went wrong' in (why or ''), 'a failing reader: no package, its last lines are the reason (%s)' % (why or '')[:80])
print('%d bad' % bad)
sys.exit(1 if bad else 0)
