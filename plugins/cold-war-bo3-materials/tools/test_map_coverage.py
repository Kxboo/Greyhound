"""Whole-map export: every placement is in the map, or the export says how many are not. Needs no game and no Greyhound.

    python tools/test_map_coverage.py

The case that went wrong on 2026-11-26: 47 of 512 placed models did not come from the running game and their 323 placements were left out
of the map with one line among forty others. What is checked here, on a made-up map of three models:
  1. a model the game did not give is taken from an earlier exported set (also one that set renamed to <name>_cw), with its material,
     picture and files, and is placed;
  2. a model nothing has is counted: exit code 2, the INCOMPLETE headline as the last line, missing_placements.txt, map.json, the report;
  3. with every model there, exit code 0, the COMPLETE headline, no missing_placements.txt;
  4. when the models step made nothing at all, the placements are still counted (they used to vanish without a word);
  5. one name, one definition inside the package, and the copies left out are listed by name;
  6. the two routes together: what no earlier set has is exported from the game's files by the offline toolkit (a stand-in here) and placed.
"""
import json
import os
import re
import shutil
import sys
import tempfile
from argparse import Namespace
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN))
from cwbo3 import convert, mapexport          # noqa: E402

FAILED = []


def check(what, ok, detail=''):
    print('%s  %s%s' % ('ok  ' if ok else 'FAIL', what, '' if ok else '   <- ' + str(detail)[:300]))
    if not ok:
        FAILED.append(what)


def entry(name, kind, **kv):
    return '\t"%s" ( "%s.gdf" )\n\t{\n%s\t}\n' % (name, kind, ''.join('\t\t"%s" "%s"\n' % x for x in kv.items()))


def make_set(root, set_name, models, renamed=()):
    """a small exported set: model -> (material, picture)"""
    text, rows = '{\n', []
    for model, (mat, img) in models.items():
        (root / 'model_export' / set_name / model).mkdir(parents=True)
        (root / 'model_export' / set_name / model / (model + '_LOD0.XMODEL_BIN')).write_bytes(b'bin ' + model.encode())
        (root / 'texture_assets' / set_name).mkdir(parents=True, exist_ok=True)
        (root / 'texture_assets' / set_name / (img + '.png')).write_bytes(b'png ' + img.encode())
        text += entry(model, 'xmodel', filename='%s\\\\%s\\\\%s_LOD0.XMODEL_BIN' % (set_name, model, model), type='rigid')
        text += entry(mat, 'material', materialType='lit', colorMap=img)
        text += entry(img, 'image', baseImage='texture_assets/%s/%s.png' % (set_name, img), type='image')
        rows.append(dict(model=model, materials=[mat]))
    (root / 'source_data').mkdir(parents=True, exist_ok=True)
    (root / 'source_data' / (set_name + '_gallery.gdt')).write_bytes((text + '}\n').replace('\n', '\r\n').encode())
    (root / 'gallery_report.json').write_text(json.dumps(dict(models=rows, renamed_to_avoid_existing_assets=[['xmodel', a, b] for a, b in renamed])), encoding='utf8')


def make_live_part(out, name, written, shared_material=None):
    """what the models step leaves behind when it worked: its package and its report"""
    sn = name + '_models'
    pd = out / 'parts' / 'models'
    pkg = pd / (sn + '_bo3_package')
    text = '{\n'
    for m in written:
        (pkg / 'bo3' / 'model_export' / sn / m).mkdir(parents=True)
        (pkg / 'bo3' / 'model_export' / sn / m / (m + '_LOD0.XMODEL_BIN')).write_bytes(b'bin')
        text += entry(m, 'xmodel', filename='%s\\\\%s\\\\%s_LOD0.XMODEL_BIN' % (sn, m, m), type='rigid')
    if shared_material:
        text += entry(shared_material, 'material', materialType='lit', colorMap='$white_diffuse')
    (pkg / 'bo3' / 'source_data').mkdir(parents=True)
    (pkg / 'bo3' / 'source_data' / (sn + '.gdt')).write_bytes((text + '}\n').replace('\n', '\r\n').encode())
    (pd / sn).mkdir(parents=True)
    (pd / sn / 'material_report.json').write_text(json.dumps(dict(model_report=[dict(name=m, bo3=m, status='written') for m in written])), encoding='utf8')


def run_map(out, cache, fill):
    lines = []
    o = Namespace(name='zm_covertest', cache=str(cache), out=str(out), parts='models', greyhound=None, force=False, zip=False, gallery=False, gallery_only=False,
                  fill_from=[str(f) for f in fill])
    code = mapexport.run(o, convert, lines.append)
    return code, lines, out / 'zm_covertest_bo3_package'


def main():
    tmp = Path(tempfile.mkdtemp(prefix='cwbo3_cover_'))
    os.environ['CWBO3_OFFLINE_SETS'] = str(tmp / 'no_standing_sets')          # this PC's own sets stay out of the test
    (tmp / 'no_standing_sets').mkdir()
    os.environ['CWBO3_CW_TOOLKIT'] = str(tmp / 'no_toolkit')          # and this PC's offline toolkit is not started by the test
    try:
        cache = tmp / 'cache'
        (cache / 'source').mkdir(parents=True)
        names = ['model_live', 'model_offline', 'model_stock_name', 'model_nowhere']
        row = lambda i, x: [i, x, 0.0, 0.0, 0.0, 0.0, 0.0, 1.0, 1.0, 0, 0]
        rows = dict(static=[row(0, 0), row(1, 64), row(1, 128), row(2, 192), row(3, 256), row(3, 320)], entity=[], dynamic=[])
        (cache / 'source' / 'instances.json').write_text(json.dumps(dict(names=names, rows=rows)), encoding='utf8')
        sets = tmp / 'sets'
        make_set(sets / 'set_a', 'set_a', {'model_offline': ('mtl_shared', 'i_offline_c'), 'model_stock_name_cw': ('mtl_stock', 'i_stock_c')},
                 renamed=[('model_stock_name', 'model_stock_name_cw')])

        # 1 + 2 + 5: the game gave one model of four, a set has two more (one under another name), nothing has the fourth
        out = tmp / 'run1'
        make_live_part(out, 'zm_covertest', ['model_live'], shared_material='mtl_shared')
        code, lines, pkg = run_map(out, cache, [sets])
        prefab = (pkg / 'bo3' / 'map_source' / '_prefabs' / 'zm_covertest' / 'zm_covertest_cold_war.map').read_text(encoding='utf8')
        placed = re.findall(r'"model" "([^"]+)"', prefab)
        check('a model the game did not give is placed from an earlier set', placed.count('model_offline') == 2, placed)
        check('a model the set renamed (<name>_cw) is found and placed under that name', placed.count('model_stock_name_cw') == 1, placed)
        check('its model file and picture are in the package', (pkg / 'bo3' / 'model_export' / 'set_a' / 'model_offline' / 'model_offline_LOD0.XMODEL_BIN').is_file()
              and (pkg / 'bo3' / 'texture_assets' / 'set_a' / 'i_offline_c.png').is_file())
        check('exit code 2 when placements are missing', code == 2, code)
        check('the last line is the INCOMPLETE headline with the numbers', lines[-1].startswith('INCOMPLETE: 2 of 6 placements'), lines[-1])
        mp = pkg / 'missing_placements.txt'
        check('missing_placements.txt names the model and how often it is placed', mp.is_file() and re.search(r'\b2\s+model_nowhere\b', mp.read_text(encoding='utf8')) is not None)
        mj = json.loads((pkg / 'map.json').read_text(encoding='utf8'))
        check('map.json carries the count', mj.get('placements') == dict(written=4, missing=2, models_missing=1), mj.get('placements'))
        rep = json.loads((pkg / 'report' / 'map_report.json').read_text(encoding='utf8'))
        check('the report carries the count and the reason', rep.get('placements_missing') == 2 and rep['missing_models'][0]['model'] == 'model_nowhere' and rep['missing_models'][0]['why'], rep.get('missing_models'))
        check('READ ME starts with the headline', (pkg / 'READ ME.txt').read_text(encoding='utf8').startswith('!! INCOMPLETE'))
        seen = {}
        for g in (pkg / 'bo3' / 'source_data').glob('*.gdt'):
            for n, k in re.findall(r'^\t"([^"\n]+)" \( "(\w+)\.gdf" \)', g.read_text(encoding='utf8'), re.M):
                seen.setdefault((k, n.lower()), []).append(g.name)
        dup = {k: v for k, v in seen.items() if len(v) > 1}
        check('one name, one definition (the material both had is defined once)', not dup and ('material', 'mtl_shared') in seen, dup)
        check('the offline exporter is not started when the toolkit is not set up, and the report says so', any('offline map toolkit is not set up' in str(x.get('why')) for x in rep['not_exportable_yet']))

        # 3: every model there
        make_set(sets / 'set_b', 'set_b', {'model_nowhere': ('mtl_n', 'i_n_c')})
        out = tmp / 'run2'
        make_live_part(out, 'zm_covertest', ['model_live'])
        code, lines, pkg = run_map(out, cache, [sets])
        check('exit code 0 when every placement is in the map', code == 0, code)
        check('the last line is the COMPLETE headline', lines[-1].startswith('COMPLETE: all 6 placements'), lines[-1])
        check('how long each part took is said before the last line, and is in the report', lines[-2].startswith('TIME: models ') and 'in all for this run' in lines[-2]
              and 'models' in json.loads((pkg / 'report' / 'map_report.json').read_text(encoding='utf8')).get('seconds_by_part', {}), lines[-2])
        check('no missing_placements.txt then', not (pkg / 'missing_placements.txt').exists())

        # 6: the two routes together. A stand-in for the toolkit's tools/export_models.py writes a set the way the offline exporter does
        # (one model under the name <name>_cw, as when Black Ops 3 has a model of that name) and says so in its last line.
        tk = tmp / 'toolkit'
        (tk / 'tools').mkdir(parents=True)
        (tk / 'tools' / 'export_models.py').write_text('''import json, sys
from pathlib import Path
sys.path.insert(0, %r)
import test_map_coverage as T
set_name, names = sys.argv[1], json.loads(Path(sys.argv[2]).read_text(encoding='utf8'))
root = Path(%r) / set_name
T.make_set(root, set_name, {'model_nowhere_cw': ('mtl_now', 'i_now_c')}, renamed=[('model_nowhere', 'model_nowhere_cw')])
print(json.dumps(dict(set=set_name, set_folder=str(root), asked=len(names), written=['model_nowhere_cw'], renamed={'model_nowhere': 'model_nowhere_cw'},
                      not_written=[n for n in names if n != 'model_nowhere'], not_usable={}, seconds=0)))
''' % (str(Path(__file__).resolve().parent), str(tmp / 'stage')), encoding='utf8')
        os.environ['CWBO3_CW_TOOLKIT'] = str(tk)
        out = tmp / 'run4'
        make_live_part(out, 'zm_covertest', ['model_live'])
        code, lines, pkg = run_map(out, cache, [sets / 'set_a'])
        prefab = (pkg / 'bo3' / 'map_source' / '_prefabs' / 'zm_covertest' / 'zm_covertest_cold_war.map').read_text(encoding='utf8')
        placed = re.findall(r'"model" "([^"]+)"', prefab)
        rep4 = json.loads((pkg / 'report' / 'map_report.json').read_text(encoding='utf8'))
        check('a model no earlier set has is exported offline during the map export and placed', placed.count('model_nowhere_cw') == 2 and code == 0 and lines[-1].startswith('COMPLETE'), (code, placed, lines[-1]))
        check('the report says which models were exported offline for this map', rep4.get('models_exported_offline_for_this_map') == ['model_nowhere'], rep4.get('models_exported_offline_for_this_map'))
        os.environ['CWBO3_CW_TOOLKIT'] = str(tmp / 'no_toolkit')

        # 4: the models step made nothing, and there is no set to fill from
        out = tmp / 'run3'
        (out / 'parts' / 'models' / 'zm_covertest_models_bo3_package' / 'bo3').mkdir(parents=True)          # "already made", with nothing in it
        code, lines, pkg = run_map(out, cache, [])
        check('nothing from the game and nothing to fill from: all placements counted as missing', code == 2 and lines[-1].startswith('INCOMPLETE: 6 of 6 placements'), (code, lines[-1]))

        # 6: a whole part made nothing (the terrain reader gave up): it is said in the last line, a file, map.json and the read-me
        out = tmp / 'run5'
        make_live_part(out, 'zm_covertest', names)
        real_terrain = mapexport.terrain.run

        def no_terrain(o, package, say):
            say('   reading the terrain')
            say('   terrain grid not readable on this map (MemoryError)')
        mapexport.terrain.run = no_terrain
        try:
            lines = []
            code = mapexport.run(Namespace(name='zm_covertest', cache=str(cache), out=str(out), parts='models,terrain', greyhound=None, force=False, zip=False, gallery=False,
                                           gallery_only=False, fill_from=[]), convert, lines.append)
        finally:
            mapexport.terrain.run = real_terrain
        pkg = out / 'zm_covertest_bo3_package'
        check('a part that made nothing: exit code 2 and the last line says which part', code == 2 and 'NOT MADE' in lines[-1] and 'terrain' in lines[-1].lower(), (code, lines[-1]))
        check('the line of the part gives its own reason', any(x.startswith('!! THE TERRAIN PART WAS NOT MADE') and 'not readable' in x for x in lines), [x for x in lines if 'NOT MADE' in x])
        mp = pkg / 'missing_parts.txt'
        check('missing_parts.txt names the part and the reason', mp.is_file() and 'TERRAIN' in mp.read_text(encoding='utf8') and 'not readable' in mp.read_text(encoding='utf8'))
        check('map.json lists the part (the installer warns from it)', [f['part'] for f in json.loads((pkg / 'map.json').read_text(encoding='utf8')).get('parts_not_made') or []] == ['terrain'])
        check('READ ME starts with it', (pkg / 'READ ME.txt').read_text(encoding='utf8').startswith('!! '))
        check('the placements are all there all the same', 'All 6 placements are in the map' in lines[-1], lines[-1])

        # 7: what the user hid in the Map Kit viewer is left out, counted apart from "missing", and listed
        out = tmp / 'run6'
        make_live_part(out, 'zm_covertest', names)
        (cache / 'viewer').mkdir()
        (cache / 'viewer' / 'export_exclude.json').write_text(json.dumps(dict(models=['model_nowhere'], placements=[['model_offline', 64.0, 0.0, 0.0]])), encoding='utf8')
        code, lines, pkg = run_map(out, cache, [])
        prefab = (pkg / 'bo3' / 'map_source' / '_prefabs' / 'zm_covertest' / 'zm_covertest_cold_war.map').read_text(encoding='utf8')
        placed = re.findall(r'"model" "([^"]+)"', prefab)
        check('a hidden model and a hidden single placement are not in the map', 'model_nowhere' not in placed and placed.count('model_offline') == 1, placed)
        check('hidden is not "missing": exit code 0, and the last line says how many were left out on purpose', code == 0 and 'hidden in the viewer' in lines[-1] and '3 placements of 2 models' in lines[-1], (code, lines[-1]))
        lo = pkg / 'left_out_on_purpose.txt'
        check('left_out_on_purpose.txt lists them', lo.is_file() and re.search(r'\b2\s+model_nowhere\b', lo.read_text(encoding='utf8')) is not None)
        check('no missing_placements.txt for hidden things', not (pkg / 'missing_placements.txt').exists())
        out = tmp / 'run7'
        make_live_part(out, 'zm_covertest', names)
        lines = []
        code = mapexport.run(Namespace(name='zm_covertest', cache=str(cache), out=str(out), parts='models', greyhound=None, force=False, zip=False, gallery=False, gallery_only=False,
                                       fill_from=[], include_hidden=True), convert, lines.append)
        check('"export hidden things too" puts them back', code == 0 and lines[-1].startswith('COMPLETE: all 6 placements') and 'hidden' not in lines[-1], (code, lines[-1]))
        shutil.rmtree(cache / 'viewer')

        # 8: the working files go to another place when one is given, the package stays in the export folder, and it is said
        out = tmp / 'run8'
        fast = tmp / 'fast_disk'
        os.environ['CWBO3_WORK'] = str(fast)
        try:
            said = []
            work, away = mapexport.work_folder(out, said.append)
            check('a work place that is given is used, and said', away and fast in work.parents and any(str(work) in x for x in said), (work, said))
            check('the export folder says where its working files are', (out / 'parts' / mapexport.POINTER).read_text(encoding='utf8') == str(work))
            check('a second run continues in the same place', mapexport.work_folder(out, said.append) == (work, True))
            make_live_part(tmp / 'run8_made', 'zm_covertest', names)
            shutil.copytree(tmp / 'run8_made' / 'parts' / 'models', work / 'models')
            code, lines, pkg = run_map(out, cache, [])
            check('the map is made from working files that are elsewhere, the package in the export folder', code == 0 and (pkg / 'install.bat').is_file() and lines[-1].startswith('COMPLETE'), (code, lines[-3:]))
            check('not every part was asked for: the working files are kept, with their size and place', work.is_dir() and any('working files are kept' in x and str(work) in x for x in lines), lines[-3:])
            os.environ['CWBO3_WORK'] = 'off'
            check('CWBO3_WORK=off keeps them in the export folder', mapexport.work_folder(tmp / 'run9', said.append) == (tmp / 'run9' / 'parts', False))
            started = tmp / 'run10'
            (started / 'parts' / 'models').mkdir(parents=True)
            os.environ['CWBO3_WORK'] = str(fast)
            check('an export that already has working files in its folder stays there', mapexport.work_folder(started, said.append) == (started / 'parts', False))
        finally:
            os.environ.pop('CWBO3_WORK', None)
    finally:
        os.environ.pop('CWBO3_CW_TOOLKIT', None)
        shutil.rmtree(tmp, ignore_errors=True)
    print('%d failed' % len(FAILED))
    return 1 if FAILED else 0


if __name__ == '__main__':
    sys.exit(main())
