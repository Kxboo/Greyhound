"""WHAT IS IN THIS PACKAGE.txt: every file and folder a package has, what it is, and what to do with it (read / run / leave alone).

Written by every map export after everything else, from what is really in the folder: a file the export did not make this time is not listed.
"""
from pathlib import Path

RUN, READ, DATA, BO3 = 'RUN IT', 'READ IT', 'for the tools (leave it)', 'goes into Black Ops III'
# (pattern relative to the package, kind, what it is). Patterns: exact name, or a folder ending in /, or *suffix.
ITEMS = [
    ('install.bat', RUN, 'puts the package into your Black Ops III folder (asks which one), creates the map in the Launcher, installs the scripts. Nothing is written anywhere else.'),
    ('uninstall.bat', RUN, 'takes the package out of Black Ops III again: its files, the files it replaced come back, the map it made is moved out (kept here, not deleted)'),
    ('fix_materials.bat', RUN, 'after a port, any time: compares the materials this map borrows from other GDTs with its own export, checks every built-in picture fits its slot, and asks what to correct (backups; --undo puts it back)'),
    ('material_conflicts.py', DATA, 'what fix_materials.bat and the end of the install run'),
    ('install.ps1', DATA, 'what install.bat and uninstall.bat run'),
    ('inject_collision.bat', RUN, 'after the map is compiled, lit and linked once: adds Cold War\'s world collision to the compiled map (COLLISION READ ME.txt)'),
    ('inject_collision.ps1', DATA, 'what inject_collision.bat runs'),
    ('inject_world.bat', RUN, 'after the map is compiled AND lit (with its world prefab, as usual): takes the world pieces out of the compiled map and draws the world as world surfaces (no flicker). Then Link. Run it again after every Compile + Light'),
    ('installer/inject_world/', DATA, 'what inject_world.bat runs'),
    ('READ ME.txt', READ, 'START HERE: what the package is, how to install it, and everything that is NOT exportable yet'),
    ('COLLISION READ ME.txt', READ, 'how and when to inject the world collision'),
    ('WHAT IS IN THIS PACKAGE.txt', READ, 'this list'),
    ('custom_material_types.txt', READ, 'the material types that are not stock Black Ops 3 and come with this package (definition + shader); any that do not, and how to bring them'),
    ('light_groups.txt', READ, 'the script groups (exploders) that switch the lights: a ready line per group for your map script, the Dark Aether groups (lighting states), cutscene groups, and the groups whose name is only a number, described by what they switch'),
    ('fx_groups.txt', READ, 'the same for the placed effects'),
    ('fx_gallery.txt', READ, 'effects gallery: which effect stands at which row and column'),
    ('fx_needs.txt', READ, 'what the effect files name and the package does NOT bring yet (sounds, vector fields, models the game did not give)'),
    ('model_groups.txt', READ, 'the script models with a name, which start hidden, and the calls to show / hide a group'),
    ('missing_placements.txt', READ, 'placed models that are not in the package, and why'),
    ('missing_parts.txt', READ, 'parts of the map that were not made, and why'),
    ('left_out_on_purpose.txt', READ, 'what was left out on purpose (hidden in the Map Kit viewer, cut by a limit), and why'),
    ('defined_once.txt', READ, 'definitions two parts both had: which copy was kept'),
    ('already_defined.txt', READ, 'assets your Black Ops III already has under the same name, and what the installer did about them'),
    ('installed_files.txt', DATA, 'every file install.bat puts into Black Ops III (used to remove the package again)'),
    ('map.json', DATA, 'the maps install.bat creates, their prefabs, sky and scripts'),
    ('package.json', DATA, 'what the package is made of (for the installer and the tools)'),
    ('fx_materials_report.json', READ, 'per effect material: the Cold War material, its type and where the type came from, scaleRGB and where it came from (scaleRGB_checked: checked in game or not)'),
    ('fx_models_report.json', READ, 'per fx prop material: Cold War material and shader family, BO3 type, which motion was carried, limitations'),
    ('report/', READ, 'the reports of the export (below)'),
    ('report/rules_used.txt', READ, 'WHERE EVERY RULE COMES FROM: from Cold War / zm_silver port choice / Black Ops 3 workaround / tool rule, with its evidence'),
    ('report/rules_used.json', DATA, 'the same, for tools'),
    ('report/map_report.json', READ, 'the whole export: parts, placements written and missing, models, collision, material types, NOT EXPORTABLE YET'),
    ('report/lights_report.json', READ, 'per light: who controls it (world / lighting state / exploder / Dark Aether / cutscene / controller), its keys, its fit error, flags'),
    ('report/fx_report.json', READ, 'per placed effect: who controls it, its groups; the effect files; the script-only effects'),
    ('report/probes_report.json', READ, 'reflection probes written and left out'),
    ('report/sky_report.json', READ, 'sun and sky per lighting state'),
    ('report/world_report.json', READ, 'world surfaces (the map\'s non-model geometry)'),
    ('report/splines_report.json', READ, 'spline-deformed models'),
    ('report/terrain_report.json', READ, 'terrain: TIN and shader'),
    ('report/experimental/', DATA, 'inputs the experimental parts were made from'),
    ('bo3/', BO3, 'everything install.bat copies into Black Ops III, laid out as there:'),
    ('bo3/source_data/', BO3, 'the asset definitions (GDTs): models, materials, pictures, effects materials, beams, cookies (light definitions), sky'),
    ('bo3/model_export/', BO3, 'the model files'),
    ('bo3/texture_assets/', BO3, 'the pictures'),
    ('bo3/map_source/_prefabs/', BO3, 'the prefabs: the Cold War map (<name>_cold_war.map), the parts, the experimental lights / effects / probes, the galleries'),
    ('bo3/share/raw/fx/', BO3, 'the effect files (.efx)'),
    ('bo3/share/raw/lensflares/', BO3, 'the lens flares (.klf)'),
    ('bo3/share/raw/techsetdefs_stable/', BO3, 'custom material type definitions brought by the package'),
    ('bo3/share/raw/techsetdefs_stable_toolsgfx/', BO3, 'the same, for Radiant and the asset editor'),
    ('bo3/share/raw/shaders_stable/', BO3, 'the shader source of those types'),
    ('bo3/share/raw/shaders_stable_toolsgfx/', BO3, 'the same, for Radiant and the asset editor'),
    ('usermap_scripts/', BO3, 'the generated scripts install.bat puts into usermaps\\<name>\\scripts: model groups (hides what the game spawns), script-only effects (registered, never played)'),
    ('collision/', DATA, 'the world collision package inject_collision.bat uses'),
    ('terrain_inject/', DATA, 'Cold War\'s terrain height grids (every sample), kept for the terrain injector test: the terrain drawn into the COMPILED map (READ ME inside)'),
    ('bo3/share/raw/sound/', BO3, 'Cold War\'s map sounds: the alias file and the rooms (install.bat adds them to the map\'s sound zone)'),
    ('bo3/sound_assets/', BO3, 'Cold War\'s map sound files, trimmed to Cold War\'s length'),
]


USES = {
    'models': 'the models the map places (from the running game)',
    'recovered': 'models the running game did not give, found in earlier exports or exported from the game files',
    'world': 'the world surfaces (walls, floors and other geometry that is not a model)',
    'splines': 'cables, pipes and rails bent along their curves',
    'terrain': 'the ground',
    'fx': 'the effects (pictures / prefab of the placed effects)',
    'fx_props': 'models the effects draw, and their pictures',
    'lights': 'the light cookies (pictures) / the prefab of the lights the map places',
    'sky': 'the sky',
    'probes': 'the reflection probes: a prefab that is exported but NOT placed by the map (add it in Radiant when wanted)',
    'preview': 'exported but NOT placed by the map: the model gallery, the effects gallery, lights only a cutscene or an unnamed group switches on',
    'other': 'prefabs from elsewhere',
}


def _uses(final):
    """the use folders of bo3/<folder>/cold_war/<map>/ with their file counts"""
    out = []
    bo3 = Path(final) / 'bo3'
    for kind in ('model_export', 'texture_assets', 'source_data', 'map_source/_prefabs', 'share/raw/fx'):
        g = bo3 / kind / 'cold_war'
        for m in sorted(p for p in g.iterdir() if p.is_dir()) if g.is_dir() else []:
            here = sum(1 for f in m.iterdir() if f.is_file())
            out.append('    %-44s %6d files  %s' % ('bo3/%s/cold_war/%s/' % (kind, m.name), here, 'the GDTs of the map' if kind == 'source_data' else
                                                  'the effect files' if kind.endswith('fx') else 'the map\'s prefab (<map>_cold_war.map)' if here and 'prefabs' in kind else ''))
            for u in sorted(p for p in m.iterdir() if p.is_dir()):
                n = sum(1 for f in u.rglob('*') if f.is_file())
                out.append('        %-40s %6d files  %s' % (u.name + '/', n, USES.get(u.name, '')))
    return out


FOLDERS = [('notes/', READ, 'FOR YOU: what is missing, what scripts switch, what you may want to do by hand'),
           ('report/', READ, 'WHAT THE EXPORT DID: every part, rule and decision, for checking (report/map_report.json first)'),
           ('installer/', DATA, 'for install.bat and inject_collision.bat: their scripts, map.json, the collision package, the installer\'s record and backups')]


def write(final, say=print):
    from . import tidy
    final = Path(final)
    lines = ['What is in this package, and what to do with each part.  RUN IT = double-click it;  READ IT = for you;', '', '']
    seen = 0
    items = [i for i in ITEMS if i[0] != 'report/']
    tops = [i for i in items if '/' not in i[0] and not tidy.place(i[0])]          # the files a person opens or double-clicks
    tree = [i for i in items if i[0].startswith(('bo3/', 'usermap_scripts/'))]          # what goes into Black Ops III, last
    groups = [[f] + [i for i in items if i not in tree and (tidy.place(i[0]) == f[0].rstrip('/') or (f[0] == 'report/' and i[0].startswith('report/')))] for f in FOLDERS]
    order = tops + [x for g in groups for x in g] + tree
    for pat, kind, what in order:
        where = pat if '/' in pat.rstrip('/') or not tidy.place(pat) else tidy.place(pat) + '/' + pat
        p = final / where.rstrip('/')
        if pat == 'WHAT IS IN THIS PACKAGE.txt' or p.exists():
            n = sum(1 for f in p.rglob('*') if f.is_file()) if p.is_dir() else None
            indent = '    ' if '/' in where.rstrip('/') else ''
            lines.append('%s%-44s %-26s %s%s' % (indent, where, '[' + kind + ']', what, '  (%d files)' % n if n else ''))
            seen += 1
    sorted_ = _uses(final)
    if sorted_:
        lines += ['', 'Inside bo3, everything is sorted the same way:  <folder>\\cold_war\\<map>\\<use>\\', ''] + sorted_
    other = sorted(x.name for x in final.iterdir() if x.name not in {i[0].split('/')[0] for i in ITEMS + FOLDERS}) if final.is_dir() else []
    if other:
        lines += ['', 'Also here (not described yet): ' + ', '.join(other)]
    out = final / tidy.place('WHAT IS IN THIS PACKAGE.txt') / 'WHAT IS IN THIS PACKAGE.txt' if (final / 'notes').is_dir() else final / 'WHAT IS IN THIS PACKAGE.txt'
    out.write_text('\n'.join(lines) + '\n', encoding='utf8')
    return seen
