r"""(2026-12-15) install.bat -Into <map> (the user: "into maps that already exist in my black ops 3 radiant"). Runs the real install.ps1
(package.INSTALL_PS1, -Yes -NoDatabase) on a fake Cold War MP package and a fake map of the user's (zm_mine, Radiant's CRLF files) in a fake
Black Ops III folder (temporary folders only; its own LOCALAPPDATA):
  1. the assets go in as usual; the user's map gets ONE prefab entity, the Cold War scripts in ITS script folder (scripts\zm, moved from
     scripts\mp), their zone lines, #using lines and the sound alias entry; its worldspawn (sun, fog), rooms and minimap are NOT changed;
     no map of the package's own is made; installer\into_map_record.json + install_into_map.txt are written;
  2. a second install (what Repair does) finds the choice again and adds nothing twice;
  3. refusals before copying: a map that is not there, another map while installed into zm_mine, -Into ? without anyone to answer;
  4. uninstall takes out exactly what was added: the user's map, zone, scripts and sound zone are byte for byte as before; the map stays;
  5. Inject world aims at the user's compiled map (inject_world.into_map)."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN))
sys.path.insert(0, str(PLUGIN / 'cwbo3' / 'world_inject'))
tmp = Path(tempfile.mkdtemp(prefix='into_map_'))
LA = tmp / 'localappdata'
(LA / 'cw_bo3_package').mkdir(parents=True)
(LA / 'cw_bo3_package' / 'python_runtime.txt').write_text(sys.executable, encoding='utf8')
os.environ['LOCALAPPDATA'] = str(LA)
from cwbo3 import package  # noqa: E402
import inject_world  # noqa: E402

ok = bad = 0


def check(name, cond, detail=''):
    global ok, bad
    if cond:
        ok += 1
        print('ok  ', name)
    else:
        bad += 1
        print('BAD ', name, str(detail)[-2500:])


def write(root, rel, data):
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data if isinstance(data, bytes) else data.encode('utf8'))
    return p


def crlf(s):
    return s.replace('\n', '\r\n').encode('utf8')


def install(pkg, bo3, *more):
    env = dict(os.environ, LOCALAPPDATA=str(LA), CWBO3_PLUGIN=str(PLUGIN))
    r = subprocess.run(['powershell', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', str(pkg / 'installer' / 'install.ps1'), '-Bo3', str(bo3), '-Yes', '-NoDatabase'] + list(more),
                       capture_output=True, text=True, timeout=600, env=env, errors='replace')
    return r.returncode, r.stdout + r.stderr


def make_package(folder, name='mp_cwt'):
    pkg = folder / ('%s_bo3_package' % name)
    inst = pkg / 'installer'
    inst.mkdir(parents=True)
    (pkg / 'report').mkdir()
    (pkg / 'report' / 'map_report.json').write_text('{}', encoding='utf8')
    ps1 = package.INSTALL_PS1
    busy = next(ln for ln in ps1.splitlines() if ln.startswith('$busy = Get-Process'))
    (inst / 'install.ps1').write_text(ps1.replace(busy, '$busy = $null'), encoding='utf8')
    shutil.copy2(PLUGIN / 'cwbo3' / 'material_conflicts.py', inst / 'material_conflicts.py')
    m = dict(name=name, kind='mp', template='MP Mod Level', prefab='_prefabs/cold_war/%s/%s_cold_war.map' % (name, name), what='the Cold War map',
             script=dict(file='usermap_scripts/scripts/mp/%s_cw_groups.gsc' % name, to='scripts/mp/%s_cw_groups.gsc' % name,
                         using='#using scripts\\mp\\%s_cw_groups;' % name, zone='scriptparsetree,scripts/mp/%s_cw_groups.gsc' % name),
             script_fx=dict(file='usermap_scripts/scripts/mp/%s_cw_script_fx.csc' % name, to='scripts/mp/%s_cw_script_fx.csc' % name,
                            using='#using scripts\\mp\\%s_cw_script_fx;' % name,
                            zone='scriptparsetree,scripts/mp/%s_cw_script_fx.csc\r\nfx,cold_war/%s/fx_1' % (name, name), effects=1),
             sky=dict(ssi='cw_%s_state1' % name, skyboxmodel='cw_sky_%s' % name, fsi='cw_%s_fog_state1' % name, lutmaterial='luts_cw_%s' % name),
             sound=dict(alias_name='%s_cw' % name, alias_file='%s_cw.csv' % name, ambient_file='ambient_%s_cw.csv' % name, aliases=3),
             minimap=dict(material='compass_map_%s' % name, using='#using scripts\\shared\\compass;', call='compass::setupMiniMap( "compass_map_%s" );' % name,
                          zone='material,compass_map_%s' % name),
             northyaw=90, sky_box=dict(content_mins=[-500, -400, -50], content_maxs=[600, 700, 300]))
    (inst / 'map.json').write_text(json.dumps(dict(schema='cw-bo3-map-v2', cw_map_id='cccc3333dddd4444', exported='20261215_100000', maps=[m])), encoding='utf8')
    write(pkg, 'usermap_scripts/scripts/mp/%s_cw_groups.gsc' % name, '#namespace %s_cw_groups;\n' % name)
    write(pkg, 'usermap_scripts/scripts/mp/%s_cw_script_fx.csc' % name, '#namespace %s_cw_script_fx;\n' % name)
    write(pkg / 'bo3', 'texture_assets/cold_war/%s/a.png' % name, b'png')
    write(pkg / 'bo3', 'source_data/cold_war/%s/%s.gdt' % (name, name), '{\n\t"img_cwt" ( "image.gdf" )\n\t{\n\t\t"baseImage" "texture_assets/cold_war/%s/a.png"\n\t}\n}\n' % name)
    write(pkg / 'bo3', 'share/raw/sound/aliases/%s_cw.csv' % name, 'Name,FileSpec\n')
    write(pkg / 'bo3', 'map_source/_prefabs/cold_war/%s/%s_cold_war.map' % (name, name), 'iwmap 4\n// entity 0\n{\n"classname" "worldspawn"\n}\n')
    return pkg


MAP = crlf('iwmap 4\n// entity 0\n{\n"classname" "worldspawn"\n"ssi" "my_sun"\n"fsi" "my_fog"\n}\n// entity 1\n{\nguid "{11111111-2222-3333-4444-555555555555}"\n'
           '"classname" "info_player_start"\n"origin" "0 0 8"\n}\n')
ZONE = crlf('>mapname,zm_mine\nscriptparsetree,scripts/zm/zm_mine.gsc\nxmodel,my_model\n')
GSC = crlf('#using scripts\\zm\\_zm;\n\nfunction main()\n{\n\tload::main();\n}\n')
CSC = crlf('#using scripts\\zm\\_zm;\n\nfunction main()\n{\n}\n')
SZC = crlf('{\n\t"Type" : "ZONECONFIG",\n\t"Sources" : [\n\t\t{ "Type" : "ALIAS", "Name" : "user_aliases", "Filename" : "user.csv", "Specs" : [ ] }\n\t]\n}\n')
try:
    bo3 = tmp / 'bo3game'
    write(bo3, 'BlackOps3.exe', b'fake')
    write(bo3, 'bin/converter_gdt_dirs_0.txt', 'source_data\n_custom\n')
    um = bo3 / 'usermaps' / 'zm_mine'
    files = {'map_source/zm/zm_mine.map': MAP, 'usermaps/zm_mine/zone_source/zm_mine.zone': ZONE, 'usermaps/zm_mine/scripts/zm/zm_mine.gsc': GSC,
             'usermaps/zm_mine/scripts/zm/zm_mine.csc': CSC, 'usermaps/zm_mine/sound/zoneconfig/zm_mine.szc': SZC}
    for rel, data in files.items():
        write(bo3, rel, data)
    write(bo3, 'map_source/zm/zm_theirs.map', crlf('iwmap 4\n'))
    (bo3 / 'usermaps' / 'zm_theirs').mkdir(parents=True)
    pkg = make_package(tmp / 'exp')

    # 3. refusals before anything is copied
    code, out = install(pkg, bo3, '-Into', 'zm_nothere')
    check('3. a map that is not there: stopped before copying (exit 7)', code == 7 and 'STOPPED BEFORE COPYING' in out and not (bo3 / 'texture_assets' / 'cold_war').exists(), out[-1500:])
    code, out = install(pkg, bo3, '-Into', '?')
    check('3. -Into ? with nobody to answer: refused (exit 7), nothing copied', code == 7 and not (bo3 / 'texture_assets' / 'cold_war').exists(), out[-1500:])

    # 1. into zm_mine
    code, out = install(pkg, bo3, '-Into', 'zm_mine')
    mapt = (bo3 / 'map_source/zm/zm_mine.map').read_text(encoding='utf8')
    check('1. install into zm_mine ran (exit 0)', code == 0 and 'Exception' not in out, out[-3000:])
    check('1. the assets went in as usual (cold_war\\mp_cwt)', (bo3 / 'texture_assets/cold_war/mp_cwt/a.png').is_file() and (bo3 / 'source_data/cold_war/mp_cwt/mp_cwt.gdt').is_file())
    check('1. no map of the package\'s own was made', not (bo3 / 'map_source/mp/mp_cwt.map').exists() and not (bo3 / 'usermaps/mp_cwt').exists())
    check('1. your map got ONE prefab entity of the Cold War map, the rest of it is as it was',
          mapt.count('"model" "_prefabs/cold_war/mp_cwt/mp_cwt_cold_war.map"') == 1 and '"classname" "misc_prefab"' in mapt and (bo3 / 'map_source/zm/zm_mine.map').read_bytes().startswith(MAP)
          and b'"classname" "misc_prefab"\r\n' in (bo3 / 'map_source/zm/zm_mine.map').read_bytes(), mapt)
    check('1. its sun and fog stay its own (no ssi / fsi / lutmaterial / northyaw changes)',
          '"ssi" "my_sun"' in mapt and '"fsi" "my_fog"' in mapt and 'cw_mp_cwt' not in mapt and 'northyaw' not in mapt and 'lutmaterial' not in mapt, mapt)
    zone = (um / 'zone_source/zm_mine.zone').read_text(encoding='utf8')
    gsc = (um / 'scripts/zm/zm_mine.gsc').read_text(encoding='utf8')
    csc = (um / 'scripts/zm/zm_mine.csc').read_text(encoding='utf8')
    check('1. the Cold War scripts went into YOUR script folder (scripts\\zm)', (um / 'scripts/zm/mp_cwt_cw_groups.gsc').is_file() and (um / 'scripts/zm/mp_cwt_cw_script_fx.csc').is_file()
          and not (um / 'scripts/mp').exists())
    check('1. zone lines point at scripts/zm, the effect line too; no minimap line', 'scriptparsetree,scripts/zm/mp_cwt_cw_groups.gsc' in zone and 'scriptparsetree,scripts/zm/mp_cwt_cw_script_fx.csc' in zone
          and 'fx,cold_war/mp_cwt/fx_1' in zone and 'compass_map' not in zone and 'xmodel,my_model' in zone, zone)
    check('1. #using lines added to your gsc / csc (scripts\\zm\\...), no minimap call', gsc.startswith('#using scripts\\zm\\mp_cwt_cw_groups;') and 'compass' not in gsc
          and csc.startswith('#using scripts\\zm\\mp_cwt_cw_script_fx;'), gsc + csc)
    szc = (um / 'sound/zoneconfig/zm_mine.szc').read_text(encoding='utf8')
    check('1. the Cold War alias entry is in your sound zone, yours kept, no rooms (AMBIENT) added', '"Filename" : "mp_cwt_cw.csv"' in szc and 'user_aliases' in szc and 'AMBIENT' not in szc, szc)
    rec = json.loads((pkg / 'installer' / 'into_map_record.json').read_text(encoding='utf8'))
    check('1. the record: map, prefab guid, lines per file, the sound entry, the two script files',
          rec.get('map') == 'zm_mine' and rec.get('kind') == 'zm' and len(rec.get('prefab_guid', '')) == 36 and len(rec.get('szc_entries', [])) == 1
          and sorted(Path(f).name for f in rec.get('files', [])) == ['mp_cwt_cw_groups.gsc', 'mp_cwt_cw_script_fx.csc'] and len(rec.get('lines', {})) == 3, rec)
    check('1. the choice is kept for Repair (install_into_map.txt)', (pkg / 'installer' / 'install_into_map.txt').read_text(encoding='utf8').strip() == 'zm_mine')
    check('1. the window says what it left alone, and the sky box reach', 'Not changed in your map' in out and 'reaches x -500 .. 600' in out and 'INTO your map zm_mine' in out, out[-3000:])

    # 2. a second install (Repair runs install.bat the same way): nothing twice
    code, out = install(pkg, bo3)
    mapt2 = (bo3 / 'map_source/zm/zm_mine.map').read_text(encoding='utf8')
    zone2 = (um / 'zone_source/zm_mine.zone').read_text(encoding='utf8')
    rec2 = json.loads((pkg / 'installer' / 'into_map_record.json').read_text(encoding='utf8'))
    check('2. a second install finds the choice again (exit 0) and adds nothing twice',
          code == 0 and 'chosen earlier' in out and mapt2 == mapt and zone2 == zone and rec2.get('prefab_guid') == rec.get('prefab_guid')
          and rec2.get('lines') == rec.get('lines') and rec2.get('szc_entries') == rec.get('szc_entries'), out[-2000:])
    code, out = install(pkg, bo3, '-Into', 'zm_theirs')
    check('3. another map while installed into zm_mine: stopped (exit 7), zm_theirs untouched',
          code == 7 and 'uninstall.bat first' in out and (bo3 / 'map_source/zm/zm_theirs.map').read_bytes() == crlf('iwmap 4\n'), out[-1500:])

    # 5. Inject world aims at the user's compiled map
    check('5. Inject world: the compiled map is yours (into_map), the world prefab stays the Cold War map\'s',
          inject_world.into_map(pkg) == 'zm_mine' and inject_world.package_map(pkg) == 'mp_cwt')

    # 4. uninstall: exactly what was added comes out
    code, out = install(pkg, bo3, '-Uninstall')
    check('4. uninstall ran (exit 0)', code == 0 and 'Exception' not in out, out[-3000:])
    same = {rel: (bo3 / rel).read_bytes() == data for rel, data in files.items()}
    check('4. your map, zone, gsc, csc and sound zone are byte for byte as before', all(same.values()), same)
    check('4. the Cold War scripts are out of your map, your map stays', not (um / 'scripts/zm/mp_cwt_cw_groups.gsc').exists() and not (um / 'scripts/zm/mp_cwt_cw_script_fx.csc').exists()
          and (bo3 / 'map_source/zm/zm_mine.map').is_file() and um.is_dir())
    check('4. the record and the choice are put aside; the package shows as not installed',
          not (pkg / 'installer' / 'into_map_record.json').exists() and not (pkg / 'installer' / 'install_into_map.txt').exists()
          and not (pkg / 'installer' / 'installed_files.txt').exists())
    check('4. the assets came out', not (bo3 / 'texture_assets/cold_war/mp_cwt/a.png').exists())
finally:
    shutil.rmtree(tmp, ignore_errors=True)
print('%d ok, %d bad' % (ok, bad))
sys.exit(1 if bad else 0)
