"""EXPERIMENTAL: the sun and the sky of a Cold War map for Black Ops 3, per lighting state.

Cold War keeps, in each sun volume, one block of settings per lighting state (the zm_silver work, light_states/translate_cw_exposure_falloff.py):
    block k at +0x4C + 0x824 * k:   +0x00 the sun's COMPASS DIRECTION (azimuth, degrees)   +0x04 its HEIGHT above the horizon (elevation)
                                    +0x10 sun colour (linear RGB)   +0x1C sun intensity (linear)
                                    +0x28 the name of the sky model   +0x7C / +0x80 the exposure range (EV min / max)
SUN DIRECTION (2026-12-05; until then +0x00 / +0x04 were written as BO3's pitch / yaw: every port's sun came from a wrong direction, Express's
from 3 degrees below the horizon). Evidence: every Cold War sky picture has its sun painted in the CENTRE column, at the height +0x04 says
(Express 45 -> 45.4, Mansion's market sky 36 -> 37.8, Miami's moon 14 -> 13..16 degrees); so +0x04 is the height and +0x00 the direction,
first taken as the direction TOWARD the sun. CHECKED IN GAME 2026-12-06: +0x00 is the direction the light TRAVELS. In Nuketown the user saw
the sun at compass 220 = map yaw 230 (BO3 compass.gsc: north = northyaw 90, headings clockwise, yaw = northyaw - heading); the record says
50 = 230 - 180. So the sun is toward +0x00 + 180 (CWBO3_SUN_FLIP=0 gives the old reading). Black Ops 3: an ssi's pitch / yaw is the direction the light travels (IW angles): Treyarch's 93 sun settings are pitch 120..174
(sun height = 180 - pitch, toward yaw) or 30..60; BO3's default_day 125 / 150 = 55 degrees up. So pitch = 180 - height, yaw = direction.
SKY ROTATION: Black Ops 3's lat-long sky shader (share/raw/shaders_stable/techsetdef_sky_latlong_hdr.hlsl) maps a picture column so that
its centre faces world yaw skyRotation - 90; Cold War's sun sits in the centre column, so the material gets skyRotation = direction + 90 and
the painted sun lines up with the light (assumes the material's skyRotation is the angle in degrees the shader's cos / sin pair is made of).
A block that was never set holds the game's defaults (sky skybox_default_day, EV -32 .. 32): it is not carried.
The sky model's material gives the sky picture (colorMap) and its brightness (skyScale); the picture is BC6H, HDR.

What is written (nothing here needs the game; the Map Kit saved the records and the pictures in <cache>/source):
    texture_assets/cold_war/<map>/sky/cw_<picture>.exr      the sky picture, scaled down to the chosen width (default 2048), still HDR
    source_data/<map>_cw_sky.gdt                            per sky: image + material (BO3's own sky_latlong_hdr type, skyStops = log2 of Cold War's
                                                            skyScale) + model (BO3's own sky dome mesh with that material)
                                                            per lighting state: sun settings (ssi) that start from BO3's default_day and take Cold War's values
The installer puts them into the map it creates: where the map still has the template's default_day / skybox_default_day, these take their place.
The SIZE of the sun volume is not set here: the map export sizes it (skybox.volumes: the play area + 4096 units, map.json 'volumes') and the
installer applies it; skybox.volumes says loudly when it could not.
A state whose sun intensity is 0 (Cold War's sun off) gets enablesun 0, as Treyarch's indoor sun settings. Fog (2026-12-01): the numbers at +0x790
are written as one Black Ops 3 fog asset per lighting state, LABELLED UNVERIFIED (grade.fog); the map's colour grade is its own LUT picture
carried slot for slot (grade.lut). Both are explained in grade.py."""
import json
import math
import os
import re
import struct
from pathlib import Path

from . import grade
from . import lvi

VOLUME, BLOCK0, STRIDE = 0x26A0, 0x4C, 0x824
WIDTHS = (1024, 2048, 4096)
# Black Ops 3's own "default_day" sun settings (source_data/ssi.gdt): what a Cold War state does not say keeps these
DEFAULT_DAY = {'bounceCount': '4', 'colorSRGB': '1 0.976400000000001 0.949000000000001 1', 'dynamicShadow': '1', 'enablesun': '1', 'ev': '15', 'evcmp': '0', 'evmax': '16',
               'evmin': '1', 'lensFlare': '', 'lensFlarePitchOffset': '0', 'lensFlareYawOffset': '0', 'penumbra_inches': '1.5', 'pitch': '125', 'skyboxmodel': 'skybox_default_day',
               'spec_comp': '0', 'stops': '14', 'sunCookieAngle': '0', 'sunCookieIntensity': '0', 'sunCookieLightDefName': '', 'sunCookieOffsetX': '0', 'sunCookieOffsetY': '0',
               'sunCookieRotation': '0', 'sunCookieScale': '0', 'sunCookieScrollX': '0', 'sunCookieScrollY': '0', 'sunVolumetricCookie': '0', 'type': 'ssi', 'yaw': '150'}
IMAGE = {'baseImage': '', 'clampU': '1', 'clampV': '1', 'colorSRGB': '0', 'compressionMethod': 'compressed', 'coreSemantic': 'HDR', 'imageType': 'Texture', 'mipBase': '1/1',
         'mipMode': 'Average', 'noMipMaps': '1', 'noPicMip': '1', 'semantic': 'HDR', 'streamable': '1', 'type': 'image'}
MATERIAL = {'materialType': 'sky_latlong_hdr', 'materialCategory': 'Geometry', 'template': 'material.template', 'surfaceType': '<none>', 'usage': '<not in editor>', 'sort': 'sky',
            'skyFogFraction': '1', 'skyHalfSpace': '1', 'skyRotation': '0', 'skySize': '8000', 'colorMap': '', 'skyStops': '0'}
MODEL = {'filename': 't6_props\\\\vista\\\\skybox\\\\t6_skybox.xmodel_bin', 'type': 'rigid', 'scale': '1', 'materials': 'mtl_skybox_default\\r\\n', 'skinOverride': ''}


def sun_flipped():
    """(2026-12-06) Cold War's +0x00 is the direction the light TRAVELS: the sun is toward +0x00 + 180 (the user in Nuketown: the sun at
    compass 220 = map yaw 90 - 220 = 230 with northyaw 90 (BO3 compass.gsc), the record says 50). CWBO3_SUN_FLIP=0 gives the old reading."""
    return os.environ.get('CWBO3_SUN_FLIP', '').strip() != '0'


def sun_direction(s):
    """a lighting state's Cold War sun -> (BO3 ssi pitch, BO3 ssi yaw, the direction toward the sun in degrees) (module text "SUN DIRECTION")"""
    az = float(s['azimuth']) + (180.0 if sun_flipped() else 0.0)
    az %= 360.0
    return 180.0 - float(s['elevation']), az, az


def sky_rotation(azimuth):
    """BO3 sky material skyRotation that turns a Cold War sky (its sun in the centre column) to face the sun (module text "SKY ROTATION")"""
    return (float(azimuth) + 90.0) % 360.0


def srgb(c):
    c = max(0.0, min(1.0, float(c)))
    return c * 12.92 if c <= 0.0031308 else 1.055 * c ** (1 / 2.4) - 0.055


def states(raw):
    """one sun volume record -> [dict per lighting state that is set]"""
    out = []
    for k in range(4):
        o = BLOCK0 + k * STRIDE
        if o + 0x84 > len(raw):
            break
        f = lambda x: struct.unpack_from('<f', raw, o + x)[0]          # noqa: E731
        d = dict(state=k, azimuth=f(0), elevation=f(4), color=[f(0x10), f(0x14), f(0x18)], intensity=f(0x1C), evmin=f(0x7C), evmax=f(0x80),
                 sky=raw[o + 0x28:o + 0x68].split(b'\0')[0].decode('latin1'))
        d['set'] = not (d['sky'] in ('', 'skybox_default_day') and d['evmin'] <= -31 and d['evmax'] >= 31)
        if o + 0x7B8 <= len(raw):          # the candidate height-fog numbers (fog_candidate)
            d['fog_raw'] = list(struct.unpack_from('<10f', raw, o + 0x790))
        if all(math.isfinite(x) for x in [d['azimuth'], d['elevation'], d['intensity'], d['evmin'], d['evmax']] + d['color']):
            out.append(d)
    return out


def fog_candidate(s):
    """REPORT ONLY, NOT WRITTEN. Ten numbers at +0x790 of a lighting-state block that look like a height fog (2026-11-28, the 6 set states of
    4 maps: mp_sm_game_show 1500 -650 15000 25000 0 2000 0.12 (106 116 134); mp_central 1400 0 5000 600 0 1600 1 (187 208 256); zm_silver
    normal 250 -1700 5000 770 0 800 0.9 (208 226 252), Dark Aether 250 300 3000 400 0 400 0.29 (7 17 100: its purple); mp_sm_vault 5000 0 10000
    25 1 25 1 (0 0 0: no fog); a block never set: 0 -1.28e6 100 4 0 4 0 (1 1 1)). The order of BO3's fog.gdf (basedist, baseheight, halfdist,
    halfheight, fogopacity, fogcolor x fogintensity) fits, but no number was checked against the game: that is why nothing is written."""
    r = s.get('fog_raw')
    if not r or not all(math.isfinite(x) for x in r) or r[1] <= -1e6:
        return None
    return dict(p790=r[0], p794=r[1], p798=r[2], p79c=r[3], p7a0=r[4], p7a4=r[5], p7a8=r[6], colour_times_brightness=r[7:10],
                guess='basedist, baseheight, halfdist, halfheight, ?, ?, fogopacity, fogcolor x fogintensity (NOT CHECKED)')


def sky_scale(mat_txt):
    """the sky material's text -> (colour picture name, skyScale or None)"""
    text = Path(mat_txt).read_text(encoding='utf8', errors='replace')
    img = re.search(r'^colorMap,(\S+)', text, re.M)
    sc = re.search(r'^skyScale,float,([-\d.eE+]+)', text, re.M)
    return (img.group(1) if img else None), (float(sc.group(1)) if sc else None)


def read_picture(path):
    """the sky picture -> (rgb float32 (h, w, 3), w, h): BC6H as the game stores it, or an uncompressed float DDS (RGBA16F 10 / RGBA32F 2: the
    physically based skies that the offline reader cw_sky.py renders, their material binds no picture)"""
    import numpy as np
    from . import bc6h
    d = Path(path).read_bytes()
    if d[:4] == b'DDS ' and d[84:88] == b'DX10' and struct.unpack_from('<I', d, 128)[0] in (2, 10):
        h, w = struct.unpack_from('<II', d, 12)
        fmt = struct.unpack_from('<I', d, 128)[0]
        dt, n = ('<f2', 2) if fmt == 10 else ('<f4', 4)
        if len(d) < 148 + w * h * 4 * n:
            raise ValueError('the picture is cut short: %s' % path)
        px = np.frombuffer(d, dt, w * h * 4, 148).reshape(h, w, 4)
        return px[..., :3].astype(np.float32), w, h
    return bc6h.decode_dds(path)


def gdt_entry(name, gdf, kv):
    return '\t"%s" ( "%s" )\n\t{\n%s\n\t}\n' % (name, gdf, '\n'.join('\t\t"%s" "%s"' % (k, kv[k]) for k in sorted(kv)))


def run(o, say=print):
    want_grade = bool(getattr(o, 'grade', False))          # LUT / fog / vbloom / vcolor: EXPERIMENTAL, off by default (2026-12-01, the user)
    """sky  --cache MAP_KIT_CACHE  --out FOLDER  --name NAME  [--sky-width 1024|2048|4096]   -> 0, and <out>/sky_report.json"""
    from . import bc6h
    say('EXPERIMENTAL: sun and sky. The values are Cold War\'s own per lighting state (the sun volume\'s size comes from the map export\'s play area).')
    cache, out, name = Path(o.cache), Path(o.out), o.name
    width = int(getattr(o, 'sky_width', None) or 2048)
    width = width if width in WIDTHS else 2048
    src = cache / 'source'
    not_yet, rep = [], dict(schema='cw-bo3-sky-v1', experimental=True, map=name, states=[], skies=[], width=width)
    try:
        vols = json.loads((src / 'sun_volumes.json').read_text(encoding='utf8'))
    except (OSError, ValueError):
        vols = []
    if not vols:
        say('!! SUN AND SKY NOT MADE: this map\'s cache has no sun volume records (it was made before they were kept). Load the map in Cold War and export again.')
        rep['error'] = 'no sun volume records in the cache'
        (out / 'sky_report.json').write_text(json.dumps(rep, indent=1), encoding='utf8')
        return 2
    per_vol = []
    for v in vols:
        try:
            per_vol.append([s for s in states(bytes.fromhex(v.get('RawHeaderHex') or '')) if s['set']])
        except ValueError:
            per_vol.append([])
    use = next((i for i, s in enumerate(per_vol) if s), None)
    if use is None:
        say('!! SUN AND SKY NOT MADE: none of the %d sun volumes of this map has a lighting state that is set.' % len(vols))
        rep['error'] = 'no lighting state is set in any sun volume'
        (out / 'sky_report.json').write_text(json.dumps(rep, indent=1), encoding='utf8')
        return 2
    others = [i for i, s in enumerate(per_vol) if s and i != use]
    if others:
        not_yet.append(dict(what='the sun settings of %d more sun volumes' % len(others), why='Black Ops 3 gets one set of sun settings from this export (those of sun volume %d); the others are in sky_report.json' % use))
    sts = per_vol[use]
    tex_rel = 'texture_assets\\\\cold_war\\\\%s\\\\sky\\\\' % name
    tex = out / 'bo3' / 'texture_assets' / 'cold_war' / name / 'sky'
    entries, images, models = [], {}, {}
    for s in sts:          # one sky model per Cold War sky model; pictures shared between them are written once
        cw = s['sky']
        if cw in models or cw in ('', 'skybox_default_day'):
            continue
        d = src / 'sky' / cw
        mats = sorted(d.glob('*.txt')) if d.is_dir() else []
        dds = sorted(d.glob('*.dds')) if d.is_dir() else []
        if not mats or not dds:
            not_yet.append(dict(what='the sky "%s"' % cw, why='its material or its picture is not in the cache: that lighting state keeps Black Ops 3\'s default sky'))
            say('!! the sky "%s" is not in the cache: its lighting state keeps Black Ops 3\'s default sky' % cw)
            continue
        pic, scale = sky_scale(mats[0])
        route = re.search(r'^SkyRoute: (.+)$', mats[0].read_text(encoding='utf8', errors='replace'), re.M)          # written by the offline reader cw_sky.py
        route = route.group(1).strip() if route else 'greyhound'
        if route != 'greyhound':
            say('   the sky "%s" came from the game files, route %s' % (cw, route))
        f = next((x for x in dds if x.stem == pic), dds[0])
        img = 'cw_%s' % f.stem
        if img not in images:
            try:
                rgb, w, h = read_picture(f)
            except (ValueError, OSError) as e:
                not_yet.append(dict(what='the sky "%s"' % cw, why='its picture could not be read (%s): that lighting state keeps the default sky' % e))
                say('!! the picture of the sky "%s" could not be read: %s' % (cw, e))
                continue
            small = bc6h.halve(rgb, width)
            tex.mkdir(parents=True, exist_ok=True)
            bc6h.write_exr(tex / (img + '.exr'), small)
            images[img] = dict(source=f.name, source_size=[w, h], size=[int(small.shape[1]), int(small.shape[0])], brightest=float(small.max()))
            entries.append(gdt_entry(img, 'image.gdf', dict(IMAGE, baseImage=tex_rel + img + '.exr')))
            say('   sky picture %s: %d x %d -> %d x %d (HDR kept, brightest value %.1f)' % (f.stem, w, h, small.shape[1], small.shape[0], small.max()))
            if not small.max() > 0:
                say('!! the sky picture %s is BLACK: in Cold War this sky is black in that lighting state (a physically based sky whose sun is off)' % f.stem)
        stops = math.log2(scale) if scale and scale > 0 else 0.0
        if not scale:
            not_yet.append(dict(what='the brightness of the sky "%s"' % cw, why='its material does not say it (skyScale): written at 0 stops, set skyStops on the material yourself'))
        mat, model = 'mtl_cw_%s' % cw, 'cw_%s' % cw
        rot = sky_rotation(sun_direction(s)[2])          # the painted sun (centre column) toward the light (module text "SKY ROTATION")
        turned = sorted({round(sun_direction(x)[2], 2) for x in sts if x['sky'] == cw})
        if len(turned) > 1:
            say('!! the sky "%s" is used by lighting states whose sun comes from different directions (%s degrees): it is turned for the first (skyRotation %g)' % (cw, ', '.join('%g' % a for a in turned), rot))
        entries.append(gdt_entry(mat, 'material.gdf', dict(MATERIAL, colorMap=img, skyStops='%g' % round(stops, 4), skyRotation='%g' % round(rot, 3))))
        entries.append(gdt_entry(model, 'xmodel.gdf', dict(MODEL, skinOverride='mtl_skybox_default %s\\r\\n' % mat)))
        models[cw] = model
        rep['skies'].append(dict(cold_war=cw, model=model, material=mat, picture=img, sky_scale=scale, sky_stops=round(stops, 4), sky_rotation=round(rot, 3), route=route))
    ssi, fogs = {}, {}
    for s in sts:
        nm = 'cw_%s_state%d' % (name, s['state'] + 1)
        kv = dict(DEFAULT_DAY)
        kv.update(colorSRGB='%.6g %.6g %.6g 1' % tuple(srgb(c) for c in s['color']),          # Cold War's colour is linear; this field is sRGB
                  pitch='%.6g' % sun_direction(s)[0], yaw='%.6g' % sun_direction(s)[1], stops='%.6g' % math.log2(max(s['intensity'], 1e-6)),
                  evmin='%.6g' % s['evmin'], evmax='%.6g' % s['evmax'], evcmp='0', skyboxmodel=models.get(s['sky'], DEFAULT_DAY['skyboxmodel']))
        if not s['intensity'] > 0:
            # Cold War's sun is OFF in this state (intensity 0: mp_sm_game_show, mp_central, mp_sm_vault 2026-11-28). Treyarch turns the sun off
            # the same way on its indoor maps (source_data/ssi.gdt: 12 of 93 sun settings have enablesun 0, e.g. cp_mi_sing_newworld_subway);
            # a sun left on at -20 stops is still traced when the map is lit and still draws sun shadows, for no light.
            kv['enablesun'] = '0'
            say('   lighting state %d: Cold War\'s sun is OFF (intensity 0): written as enablesun 0' % (s['state'] + 1))
        fog = fog_candidate(s)
        if fog:
            rep.setdefault('fog_candidates', []).append(dict(lighting_state=s['state'] + 1, **fog))
        fg = grade.fog(s, name) if want_grade else None          # EXPERIMENTAL, UNVERIFIED in game: Cold War's height fog as a Black Ops 3 fog asset (grade.py says why)
        if fg:
            entries.append(gdt_entry(fg[0], 'fog.gdf', fg[1]))
            fogs[s['state']] = fg[0]
            rep.setdefault('fog', []).append(fg[2])
            say('   lighting state %d: fog %s (UNVERIFIED reading): start %s, half distance %s, base height %s, half height %s, opacity %s, intensity %s%s' % (
                s['state'] + 1, fg[0], fg[1]['basedist'], fg[1]['halfdist'], fg[1]['baseheight'], fg[1]['halfheight'], fg[1]['fogopacity'], fg[1]['fogintensity'],
                ' (CLAMPED to Black Ops 3\'s 8192; Cold War has %.5g)' % max(s['fog_raw'][7:10]) if fg[2]['clamped'] else ''))
        entries.append(gdt_entry(nm, 'ssi.gdf', kv))
        ssi[s['state']] = nm
        bp, by, toward = sun_direction(s)
        rep['states'].append(dict(lighting_state=s['state'] + 1, ssi=nm, sun_direction_cold_war=s['azimuth'], sun_height=s['elevation'], sun_toward=toward,
                                  bo3_pitch=bp, bo3_yaw=by, flipped=sun_flipped(), sun_colour_linear=s['color'], sun_intensity=s['intensity'],
                                  ev_min=s['evmin'], ev_max=s['evmax'], cold_war_sky=s['sky'], sky_model=kv['skyboxmodel'], enablesun=kv['enablesun']))
        say('   lighting state %d: sun %.0f degrees up, toward %.0f (BO3 pitch %g yaw %g), intensity %.4g, exposure %.1f .. %.1f, sky %s' % (
            s['state'] + 1, s['elevation'], toward, bp, by, s['intensity'], s['evmin'], s['evmax'], kv['skyboxmodel']))
    lutmat = lvi_grade = None
    if want_grade:          # (2026-12-01) EXPERIMENTAL and OFF unless asked for (--experimental grade): knowledge/sky_grade_fog_lessons.md
        lut_entries, rep['colour_grade'], lut_not_yet, lutmat = grade.lut(cache, out, name, out / '_grade_work', say)          # Cold War's LUT, slot for slot
        entries += lut_entries
        not_yet += lut_not_yet
        rep['grade_file'], lvi_not_yet, lvi_grade = lvi.write_map_grade(out, name, say)
    else:
        lvi_not_yet = []          # share\raw\grades\cw_<map>.lvi: identity colour, stock bloom (lvi.py says why)
    not_yet += lvi_not_yet
    gdt = out / 'bo3' / 'source_data' / ('%s_cw_sky.gdt' % name)
    gdt.parent.mkdir(parents=True, exist_ok=True)
    gdt.write_text('{\n' + ''.join(entries) + '}\n', encoding='utf8', newline='\r\n')
    first = min(ssi)
    # (2026-12-04) no 'size of the sun volume: left as the template' item any more: it was stale since 12-02, when the map export began sizing the
    # sun / umbra / fps-tool volumes (skybox.volumes -> map.json 'volumes', applied by the installer); a volume it cannot size is said there
    if not want_grade:
        not_yet.append(dict(what='colour grade (LUT), fog, bloom / colour grades (vbloom / vcolor)',
                            why='EXPERIMENTAL and OFF: not written; the map keeps Black Ops 3\'s own (ask with --experimental grade). What is known and how to redo it: '
                                'knowledge/sky_grade_fog_lessons.md'))
    elif fogs:
        not_yet.append(dict(what='fog: UNVERIFIED', why='Cold War\'s fog is written (%s) from a reading of its lighting block that was NOT checked in game (field order, brightness units, '
                            'one number not carried); worldspawn "fsi" gets lighting state %d\'s. No volume_worldfog is made, so the fog of the other lighting states (%s) is '
                            'defined but not placed, and no sun fog / atmosphere fog is carried (not decoded)' % (', '.join(fogs.values()), min(fogs) + 1,
                                                                                                                 ', '.join(str(k + 1) for k in fogs if k != min(fogs)) or 'none')))
    else:
        not_yet.append(dict(what='fog', why='Cold War has no fog in the lighting states read (opacity 0) or none could be read: Black Ops 3\'s "default" (no fog) stays'))
    if want_grade: not_yet.append(dict(what='Black Ops 3\'s bloom and colour grades (vbloom / vcolor)', why='Cold War has no .lvi-like grade that was found (its "fxgrade" and the per-state "klf" '
                        'assets are not decoded); the map\'s own colour grade is carried by its LUT. Where the map still has the template\'s, the STOCK grade %s is set as a '
                        'LABELLED FALLBACK (not Cold War\'s look; "none" does not link)' % grade.STOCK_GRADE))
    smap = dict(ssi=ssi[first], ssi_by_state={str(k + 1): v for k, v in ssi.items()}, skyboxmodel=models.get(sts[0]['sky']) or '')
    if want_grade:
        smap.update(vbloom=grade.STOCK_GRADE, vcolor=grade.STOCK_GRADE, grade_is_fallback=True)
    if fogs:
        smap.update(fsi=fogs[min(fogs)], fsi_by_state={str(k + 1): v for k, v in fogs.items()}, fog_verified=False)
    if lutmat:
        smap.update(lutmaterial=lutmat)
    if lvi_grade:          # informational: the installer still sets the stock vbloom / vcolor above (t7.def.json lists stock names only)
        smap.update(grade_lvi=lvi_grade, grade_lvi_colour='identity', grade_lvi_bloom='stock %s' % lvi.TEMPLATE)
    rep.update(gdt=str(gdt), pictures=images, not_exportable_yet=not_yet, map=smap, sun_volume=use)
    (out / 'sky_report.json').write_text(json.dumps(rep, indent=1), encoding='utf8')
    say('sun and sky: %d lighting states, %d skies  ->  %s' % (len(ssi), len(models), gdt))
    for x in not_yet:
        say('   NOT EXPORTABLE YET: %s: %s' % (x['what'], x['why']))
    return 0
