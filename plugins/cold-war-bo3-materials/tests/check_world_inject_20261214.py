"""World inject, one step (2026-12-14, mp_drive: the world as placed models flickered; drawn as world surfaces it did not).

Checks: inject_world.bat finds its script and Python like fix_materials.bat and names no folder of any PC; the package helper ships the bat and
the six scripts (none naming a folder of this PC); Repair (installer_refresh) gives a MAP package the bat, a model set none; the one-step
drop takes exactly the world pieces at 0 0 0 out of a compiled map's entity lump and keeps every other entity and lump byte for byte; the
Map Kit accepts the 'world' action; the export card is one picker with one button row and an Inject world button."""
import re
import struct
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'cwbo3' / 'world_inject'))
sys.path.append(str(Path(__file__).resolve().parent))          # the tests folder (python -I leaves it out)
from _card_text import card_text  # noqa: E402  (2026-12-21) the Map Kit's own export card
from cwbo3 import installer_refresh, package  # noqa: E402
import inject_world  # noqa: E402

fails = []


def ok(cond, what):
    print(('ok   ' if cond else 'FAIL ') + what)
    if not cond:
        fails.append(what)


DRIVE = re.compile(r'(?i)\b[a-z]:[\\/](?!/)')          # C:\ or D:/ ... (not "://")
bat = package.WORLD_INJECT_BAT
ok(bat.encode('ascii') and '\r\n' in bat and '\n' not in bat.replace('\r\n', ''), 'inject_world.bat is ASCII with CRLF lines')
ok('%~dp0' in bat and 'installer\\inject_world\\inject_world.py' in bat and 'python_runtime.txt' in bat and '--in-place' in bat and '--ask' not in bat,
   'the bat runs installer\\inject_world\\inject_world.py --in-place with the remembered Python, without a second YES (2026-12-21)')
ok(not DRIVE.search(bat), 'the bat names no folder of any PC')

files = dict(package.world_inject_files())
want = {'inject_world.bat'} | {'installer/inject_world/%s.py' % n for n in ('inject_world', 'inject_terrain', 'd3dbsp_draw', 'world_bins', 'terrain_sources', 'verify_d3dbsp')}
ok(set(files) == want, 'the package gets the bat and the six scripts: %s' % sorted(set(files) ^ want))
bad = [n for n, data in files.items() if n.endswith('.py') and re.search(rb'(?i)\b[a-z]:[\\/]+(users|superterrain)[\\/]', data)]          # a user profile or a checkout folder
ok(not bad, 'no script names a folder of this PC: %s' % bad)

with tempfile.TemporaryDirectory() as tmp:
    mp = Path(tmp) / 'mp_test_bo3_package'
    (mp / 'installer').mkdir(parents=True)
    (mp / 'install.bat').write_text('x')
    (mp / 'installer' / 'map.json').write_text('{"maps": [{"name": "mp_test"}]}')
    installer_refresh.refresh(mp, say=lambda *_: None)
    ok((mp / 'inject_world.bat').is_file() and (mp / 'installer' / 'inject_world' / 'inject_world.py').is_file(), 'Repair gives a map package inject_world.bat')
    ok(inject_world.package_map(mp) == 'mp_test', 'the bat reads the map name from installer\\map.json')
    gal = Path(tmp) / 'set_bo3_package'
    gal.mkdir()
    (gal / 'install.bat').write_text('x')
    installer_refresh.refresh(gal, say=lambda *_: None)
    ok(not (gal / 'inject_world.bat').exists(), 'a model set (no map.json) gets no inject_world.bat')


def bsp(lumps):
    """a tiny compiled map: IBSP 95, the lump directory, every lump padded to 4 bytes"""
    order = list(lumps)
    head = struct.pack('<4sII', b'IBSP', 95, len(order)) + b''.join(struct.pack('<II', k, len(lumps[k])) for k in order)
    return head + b''.join(lumps[k] + bytes((-len(lumps[k])) % 4) for k in order)


ents = (b'{\n"classname" "worldspawn"\n}\n'
        b'{\n"classname" "misc_model"\n"model" "mp_test_world_x0_y0"\n"origin" "0 0 0"\n}\n'
        b'{\n"classname" "misc_model"\n"model" "mp_test_world_x1_y0"\n"origin" "0 0 0"\n}\n'
        b'{\n"classname" "misc_model"\n"model" "mp_test_world_bm1"\n"origin" "-580 -315 90"\n}\n'
        b'{\n"classname" "misc_model"\n"model" "p9_crate"\n"origin" "10 20 0"\n}\n')
raw = bsp({0: b'MATS', 34: ents + b'\x00', 7: b'other lump'})
new, dropped, total = inject_world.drop_world(raw, {'mp_test_world_x0_y0', 'mp_test_world_x1_y0', 'mp_test_world_bm1'})
B = inject_world.IT.Bsp(new)
left = B.lumps[34].decode('latin-1')
ok(dropped == 2 and total == 5, 'the two world pieces at 0 0 0 dropped (%d of %d entities)' % (dropped, total))
ok('mp_test_world_bm1' in left and 'p9_crate' in left and 'worldspawn' in left and 'x0_y0' not in left, 'the brush-model piece, the prop and worldspawn stay')
ok(B.lumps[0] == b'MATS' and B.lumps[7] == b'other lump', 'every other lump byte-identical')
again, d2, _t = inject_world.drop_world(new, {'mp_test_world_x0_y0', 'mp_test_world_x1_y0'})
ok(d2 == 0, 'a second run finds no world pieces (the one-step mode then stops: already injected)')

mk = ROOT.parent / 'cold-war-mapkit' / 'mapkit_core' / 'bo3map.py'
if mk.is_file():
    t = mk.read_text(encoding='utf8', errors='replace')
    ok("'repair', 'world', 'collision'" in t and "'inject-world'" in t, 'the Map Kit runs the world action (cw_bo3.py inject-world)')
    ok("action == 'collision'" in t and "'inject_collision.bat'" in t and "e['collision'] = " in t,
       'the Map Kit runs a package\'s own inject_collision.bat and marks which packages have one')
cli = (ROOT / 'cw_bo3.py').read_text(encoding='utf8')
ok("add_parser('inject-world'" in cli and 'write_world_inject(pkg)' in cli, 'cw_bo3.py inject-world brings the bat into the package first')
u = card_text()
if u:
    ok('class="exp-pick"' in u and 'openExportMenu' in u and 'more.push(["Inject world"' in u and 'pkgAction("world", e)' in u,
       'Your exports: one picker, one button row, Inject world under More')
    ok('more.push(["Inject collision"' in u and 'pkgAction("collision", e)' in u and 'e.collision' in u,
       'Inject collision under More, only for packages that carry collision')

print('\n%d checks failed' % len(fails) if fails else '\nall checks passed')
sys.exit(1 if fails else 0)
