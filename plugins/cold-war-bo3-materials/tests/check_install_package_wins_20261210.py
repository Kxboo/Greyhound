r"""2026-12-10, "the current package wins": one install.bat for a first install, an update and a re-export under the same name.
Runs the real install.ps1 (package.INSTALL_PS1, -Yes -NoDatabase) and the real material_conflicts.py on fake packages in a fake Black Ops III
folder (temporary folders only; its own LOCALAPPDATA, so the user's real installed_packages.txt is never touched - checked at the end):
  1. a first install writes the marker usermaps\<name>\cw_bo3_install.json (map, Cold War map id, export id) and the file list;
  2. a re-export of the SAME Cold War map updates it: files the new package no longer has are moved into ONE update_backup_ folder, a file
     changed since the old install wrote it is kept and listed, the .map file stays; -UndoUpdate puts the old install back;
  3. leftovers WITHOUT a marker (an older install) are found by our cold_war\<name> folders and taken out;
  4. ANOTHER Cold War map under the same name stops before anything is copied (and -NewName makes the renamed package and installs it);
  5. names another port's GDT defines DIFFERENTLY get map-own copies <name>_<map>, the model files and prefabs point at them; the same
     definition is shared; a leftover GDT of this same map is moved out instead of renamed;
  6. pictures: missing ones copied from the package, ones in neither place listed; a winning definition with a missing picture replaced;
  7. the one summary at the end;
  8. (coordinator, 12-10) an existing usermaps\<zm map> starting at set_lighting_state( 1 ) is set to 0; a second run changes nothing.
The game / Radiant running on this PC does not matter (that check is taken out of the test copy only)."""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN))
REAL_REG = Path(os.environ.get('LOCALAPPDATA', '')) / 'cw_bo3_package' / 'installed_packages.txt'


def stamp(p):
    return (p.stat().st_mtime_ns, hashlib.md5(p.read_bytes()).hexdigest()) if p.is_file() else None


real_before = stamp(REAL_REG)
tmp = Path(tempfile.mkdtemp(prefix='pkg_wins_'))
LA = tmp / 'localappdata'
(LA / 'cw_bo3_package').mkdir(parents=True)
(LA / 'cw_bo3_package' / 'python_runtime.txt').write_text(sys.executable, encoding='utf8')
os.environ['LOCALAPPDATA'] = str(LA)          # this process too (material_conflicts keeps its GDT index there)
from cwbo3 import package, material_conflicts as mc  # noqa: E402

ok = bad = 0


def check(name, cond, detail=''):
    global ok, bad
    if cond:
        ok += 1
        print('ok  ', name)
    else:
        bad += 1
        print('BAD ', name, str(detail)[-2500:])


def gdt(entries):
    out = '{\n'
    for name, kind, fields in entries:
        out += '\t"%s" ( "%s.gdf" )\n\t{\n' % (name, kind) + ''.join('\t\t"%s" "%s"\n' % kv for kv in fields.items()) + '\t}\n'
    return out + '}\n'


def model_bin(materials):
    raw = b'HEAD'
    for i, m in enumerate(materials):
        raw += b'\x00\xa7' + bytes([i, 0]) + mc._padded(m)
    return raw


def write(root, rel, data):
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(data, str):
        p.write_text(data, encoding='utf8', newline='\n')
    else:
        p.write_bytes(data)
    return p


def make_bo3(where):
    bo3 = where
    write(bo3, 'BlackOps3.exe', b'fake')
    write(bo3, 'bin/converter_gdt_dirs_0.txt', 'source_data\n_custom\n')
    tpl = 'rex/templates/ZM Mod Level/'
    write(bo3, tpl + 'map_source/zm/template.map', 'iwmap 4\n// entity 0\n{\n"classname" "worldspawn"\n}\n')
    write(bo3, tpl + 'usermaps/template/zone_source/template.zone', '>mapname,template\n')
    write(bo3, tpl + 'usermaps/template/scripts/zm/template.gsc', 'function main()\n{\n\tzm_usermap::main();\n}\n')
    write(bo3, tpl + 'usermaps/template/scripts/zm/zm_usermap.gsc', 'function main()\n{\n\tlevel util::set_lighting_state( 1 );\n}\n')
    return bo3


def make_package(folder, name, cw_id, exported, files, gdt_entries, extra_gdts=()):
    pkg = folder / ('%s_bo3_package' % name)
    inst = pkg / 'installer'
    inst.mkdir(parents=True)
    (pkg / 'report').mkdir()          # every real package has one (rename writes into it)
    (pkg / 'report' / 'map_report.json').write_text('{}', encoding='utf8')
    ps1 = package.INSTALL_PS1
    busy = next(ln for ln in ps1.splitlines() if ln.startswith('$busy = Get-Process'))
    (inst / 'install.ps1').write_text(ps1.replace(busy, '$busy = $null'), encoding='utf8')
    shutil.copy2(PLUGIN / 'cwbo3' / 'material_conflicts.py', inst / 'material_conflicts.py')
    m = dict(name=name, kind='zm', template='ZM Mod Level', prefab='_prefabs/cold_war/%s/%s_cold_war.map' % (name, name), what='the Cold War map')
    (inst / 'map.json').write_text(json.dumps(dict(schema='cw-bo3-map-v2', cw_map_id=cw_id, exported=exported, maps=[m])), encoding='utf8')
    for rel, data in files.items():
        write(pkg / 'bo3', rel, data)
    write(pkg / 'bo3', 'source_data/cold_war/%s/%s.gdt' % (name, name), gdt(gdt_entries))
    for rel, ents in extra_gdts:
        write(pkg / 'bo3', rel, gdt(ents))
    write(pkg / 'bo3', 'map_source/_prefabs/cold_war/%s/%s_cold_war.map' % (name, name),
          'iwmap 4\n// entity 0\n{\n"classname" "worldspawn"\n}\n// entity 1\n{\n"classname" "script_model"\n"model" "mdl_a"\n}\n')
    return pkg


def install(pkg, bo3, *more):
    env = dict(os.environ, LOCALAPPDATA=str(LA), CWBO3_PLUGIN=str(PLUGIN))
    r = subprocess.run(['powershell', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', str(pkg / 'installer' / 'install.ps1'), '-Bo3', str(bo3), '-Yes', '-NoDatabase'] + list(more),
                       capture_output=True, text=True, timeout=600, env=env, errors='replace')
    return r.returncode, r.stdout + r.stderr


def read(p):
    return Path(p).read_text(encoding='utf8', errors='replace') if Path(p).is_file() else ''


TA = 'texture_assets/cold_war/zm_pw/'
ME = 'model_export/cold_war/zm_pw/'
BASE_ENTRIES = [
    ('img_a', 'image', {'baseImage': TA + 'a.png', 'semantic': 'diffuseMap'}),
    ('mtl_a', 'material', {'materialType': 'lit_advanced', 'colorMap': 'img_a'}),
    ('mdl_a', 'xmodel', {'filename': ME + 'mdl_a.xmodel_bin'}),
]
try:
    bo3 = make_bo3(tmp / 'bo3game')
    # ---------------------------------------------------------------- 1. first install (export A)
    pkg_a = make_package(tmp / 'exp_a', 'zm_pw', 'aaaa1111bbbb2222', '20261201_100000',
                         {TA + 'a.png': b'png a', TA + 'stale_old.png': b'only in A', TA + 'edited_by_user.png': b'A wrote this',
                          ME + 'mdl_a.xmodel_bin': b'*LZ4*' + b'\x00' * 4},
                         BASE_ENTRIES)
    mc.write_bin(pkg_a / 'bo3' / ME / 'mdl_a.xmodel_bin', model_bin(['mtl_a']))
    code, out = install(pkg_a, bo3)
    um = bo3 / 'usermaps' / 'zm_pw'
    mk = json.loads(read(um / 'cw_bo3_install.json') or '{}')
    check('1. first install ran (exit 0)', code == 0 and 'Exception' not in out, out)
    check('1. marker in usermaps\\zm_pw: map, Cold War map id, export id', mk.get('map') == 'zm_pw' and mk.get('cw_map_id') == 'aaaa1111bbbb2222' and mk.get('export_id') == '20261201_100000', mk)
    check('1. the file list with size and time beside it', 'texture_assets\\cold_war\\zm_pw\\stale_old.png|' in read(um / 'cw_bo3_installed_files.txt'))
    check('7. summary: a first install says so', 'SUMMARY' in out and 'first install of zm_pw' in out, out[-1500:])
    gsc = um / 'scripts' / 'zm' / 'zm_usermap.gsc'
    check('8. a map made now starts at set_lighting_state( 0 )', 'set_lighting_state( 0 )' in read(gsc), read(gsc))

    # the user worked on the map: an edit to a file the next export no longer has; the map file itself
    (bo3 / TA / 'edited_by_user.png').write_bytes(b'the user changed this')
    mapfile = bo3 / 'map_source' / 'zm' / 'zm_pw.map'
    mapfile.write_text(read(mapfile) + '// my own work\n', encoding='utf8')
    # 8. an existing usermaps that starts in State 2 again
    gsc.write_text(read(gsc).replace('set_lighting_state( 0 )', 'set_lighting_state( 1 )'), encoding='utf8')
    # another port that defines some of our names: one the same, one different, one whose picture is gone
    write(bo3, 'texture_assets/cold_war/zm_other/x.png', b'png x')
    write(bo3, 'source_data/cold_war/zm_other/zm_other.gdt', gdt([
        ('img_x', 'image', {'baseImage': 'texture_assets/cold_war/zm_other/x.png', 'semantic': 'diffuseMap'}),
        ('img_broken', 'image', {'baseImage': 'texture_assets/gone/nope.png', 'semantic': 'diffuseMap'}),
        ('mtl_shared', 'material', {'materialType': 'lit', 'colorMap': 'img_x'}),
    ]))
    # a leftover GDT of THIS map somewhere else (not one of our cold_war folders the update looks at): moved out, not renamed around
    write(bo3, '_custom/cold_war/zm_pw/zm_pw_hand_copy.gdt', gdt([('mtl_a', 'material', {'materialType': 'lit_transparent', 'colorMap': 'img_a'})]))

    # ---------------------------------------------------------------- 2. export B of the SAME Cold War map: an update
    entries_b = BASE_ENTRIES + [
        ('img_x', 'image', {'baseImage': TA + 'x.png', 'semantic': 'diffuseMap'}),
        ('img_broken', 'image', {'baseImage': TA + 'broken_ok.png', 'semantic': 'diffuseMap'}),
        ('mtl_shared', 'material', {'materialType': 'lit_advanced', 'colorMap': 'img_x'}),
        ('mtl_b', 'material', {'materialType': 'lit_advanced', 'colorMap': 'img_broken'}),
        ('img_nowhere', 'image', {'baseImage': TA + 'never_exported.png', 'semantic': 'diffuseMap'}),
    ]
    pkg_b = make_package(tmp / 'exp_b', 'zm_pw', 'aaaa1111bbbb2222', '20261210_090000',
                         {TA + 'a.png': b'png a', TA + 'x.png': b'png x', TA + 'broken_ok.png': b'png ok', TA + 'new.png': b'new in B',
                          ME + 'mdl_a.xmodel_bin': b''}, entries_b)
    mc.write_bin(pkg_b / 'bo3' / ME / 'mdl_a.xmodel_bin', model_bin(['mtl_a', 'mtl_shared']))
    code, out = install(pkg_b, bo3)
    ubs = sorted((pkg_b / 'installer').glob('update_backup_*'))
    inst_gdt = read(bo3 / 'source_data/cold_war/zm_pw/zm_pw.gdt')
    raw = mc.read_bin(bo3 / ME / 'mdl_a.xmodel_bin')
    check('2. update ran (exit 0)', code == 0 and 'Exception' not in out, out)
    check('2. said UPDATE and from which export', 'UPDATE: zm_pw is already installed' in out and '20261201_100000' in out, out[:3000])
    check('2. the stale file is out of Black Ops III', not (bo3 / TA / 'stale_old.png').exists())
    check('2. ... and in ONE update_backup_ folder', len(ubs) == 1 and (ubs[0] / 'files' / TA / 'stale_old.png').is_file(), ubs)
    check('2. a file changed since the old install wrote it is KEPT and listed', (bo3 / TA / 'edited_by_user.png').read_bytes() == b'the user changed this'
          and 'CHANGED since that install wrote them' in out and 'edited_by_user.png' in out, out[:3000])
    check('2. the user\'s .map file stays (with their work)', '// my own work' in read(mapfile))
    check('2. the new file arrived', (bo3 / TA / 'new.png').is_file())
    check('1. the marker now names export B', json.loads(read(um / 'cw_bo3_install.json') or '{}').get('export_id') == '20261210_090000')
    check('5. DIFFERS material -> map-own copy in our GDT', '\t"mtl_shared_zm_pw" (' in inst_gdt and '\t"mtl_shared" (' not in inst_gdt, inst_gdt)
    check('5. ... and our model file points at it', mc._padded('mtl_shared_zm_pw') in raw and mc._padded('mtl_shared') not in raw)
    check('5. picture whose other definition is broken -> map-own copy, our material points at it',
          '\t"img_broken_zm_pw" (' in inst_gdt and '"colorMap" "img_broken_zm_pw"' in inst_gdt, inst_gdt)
    check('5. the same definition elsewhere is shared (not renamed)', '\t"img_x" (' in inst_gdt and 'img_x_zm_pw' not in inst_gdt)
    check('5. other GDTs are never changed', '"mtl_shared" (' in read(bo3 / 'source_data/cold_war/zm_other/zm_other.gdt'))
    check('5. a leftover GDT of this same map is moved out, not renamed around', not (bo3 / '_custom/cold_war/zm_pw/zm_pw_hand_copy.gdt').exists()
          and list((pkg_b / 'installer' / 'package_wins').rglob('zm_pw_hand_copy.gdt')) and 'mtl_a_zm_pw' not in inst_gdt, inst_gdt)
    check('5. the record for undo (material_swaps.json, backups)', (pkg_b / 'installer' / 'material_swaps.json').is_file()
          and list((pkg_b / 'installer' / 'material_swaps' / 'models_before').rglob('mdl_a.xmodel_bin')))
    check('6. a picture in neither Black Ops III nor the package is listed loudly', 'MISSING PICTURE' in out and 'never_exported.png' in out, out[-3000:])
    for line in ('SUMMARY', 'updated from:', 'old files removed:', "names kept as this map's own copies: 2", 'pictures:', '!! SKIPPED: the asset database update'):
        check('7. summary line: %s' % line, line in out, out[-2500:])
    check('8. existing usermaps: set_lighting_state( 1 ) -> 0', 'set_lighting_state( 0 )' in read(gsc) and 'set_lighting_state( 1 )' not in read(gsc), read(gsc))
    check('8. ... said', 'the start State 2 -> State 1' in out, out[-3000:])

    # 6. picture check on its own: a picture missing in Black Ops III comes back from the package; a winning definition with a missing picture
    (bo3 / TA / 'x.png').unlink()
    write(bo3, 'source_data/cold_war/zm_third/zm_third.gdt', gdt([('img_z', 'image', {'baseImage': 'texture_assets/gone/z.png', 'semantic': 'diffuseMap'})]))
    write(bo3, 'texture_assets/cold_war/zm_third/keep.png', b'k')
    gp = bo3 / 'source_data/cold_war/zm_pw/zm_pw.gdt'
    gp.write_text(read(gp).replace('"colorMap" "img_a"', '"colorMap" "img_z"', 1), encoding='utf8')          # our material uses img_z, which we left out
    pg = pkg_b / 'bo3' / 'source_data/cold_war/zm_pw/zm_pw.gdt'
    t = read(pg)          # the package defines img_z too (the installer left it out of the installed GDT: already_defined.txt)
    t = t[:t.rstrip().rfind('}')] + '\t"img_z" ( "image.gdf" )\n\t{\n\t\t"baseImage" "%sa.png"\n\t\t"semantic" "diffuseMap"\n\t}\n}\n' % TA
    pg.write_text(t, encoding='utf8')
    (pkg_b / 'installer' / 'already_defined.txt').write_text('image img_z\n', encoding='utf8')
    r = subprocess.run([sys.executable, '-I', str(pkg_b / 'installer' / 'material_conflicts.py'), '--bo3', str(bo3), '--package', str(pkg_b), '--check-pictures'],
                       capture_output=True, text=True, errors='replace', env=dict(os.environ, LOCALAPPDATA=str(LA)))
    pc = json.loads(read(pkg_b / 'installer' / 'picture_check.json') or '{}')
    g2 = read(gp)
    check('6. a picture missing in Black Ops III is copied from the package', (bo3 / TA / 'x.png').is_file() and any('x.png' in c for c in pc.get('copied', [])), r.stdout[-1500:])
    check('6. a winning definition whose picture is missing -> this map\'s own copy, our material points at it',
          '\t"img_z_zm_pw" (' in g2 and '"colorMap" "img_z_zm_pw"' in g2 and pc.get('winner_broken_fixed'), r.stdout[-1500:] + g2)

    # ---------------------------------------------------------------- 2b. undo the update
    code, out = install(pkg_b, bo3, '-UndoUpdate')
    check('2b. -UndoUpdate ran', code == 0 and 'Exception' not in out, out)
    check('2b. the old install\'s stale file is back, the update\'s new file is gone', (bo3 / TA / 'stale_old.png').is_file() and not (bo3 / TA / 'new.png').exists(), out)
    check('2b. the old marker is back', json.loads(read(um / 'cw_bo3_install.json') or '{}').get('export_id') == '20261201_100000')

    # ---------------------------------------------------------------- 8. second run on the existing map: nothing changes
    code, out = install(pkg_b, bo3)
    before = read(gsc)
    code2, out2 = install(pkg_b, bo3)
    check('8. a second run changes nothing and says it already starts there', code2 == 0 and read(gsc) == before and 'already starts there' in out2, out2[-2500:])

    # ---------------------------------------------------------------- 4. ANOTHER Cold War map under the same name
    pkg_c = make_package(tmp / 'exp_c', 'zm_pw', 'cccc3333dddd4444', '20261210_120000', {TA + 'only_in_c.png': b'c', TA + 'a.png': b'c'}, BASE_ENTRIES)
    code, out = install(pkg_c, bo3)
    check('4. another Cold War map: stops (exit 6) before copying', code == 6 and 'STOPPED BEFORE COPYING ANYTHING' in out and not (bo3 / TA / 'only_in_c.png').exists(), out)
    check('4. it says which map has the name', 'aaaa1111bbbb2222' in out and 'cccc3333dddd4444' in out, out)
    code, out = install(pkg_c, bo3, '-NewName', 'zm_pw_c')
    newpkg = tmp / 'exp_c' / 'zm_pw_c_bo3_package'
    check('4. -NewName: the renamed package is made beside it (cw_bo3.py rename)', newpkg.is_dir() and (newpkg / 'installer' / 'install.ps1').is_file(), out[-3000:])
    check('4. ... and installed under the new name', (bo3 / 'usermaps' / 'zm_pw_c').is_dir() or 'Close these first' in out, out[-3000:])
    check('4. the first map is untouched', (bo3 / TA / 'a.png').read_bytes() == b'png a')

    # ---------------------------------------------------------------- 3. leftovers WITHOUT a marker (an install before markers)
    bo3b = make_bo3(tmp / 'bo3game_b')
    write(bo3b, 'source_data/cold_war/zm_pw/zm_pw_ancient.gdt', gdt([('mtl_old', 'material', {'materialType': 'lit'})]))
    write(bo3b, TA + 'ancient.png', b'old')
    write(bo3b, 'map_source/zm/zm_pw.map', 'iwmap 4\n// the user map\n')
    code, out = install(pkg_b, bo3b)
    check('3. leftovers without a marker are found and taken out', code == 0 and 'UPDATE: zm_pw is already installed' in out
          and not (bo3b / TA / 'ancient.png').exists() and not (bo3b / 'source_data/cold_war/zm_pw/zm_pw_ancient.gdt').exists(), out[:3000])
    check('3. the user\'s .map file stays', '// the user map' in read(bo3b / 'map_source/zm/zm_pw.map'))
finally:
    shutil.rmtree('\\\\?\\' + str(tmp), ignore_errors=True)

check('the real installed_packages.txt was not touched', stamp(REAL_REG) == real_before)
print('%d ok, %d bad' % (ok, bad))
sys.exit(1 if bad else 0)
