"""Take installed packages out of a Black Ops III folder again, losing nothing.

    cw_bo3.py uninstall PACKAGE_FOLDER [PACKAGE_FOLDER ...] [--bo3 FOLDER] [--backup FOLDER] [--keep-maps] [--keep-cache] [--no-database] [--apply]

Without --apply it only says what it would do. The package folders themselves are not touched: they stay as the copy to install from again.

For every file of a package's bo3 tree that is in the game folder:
    identical to the package's file      -> deleted from the game folder (the package keeps the copy)
    different (the installer's trimmed GDT, a file you changed)   -> MOVED to the backup folder, never deleted
The maps the package created (map.json): the map file with its side files (.bak, .before_cold_war), its usermaps folder, what Black Ops III's
tools made for it (the compiled map in share\\raw\\maps, players\\mods\\<map>, Radiant's autosaves of it) are MOVED to the backup folder, because
a map may hold work of your own. --keep-maps leaves them where they are.
The converted copies Black Ops III's tools made of these files (share\\assetconvert\\ToolsGfx: pictures, model meshes) are deleted, matched
exactly by the package's own file names; the tools make them again when needed. --keep-cache leaves them.
Then the asset database is updated. Refuses to change anything while Radiant, the Launcher or the game is open.

Which Black Ops III folder: --bo3, or the one the package installer remembered on this PC, or "bo3" in tools/local_paths.json. It is never guessed.
The backup folder: --backup, or uninstalled_<date>_<time> beside the first package.
"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
BUSY = ('blackops3.exe', 'radiant_modtools.exe', 'linker_modtools.exe', 'cod2map64.exe', 'cod2rad64.exe', 'assetpropertyeditor_modtools.exe', 'gdtdb.exe', 'modtools_launcher.exe')


def game_folder(given=None):
    """the Black Ops III folder to work on and how it was found, or (None, why)"""
    cands = [(given, '--bo3')] if given else []
    memory = Path(os.environ.get('LOCALAPPDATA', '')) / 'cw_bo3_package' / 'bo3_folder.txt'
    if not given and memory.is_file():
        cands.append((memory.read_text(encoding='utf-8-sig', errors='replace').strip(), 'the folder the package installer used last'))
    if not given:          # (2026-12-21) the folder the Map Kit's offline setup was given (siblings.offline_paths)
        from .siblings import offline_paths
        cands.append((offline_paths().get('bo3'), 'the Black Ops III folder of the offline setup'))
    for p, how in cands:
        if p and (Path(p) / 'BlackOps3.exe').is_file():
            return Path(p), how
    return None, 'no Black Ops III folder is known: give it with --bo3 (the folder that contains BlackOps3.exe)'


def running():
    try:
        t = subprocess.run(['tasklist', '/FO', 'CSV', '/NH'], capture_output=True, text=True).stdout.lower()
    except OSError:
        return []
    return [e for e in BUSY if '"' + e + '"' in t]


def md5(p):
    h = hashlib.md5()
    with open(p, 'rb') as f:
        for b in iter(lambda: f.read(1 << 20), b''):
            h.update(b)
    return h.digest()


def same(a, b):
    """the same file: same size and same time stamp (a copy keeps it), or the same contents"""
    sa, sb = a.stat(), b.stat()
    return sa.st_size == sb.st_size and (int(sa.st_mtime) == int(sb.st_mtime) or md5(a) == md5(b))


# ---- definitions other installed packages depend on (2026-11-29).
# The package installer leaves an asset out of a package's installed GDT when another installed GDT already defines it (BO3 has one name space per
# asset type) and lists it in that package's installer\already_defined.txt. Removing the package that HAS the definition then left the other one with
# nothing: the wz_zoo gallery went on 11-25 and zm_gluboko lost 546 materials, 611 pictures and 99 models (railings invisible, stairs white),
# zm_game_show 1,889 entries - silently. Now, for every other package installed into the same folder, the entries it left out that this uninstall
# takes away are put back into ITS installed GDT, copied from its own package (paths into its own folders), and its already_defined.txt is updated.
# A left-out entry no package can give back stops --apply (never silently left undefined) unless --allow-undefined.
REGISTRY = Path(os.environ.get('LOCALAPPDATA', '')) / 'cw_bo3_package' / 'installed_packages.txt'          # written by the package installer
_ENTRY = re.compile(r'\t"([^"]+)" \( "(\w+)\.gdf" \)\s*\{.*?\n\t\}\r?\n', re.S)


def gdt_entries(path):
    """{(kind, name) lower: (text of the whole entry)} of one GDT file"""
    try:
        t = Path(path).read_text(encoding='utf-8-sig', errors='replace')
    except OSError:
        return {}
    return {(m.group(2).lower(), m.group(1).lower()): m.group(0) for m in _ENTRY.finditer(t)}


def left_out(pkg):
    """(kind, name) lower of the entries the installer left out of this package's installed GDT"""
    for f in (pkg / 'installer' / 'already_defined.txt', pkg / 'already_defined.txt'):
        if f.is_file():
            out = set()
            for line in f.read_text(encoding='utf-8-sig', errors='replace').splitlines():
                p = line.strip().split()
                if len(p) == 2:          # "renamed image a -> b (...)" lines are kept under another name, nothing to put back
                    out.add((p[0].lower(), p[1].lower()))
            return out, f
    return set(), None


def installed_into(pkg):
    for f in (pkg / 'installer' / 'installed_into.txt', pkg / 'installed_into.txt'):
        if f.is_file():
            return f.read_text(encoding='utf-8-sig', errors='replace').strip()
    return ''


def package_maps(pkg):
    """the Cold War map folders a package installs (bo3/source_data/cold_war/<map>, bo3/map_source/_prefabs/cold_war/<map>), lower case"""
    out = set()
    for sub in (('source_data', 'cold_war'), ('map_source', '_prefabs', 'cold_war')):
        d = Path(pkg).joinpath('bo3', *sub)
        try:
            out |= {c.name.lower() for c in d.iterdir() if c.is_dir()}
        except OSError:
            pass
    return out


def other_packages(pkgs, bo3, extra=()):
    """the other packages installed into bo3: the installer's list on this PC, plus *_bo3_package folders near the ones being removed (packages
    installed before the list existed), plus `extra` (--other-package: packages that were MOVED after their install, so the installer's list
    names a folder that is gone; 2026-12-12, zm_sat's uninstall saw "0 other packages" and would have taken 50 definitions zm_nuke_c uses)"""
    given = []
    for e in extra or ():
        try:
            e = Path(e).resolve()
        except OSError:
            continue
        if (e / 'bo3').is_dir():
            gdts = list((e / 'bo3').rglob('*.gdt'))
            if not gdts or any((Path(bo3) / g.relative_to(e / 'bo3')).is_file() for g in gdts):          # its files are really installed
                given.append(e)
    cands = []
    if REGISTRY.is_file():
        cands += [Path(x.strip()) for x in REGISTRY.read_text(encoding='utf-8-sig', errors='replace').splitlines() if x.strip()]
    for p in pkgs:
        for up, pat in ((p.parent, '*_bo3_package'), (p.parent.parent, '*/*_bo3_package'), (p.parent.parent.parent, '*/*/*_bo3_package')):
            try:
                cands += sorted(up.glob(pat))
            except OSError:
                pass
    seen, out, mine = set(), [], {str(p).lower() for p in pkgs}
    for c in cands:
        try:
            c = c.resolve()
        except OSError:
            continue
        k = str(c).lower()
        if k in seen or k in mine or not (c / 'bo3').is_dir():
            continue
        seen.add(k)
        if os.path.normcase(os.path.normpath(installed_into(c) or '?')) == os.path.normcase(os.path.normpath(str(bo3))):
            # (2026-12-06) and only when its files are really there: packages uninstalled before their record was retired (game_show,
            # gluboko, mansion) still named this folder and blocked Miami's uninstall with 2,375 definitions 'they need'
            gdts = list((c / 'bo3').rglob('*.gdt'))
            if gdts and not any((Path(bo3) / g.relative_to(c / 'bo3')).is_file() for g in gdts):
                continue
            out.append(c)
    taken = {str(x).lower() for x in out}
    for e in given:          # named by the user: counted even when it was looked at above and set aside (its install record names another folder)
        if str(e).lower() not in taken and str(e).lower() not in mine:
            taken.add(str(e).lower())
            out.append(e)
    return out


SHARED_TYPE_ROOTS = ('shaders_stable', 'shaders_stable_toolsgfx', 'techsetdefs_stable', 'techsetdefs_stable_toolsgfx')


def shared_type_file(rel):
    """a file of the custom material types every Cold War port shares (share\\raw\\shaders_stable*\\, techsetdefs_stable*\\): shader files,
    their lib\\ includes (silver_cw_*), type definitions. A map's own terrain shader is in here too; keeping it when another map is still
    installed costs a few KB."""
    parts = [x.lower() for x in Path(rel).parts]
    return len(parts) >= 3 and parts[0] == 'share' and parts[1] == 'raw' and parts[2] in SHARED_TYPE_ROOTS


def other_cw_maps(pkgs, bo3):
    """the Cold War maps in this Black Ops III folder other than the packages being removed: map_source\\_prefabs\\cold_war\\<map>\\ and
    source_data\\cold_war\\<map>\\ folders that still hold files (the export's own layout, any installer, any package location)"""
    mine = set()
    for pkg in pkgs:
        for sub in (('map_source', '_prefabs', 'cold_war'), ('source_data', 'cold_war')):
            d = pkg.joinpath('bo3', *sub)
            if d.is_dir():
                mine |= {c.name.lower() for c in d.iterdir() if c.is_dir()}
    out = set()
    for sub in (('map_source', '_prefabs', 'cold_war'), ('source_data', 'cold_war')):
        d = Path(bo3).joinpath(*sub)
        try:
            for c in d.iterdir():
                if c.is_dir() and c.name.lower() not in mine and any(f.is_file() for f in c.rglob('*')):
                    out.add(c.name)
        except OSError:
            pass
    return sorted(out)


def all_gdts(bo3):
    """every GDT the asset database reads: the folders listed in bin\\converter_gdt_dirs_0.txt (source_data alone missed 3,145 definitions in
    _custom, _midgetblaster, model_export and texture_assets on 2026-11-29)"""
    lst = bo3 / 'bin' / 'converter_gdt_dirs_0.txt'
    dirs = [x.strip() for x in lst.read_text(encoding='utf-8-sig', errors='replace').splitlines() if x.strip()] if lst.is_file() else ['source_data']
    for d in dirs:
        for root, _, fs in os.walk(bo3 / d):
            for f in fs:
                if f.lower().endswith('.gdt'):
                    yield Path(root) / f


_KV = re.compile(r'"([^"]+)" "([^"]*)"')
# (2026-12-09, 6:20 pm) the type word after the name is Lambert, lambert OR Phong (Gas Station: Phong 4,394, lambert 2,802, Lambert 1,452).
# Matching only 'Lambert' saw 17 % of the materials models use: 13 shared materials slipped past this guard when KGB / ICBM were uninstalled.
_BIN_MAT = re.compile(rb'\x00\xa7(..)([\x20-\x7e]{1,96})\x00+(?:[Ll]ambert|[Pp]hong|[Bb]linn)', re.S)
_PLAIN_NAME = re.compile(r'[A-Za-z0-9_~\-\.]+')


def used_names(dep, bo3):
    """(2026-12-09) the names an installed package USES (lower): the picture slots of its materials and the materials inside its model files,
    read from its INSTALLED GDTs and model files. A package exported while another one was installed leaves out what that one already defined
    (the asset database keeps the first definition) and records nothing about it: uninstalling the other one took 253 pictures / materials
    from Gas Station that way (12-09, blocky effects, broken blends), because the recorded left-out list (already_defined.txt) was empty."""
    out = set()
    for g in sorted((dep / 'bo3').rglob('*.gdt')):
        inst = bo3 / g.relative_to(dep / 'bo3')
        if not inst.is_file():
            continue
        try:
            t = inst.read_text(encoding='utf-8-sig', errors='replace')
        except OSError:
            continue
        for m in _ENTRY.finditer(t):
            kind = m.group(2).lower()
            fields = dict(_KV.findall(m.group(0)))
            if kind == 'material':
                out |= {v.lower() for f, v in fields.items() if v and f.lower().endswith('map') and _PLAIN_NAME.fullmatch(v) and not v.startswith('$')}
            elif kind == 'xmodel' and fields.get('filename'):
                p = bo3 / 'model_export' / fields['filename'].replace('\\\\', '/').replace('\\', '/')
                try:
                    b = p.read_bytes()
                    if b[:5] == b'*LZ4*':
                        from . import siege
                        b = siege._load_bin(p)[0]
                    out |= {x.group(2).decode('ascii', 'replace').lower() for x in _BIN_MAT.finditer(b)}
                except (OSError, ValueError):
                    pass
    return out


def shared_plan(pkgs, bo3, extra=()):
    """-> (put_back [(package, installed gdt, entry text, key)], undefined [(package, key)], packages looked at)"""
    removing = set()
    for pkg in pkgs:
        for g in (pkg / 'bo3').rglob('*.gdt'):
            if (bo3 / g.relative_to(pkg / 'bo3')).is_file():
                removing.add(os.path.normcase(str(bo3 / g.relative_to(pkg / 'bo3'))))
    taken = set()
    for g in removing:
        taken |= set(gdt_entries(g))
    stays = set()          # every folder the asset database reads (bin\converter_gdt_dirs_0.txt: _custom, art_assets, model_export, texture_assets ...)
    for g in all_gdts(bo3):
        if os.path.normcase(str(g)) not in removing:
            stays |= set(gdt_entries(g))
    others = other_packages(pkgs, bo3, extra)
    put, undefined, given = [], [], set()
    for dep in others:
        lo, _ = left_out(dep)
        need = (lo & taken) - stays - given
        # (2026-12-09) plus what it USES that only the removed packages define, recorded or not (used_names)
        used = used_names(dep, bo3)
        need |= {k for k in taken if k[1] in used and k not in stays} - given
        if not need:
            continue
        for g in sorted((dep / 'bo3').rglob('*.gdt')):
            inst = bo3 / g.relative_to(dep / 'bo3')
            if not inst.is_file() or os.path.normcase(str(inst)) in removing:
                continue
            for k, text in gdt_entries(g).items():
                if k in need and k not in given:
                    put.append((dep, inst, text, k))
                    given.add(k)
        undefined += [(dep, k) for k in sorted(need - given)]
    return put, undefined, others


def put_back(put, backup, say):
    """write the planned entries into the dependent packages' installed GDTs (a copy of each GDT goes to the backup first) and take them off their
    already_defined.txt"""
    by_gdt, by_pkg = {}, {}
    for dep, inst, text, k in put:
        by_gdt.setdefault(inst, []).append(text)
        by_pkg.setdefault(dep, set()).add(k)
    for inst, texts in by_gdt.items():
        keep = backup / 'put_back_before' / inst.name
        keep.parent.mkdir(parents=True, exist_ok=True)
        if not keep.exists():
            shutil.copy2(inst, keep)
        s = inst.read_text(encoding='utf-8-sig', errors='replace')
        i = s.rstrip().rfind('}')
        body = ''.join(t if t.endswith('\n') else t + '\n' for t in texts)
        inst.write_text(s[:i] + body + s[i:], encoding='utf8', newline='')
    for dep, keys in by_pkg.items():
        _, f = left_out(dep)
        if f is None:
            continue
        lines = f.read_text(encoding='utf-8-sig', errors='replace').splitlines()
        shutil.copy2(f, f.with_name(f.name + '.before_put_back_' + time.strftime('%Y%m%d_%H%M%S')))
        rest = [x for x in lines if tuple(x.strip().lower().split()) not in keys]
        f.write_text('\n'.join(rest) + ('\n' if rest else ''), encoding='utf8')
        say('   %s: %d entries it had left out are back in its installed GDT (it now defines them itself)' % (dep.name, len(keys)))


def run(o, say=print):
    if getattr(o, 'ask', False) and not getattr(o, 'apply', False):          # show first, then ask, then do it: for the button in the Map Kit page
        o.ask = False
        code = run(o, say)
        if code:
            return code
        try:
            answer = input('\nType YES and press Enter to remove this now (anything else changes nothing): ').strip()
        except EOFError:
            answer = ''
        if answer != 'YES':
            say('Nothing was changed.')
            return 0
        o.apply = True
        return run(o, say)
    apply = bool(getattr(o, 'apply', False))
    pkgs = [Path(p).resolve() for p in o.packages]
    bad = [str(p) for p in pkgs if not (p / 'bo3').is_dir()]
    if bad:
        say('not a package folder (no bo3 folder inside): ' + ', '.join(bad))
        return 2
    bo3, how = game_folder(getattr(o, 'bo3', None))
    if bo3 is None:
        say(how)
        return 2
    busy = running()
    if busy and apply:
        say('Close these first: %s. Nothing was changed.' % ', '.join(busy))
        return 2
    backup = Path(o.backup).resolve() if getattr(o, 'backup', None) else pkgs[0].parent / ('uninstalled_' + time.strftime('%Y%m%d_%H%M%S'))
    say('Black Ops III: %s   (%s)' % (bo3, how))
    say('%s' % ('Removing' if apply else 'DRY RUN, nothing is changed: what would be removed') + ' for %d package%s; what is moved goes to %s' % (len(pkgs), '' if len(pkgs) == 1 else 's', backup))
    log = dict(time=time.strftime('%Y-%m-%d %H:%M:%S'), applied=apply, packages=[p.name for p in pkgs], deleted=0, moved=[], megabytes_freed=0.0, maps_moved=[], cache_entries=0, cache_megabytes=0.0)
    # what other installed packages need from the GDTs this takes away (see shared_plan) - decided BEFORE anything is removed
    put, undefined, others = shared_plan(pkgs, bo3, getattr(o, 'other_package', None) or ())
    # (2026-12-12) every other Cold War map installed here must have its package found, or what it borrowed from this package is not checked
    # (zm_sat: "other packages installed here: 0" while zm_nuke_c, mp_diesel, mp_miami ... were installed from packages moved to another drive)
    covered = set()
    for dep in others:
        covered |= package_maps(dep)
    missing_maps = [m for m in other_cw_maps(pkgs, bo3) if m.lower() not in covered]
    if missing_maps:
        say('   !! %d other Cold War map%s installed here, but %s package was NOT found: %s' % (
            len(missing_maps), ' is' if len(missing_maps) == 1 else 's are', 'its' if len(missing_maps) == 1 else 'their', ', '.join(missing_maps)))
        say('   !! WHY IT MATTERS: a map installed while this package was there may use its definitions; without its package that is NOT checked, '
            'and removing this one could break it (missing materials, effects).')
        say('   !! WHAT TO DO: name each moved package: --other-package "<its _bo3_package folder>" (repeatable), or --allow-missing-packages to remove anyway.')
        log['maps_without_package'] = missing_maps
        if apply and not getattr(o, 'allow_missing_packages', False):
            say('Nothing was changed.')
            return 4
    say('   other packages installed here: %d; entries they left out that this would take away: %d %s' % (
        len(others), len(put) + len(undefined), '' if not (put or undefined) else '- %d %s back into their own GDTs from their own packages' % (len(put), 'are put' if apply else 'would be put')))
    if undefined:
        say('   !! %d of them cannot be given back (their package has no definition of them): they would be DEFINED NOWHERE after this:' % len(undefined))
        for dep, (kind, name) in undefined[:20]:
            say('      %s %s  (needed by %s)' % (kind, name, dep.name))
        if len(undefined) > 20:
            say('      ... and %d more' % (len(undefined) - 20))
        say('   !! WHY: those maps use these pictures / materials but their own packages do not have them: they were exported while the package '
            'you are removing was installed, so they borrowed its copy. Removing it would break them in game (blocky effects, wrong surfaces).')
        say('   !! WHAT TO DO: keep this package installed for now, or uninstall those maps together with it, or export those maps again '
            '(a new export carries its own copies).')
        if apply and not getattr(o, 'allow_undefined', False):
            say('Nothing was changed. Run again with --allow-undefined to remove anyway (those maps then break until they are exported again).')
            return 3
    log['put_back'] = [dict(package=d.name, gdt=str(g.relative_to(bo3)).replace('\\', '/'), entry=' '.join(k)) for d, g, _, k in put]
    log['left_undefined'] = [dict(package=d.name, entry=' '.join(k)) for d, k in undefined]
    # 2026-12-04: files another installed package ALSO ships stay (mp_mansion's uninstall deleted the shared shader library lib\silver_cw_*
    # and 2 techsets because they were identical to mansion's copy; Miami still needed them: "One or more shaders failed to compile")
    shared_files, shared_pictures, shared_stems = set(), set(), set()
    for dep in others:
        for d, _dirs, fs in os.walk(dep / 'bo3'):
            for f in fs:
                rel = (Path(d) / f).relative_to(dep / 'bo3')
                shared_files.add(str(rel).lower())
                low = f.lower()
                if rel.parts[0].lower() == 'texture_assets':
                    shared_pictures.add(low)
                elif rel.parts[0].lower() == 'model_export' and low.endswith(('.xmodel_bin', '.xmodel_export')):
                    shared_stems.add(low.rsplit('.', 1)[0])
    log['kept_shared'] = []
    # (2026-12-10, the zm_moscow uninstall deleted 60 shared files - lib\silver_cw_*, cw_decal_reveal*, cw_lit_extra - that zm_nuke_c needed:
    # its package had been moved to another drive, so other_packages() did not see it) the shared Cold War material types stay while ANY other
    # Cold War map is in this Black Ops III folder, found by its own folders there, whatever installer put it in and wherever its package is.
    other_maps = other_cw_maps(pkgs, bo3)
    log['other_cold_war_maps'] = other_maps
    freed, pictures, stems, folders, handled = 0, set(), set(), set(), set()          # handled: counted once, also in a dry run

    def move(src, rel):
        log['moved'].append(str(rel).replace('\\', '/'))
        if apply:
            dst = backup / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            if dst.exists():
                dst = dst.with_name(dst.name + '.' + time.strftime('%H%M%S'))
            shutil.move(str(src), str(dst))

    for pkg in pkgs:
        n_del = n_mov = 0
        for d, _dirs, fs in os.walk(pkg / 'bo3'):
            for f in fs:
                src = Path(d) / f
                rel = src.relative_to(pkg / 'bo3')
                low = f.lower()
                if rel.parts[0].lower() == 'texture_assets':
                    pictures.add(low)
                elif rel.parts[0].lower() == 'model_export' and low.endswith(('.xmodel_bin', '.xmodel_export')):
                    stems.add(low.rsplit('.', 1)[0])
                dst = bo3 / rel
                if str(dst).lower() in handled or not dst.is_file():
                    continue
                handled.add(str(dst).lower())
                if str(rel).lower() in shared_files or (other_maps and shared_type_file(rel)):          # another map needs it too: it stays
                    log['kept_shared'].append(str(rel).replace('\\', '/'))
                    continue
                folders.add(dst.parent)
                size = dst.stat().st_size
                if same(src, dst):
                    n_del += 1
                    if apply:
                        os.chmod(dst, 0o666)
                        dst.unlink()
                else:
                    n_mov += 1
                    move(dst, Path('changed_in_the_game_folder') / rel)
                freed += size
        # files the installer recorded for this package that its bo3 tree no longer has (nothing to compare with: moved, not deleted)
        rec = pkg / 'installer' / 'installed_files.txt'          # a sorted package (tidy.py) keeps it in installer\, an older one at the top
        rec = rec if rec.is_file() else pkg / 'installed_files.txt'
        if rec.is_file():
            for line in rec.read_text(encoding='utf-8-sig', errors='replace').splitlines():
                rel = Path(line.strip())
                if line.strip() and not rel.is_absolute() and '..' not in rel.parts and (bo3 / rel).is_file() and not (pkg / 'bo3' / rel).is_file() and str(bo3 / rel).lower() not in handled:
                    handled.add(str(bo3 / rel).lower())
                    freed += (bo3 / rel).stat().st_size
                    n_mov += 1
                    move(bo3 / rel, Path('recorded_by_the_installer') / rel)
        log['deleted'] += n_del
        say('   %s: %d files %s (identical copies stay in the package), %d different ones %s' % (pkg.name, n_del, 'deleted' if apply else 'would be deleted', n_mov, 'moved to the backup' if apply else 'would be moved to the backup'))
        if log['kept_shared']:
            tops = sorted({'/'.join(p.split('/')[:3]) for p in log['kept_shared']})
            say('   KEPT %d files that other installed packages or Cold War maps still need%s: %s' % (len(log['kept_shared']),
                (' (Cold War maps still here: %s)' % ', '.join(other_maps[:6])) if other_maps else '', ', '.join(tops[:6]) + (' ...' if len(tops) > 6 else '')))
        # the maps this package created
        mj = pkg / 'installer' / 'map.json'
        mj = mj if mj.is_file() else pkg / 'map.json'
        if mj.is_file() and not getattr(o, 'keep_maps', False):
            try:
                doc = json.loads(mj.read_text(encoding='utf-8-sig'))
            except ValueError:
                doc = {}
            for m in doc.get('maps') or ([doc] if doc.get('name') else []):
                name, kind = str(m.get('name') or ''), str(m.get('kind') or '')
                if not name or kind not in ('zm', 'mp', 'cp'):
                    continue
                got = []
                ms = bo3 / 'map_source' / kind
                for f in sorted(ms.glob(name + '.*')) if ms.is_dir() else []:
                    if f.is_file() and f.name.lower().split('.')[0] == name.lower() and str(f).lower() not in handled:
                        handled.add(str(f).lower())
                        freed += f.stat().st_size
                        got.append(f.name)
                        move(f, Path('maps') / 'map_source' / kind / f.name)
                um = bo3 / 'usermaps' / name
                if um.is_dir() and str(um).lower() not in handled:
                    handled.add(str(um).lower())
                    freed += sum(x.stat().st_size for x in um.rglob('*') if x.is_file())
                    got.append('usermaps/' + name)
                    move(um, Path('maps') / 'usermaps' / name)
                # (2026-12-05) what Black Ops III itself made for the map: the compile (share\raw\maps\<kind>\<name>.d3dbsp / .d3dprt / .led,
                # <name>_metadata.json, _navmesh.hkt, _navvolume.hkt: 1.7 GB for Nuketown), the player settings folder (players\mods\<name>)
                # and Radiant's timed autosaves (radiant\autosave_backup\<name>_<yyyy_mm_dd_hh_mm_ss>.map). The uninstall of zm_nuke and
                # zm_nuke_b left all of them behind. Matched by the exact map name: zm_nuke never takes zm_nuke_b's files.
                low = name.lower()
                built = bo3 / 'share' / 'raw' / 'maps' / kind
                exact = {low + t for t in ('_metadata.json', '_navmesh.hkt', '_navvolume.hkt')}
                n_built = 0
                for f in sorted(built.iterdir()) if built.is_dir() else []:
                    fl = f.name.lower()
                    if f.is_file() and (fl.split('.')[0] == low or fl in exact) and str(f).lower() not in handled:
                        handled.add(str(f).lower())
                        freed += f.stat().st_size
                        n_built += 1
                        move(f, Path('maps') / 'share' / 'raw' / 'maps' / kind / f.name)
                if n_built:
                    got.append('the compiled map (%d files in share/raw/maps/%s)' % (n_built, kind))
                pm = bo3 / 'players' / 'mods' / name
                if pm.is_dir() and str(pm).lower() not in handled:
                    handled.add(str(pm).lower())
                    freed += sum(x.stat().st_size for x in pm.rglob('*') if x.is_file())
                    got.append('players/mods/' + name)
                    move(pm, Path('maps') / 'players' / 'mods' / name)
                ab = bo3 / 'radiant' / 'autosave_backup'
                auto = re.compile(re.escape(low) + r'_\d{4}(_\d{2}){5}\.map$')
                saves = [f for f in sorted(ab.iterdir()) if f.is_file() and auto.match(f.name.lower()) and str(f).lower() not in handled] if ab.is_dir() else []
                for f in saves:
                    handled.add(str(f).lower())
                    freed += f.stat().st_size
                    move(f, Path('maps') / 'radiant' / 'autosave_backup' / f.name)
                if saves:
                    got.append('%d Radiant autosave%s' % (len(saves), '' if len(saves) == 1 else 's'))
                if got:
                    log['maps_moved'].append(dict(map=name, moved=got))
                    say('   map %s: %s %s' % (name, ', '.join(got), 'moved to the backup' if apply else 'would be moved to the backup'))
            # (2026-12-05) the other files the installer made from the map template (ZM Basic Level: share\raw\sound aliases, ambients, music),
            # each listed in installer\created_maps.txt; the map file and the usermaps folder are handled above
            cm = pkg / 'installer' / 'created_maps.txt'
            extra = []
            for ln in (cm.read_text(encoding='utf-8-sig', errors='replace').splitlines() if cm.is_file() else []):
                rel = ln.strip().replace('/', '\\')
                if not rel or rel.lower().startswith(('usermaps\\', 'map_source\\')):
                    continue
                f = bo3 / rel
                if f.is_file() and str(f).lower() not in handled:
                    handled.add(str(f).lower())
                    freed += f.stat().st_size
                    extra.append(rel)
                    move(f, Path('maps') / rel)
            if extra:
                log['maps_moved'].append(dict(map='template files', moved=extra))
                say('   files made from the map template: %s %s' % (', '.join(extra), 'moved to the backup' if apply else 'would be moved to the backup'))
    if apply:          # folders the packages filled and that are empty now
        for d in sorted(folders, key=lambda x: -len(x.parts)):
            cur = d
            while cur != bo3 and cur.is_dir() and not any(cur.iterdir()):
                cur.rmdir()
                cur = cur.parent
    # the tools' converted copies of these files (not of pictures / models another installed package also ships: it still uses them)
    pictures -= shared_pictures
    stems -= shared_stems
    if not getattr(o, 'keep_cache', False):
        tg = bo3 / 'share' / 'assetconvert' / 'ToolsGfx'
        n = b = 0

        def drop(entry):
            nonlocal n, b
            size = sum(x.stat().st_size for x in Path(entry.path).rglob('*') if x.is_file()) if entry.is_dir(follow_symlinks=False) else entry.stat().st_size
            n += 1
            b += size
            if apply:
                if entry.is_dir(follow_symlinks=False):
                    shutil.rmtree(entry.path, ignore_errors=True)
                else:
                    os.remove(entry.path)
        for sub in ('xbins', 'xmeshes'):
            for ver in sorted((tg / sub).iterdir()) if (tg / sub).is_dir() else []:
                if ver.is_dir():
                    with os.scandir(ver) as it:
                        for e in it:
                            low = e.name.lower()
                            if low in stems or low.split('.')[0] in stems:
                                drop(e)
        img = tg / 'images'
        for ver in sorted(img.iterdir()) if img.is_dir() else []:
            for kind in sorted(ver.iterdir()) if ver.is_dir() else []:
                if kind.is_dir():
                    with os.scandir(kind) as it:
                        for e in it:
                            low = e.name.lower()
                            i = low.find('.png_')
                            if i > 0 and low[:i + 4] in pictures:
                                drop(e)
        log['cache_entries'], log['cache_megabytes'] = n, round(b / 2 ** 20, 1)
        say('   converted copies of the tools (share/assetconvert/ToolsGfx): %d entries, %.0f MB %s' % (n, b / 2 ** 20, 'deleted' if apply else 'would be deleted'))
        freed += b
    log['megabytes_freed'] = round(freed / 2 ** 20, 1)
    if apply:
        backup.mkdir(parents=True, exist_ok=True)
        if put:
            put_back(put, backup, say)
        for p in pkgs:          # (2026-12-06) the package no longer says it is installed here (kept under another name, for the record)
            for f in (p / 'installer' / 'installed_into.txt', p / 'installed_into.txt'):
                if f.is_file():
                    try:
                        f.replace(f.with_name('installed_into.uninstalled_%s.txt' % time.strftime('%Y%m%d_%H%M%S')))
                    except OSError as e:
                        say('   !! %s could not be retired (%s): this package may still be counted as installed' % (f, e))
        if REGISTRY.is_file():          # these packages are not installed here any more
            gone = {str(p).lower() for p in pkgs}
            rows = [x for x in REGISTRY.read_text(encoding='utf-8-sig', errors='replace').splitlines() if x.strip() and str(Path(x.strip()).resolve()).lower() not in gone]
            REGISTRY.write_text('\n'.join(rows) + ('\n' if rows else ''), encoding='utf8')
        (backup / 'uninstall_log.json').write_text(json.dumps(log, indent=1), encoding='utf8')
        gdtdb = bo3 / 'gdtdb' / 'gdtdb.exe'
        if gdtdb.is_file() and not getattr(o, 'no_database', False):
            say('   updating the asset database (no output while it works; this can take minutes)...')
            env = dict(os.environ, TA_GAME_PATH=str(bo3) + '\\', TA_TOOLS_PATH=str(bo3) + '\\', TA_LOCAL_ASSET_CACHE=str(bo3) + '\\share\\assetconvert\\')
            r = subprocess.run([str(gdtdb), '/update'], cwd=str(bo3), env=env, capture_output=True, text=True, errors='replace')
            tail = [x for x in (r.stdout or '').splitlines() if x.strip()]
            say('   asset database: ' + (tail[-1].strip()[:200] if tail else 'exit %d' % r.returncode))
    say('%s %.2f GB in the Black Ops III folder. %s' % ('Freed' if apply else 'Would free', freed / 2 ** 30,
                                                       'Moved files and the log: %s' % backup if apply else 'Run again with --apply to do it.'))
    return 0
