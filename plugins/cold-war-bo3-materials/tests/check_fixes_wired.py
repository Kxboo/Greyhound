"""Every fix confirmed on Nuketown (2026-12-01) is wired into the export for ANY map: a quick static check (python tests/check_fixes_wired.py)."""
import sys, re
from pathlib import Path
R = Path(__file__).resolve().parents[1] / 'cwbo3'
src = {p.name: p.read_text(encoding='utf8') for p in R.glob('*.py')}
checks = [
    ('picture clashes: closing-brace line walked back to the header', 'package.py', r"Walk back to the asset's header"),
    ('picture clashes: dead or absolute picture path of the older copy', 'package.py', r"picture missing: "),
    ('picture clashes: older copy loses alpha (compressed no alpha)', 'package.py', r"WITHOUT its alpha"),
    ('alpha-tested materials keep their cut-out in the fallback', 'convert.py', r"must_cut and 'alphatest' not in planner\.features_of"),
    ('attachments placed on their bones', 'mapexport.py', r"attachments"),
    ('decal shapes baked into reveal pictures', 'mapexport.py', r"revealbake\.run\(final, name, say\)"),
    ('all-white reveal decals -> plain decal type', 'revealbake.py', r"white_reveal_to_plain\(gdir, say\)"),
    ('spline source models with vertex colours', 'splines.py', r"'--vertex-colors'"),
    ('sky box sized from the map (+ Cold War global probe)', 'mapexport.py', r"skybox\.for_package\(final, name, say, cache=cache\)"),
    ('sun / umbra / fps-tool volumes sized', 'mapexport.py', r"skybox\.volumes\("),
    ('LUT / fog / vbloom / vcolor OFF unless asked (experimental grade)', 'sky.py', r"want_grade = bool\(getattr\(o, 'grade', False\)\)"),
    ('grade and siege not part of "all"', 'experimental.py', r"BY_NAME_ONLY = \('grade', 'siege'[,)]"),          # 'entities' joined 12-06
    ('model named like a stock SIEGE model kept under a map-only name (tarp)', 'package.py', r"siege=1"),
    ('siege animations after the layout (experimental, asked for)', 'mapexport.py', r"siege\.for_package\(final, name, cache, say\)"),
    ('siege rows read from the map data, not names', 'siege.py', r"def siege_rows"),
    ('linker picture-slot limit (LOD trim)', 'models.py', r"MAX_TEX_SIZES"),
    # 2026-12-04, confirmed on zm_miami (signs in game 12-03; effects review 12-04)
    ('sign glow cards drawn see-through, not black boxes', 'convert.py', r"glow_cards\(entries, done, tex, jobs, by_bo3, say\)"),
    ('lens flare colour strength scaled once (like the grime)', 'fxplace.py', r"FLARE_COLOR_SCALE = 0\.2 / 0\.7"),
    ('patch scales flare colour once (own list)', 'patch.py', r"COLOR_SCALED_REPORT"),
    ('effect material another map defines differently -> map-only name', 'package.py', r"renamed effect material "),
    ('model / world material that differs from the one in use is said', 'package.py', r"DIFFERS from the one in use"),
    # 2026-12-08, KGB "its silent" / glowing lamps / minimap crash
    ('an entities rerun switches the map sounds on again', 'patch.py', r"audio\.reapply\(final, name, say\)"),
    ('Cold War default room written as BO3 default room', 'audio.py', r"'yes' if dflt else 'no'"),
    ('installer: template ambient source leaves the .szc when Cold War brings the default room', 'package.py', r"two default rooms would compete"),
    ('sound pass reuses files already in the package (no re-export)', 'audio.py', r"already in the package \(an earlier run\)"),
    ('sound pass prepares the shared zones (mp_common, core_common) or says they are missing', 'audio.py', r"the map and its shared sound zones"),
    ('sound pass prepares the zone that defines a borrowed room loop (shipped index)', 'audio.py', r"they define room loops this map borrows"),
    ('sound files from the game files first (no game), Greyhound live for the rest', 'audio.py', r"got_off, why_off = offline_files\(files, work, say\)"),
    # 2026-12-08, the standard "anything that requires a prepare" (memory prepare-on-demand-standard; tests/check_prepare_on_demand.py)
    ('the map zone is prepared on demand (every offline step goes through zone_for)', 'vehicles.py', r"zones\.map_zone\(cache, say\)"),
    ('the map\'s shared zones are prepared on demand', 'vehicles.py', r"zones\.ensure_shared\("),
    ('pictures borrowed from another zone: that zone prepared (shipped index)', 'gamepictures.py', r"prepare_holders\('image'"),
    ('models borrowed from another zone: that zone prepared (shipped index)', 'fill.py', r"prepare_holders\('xmodel'"),
    ('decal materials borrowed from another zone: that zone prepared (shipped index)', 'decallayers.py', r"prepare_holders\('material'"),
    ('lamp glass lit from inside glows (export step)', 'mapexport.py', r"glow_glass\.apply\(final, name, cache"),
    ('minimap corners written on the min / max diagonal', 'minimap.py', r"min\(cs\[0\]\[0\], cs\[1\]\[0\]\)"),
]
bad = 0
for what, f, rx in checks:
    ok = bool(re.search(rx, src.get(f, '')))
    bad += not ok
    print('%-4s %s  (%s)' % ('ok' if ok else 'MISSING', what, f))
mk = (Path(__file__).resolve().parents[2] / 'cold-war-mapkit' / 'mapkit_core')
for f in ('gh.py', 'export.py'):
    ok = '--vertex-colors' in (mk / f).read_text(encoding='utf8')
    bad += not ok
    print('%-4s Map Kit model export with vertex colours  (%s)' % ('ok' if ok else 'MISSING', f))

# 2026-12-02 (mp_sm_market): what broke on the first never-ported map
more = [
    ('siege works without the lz4 package (Greyhound\'s own Python has none)', 'siege.py', r"_plain_encode\(d\)"),
    ('siege prefab placed by the map\'s own prefab', 'siege.py', r"cwbo3-siege-prefab/"),
    ('siege: a CAST too narrow for its animation (one-byte node numbers, > 256 nodes) is exported again as XMODEL_EXPORT', 'siege.py', r"again = refetch\(source_model\(base\)\) if refetch else \[\]"),
    ('siege refuses one-byte CAST weights for a sanim over 256 nodes', 'siege.py', r"s\['nodes'\] > 256 and str\(hit\[0\]\)\.lower\(\)\.endswith\('\.cast'\) and cast_index_bytes\(hit\[0\]\) == 1"),
    ('flowing water (flowMap + rColorRamp) -> BO3 water type by sampler names', 'convert.py', r"q = water_flow\(q, m\)"),
    ('constants written back through BO3\'s own formulas', 'convert.py', r"inv = invert_components\(comps, v\)"),
    ('a built-in that is the type\'s own sampler default is kept', 'convert.py', r"tx\.get\('default_image'\) == src"),
    ('siege rows: the link number K is the one most rows agree on (not the first row\'s)', 'siege.py', r"for r in rows for s in slots"),
    ('lights: fits fall back to one process when the helpers cannot start', 'lights.py', r"could not run in parallel"),
    ('attachments: parts the game spawns on dynamic / entity props are added', 'attachments.py', r"SPAWNED_KINDS = \('dynamic', 'entity'\)"),
    ('map prefab writes the added parts with their parent\'s kind', 'mapexport.py', r"ek = r\[9\] if kind == 'attached'"),
    ('the sea (normalMap + normalMapHi + noiseMap) -> BO3 water_shore_nonflat, measured normal tiles / angles / scroll', 'convert.py', r"q = ocean_shore\(q, m\)"),
    ('models known only by their hash are named by the running game and exported from it', 'mapexport.py', r"fill\.fetch_hashed_live\("),
    ('the Gerstner waves of the sea written; off on the FFT seas (black rows in BO3, 12-20), CWBO3_OCEAN_WAVES=on', 'convert.py', r"def ocean_fft_waves_on\(\)"),
    ('siege rows with scale 0 are not placements', 'siege.py', r"and scale > 0"),
    ('the sea: world UVs on water_shore meshes, coastline picture mapped back (sea.py, run by the map export)', 'mapexport.py', r"sea\.apply\(final, name, say\)"),
    ('water cutaway -> shipped cw_water_cutaway (depth, no colour); names Treyarch BO3 already uses get a cw_ name', 'convert.py', r"STOCK_NAME_CLASH = \{'water_cutaway'"),
    ('MP maps get the minimap (picture, compass material, corners, setupMiniMap as mp_combine)', 'mapexport.py', r"minimap\.build\(final, name, cache"),
    ('cw_bo3.py patch: a finished package gets lights / attached parts / siege / materials without exporting again', 'patch.py', r"STEPS = \('lights', 'attached', 'siege', 'material', 'sea', 'terrain', 'minimap'[,)]"),
    ('LODBiasPercent from Cold War\'s per-model LOD scale written per model (BO3 ignores *LodDist; +0x44 = 2^-b)', 'models.py', r"entry\['LODBiasPercent'\] = bias_text\("),
    ('the patch step lods writes LODBiasPercent into finished maps', 'patch.py', r"models\.set_gdt_bias\(text, p\)"),
    ('the patch step lods is wired', 'patch.py', r"said\.append\(lods\(final, name, cache"),
    # 2026-12-03 (mp_miami): police light bars / blinkers / head lights = effects destructible props play while whole (destructfx.py)
    ('vehicle lights read from the map\'s zone before the effects part runs', 'experimental.py', r"destructfx\.build\(cache, say=say\)"),
    ('vehicle lights placed by the effects part (own layer)', 'fxplace.py', r"destructfx\.entities\(dfx, name, folder, names, first=n\)"),
    ('vehicle lights: only a piece\'s looping-light field is placed (+0x50 of the 0x258-byte piece)', 'destructfx_zone.py', r"PIECE, PIECE_FX = 0x258, 0x50"),
    ('the patch step vehicle_lights is wired', 'patch.py', r"said\.append\(vehicle_lights\(final, name, cache"),
]
for what, f, rx in more:
    ok = bool(re.search(rx, src.get(f, '')))
    bad += not ok
    print('%-4s %s  (%s)' % ('ok' if ok else 'MISSING', what, f))

# the toolkit bundled in the Map Kit (offline_toolkit.zip) must hold every reader script the plug-ins start or import, as it is now
import json, zipfile, hashlib
plug_root = Path(__file__).resolve().parents[1]
mk_root = plug_root.parent / 'cold-war-mapkit'
zp = mk_root / 'offline_toolkit.zip'
if not zp.is_file():
    bad += 1
    print('MISSING the bundled toolkit (cold-war-mapkit/offline_toolkit.zip)')
else:
    inside = set(zipfile.ZipFile(zp).namelist())
    named = set()
    for root in (plug_root / 'cwbo3', mk_root / 'mapkit_core'):
        for p in root.glob('*.py'):
            # (2026-12-10) whole names only (not translate_cw_exposure_falloff.py), and not the plug-ins' own scripts (cw_bo3.py, vendor\...)
            named.update(re.findall(r'(?<![A-Za-z0-9_])(cw_[a-z0-9_]+\.py)', p.read_text(encoding='utf8', errors='replace')))
    named -= {f.name for root in (plug_root, mk_root) for f in root.rglob('cw_*.py')}
    lp = plug_root / 'tools' / 'local_paths.json'
    probe = Path(json.loads(lp.read_text(encoding='utf8')).get('cw_probe', '')) if lp.is_file() else None
    if probe is not None and probe.is_dir():
        named = {n for n in named if (probe / n).is_file()}          # names of the reader folder only (not cw_bo3.py, cw_paths.py ...)
    missing = sorted(n for n in named if not any(x.endswith('/' + n) for x in inside))          # anywhere in the toolkit (cw_map_export/tools/cw_paths.py)
    ok = not missing
    bad += not ok
    print('%-4s bundled toolkit holds every reader script the plug-ins name%s' % ('ok' if ok else 'MISSING', '' if ok else ': ' + ', '.join(missing)))
    if probe is not None and probe.is_dir():          # on the PC the toolkit is developed on: the bundle is as new as the working copy
        z = zipfile.ZipFile(zp)
        stale = sorted(n for n in named if 'cw_offline_probe/' + n in inside and
                       hashlib.sha256(z.read('cw_offline_probe/' + n)).digest() != hashlib.sha256((probe / n).read_bytes()).digest())
        ok = not stale
        bad += not ok
        print('%-4s bundled toolkit is as new as the working copy%s' % ('ok' if ok else 'STALE', '' if ok else ' (rebuild: export_map.py --share, then make_offline_bundle.py): ' + ', '.join(stale)))
# 2026-12-04 light pictures (confirmed on mp_miami: vehicle head / tail lights): light / glow / fire / spark / flare pictures drawn emissive,
# smoke (Cold War spells it "smk") stays lit. The 7 Miami pictures the user confirmed, and the 2 smoke pictures an early version caught.
try:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from cwbo3 import fxmaterials as _fxm
    _lights = ['fxt_light_glow_square', 'fxt9_lf_artifact_14', 'fxt8_light_ray_cone', 'fxt_fire_flicker_base_1_anim', 'fxt_fire_flame_base_2_anim', 'fxt_spark_single']
    _smoke = ['fxt8_smk_sm_thick_bulb_anim', 'fxt_smk_puff_light_varied', 'fxt_smoke_plume_01', 'fxt_rain_drop']
    ok = all(_fxm.light_picture(p) for p in _lights) and not any(_fxm.light_picture(p) for p in _smoke) and _fxm.LIGHT_PICTURE_SCALE == '8'
except Exception as e:          # noqa: BLE001
    ok = False
bad += not ok
print('%-4s light / fire / spark effect pictures drawn emissive at scaleRGB 8, smoke stays lit  (fxmaterials.light_picture)' % ('ok' if ok else 'MISSING'))
# 2026-12-04 Nuketown: terrain inputs reused from the map's cache had no capture beside them, so the game-files fill had no picture names and
# left the half-size pictures and the 2 unloaded layers as they were. The kept inputs carry picture_names.json; the fill reads it.
try:
    import tempfile
    from cwbo3 import terrain as _ter
    with tempfile.TemporaryDirectory() as _td:
        _bake, _work = Path(_td) / 'bake', Path(_td) / 'work'
        _bake.mkdir(); _work.mkdir()
        (_bake / _ter.PICTURE_NAMES).write_text(json.dumps({'4a35ae641ef7545': 'i_t8_micro_rock_basalt_01_n'}), encoding='utf8')
        _asked = []
        import cwbo3.gamepictures as _gp
        _fetch = _gp.fetch
        _gp.fetch = lambda names, out, say: (_asked.extend(names), ({}, {}, None))[1]
        try:
            _ter._layers_from_game_files({'textures': [{'id': 132, 'placeholder': True, 'width': 4, 'height': 4, 'nominal_dimensions': [1024, 1024],
                                                         'source_file': 'binding_051_ximage_4a35ae641ef7545.gfximage.bin'}]}, _bake, _work, lambda *_: None)
        finally:
            _gp.fetch = _fetch
    ok = _asked == ['i_t8_micro_rock_basalt_01_n'] and '(kept / PICTURE_NAMES)' in (Path(__file__).resolve().parents[1] / 'cwbo3' / 'terrain.py').read_text(encoding='utf8')
except Exception as e:          # noqa: BLE001
    print('     (%s)' % e)
    ok = False
bad += not ok
print('%-4s cached terrain inputs keep their picture names; the game-files fill uses them  (terrain.PICTURE_NAMES)' % ('ok' if ok else 'MISSING'))
# 2026-12-04 Nuketown: after the terrain patch made the terrain with its own shader, install.bat still said "THIS PACKAGE IS NOT THE WHOLE MAP:
# TERRAIN ... STAND-IN" (missing_parts.txt, map.json, READ ME.txt were never updated), and link_tree kept the first patch's terrain report.
try:
    import tempfile
    from cwbo3 import patch as _pt
    with tempfile.TemporaryDirectory() as _td:
        _f = Path(_td) / 'pkg'
        for _d in ('installer', 'notes', 'report/terrain_again'):
            (_f / _d).mkdir(parents=True)
        _stale = dict(part='terrain', why='IN THE PACKAGE ONLY AS A STAND-IN: plain')
        (_f / 'installer' / 'map.json').write_text(json.dumps(dict(parts_not_made=[_stale])), encoding='utf8')
        (_f / 'notes' / 'missing_parts.txt').write_text('TERRAIN\n    stand-in\n', encoding='utf8')
        (_f / 'READ ME.txt').write_text('!! INCOMPLETE: NOT MADE: terrain. All 5 placements are in the map, but it is not the whole map (x)\n\nREST\n', encoding='utf8')
        (_f / 'report' / 'terrain_again' / 'terrain_report.json').write_text('old', encoding='utf8')
        _new = Path(_td) / 'new'
        _new.mkdir()
        (_new / 'terrain_report.json').write_text('new', encoding='utf8')
        _a, _r, _s = _pt._replace_tree(_new, _f / 'report' / 'terrain_again', _f, Path(_td) / 'bk')
        _pt.terrain_records(_f, dict(terrain_material_why_plain=None, not_exportable_yet=[]), Path(_td) / 'bk', lambda *_: None)
        ok = (_r == 1 and (_f / 'report' / 'terrain_again' / 'terrain_report.json').read_text(encoding='utf8') == 'new'
              and not (_f / 'notes' / 'missing_parts.txt').exists()
              and json.loads((_f / 'installer' / 'map.json').read_text(encoding='utf8'))['parts_not_made'] == []
              and (_f / 'READ ME.txt').read_text(encoding='utf8').startswith('REST'))
except Exception as e:          # noqa: BLE001
    print('     (%s)' % e)
    ok = False
bad += not ok
print('%-4s a terrain patch replaces older files and updates missing_parts / map.json / READ ME  (patch.terrain_records, _replace_tree)' % ('ok' if ok else 'MISSING'))
# Greyhound's CAST writer sizes weight node numbers from the largest one used (siege models: one fake bone, up to thousands of nodes)
cx = Path(__file__).resolve().parents[3] / 'src' / 'WraithX' / 'WraithX' / 'CastExport.cpp'
if cx.is_file():
    ok = 'LargestBoneIndex' in cx.read_text(encoding='utf8', errors='replace')
    bad += not ok
    print('%-4s Greyhound CAST writer sizes node numbers from the largest used  (CastExport.cpp)' % ('ok' if ok else 'MISSING'))
sys.exit(1 if bad else 0)
