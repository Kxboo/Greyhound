"""(2026-12-16, export speed: model files were unpacked by a Python LZ4 loop) material_conflicts.read_bin uses python-lz4's C decoder from the
plug-in's vendor folder when it is there: the same bytes as the Python decoder (real files: research\\export_speed_20261216\\lz4, 3,217 of
3,217 identical, 8x faster). A package's installer copy of material_conflicts.py has no vendor folder beside it: it still reads with the Python
decoder. A file the C decoder refuses goes the old way."""
import os, shutil, struct, subprocess, sys, tempfile
from pathlib import Path
HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
from cwbo3 import material_conflicts as MC  # noqa: E402
bad = 0


def check(ok, what):
    global bad
    print(('ok   ' if ok else 'BAD  ') + what)
    bad += 0 if ok else 1


check(MC._fast_lz4() is not None, 'the plug-in finds the C decoder (installed or vendor\\lz4)')
tmp = Path(tempfile.mkdtemp(prefix='cw_lz4_'))
raw = bytes(range(256)) * 300 + b'XMODEL' * 5000 + os.urandom(3000)
lz = MC._fast_lz4()
comp = lz.compress(raw, store_size=False)
f = tmp / 'a.xmodel_bin'
f.write_bytes(b'*LZ4*' + struct.pack('<I', len(raw)) + comp)
check(MC.read_bin(f) == raw == MC.lz4_decode(comp, len(raw)), 'a compressed file: C and Python decoders give the same bytes')
MC.write_bin(tmp / 'b.xmodel_bin', raw)
check(MC.read_bin(tmp / 'b.xmodel_bin') == raw, 'a file written by write_bin (all literals) reads back')
g = tmp / 'c.xmodel_bin'
g.write_bytes(b'*LZ4*' + struct.pack('<I', len(raw) - 100) + comp)          # size field smaller than the data: the C decoder refuses
check(MC.read_bin(g) == MC.lz4_decode(comp, len(raw) - 100), 'a file the C decoder refuses: the Python decoder, as before')
inst = tmp / 'pkg' / 'installer'
inst.mkdir(parents=True)
shutil.copy2(HERE / 'cwbo3' / 'material_conflicts.py', inst / 'material_conflicts.py')
code = ('import sys; sys.path.insert(0, %r); import material_conflicts as M; d = M.read_bin(%r); '
        'print(M._fast_lz4() is None, d == M.lz4_decode(open(%r, "rb").read()[9:], %d))') % (str(inst), str(f), str(f), len(raw))
r = subprocess.run([sys.executable, '-I', '-c', code], capture_output=True, text=True)
check(r.stdout.strip() == 'True True', 'the installer copy (no vendor folder) reads with the Python decoder (%s)' % (r.stdout.strip() or r.stderr.strip()[-200:]))
shutil.rmtree(tmp, ignore_errors=True)
print('%d bad' % bad)
sys.exit(1 if bad else 0)
