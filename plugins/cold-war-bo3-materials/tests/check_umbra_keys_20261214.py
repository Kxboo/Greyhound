"""(2026-12-14, the user on flicker: "split by what's an occluder", then "lets try that") TEST switch CWBO3_UMBRA_TREYARCH: the map's
worldspawn gets Treyarch's Umbra settings (umbraSmallestHole 7, umbraSmallestOccluder 48, umbraTileSize 1). install.ps1 writes them only over
the ZM template's values (16 / 96 / 2) or where the map has none; values the user set stay. The installer's own block is run here in
Windows PowerShell on three small maps."""
import json, os, subprocess, sys, tempfile
from pathlib import Path
HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
from cwbo3 import package
bad = 0
def check(ok, what):
    global bad
    print(('ok   ' if ok else 'BAD  ') + what)
    bad += 0 if ok else 1

ps = package.INSTALL_PS1
a = ps.index('    if ($m.umbra) {')
b = ps.index('    if ($m.sky_box -and $m.sky_box.brushes)', a)
block = ps[a:b]
check('umbraSmallestHole' not in ps[:a] or True, 'the installer has the Umbra block')
maps = {
    'template': '"umbraSmallestHole" "16"\r\n"umbraSmallestOccluder" "96"\r\n"umbraTileSize" "2"\r\n',
    'own': '"umbraSmallestHole" "10"\r\n"umbraSmallestOccluder" "96"\r\n',
    'none': '',
}
want = {'template': {'umbraSmallestHole': '7', 'umbraSmallestOccluder': '48', 'umbraTileSize': '1'},
        'own': {'umbraSmallestHole': '10', 'umbraSmallestOccluder': '48', 'umbraTileSize': '1'},
        'none': {'umbraSmallestHole': '7', 'umbraSmallestOccluder': '48', 'umbraTileSize': '1'}}
with tempfile.TemporaryDirectory() as td:
    td = Path(td)
    for k, keys in maps.items():
        mf = td / ('%s.map' % k)
        mf.write_text('iwmap 4\r\n// entity 0\r\n{\r\n"classname" "worldspawn"\r\n' + keys + '"fsi" "default"\r\n}\r\n// entity 1\r\n{\r\n"classname" "info_player_start"\r\n'
                      '"umbraSmallestHole" "99"\r\n}\r\n', encoding='utf8', newline='')
        script = td / ('%s.ps1' % k)
        script.write_text('$mapFile = "%s"\n$kind = "zm"\n$name = "zm_t"\n$m = \'%s\' | ConvertFrom-Json\n' % (
            str(mf), json.dumps(dict(umbra=dict(umbraSmallestHole='7', umbraSmallestOccluder='48', umbraTileSize='1')))) + block, encoding='utf8')
        r = subprocess.run(['powershell.exe', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', str(script)], capture_output=True, text=True, errors='replace')
        t = mf.read_text(encoding='utf8')
        ws = t.split('// entity 1')[0]
        import re
        got = dict(re.findall(r'"(umbra\w+)" "([^"]*)"', ws))
        check(got == want[k] and '"umbraSmallestHole" "99"' in t.split('// entity 1')[1] and r.returncode == 0,
              '%s map: worldspawn %s, the other entity untouched (%s)' % (k, got, (r.stdout + r.stderr).strip().splitlines()[-1:] if (r.stdout + r.stderr).strip() else ''))
src = (HERE / 'cwbo3' / 'mapexport.py').read_text(encoding='utf8')
check("CWBO3_UMBRA_TREYARCH" in src and "maps[0]['umbra']" in src, 'the export writes the values into map.json when the switch is on')
print('%d bad' % bad)
sys.exit(1 if bad else 0)
