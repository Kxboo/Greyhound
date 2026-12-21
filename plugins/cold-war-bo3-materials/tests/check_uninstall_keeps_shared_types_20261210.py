r"""(2026-12-10) An uninstall keeps the shared Cold War material types while another Cold War map is installed.

The zm_moscow uninstall deleted 60 files zm_nuke_c needed (share\raw\shaders_stable\lib\silver_cw_*, cw_decal_reveal*, cw_lit_extra ...):
zm_nuke_c's package had been moved to another drive, so the uninstaller did not count it as installed. Now both uninstalls (cw_bo3.py
uninstall, install.bat -Uninstall) keep share\raw\shaders_stable* / techsetdefs_stable* while any other map has folders under
map_source\_prefabs\cold_war\ or source_data\cold_war\. Here: a fake Black Ops III folder with two maps, the uninstall of one
(cw_bo3.py, --apply) -> its own files go, the shared type files stay, the other map's files stay; with no other map the type files go.
    <Greyhound>\tools\runtime\python.exe -I tests\check_uninstall_keeps_shared_types_20261210.py
"""
import shutil
import sys
import tempfile
import types
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN))
from cwbo3 import package, uninstall as U          # noqa: E402

ok = bad = 0


def check(what, cond, detail=''):
    global ok, bad
    print(('ok   ' if cond else 'BAD  ') + what + ('' if cond else '   ' + str(detail)[:300]))
    ok, bad = ok + bool(cond), bad + (not cond)


SHARED = ['share/raw/shaders_stable/lib/silver_cw_lib_globals.hlsl', 'share/raw/techsetdefs_stable/decal/cw_decal_reveal.techsetdef',
          'share/raw/shaders_stable_toolsgfx/cw_lit_extra.hlsl']
OWN = ['source_data/cold_war/zm_a/zm_a_models.gdt', 'map_source/_prefabs/cold_war/zm_a/zm_a.map', 'texture_assets/cold_war/zm_a/x.png']


def setup(tmp, with_other):
    bo3, pkg = tmp / 'bo3', tmp / 'zm_a_bo3_package'
    for rel in SHARED + OWN:
        for root in (bo3, pkg / 'bo3'):
            p = root / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text('same', encoding='utf8')
    if with_other:
        o = bo3 / 'map_source' / '_prefabs' / 'cold_war' / 'zm_b' / 'zm_b.map'
        o.parent.mkdir(parents=True, exist_ok=True)
        o.write_text('other map', encoding='utf8')
    (bo3 / 'gdtdb').mkdir(parents=True, exist_ok=True)
    (bo3 / 'BlackOps3.exe').write_bytes(b'')
    return bo3, pkg


U.running = lambda: []          # a fake Black Ops III folder: the user's open Radiant must not stop the test
tmp = Path(tempfile.mkdtemp(prefix='cw_uninst_types_'))
try:
    check('a shared type file is recognised', U.shared_type_file(Path('share/raw/shaders_stable/lib/silver_cw_lib_globals.hlsl')))
    check('a map file is not a shared type file', not U.shared_type_file(Path('source_data/cold_war/zm_a/zm_a_models.gdt')))
    for with_other in (True, False):
        t = tmp / ('other' if with_other else 'alone')
        bo3, pkg = setup(t, with_other)
        others = U.other_cw_maps([pkg], bo3)
        check('other Cold War maps found %s' % ('(zm_b)' if with_other else '(none)'), others == (['zm_b'] if with_other else []), others)
        o = types.SimpleNamespace(packages=[str(pkg)], bo3=str(bo3), backup=str(t / 'backup'), keep_maps=True, keep_cache=True, no_database=True,
                                  apply=True, ask=False, allow_undefined=False,
                                  allow_missing_packages=True)          # (2026-12-12) zm_b has no package in this test: what it borrowed is not checked here
        said = []
        try:
            U.run(o, say=said.append)
        except SystemExit:
            pass
        kept = all((bo3 / r).is_file() for r in SHARED)
        gone = not any((bo3 / r).is_file() for r in OWN)
        if with_other:
            check('with another map installed: the shared type files STAY', kept, [r for r in SHARED if not (bo3 / r).is_file()])
            check('   and say so', any('KEPT' in x for x in said), said[-6:])
            check('   the other map is untouched', (bo3 / 'map_source/_prefabs/cold_war/zm_b/zm_b.map').is_file())
        else:
            check('the last Cold War map: the shared type files go too', not any((bo3 / r).is_file() for r in SHARED))
        check('   its own files go (%s)' % ('with other' if with_other else 'alone'), gone, [r for r in OWN if (bo3 / r).is_file()])
    ps = package.INSTALL_PS1
    check('install.bat -Uninstall has the same rule', '$otherCw' in ps and "share\\\\raw\\\\(shaders_stable|techsetdefs_stable)" in ps and 'KEPT {0:N0} shared material-type files' in ps)
finally:
    shutil.rmtree(tmp, ignore_errors=True)
print('%d ok, %d bad' % (ok, bad))
sys.exit(1 if bad else 0)
