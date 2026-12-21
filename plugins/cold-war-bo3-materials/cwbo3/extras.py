r"""What Cold War's materials add and BO3's stock types lack, on the plug-in's cw_lit_extra types (2026-12-09, Gas Station: how the ground
meshes and rocks meet the terrain; research\blend_layer_20261209, research\weather_grime_20261209).

  DETAIL COLOUR  Cold War's detailColorMap (input 3832c5b0) multiplies the colour at uv x const_4ba905a8: broad colour variation. Gas Station's
                 gravel mesh carries i_t9_macro_noise_03_c at 0.0125, the same macro noise as the terrain's gravel layer: without it the
                 mesh no longer flows into the gravel terrain. (Read in Cold War's own gravel shader, pixel 136831c216250c85.)
  VERTEX COLOUR  Cold War's world ground meshes (wc/ materials) multiply their colour by the painted vertex colour raised to 2.2 (the lot's
                 pixel shader 22de992d34fdff5f reads COLOR0.xyz); BO3's lit types drop it, so Gas Station's lot (grey 206 on its vertices =
                 x0.62) drew 1.6 times too bright where it meets the terrain (12-09, the user's hard line). Not every Cold War shader reads it
                 (the granite rocks' has no vertex colour input), so models are left and counted. CWBO3_VERTEX_COLOUR=off skips it.
  WEATHER GRIME  the map's world grime layer (offline toolkit cw_weather_grime.py: terraingfx index / blend pictures + layer table) on the
                 surfaces facing its direction, cut by the material's weatherGrimeBreakUpMap (input c47035ca), threshold and harshness.
                 Gas Station: sandy dirt (i_t8_dirt_rocky_03 x tan) on the tops of its rocks. A painted (not constant) grime map is not
                 translated yet and is said.

The surface itself as lit / lit_plus / lit_detail / lit_detail_plus (bo3_techsets\shaders_stable\cw_lit_extra.hlsl); other base types are
left as they are and said. Each material gets a MAP-ONLY copy <name>_x_<map> on cw_lit_extra_dc / _grime / _grime_dc, renamed inside the
models of this package (material_conflicts.rename_material), as skirts.py does. Materials that blend into the terrain (skirts) keep their skirt.
Pictures come from the game files (gamepictures.fetch); the material inputs from the offline toolkit's cw_material_images.py.

    extras.apply(final, name, cache, work, say, backup=None) -> (report, not_yet rows)"""
import collections
import json
import os
import re
import shutil
import struct
import subprocess
import sys
from pathlib import Path

import numpy as np
from PIL import Image

from . import material_conflicts as MC

BASES = ('lit', 'lit_plus', 'lit_detail', 'lit_detail_plus')
SEM_DETAIL_COLOR, SEM_GRIME_BREAKUP = '3832c5b0', 'c47035ca'
GDT = '%s_extras.gdt'
SUFFIX = '_x_%s'
# XMODEL_BIN faces (2026-12-09, read on Gas Station's world pieces; 7,093 of 7,093 faces matched): tag 0x562f, object u8, material u8, then
# 3 corners: vertex (0x8f03 u16 | 0xb9e1 u32), normal 0x89ec + 6 bytes, COLOUR 0x6dd8 + 2 + RGBA u8, uv 0x1ad4 count 1 + 2 floats.
# Materials: 0xa700 u16 index, the name, padding, "Lambert".
_CORNER = rb'(?:\x03\x8f..|\xe1\xb9....)\xec\x89......\xd8\x6d\x00\x00(....)\xd4\x1a\x01\x00........'
_FACE = re.compile(rb'\x2f\x56(.)(.)' + _CORNER + _CORNER + _CORNER, re.S)
_MAT = re.compile(rb'\x00\xa7(..)([\x20-\x7e]{1,96})\x00+Lambert', re.S)


def vertex_colours(mroot, wanted):
    """painted vertex colours of the wanted materials (lower-case BO3 names) in a package's model files ->
    {name: dict(corners, painted, files)}; painted = corners with a colour channel under 250"""
    from . import material_conflicts as MC
    out = {}
    if not Path(mroot).is_dir() or not wanted:
        return out
    pad = {w: MC._padded(w) for w in wanted}
    from . import pkgindex          # (2026-12-13) only the files whose material records name a wanted one (the package read once)
    for f in pkgindex.get(mroot).files_with(wanted, lower=True):
        try:
            d = MC.read_bin(f)
        except (OSError, ValueError):
            continue
        mats = {struct.unpack('<H', m.group(1))[0]: m.group(2).decode().lower() for m in _MAT.finditer(d)}
        # (2026-12-16, the user: "why is it taking 90 minutes") Amsterdam: 1,012 wanted names searched one by one through every file = 12.6 of
        # its 13.6 minutes. A file whose own material records name none of them adds nothing below (only faces of a wanted record count), so
        # it is skipped after ONE read of its records; the files that do name one still pass the check as before: the same answer
        if not wanted.intersection(mats.values()):
            continue
        low = d.lower()
        if not any(v.lower() in low for v in pad.values()):
            continue
        per = collections.Counter()
        tot = collections.Counter()
        for m in _FACE.finditer(d):
            n = mats.get(m.group(2)[0])
            if n not in wanted:
                continue
            for c in m.groups()[2:]:
                tot[n] += 1
                if min(c[:3]) < 250:
                    per[n] += 1
        for n, k in tot.items():
            s = out.setdefault(n, dict(corners=0, painted=0, files=[]))
            s['corners'] += k
            s['painted'] += per[n]
            if per[n]:
                s['files'].append(str(f))
    return out


def _toolkit(script, args, say):
    """one offline toolkit script -> (its last JSON line as a dict, or None, why)"""
    from . import gamepictures
    probe = gamepictures.probe_folder()
    if probe is None or not (probe / script).is_file():
        return None, 'the offline toolkit with %s is not set up on this install' % script
    r = subprocess.run([sys.executable, '-I', str(probe / script)] + [str(a) for a in args], cwd=str(probe), capture_output=True, text=True, errors='replace')
    last = next((ln for ln in reversed((r.stdout or '').splitlines()) if ln.startswith('{')), '')
    try:
        return json.loads(last), ''
    except ValueError:
        return None, '%s stopped: %s' % (script, ' | '.join(((r.stdout or '') + (r.stderr or '')).strip().splitlines()[-2:])[:300])


def _fmt(v):
    return ('%.6f' % float(v)).rstrip('0').rstrip('.') or '0'


def _grime_layer(zone, work, say):
    """-> (layer dict with 'weight', or None, line). Only a CONSTANT grime map (one layer everywhere) is translated."""
    from . import gamepictures
    d, why = _toolkit('cw_weather_grime.py', [zone], say)
    if d is None:
        return None, '!! weather grime NOT read: %s' % why
    if not d.get('found'):
        return None, 'weather grime: none on this map (%s)' % (d.get('why') or 'no layer table')
    ip, bp = d.get('index_picture') or '', d.get('blend_picture') or ''
    if ip.startswith('$') or bp.startswith('$'):
        return None, 'weather grime: none on this map (index %s, blend %s)' % (ip, bp)
    got, failed, line = gamepictures.fetch([ip, bp], Path(work) / 'grime_maps', say)
    if ip not in got or bp not in got:
        return None, '!! weather grime NOT translated: its index / blend pictures could not be read (%s)' % (failed or line)
    iv = np.unique(np.asarray(Image.open(got[ip]).convert('RGBA'))[..., 0])
    bv = np.unique(np.asarray(Image.open(got[bp]).convert('RGBA'))[..., 0])
    if len(iv) != 1 or len(bv) != 1:
        return None, ('!! weather grime NOT translated: this map paints it in places (%d layer values, %d weights); a painted grime map needs the '
                      'world map in the shader (not built)' % (len(iv), len(bv)))
    k = int(iv[0])
    if k >= len(d['layers']) and int(bv[0]) < len(d['layers']):          # the two pictures the other way round (a weight read as a layer): said
        say('   !! weather grime: the index / blend pictures came the other way round (%d, %d): swapped' % (k, int(bv[0])))
        k, bv = int(bv[0]), iv
    lay = next((x for x in d['layers'] if x['index'] == k), None)
    if k == 0 or lay is None or not bv[0]:
        return None, 'weather grime: none on this map (layer %d everywhere, weight %d)' % (k, int(bv[0]))
    return dict(lay, weight=float(bv[0]) / 255.0), 'weather grime: layer %d over the whole map, weight %.2f, direction %s, tint %s, pictures %s' % (
        k, float(bv[0]) / 255.0, [round(x, 3) for x in lay['vector']], [round(x, 3) for x in lay['tint']], lay['set0'])


def _image_entry(rel, kind):
    e = {'baseImage': rel, 'imageType': 'Texture', 'type': 'image', 'streamable': '1', 'noMipMaps': '0', 'noPicMip': '0', 'mipBase': '1/1', 'mipMode': 'Average'}
    if kind == 'color':
        e.update(semantic='diffuseMap', compressionMethod='compressed no alpha', coreSemantic='sRGB3chAlpha', colorSRGB='1')
    elif kind == 'normal':
        e.update(semantic='normalMap', compressionMethod='compressed', coreSemantic='Normal', colorSRGB='0', glossVarianceScale='1')
    else:
        e.update(semantic='revealMap', compressionMethod='compressed', coreSemantic='Linear1ch', colorSRGB='0')
    return e


def apply(final, name, cache, work, say=print, backup=None):
    """-> (report, not_yet rows). Never raises for a single material."""
    from . import convert, gamepictures, images, skirts, vehicles
    final, work = Path(final), Path(work)
    bo3 = final / 'bo3'
    report, not_yet = dict(schema='cw-bo3-extras-v1', map=name, materials=[], left=[]), []
    rows = skirts._reports(final)
    cand = {}
    for b_low, (cw, b, ty) in sorted(rows.items()):
        row, _ = convert.db_row(cw)
        if not row:
            continue
        c = row[2]
        dc = c.get('const_4ba905a8')
        grime = any(k in c for k in ('weatherGrimeThreshold', 'weatherGrimeHarshness'))
        if dc or grime:
            h = row[3] if len(row) > 3 else None
            cand[cw] = dict(cw=cw, bo3=b, type=ty, consts=c, hash=(h if isinstance(h, str) else ('%x' % h if h else None)), dc=dc, grime=grime)
    # (2026-12-09) painted vertex colours on Cold War's world ground meshes (wc/): Cold War multiplies them, BO3's lit types drop them
    wc_rows = {b_low: v for b_low, v in rows.items() if v[0].lower().startswith('wc/')}
    vcs = {}
    if wc_rows and os.environ.get('CWBO3_VERTEX_COLOUR', '').lower() not in ('0', 'off', 'no'):
        alias = {(k + SUFFIX % name).lower(): k for k in wc_rows}          # a material an earlier run already moved to its copy
        raw_vcs = vertex_colours(bo3 / 'model_export', set(wc_rows) | set(alias))
        for k, st in raw_vcs.items():
            s = vcs.setdefault(alias.get(k, k), dict(corners=0, painted=0, files=[]))
            s['corners'] += st['corners']
            s['painted'] += st['painted']
            s['files'] += st['files']
    for b_low, st in sorted(vcs.items()):
        if not st['painted']:
            continue
        cw, b, ty = wc_rows[b_low]
        t = cand.get(cw)
        if t is None:
            row, _ = convert.db_row(cw)
            t = cand[cw] = dict(cw=cw, bo3=b, type=ty, consts=(row[2] if row else {}), hash=None, dc=None, grime=False)
        t['vc'] = st
    report['vertex_colour'] = {k: dict(corners=v['corners'], painted=v['painted'], files=len(v['files'])) for k, v in vcs.items() if v['painted']}
    if vcs:
        say('   vertex colour: %d of %d world ground materials have painted vertex colours (Cold War multiplies them)' % (
            len(report['vertex_colour']), len(vcs)))
    if not cand:
        say('extras: no material of this map has a detail colour, weather grime or painted vertex colour')
        return report, not_yet
    zone, why, lay, line, imgs = None, '', None, 'weather grime: no material of this map takes it', {}
    if any(t['dc'] or t['grime'] for t in cand.values()):
        zone, why = vehicles.zone_for(cache, say)
        if not zone:
            say('!! DETAIL COLOURS / WEATHER GRIME NOT MADE: the map\'s zone is not known (%s)' % why)
            not_yet.append(dict(what='detail colours and weather grime', why='NOT MADE: ' + why))
            for t in cand.values():
                t['dc'], t['grime'] = None, False
    if zone and any(t['grime'] for t in cand.values()):
        lay, line = _grime_layer(zone, work, say)
    say('   ' + line if not line.startswith('!!') else line)
    report['grime_layer'] = lay
    # (2026-12-09, the user: "it's not in the ent list?") the worldspawn names the map's grime setting (weathergrime_gdt_asset, e.g.
    # t9_weather_mp_nt6_dirt_rocky on Gas Station and Nuketown; none on KGB / ICBM); no other entity carries grime (no volumes). A second
    # witness: when it and the terrain's grime table disagree, said.
    ws = None
    try:
        ents = json.loads((Path(cache) / 'source' / 'entities_offline.json').read_text(encoding='utf8')).get('entities') or []
        ws = next((e['keys'] for e in ents if (e.get('keys') or {}).get('classname') == 'worldspawn'), None)
    except (OSError, ValueError):
        pass
    asset = (ws or {}).get('weathergrime_gdt_asset')
    report['worldspawn_grime_asset'] = asset
    if ws is not None and any(t['grime'] for t in cand.values()):
        if asset and lay is None and not line.startswith('!!'):
            say('!! weather grime: the worldspawn names %s but the terrain holds no grime layer for it: not translated' % asset)
        elif lay is not None and not asset:
            say('   weather grime: the terrain holds a layer but the worldspawn names no grime setting (translated from the terrain\'s table)')
        elif asset:
            say('   weather grime: the worldspawn names %s' % asset)
    if zone:
        db = convert.material_db()
        for t in cand.values():
            if (t['dc'] or t['grime']) and not t['hash'] and t['cw'] in db.index:
                t['hash'] = '%x' % db.hash_of(db.index[t['cw']])
        hs = sorted({t['hash'] for t in cand.values() if t['hash'] and (t['dc'] or t['grime'])})
        imgs, why = _toolkit('cw_material_images.py', [zone] + hs, say) if hs else ({}, '')
        if imgs is None:
            say('!! DETAIL COLOURS / WEATHER GRIME NOT MADE: the materials\' pictures could not be listed (%s)' % why)
            not_yet.append(dict(what='detail colours and weather grime', why='NOT MADE: ' + why))
            imgs = {}
            for t in cand.values():
                t['dc'], t['grime'] = None, False
    # the GDT entries the package defines now
    defs = {}
    for g in sorted((bo3 / 'source_data').rglob('*.gdt')):
        if g.name.lower() == (GDT % name).lower():
            continue
        for (kind, n), (_m, kv) in skirts._entries(g.read_text(encoding='utf8', errors='replace')).items():
            if kind == 'material':
                defs.setdefault(n.lower(), (n, kv))
    plan = []
    for cw, t in sorted(cand.items()):
        ims = {i.get('semantic_hash'): i.get('image') for i in ((imgs.get(t['hash']) or {}).get('images') or [])} if t['hash'] else {}
        dcp = ims.get(SEM_DETAIL_COLOR)
        use_dc = bool(t['dc'] and dcp and not dcp.startswith('$'))
        use_grime = bool(t['grime'] and lay)
        use_vc = bool(t.get('vc'))
        if not use_dc and not use_grime and not use_vc:
            continue
        d = defs.get(t['bo3'].lower())
        if use_vc and not use_dc and not use_grime and d is not None and (d[1].get('materialType') or '').startswith('cw_decal_reveal'):
            continue          # the plug-in's reveal decal types multiply Cold War's vertex colour already (cw_decal_reveal_shared.hlsl)
        why = None
        if d is None:
            why = 'its Black Ops 3 material %s is not defined in the package' % t['bo3']
        elif (d[1].get('materialType') or '') not in BASES:
            why = 'its Black Ops 3 type %s is not one the extra types reproduce (%s)' % (d[1].get('materialType'), ', '.join(BASES))
        elif skirts.constants(cw) is not None:
            why = 'it blends into the terrain (skirt): the skirt type is kept'
        if why:
            report['left'].append(dict(material=t['bo3'], cw=cw, why=why, detail_colour=use_dc, grime=use_grime, vertex_colour=use_vc))
            say('   extras: %s LEFT AS IT IS: %s' % (t['bo3'], why))
            continue
        plan.append(dict(t, d=d, dcp=dcp if use_dc else None, use_dc=use_dc, use_grime=use_grime, use_vc=use_vc,
                         breakup=ims.get(SEM_GRIME_BREAKUP) or '$white_reveal'))
    if not plan:
        for r in report['left']:
            not_yet.append(dict(what='the detail colour / weather grime of %s' % r['material'], why='LEFT AS IT IS: ' + r['why']))
        say('extras: nothing to make (%d left as they are)' % len(report['left']))
        return report, not_yet
    pics = {p['dcp'] for p in plan if p['dcp']} | {p['breakup'] for p in plan if p['use_grime'] and not p['breakup'].startswith('$')}
    if lay and any(p['use_grime'] for p in plan):
        pics |= {v for v in (lay['set0'].get('color'), lay['set0'].get('normal')) if v and not v.startswith('$')}
    got, failed, fline = gamepictures.fetch(sorted(pics), work / 'pictures', say) if pics else ({}, {}, '')
    if fline:
        say('   ' + fline if not fline.startswith('!!') else fline)
    tdir = bo3 / 'texture_assets' / 'cold_war' / name / 'extras'
    img_out = {}

    def picture(src_name, kind):
        """a picture as a BO3 image of this package -> its GDT name, or None (said)"""
        if not src_name or src_name.startswith('$'):
            return src_name
        new = MC.swap_name(src_name, '_cwx')
        if new in img_out:
            return new
        if src_name not in got:
            say('   !! extras: picture %s not read from the game files (%s)' % (src_name, failed.get(src_name, 'not given')))
            return None
        tdir.mkdir(parents=True, exist_ok=True)
        recipe = {'color': 'color_rgb', 'normal': 'normal_z', 'reveal': 'reveal_r'}[kind]
        images.convert(recipe, {}, got[src_name], lambda n: None).save(tdir / (new + '.png'))
        img_out[new] = _image_entry('texture_assets/cold_war/%s/extras/%s.png' % (name, new), kind)
        return new

    gcol = gnor = None
    if lay and any(p['use_grime'] for p in plan):
        gcol = picture(lay['set0'].get('color') or '$white_diffuse', 'color')
        gnor = picture(lay['set0'].get('normal') or '$identitynormalmap', 'normal')
    made, mats_out = [], []
    for p in plan:
        kv = dict(p['d'][1])
        c = p['consts']
        use_dc = p['use_dc'] and picture(p['dcp'], 'color') is not None
        use_grime = p['use_grime'] and gcol is not None and gnor is not None
        brk = picture(p['breakup'], 'reveal') if use_grime else None
        if use_grime and brk is None:
            use_grime = False
        use_vc = p['use_vc']
        if not use_dc and not use_grime and not use_vc:
            report['left'].append(dict(material=p['bo3'], cw=p['cw'], why='its pictures could not be read from the game files'))
            continue
        ty = 'cw_lit_extra' + ('_grime' if use_grime else '') + ('_dc' if use_dc else '') + ('_vc' if use_vc else '')
        kv.update(materialCategory='Geometry Custom', materialType=ty)
        if use_dc:
            sc = c.get('const_4ba905a8') or [1.0, 1.0]
            kv.update(colorMap01=MC.swap_name(p['dcp'], '_cwx'), cg00_x=_fmt(sc[0]), cg00_y=_fmt(sc[1] if len(sc) > 1 else sc[0]))
        if use_grime:
            g = lambda k, dflt: float((c.get(k) or [dflt])[0])  # noqa: E731
            tile = c.get('weatherGrimeBreakUpMapTile') or [1.0, 1.0]
            v, tn = lay['vector'], lay['tint']
            kv.update(colorMap02=gcol, colorMap03=gnor, alphaRevealMap=brk,
                      cg01_x=_fmt(v[0]), cg01_y=_fmt(v[1]), cg01_z=_fmt(v[2]), cg01_w=_fmt(lay['weight']),
                      cg02_x=_fmt(tn[0]), cg02_y=_fmt(tn[1]), cg02_z=_fmt(tn[2]), cg02_w='1',
                      cg03_x=_fmt(g('weatherGrimeHarshness', 1.0)), cg03_y=_fmt(g('weatherGrimeThreshold', 0.0)),
                      cg03_z=_fmt(g('weatherGrimeDetailScaleHeight', 1.0)), cg03_w='0',
                      cg04_x=_fmt(tile[0]), cg04_y=_fmt(tile[1] if len(tile) > 1 else tile[0]))
        nb = MC.swap_name(p['bo3'], SUFFIX % name)
        mats_out.append((nb, kv))
        made.append(dict(material=p['bo3'], as_=nb, cw=p['cw'], type=ty, detail_colour=p['dcp'] if use_dc else None, grime=bool(use_grime),
                         vertex_colour=(dict(corners=p['vc']['corners'], painted=p['vc']['painted']) if use_vc else None),
                         base_type=p['d'][1].get('materialType')))
    # the models that use them: the material renamed inside each model file of this package (as skirts.py)
    renamed, files = {}, 0
    mroot = bo3 / 'model_export'
    from . import pkgindex          # (2026-12-13) only the files whose material records name one of them (the package read once)
    idx = pkgindex.get(mroot) if mroot.is_dir() else None
    for f in idx.files_with({m['material'] for m in made} | {m['as_'] for m in made}) if idx else []:
        try:
            raw = MC.read_bin(f)
        except (OSError, ValueError):
            continue
        new, n_all = raw, 0
        for m in made:
            if MC._padded(m['as_']) in new:
                renamed.setdefault(m['material'], []).append(str(f.relative_to(bo3)))
                continue
            if MC._padded(m['material']) in new:
                new, n = MC.rename_material(new, m['material'], m['as_'])
                if n:
                    renamed.setdefault(m['material'], []).append(str(f.relative_to(bo3)))
                    n_all += n
        if n_all:
            if backup:
                bk = Path(backup) / 'bo3' / f.relative_to(bo3)
                if not bk.exists():
                    bk.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(f, bk)
            MC.write_bin(f, new)
            if MC.read_bin(f) != new:
                raise RuntimeError('extras: %s did not read back as written' % f)
            idx.note(f, new)
            files += 1
    for m in made:
        m['models'] = renamed.get(m['material'], [])
        if not m['models']:
            say('   !! extras: no model of this package uses %s: its copy %s is defined but drawn by nothing' % (m['material'], m['as_']))
    nl = '\r\n'
    out = ['{']
    for n, kv in mats_out:
        out += ['\t"%s" ( "material.gdf" )' % n, '\t{'] + ['\t\t"%s" "%s"' % (k, v) for k, v in kv.items()] + ['\t}']
    for n, kv in img_out.items():
        out += ['\t"%s" ( "image.gdf" )' % n, '\t{'] + ['\t\t"%s" "%s"' % (k, v) for k, v in kv.items()] + ['\t}']
    out.append('}')
    gdt = bo3 / 'source_data' / 'cold_war' / name / (GDT % name)
    gdt.parent.mkdir(parents=True, exist_ok=True)
    gdt.write_bytes((nl.join(out) + nl).encode('utf8'))
    # (2026-12-10, a user's log: "2 custom material types the package uses but does not bring: cw_lit_extra_dc, cw_lit_extra_vc") the types
    # this step gives the materials come WITH the package (definition + shader), as every other step's: a PC without them can use them
    from . import package as _pk
    try:
        report['types_shipped'] = _pk.place_techsets(bo3, [gdt.read_text(encoding='utf8', errors='replace')])
    except Exception as e:          # noqa: BLE001 - the final check of the export names any type still missing
        say('!! extras: its material types were not copied into the package (%s: %s): the final check says which' % (type(e).__name__, e))
    report.update(materials=made, model_files=files, gdt=gdt.name, pictures=sorted(img_out), zone=zone)
    say('extras: %d materials get Cold War\'s detail colour / weather grime / vertex colour (%s), %d model files renamed: %s' % (
        len(made), ', '.join('%d %s' % (sum(1 for m in made if m['type'] == t), t) for t in sorted({m['type'] for m in made})), files,
        ', '.join('%s (%d models)' % (m['material'], len(m['models'])) for m in made[:8]) + (' ...' if len(made) > 8 else '')))
    say('   extras: the grime\'s own roughness is NOT translated (Cold War needs its normal maps\' variance, which BO3 normal maps do not keep): grime keeps the surface\'s gloss')
    for r in report['left']:
        not_yet.append(dict(what='the detail colour / weather grime of %s' % r['material'], why='LEFT AS IT IS: ' + r['why']))
    if any(m['grime'] for m in made):
        not_yet.append(dict(what='the weather grime\'s roughness', why='not translated: the grime keeps the surface\'s own gloss'))
    try:
        (final / 'report').mkdir(parents=True, exist_ok=True)
        (final / 'report' / 'extras_report.json').write_text(json.dumps(report, indent=1), encoding='utf8')
    except OSError:
        pass
    return report, not_yet
