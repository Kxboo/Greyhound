"""2026-12-05: install.bat makes the map from the template chosen on the export card (map.json "template"), for ANY template:
  - the template's own sky box is recognised by comparing with the template's map (ZM Basic Level's reaches 16,640 units; the old rule only knew
    Mod Level's 2,080) and replaced by the package's;
  - a volume the template does not have (Basic: no volume_fpstool) is added, sized like the others;
  - a template this Black Ops III folder does not have -> the game's own Mod Level, said;
  - it says which template it makes the map from.
Runs the installer's own map functions (cut out of package.INSTALL_PS1) in the real PowerShell against a fake Black Ops III folder that holds
COPIES of the templates of this PC's Black Ops III (skipped, said, when that folder or a template is not here). Nothing of the real folder is written."""
import os as _os_la, tempfile as _tf_la          # (2026-12-10) the installer remembers the Black Ops III folder under LOCALAPPDATA: a test never writes the user's own
_os_la.environ['LOCALAPPDATA'] = _tf_la.mkdtemp(prefix='cw_test_localappdata_')
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cwbo3 import package, templates

real = templates.bo3_folder()
need = ('ZM Basic Level', 'ZM Mod Level')
if real is None or not all((real / 'rex' / 'templates' / t / 'map_source' / 'zm' / 'template.map').is_file() for t in need):
    print('SKIPPED: this PC has no Black Ops III folder with %s' % ' and '.join(need))
    sys.exit(0)

ps1 = package.INSTALL_PS1
start = ps1.index('function Get-SkySignatures')
m_new = re.search(r'(?m)^function New-OneMap\(\$m[^)]*\) \{', ps1)          # (2026-12-15) also with -IntoMode
end = ps1.index('\n}\n', m_new.start()) + 3
funcs = ps1[start:end]

SKY = '\n'.join('// brush %d\n{\n guid "{00000000-0000-0000-0000-00000000000%d}"\n( %d -1 -1 ) ( %d 1 -1 ) ( %d -1 1 ) sky 64 64 0 0 0 0 lightmap_gray 16384 16384 0 0 0 0\n'
                '( -1 -1 -1 ) ( -1 -1 1 ) ( -1 1 -1 ) sky 64 64 0 0 0 0 lightmap_gray 16384 16384 0 0 0 0\n}' % (i, i, 30000 + i, 30000 + i, 30000 + i) for i in range(6)) + '\n'
BRUSH = lambda x: '// brush 0\n{\n( %d 0 0 ) ( %d 1 0 ) ( %d 0 1 ) caulk 64 64 0 0 0 0 lightmap_gray 16384 16384 0 0 0 0\n}\n' % (x, x, x)
VOLS = {'volume_sun': dict(mins=[-100, -100, -100], maxs=[100, 100, 100], brush=BRUSH(111), keys=dict(grid_density='64')),
        'umbra_volume': dict(mins=[-90, -90, -90], maxs=[90, 90, 90], brush=BRUSH(222)),
        'volume_fpstool': dict(mins=[-80, -80, -80], maxs=[80, 80, 80], brush=BRUSH(333))}


def run(tmp, bo3, name, template):
    pkg = tmp / ('%s_bo3_package' % name)
    (pkg / 'installer').mkdir(parents=True)
    m = dict(name=name, kind='zm', template=template, prefab='_prefabs/%s/%s_cold_war.map' % (name, name),
             sky_box=dict(mins=[-30000, -30000, -5000], maxs=[30000, 30000, 9000], brushes=SKY, outside_by=[0, 0, 0]), volumes=VOLS)
    mj = pkg / 'installer' / 'map.json'
    mj.write_text(json.dumps(dict(maps=[m])), encoding='utf8')
    test = tmp / ('run_%s.ps1' % name)
    test.write_text('$ErrorActionPreference = "Stop"\n$Bo3 = "%s"\n$kit = "%s"\n$here = "%s"\n$DryRun = $false\n%s\n'
                    '$m = (Get-Content -LiteralPath "%s" -Raw | ConvertFrom-Json).maps[0]\nNew-OneMap $m\n' % (bo3, pkg / 'installer', pkg, funcs, mj), encoding='utf8')
    r = subprocess.run(['powershell', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', str(test)], capture_output=True, text=True, timeout=180)
    mapfile = bo3 / 'map_source' / 'zm' / ('%s.map' % name)
    return r, (mapfile.read_text(encoding='utf8') if mapfile.is_file() else '')


def classes(text):
    out = {}
    for c in re.findall(r'"classname" "([^"]+)"', text):
        out[c] = out.get(c, 0) + 1
    return out


tmp = Path(tempfile.mkdtemp(prefix='install_templates_'))
try:
    bo3 = tmp / 'bo3game'
    for t in need:
        shutil.copytree(real / 'rex' / 'templates' / t, bo3 / 'rex' / 'templates' / t)
    checks = []
    r, text = run(tmp, bo3, 'zm_tpl_basic', 'ZM Basic Level')
    out = r.stdout + r.stderr
    tpl_text = (bo3 / 'rex' / 'templates' / 'ZM Basic Level' / 'map_source' / 'zm' / 'template.map').read_text(encoding='utf8', errors='replace')
    tpl_sky_pts = set(re.findall(r'\( -?16640 ', tpl_text))
    c = classes(text)
    checks += [
        ('Basic: says the template it makes the map from', "from the map template 'ZM Basic Level'" in out),
        ("Basic: its 16,640-unit sky box is recognised and replaced", "Replaced the template's own sky box" in out and '( 30000 -1 -1 )' in text and not re.search(r'\( -?16640 ', text) and tpl_sky_pts),
        ('Basic: the missing volume_fpstool is ADDED', c.get('volume_fpstool') == 1 and 'volume_fpstool ADDED' in out and '( 333 0 0 )' in text),
        ('Basic: volume_sun sized', '( 111 0 0 )' in text and '"grid_density" "64"' in text),
        ('Basic: the prefab is placed', '_prefabs/zm_tpl_basic/zm_tpl_basic_cold_war.map' in text),
        ('Basic: no PowerShell error', r.returncode == 0 and 'Exception' not in r.stderr),
    ]
    r2, text2 = run(tmp, bo3, 'zm_tpl_missing', 'ZM Advanced Level')          # not copied into this fake folder
    out2 = r2.stdout + r2.stderr
    checks += [
        ('missing template: falls back to ZM Mod Level, said', "is not in this Black Ops III folder" in out2 and "from the map template 'ZM Mod Level'" in out2),
        ('missing template: the Mod Level sky box replaced, its own fps volume sized (not added twice)', '( 30000 -1 -1 )' in text2 and classes(text2).get('volume_fpstool') == 1 and '( 333 0 0 )' in text2),
    ]
    for n, ok in checks:
        print('%s %s' % ('ok  ' if ok else 'FAIL', n))
    if not all(ok for _, ok in checks):
        print('---- Basic run:\n' + out[-4000:])
        print('---- missing-template run:\n' + out2[-3000:])
        sys.exit(1)
    print('all ok')
finally:
    shutil.rmtree(tmp, ignore_errors=True)
