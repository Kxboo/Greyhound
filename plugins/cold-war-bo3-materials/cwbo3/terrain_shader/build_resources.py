"""Pack a bake fixture's resources for the translated composition shader.

Input is the same fixture the bake hands run_composition.exe (texture list,
tile record, layer records, generic/scene constants, distortion). Output:

* atlases of the layer material textures, one family per kind the shader reads
  (colour BC1-sRGB, normal BC7, scalar BC4), each texture at its native size with
  an 8-pixel wrap border so frac() addressing inside a cell filters like a
  wrapping texture, shelf-packed into atlases 8192 wide;
* lossless RGBA8 images of the control textures (height R16 split into two
  bytes, integer maps as their bytes), read with exact Loads in the shader;
* cw_terrain_data.hlsli: the tile record, layer records, constants and the
  per-texture lookup table, as static const tables.

usage: build_resources.py FIXTURE.json OUT_DIR [--name zm_silver]
"""
import argparse
import json
import struct
import sys
from pathlib import Path

import numpy as np
from PIL import Image

import payload

# Textures keep their native size (the bake samples each at its own resolution);
# PAD texels of wrap border make hardware bilinear wrap inside a cell exactly.
ATLAS, PAD = 8192, 8
ATLAS_SLOTS = {'colour': 2, 'normal': 2, 'scalar': 5}
# 99 (BC7 sRGB) is colour too: zm_silver had none, wz_zoo has three.
KINDS = {72: 'colour', 99: 'colour', 98: 'normal', 80: 'scalar'}
KIND_CODE = {'colour': 1, 'normal': 2, 'scalar': 3, 'control': 4}
# Control textures named by the tile record, read with exact Loads.
CONTROL_SLOTS = 8


def tile_image(pixels):
    """Native-size texels with a wrap border, so frac() addressing tiles cleanly."""
    return np.pad(pixels, ((PAD, PAD), (PAD, PAD), (0, 0)), mode='wrap')


def pack(sizes):
    """Shelf-pack padded cells, largest first. sizes: {id: (w, h)} ->
    ({id: (atlas, x, y)} content origins, [(atlas width, used height)])."""
    placed, atlases = {}, []
    x = y = shelf = 0
    for tid in sorted(sizes, key=lambda t: (-sizes[t][1], -sizes[t][0], t)):
        w, h = (s + 2 * PAD for s in sizes[tid])
        if w > ATLAS or h > ATLAS:
            raise ValueError(f'texture {tid} {sizes[tid]} does not fit a {ATLAS} atlas')
        if not atlases or x + w > ATLAS:
            x, y, shelf = 0, y + shelf, 0
        if not atlases or y + h > ATLAS:
            atlases.append(0)
            x = y = shelf = 0
        placed[tid] = (len(atlases) - 1, x + PAD, y + PAD)
        x, shelf = x + w, max(shelf, h)
        atlases[-1] = max(atlases[-1], y + h)
    return placed, [(ATLAS, used) for used in atlases]


def encode_control(array, dxgi):
    """Integer/height control data as exact RGBA8 bytes."""
    if dxgi == 56:  # R16_UNORM: low byte in R, high byte in G
        value = array.astype(np.uint32)
        rgba = np.stack([value & 255, value >> 8, np.zeros_like(value), np.full_like(value, 255)], -1)
    elif dxgi == 42:  # R32_UINT: little-endian bytes
        value = array.astype(np.uint32)
        rgba = np.stack([value & 255, (value >> 8) & 255, (value >> 16) & 255, value >> 24], -1)
    elif dxgi == 62:  # R8_UINT
        value = array.astype(np.uint32)
        rgba = np.stack([value, np.zeros_like(value), np.zeros_like(value), np.full_like(value, 255)], -1)
    else:  # block formats decode to RGBA8 already
        rgba = array
    return rgba.astype(np.uint8)


def hlsl_uint4(rows):
    return ',\n'.join('    uint4(' + ', '.join(f'0x{v:08X}u' for v in row) + ')' for row in rows)


def hlsl_float4(rows):
    out = []
    for row in rows:
        bits = [struct.unpack('<I', struct.pack('<f', v))[0] for v in row]
        out.append('    asfloat(uint4(' + ', '.join(f'0x{b:08X}u' for b in bits) + '))')
    return ',\n'.join(out)


MASK_BITS = {(1, 0): 0, (1, 1): 1, (2, 0): 2, (2, 1): 3, **{(3, i): 4 + i for i in range(5)}}
MASK_CONTROL = 1 << 9


def site_masks(layers, info, sites_path):
    """Per sample site, the atlases its texture id can reach across this map's layers.

    The translator records, for each site, which layer-record word its id comes
    from and the shifts/masks applied. Evaluating that over every layer gives a
    constant mask, so fxc drops the atlas branches a site can never take.
    """
    sites = json.loads(Path(sites_path).read_text(encoding='utf8'))
    words = struct.unpack(f'<{len(layers) // 4}I', layers[:len(layers) // 4 * 4])
    count = len(layers) // 128
    lines = [f'// Per-site atlas masks (bits 0-8 atlases, bit 9 control); {len(sites)} sites.']
    for site in sites:
        word = site['word']
        if word is None:
            continue  # control or static texture: its id folds from the tile table
        mask = 0
        if word != 'weather':  # the bake binds zero weather buffers: no texture
            for layer in range(count):
                value = words[layer * 32 + word]
                for op, operand in site['steps']:
                    value = {'lshr': value >> operand, 'and': value & operand, 'add': value + operand,
                             'shl': value << operand}[op] & 0xFFFFFFFF
                tid = (value - 256) & 0xFFFFFFFF
                if tid < len(info):
                    kind, slot = info[tid][0], info[tid][1]
                    if kind == 4:
                        mask |= MASK_CONTROL
                    elif kind:
                        mask |= 1 << MASK_BITS[(kind, slot)]
        lines.append(f'#define CW_SITE_MASK_{site["site"]} 0x{mask:08X}u')
    return lines


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('fixture', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('--name', default='terrain')
    parser.add_argument('--sites', type=Path, default=Path(__file__).with_name('cw_terrain_composition.sites.json'))
    args = parser.parse_args(argv)
    fixture = json.loads(args.fixture.read_text(encoding='utf8'))
    base = args.fixture.parent

    def resolve(path):
        p = Path(path)
        if not p.is_absolute():
            p = base / p
        return p

    out = args.output
    out.mkdir(parents=True, exist_ok=True)
    tile = resolve(fixture['tile']).read_bytes()
    layers = resolve(fixture['layers']).read_bytes()
    # (2026-12-10, Satellite: kCwLayers 4,112 rows, past Direct3D's 4,096 indexable literals -> "error X4600", the shader cannot compile)
    # the EMPTY records at the end are left out of the table: a read past its end already returns 0 (CwLayerLoad / CwLayerWord), which is
    # what an empty record holds, so every read gives the same value (Satellite: 514 -> 258 records). The branch masks still see one
    # empty record, as they saw the empty ones before, so the compiled branches are the same.
    layers_all = layers
    end = len(layers) - len(layers) % 128
    while end >= 128 and not any(layers[end - 128:end]):
        end -= 128
    if end < len(layers_all) - len(layers_all) % 128:
        print('layer table: %d trailing empty records left out (%d of %d kept): reads past the table give 0, as they held'
              % ((len(layers_all) - len(layers_all) % 128 - end) // 128, end // 128, len(layers_all) // 128), file=sys.stderr)
    layers_masks = layers[:end] + (bytes(128) if end < len(layers_all) - len(layers_all) % 128 else b'')
    layers = layers[:end]
    generic = resolve(fixture['generic']).read_bytes().ljust(256, b'\0')
    scene = resolve(fixture['scene']).read_bytes().ljust(2656, b'\0')
    words = struct.unpack('<79I', tile[:316])
    control_ids = set()
    # (2026-11-30) the control ids are in the four words the bake reads (cw_bake_inputs: 300..312). 288..296 hold other numbers: on Nuketown's
    # town 288 is 28 (where its layers start), which pulled picture 28 (a dirt normal map) out of the normal atlas into a control slot (red ground).
    # 8192 and up are flags (0x2000), not ids.
    for offset in (300, 304, 308, 312):
        word = words[offset // 4]
        control_ids |= {word & 16383, (word >> 14) & 16383}
    # (2026-12-07, mp_sm_gas_station) 4096 (0x1000) is a flag too: an empty control slot (cw_bake_inputs.py says why)
    control_ids = {i for i in control_ids if i and i < 4096}

    entries = {e['id']: e for e in fixture['textures']}
    max_id = max(entries)
    info = [[0, 0, 0, 0] for _ in range(max_id + 1)]
    dims = [[0, 0, 0, 0] for _ in range(max_id + 1)]
    families = {'colour': [], 'normal': [], 'scalar': []}
    controls = []
    for tid, entry in sorted(entries.items()):
        dims[tid] = [entry['width'], entry['height'], entry.get('mips', 1), 0]
        control_like = entry['type'] == 'uint' or entry['format'] not in KINDS
        if tid in control_ids:
            controls.append(tid)
        elif control_like:
            continue   # another mapping's control image (nested maps share one texture list); unused here
        else:
            families[KINDS[entry['format']]].append(tid)
    if len(controls) > CONTROL_SLOTS:
        raise ValueError(f'{len(controls)} control textures exceed {CONTROL_SLOTS} slots: {controls}')

    # (2026-12-02, mp_miami town grid) more pictures of a kind than its atlas slots hold ("normal: 3 atlases exceed the 2 techset slots"; the
    # whole grid fell back to plain colours): the largest pictures of that kind are halved, one at a time, until they fit. Each one is said on
    # stderr. The shader reads each picture's own size (dims), so a halved picture still tiles at its Cold War scale, only less sharp - the same
    # as a picture the game itself gave at half size.
    halved = []
    for kind, ids in families.items():
        while ids and len(pack({t: (entries[t]['width'], entries[t]['height']) for t in ids})[1]) > ATLAS_SLOTS[kind]:
            big = max(ids, key=lambda t: (entries[t]['width'] * entries[t]['height'], t))
            if entries[big]['width'] <= 64 or entries[big]['height'] <= 64:
                break          # nothing left worth halving: the packer below says it does not fit
            entries[big] = dict(entries[big], width=entries[big]['width'] // 2, height=entries[big]['height'] // 2, halved=entries[big].get('halved', 0) + 1)
            dims[big][0], dims[big][1] = entries[big]['width'], entries[big]['height']
            halved.append((kind, big, entries[big]['width'] * 2, entries[big]['height'] * 2))
    for kind, tid, w, h in halved:
        print('!! terrain picture %d (%s) halved from %dx%d to fit the %d %s atlas slots' % (tid, kind, w, h, ATLAS_SLOTS[kind], kind), file=sys.stderr)

    manifest = {'schema': 'superterrain-cw-terrain-resources-v1', 'name': args.name, 'atlases': [], 'controls': []}
    atlas_sizes = {}
    for kind, ids in families.items():
        placed, shapes = pack({tid: (entries[tid]['width'], entries[tid]['height']) for tid in ids})
        if len(shapes) > ATLAS_SLOTS[kind]:
            raise ValueError(f'{kind}: {len(shapes)} atlases exceed the {ATLAS_SLOTS[kind]} techset slots')
        for index, (width, used) in enumerate(shapes):
            height = 1 << max(used - 1, 1).bit_length()  # a power of two keeps the mip chain aligned
            atlas = np.zeros((height, width, 4), np.uint8)
            members = [tid for tid in ids if placed[tid][0] == index]
            for tid in members:
                e = entries[tid]
                if e.get('halved'):          # decoded at its stored size, then halved as many times as the fit asked
                    k = 2 ** e['halved']
                    pixels = payload.decode(resolve(e['file']), e['width'] * k, e['height'] * k, e['format'])
                    mode_img = Image.fromarray(pixels if pixels.ndim == 2 else pixels[..., :4])
                    pixels = np.asarray(mode_img.resize((e['width'], e['height']), Image.BOX))
                else:
                    pixels = payload.decode(resolve(e['file']), e['width'], e['height'], e['format'])
                if pixels.ndim == 2:
                    pixels = np.stack([pixels] * 3 + [np.full_like(pixels, 255)], -1)
                if kind == 'scalar':  # BC4 is single channel: keep it in R, as the shader reads (r, 0, 0, 1)
                    pixels = np.stack([pixels[..., 0]] * 3 + [np.full_like(pixels[..., 0], 255)], -1)
                _, x, y = placed[tid]
                atlas[y - PAD:y + e['height'] + PAD, x - PAD:x + e['width'] + PAD] = tile_image(pixels)
                info[tid] = [KIND_CODE[kind], index, x, y]
            atlas_sizes[KIND_CODE[kind] * 8 + index] = (width, height)
            name = f'{args.name}_cw_{kind}_{index}'
            Image.fromarray(atlas).save(out / f'{name}.png')
            manifest['atlases'].append({'kind': kind, 'index': index, 'file': f'{name}.png', 'textures': members,
                                        'size': [width, height],
                                        'colour_space': 'srgb' if kind == 'colour' else 'linear'})
    for slot, tid in enumerate(controls):
        e = entries[tid]
        array = payload.decode(resolve(e['file']), e['width'], e['height'], e['format'])
        name = f'{args.name}_cw_control_{tid}'
        Image.fromarray(encode_control(array, e['format'])).save(out / f'{name}.png')
        info[tid] = [KIND_CODE['control'], slot, e['format'], 0]
        manifest['controls'].append({'id': tid, 'slot': slot, 'format': e['format'], 'file': f'{name}.png',
                                     'width': e['width'], 'height': e['height']})
    distortion = fixture.get('distortion')
    if not distortion:
        raise ValueError('The bake requires its recovered distortion image')
    d = payload.decode(resolve(distortion['file']), distortion['width'], distortion['height'], distortion['format'])
    Image.fromarray(encode_control(d, distortion['format'])).save(out / f'{args.name}_cw_distortion.png')
    manifest['distortion'] = {'file': f'{args.name}_cw_distortion.png', 'width': distortion['width'],
                              'height': distortion['height'], 'format': distortion['format']}

    layer_rows = [struct.unpack_from('<4I', layers, i) for i in range(0, len(layers) - len(layers) % 16, 16)]
    tile_rows = [struct.unpack_from('<4I', tile.ljust(320, b'\0'), i) for i in range(0, 320, 16)]
    # Raw bits: some generic registers hold integers (the tile range), and fxc
    # flushes a float constant with a denormal bit pattern to zero.
    generic_rows = [struct.unpack_from('<4I', generic, i) for i in range(0, 256, 16)]
    scene_regs = {158: struct.unpack_from('<4I', scene, 158 * 16), 159: struct.unpack_from('<4I', scene, 159 * 16)}
    data = [f'// Generated by build_resources.py for {args.name}. Do not edit.',
            f'#define CW_TEXTURE_COUNT {max_id + 1}',
            f'#define CW_LAYER_COUNT {len(layers) // 128}',
            f'#define CW_ATLAS_PAD {PAD}.0',
            '// Atlas width, height by kind * 8 + index.',
            'static const float2 kCwAtlasSize[32] = {\n' + ',\n'.join(
                f'    float2({atlas_sizes.get(i, (1, 1))[0]}.0, {atlas_sizes.get(i, (1, 1))[1]}.0)' for i in range(32)) + '\n};',
            f'static const uint4 kCwTile[20] = {{\n{hlsl_uint4(tile_rows)}\n}};',
            f'static const uint4 kCwLayers[{len(layer_rows)}] = {{\n{hlsl_uint4(layer_rows)}\n}};',
            f'static const uint4 kCwGenericBits[16] = {{\n{hlsl_uint4(generic_rows)}\n}};',
            f'static const uint4 kCwScene158Bits = {hlsl_uint4([scene_regs[158]]).strip()};',
            f'static const uint4 kCwScene159Bits = {hlsl_uint4([scene_regs[159]]).strip()};',
            f'// kind (1 colour, 2 normal, 3 scalar, 4 control), atlas or control slot, texel x / format, texel y',
            f'static const uint4 kCwTexInfo[{max_id + 1}] = {{\n{hlsl_uint4(info)}\n}};',
            f'static const uint4 kCwTexDims[{max_id + 1}] = {{\n{hlsl_uint4(dims)}\n}};']
    cell = (fixture.get('mapping') or {}).get('cell')
    if cell:          # (2026-12-04) the grid's cell size: the shader lights the ground with Cold War's height normal (one cell either side)
        data.insert(4, f'#define CW_TERRAIN_CELL {float(cell):.1f}')
    # (2026-12-09) the largest push the layers can give (Cold War's ground lift: a layer with flags 2 and 0x20 lifts the ground by up to the
    # half float at its byte 64): the skirt shader reads the lift only where that much could matter
    lift_max = 0.0
    for i in range(0, len(layers) - 127, 128):
        flags = struct.unpack_from('<I', layers, i + 92)[0]
        if flags & 2 and flags & 0x20:
            h = struct.unpack_from('<e', layers, i + 64)[0]
            if h == h and 0.0 < h < 1024.0:
                lift_max = max(lift_max, float(h))
    data.insert(4, f'#define CW_TERRAIN_LIFT_MAX {lift_max:.3f}')
    data += site_masks(layers_masks, info, args.sites)
    (out / 'cw_terrain_data.hlsli').write_text('\n'.join(data) + '\n', encoding='utf8')
    manifest['texture_ids'] = sorted(entries)
    manifest['control_ids_from_tile'] = sorted(control_ids)
    (out / 'resources.json').write_text(json.dumps(manifest, indent=2) + '\n', encoding='utf8')
    print(json.dumps({'atlases': [(a['kind'], len(a['textures'])) for a in manifest['atlases']],
                      'controls': controls}, separators=(',', ':')))


if __name__ == '__main__':
    main()
