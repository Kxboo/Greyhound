r"""Cold War's model SKIRTS, the blend half (2026-12-08): the base of a model fades into the terrain it stands on.

The user on Gas Station ("how can we make it blend just like Cold War? down to the vertex!"); GDC21 "Terrain of CoD" calls it model skirts
(blend + vertex bending). How Cold War does the blend was decoded from its own shaders, dumped from the running game
(research\skirt_shaders_20261208: material -> techset -> passes -> DXIL, the constants still named): see bo3_techsets\templates\cw_skirt.hlsl.
Materials that blend carry skirtBlendRange (start above the ground, length), skirtBlendEdge, skirtBlendRamp, skirtTile and a picture
skirtBreakUpMask; Gas Station: 7 (6 rock / pebble / dirt patches, the main road).

Black Ops 3 has no terrain under its models to look at, so a material type per map does it: cw_skirt_<terrain> runs the terrain's own
translated composition (the terrain shader's library, its 17 textures) where the model is near the ground, with Cold War's weight. Each blending
material gets a MAP-ONLY copy on that type (<name>_sk_<map>: the type is the map's terrain, another map's same rock must not get it - first
definition wins), renamed inside the models of this package that use it (material_conflicts.rename_material). Left as they are, said:
materials whose own look the skirt type does not reproduce (multi-layer mixes ...), materials without a breakup mask, maps without a terrain material.
The vertex BEND (skirtMorph*: the base lands on the ground) is in the same type's vertex shader.

    skirts.apply(final, name, cache, work, say) -> (report dict, [not-exportable-yet rows])"""
import json
import re
import shutil
from pathlib import Path

from . import material_conflicts as MC

TEMPLATES = Path(__file__).resolve().parents[1] / 'bo3_techsets' / 'templates'
SKIRT_BASES = ('lit', 'lit_plus', 'lit_detail', 'lit_detail_plus')          # what the skirt type draws of the model itself
# (2026-12-08) Cold War's two-layer "mix" materials (Gas Station's moss mounds): the cw_skirt_mix_<terrain> type, CW_SKIRT_MIX in the same shader.
# The stock BO3 type keeps its second layer, base colour and mix mask in colorMap00 .. 04 / alphaRevealMap, which the skirt type gives to the
# terrain and the breakup mask: they move to fields nothing else of the type uses.
MIX_BASES = ('lit_micro_tile_mix_globaltint_plus',)
# (2026-12-09) the skirts' ground = height map + Cold War's lift (its skirt shader 02a9f43f9023a092). Its OWN test switch, CWBO3_SKIRT_LIFT=1,
# off by default: NOT seen in game yet (what the user approved on Gas Station is the terrain's depth lift without it), and it doubles the
# linker's time for the skirt shaders. It makes sense only with the terrain's lift on (CWBO3_TERRAIN_LIFT=depth).
LIFT = __import__('os').environ.get('CWBO3_SKIRT_LIFT', '').strip().lower() in ('1', 'on', 'yes')
BEND = __import__('os').environ.get('CWBO3_SKIRT_BEND', '').lower() in ('on', '1', 'yes')          # (2026-12-08) the vertex bend: OFF unless asked (see the cg04 note in apply)
MIX_MOVE = {'colorMap04': 'specColorMap', 'alphaRevealMap': 'alphaMap', 'colorMap02': 'transGlossMap', 'colorMap00': 'transNormalMap', 'colorMap01': 'transColorMap'}
KEYS = ('skirtBlendRange', 'skirtBlendEdge', 'skirtBlendRamp', 'skirtTile')
ENTRY = re.compile(r'\t"([^"]+)" \( "(material|image)\.gdf" \)\r?\n\t\{\r?\n(.*?)\t\}\r?\n', re.S)
KV = re.compile(r'^\t\t"([^"]+)" "([^"]*)"\r?$', re.M)
TERRAIN_FIELDS = ['colorMap%02d' % i for i in range(16)]
SKIRT_GDT = '%s_skirts.gdt'


def constants(cw_name):
    """the skirt blend constants of a Cold War material (the material database), or None when it does not blend"""
    from . import convert
    row = convert.material_db().get(cw_name)
    if not row:
        return None
    c = row[2] if len(row) > 2 else {}
    if not all(k in c for k in KEYS):
        return None
    r = list(c['skirtBlendRange']) + [0.0, 0.0]
    mr = list(c.get('skirtMorphRange') or [0.0, 0.0]) + [0.0, 0.0]
    blend, bend = abs(r[0]) > 1e-6 or abs(r[1]) > 1e-6, abs(mr[0]) > 1e-6 or abs(mr[1]) > 1e-6
    if not blend and not bend:          # no range: neither blends nor bends (445 of the database's 452 skirt materials)
        return None
    t = list(c['skirtTile']) + [1.0, 1.0]
    return dict(range=r[:2], edge=float(c['skirtBlendEdge'][0]), ramp=float(c['skirtBlendRamp'][0]), tile=t[:2],
                morph_range=mr[:2], morph_offset=float((c.get('skirtMorphOffset') or [0.0])[0]), morph_up=float((c.get('skirtMorphUp') or [0.0])[0]),
                blend=blend, bend=bend)


def _entries(text):
    return {(m.group(2), m.group(1)): (m, dict(KV.findall(m.group(3)))) for m in ENTRY.finditer(text)}


def terrain_material(bo3):
    """-> (terrain id T of cw_terrain_T, its material's fields) of the package's terrain shader material, or (None, why)"""
    for g in sorted((Path(bo3) / 'source_data').rglob('*.gdt')):
        t = g.read_text(encoding='utf8', errors='replace')
        if 'cw_terrain_' not in t:
            continue
        for (kind, n), (_m, kv) in _entries(t).items():
            if kind == 'material' and (kv.get('materialType') or '').startswith('cw_terrain_'):
                return kv['materialType'][len('cw_terrain_'):], kv
    return None, 'the package has no terrain material of its own (cw_terrain_*): the skirt type draws the terrain with it'


def _reports(final):
    """{bo3 material name (lower): (Cold War name, bo3 name, bo3 type)} from the parts' material reports"""
    out = {}
    for f in sorted((Path(final) / 'report').rglob('material_report.json')):
        try:
            d = json.loads(f.read_text(encoding='utf8'))
        except (OSError, ValueError):
            continue
        for r in d.get('report') or []:
            if r and r.get('bo3') and r.get('name'):
                out.setdefault(r['bo3'].lower(), (r['name'], r['bo3'], r.get('type')))
    return out


def _texts(root):
    from . import voldecals
    return voldecals._texts_by_name(root) if root and Path(root).is_dir() else {}


def _mask_of(text_file):
    for ln in Path(text_file).read_text(encoding='utf8', errors='replace').splitlines():
        if ln.startswith('skirtBreakUpMask,'):
            img = ln.split(',', 1)[1].strip()
            return None if not img or img.startswith('$') else img
    return None


def _materials_export(cache, wanted, work, say):
    """Greyhound's texts + pictures of the blending materials, exported from the running game (by hash) by every export (2026-12-17: never kept
    in the map's cache for a later one)"""
    from . import voldecals
    import os
    if os.environ.get('CWBO3_NO_GAME'):
        return None, None, 'their breakup masks were not exported yet and the game is not to be read (CWBO3_NO_GAME)'
    tmp = Path(work) / '_skirt_cache'
    (tmp / 'source').mkdir(parents=True, exist_ok=True)
    got, how, why, missing = voldecals.materials(tmp, wanted, Path(work) / 'skirt_materials', say)
    if got is None:
        return None, None, why
    return got, how, None


def _fmt(v):
    return ('%.6f' % float(v)).rstrip('0').rstrip('.') or '0'


def apply(final, name, cache, work, say=print, backup=None):
    """-> (report, not_yet rows). Never raises for a single material; a missing terrain material stops it (said).
    backup: a folder; every model file renamed is copied there first (same path under bo3/)"""
    final, work = Path(final), Path(work)
    bo3 = final / 'bo3'
    report, not_yet = dict(schema='cw-bo3-skirts-v1', map=name, materials=[], left=[]), []
    T, tkv = terrain_material(bo3)
    if T is None:
        say('!! SKIRTS NOT MADE: ' + tkv)
        return dict(report, error=tkv), [dict(what='the skirt blend of models into the terrain', why='NOT MADE: ' + tkv)]
    lib = bo3 / 'share' / 'raw' / 'shaders_stable' / 'lib' / ('cw_terrain_%s_data.hlsl' % T)
    if not lib.is_file():
        why = 'the terrain shader library %s is not in the package' % lib.name
        say('!! SKIRTS NOT MADE: ' + why)
        return dict(report, error=why), [dict(what='the skirt blend of models into the terrain', why='NOT MADE: ' + why)]
    rows = _reports(final)
    targets = {}
    for b_low, (cw, b, ty) in sorted(rows.items()):
        c = constants(cw)
        if c is not None:
            targets[cw] = dict(cw=cw, bo3=b, type=ty, constants=c)
    report['blending'] = len(targets)
    if not targets:
        say('skirts: no material of this map blends into the terrain (Cold War skirtBlendRange)')
        return report, not_yet
    say('skirts: %d materials of this map blend into the terrain in Cold War: %s' % (len(targets), ', '.join(sorted(t['bo3'] for t in targets.values()))))
    from . import convert
    db = convert.material_db()
    wanted = {cw: '%x' % db.hash_of(db.index[cw]) for cw in targets if cw in db.index}
    root, how, export_why = _materials_export(cache, wanted, work, say)
    report['materials_source'] = how or export_why
    texts = _texts(root)
    # the GDT entries the package defines now (the converted lit materials)
    defs = {}
    for g in sorted((bo3 / 'source_data').rglob('*.gdt')):
        if g.name.lower() == (SKIRT_GDT % name).lower():
            continue
        t = g.read_text(encoding='utf8', errors='replace')
        for (kind, n), (_m, kv) in _entries(t).items():
            if kind == 'material':
                defs.setdefault(n.lower(), (n, kv))
    made, mats_out, imgs_out = [], [], {}
    tdir = bo3 / 'texture_assets' / 'cold_war' / name / 'skirts'
    for cw, t in sorted(targets.items()):
        b = t['bo3']
        d = defs.get(b.lower())
        why = None
        if d is None:
            why = 'its Black Ops 3 material %s is not defined in the package' % b
        elif (d[1].get('materialType') or '') not in SKIRT_BASES + MIX_BASES:
            why = 'its Black Ops 3 type %s draws more than the skirt types reproduce (they take %s)' % (d[1].get('materialType'), ', '.join(SKIRT_BASES + MIX_BASES))
        tf = texts.get(cw)
        mask = _mask_of(tf) if tf else None
        png = (Path(tf).parent / (mask + '.png')) if (tf and mask) else None
        if why is None and (tf is None or not mask):
            why = 'its breakup mask was not exported (%s)' % (('not read: %s' % export_why) if root is None else 'Greyhound wrote no skirtBreakUpMask for it')
        if why is None and (png is None or not png.is_file()):
            # (2026-12-16, Drive's dirt road mtl_p9_wz_road_dirt_mud_01_skirt: Greyhound's export of the skirt material said
            # image_data_unavailable for its mask, while the SAME picture (same Cold War name) was exported with the map's models) the
            # package's own copy of that picture is used, said
            same = sorted((bo3 / 'texture_assets').rglob(mask + '.png')) if mask else []
            if same:
                png = same[0]
                say('   skirts: %s: its breakup mask %s.png was not in the material export; the copy the map exported (%s) is used' % (
                    b, mask, png.relative_to(bo3).as_posix()))
            else:
                why = 'its breakup mask picture %s.png was not exported' % mask
        if why:
            report['left'].append(dict(material=b, cw=cw, why=why))
            say('   skirts: %s LEFT AS IT IS: %s' % (b, why))
            continue
        nb = MC.swap_name(b, '_sk_%s' % name)
        img = MC.swap_name(mask, '_skirtmask')
        kv = dict(d[1])
        c = t['constants']
        is_mix = (kv.get('materialType') or '') in MIX_BASES
        if is_mix:
            for f_old, f_new in MIX_MOVE.items():
                if f_old in kv:
                    kv[f_new] = kv.pop(f_old)
            mc = (convert.material_db().get(cw) or [None, None, {}])[2]
            g = lambda k: float((mc.get(k) or [0.0])[0])  # noqa: E731
            kv.update({'cg05_x': _fmt(g('normalHeightMask1')), 'cg05_y': _fmt(g('normalHeightMask2')), 'cg05_z': _fmt(g('rotateUVs1')), 'cg05_w': _fmt(g('rotateUVs2'))})
        kv.update({'materialCategory': 'Geometry Custom', 'materialType': ('cw_skirt_mix_%s' if is_mix else 'cw_skirt_%s') % T, 'alphaRevealMap': img,
                   'causticMap': tkv.get('detailMap', ''), 'cg00_x': tkv.get('cg00_x', '0.0'), 'cg00_y': tkv.get('cg00_y', '0.0'),
                   'cg01_x': _fmt(c['range'][0]), 'cg01_y': _fmt(c['range'][1]), 'cg02_x': _fmt(c['edge']), 'cg02_y': _fmt(c['ramp']),
                   'cg03_x': _fmt(c['tile'][0]), 'cg03_y': _fmt(c['tile'][1]),
                   # (2026-12-08, the user on Gas Station: pebble patches "floating" in game, fine in Radiant) the BEND is OFF unless asked
                   # (CWBO3_SKIRT_BEND=on): measured at (432.6, -1019.4) and (498.0, -858.6) the patches' bases and rims sit 0.3-1 unit INTO
                   # both our terrain and Cold War's ground, which is what the bend is for; in game the bend lifted them. BO3 draws these models
                   # in its shadow pass with Treyarch's own vertex shader (no bend), and the vertex-stage terrain read is not proven in game.
                   # Cold War's values stay in the report (constants.morph_*); the blend is not touched.
                   'cg04_x': _fmt(c['morph_range'][0] if BEND else 0.0), 'cg04_y': _fmt(c['morph_range'][1] if BEND else 0.0),
                   'cg04_z': _fmt(c['morph_offset']), 'cg04_w': _fmt(1.0 if c['morph_up'] else 0.0)})
        for f in TERRAIN_FIELDS:
            kv[f] = tkv.get(f, '')
        mats_out.append((nb, kv))
        if img not in imgs_out:
            tdir.mkdir(parents=True, exist_ok=True)
            shutil.copy2(png, tdir / (mask + '.png'))
            imgs_out[img] = {'baseImage': 'texture_assets\\\\cold_war\\\\%s\\\\skirts\\\\%s.png' % (name, mask), 'semantic': 'revealMap',
                             'compressionMethod': 'compressed', 'colorSRGB': '0', 'imageType': 'Texture', 'type': 'image', 'noMipMaps': '0',
                             'noPicMip': '0', 'streamable': '1'}
        made.append(dict(material=b, as_=nb, cw=cw, base_type=d[1].get('materialType'), mask=mask, constants=c, mix=is_mix))
    if not made:
        for r in report['left']:
            not_yet.append(dict(what='the skirt blend of %s' % r['material'], why='LEFT AS IT IS: ' + r['why']))
        return report, not_yet
    # the models that use them: the material renamed inside each model file of this package
    renamed, files = {}, 0
    mroot = bo3 / 'model_export'
    # (2026-12-13) only the files whose material records name one of them (pkgindex: the package read once, not once per step)
    from . import pkgindex
    idx = pkgindex.get(mroot) if mroot.is_dir() else None
    for p in idx.files_with({m['material'] for m in made} | {m['as_'] for m in made}) if idx else []:
        try:
            raw = MC.read_bin(p)
        except (OSError, ValueError):
            continue
        new, n_all = raw, 0
        for m in made:
            if MC._padded(m['as_']) in new:          # renamed by an earlier run: still one of its models
                renamed.setdefault(m['material'], []).append(str(p.relative_to(bo3)))
                continue
            if MC._padded(m['material']) in new:
                new, n = MC.rename_material(new, m['material'], m['as_'])
                if n:
                    renamed.setdefault(m['material'], []).append(str(p.relative_to(bo3)))
                    n_all += n
        if n_all:
            if backup:
                bk = Path(backup) / 'bo3' / p.relative_to(bo3)
                if not bk.exists():
                    bk.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(p, bk)
            MC.write_bin(p, new)
            if MC.read_bin(p) != new:
                raise RuntimeError('skirts: %s did not read back as written' % p)
            idx.note(p, new)
            files += 1
    for m in made:
        m['models'] = renamed.get(m['material'], [])
        if not m['models']:
            say('   !! skirts: no model of this package uses %s: its skirt copy %s is defined but drawn by nothing' % (m['material'], m['as_']))
    # the GDT of the copies + their masks, and the map's skirt type
    nl = '\r\n'
    out = ['{']
    for n, kv in mats_out:
        out.append('\t"%s" ( "material.gdf" )' % n)
        out.append('\t{')
        out += ['\t\t"%s" "%s"' % (k, v) for k, v in kv.items()]
        out.append('\t}')
    for n, kv in imgs_out.items():
        out.append('\t"%s" ( "image.gdf" )' % n)
        out.append('\t{')
        out += ['\t\t"%s" "%s"' % (k, v) for k, v in kv.items()]
        out.append('\t}')
    out.append('}')
    gdt = bo3 / 'source_data' / 'cold_war' / name / (SKIRT_GDT % name)
    gdt.parent.mkdir(parents=True, exist_ok=True)
    gdt.write_bytes((nl.join(out) + nl).encode('utf8'))
    for sub in ('shaders_stable', 'shaders_stable_toolsgfx'):
        d = bo3 / 'share' / 'raw' / sub
        d.mkdir(parents=True, exist_ok=True)
        (d / ('cw_skirt_%s.hlsl' % T)).write_text((TEMPLATES / 'cw_skirt.hlsl').read_text(encoding='utf8').replace('@TERRAIN@', T)
                                                   .replace('@LIFT@', '1' if LIFT else '0'), encoding='utf8', newline='\n')
    kinds = [('cw_skirt', 'cw_skirt.techsetdef')] + ([('cw_skirt_mix', 'cw_skirt_mix.techsetdef')] if any(m.get('mix') for m in made) else [])
    for sub in ('techsetdefs_stable', 'techsetdefs_stable_toolsgfx'):
        d = bo3 / 'share' / 'raw' / sub / 'geometry_custom'
        d.mkdir(parents=True, exist_ok=True)
        for kind, tpl in kinds:
            (d / ('%s_%s.techsetdef' % (kind, T))).write_text((TEMPLATES / tpl).read_text(encoding='utf8').replace('@TERRAIN@', T), encoding='utf8', newline='\n')
    report.update(type='cw_skirt_%s' % T, materials=made, model_files=files, gdt=gdt.name, masks=sorted(imgs_out))
    say('skirts: their ground is Cold War\'s %s' % ('height map + the layers\' lift, as its skirt shader reads it (!! CWBO3_SKIRT_LIFT: a TEST switch, not seen in game yet)' if LIFT else
                                                   'bare height map (the skirts\' own lift is a test switch, off: CWBO3_SKIRT_LIFT=1)'))
    say('skirts: %d materials blend into the terrain like Cold War (type cw_skirt_%s), %d model files renamed to them: %s' % (
        len(made), T, files, ', '.join('%s -> %s (%d models)' % (m['material'], m['as_'], len(m['models'])) for m in made)))
    for r in report['left']:
        not_yet.append(dict(what='the skirt blend of %s' % r['material'], why='LEFT AS IT IS: ' + r['why']))
    not_yet.append(dict(what='the terrain decals\' displacement under skirts', why='not in the ground height the skirt blend uses (Black Ops 3 has no virtual texture)'))
    try:
        (final / 'report').mkdir(parents=True, exist_ok=True)
        (final / 'report' / 'skirts_report.json').write_text(json.dumps(report, indent=1), encoding='utf8')
    except OSError:
        pass
    return report, not_yet
