"""(2026-12-09) A map package is a STANDALONE hand-off (selfcontained.py) and handoff.py makes a clean copy to send.

The user: "the package greyhound produces for exported maps should also function as a standalone hand off ... so I can send it to anyone".
All in a temporary folder."""
import os
import sys
import tempfile
import types
from pathlib import Path

tmp = Path(tempfile.mkdtemp())
os.environ['LOCALAPPDATA'] = str(tmp / 'appdata')          # no real Black Ops III folder is looked up
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from cwbo3 import handoff, selfcontained  # noqa: E402

ok = bad = 0


def check(name, cond, detail=''):
    global ok, bad
    if cond:
        ok += 1
        print('ok  ', name)
    else:
        bad += 1
        print('BAD ', name, detail)


def gdt(entries):
    body = ''
    for name, kind, fields in entries:
        body += '\t"%s" ( "%s.gdf" )\n\t{\n%s\t}\n' % (name, kind, ''.join('\t\t"%s" "%s"\n' % kv for kv in fields))
    return '{\n' + body + '}\n'


pkg = tmp / 'mp_x_bo3_package'
b3 = pkg / 'bo3'
(b3 / 'source_data' / 'cold_war' / 'mp_x').mkdir(parents=True)
(b3 / 'texture_assets' / 'cold_war' / 'mp_x').mkdir(parents=True)
(b3 / 'texture_assets' / 'cold_war' / 'mp_x' / 'a.png').write_bytes(b'png')
mdir = b3 / 'model_export' / 'cold_war' / 'mp_x' / 'm'
mdir.mkdir(parents=True)
(mdir / 'LOD0.xmodel_bin').write_bytes(b'XMODEL_BIN' + b'\x00\xa7\x00\x00' + b'mat_a' + b'\x00' * 4 + b'Lambert')
entries = [('img_a', 'image', [('baseImage', 'texture_assets\\\\cold_war\\\\mp_x\\\\a.png')]),
           ('mat_a', 'material', [('materialType', 'lit'), ('colorMap', 'img_a')]),
           ('model_a', 'xmodel', [('filename', 'cold_war\\\\mp_x\\\\m\\\\LOD0.xmodel_bin')])]
g = b3 / 'source_data' / 'cold_war' / 'mp_x' / 'mp_x_models.gdt'
g.write_text(gdt(entries))
(pkg / 'install.bat').write_text('@echo off\n')
inst = pkg / 'installer'
(inst / 'material_swaps').mkdir(parents=True)
(inst / 'install.ps1').write_text('# installer\n')
(inst / 'map.json').write_text('{}')
for f in ('installed_files.txt', 'installed_into.txt', 'already_defined.txt', 'material_swaps.json', 'already_defined.txt.before_put_back_1'):
    (inst / f).write_text('C:\\\\Program Files (x86)\\\\x\n')
(inst / 'material_swaps' / 'x.gdt').write_text('{}')
(pkg / '_cwwork' / 'sounds').mkdir(parents=True)
(pkg / '_cwwork' / 'sounds' / 'w.json').write_text('{}')
(pkg / 'backup_20261209_1').mkdir()
(pkg / 'backup_20261209_1' / 'b.gdt').write_text('{}')

say = []
code, rep = selfcontained.check(pkg, None, say=say.append)
check('a package that defines all it uses is standalone', code == 0 and rep['not_defined_in_package'] == 0, '\n'.join(say))

# a picture the package uses but another port of this PC defines: a hole a receiver would have
bo3 = tmp / 'bo3'
(bo3 / 'source_data' / 'cold_war' / 'mp_other').mkdir(parents=True)
(bo3 / 'source_data' / 'cold_war' / 'mp_other' / 'o.gdt').write_text(gdt([('img_a', 'image', [('baseImage', 'x.png')])]))
g.write_text(gdt(entries[1:]))
say = []
code, rep = selfcontained.check(pkg, bo3, say=say.append)
check('a name only another port defines makes it NOT standalone', code == 1 and rep['defined_only_by_other_ports_here'] == 1
      and any('img_a' in s for s in say), '\n'.join(say))
g.write_text(gdt(entries))

say = []
o = types.SimpleNamespace(package=str(pkg), out=str(tmp / 'send' / 'mp_x_bo3_package'), zip=True)
code = handoff.run(o, say=say.append)
out = tmp / 'send' / 'mp_x_bo3_package'
check('handoff: copy made and standalone', code == 0 and (out / 'bo3').is_dir() and (out / 'installer' / 'install.ps1').is_file(), '\n'.join(say))
check('handoff: this PC\'s install records left out', not any((out / 'installer' / f).exists() for f in
      ('installed_files.txt', 'installed_into.txt', 'already_defined.txt', 'material_swaps.json', 'already_defined.txt.before_put_back_1'))
      and not (out / 'installer' / 'material_swaps').exists(), sorted(p.name for p in (out / 'installer').iterdir()))
check('handoff: work and backup folders left out', not (out / '_cwwork').exists() and not (out / 'backup_20261209_1').exists())
check('handoff: the package itself is unchanged', (inst / 'installed_files.txt').is_file() and (pkg / '_cwwork').is_dir())
check('handoff: the zip is written', (tmp / 'send' / 'mp_x_bo3_package.zip').is_file())
check('handoff: an existing copy is never overwritten', handoff.run(o, say=lambda s: None) == 2)

print('%d ok, %d bad' % (ok, bad))
sys.exit(1 if bad else 0)
