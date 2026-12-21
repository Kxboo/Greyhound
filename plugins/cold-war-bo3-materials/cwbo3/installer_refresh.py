r"""REPAIR an installed map without exporting it again (2026-12-10, the user: "add repair package option"; Hybs's zm_nuked: its materials
went missing because of OTHER GDTs in his Black Ops III folder, not because of the package).

    python cw_bo3.py refresh-installer <package folder>

Brings the installer INSIDE an existing package up to this Greyhound: install.ps1, install.bat, uninstall.bat, fix_materials.bat,
material_conflicts.py, bo3_limits.py, Radiant's debug-shader fix and (map packages, 2026-12-14) inject_world.bat + installer\inject_world\. Nothing else in the package changes (models, pictures, GDTs, prefabs).
map.json gets the Cold War map id and the export time when it has none (packages made before 2026-12-10), from the export's job.json or the
map_<8 hex> folder, so install.bat can tell an update of the same map from another map under the same name.
Every file it replaces is kept in installer\before_repair_<time>\ first; installer\repair_log.json says what was done.
Then run the package's install.bat (the Repair button on the export card does both in one window): it UPDATES the installed map, gives it its
own copies of what other GDTs define differently, checks every picture and prints one summary.
"""
import json
import re
import shutil
import sys
import time
from pathlib import Path

from . import package

HERE = Path(__file__).resolve().parent
PLUGIN = HERE.parent


def _kit(pkg):
    """where the installer keeps its own files: installer\\ (sorted packages) or the package root (older ones)"""
    return pkg / 'installer' if (pkg / 'installer' / 'install.ps1').is_file() or (pkg / 'installer' / 'map.json').is_file() else pkg


def identity(pkg):
    """(Cold War map id, export id) of a package from its export folder: job.json beside it, else the map_<8 hex> folder name"""
    mid, exp = '', ''
    job = pkg.parent / 'job.json'
    if job.is_file():
        try:
            j = json.loads(job.read_text(encoding='utf-8-sig'))
            mid, exp = str(j.get('map_id') or ''), str(j.get('started') or '')
        except ValueError:
            pass
    if not mid:
        m = re.search(r'(?i)[\\/]map_([0-9a-f]{8})(?:[\\/]|$)', str(pkg))
        mid = m.group(1) if m else ''
    if not exp:
        m = re.search(r'(\d{8}_\d{6})_bo3_map', str(pkg))
        exp = m.group(1) if m else ''
    mid = mid[3:] if mid.lower().startswith('cw_') else mid
    return mid, exp


def refresh(pkg, say=print):
    """-> dict of what was done. Raises SystemExit with a reason when the folder is not a map package."""
    pkg = Path(pkg).resolve()
    if not (pkg / 'install.bat').is_file():
        raise SystemExit('%s is not a Black Ops 3 package (it has no install.bat)' % pkg)
    kit = _kit(pkg)
    stamp = time.strftime('%Y%m%d_%H%M%S')
    keep = kit / ('before_repair_' + stamp) if kit.name == 'installer' else pkg / 'installer' / ('before_repair_' + stamp)
    done = dict(package=str(pkg), when=stamp, replaced=[], added=[], unchanged=[], map_json=None)
    want = [  # (file, bytes) - the same texts a new export writes
        (pkg / 'install.bat', package.INSTALL_BAT.encode('ascii')),
        (pkg / 'uninstall.bat', package.UNINSTALL_BAT.encode('ascii')),
        (pkg / 'fix_materials.bat', package.FIX_MATERIALS_BAT.encode('ascii')),
        (kit / 'install.ps1', package.INSTALL_PS1.replace('\r\n', '\n').replace('\n', '\r\n').encode('utf8')),
        (kit / 'material_conflicts.py', (HERE / 'material_conflicts.py').read_bytes()),
        (kit / 'bo3_limits.py', (HERE / 'bo3_limits.py').read_bytes()),
    ] + [(kit / rel, data) for rel, data in package.lz4_vendor_files()]          # (2026-12-19) the decoder material_conflicts.py uses
    # (2026-12-14) a map package (it has map.json) also gets inject_world.bat and its scripts: users with an export made before this Greyhound
    # get the world inject without exporting again
    if (kit / 'map.json').is_file() or (pkg / 'map.json').is_file():
        want += [(pkg / rel, data) for rel, data in package.world_inject_files()]
        package.remember_python()          # inject_world.bat then finds Greyhound's Python by itself
    fixes = PLUGIN / 'bo3_fixes' / 'share'
    if fixes.is_dir():
        for f in sorted(fixes.rglob('*')):
            if f.is_file():
                want.append((pkg / 'bo3_fixes' / 'share' / f.relative_to(fixes), f.read_bytes()))
    for dst, data in want:
        rel = dst.relative_to(pkg).as_posix()
        if dst.is_file():
            if dst.read_bytes() == data:
                done['unchanged'].append(rel)
                continue
            (keep / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(dst, keep / rel)
            done['replaced'].append(rel)
        else:
            done['added'].append(rel)
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(data)
    # (2026-12-20) a package made before surface_types.py: Cold War's surface type on its materials (without one the linker stops)
    from . import surface_types
    gdts = {g: g.read_bytes() for g in sorted((pkg / 'bo3' / 'source_data').rglob('*.gdt'))} if (pkg / 'bo3' / 'source_data').is_dir() else {}
    done['surface_types'] = surface_types.complete(pkg, say)['given']
    for g, old in gdts.items():
        if g.read_bytes() != old:
            rel = g.relative_to(pkg).as_posix()
            (keep / rel).parent.mkdir(parents=True, exist_ok=True)
            (keep / rel).write_bytes(old)
            done['replaced'].append(rel)
    # the map's identity, for the update / another-map check of install.bat
    mj = next((f for f in (kit / 'map.json', pkg / 'map.json') if f.is_file()), None)
    if mj is not None:
        try:
            d = json.loads(mj.read_text(encoding='utf-8-sig'))
        except ValueError as e:
            say('!! map.json could not be read (%s): install.bat tells the map by its folder names instead' % e)
            d = None
        if isinstance(d, dict):
            mid, exp = identity(pkg)
            changed = []
            if not d.get('cw_map_id') and mid:
                d['cw_map_id'] = mid; changed.append('cw_map_id %s' % mid)
            if not d.get('exported') and exp:
                d['exported'] = exp; changed.append('exported %s' % exp)
            if changed:
                rel = mj.relative_to(pkg).as_posix()
                (keep / rel).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(mj, keep / rel)
                mj.write_text(json.dumps(d, indent=1), encoding='utf8')
                done['map_json'] = changed
            elif not mid and not d.get('cw_map_id'):
                say('!! which Cold War map this package is could not be told (no job.json, no map_<id> folder): install.bat treats an installed map of '
                    'the same name as an earlier export of it and UPDATES it')
    (kit if kit.name == 'installer' else pkg / 'installer').mkdir(parents=True, exist_ok=True)
    log = (kit if kit.name == 'installer' else pkg / 'installer') / 'repair_log.json'
    hist = []
    if log.is_file():
        try:
            hist = json.loads(log.read_text(encoding='utf8'))
        except ValueError:
            hist = []
    hist = (hist if isinstance(hist, list) else [hist]) + [done]
    log.write_text(json.dumps(hist, indent=1), encoding='utf8')
    say('REPAIR: the installer of %s is brought up to this Greyhound: %d files replaced, %d added, %d already the same%s'
        % (pkg.name, len(done['replaced']), len(done['added']), len(done['unchanged']),
           ('; map.json: ' + ', '.join(done['map_json'])) if done['map_json'] else ''))
    if done['replaced'] or done['map_json']:
        say('   the files it replaced are kept in %s' % keep)
    say('   nothing else in the package changed (models, pictures, prefabs). Next: install.bat updates the installed map.')
    return done


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description='bring the installer inside a map package up to this Greyhound (then run its install.bat)')
    ap.add_argument('package')
    a = ap.parse_args(argv)
    try:
        refresh(a.package)
    except SystemExit as e:
        print('!! NOT REPAIRED: %s' % e)
        return 2
    return 0


if __name__ == '__main__':
    sys.exit(main())
