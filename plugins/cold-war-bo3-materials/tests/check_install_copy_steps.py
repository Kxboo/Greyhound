"""2026-12-05: the installer's compare (lists, not arrays that are copied on each +=) and copy (.NET File.Copy instead of Copy-Item) steps.
Runs the real install.ps1 (package.INSTALL_PS1) with -Yes -NoDatabase on a fake package into a fake Black Ops III folder:
  1. every file arrives with its contents and its time stamp (the next install compares the time stamp), a path over 260 characters too;
  2. a file the folder already has with other contents is backed up first and replaced;
  3. installing again: every file "already there", nothing copied.
The game / Radiant running on this PC does not matter here (that check is taken out of the test copy only)."""
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cwbo3 import package

tmp = Path(tempfile.mkdtemp(prefix='install_copy_'))
try:
    bo3 = tmp / 'bo3game'
    (bo3 / 'gdtdb').mkdir(parents=True)
    (bo3 / 'BlackOps3.exe').write_bytes(b'fake')
    pkg = tmp / 'zm_copytest_bo3_package'
    inst = pkg / 'installer'
    inst.mkdir(parents=True)
    ps1 = package.INSTALL_PS1
    busy = next(ln for ln in ps1.splitlines() if ln.startswith('$busy = Get-Process'))
    (inst / 'install.ps1').write_text(ps1.replace(busy, '$busy = $null'), encoding='utf8')
    files = {}
    for i in range(300):
        rel = Path('texture_assets') / 'cold_war' / 'zm_copytest' / ('pic_%03d.png' % i)
        files[rel] = b'png %d' % i
    deep = Path('model_export') / 'cold_war' / 'zm_copytest' / ('d' * 120) / ('e' * 100) / 'deep_model_lod0.xmodel_bin'
    files[deep] = b'deep'
    files[Path('share') / 'raw' / 'misc' / 'replaced.txt'] = b'ours'
    for rel, data in files.items():
        f = Path('\\\\?\\' + str(pkg / 'bo3' / rel))
        os.makedirs(str(f.parent), exist_ok=True)
        f.write_bytes(data)
        os.utime(str(f), (1700000000 + len(str(rel)), 1700000000 + len(str(rel))))
    (bo3 / 'share' / 'raw' / 'misc').mkdir(parents=True)
    (bo3 / 'share' / 'raw' / 'misc' / 'replaced.txt').write_bytes(b'theirs, older')

    def install():
        # (2026-12-10) its own LOCALAPPDATA: the installer remembers the Black Ops III folder there (cw_bo3_package\bo3_folder.txt); without
        # this the test wrote its FAKE folder into the user's real one and Greyhound's card showed installed maps as 'not installed'
        la = inst.parent / 'localappdata'
        la.mkdir(exist_ok=True)
        r = subprocess.run(['powershell', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', str(inst / 'install.ps1'), '-Bo3', str(bo3), '-Yes', '-NoDatabase'],
                           capture_output=True, text=True, timeout=600, env=dict(os.environ, LOCALAPPDATA=str(la)))
        return r.returncode, r.stdout + r.stderr
    code1, out1 = install()
    arrived = all(Path('\\\\?\\' + str(bo3 / rel)).read_bytes() == data for rel, data in files.items())
    stamps = all(int(os.stat('\\\\?\\' + str(bo3 / rel)).st_mtime) == 1700000000 + len(str(rel)) for rel in files)
    backups = list(inst.glob('backup_*')) + list(pkg.glob('backup_*'))
    backed = any((b / 'share' / 'raw' / 'misc' / 'replaced.txt').is_file() and (b / 'share' / 'raw' / 'misc' / 'replaced.txt').read_bytes() == b'theirs, older' for b in backups)
    code2, out2 = install()
    m = re.search(r'([\d,]+) files: ([\d,]+) new, ([\d,]+) already there, ([\d,]+) would replace', out2)
    checks = [
        ('first install ran (exit 0)', code1 == 0 and 'Exception' not in out1),
        ('every file arrived with its contents, the 260+ character path too', arrived),
        ('every file kept its time stamp', stamps),
        ('the different file was backed up before it was replaced', backed),
        ('second install: every file already there, nothing new or replaced', bool(m) and m.group(2) == '0' and m.group(4) == '0' and m.group(3).replace(',', '') == str(len(files))),
    ]
    for n, ok in checks:
        print('%s %s' % ('ok  ' if ok else 'FAIL', n))
    if not all(ok for _, ok in checks):
        print('---- first install:\n' + out1[-3000:])
        print('---- second install:\n' + out2[-2000:])
        sys.exit(1)
    print('all ok')
finally:
    shutil.rmtree('\\\\?\\' + str(tmp), ignore_errors=True)
