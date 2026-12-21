"""(2026-12-09) Uninstalling a package must not take definitions ANOTHER installed package USES without having recorded them.

Gas Station was exported while KGB and ICBM were installed: the asset database keeps the first definition, so Gas Station's package left out
253 pictures / materials they already defined, and recorded nothing (its already_defined.txt was empty). Uninstalling KGB + ICBM took them:
blocky effects and broken blends in game. uninstall.used_names() now reads what each remaining package uses (material picture slots,
materials inside model files) and the uninstall stops (exit 3) when any of it would be defined nowhere.
All in a temporary folder: the real Black Ops III folder and the real installed_packages.txt are never touched."""
import os
import sys
import tempfile
import types
from pathlib import Path

tmp = Path(tempfile.mkdtemp())
os.environ['LOCALAPPDATA'] = str(tmp / 'appdata')          # the installer's list of packages: a temporary one
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from cwbo3 import uninstall as U  # noqa: E402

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


bo3 = tmp / 'bo3'
(bo3 / 'source_data' / 'cold_war').mkdir(parents=True)
(bo3 / 'bin').mkdir()
(bo3 / 'bin' / 'converter_gdt_dirs_0.txt').write_text('source_data\n')
(bo3 / 'BlackOps3.exe').write_bytes(b'')          # how the uninstaller recognises a Black Ops III folder
pk = tmp / 'exports'
kgb = pk / 'mp_kgb_bo3_package'
gas = pk / 'mp_diesel_bo3_package'
# the package being removed defines the shared picture and the shared material
kgb_gdt = gdt([('cw_fx_shared_pic', 'image', [('baseImage', 'texture_assets\\\\cold_war\\\\mp_kgb\\\\fx\\\\shared.png')]),
               ('shared_mat', 'material', [('materialType', 'lit'), ('colorMap', 'cw_fx_shared_pic')]),
               ('kgb_only', 'image', [('baseImage', 'texture_assets\\\\cold_war\\\\mp_kgb\\\\x.png')])])
# the remaining package USES both but defines neither (left out at export, nothing recorded)
gas_gdt = gdt([('gas_fx_mat', 'material', [('materialType', 'effect'), ('colorMap', 'cw_fx_shared_pic')]),
               ('gas_model', 'xmodel', [('filename', 'cold_war\\\\mp_diesel\\\\m\\\\LOD0.xmodel_bin')])])
for p, rel, text in ((kgb, 'source_data/cold_war/mp_kgb/mp_kgb_models.gdt', kgb_gdt), (gas, 'source_data/cold_war/mp_diesel/mp_diesel_models.gdt', gas_gdt)):
    (p / 'bo3' / rel).parent.mkdir(parents=True, exist_ok=True)
    (p / 'bo3' / rel).write_text(text)
    (bo3 / rel).parent.mkdir(parents=True, exist_ok=True)
    (bo3 / rel).write_text(text)
    (p / 'installer').mkdir(parents=True, exist_ok=True)
    (p / 'installer' / 'installed_into.txt').write_text(str(bo3))
# Gas Station's model file names the shared material (XMODEL_BIN material record: 0x00a7, index, name, padding, "Lambert")
mb = bo3 / 'model_export' / 'cold_war' / 'mp_diesel' / 'm' / 'LOD0.xmodel_bin'
mb.parent.mkdir(parents=True)
mb.write_bytes(b'XMODEL_BIN....' + b'\x00\xa7\x00\x00' + b'shared_mat' + b'\x00' * 6 + b'Lambert' + b'....'
               # (2026-12-09, 6:20 pm) the type word is also "Phong" or "lambert" (colour-set copies, many converted models): 83 % on Gas Station
               + b'\x00\xa7\x01\x00' + b'phong_mat' + b'\x00' * 3 + b'Phong\x00\x00\x00color:'
               + b'\x00\xa7\x02\x00' + b'lower_mat' + b'\x00' * 3 + b'lambert\x00')

used = U.used_names(gas, bo3)
check('used_names: a material picture slot', 'cw_fx_shared_pic' in used, sorted(used))
check('used_names: a material inside a model file', 'shared_mat' in used, sorted(used))
check('used_names: "Phong" and "lambert" material records too (missed before 6:20 pm 12-09)', {'phong_mat', 'lower_mat'} <= used, sorted(used))
from cwbo3 import selfcontained as SC  # noqa: E402
found = {m.group(2).decode() for m in SC.BIN_MAT.finditer(mb.read_bytes())}
check('the hand-off check reads all three type words as well', found == {'shared_mat', 'phong_mat', 'lower_mat'}, found)
put, undefined, others = U.shared_plan([kgb.resolve()], bo3)
names = {k[1] for _, k in undefined}
check('the other installed package is seen', [o.name for o in others] == ['mp_diesel_bo3_package'], others)
check('what it uses and nobody else defines is flagged', {'cw_fx_shared_pic', 'shared_mat'} <= names, undefined)
check('what only the removed package uses is not', 'kgb_only' not in names, undefined)

lines = []
o = types.SimpleNamespace(packages=[str(kgb)], bo3=str(bo3), backup=str(tmp / 'backup'), apply=True, ask=False, keep_maps=True, keep_cache=True,
                          no_database=True, allow_undefined=False)
U.running = lambda: []          # no game or tool check in a test
code = U.run(o, say=lines.append)
text = '\n'.join(lines)
check('--apply stops with exit 3 and changes nothing', code == 3 and (bo3 / 'source_data/cold_war/mp_kgb/mp_kgb_models.gdt').is_file(), (code, text[-500:]))
check('it says why and what to do', 'WHY' in text and 'WHAT TO DO' in text and 'cw_fx_shared_pic' in text, text[-600:])
check('the real list of installed packages is not touched', str(U.REGISTRY).startswith(str(tmp)), U.REGISTRY)

print('%d ok, %d bad' % (ok, bad))
sys.exit(1 if bad else 0)
