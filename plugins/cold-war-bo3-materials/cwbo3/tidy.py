r"""A map package, sorted: at the top only what a person opens or double-clicks, everything else in a folder named for who it is for.

    READ ME.txt                 START HERE
    install.bat                 puts the package into Black Ops III
    inject_collision.bat        after the map is compiled, lit and linked once (only when the package has collision)
    bo3\  usermap_scripts\      what install.bat copies into Black Ops III
    notes\                      FOR YOU: what is missing, what scripts switch, what you may want to do by hand
    report\                     WHAT THE EXPORT DID: every part, rule and decision, for checking (map_report.json first)
    installer\                  FOR THE TWO .bat FILES: their scripts, map.json, the collision package, the installer's own record and backups

The writers of these files stay as they are (each writes beside the package top); this runs once at the end of a map export and moves them.
The installer, the collision injector, the Map Kit's package list and the uninstaller look in the sorted folder first, then at the top
(packages made before 2026-11-27 keep working).
"""
import re
import shutil
from pathlib import Path

NOTES = ('missing_placements.txt', 'missing_parts.txt', 'left_out_on_purpose.txt', 'model_groups.txt', 'light_groups.txt', 'fx_groups.txt',
         'fx_gallery.txt', 'fx_needs.txt', 'custom_material_types.txt', 'COLLISION READ ME.txt', 'WHAT IS IN THIS PACKAGE.txt')
REPORT = ('fx_materials_report.json', 'fx_models_report.json')
INSTALLER = ('install.ps1', 'inject_collision.ps1', 'map.json', 'package.json', 'collision', 'installed_files.txt', 'already_defined.txt', 'installed_into.txt',
             'created_maps.txt', 'material_conflicts.py', 'material_conflicts.json', 'material_swaps.json', 'material_swaps',
             'bo3_limits.py',          # (2026-12-07) the limits check install.ps1 runs before it copies
             'vendor')          # (2026-12-19) the C LZ4 decoder material_conflicts.py uses (package.lz4_vendor_files)
WHERE = dict([(n, 'notes') for n in NOTES] + [(n, 'report') for n in REPORT] + [(n, 'installer') for n in INSTALLER])


def place(name):
    """the folder a package file of this name is sorted into ('' = the top)"""
    name = name.rstrip('/')
    return WHERE.get(name, 'installer' if name.startswith(('backup_', 'removed_')) else '')


def apply(final, say=print):
    """moves the loose files into notes / report / installer and points the read-me texts at their new place -> {name: folder}"""
    final = Path(final)
    moved = {}
    for f in sorted(final.iterdir()):
        to = place(f.name)
        if not to:
            continue
        dst = final / to / f.name
        dst.parent.mkdir(parents=True, exist_ok=True)
        if dst.exists():
            shutil.rmtree(dst) if dst.is_dir() else dst.unlink()
        f.rename(dst)
        moved[f.name] = to
    # the texts a person reads name these files: they now say where each one is
    names = [n for n in moved if moved[n] != 'installer' and not n.endswith('.json')]
    if names:
        pat = re.compile(r'(?<![\\/\w])(' + '|'.join(re.escape(n) for n in sorted(names, key=len, reverse=True)) + r')')
        for t in [final / 'READ ME.txt'] + [final / 'notes' / n for n in names if n.endswith('.txt')]:
            if t.is_file():
                text = t.read_text(encoding='utf8', errors='replace')
                new = pat.sub(lambda m: '%s\\%s' % (moved[m.group(1)], m.group(1)), text)
                if new != text:
                    t.write_text(new, encoding='utf8')
    if moved:
        say('package sorted: %s' % ', '.join('%s\\ (%d)' % (d, sum(1 for v in moved.values() if v == d)) for d in ('notes', 'report', 'installer') if d in moved.values()))
    return moved
