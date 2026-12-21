r"""Test a package's installer against a stand-in for Black Ops III that has the REAL asset database tool, without touching the real install.

    python tools\installer_sandbox.py <sandbox folder> [package folder ...] [--fresh] [--all-gdts] [--bo3 <Black Ops III folder>]

The sandbox gets a dummy BlackOps3.exe and copies of what gdtdb.exe needs to run (found by trying, 2026-11-25):
    gdtdb\            everything but the database itself (gdt.db is made new in the sandbox)
    deffiles\         the asset definitions
    bin\              AssetScript64r.dll and the libraries it loads, sqlite64r.dll, converter_gdt_dirs_*.txt, export2bin.exe
Then each package's install.ps1 is run with -Bo3 <sandbox>, and at the end the tool rebuilds the whole sandbox database once more on its own:
no error line = every GDT that was installed is accepted by Black Ops 3's own tool, with nothing defined twice.
--all-gdts also copies every GDT the real install has (source_data, about 400 MB) and its whole bin folder, and rebuilds the database from them
first: the packages are then judged against everything the install already defines (stock assets, other sets), and the count of error lines
before and after is compared - the install's own GDTs can have duplicates of their own. Measured 2026-11-25: 509 GDTs, 155,926 assets, 274
duplicates of their own; a one-model package, a 26-model offline package and a 998-model live package added nothing to that.
--fresh empties what earlier runs installed. The Black Ops III folder comes from --bo3, CW_BO3 or tools\local_paths.json ("bo3"); it is only read.
"""
import os
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import _local  # noqa: E402

BIN = ('export2bin.exe', 'AssetScript64r.dll', 'angelscript64r.dll', 'Qt5Core64r.dll', 'zlib64r.dll', 'icuin64r53.dll', 'icuuc64r53.dll', 'pcre64r.dll',
       'icudt64r53.dll', 'sqlite64r.dll')
INSTALLED = ('source_data', 'model_export', 'texture_assets', 'map_source', 'share')


def main():
    a = sys.argv[1:]
    flags = {'--fresh', '--all-gdts'}
    bo3 = _local.folder('bo3', a[a.index('--bo3') + 1] if '--bo3' in a else None)
    rest = [x for i, x in enumerate(a) if x not in flags and x != '--bo3' and (i == 0 or a[i - 1] != '--bo3')]
    if not rest:
        sys.exit(__doc__)
    sb, packages = Path(rest[0]).resolve(), [Path(x).resolve() for x in rest[1:]]
    (sb / 'bin').mkdir(parents=True, exist_ok=True)
    (sb / 'gdtdb').mkdir(exist_ok=True)
    if not (sb / 'BlackOps3.exe').is_file():
        (sb / 'BlackOps3.exe').write_text('dummy for an installer test, not the game')
    for f in (bo3 / 'gdtdb').iterdir():
        if f.is_file() and f.name.lower() != 'gdt.db' and not (sb / 'gdtdb' / f.name).is_file():
            shutil.copy2(f, sb / 'gdtdb' / f.name)
    if not (sb / 'deffiles').is_dir():
        shutil.copytree(bo3 / 'deffiles', sb / 'deffiles')
    for n in list(BIN) + [f.name for f in (bo3 / 'bin').glob('converter_gdt_dirs_*.txt')]:
        if (bo3 / 'bin' / n).is_file() and not (sb / 'bin' / n).is_file():
            shutil.copy2(bo3 / 'bin' / n, sb / 'bin' / n)
    if '--fresh' in a:
        for d in INSTALLED:
            shutil.rmtree(sb / d, ignore_errors=True)
        if (sb / 'gdtdb' / 'gdt.db').is_file():
            (sb / 'gdtdb' / 'gdt.db').unlink()
    env = dict(os.environ, TA_GAME_PATH=str(sb) + '\\', TA_TOOLS_PATH=str(sb) + '\\', TA_LOCAL_ASSET_CACHE=str(sb) + '\\share\\assetconvert\\')
    baseline = 0
    if '--all-gdts' in a:
        for d in ('bin', 'source_data', 'zone_source'):
            if (bo3 / d).is_dir():
                shutil.copytree(bo3 / d, sb / d, dirs_exist_ok=True)
        r = subprocess.run([str(sb / 'gdtdb' / 'gdtdb.exe'), '/rebuild'], cwd=str(sb), env=env, capture_output=True, text=True, errors='replace')
        base_lines = [l for l in (r.stdout + r.stderr).splitlines() if l.strip()]
        baseline = sum(1 for l in base_lines if l.startswith('ERROR'))
        print('== before any package: %s, %d error lines of the install\'s own' % (next((l for l in base_lines if 'processed' in l), 'no summary line'), baseline))
    for pk in packages:
        for stale in ('installed_files.txt', 'already_defined.txt'):
            if '--fresh' in a and (pk / stale).is_file():
                (pk / stale).unlink()
        # (2026-12-10) a LOCALAPPDATA of its own: the sandbox packages never go into the user's real installed_packages.txt (Python runtime kept)
        la = sb.parent / 'sandbox_localappdata'
        (la / 'cw_bo3_package').mkdir(parents=True, exist_ok=True)
        rt = Path(os.environ.get('LOCALAPPDATA', '')) / 'cw_bo3_package' / 'python_runtime.txt'
        if rt.is_file():
            shutil.copy2(rt, la / 'cw_bo3_package' / 'python_runtime.txt')
        r = subprocess.run(['powershell', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', str(pk / 'install.ps1'), '-Bo3', str(sb)], capture_output=True, text=True, errors='replace',
                           env=dict(os.environ, LOCALAPPDATA=str(la)))
        tail = [l for l in r.stdout.splitlines() if l.strip() and 'remembered for the next package' not in l][-4:]
        print('== %s (installer exit %d)\n   %s' % (pk.name, r.returncode, '\n   '.join(x[:200] for x in tail)))
    memory = Path(os.environ.get('LOCALAPPDATA', '')) / 'cw_bo3_package' / 'bo3_folder.txt'
    if memory.is_file() and memory.read_text(encoding='utf8', errors='replace').strip().lstrip('﻿').lower() == str(sb).lower():
        memory.unlink()          # the installer remembers a folder given by hand: not the sandbox, please
    r = subprocess.run([str(sb / 'gdtdb' / 'gdtdb.exe'), '/rebuild'], cwd=str(sb), env=env, capture_output=True, text=True, errors='replace')
    lines = [l for l in (r.stdout + r.stderr).splitlines() if l.strip()]
    errors = [l for l in lines if l.startswith('ERROR') or 'Exception' in l]
    mine = [g.name for pk in packages for g in (pk / 'bo3' / 'source_data').rglob('*.gdt')]
    ours = [l for l in errors if any(g in l for g in mine)]
    print('== the real tool, full rebuild of the sandbox database: %s; %d error lines (%d before any package), %d of them name a GDT of these packages' % (
        next((l for l in lines if 'processed' in l), 'no summary line'), len(errors), baseline, len(ours)))
    for l in (ours or (errors if not baseline else []))[:8]:
        print('   ' + l[:220])
    return 1 if ours or len(errors) > baseline else 0


if __name__ == '__main__':
    sys.exit(main())
