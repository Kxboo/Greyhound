"""Custom material types (a techset definition with its shader source) reach the PC that installs a package, for any material.

    python tools/test_custom_types.py

Black Ops 3 finds a material type by a file: share\\raw\\techsetdefs_stable\\<category>\\<type>.techsetdef, which names its shader source in
share\\raw\\shaders_stable. A type the game does not have must therefore travel with the package. Checked here, without the game:
  1. every custom type the converter can give a material is one the plugin can ship;
  2. a package whose material uses such a type carries its definition and shader source, once for the game and once for the tools;
  3. a type from a folder of your own (CWBO3_CUSTOM_TECHSETS), in any category folder, with a definition it includes, is carried the same way;
  4. a custom type nothing can ship, and a type nobody knows, are named in custom_material_types.txt and by the builder: never passed over;
  5. a package of the game's own types only has no share folder and no note;
  6. install.bat's script copies the custom types into a stand-in game folder and shows the note first (Windows PowerShell).
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN))
from cwbo3 import convert, package, planner          # noqa: E402

FAILED = []


def check(what, ok, detail=''):
    print('%s  %s%s' % ('ok  ' if ok else 'FAIL', what, '' if ok else '   <- ' + str(detail)[:300]))
    if not ok:
        FAILED.append(what)


def make_set(root, name, types):
    (root / 'source_data').mkdir(parents=True)
    text = '{\n' + ''.join('\t"mtl_%s_%d" ( "material.gdf" )\n\t{\n\t\t"materialType" "%s"\n\t\t"colorMap" "$white_diffuse"\n\t}\n' % (name, i, t) for i, t in enumerate(types)) + '}\n'
    (root / 'source_data' / (name + '.gdt')).write_bytes(text.replace('\n', '\r\n').encode())
    return root


def main():
    tmp = Path(tempfile.mkdtemp(prefix='cwbo3_types_'))
    os.environ.pop('CWBO3_CUSTOM_TECHSETS', None)
    said = []
    try:
        shippable = package.custom_types()
        emit = sorted(set(convert.CW_TECHSETS.values()))
        check('every custom type the converter can give a material can be shipped', all(t in shippable for t in emit), [t for t in emit if t not in shippable])
        stock = next(n for n, e in planner.BO3_T.items() if e.get('origin') == 'stock' and e.get('category') == 'Geometry')
        loose = next(n for n, e in sorted(planner.BO3_T.items()) if e.get('origin') == 'custom' and n not in shippable)

        # 2: a type the plugin ships
        m = package.build(make_set(tmp / 'a', 'set_a', [stock, emit[0]]), 'set_a', tmp / 'out', say=said.append)
        pkg = tmp / 'out' / 'set_a_bo3_package'
        raw = pkg / 'bo3' / 'share' / 'raw'
        root, f = shippable[emit[0]]
        rel = f.relative_to(root / 'techsetdefs_stable')
        check('the definition is in the package, for the game and for the tools', (raw / 'techsetdefs_stable' / rel).is_file() and (raw / 'techsetdefs_stable_toolsgfx' / rel).is_file())
        import re as _re
        sh = root / 'shaders_stable'          # what the type compiles (source = "...") and what those files include, of the plugin's folder
        need, todo = set(), [x.replace('\\', '/') for x in _re.findall(r'source\s*=\s*"([^"]+)"', f.read_text(encoding='utf8', errors='replace'))]
        while todo:
            r = todo.pop()
            if r in need or not (sh / r).is_file():
                continue
            need.add(r)
            for inc in _re.findall(r'^\s*#include\s+"([^"]+)"', (sh / r).read_text(encoding='utf8', errors='replace'), _re.M):
                for c in ((sh / r).parent / inc, sh / inc):
                    if c.is_file():
                        todo.append(c.resolve().relative_to(sh.resolve()).as_posix())
                        break
        check('its shader source and include files are in the package, for the game and for the tools (%d files)' % len(need),
              need and all((raw / 'shaders_stable' / s).is_file() and (raw / 'shaders_stable_toolsgfx' / s).is_file() for s in need))
        shaders = sorted(need)
        other = [s.relative_to(sh).as_posix() for s in sh.rglob('*') if s.is_file() and s.relative_to(sh).as_posix() not in need]
        check('no shader of another type comes along (%d left out)' % len(other), not any((raw / 'shaders_stable' / s).is_file() for s in other))
        check('the manifest lists it as brought by the package', m['material_types']['shipped'] == [emit[0]] and not m['material_types']['not_shipped'], m['material_types'])
        note = pkg / package.TYPES_NOTE
        check('custom_material_types.txt says what is brought and what install.bat does', note.is_file() and emit[0] in note.read_text(encoding='utf8') and 'install.bat copies' in note.read_text(encoding='utf8'))

        # 3: a folder of your own, another category folder, with an included definition of its own
        own = tmp / 'my_types'
        (own / 'techsetdefs_stable' / 'geometry_advanced').mkdir(parents=True)
        (own / 'shaders_stable' / 'lib').mkdir(parents=True)
        (own / 'techsetdefs_stable' / 'geometry_advanced' / 'my_own_type.techsetdef').write_text('#include "my_own_base"\nTechnique( "gbuffer" )\n{\n\tsource = "my_own_type.hlsl"\n}\n', encoding='utf8')
        (own / 'techsetdefs_stable' / 'my_own_base.techsetdef').write_text('// a definition of my own that the type includes\n', encoding='utf8')
        (own / 'shaders_stable' / 'my_own_type.hlsl').write_text('#include "lib/my_own_lib.h"\n', encoding='utf8')
        (own / 'shaders_stable' / 'lib' / 'my_own_lib.h').write_text('// mine\n', encoding='utf8')
        os.environ['CWBO3_CUSTOM_TECHSETS'] = str(own)
        m = package.build(make_set(tmp / 'b', 'set_b', ['my_own_type']), 'set_b', tmp / 'out', say=said.append)
        raw = tmp / 'out' / 'set_b_bo3_package' / 'bo3' / 'share' / 'raw'
        check('a type from a folder of your own is carried, in its own category folder', (raw / 'techsetdefs_stable' / 'geometry_advanced' / 'my_own_type.techsetdef').is_file()
              and (raw / 'techsetdefs_stable_toolsgfx' / 'geometry_advanced' / 'my_own_type.techsetdef').is_file())
        check('the definition it includes and its shader files are carried too', (raw / 'techsetdefs_stable' / 'my_own_base.techsetdef').is_file()
              and (raw / 'shaders_stable' / 'my_own_type.hlsl').is_file() and (raw / 'shaders_stable_toolsgfx' / 'lib' / 'my_own_lib.h').is_file())
        check('the plugin\'s own shader files are not added for it', not any((raw / 'shaders_stable').glob('cw_*')))
        check('it counts as brought by the package', m['material_types']['shipped'] == ['my_own_type'] and not m['material_types']['unknown'], m['material_types'])
        os.environ.pop('CWBO3_CUSTOM_TECHSETS')

        # 4: custom and not shippable, and a type nobody knows
        said.clear()
        m = package.build(make_set(tmp / 'c', 'set_c', [stock, loose, 'a_type_nobody_knows']), 'set_c', tmp / 'out', say=said.append)
        pkg_c = tmp / 'out' / 'set_c_bo3_package'
        note = (pkg_c / package.TYPES_NOTE).read_text(encoding='utf8') if (pkg_c / package.TYPES_NOTE).is_file() else ''
        check('a custom type that is not in the package is named in the manifest', m['material_types']['not_shipped'] == [loose] and m['material_types']['unknown'] == ['a_type_nobody_knows'], m['material_types'])
        check('custom_material_types.txt starts with the warning and names both', note.startswith('!!') and loose in note and 'a_type_nobody_knows' in note, note[:200])
        check('the builder says it', any(loose in s and '!!' in s for s in said), said[-3:])
        check('READ ME points to the note', 'custom_material_types.txt' in (pkg_c / 'READ ME.txt').read_text(encoding='utf8'))

        # 5: the game's own types only
        m = package.build(make_set(tmp / 'd', 'set_d', [stock]), 'set_d', tmp / 'out', say=said.append)
        pkg_d = tmp / 'out' / 'set_d_bo3_package'
        check('only the game\'s own types: no share folder, no note', not (pkg_d / 'bo3' / 'share').exists() and not (pkg_d / package.TYPES_NOTE).exists() and m['material_types']['stock'] == 1)

        # 6: the installer puts the custom types into the game folder (a stand-in with nothing but the game's exe name)
        if os.name == 'nt':
            game = tmp / 'stand_in_game'
            game.mkdir()
            (game / 'BlackOps3.exe').write_bytes(b'')
            memory = Path(os.environ.get('LOCALAPPDATA', '')) / 'cw_bo3_package' / 'bo3_folder.txt'
            before = memory.read_bytes() if memory.is_file() else None
            # (2026-12-10) a LOCALAPPDATA of its own: the test package (set_a) never goes into the user's real installed_packages.txt
            la = tmp / 'localappdata'
            la.mkdir(exist_ok=True)
            r = subprocess.run(['powershell', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', str(pkg / 'install.ps1'), '-Bo3', str(game), '-NoDatabase'],
                               capture_output=True, text=True, errors='replace', env=dict(os.environ, LOCALAPPDATA=str(la)))
            if before is not None:
                memory.write_bytes(before)
            elif memory.is_file():
                memory.unlink()
            if 'Close these first' in r.stdout:          # the installer refuses while Radiant, the Launcher or the game is open, whatever the folder
                print('skip  the installer check: a Black Ops 3 tool is open (%s). Close it and run the test again.' % r.stdout.split('Close these first:')[1].split(' - ')[0].strip())
                print('%d failed' % len(FAILED))
                return 1 if FAILED else 0
            check('the installer runs to its end', r.returncode == 0 and 'Finished in' in r.stdout, (r.returncode, r.stdout[-300:], r.stderr[-200:]))
            check('it shows the custom types before it copies', 'Custom material types in this package' in r.stdout and 'Copying' in r.stdout
                  and r.stdout.index('Custom material types in this package') < r.stdout.index('Copying'), r.stdout[:300])
            check('the definition and the shader are in the game folder, for the game and for the tools',
                  all((game / 'share' / 'raw' / ('techsetdefs_stable' + x) / rel).is_file() and (game / 'share' / 'raw' / ('shaders_stable' + x) / shaders[0]).is_file() for x in ('', '_toolsgfx')))
            log = (pkg / 'installed_files.txt').read_text(encoding='utf8', errors='replace') if (pkg / 'installed_files.txt').is_file() else ''
            check('they are in the installer\'s list, so -Uninstall removes them', str(rel).replace('/', '\\') in log.replace('/', '\\'), log[:200])
        else:
            print('skip  the installer check needs Windows')
    finally:
        os.environ.pop('CWBO3_CUSTOM_TECHSETS', None)
        shutil.rmtree(tmp, ignore_errors=True)
    print('%d failed' % len(FAILED))
    return 1 if FAILED else 0


if __name__ == '__main__':
    sys.exit(main())
