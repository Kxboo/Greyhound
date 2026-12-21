"""Package Greyhound with the Cold War -> Black Ops 3 plug-ins as a clean folder + zip for testers (2026-12-06).

    python package_test_release.py --out FOLDER [--release RELEASE_FOLDER] [--label NAME] [--marker TEXT ...] [--without PLUGIN_ID ...] [--no-zip]

Only what a tester needs is copied, by an allow-list: Greyhound.exe, dxcompiler.dll, LICENSE / NOTICE.md, ui\\ (must equal the source
copy), tools\\ (the bundled Python and the converters), the name tables package_index\\*.wni, and (2026-12-21) every plug-in in the
Release plugins folder with a valid plugin.json, except one whose plugin.json says "bundled": false (shared on its own) and any --without
ID; a shipped plug-in whose required "needs" are not shipped STOPS the packaging. The plug-ins go without the author's own state:
settings.json, tools\\local_paths.json, plugin_data, caches, exports, backups (*.before_*, _backup_*), logs and bytecode. greyhound.json (your settings), crash dumps, debug symbols, research
folders and the Oodle DLLs (see NOTICE.md) are never copied.

Then, before anything is zipped, every shipped text file is searched for what would tie it to this PC: your Windows account name,
the folder the repository sits in, the repository's own path, and any --marker you add. A hit STOPS the packaging (file and line are
listed). Other absolute paths (e.g. Steam's default install folder in a test) are listed as warnings only. The bundled Python is
checked for every package the plug-ins import, and the runtime's own verify_runtime.py must pass.
Nothing here names a folder of the author's PC: the Release folder is found beside this script, the output folder is yours to give.
"""
import argparse
import datetime
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parent
PLUGIN_SKIP_DIRS = {'__pycache__', 'cache', 'exports', 'target', 'plugin_data', '.git', '_vehicle_poses_raw'}
PLUGIN_SKIP_FILES = {'settings.json', 'local_paths.json', 'cw_material_db.json.gz', 'export-status.json'}
TEXT = {'.py', '.json', '.md', '.txt', '.js', '.html', '.css', '.bat', '.ps1', '.cmd', '.hlsl', '.h', '.techsetdef', '.gdt', '.map', '.csv',
        '.cfg', '.ini', '.toml', '.yaml', '.yml', '.in', '.hlsli', '.gdf'}
ABS = re.compile(r'(?<![A-Za-z0-9_])[A-Za-z]:[\\/]{1,2}[^"\'<>|*?\r\n]{2,120}')


def sha(p):
    h = hashlib.sha256()
    with open(p, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def release_plugins(plugins_dir, without, say):
    """(2026-12-21) the plug-in folders that go into the zip: every folder with a valid plugin.json (schema greyhound-plugin-v1), except
    "bundled": false and --without ids. Said loudly, both lists; a required need of a shipped plug-in that is not shipped stops it."""
    found = {}
    for pj in sorted(Path(plugins_dir).glob('*/plugin.json')):
        try:
            m = json.loads(pj.read_text(encoding='utf-8'))
        except (OSError, ValueError) as e:
            say('!! %s: plugin.json cannot be read (%s): NOT shipped' % (pj.parent.name, e))
            continue
        if m.get('schema') != 'greyhound-plugin-v1':
            say('!! %s: not a Greyhound plug-in manifest: NOT shipped' % pj.parent.name)
            continue
        found[m.get('id') or pj.parent.name] = (pj.parent, m)
    unknown = sorted(set(without) - set(found))
    if unknown:
        raise SystemExit('STOPPED: --without %s: no such plug-in (found: %s)' % (', '.join(unknown), ', '.join(found)))
    ship = {i: v for i, v in found.items() if i not in without and v[1].get('bundled', True) is not False}
    left = sorted(set(found) - set(ship))
    for i, (_, m) in ship.items():
        for need in m.get('needs') or []:
            if isinstance(need, dict) and need.get('required', True) and need.get('id') not in ship:
                raise SystemExit('STOPPED: %s needs %s%s, which is not shipped (%s)' % (
                    i, need.get('id'), ' for ' + need['for'] if need.get('for') else '', 'left out' if need.get('id') in found else 'not in the Release folder'))
    say('plug-ins shipped: %s' % ', '.join('%s %s' % (i, m.get('version', '?')) for i, (_, m) in ship.items()))
    say('plug-ins NOT shipped: %s' % (', '.join('%s (%s)' % (i, '--without' if i in without else '"bundled": false') for i in left) or 'none'))
    return {i: d for i, (d, _) in ship.items()}


def skip_plugin(rel_parts, name):
    if any(p in PLUGIN_SKIP_DIRS or p.startswith('_backup_') for p in rel_parts[:-1]):
        return True
    return (name in PLUGIN_SKIP_FILES or name.startswith('settings.json') or '.before_' in name or name.endswith(('.log', '.pyc', '.pyo'))
            or name.startswith('_backup_'))


def copy_tree(src, dst, skip):
    n = 0
    for p in sorted(src.rglob('*')):
        rel = p.relative_to(src)
        if p.is_dir() or skip(rel.parts, p.name):
            continue
        to = dst / rel
        to.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(p, to)
        n += 1
    return n


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--out', required=True, help='where the folder and the zip are written (a new sub-folder per label)')
    ap.add_argument('--release', default=str(REPO / 'src' / 'WraithXCOD' / 'x64' / 'Release'), help='the built Greyhound folder (default: beside this script)')
    ap.add_argument('--label', default='Greyhound-cw-bo3-test-' + datetime.date.today().strftime('%Y%m%d'))
    ap.add_argument('--marker', action='append', default=[], help='more text that must not appear in a shipped file (repeatable)')
    ap.add_argument('--no-zip', action='store_true', help='stage and check only')
    ap.add_argument('--without', action='append', default=[], metavar='PLUGIN_ID', help='(2026-12-21) leave this plug-in out of the zip (repeatable)')
    ap.add_argument('--overlay', action='append', default=[], metavar='STAGED_PATH=FILE',
                    help='(2026-12-10) put FILE in the staged copy at STAGED_PATH (e.g. plugins/cold-war-mapkit/offline_toolkit.zip=...) before the checks '
                         'and the checksums, without touching the Greyhound folder (one an export is still using); repeatable')
    a = ap.parse_args()
    rel, out = Path(a.release), Path(a.out)
    stage = out / a.label / 'Greyhound'
    archive = out / (a.label + '.zip')
    if stage.exists() or archive.exists():
        raise SystemExit('STOPPED: %s or %s exists; give another --label' % (stage, archive))
    stage.mkdir(parents=True)
    say = lambda *x: print(*x, flush=True)

    # ---- the allow-list
    for n in ('Greyhound.exe', 'dxcompiler.dll'):
        shutil.copy2(rel / n, stage / n)
    for n in ('LICENSE', 'NOTICE.md'):
        shutil.copy2(REPO / n, stage / n)
    ui_src = REPO / 'src' / 'WraithXCOD' / 'WraithXCOD' / 'ui'
    (stage / 'ui').mkdir()
    for p in sorted((rel / 'ui').iterdir()):
        if p.is_file() and p.suffix in ('.html', '.js', '.css') and '.before_' not in p.name:
            s = ui_src / p.name
            if not s.is_file() or s.read_bytes() != p.read_bytes():
                raise SystemExit('STOPPED: ui\\%s beside Greyhound.exe differs from the source copy (%s): copy the source over first' % (p.name, s))
            shutil.copy2(p, stage / 'ui' / p.name)
    n_tools = copy_tree(rel / 'tools', stage / 'tools', lambda parts, name: '__pycache__' in parts or name.endswith(('.pyc', '.pyo', '.log')))
    (stage / 'package_index').mkdir()
    wni = [p for p in (rel / 'package_index').glob('*.wni')]
    for p in wni:
        shutil.copy2(p, stage / 'package_index' / p.name)
    n_plug = {}
    for pl, folder in release_plugins(rel / 'plugins', a.without, say).items():
        n_plug[pl] = copy_tree(folder, stage / 'plugins' / folder.name, skip_plugin)
    say('staged: tools %d files, package_index %d name tables, plug-ins %s' % (n_tools, len(wni), n_plug))
    for ov in a.overlay:
        dst, _, src = ov.partition('=')
        d, s = stage / dst, Path(src)
        if not s.is_file() or not d.is_file():
            raise SystemExit('STOPPED: --overlay %s: %s' % (ov, 'no such file to put in' if not s.is_file() else 'nothing staged at that path to replace'))
        shutil.copy2(s, d)
        say('overlay: %s <- %s' % (dst, s))

    # ---- nothing of this PC
    # the account name and --marker count anywhere; the folder the repository sits in only inside an absolute path (its name may also be the
    # project's own word, e.g. 'superterrain' in command and schema names)
    markers = {m for m in [Path.home().name, os.environ.get('USERNAME', ''), *a.marker] if m and len(m) >= 4}
    top = REPO.parents[1].name if len(REPO.parents) > 1 else ''
    in_path = re.compile(r'(?<![A-Za-z0-9_])[A-Za-z]:[\\/]{1,2}%s(?![A-Za-z0-9_])' % re.escape(top), re.I) if top else None
    roots = {str(REPO), str(REPO).replace('\\', '/'), str(REPO).replace('\\', '\\\\')}
    hard, warn = [], []
    for p in sorted(stage.rglob('*')):
        if not p.is_file() or p.suffix.lower() not in TEXT:
            continue
        try:
            text = p.read_bytes().decode('utf-8', errors='replace')
        except OSError:
            continue
        for i, line in enumerate(text.splitlines(), 1):
            low = line.lower()
            hit = (next((m for m in markers if m.lower() in low), None) or next((r for r in roots if r.lower() in low), None)
                   or (in_path.search(line).group(0) if in_path and in_path.search(line) else None))
            if hit:
                hard.append('%s:%d  [%s]  %s' % (p.relative_to(stage), i, hit, line.strip()[:160]))
            elif ABS.search(line):
                warn.append('%s:%d  %s' % (p.relative_to(stage), i, ABS.search(line).group(0)[:100]))
    for w in warn[:40]:
        say('   warning, absolute path: ' + w)
    if len(warn) > 40:
        say('   ... %d more absolute-path warnings' % (len(warn) - 40))
    if hard:
        for h in hard[:80]:
            say('!! TIED TO THIS PC: ' + h)
        raise SystemExit('STOPPED: %d lines in shipped files name this PC (markers %s). Fix them at the source, sync, package again.' % (len(hard), sorted(markers)))
    say('no shipped text file names this PC (markers checked: %s; %d other absolute paths listed above as warnings)' % (sorted(markers), len(warn)))

    # ---- the bundled Python has what the plug-ins import
    py = stage / 'tools' / 'runtime' / 'python.exe'
    checker = r'''
import ast, sys, importlib.util, zipfile
from pathlib import Path
stage = Path(sys.argv[1]); std = set(sys.stdlib_module_names); local, mods = set(), {}
provided = {p.stem for p in stage.rglob('*.py')} | {p.parent.name for p in stage.rglob('__init__.py')}          # modules and packages that ship (plug-in folders, vendor\)
for z in stage.rglob('*.zip'):
    try: provided |= {Path(n).stem for n in zipfile.ZipFile(z).namelist() if n.endswith('.py')}
    except Exception: pass
for root in (stage / 'plugins').iterdir():
    for f in root.rglob('*.py'):
        try: t = ast.parse(f.read_text(encoding='utf-8', errors='replace'))
        except SyntaxError: continue
        for n in ast.walk(t):
            names = [x.name for x in n.names] if isinstance(n, ast.Import) else ([n.module] if isinstance(n, ast.ImportFrom) and n.module and n.level == 0 else [])
            for m in names: mods.setdefault(m.split('.')[0], set()).add(str(f.relative_to(stage)))
bad = []
for m in sorted(mods):
    if m in std or m == '__future__' or importlib.util.find_spec(m) is not None: continue
    where = sorted(mods[m]); how = 'its own .py ships in the package (put on sys.path at run time)' if m in provided else None
    dev = all(('\\tools\\' in w or '\\tests\\' in w) for w in where)
    print(('ok   ' if how else 'dev  ' if dev else 'MISSING ') + m + '  <- ' + ', '.join(where[:3]) + ('  (' + how + ')' if how else '  (author tools / tests only)' if dev else ''))
    if not how and not dev: bad.append(m)
sys.exit(1 if bad else 0)
'''
    with tempfile.TemporaryDirectory() as td:
        cf = Path(td) / 'check_imports.py'
        cf.write_text(checker, encoding='utf-8')
        r = subprocess.run([str(py), '-I', str(cf), str(stage)], capture_output=True, text=True)
    say(r.stdout.rstrip())
    if r.returncode:
        raise SystemExit('STOPPED: the bundled Python lacks a package a plug-in imports at run time (MISSING above): add it with tools/shared/runtime/package_runtime.py')
    vr = stage / 'tools' / 'shared' / 'runtime' / 'verify_runtime.py'
    if vr.is_file():
        rep_path = out / (a.label + '-runtime-check.json')
        r = subprocess.run([str(py), '-B', str(vr), '--output', str(rep_path)], capture_output=True, text=True)
        rep = json.loads(rep_path.read_text(encoding='utf-8')) if rep_path.is_file() else {}
        if r.returncode or rep.get('status') != 'passed':
            raise SystemExit('STOPPED: the bundled runtime check failed:\n' + r.stdout[-2000:] + r.stderr[-2000:])
        say('bundled runtime check passed (%d checks)' % len(rep.get('checks') or []))

    (stage / 'README-START-HERE.txt').write_text('\r\n'.join([
        'GREYHOUND with the Cold War -> Black Ops 3 map export (test build %s)' % datetime.date.today().isoformat(), '',
        'Extract the whole Greyhound folder somewhere you can write to (not inside Program Files), then run Greyhound.exe.',
        'Keep ui, tools, plugins and package_index beside Greyhound.exe. Do not run it from inside the zip.',
        'Needs: Microsoft Edge WebView2 Runtime; Black Ops III with its Mod Tools; Cold War installed (and running with the map loaded',
        'for a live export). Python, NumPy, SciPy, Pillow and the other helpers are bundled in tools\\runtime: nothing to install.', '',
        'QUICK START (a Cold War map into Black Ops 3)',
        '  1. Start Cold War and load the map (a custom match is enough). Stay in it until the export has finished.',
        '  2. Run Greyhound.exe > Map export page > the card "Export map to Black Ops 3". Open "Step by step" on it: it explains every step.',
        '     Not needed first: the first Export of a map sets up its game files itself (a few minutes, about 1 GB, once per map).',
        '     "Prepare this map" (card "Prepare Cold War maps for offline use") only does that ahead of time and makes the 3D viewer\'s copies.',
        '  3. Press Export. A window shows each step in colour; a full map takes about 20 - 60 minutes. It ends with COMPLETE or INCOMPLETE.',
        '  4. In the export folder (it ends in _bo3_map): double-click install.bat in the package and pick your Black Ops III folder',
        '     (the one with BlackOps3.exe, bin and radiant in it).',
        '  5. Black Ops III Mod Tools Launcher: pick the map, tick Compile, Light and Link (and Run), press Build.', '',
        'PARTS, EXTRAS AND ADVANCED OPTIONS (on the card)',
        '  Parts: Models, World pieces, Splines, Terrain - all exported; untick one to leave it out.',
        '  Extras chips are EXPERIMENTAL and off unless you turn them on: Lights, Effects, Probes, Sun and sky (part of "all"), and',
        '  Animated props, Colour grade, Entities + sounds, Clutter (only by their own chip). Clutter (oil cans, hub caps, grass) is off by',
        '  default because it takes a lot of Black Ops 3\'s model space.',
        '  "Advanced options" (closed by default): which entity types to write, the terrain lift (OFF by default), and every other export',
        '  switch with a description. Most people never need them; whatever you change is written at the top of the export log.', '',
        'REMOVING A MAP: uninstall.bat in its package (or Uninstall under "Your exports" on the card). It lists first and asks; the map and',
        '  any replaced file are MOVED to a folder inside the package, nothing is deleted. If another installed map still uses something',
        '  only this one has, it stops and says which map and why.',
        'SENDING A MAP TO SOMEONE: the package is complete on its own (the export log ends with "STANDALONE: yes"). Not installed yet:',
        '  send the package folder. Already installed on your PC: make a clean copy first with the plug-in command  handoff',
        '  (tools\\runtime\\python.exe plugins\\cold-war-bo3-materials\\cw_bo3.py handoff "<package folder>" --zip).',
        'SOMETHING WENT WRONG: send the author <map>_export_log.txt from the export folder (the red banner at the end names it), plus a',
        '  screenshot. Without the name tables in package_index the export stops at once and says so: extract the WHOLE folder again.', '',
        'Your settings, exports and caches are your own: this package starts with none of the author\'s.',
        'Oodle DLLs are not included (see NOTICE.md); Greyhound finds them in your own game install.',
        'RELEASE-MANIFEST.json lists every file with its SHA-256.', '']), encoding='utf-8', newline='')          # (12-09) newline='': the
    # lines are joined with CRLF already; text mode turned each into CR CR LF (a blank line after every line in Notepad)
    files = sorted(p for p in stage.rglob('*') if p.is_file())
    manifest = dict(package=a.label, made=datetime.datetime.now().isoformat(timespec='seconds'), files={p.relative_to(stage).as_posix(): sha(p) for p in files})
    (stage / 'RELEASE-MANIFEST.json').write_text(json.dumps(manifest, indent=1) + '\n', encoding='utf-8')
    size = sum(p.stat().st_size for p in stage.rglob('*') if p.is_file())
    say('staged %d files, %.0f MB: %s' % (len(files) + 1, size / 2 ** 20, stage))
    if a.no_zip:
        return
    with zipfile.ZipFile(archive, 'x', compression=zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for p in sorted(stage.rglob('*')):
            if p.is_file():
                z.write(p, 'Greyhound/' + p.relative_to(stage).as_posix())
    with zipfile.ZipFile(archive) as z:
        badz = z.testzip()
        if badz:
            raise SystemExit('STOPPED: corrupt entry in the zip: ' + badz)
        for name, want in manifest['files'].items():
            h = hashlib.sha256()
            with z.open('Greyhound/' + name) as s:
                for chunk in iter(lambda: s.read(1 << 20), b''):
                    h.update(chunk)
            if h.hexdigest() != want:
                raise SystemExit('STOPPED: zip entry differs from the staged file: ' + name)
    digest = sha(archive)
    (out / (archive.name + '.sha256')).write_text(digest + '  ' + archive.name + '\n', encoding='ascii')
    say(json.dumps(dict(zip=str(archive), mb=round(archive.stat().st_size / 2 ** 20, 1), files=len(files) + 1, sha256=digest), indent=1))


if __name__ == '__main__':
    main()
