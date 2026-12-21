r"""A clean copy of an exported map package to SEND to someone (2026-12-09).

The user: "the package greyhound produces for exported maps should also function as a standalone hand off. so it has everything it needs in
the package so I can send it to anyone it does the usual install process."

An exported package is complete on its own (selfcontained.py checks it). But once it has been INSTALLED on this PC it also holds this PC's
install records (installer\installed_files.txt, installed_into.txt, already_defined.txt, material_swaps.json ...: what the installer did HERE,
with this PC's Black Ops III paths), the backups it made, a map it moved out on uninstall (removed_...), and work folders (_cwwork). Sent
along, a receiver's uninstall could act on swaps that never happened on their PC. This copies the package WITHOUT all that, so the receiver's
install.bat starts fresh, then checks the copy as a standalone hand-off.

    python cw_bo3.py handoff PACKAGE_FOLDER [--out FOLDER] [--zip]
--out: where the copy goes (default: beside the package, <package>_handoff). --zip: also a .zip of the copy beside it.
Nothing in the package itself is changed. Standard library only.
"""
import shutil
import sys
import time
import zipfile
from pathlib import Path

from .rename import INSTALL_RECORDS, INSTALL_RECORD_DIRS

SKIP_DIR_PREFIX = ('backup_', 'backups_', 'removed_', 'uninstalled_', 'undone')
SKIP_DIRS = {'_cwwork', '_grade_work', '__pycache__'}
SKIP_FILES = {'python_runtime.txt'}          # this PC's Python, a hint only (the scripts fall back to python / py)


def skipped(rel):
    """why a path of the package stays out of the hand-off copy, or None"""
    parts = rel.parts
    for p in parts[:-1]:
        low = p.lower()
        if low in SKIP_DIRS or low.startswith(SKIP_DIR_PREFIX):
            return 'work / backup folder of this PC'
    if parts and parts[0] == 'installer' and len(parts) > 2 and parts[1] in INSTALL_RECORD_DIRS:
        return 'install record of this PC'
    name = parts[-1]
    if parts[0] == 'installer' and (name in INSTALL_RECORDS or name.startswith('already_defined.txt.')):
        return 'install record of this PC'
    if name in SKIP_FILES or '.before_' in name or name.endswith('.removed'):
        return 'hint / backup of this PC'
    return None


def run(o, say=print):
    src = Path(o.package).resolve()
    if not (src / 'bo3').is_dir() or not ((src / 'install.bat').is_file() or (src / 'installer' / 'install.ps1').is_file()):
        say('not a map package (no bo3 folder / install.bat inside): %s' % src)
        return 2
    out = Path(o.out).resolve() if getattr(o, 'out', None) else src.parent / (src.name + '_handoff')
    if out.exists():
        say('%s exists already: give another --out (nothing was changed)' % out)
        return 2
    t0 = time.time()
    copied, left, size = 0, {}, 0
    for f in sorted(src.rglob('*')):
        if not f.is_file():
            continue
        rel = f.relative_to(src)
        why = skipped(rel)
        if why:
            left[why] = left.get(why, 0) + 1
            continue
        d = out / rel
        d.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(f, d)
        copied += 1
        size += f.stat().st_size
    say('hand-off copy: %s  (%d files, %.0f MB, %.0f s)' % (out, copied, size / 2 ** 20, time.time() - t0))
    for why, n in sorted(left.items()):
        say('   left out: %d files (%s)' % (n, why))
    from . import selfcontained
    code, _ = selfcontained.check(out, None, say=say)
    if getattr(o, 'zip', False):
        z = out.with_suffix('.zip')
        with zipfile.ZipFile(z, 'w', zipfile.ZIP_DEFLATED, allowZip64=True) as zf:
            for f in sorted(out.rglob('*')):
                if f.is_file():
                    zf.write(f, Path(out.name) / f.relative_to(out))
        say('zip: %s (%.0f MB)' % (z, z.stat().st_size / 2 ** 20))
    say('Send this folder%s. The receiver double-clicks install.bat (READ ME.txt explains every step).' % (' or the zip' if getattr(o, 'zip', False) else ''))
    return code


if __name__ == '__main__':
    sys.exit(2)
