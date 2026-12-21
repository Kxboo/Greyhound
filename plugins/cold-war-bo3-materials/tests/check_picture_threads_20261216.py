"""(2026-12-16, export speed) pictures are converted by THREADS in the export's own process by default (CWBO3_IMAGE_JOBS unset or 'auto', as
mapexport sets it): measured faster than worker processes with the same pictures byte for byte (research\\export_speed_20261216\\worker_memory:
765 of 765 files identical; threads 48 / 42 / 51 s vs 4 processes 68 / 44 / 82 s). A number above 1 still starts that many worker processes,
which then get OPENBLAS_NUM_THREADS=1 (41 MB reserved each instead of 780), and the variable is put back afterwards."""
import os, sys
from pathlib import Path
HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
from cwbo3 import convert, machine  # noqa: E402
bad = 0


def check(ok, what):
    global bad
    print(('ok   ' if ok else 'BAD  ') + what)
    bad += 0 if ok else 1


src = (HERE / 'cwbo3' / 'convert.py').read_text(encoding='utf8')
check("n_proc = int(want) if want and want.isdigit() else 1" in src, 'default (unset / auto): no worker processes, threads in this process')
check("'%d threads' % n_threads" in src and "'%d worker processes' % n_proc" in src, 'the log line says threads or worker processes, not "N at once"')
check("os.environ['OPENBLAS_NUM_THREADS'] = '1'" in src and "os.environ.pop('OPENBLAS_NUM_THREADS', None)" in src,
      'worker processes (only when asked for) get one maths thread; the setting is put back afterwards')
line, warn = machine.summary(dict(cores=24, free_memory_gb=1.4, free_space_gb=90.0, small_files_per_s=500),
                             machine.choose(dict(cores=24, free_memory_gb=1.4, free_space_gb=90.0, small_files_per_s=500)))
check('pictures on 8 threads' in line and not any('fewer pictures' in w for w in warn), 'the PC line: pictures on threads; the low-memory warning is about models (%s)' % line[-90:])
print('%d bad' % bad)
sys.exit(1 if bad else 0)
