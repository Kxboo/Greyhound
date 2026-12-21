r"""rename: a finished map package under ANOTHER MAP NAME (2026-12-04: Nuketown came out as mp_map_74e4b466 although the user typed zm_nuke).

    cw_bo3.py rename <package folder> --name zm_nuke

A NEW package folder <name>_bo3_package is made beside the old one; the old one is not changed. The kind follows the name, as the export
does it (mapexport: kind = the name's first two letters): zm_ -> the game's "ZM Mod Level" template, scripts under scripts\zm; mp_ -> "MP Mod
Level", scripts\mp, the minimap. Files keep their content and are hard-linked (no extra disk space) unless they name the map: those (GDTs,
prefabs, effect files, scripts, shader text, JSON, notes) are rewritten with the new name. Model and picture files never hold the map name
(checked: a binary file that does is refused). The old package's install records (installed_files.txt, ...) are not carried: the new
package has not been installed. At the end the new package is checked: no path or file still names the old map, every reference resolves.
"""
import json
import os
import re
import shutil
import time
from pathlib import Path

INSTALL_RECORDS = {'installed_files.txt', 'installed_into.txt', 'created_maps.txt', 'already_defined.txt', 'material_conflicts.json',
                   'material_swaps.json', 'model_copies.json'}
INSTALL_RECORDS |= {'package_wins.json', 'picture_check.json', 'install_marker.json', 'cw_bo3_installed_files.txt'}          # (2026-12-10) the install marker, map-own copies, picture check
INSTALL_RECORD_DIRS = {'material_swaps', 'package_wins'}          # the swap's backups of the INSTALLED files (fix_materials.bat U): they belong to that install
TEXT_EXT = {'.gdt', '.map', '.json', '.txt', '.efx', '.gsc', '.csc', '.gsh', '.csv', '.zone', '.hlsl', '.hlsli', '.techsetdef', '.techset',
            '.ps1', '.bat', '.md', '.lvi', '.h', '.py', '.cfg', '.lua', '.xml', '.ini', '.def', '.lfx', '.tml'}
TEMPLATES = {'zm': 'ZM Mod Level', 'mp': 'MP Mod Level'}


def _names_in_models(src, ob):
    """every whole name (printable, no spaces) inside the package's LZ4-packed models that holds the map name: their material names"""
    from . import vehicle_poses
    pat = re.compile(rb'[!-~]*' + re.escape(ob) + rb'[!-~]*')
    out = set()
    for p in Path(src).rglob('*'):
        if p.suffix.lower() not in ('.xmodel_bin', '.xanim_bin') or not p.is_file() or 'material_swaps' in p.parts:
            continue
        raw = p.read_bytes()
        if raw[:5] != b'*LZ4*':
            continue
        try:
            d = vehicle_poses.unpack(raw)
        except Exception:          # noqa: BLE001 - not readable: its names cannot be kept; the reference check at the end still runs
            continue
        if ob in d:
            out.update(m.group(0) for m in pat.finditer(d))
    return out


def keep_re_strip(keep_re, data):
    """data without the kept names (they hold the old map name on purpose)"""
    return keep_re.sub(b'', data) if keep_re is not None else data


def _rename_packed(data, ob, nb):
    """(2026-12-10, a user's Make a ZM copy refused 74 models: their material names end in _x_<map>, the package's own per-map copies) a
    model file packed with LZ4 (XMODEL_BIN: '*LZ4*', u32 size, LZ4 block): unpacked, the map name swapped byte for byte, packed again the way
    vehicle_poses packs the posed models, and the round trip checked. Only for names of the same length (mp_ <-> zm_ always is): every offset
    and alignment inside stays as it was. -> the new file bytes, or None (not such a file, other length, or the check failed)"""
    if data[:5] != b'*LZ4*' or len(ob) != len(nb):
        return None
    from . import vehicle_poses
    try:
        d = vehicle_poses.unpack(data)
    except Exception:          # noqa: BLE001 - not readable: refused, said by the caller
        return None
    if ob not in d:
        return data          # the bytes only happened to appear in the packed stream: the model does not name the map
    d2 = d.replace(ob, nb)
    out = vehicle_poses.pack(d2)
    try:
        if vehicle_poses.unpack(out) != d2 or len(d2) != len(d):
            return None
    except Exception:          # noqa: BLE001
        return None
    return out


def _map_json(p):
    try:
        return json.loads(p.read_text(encoding='utf8'))
    except (OSError, ValueError):
        return None


def run(o, say=print):
    src = Path(o.package).resolve()
    mj = src / 'installer' / 'map.json'
    if not mj.is_file():
        mj = src / 'map.json'
    m = _map_json(mj)
    if not m or not m.get('maps'):
        say('!! NOT RENAMED: %s has no map.json with a map in it: is it a map package?' % src)
        return 2
    old = str(m['maps'][0]['name'])
    old_kind = str(m['maps'][0].get('kind') or old[:2])
    new = (o.name or '').strip().lower()
    if not re.fullmatch(r'[a-z][a-z0-9_]{2,40}', new):
        say('!! NOT RENAMED: "%s" is not a usable map name (lower case letters, digits and _; it starts with zm_ or mp_)' % new)
        return 2
    kind = new[:2]
    if kind not in TEMPLATES or new[2:3] != '_':
        say('!! NOT RENAMED: a Black Ops III map name starts with zm_ or mp_ (it decides the kind of map): "%s"' % new)
        return 2
    if new == old:
        say('the package is already called %s' % old)
        return 0
    dst = Path(o.out).resolve() if getattr(o, 'out', None) else src.parent / (new + '_bo3_package')
    if dst.exists():
        say('!! NOT RENAMED: %s already exists (remove it or give --out)' % dst)
        return 2
    t0 = time.time()
    template = (getattr(o, 'template', None) or '').strip() or TEMPLATES[kind]          # (2026-12-05) --template, e.g. "ZM Basic Level"
    old_template = str(m['maps'][0].get('template') or TEMPLATES.get(old_kind, ''))
    say('renaming the package %s -> %s (kind %s -> %s, template "%s")' % (old, new, old_kind, kind, template))
    ob, nb = old.encode(), new.encode()
    kind_swaps = []
    if kind != old_kind:          # the map's own script folders: scripts\mp\ <-> scripts\zm\ (both slash ways, also doubled in JSON / GDT text)
        for sep in ('/', '\\', '\\\\'):
            kind_swaps.append((('scripts%s%s%s' % (sep, old_kind, sep)).encode(), ('scripts%s%s%s' % (sep, kind, sep)).encode()))

    # (2026-12-10, a user: mp_map_74e4b466 -> "zm_nuked") the models' own material names (mtl_..._x_<map>, the package's per-map copies) are
    # inside LZ4-packed files whose offsets would move with a name of another length: there those names KEEP the old map name, in the models
    # and in every definition and reference (whole names only), so they still match. They are only names; everything else follows the new one.
    keep = _names_in_models(src, ob) if len(ob) != len(nb) else set()
    keep_re = re.compile(rb'(?<![A-Za-z0-9_])(' + b'|'.join(re.escape(x) for x in sorted(keep, key=len, reverse=True)) + rb')(?![A-Za-z0-9_])') if keep else None
    keep_list = sorted(keep)
    keep_at = {x: i for i, x in enumerate(keep_list)}
    if keep:
        say('   %d names inside the models keep "%s" (their material names, e.g. %s): only names; their definitions keep them too, so they match' % (
            len(keep), old, keep_list[0].decode('ascii', 'replace')))

    def protect(data):
        return keep_re.sub(lambda m: b'\0KEEP%d\0' % keep_at[m.group(1)], data) if keep_re is not None else data

    def unprotect(data):
        return re.sub(rb'\0KEEP(\d+)\0', lambda m: keep_list[int(m.group(1))], data) if keep_re is not None else data

    def new_rel(rel):
        parts = list(Path(rel).parts)
        parts = [p.replace(new, '\0').replace(old, new).replace('\0', new) for p in parts]          # a name already holding the new one stays
        if kind != old_kind and len(parts) > 2 and parts[0] == 'usermap_scripts' and parts[1] == 'scripts' and parts[2] == old_kind:
            parts[2] = kind
        return Path(*parts)

    linked = rewritten = skipped = models_rewritten = models_kept = 0
    refused = []
    for d, _dirs, fs in os.walk(src):
        for f in fs:
            a = Path(d) / f
            rel = a.relative_to(src)
            if rel.parts[0] == 'installer' and (f in INSTALL_RECORDS or (len(rel.parts) > 2 and (rel.parts[1] in INSTALL_RECORD_DIRS or rel.parts[1].startswith('update_backup_')))):
                skipped += 1
                continue
            b = dst / new_rel(rel)
            b.parent.mkdir(parents=True, exist_ok=True)
            data = a.read_bytes() if a.stat().st_size < 400 * 1024 ** 2 else None
            if data is not None and (ob in data or any(k in data for k, _v in kind_swaps)):
                if a.suffix.lower() not in TEXT_EXT:
                    try:
                        data.decode('utf8')
                    except UnicodeDecodeError:
                        if keep and data[:5] == b'*LZ4*':          # another length: the model keeps its names (see keep above), unchanged
                            try:
                                os.link(a, b)
                            except OSError:
                                shutil.copy2(a, b)
                            linked += 1
                            models_kept += 1
                            continue
                        packed = _rename_packed(data, ob, nb)
                        if packed is None:
                            refused.append(str(rel))
                            continue
                        b.write_bytes(packed)          # a new file: the old package's (hard-linked) copy is never touched
                        shutil.copystat(a, b)
                        rewritten += 1
                        models_rewritten += 1
                        continue
                data = protect(data)
                data = data.replace(nb, b'\0NEW\0').replace(ob, nb).replace(b'\0NEW\0', nb)          # (2026-12-05) zm_nuke -> zm_nuke_b: never _b_b
                for k, v in kind_swaps:
                    data = data.replace(k, v)
                data = unprotect(data)
                b.write_bytes(data)
                shutil.copystat(a, b)
                rewritten += 1
            else:
                try:
                    os.link(a, b)
                except OSError:
                    shutil.copy2(a, b)
                linked += 1
    if refused:
        say('!! NOT RENAMED: %d binary file(s) hold the old map name and cannot be rewritten safely: %s' % (len(refused), ', '.join(refused[:8])))
        shutil.rmtree(dst, ignore_errors=True)
        return 1
    # map.json: the kind, template and (mp only) minimap follow the new name, as the export makes them
    nmj = dst / mj.relative_to(src)
    nm = json.loads(nmj.read_text(encoding='utf8'))
    for mm in nm['maps']:
        mm['kind'], mm['template'] = kind, template
        if kind != 'mp' and mm.pop('minimap', None) is not None:
            say('   the minimap is set up for mp maps only (as the export does): it is not wired into the %s map (its picture and GDT stay in the package)' % kind)
    nmj.write_text(json.dumps(nm, indent=1), encoding='utf8')
    # (2026-12-05) the new package installs with THIS plugin's installer (template files, case-sensitive renames): a new file, not the old link
    from . import package as _pk
    ip = dst / 'installer' / 'install.ps1'
    if ip.parent.is_dir():
        if ip.exists():
            ip.unlink()
        ip.write_text(_pk.INSTALL_PS1, encoding='utf8', newline='\r\n')
    rp = dst / 'report' / 'map_report.json'
    r = _map_json(rp)
    if r is not None and ('kind' in r or 'template' in r):
        r['kind'], r['template'] = kind, template
        rp.write_text(json.dumps(r, indent=1), encoding='utf8')
    rm = dst / 'READ ME.txt'
    if rm.is_file() and (kind != old_kind or template != old_template):
        t = rm.read_text(encoding='utf8')
        t = t.replace('"%s"' % old_template, '"%s"' % template).replace('map_source\\%s\\' % old_kind, 'map_source\\%s\\' % kind)
        t = t.replace('make a new %s map' % old_kind, 'make a new %s map' % kind)
        rm.write_text(t, encoding='utf8', newline='')
    with open(dst / 'report' / 'patched.txt', 'a', encoding='utf8') as fh:
        fh.write('%s  cw_bo3.py rename: made from the package %s (%s) as %s (%s, template "%s")\n\n' % (
            time.strftime('%Y-%m-%d %I:%M %p'), old, src, new, kind, template))
    # checks: nothing names the old map any more, every reference resolves
    left_paths = [str(p.relative_to(dst)) for p in dst.rglob('*') if ob in keep_re_strip(keep_re, p.name.encode('utf8', 'replace')).replace(nb, b'')]          # zm_nuke inside zm_nuke_b is the new name
    left_text = []
    for p in dst.rglob('*'):
        if p.name == 'patched.txt':          # the package's history: its last line says which package this was made from, on purpose
            continue
        if p.is_file() and p.suffix.lower() in TEXT_EXT and p.stat().st_size < 400 * 1024 ** 2 and ob in keep_re_strip(keep_re, p.read_bytes()).replace(nb, b''):
            left_text.append(str(p.relative_to(dst)))
    from . import layout
    broken = layout.check(dst, new)
    say('renamed in %d s: %d files hard-linked (unchanged), %d rewritten with the new name (%d of them models: their material names), %d install records of the old package left out%s' % (
        time.time() - t0, linked, rewritten, models_rewritten, skipped, ('; %d models keep their material names' % models_kept) if models_kept else ''))
    ok = True
    if left_paths or left_text:
        ok = False
        say('!! the old name is still in %d path(s) and %d file(s), e.g. %s' % (len(left_paths), len(left_text), (left_paths + left_text)[:5]))
    if broken:
        ok = False
        say('!! %d references point at a file that is not in the package, e.g. %s' % (len(broken), '; '.join('%s -> %s' % x for x in broken[:5])))
    else:
        say('references: every texture, model and prefab the package names is in it')
    say(('RENAMED: %s' if ok else '!! RENAMED WITH PROBLEMS (above): %s') % dst)
    return 0 if ok else 1
