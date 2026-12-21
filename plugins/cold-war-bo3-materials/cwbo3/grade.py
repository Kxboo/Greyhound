"""EXPERIMENTAL: Cold War's colour grade (its LUT) and its fog, for Black Ops 3. Called by sky.py; everything it makes goes into <map>_cw_sky.gdt.

COLOUR GRADE (decoded 2026-12-01, offline, mp_nuketown6 + wz_zoo):
  * The Cold War map names its grade in worldspawn: "lutmaterial" "lut_<zone>" (mp_nuketown6: lut_mp_nuketown6; entity capture
    <cache>/source/entities/entitylist/class_worldspawn.json and the zone's own entity list). Its picture is "i_lut_<zone>" (both names are in the
    name database; the picture is found in the prepared zone by that name's hash).
  * The picture is 1024 x (32 * slots), DXGI format 24 (R10G10B10A2_UNORM), stored whole in the zone (no mip table, the pixels follow the
    0xD0-byte record). Layout = Black Ops 3's LutTpage exactly: one 1024x32 row per LUT slot, 32 tiles of 32x32, red rises with x in a tile,
    green with y, blue with the tile number. Checked on Cold War's own identity_lut_win (1024x32: an identity) and on slot 4 of mp_nuketown6 and
    wz_zoo (an identity, largest difference 4 of 1023). mp_nuketown6: slots 1-3 graded, 4 identity, 5-32 empty (all zero).
  * Black Ops 3 reads the same layout (texture_assets\\luts.gdt, luts_t7_zm_factory: image semantic LutTpage, uncompressed, not sRGB;
    1024x1024 8-bit tif), so the picture is carried slot for slot: 10 bit -> 8 bit, empty slots filled with an identity (Black Ops 3 picks a slot
    with lut_index / lut_volume "index"; an all-zero slot would turn the screen black).
  NOT CHECKED: which slot Cold War shows in which lighting state (slot 1 is taken as the map's own; Black Ops 3's default is the first row too),
  and that both games feed the LUT the same encoded colour (both are display-referred LUTs after the tonemap, by name and use).
  Not found / not decoded: Cold War's "fxgrade" (mp_nuketown6/mp_nuketown6_main_fxg9) and "sdr_trim" (..._trim_lgt9) are named in worldspawn but
  are not assets of the map's zone under those names' hashes; each lighting state block names a "klf" asset by GUID at +0x518 (undecoded).
  So Black Ops 3's vbloom / vcolor (.lvi grades) have NO Cold War source: a stock grade is written as a LABELLED FALLBACK (STOCK_GRADE).

FOG (lighting-state block +0x790..+0x7B4; the same block is in the zone's "lighting" asset offline, byte for byte):
  Cold War's runtime fog is Black Ops 3's: the same CoreFogConstants (K0, expMul, expAdd, heightFalloff, skyK0, skyHeightFalloff, fogColor.a =
  opacity) in Cold War's shaders (cw_offline_probe\\cw_dxil) and in BO3's lib/globals.hlsl. The ten authored numbers are read as
  basedist, baseheight, halfdist, halfheight, (sky fog amount?), sky half height, fogopacity, colour x brightness (linear):
    a never-set block reads 0, -1.28e6, 100, 4, 0, 4, 0, (1 1 1): opacity 0 = no fog, as BO3's own "default" (fogopacity 0)
    sky half height equals half height in 4 of 7 states (offset 0): BO3 skyhalfheightoffset = p7a4 - p79c
    colour x brightness is in the sun's units (Nuketown 6152..11402 next to a sun of 8002): fogintensity = its largest channel, fogcolor =
    sRGB of colour / largest (BO3 default fogcolor 0.7354 = sRGB of 0.5: the field is sRGB).
  NOT CHECKED IN GAME (Cold War could not be run for it): the field order, the units of the brightness, p7a0. Written, labelled UNVERIFIED.
"""
import json
import math
import os
import struct
import subprocess
import sys
from pathlib import Path

STOCK_GRADE = 'mp_havoc'          # share\raw\grades\mp_havoc.lvi: the most neutral stock grade decoded (lut_fog_research.md A1); NOT Cold War's
FOG_MAX_INTENSITY = 8192.0        # deffiles\fog.awi: fogintensity 0..8192
# Black Ops 3's own "default" fog (source_data\fog.gdt, first entry): every field a Cold War fog does not set keeps these
FOG_DEFAULT = {'albedo': '1', 'atmosphereextinctionstrength': '0', 'atmospherefog': '0', 'atmospherefogcolor': '0.11 0.49 0.84 1', 'atmospherefogdensity': '1',
               'atmospherehazebasedist': '0', 'atmospherehazecolor': '0.87 0.49 0.08 1', 'atmospherehazedensity': '0.5', 'atmospherehazefadedist': '0',
               'atmospherehazespread': '0.01', 'atmosphereinscatterstrength': '17', 'atmospherepbramount': '1', 'atmospheresunenabled': '1', 'basedist': '0',
               'baseheight': '1', 'densityscaler': '1', 'distribution': '0.8', 'extcolor': '1 1 1 1', 'fogcolor': '0.735356983052449 0.735356983052449 0.735356983052449 1.0',
               'fogintensity': '1', 'fogopacity': '0', 'halfdist': '1024', 'halfheight': '1', 'litfog': '0', 'maxlitomnispotfogdistance': '2000',
               'maxlitsunfogdistance': '2000', 'probebakelitfogdensityscaler': '1', 'probebakeworldfogdensityscaler': '1', 'probecontributionscaler': '1',
               'skyhalfheightoffset': '0', 'suncoloroverride': '1 1 1 1', 'suncoloroverridenenabled': '0', 'sunfog': '1', 'sunfogcolor': '1 1 1 1.0', 'sunfoginner': '0',
               'sunfogintensity': '1', 'sunfogopacity': '0', 'sunfogouter': '45', 'sunintensityscale': '0', 'sunpitchoffset': '0', 'sunyawoffset': '0', 'type': 'fog',
               'worldfog': '1', 'worldfogskysize': '65000'}

_FETCH = r'''
import json, os, struct, sys
sys.path.insert(0, os.getcwd())
from cw_pzones import PZones
from cw_pictures import name_hash
name, out = sys.argv[1], sys.argv[2]
try:
    z = PZones(lazy=True).base
    raw, p = z._record(('h', name_hash(name)))
except Exception as e:
    print(json.dumps(dict(error='%s: %s' % (type(e).__name__, e)))); sys.exit(0)
if raw is None:
    print(json.dumps(dict(error='not in any prepared zone (%s)' % p))); sys.exit(0)
fmt = struct.unpack_from('<I', raw, p + 0x9c)[0]; w, h = struct.unpack_from('<HH', raw, p + 0xa0); size = struct.unpack_from('<I', raw, p + 0x98)[0]
if fmt != 24 or z.mip_table(raw, p) or size != w * h * 4 or w != 1024 or h % 32 or p + 0xD0 + size > len(raw):
    print(json.dumps(dict(error='not a LUT picture as decoded (format %d, %dx%d, %d bytes, mip table %d)' % (fmt, w, h, size, z.mip_table(raw, p))))); sys.exit(0)
open(out, 'wb').write(bytes(raw[p + 0xD0:p + 0xD0 + size]))
print(json.dumps(dict(width=w, height=h, format=fmt)))
'''


def srgb(c):
    c = max(0.0, min(1.0, float(c)))
    return c * 12.92 if c <= 0.0031308 else 1.055 * c ** (1 / 2.4) - 0.055


def worldspawn(cache):
    """Cold War's worldspawn keys from the Map Kit's entity capture, or {}"""
    f = Path(cache) / 'source' / 'entities' / 'entitylist' / 'class_worldspawn.json'
    try:
        d = json.loads(f.read_text(encoding='utf8'))
        return dict((d[0] if isinstance(d, list) else d).get('Properties') or {})
    except (OSError, ValueError, IndexError, AttributeError):
        return {}


def fog(s, name):
    """one lighting state -> (fog asset name, fog.gdf keys, report) or None when Cold War has no fog there (opacity 0 or a block never set)"""
    r = s.get('fog_raw')
    if not r or not all(math.isfinite(x) for x in r) or r[1] <= -1e6 or not r[6] > 0:
        return None
    rgb = [max(0.0, x) for x in r[7:10]]
    peak = max(rgb)
    inten = min(peak, FOG_MAX_INTENSITY)
    col = [srgb(x / peak) if peak > 0 else 0.0 for x in rgb]
    nm = 'cw_%s_fog_state%d' % (name, s['state'] + 1)
    kv = dict(FOG_DEFAULT)
    kv.update({'type': 'fog', 'worldfog': '1', 'sunfog': '0', 'atmospherefog': '0', 'litfog': '0',
          'basedist': '%g' % max(0.0, r[0]), 'baseheight': '%g' % r[1], 'halfdist': '%g' % max(1.0, r[2]), 'halfheight': '%g' % max(1.0, r[3]),
          'skyhalfheightoffset': '%g' % (r[5] - r[3]), 'fogopacity': '%g' % min(1.0, r[6]),
          'fogcolor': '%.6g %.6g %.6g 1' % tuple(col), 'fogintensity': '%.6g' % inten, 'worldfogskysize': '65000'})
    rep = dict(lighting_state=s['state'] + 1, fog=nm, verified=False, cold_war=dict(p790=r[0], p794=r[1], p798=r[2], p79c=r[3], p7a0=r[4], p7a4=r[5], p7a8=r[6],
               colour_times_brightness=r[7:10]), bo3={k: kv[k] for k in ('basedist', 'baseheight', 'halfdist', 'halfheight', 'skyhalfheightoffset', 'fogopacity', 'fogcolor', 'fogintensity')},
               clamped=peak > FOG_MAX_INTENSITY, not_carried='p7a0 (%g: meaning unknown, maybe the sky\'s share of the fog)' % r[4])
    return nm, kv, rep


def probe_folder():
    from . import gamepictures
    return gamepictures.probe_folder()


def write_tif(path, rgb):
    """8-bit RGB, uncompressed baseline TIFF (no outside library)"""
    h, w = rgb.shape[:2]
    data = rgb.astype('uint8').tobytes()
    tags = [(256, 3, 1, w), (257, 3, 1, h), (258, 3, 3, None), (259, 3, 1, 1), (262, 3, 1, 2), (273, 4, 1, None), (277, 3, 1, 3),
            (278, 3, 1, h), (279, 4, 1, len(data)), (284, 3, 1, 1)]
    ifd_at = 8
    extra_at = ifd_at + 2 + 12 * len(tags) + 4
    bits_at, data_at = extra_at, extra_at + 6
    out = bytearray(b'II*\0' + struct.pack('<I', ifd_at) + struct.pack('<H', len(tags)))
    for tag, typ, cnt, val in tags:
        if tag == 258:
            val = bits_at
        elif tag == 273:
            val = data_at
        out += struct.pack('<HHI', tag, typ, cnt) + (struct.pack('<HH', val, 0) if typ == 3 and cnt == 1 else struct.pack('<I', val))
    out += struct.pack('<I', 0) + struct.pack('<HHH', 8, 8, 8) + data
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_bytes(bytes(out))


def tpage(raw, w, h):
    """Cold War's R10G10B10A2 LUT picture -> (1024x1024x3 uint8 for Black Ops 3, per-slot report)"""
    import numpy as np
    u = np.frombuffer(raw, '<u4').reshape(h, w)
    px = np.stack([u & 1023, (u >> 10) & 1023, (u >> 20) & 1023], -1).astype(np.float64)
    ramp = np.arange(32) * 1023.0 / 31.0
    ident = np.zeros((32, 1024, 3))
    ident[..., 0] = np.tile(ramp, 32)[None, :]
    ident[..., 1] = ramp[:, None]
    ident[..., 2] = np.repeat(ramp, 32)[None, :]
    out, slots = np.zeros((1024, 1024, 3)), []
    for k in range(32):
        src = px[32 * k:32 * k + 32] if 32 * k + 32 <= h else None
        if src is None or not src.any():
            out[32 * k:32 * k + 32] = ident
            slots.append(dict(slot=k + 1, cold_war='empty' if src is not None else 'not in the picture', written='identity'))
            continue
        out[32 * k:32 * k + 32] = src
        d = float(np.abs(src - ident).mean())
        slots.append(dict(slot=k + 1, cold_war='identity' if d < 4 else 'graded', mean_difference_from_identity_of_1023=round(d, 1), written='Cold War\'s'))
    return np.clip(np.rint(out * 255.0 / 1023.0), 0, 255).astype('uint8'), slots


def lut(cache, out, name, work, say=print):
    """-> (gdt entries, report dict, not_yet list, lutmaterial name or None)"""
    ws = worldspawn(cache)
    not_yet, rep = [], dict(verified_layout=True, verified_slot_choice=False, worldspawn={k: ws[k] for k in ('lutmaterial', 'fxgrade', 'sdr_trim', 'sdr_trim_1', 'sdr_trim_2', 'fsi') if k in ws})
    mat = ws.get('lutmaterial')
    if not mat:
        not_yet.append(dict(what='Cold War\'s colour grade (LUT)', why='the cache has no worldspawn "lutmaterial" (entities not captured): Black Ops 3\'s luts_t7_default stays'))
        return [], rep, not_yet, None
    img = 'i_' + mat
    probe = probe_folder()
    if probe is None:
        not_yet.append(dict(what='Cold War\'s colour grade %s' % mat, why='the game-files reader is not set up (cw_probe): its picture %s could not be read, Black Ops 3\'s luts_t7_default stays' % img))
        return [], rep, not_yet, None
    work = Path(work)
    work.mkdir(parents=True, exist_ok=True)
    rawf = work / (img + '.r10g10b10a2')
    say('   colour grade: reading Cold War\'s LUT picture %s from the game files...' % img)
    from . import zones as _zones          # (2026-12-08, the standard) the LUT picture's zone prepared when this PC has not prepared it
    _zones.prepare_holders('image', [img], 'the colour grade picture', say)
    r = subprocess.run([sys.executable, '-I', '-c', _FETCH, img, str(rawf)], cwd=str(probe), capture_output=True, text=True, errors='replace')
    try:
        info = json.loads((r.stdout.strip().splitlines() or ['{}'])[-1])
    except ValueError:
        info = dict(error='the reader stopped: %s' % (r.stdout + r.stderr)[-300:])
    if info.get('error') or not rawf.is_file():
        not_yet.append(dict(what='Cold War\'s colour grade %s' % mat, why='its picture %s could not be read (%s): Black Ops 3\'s luts_t7_default stays' % (img, info.get('error') or 'no file')))
        return [], rep, not_yet, None
    px, slots = tpage(rawf.read_bytes(), info['width'], info['height'])
    # (2026-12-07, the user: "why aren't we renaming the custom one when we can? How will we ensure we don't overwrite previous ones") named
    # after the BLACK OPS 3 MAP, in Treyarch's pattern (luts_t7_zm_factory / img_luts_t7_zm_factory): luts_cw_<map>. Before, the names came
    # from Cold War's zone (cw_lut_mp_mp_central for mp_icbm, cw_lut_mp_sm_finance for mp_kgb): Radiant's list did not say which map, two
    # ports of one Cold War map (zm_nuke + zm_nuke_b) defined the SAME asset - BO3 keeps the first definition it finds, so one port showed the
    # other's grade - and `cw_bo3.py rename` could not follow it (it rewrites the map name; the zone name was not it).
    lut_name = 'luts_cw_%s' % name
    rel = 'texture_assets\\\\cold_war\\\\%s\\\\lut\\\\%s.tif' % (name, lut_name)
    write_tif(Path(out) / 'bo3' / 'texture_assets' / 'cold_war' / name / 'lut' / ('%s.tif' % lut_name), px)
    image, material = 'img_' + lut_name, lut_name
    from .sky import gdt_entry
    entries = [gdt_entry(image, 'image.gdf', {'baseImage': rel, 'clampU': '0', 'clampV': '0', 'colorSRGB': '0', 'compressionMethod': 'uncompressed', 'coreSemantic': 'LutTpage',
                                             'imageType': 'Texture', 'mipBase': '1/1', 'mipMode': 'Average', 'noMipMaps': '0', 'semantic': 'LutTpage', 'streamable': '1', 'type': 'image'}),
               gdt_entry(material, 'material.gdf', {'materialCategory': 'Filters', 'materialType': 'create_lut2dv', 'customString': 'create_lut2dv', 'customTemplate': 'mtl_custom',
                                                    'template': 'material.template', 'colorMap14': image, 'texTile14': 'no tile', 'filterColor14': 'linear (mip linear)',
                                                    'usage': '<not in editor>', 'surfaceType': '<none>'})]
    graded = [s['slot'] for s in slots if s['cold_war'] == 'graded']
    rep.update(cold_war_material=mat, cold_war_picture=img, picture_size=[info['width'], info['height']], material=material, image=image, slots=slots, graded_slots=graded,
               used_slot=1, note='slot 1 = Black Ops 3 lut_index 1 (the first row); which slot Cold War shows per lighting state is NOT decoded')
    say('   colour grade: Cold War\'s %s -> %s (%d slots carried, graded: %s; empty slots made identity). Slot 1 is used; NOT CHECKED which slot Cold War '
        'shows in each lighting state.' % (mat, material, info['height'] // 32, ', '.join(map(str, graded)) or 'none'))
    if len(graded) > 1:
        not_yet.append(dict(what='which of Cold War\'s %d graded LUT slots belongs to which lighting state' % len(graded),
                            why='not decoded: slot 1 is the map\'s grade in Black Ops 3; the others are in the same picture (lut_index %s) for a lut_volume / pbg_box' % ', '.join(map(str, graded[1:]))))
    try:
        rawf.unlink()
    except OSError:
        pass
    return entries, rep, not_yet, material
