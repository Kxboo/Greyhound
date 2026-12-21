"""bo3_limits (2026-12-07): the limits of Black Ops III's tools are checked, mended where they can be, and stop the install where they cannot.
A small package with the problems the mp_icbm link met (a 91-character sound path, an effect cookie after its effect) and two that cannot be
mended (an alias name with a space, VolMin above VolMax). Runs on its own: python tests/check_bo3_limits.py"""
import json
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cwbo3 import audio, bo3_limits, mapexport, package          # noqa: E402

CRLF = chr(13) + chr(10)
BS = chr(92)
fails = 0


def ok(cond, what):
    global fails
    print(('ok   ' if cond else 'FAIL ') + what)
    fails += 0 if cond else 1


def make(p, bad_name=True):
    long_spec = BS.join(['cw', 'mp_test', 'amb', 'environment', 'industrial', 'dark_hall', 'amb_environment_int_dark_hall_deep_lsrs.wav'])
    ok_spec = BS.join(['cw', 'mp_test', 'amb', 'ok.wav'])
    for s in (long_spec, ok_spec):
        f = p / 'bo3' / 'sound_assets' / s.replace(BS, '/')
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(b'RIFF')
    a = p / 'bo3' / 'share' / 'raw' / 'sound' / 'aliases' / 'mp_test_cw.csv'
    a.parent.mkdir(parents=True, exist_ok=True)
    rows = ['Name,FileSpec,VolMin,VolMax', 'amb_dark_hall,%s,80,90' % long_spec, 'amb_dark_hall,%s,80,90' % long_spec]
    rows += ['amb ok,%s,95,90' % ok_spec] if bad_name else ['amb_ok,%s,80,90' % ok_spec]
    a.write_bytes((CRLF.join(rows) + CRLF).encode())
    g = p / 'bo3' / 'source_data' / 'cold_war' / 'mp_test' / 'mp_test_cw_fx_cookies.gdt'
    g.parent.mkdir(parents=True, exist_ok=True)
    g.write_text('{\n\t"cwfx_test_gobo" ( "light.gdf" )\n\t{\n\t}\n}\n', encoding='utf8')
    mj = p / 'installer' / 'map.json'
    mj.parent.mkdir(parents=True, exist_ok=True)
    zone = CRLF.join(['scriptparsetree,scripts/mp/mp_test_cw_script_fx.csc', 'fx,cold_war/mp_test/fx_1', 'lightdef,cwfx_test_gobo'])
    mj.write_text(json.dumps(dict(maps=[dict(name='mp_test', script_fx=dict(zone=zone))]), indent=1), encoding='utf8')
    (p / 'installer' / 'installed_files.txt').write_text('sound_assets' + BS + long_spec + CRLF, encoding='utf8')
    return long_spec


tmp = Path(tempfile.mkdtemp(prefix='bo3_limits_'))
try:
    p = tmp / 'bad'
    long_spec = make(p)
    probs = bo3_limits.check_package(p)
    rules = sorted(x['rule'] for x in probs)
    ok(rules == ['S1', 'S2', 'S2', 'S6', 'Z1'], 'the broken package: S1, S2 (two rows), S6, Z1 found (%s)' % rules)
    bo3_limits.fix_package(p, probs, say=lambda *_: None)
    left = sorted(x['rule'] for x in bo3_limits.check_package(p))
    ok(left == ['S1', 'S6'], 'after --fix only what cannot be mended is left (%s)' % left)
    text = (p / 'bo3' / 'share' / 'raw' / 'sound' / 'aliases' / 'mp_test_cw.csv').read_text(encoding='utf8')
    new = long_spec.replace(BS + 'dark_hall' + BS, BS)
    ok(text.count(new) == 2 and long_spec not in text, 'both alias rows point at the shorter path (%d characters)' % len(new))
    ok((p / 'bo3' / 'sound_assets' / new.replace(BS, '/')).is_file(), 'the sound file was moved there')
    ok(new in (p / 'installer' / 'installed_files.txt').read_text(encoding='utf8'), 'the install record names the new path')
    z = json.loads((p / 'installer' / 'map.json').read_text(encoding='utf8'))['maps'][0]['script_fx']['zone'].split(CRLF)
    ok(z.index('lightdef,cwfx_test_gobo') < z.index('fx,cold_war/mp_test/fx_1') and z.index('lightdef,cwfx_test_gobo') < z.index('scriptparsetree,scripts/mp/mp_test_cw_script_fx.csc'),
       'the cookie is in the zone lines before the effect and its script')
    ok(bo3_limits.main(['--package', str(p)]) == 2, 'exit 2 while problems are left')
    q = tmp / 'mendable'
    make(q, bad_name=False)
    ok(bo3_limits.main(['--package', str(q), '--fix']) == 0, 'a package with only mendable problems: --fix leaves it clean (exit 0)')
    used = set()
    for folder, short, uid in [('amb/environment/industrial/dark_hall', 'amb_environment_int_dark_hall_deep_lsrs', 'a1'), ('a/b', 'x' * 120, 'b2'),
                               ('amb/environment/industrial/dark_hall', 'amb_environment_int_dark_hall_deep_lsrs', 'c3')]:
        rel, _ = audio.file_rel('mp_a_rather_long_map_name', folder, short, uid, used)
        ok(len(rel) + 4 <= bo3_limits.FILESPEC_MAX, 'the exporter writes %d-character FileSpecs at most (%d: %s)' % (bo3_limits.FILESPEC_MAX, len(rel) + 4, rel[-40:]))
    ok(len(used) == 3, 'every exported path is unique')
    zl = mapexport.script_fx_script('mp_test', 'mp', ['cold_war/mp_test/fx_1'], ['cwfx_test_gobo'])[2].split(CRLF)
    ok(zl.index('lightdef,cwfx_test_gobo') < zl.index('fx,cold_war/mp_test/fx_1'), 'the export writes the cookie before the effects')
    ps = package.INSTALL_PS1
    ok(ps.index('bo3_limits.py') < ps.index('$files = @(Get-ChildItem'), 'install.ps1 runs the check BEFORE it lists what to copy')
    ok('exit 5' in ps[ps.index('bo3_limits.py'):ps.index('$files = @(Get-ChildItem')], 'install.ps1 stops when problems are left')
    ok(ps.index("$_ -like 'lightdef,*'") < ps.index("[regex]::Match($z, '(?m)^(?!>)" + chr(92) + "S')"), 'install.ps1 puts lightdef lines at the top of the zone (under its > header)')
    ok(zl.index('lightdef,cwfx_test_gobo') < zl.index('scriptparsetree,scripts/mp/mp_test_cw_script_fx.csc'), 'the cookie comes before the script that registers the effects')
finally:
    shutil.rmtree(tmp, ignore_errors=True)
print('PASS' if not fails else 'FAILED: %d' % fails)
sys.exit(1 if fails else 0)
