"""2026-12-05: the installer's duplicate step (Remove-Duplicates in package.INSTALL_PS1) read the WHOLE other GDT again for every picture the
database called a duplicate, three times each; installing zm_express beside zm_miami spent 20+ minutes of CPU there. Now each file is read
once. This runs the step in the real PowerShell on a fake Black Ops III folder: another map's big GDT, this package's GDT with the same
pictures (some with another semantic: renamed to the map-only name), a database report naming them. Checks the result (already_defined
lines, the rewritten GDT) and, when an older package.py is given, that it is IDENTICAL to the old code's and how much faster.

    python check_installer_duplicates_speed.py [old package.py to compare with]"""
import os as _os_la, tempfile as _tf_la          # (2026-12-10) the installer remembers the Black Ops III folder under LOCALAPPDATA: a test never writes the user's own
_os_la.environ['LOCALAPPDATA'] = _tf_la.mkdtemp(prefix='cw_test_localappdata_')
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cwbo3 import package

N, FILLER = 1500, 60          # duplicate pictures; filler lines between the other GDT's entries (makes the file big, like a real map's)


def functions(ps1):
    a = ps1.index('function Get-Semantic')
    b = ps1.index('    return ,$removed\n}\n', a) + len('    return ,$removed\n}\n')
    return ps1[a:b]


def old_ps1(path):
    t = Path(path).read_text(encoding='utf8')
    return re.search(r"^INSTALL_PS1 = r'''(.*?)'''", t, re.S | re.M).group(1)


def make(root):
    bo3 = root / 'bo3game'
    sd = bo3 / 'source_data'
    (sd / 'other_map').mkdir(parents=True)
    (sd / 'cold_war' / 'zm_test').mkdir(parents=True)
    other, report = ['{'], []
    for i in range(N):
        sem = 'specularMap' if i % 10 == 0 else 'diffuseMap'
        other += ['\t"img_%05d" ( "image.gdf" )' % i, '\t{', '\t\t"semantic" "%s"' % sem, '\t\t"baseImage" "texture_assets/x/img_%05d.png"' % i,
                  '\t\t"compressionMethod" "compressed high color"', '\t}']
        report.append("Duplicate 'image' asset 'img_%05d' found in %s:%d" % (i, sd / 'other_map' / 'other.gdt', len(other)))
        for j in range(FILLER):          # one list item per LINE: the report's line numbers count lines
            other += ['\t"filler_%05d_%02d" ( "material.gdf" )' % (i, j), '\t{', '\t\t"materialType" "lit"', '\t}']
    other.append('}')
    (sd / 'other_map' / 'other.gdt').write_text('\n'.join(other) + '\n', encoding='utf8')
    for i in range(N):
        (bo3 / 'texture_assets' / 'x').mkdir(parents=True, exist_ok=True)
    for i in range(N):
        (bo3 / 'texture_assets' / 'x' / ('img_%05d.png' % i)).write_bytes(b'')
    mine, lines = ['{'], []
    for i in range(N):
        mine += ['\t"img_%05d" ( "image.gdf" )' % i, '\t{', '\t\t"semantic" "diffuseMap"', '\t\t"baseImage" "texture_assets\\\\cold_war\\\\zm_test\\\\img_%05d.png"' % i,
                 '\t\t"compressionMethod" "compressed high color"', '\t}']
        report.append("Duplicate 'image' asset 'img_%05d' found in %s:%d" % (i, sd / 'cold_war' / 'zm_test' / 'zm_test_images.gdt', len(mine)))
    mine += ['\t"mtl_a" ( "material.gdf" )', '\t{', '\t\t"colorMap" "img_00000"', '\t}', '}']
    (sd / 'cold_war' / 'zm_test' / 'zm_test_images.gdt').write_text('\n'.join(mine) + '\n', encoding='utf8')
    return bo3, '\n'.join(report) + '\n'


def run(ps1, root, label):
    bo3, report = make(root / label)
    rep = root / label / 'report.txt'
    rep.write_text(report, encoding='utf8')
    src = root / label / 'pkg'
    src.mkdir()
    script = root / label / 'run.ps1'
    script.write_text('$ErrorActionPreference = "Stop"\n$Bo3 = "%s"\n$src = "%s"\n'
                      "function Get-LongPath([string]$path) { if ($path -match '^[A-Za-z]:\\\\') { return ('\\\\?\\' + $path) }; return $path }\n"
                      '%s\n$sw = [Diagnostics.Stopwatch]::StartNew()\n$r = Remove-Duplicates ([System.IO.File]::ReadAllText("%s")) @("cold_war\\zm_test\\zm_test_images.gdt")\n'
                      '$sw.Stop()\n"SECONDS " + $sw.Elapsed.TotalSeconds\n$r | ForEach-Object { "LINE " + $_ }\n' % (bo3, src, functions(ps1), rep), encoding='utf8')
    t0 = time.time()
    r = subprocess.run(['powershell', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', str(script)], capture_output=True, text=True, timeout=3600)
    secs = re.search(r'SECONDS ([\d.,]+)', r.stdout)
    lines = [ln[5:] for ln in r.stdout.splitlines() if ln.startswith('LINE ')]
    gdt = (bo3 / 'source_data' / 'cold_war' / 'zm_test' / 'zm_test_images.gdt').read_text(encoding='utf8')
    return dict(code=r.returncode, err=r.stderr[-1500:], out=r.stdout[-800:], seconds=float(secs.group(1).replace(',', '.')) if secs else time.time() - t0, lines=lines, gdt=gdt)


tmp = Path(tempfile.mkdtemp(prefix='installer_dupes_'))
try:
    new = run(package.INSTALL_PS1, tmp, 'new')
    renamed = sum(1 for ln in new['lines'] if ln.startswith('renamed image'))
    left = sum(1 for ln in new['lines'] if ln.startswith('image '))
    checks = [('runs without error', new['code'] == 0 and 'Exception' not in new['err']),
              ('every duplicate handled: %d renamed (other semantic) + %d left out = %d' % (renamed, left, N), renamed == N // 10 and left == N - N // 10),
              ('our material now names the renamed picture', '"colorMap" "img_00000_zm_test"' in new['gdt'])]
    print('new code: %.1f s for %d duplicate pictures' % (new['seconds'], N))
    if len(sys.argv) > 1:
        old = run(old_ps1(sys.argv[1]), tmp, 'old')
        print('old code: %.1f s' % old['seconds'])
        checks.append(('identical to the old code (already_defined lines and the rewritten GDT)', old['lines'] == new['lines'] and old['gdt'] == new['gdt']))
        checks.append(('faster than the old code', new['seconds'] < old['seconds']))
    for n, ok in checks:
        print('%s %s' % ('ok  ' if ok else 'FAIL', n))
    if not all(ok for _, ok in checks):
        print(new['out'], new['err'])
        sys.exit(1)
    print('all ok')
finally:
    shutil.rmtree(tmp, ignore_errors=True)
