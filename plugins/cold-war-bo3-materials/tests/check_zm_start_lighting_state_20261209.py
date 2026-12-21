"""2026-12-09 (user: "lighting state one must be the default lighting state for zm basic and advanced"): a zombies map install.bat makes from a
template starts in Radiant's lighting State 1 (script state 0), where the Cold War sun / sky / fog are written.
  - ZM Basic Level: its own zm_usermap.gsc called set_lighting_state( 1 ) (= State 2) -> 0; its power switch to State 3, for which the package
    wrote no sun (map.json sky.ssi_by_state), -> 0; a state the package DID write is kept.
  - ZM Advanced Level: already starts at 0 (kept); its power switch to State 3 -> 0 when the package has no State 3.
  - ZM Mod Level (no own zm_usermap.gsc: BO3's shared one starts State 2): the map's script gets set_lighting_state( 0 ) after zm_usermap::main();
Runs the installer's own functions (cut out of package.INSTALL_PS1) in PowerShell against a fake Black Ops III folder holding COPIES of this PC's
templates (skipped, said, when they are not here). Nothing of the real folder is written. Run: python tests/check_zm_start_lighting_state_20261209.py"""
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
from cwbo3 import package, templates  # noqa: E402

real = templates.bo3_folder()
need = ('ZM Basic Level', 'ZM Advanced Level', 'ZM Mod Level')
if real is None or not all((real / 'rex' / 'templates' / t / 'map_source' / 'zm' / 'template.map').is_file() for t in need):
    print('SKIPPED: this PC has no Black Ops III folder with %s' % ', '.join(need))
    sys.exit(0)

ps1 = package.INSTALL_PS1
start = ps1.index('function Get-SkySignatures')
m_new = re.search(r'(?m)^function New-OneMap\(\$m[^)]*\) \{', ps1)          # (2026-12-15) also with -IntoMode
end = ps1.index('\n}\n', m_new.start()) + 3
funcs = ps1[start:end]
ok = bad = 0


def check(name, cond, detail=''):
    global ok, bad
    if cond:
        ok += 1
        print('ok  ', name)
    else:
        bad += 1
        print('BAD ', name, str(detail)[-3000:])


def run(tmp, bo3, name, template, states):
    pkg = tmp / ('%s_bo3_package' % name)
    (pkg / 'installer').mkdir(parents=True)
    m = dict(name=name, kind='zm', template=template, prefab='_prefabs/%s/%s_cold_war.map' % (name, name),
             sky=dict(ssi='x_state1', ssi_by_state={str(s): 'x_state%d' % s for s in states}))
    mj = pkg / 'installer' / 'map.json'
    mj.write_text(json.dumps(dict(maps=[m])), encoding='utf8')
    test = tmp / ('run_%s.ps1' % name)
    test.write_text('$ErrorActionPreference = "Stop"\n$Bo3 = "%s"\n$kit = "%s"\n$here = "%s"\n$DryRun = $false\n%s\n'
                    '$m = (Get-Content -LiteralPath "%s" -Raw | ConvertFrom-Json).maps[0]\nNew-OneMap $m\n' % (bo3, pkg / 'installer', pkg, funcs, mj), encoding='utf8')
    r = subprocess.run(['powershell', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', str(test)], capture_output=True, text=True, timeout=180)
    return r, bo3 / 'usermaps' / name / 'scripts' / 'zm'


def calls(p):
    return [int(x) for x in re.findall(r'set_lighting_state\(\s*(\d+)\s*\)', p.read_text(encoding='utf8', errors='replace'))]


tmp = Path(tempfile.mkdtemp(prefix='zm_light_state_'))
try:
    bo3 = tmp / 'bo3game'
    for t in need:
        shutil.copytree(real / 'rex' / 'templates' / t, bo3 / 'rex' / 'templates' / t)
    tb = calls(bo3 / 'rex' / 'templates' / 'ZM Basic Level' / 'usermaps' / 'template' / 'scripts' / 'zm' / 'zm_usermap.gsc')
    check('Basic template itself starts at script state 1 (the reason for the fix)', tb and tb[0] == 1, tb)
    r, d = run(tmp, bo3, 'zm_tpl_basic', 'ZM Basic Level', [1])
    out = r.stdout + r.stderr
    c = calls(d / 'zm_usermap.gsc')
    check('Basic: no PowerShell error', r.returncode == 0 and 'Exception' not in r.stderr, out)
    check('Basic: starts at 0 (State 1)', c and c[0] == 0, c)
    check('Basic: power switch to State 3 (not written) -> 0', c and all(x == 0 for x in c), c)
    check('Basic: said', 'Lighting: the map starts in lighting State 1' in out and 'the start State 2 -> State 1' in out, out)
    check('Basic: the original kept as .before_cold_war', (d / 'zm_usermap.gsc.before_cold_war').is_file())
    check('Basic: the debug dvar switch untouched', 'set_lighting_state(Int(' in (d / 'zm_usermap.gsc').read_text(encoding='utf8'))
    r, d = run(tmp, bo3, 'zm_tpl_basic3', 'ZM Basic Level', [1, 3])
    c = calls(d / 'zm_usermap.gsc')
    check('Basic with a Cold War State 3: the switch to it is kept', c and c[0] == 0 and 2 in c, c)
    r, d = run(tmp, bo3, 'zm_tpl_adv', 'ZM Advanced Level', [1])
    out = r.stdout + r.stderr
    c = calls(d / 'zm_usermap.gsc')
    check('Advanced: no PowerShell error', r.returncode == 0 and 'Exception' not in r.stderr, out)
    check('Advanced: starts at 0, switch to State 3 -> 0', c and all(x == 0 for x in c), c)
    r, d = run(tmp, bo3, 'zm_tpl_mod', 'ZM Mod Level', [1])
    out = r.stdout + r.stderr
    g = (d / 'zm_tpl_mod.gsc').read_text(encoding='utf8')
    check('Mod Level: no PowerShell error', r.returncode == 0 and 'Exception' not in r.stderr, out)
    check('Mod Level: set_lighting_state( 0 ) right after zm_usermap::main();', re.search(r'zm_usermap::main\(\s*\);\s*\r?\n\s*level util::set_lighting_state\( 0 \);', g), g[:1500])
    check('Mod Level: util_shared is used', '#using scripts\\shared\\util_shared;' in g)
    check('Mod Level: no own zm_usermap.gsc made', not (d / 'zm_usermap.gsc').exists())
finally:
    shutil.rmtree(tmp, ignore_errors=True)
print('%d ok, %d bad' % (ok, bad))
sys.exit(1 if bad else 0)
