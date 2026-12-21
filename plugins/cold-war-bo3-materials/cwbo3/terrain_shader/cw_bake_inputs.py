"""Capture the composition-shader inputs (the bake fixture) for the loaded Cold War map (read-only).

This is Greyhound's CWTerrainBake::Capture ported to a read-only Python reader,
so it runs headless next to the source capture. The source capture already
holds the mapping roots, the image table and every texture's blocks; what only
the live game has are the renderer's per-frame records:

* module + 0x17c43698 -> frame; frame + 0x28a780 tile list (316-byte GPU tiles),
  frame + 0x28b8a0 layer list (128-byte GPU layers); read twice, must agree;
* module + 0x1a188058 -> the distortion image (resident, full resolution);
* module + 0x182aa760 -> the composition shader owner (hash 0x60e23a45408923cb).

Writes OUT_DIR/fixture.json in the shape build_resources.py reads, with
tile_0.bin, layers.bin, generic.bin, scene.bin, distortion.bin,
composition.dxil and texture_<id>.bin (mip 0 blocks cut from the source DDS).

usage: cw_bake_inputs.py SOURCE_DIR OUT_DIR [--tile X Y]
"""
import argparse
import hashlib
import json
import struct
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from cw_terrain_surfaces import Process  # noqa: E402

PE_TIMESTAMP, PE_IMAGE_SIZE = 0x6a03ba27, 0x1f958a00          # the first build the offsets were validated on
# Validated builds: (PE timestamp, image size) -> (frame, distortion image, composition shader owner) RVAs. 2026-12-04: Cold War's update of
# 12-03 moved all three by +0x1C00 (as the loaded-map pointer, cw_terrain_surfaces.KNOWN_CLIP_ROOT_RVAS); checked on the running game with this
# script's own tests: the shader owner's shader is byte-identical (SHADER_SHA), the distortion image is resident 256x256, the frame object holds
# its tile / layer lists at the same +0x28a780 / +0x28b8a0.
BUILDS = {(0x6a03ba27, 0x1f958a00): (0x17c43698, 0x1a188058, 0x182aa760),
          (0x6af4fdf8, 0x1f961400): (0x17c45298, 0x1a189c58, 0x182ac360)}
FRAME_RVA, DISTORTION_RVA, SHADER_OWNER_RVA = BUILDS[(PE_TIMESTAMP, PE_IMAGE_SIZE)]          # set for the running build in main()
SHADER_SHA = '6159daeb7882198314ffe9e8b6fab53c1b314258b43a106c1694c5a53d77d9ff'
RESOLUTION = 1024  # the bake's page size; only its step reaches the shader


def image_bytes(w, h, fmt):
    if fmt == 42:
        return w * h * 4
    if fmt == 56:
        return w * h * 2
    if fmt == 62:
        return w * h
    if fmt in (71, 72, 80):
        return ((w + 3) // 4) * ((h + 3) // 4) * 8
    if fmt in (74, 75, 77, 78, 83, 98, 99):
        return ((w + 3) // 4) * ((h + 3) // 4) * 16
    raise ValueError(f'unsupported texture format {fmt}')


def at(fmt, data, offset):
    return struct.unpack_from(fmt, data, offset)[0]


def own_tile(tiles, origins, sizes, mapping):
    """(2026-12-12, zm_sat grid 3 / Tundra grid 2) the tile of THIS mapping in a frame -> (tile index or None, camera or None, why).
    Tiles were picked by their size alone; Satellite's grid 3 and outer grid are both 2048 samples wide, so grid 3 took the outer grid's tile
    (identical to it but for the camera-dependent bytes) and was drawn with the outer grid's pictures. A tile's bytes 144 / 148 are
    (its mapping's origin - camera), and every tile of a frame has the same camera: the camera is the one the most tiles agree on (each with a
    mapping of its size), and this mapping's tile is the one of its size that gives that camera with this mapping's origin."""
    n = len(tiles) // 316
    size = lambda i: (at('<f', tiles, i * 316 + 136), at('<f', tiles, i * 316 + 140))
    off = lambda i: (at('<f', tiles, i * 316 + 144), at('<f', tiles, i * 316 + 148))
    mine = [i for i in range(n) if size(i) == sizes[mapping]]
    if not mine:
        return None, None, 'no tile of this grid\'s size in the frame (is it in view?)'
    others = [k for k in range(len(sizes)) if k != mapping and sizes[k] == sizes[mapping]]
    if not others:          # its size is its own: the old rule, exact
        i = mine[0]
        return i, (origins[mapping][0] - off(i)[0], origins[mapping][1] - off(i)[1]), ''
    votes = []
    for i in range(n):
        for k in range(len(sizes)):
            if sizes[k] == size(i):
                votes.append((origins[k][0] - off(i)[0], origins[k][1] - off(i)[1]))
    best, support = None, 0
    for c in votes:
        s = len({i for i in range(n) if any(sizes[k] == size(i) and abs(origins[k][0] - off(i)[0] - c[0]) < 0.5
                                              and abs(origins[k][1] - off(i)[1] - c[1]) < 0.5 for k in range(len(sizes)))})
        if s > support:
            best, support = c, s
    if best is None or support < 2:
        return None, None, 'grids %s share this grid\'s size and the frame has no other tile to tell them apart' % others
    for i in mine:
        if abs(origins[mapping][0] - off(i)[0] - best[0]) < 0.5 and abs(origins[mapping][1] - off(i)[1] - best[1]) < 0.5:
            return i, best, ''
    return None, best, 'this grid\'s own tile is not in the frame (another grid of its size is; is it in view?)'


def frame_records(p, count):
    for _ in range(100):
        time.sleep(0.005)  # the lists are empty during the frame's reset phase
        frame = p.u64(p.base + FRAME_RVA)
        tf, lf = p.read(frame + 0x28a780, 80), p.read(frame + 0x28b8a0, 40)
        tc, lc = at('<I', tf, 64), at('<I', lf, 32)
        if tc < count or tc > 2560 or not lc or lc > 4096:
            continue
        tiles, layers = p.read(at('<Q', tf, 8), tc * 316), p.read(at('<Q', lf, 0), lc * 128)
        if (tiles == p.read(at('<Q', tf, 8), tc * 316) and layers == p.read(at('<Q', lf, 0), lc * 128)
                and tf == p.read(frame + 0x28a780, 80) and lf == p.read(frame + 0x28b8a0, 40)):
            return tiles, layers
    raise SystemExit('terrain records keep changing; keep the view still and retry')


def resident_image(p, pointer):
    header = p.read(pointer, 208)
    w, h, fmt, mips = at('<H', header, 160), at('<H', header, 162), at('<I', header, 156), header[184]
    expected = image_bytes(w, h, fmt)
    if at('<I', header, 152) < expected:
        raise SystemExit(f'distortion image is streamed ({mips} mips), not resident')
    data = p.read(at('<Q', header, 40), expected)
    if data != p.read(at('<Q', header, 40), expected) or header != p.read(pointer, 208):
        raise SystemExit('distortion image changed during capture')
    return data, w, h, fmt


FLAT = {98: (128, 128, 255, 255), 99: (128, 128, 255, 255)}  # neutral normal; anything else mid grey


FNV_MASK = (1 << 60) - 1


def name_hash(name):
    """Cold War asset hash: FNV-1a 64 of the lower-case name, kept to 60 bits."""
    h = 0xcbf29ce484222325
    for b in name.lower().encode():
        h = ((h ^ b) * 0x100000001b3) & 0xffffffffffffffff
    return format(h & FNV_MASK, 'x')


def full_image_overrides(folder):
    """Greyhound image exports (DDS) by asset hash: the whole top mip, which the live capture lacks while the
    game has only streamed the lower ones."""
    return {name_hash(p.stem): p for p in Path(folder).glob('*.dds')} if folder else {}


OVERRIDES = {}
ALLOW_REDUCED = False   # accept control images smaller than their header's nominal size
CONTROL_FILL = False   # (2026-12-16) a control image the capture saved no pixels for: a stand-in marked 'control', filled from the game files after


def source_texture(images, tid, out, full, name_hash=None):
    """Mip-0 blocks of one bound image, cut from the source capture's DDS.

    A layer image the capture could not save (its pixels were neither in the
    installed packages nor CPU-resident) gets a neutral 4x4 PNG stand-in, marked
    'placeholder'. Drop a decoded PNG at OUT/texture_<id>.png to replace it.
    Control images have no stand-in: the shader cannot run without them.
    name_hash (2026-12-04): the picture is found in the capture by its name hash, whatever binding number it had when it was captured.
    """
    if name_hash is not None:
        stem = next(images.glob(f'binding_*_ximage_{name_hash:x}.gfximage.bin'), None)
        if stem is None:
            raise SystemExit(f'the source capture has no picture {name_hash:x} (binding {tid} now): the lean capture leaves it out, the full capture is needed')
    else:
        stem = next(images.glob(f'binding_{tid:03d}_*.gfximage.bin'), None)
    if stem is None:          # loud, not a bare StopIteration (Nuketown 2026-11-29: the lean capture had no binding 20 / 28)
        raise SystemExit(f'the source capture has no picture for binding {tid} (no binding_{tid:03d}_*.gfximage.bin): the lean capture leaves it out, the full capture is needed')
    gfx = stem.read_bytes()
    fmt, nominal = at('<I', gfx, 156), (at('<H', gfx, 160), at('<H', gfx, 162))
    dds_path = Path(str(stem).replace('.gfximage.bin', '.dds'))
    override = OVERRIDES.get(stem.name.split('_ximage_')[-1].split('.')[0])
    if override is not None:
        dds_path = override
    if not dds_path.exists():
        if full and not CONTROL_FILL:
            raise SystemExit(f'control image {tid} was not saved by the source capture')
        from PIL import Image
        path = out / f'texture_{tid}.png'
        Image.new('RGBA', (4, 4), FLAT.get(fmt, (128, 128, 128, 255))).save(path)
        entry = {'id': tid, 'file': path.name, 'width': 4, 'height': 4, 'format': fmt, 'mips': 1,
                 'type': 'float', 'nominal_dimensions': list(nominal), 'placeholder': True,
                 'source_file': stem.name}
        if full:          # (2026-12-16, mp_amerika picture 34: a 2048 BC5 the game streams) the terrain step fills it from the game files or stops
            entry['control'] = True
        return entry
    dds = dds_path.read_bytes()
    h, w = struct.unpack_from('<2I', dds, 12)
    start = 148 if dds[84:88] == b'DX10' else 128
    size = image_bytes(w, h, fmt)
    if len(dds) - start < size:
        raise SystemExit(f'image {tid}: saved payload is short of {w}x{h} format {fmt}')
    if full and (w, h) != nominal and not ALLOW_REDUCED:
        raise SystemExit(f'control image {tid} is {w}x{h}, not its full {nominal[0]}x{nominal[1]}')
    path = out / f'texture_{tid}.bin'
    path.write_bytes(dds[start:start + size])
    return {'id': tid, 'file': path.name, 'width': w, 'height': h, 'format': fmt, 'mips': 1,
            'type': 'uint' if fmt in (42, 62) else 'float', 'nominal_dimensions': list(nominal),
            'source_file': stem.name.replace('.gfximage.bin', '.dds')}


def layer_picture_ids(layers):
    """the picture ids the layer records name (the translator's sites: which word, which shifts/masks), as build_resources.site_masks reads them"""
    sites = json.loads((Path(__file__).resolve().parent / 'cw_terrain_composition.sites.json').read_text(encoding='utf8'))
    words = struct.unpack('<%dI' % (len(layers) // 4), layers[:len(layers) // 4 * 4])
    out = set()
    for site in sites:
        if site['word'] in (None, 'weather'):
            continue
        for layer in range(len(layers) // 128):
            if not any(words[layer * 32:layer * 32 + 32]):
                continue
            v = words[layer * 32 + site['word']]
            for op, operand in site['steps']:
                v = {'lshr': v >> operand, 'and': v & operand, 'add': v + operand, 'shl': v << operand}[op] & 0xFFFFFFFF
            tid = (v - 256) & 0xFFFFFFFF
            if 0 < tid < 8192:
                out.add(tid)
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('source', type=Path)
    ap.add_argument('output', type=Path)
    ap.add_argument('--full-images', type=Path, help='folder of Greyhound image exports (DDS) that replace '
                    'reduced-resolution streamed images, matched by asset-name hash')
    ap.add_argument('--fill-missing-controls', action='store_true',
                    help='a control image the capture saved no pixels for gets a stand-in marked control (the caller fills it from the game files)')
    ap.add_argument('--allow-reduced-controls', action='store_true',
                    help='use the highest control-image mip the game has when it is below the nominal size')
    ap.add_argument('--mapping', type=int, default=0, help='which TerrainGfx mapping to capture (nested maps have several)')
    ap.add_argument('--tile', type=int, nargs=2, help='bake tile for the generic constants (default: centre)')
    args = ap.parse_args()
    capture = args.source / 'capture'
    global ALLOW_REDUCED, CONTROL_FILL
    ALLOW_REDUCED = args.allow_reduced_controls
    CONTROL_FILL = args.fill_missing_controls
    OVERRIDES.update(full_image_overrides(args.full_images))
    out = args.output
    out.mkdir(parents=True, exist_ok=False)

    p = Process()
    pe = p.read(p.base, 4096)
    nt = at('<I', pe, 60)
    build = (at('<I', pe, nt + 8), at('<I', pe, nt + 24 + 56))
    if build not in BUILDS:
        raise SystemExit('this Cold War build (PE timestamp %#x, image size %#x) has not been validated for the bake offsets (validated: %s)'
                         % (build[0], build[1], ', '.join('%#x/%#x' % b for b in BUILDS)))
    global FRAME_RVA, DISTORTION_RVA, SHADER_OWNER_RVA
    FRAME_RVA, DISTORTION_RVA, SHADER_OWNER_RVA = BUILDS[build]

    header = (capture / 'header.terraingfx.bin').read_bytes()
    count = at('<I', header, 8)
    if not 0 <= args.mapping < count:
        raise SystemExit(f'mapping {args.mapping} requested, but the capture has {count}')
    # One tile record per mapping: the translated shader runs once per mapping (one techset each).
    roots_all = (capture / 'mapping_root_0010.bin').read_bytes()
    root = roots_all[args.mapping * 472:(args.mapping + 1) * 472]
    origins_all = [(at('<f', roots_all, k * 472 + 0xe8), at('<f', roots_all, k * 472 + 0xec)) for k in range(count)]
    sizes_all = [(float(at('<H', roots_all, k * 472 + 0x100)), float(at('<H', roots_all, k * 472 + 0x102))) for k in range(count)]
    tile_why, frame_cam = '', None
    w, h = at('<H', root, 0x100), at('<H', root, 0x102)
    if any(at('<f', root, 0x5c + j * 4) != (1.0 if j % 4 == 0 else 0.0) for j in range(9)):
        raise SystemExit('rotated terrain mappings are not supported')
    # (2026-12-04, Cold War's update of 12-03) the game renumbers the terrain pictures as frames go by, with the camera still: the TerrainGfx
    # binding table (+0x48, one number per picture beside the picture pointers at +0x38) jumps between number sets (Nuketown: from 13, 15, 103 ...)
    # and each frame names its pictures by the set that was current when it was built, so a capture made a minute earlier never matches (the
    # guard below stopped every bake). So the numbers the frame uses are turned into pictures through the LIVE table, read just before and just
    # after the frame (unchanged in between and holding every number the frame names), and each picture is taken from the capture by its name
    # hash, whatever number it had when it was captured. When the live table cannot be read, the old way (capture numbers + guard) is used.
    n_pic, n_bind = at('<I', header, 0x30), at('<I', header, 0x40)
    tab_at = at('<Q', header, 0x48)
    live_hash = None
    if n_pic == n_bind and 0 < n_pic <= 4096:
        try:
            ptrs = struct.unpack('<%dQ' % n_pic, p.read(at('<Q', header, 0x38), n_pic * 8))
            live_hash = [p.u64(x) & 0x0FFFFFFFFFFFFFFF for x in ptrs]
            p.read(tab_at, n_bind * 4)
        except (OSError, struct.error):
            live_hash = None
    images = capture / 'terrain_images'
    if live_hash is not None:          # the live table must be the captured terrain's own: its pictures are the capture's pictures
        cap_hashes = {int(f.name.split('_ximage_')[1].split('.')[0], 16) for f in images.glob('binding_*_ximage_*.gfximage.bin')}
        if not cap_hashes & set(live_hash):
            raise SystemExit('the live terrain picture table shares no picture with the capture (another map or another game process?): capture again')
    tile = live_ids = None
    empty_slot8 = None          # (2026-12-12) the 8th control slot's marker when it is not a picture (said in the fixture and on stdout)
    for attempt in range(400):
        tab1 = p.read(tab_at, n_bind * 4) if live_hash is not None else None
        try:
            tiles, layers = frame_records(p, count)
        except SystemExit:          # a frame that was being rebuilt the whole time: try the next ones (the last failure is said below)
            continue
        if not w or w % 32 or h % 32:
            break
        ti, frame_cam, tile_why = own_tile(tiles, origins_all, sizes_all, args.mapping)
        if ti is None:
            time.sleep(0.01)
            continue
        tile = tiles[ti * 316:(ti + 1) * 316]
        controls = set()
        for off in (300, 304, 308, 312):
            v = at('<I', tile, off)
            controls |= {v & 16383, (v >> 14) & 16383}
        # (2026-12-07, mp_sm_gas_station: every bake stopped with 'no frame matched the live picture table') the tile's 8th control slot holds
        # 4096 (0x1000) in every frame: a flag for an EMPTY slot (the map has 7 control maps; other maps leave 0 there), never a picture number -
        # no map's table has more than 4096 bindings. Like 8192 and up (0x2000, build_resources.py), 4096 and up are flags, not pictures.
        controls = {c for c in controls if c < 4096}
        need = {c for c in controls if 0 < c} | layer_picture_ids(layers)
        if live_hash is None:
            break
        steady = tab1 == p.read(tab_at, n_bind * 4)
        table = set(struct.unpack('<%dI' % n_bind, tab1))
        # (2026-12-12, mp_drive's town grid: every frame rejected, standing still or not) the 8th control slot (high half of the word at 312)
        # holds a MARKER for an empty slot, not a picture: 0 on most maps, 4096 on Gas Station, 12289 on Satellite's outer grids, 1 on
        # mp_drive's town grid (its 7 control pictures are 109-115; the table has no picture 1). In a steady frame a number there that the
        # table does not hold is that marker. Any other missing number (the 7 control slots, the layers) still stops the read.
        slot8 = (at('<I', tile, 312) >> 14) & 16383
        if steady and 0 < slot8 < 4096 and slot8 not in table and (need - {slot8}) <= table and slot8 not in (
                {at('<I', tile, o) & 16383 for o in (300, 304, 308, 312)} | {(at('<I', tile, o) >> 14) & 16383 for o in (300, 304, 308)}):
            controls.discard(slot8)
            need.discard(slot8)
            empty_slot8 = slot8
        if steady and need <= table:
            live_ids = struct.unpack('<%dI' % n_bind, tab1)
            break
        tile = None
        time.sleep(0.003)
    if tile is None and live_hash is not None and w and not w % 32 and not h % 32:
        raise SystemExit(('this grid\'s tile was not found in 400 frames: %s' % tile_why) if tile_why else
                         'terrain records keep changing; keep the view still and retry (no frame matched the live picture table in 400 tries)')
    if tile is None:
        raise SystemExit(f'no GPU tile record of mapping {args.mapping} ({w}x{h}): {tile_why or "is it in view?"}')
    x0, y0, cell = at('<f', root, 0xe8), at('<f', root, 0xec), at('<f', root, 0xf0)
    camera = [x0 - at('<f', tile, 144), y0 - at('<f', tile, 148)]
    # (2026-12-12) the camera of the frame, as own_tile found it with this grid's own tile (the same as before for a grid whose size is its own)
    if frame_cam is not None:
        camera = [frame_cam[0], frame_cam[1]]

    if live_ids is not None:
        ids = live_ids
        textures = [source_texture(images, tid, out, tid in controls, name_hash=live_hash[i]) for i, tid in enumerate(ids)]
    else:
        ids = struct.unpack_from(f'<{at("<I", header, 48)}I', (capture / 'array_0048_u32.bin').read_bytes())
        # (2026-11-30) the frame (tile + layer records, read now) and the capture (read earlier) name pictures by the game's binding numbers, which
        # change as the game streams. Every number the frame uses must be in the capture, or a picture lands in the wrong slot: Nuketown's town was
        # baked against an older capture (its height map and 3 layer pictures were not in it, silently dropped). Stop instead, the caller captures again.
        disagree = sorted(need - set(ids))
        if disagree:
            raise SystemExit('capture and frame disagree: the frame names pictures %s that the capture does not have (the game renumbered its pictures '
                             'since the capture): capture again right before the bake' % ', '.join(map(str, disagree[:12])))
        textures = [source_texture(images, tid, out, tid in controls) for tid in ids]

    data, dw, dh, dfmt = resident_image(p, p.u64(p.base + DISTORTION_RVA))
    (out / 'distortion.bin').write_bytes(data)
    owner = p.read(p.u64(p.base + SHADER_OWNER_RVA), 24)
    if at('<Q', owner, 0) != 0x60e23a45408923cb or at('<Q', owner, 8) != 1:
        raise SystemExit('unsupported terrain composition shader')
    descriptor = p.read(p.u64(at('<Q', owner, 16)), 40)
    shader = p.read(at('<Q', descriptor, 16), at('<I', descriptor, 24))
    sha = hashlib.sha256(shader).hexdigest()
    if sha != SHADER_SHA:
        raise SystemExit(f'composition shader {sha} differs from the translated one')
    (out / 'composition.dxil').write_bytes(shader)

    (out / 'tile_0.bin').write_bytes(tile)
    # (2026-12-12) the WHOLE frame the tile was picked from, and every mapping's root: a later fix of how tiles are picked can be redone from
    # the map cache without the game (the user: "just save the source")
    (out / 'frame_tiles.bin').write_bytes(tiles)
    (out / 'mapping_roots.bin').write_bytes(roots_all)
    (out / 'layers.bin').write_bytes(layers + bytes(256 * 128))
    # Generic and scene constants exactly as tools/cold_war/terrain/bake.py writes them.
    tx, ty = args.tile or (w // 64, h // 64)
    step = 32 * cell / (RESOLUTION - 16)
    generic = bytearray(256)
    struct.pack_into('<4f', generic, 0, x0 + tx * 32 * cell + (.5 - 8) * step,
                     y0 + ty * 32 * cell + (.5 - 8) * step, step, step)
    struct.pack_into('<2f', generic, 32, *camera)
    struct.pack_into('<f', generic, 60, 1)
    struct.pack_into('<2If', generic, 64, 0, 1, 1)
    (out / 'generic.bin').write_bytes(generic)
    scene = bytearray(2656)
    struct.pack_into('<4f', scene, 159 * 16, 1, 1, 1, 1)
    (out / 'scene.bin').write_bytes(scene)

    fixture = {
        'width': RESOLUTION, 'height': RESOLUTION, 'shader': 'composition.dxil', 'shader_sha256': sha,
        'tile': 'tile_0.bin', 'layers': 'layers.bin', 'generic': 'generic.bin', 'scene': 'scene.bin',
        'textures': textures, 'output_directory': 'results',
        'distortion': {'file': 'distortion.bin', 'width': dw, 'height': dh, 'format': dfmt, 'mips': 1,
                       'payload_sha256': hashlib.sha256(data).hexdigest()},
        'mapping': {'width': w, 'height': h, 'origin': [x0, y0], 'cell': cell,
                    'z_translation': -at('<f', root, 0x58), 'camera': camera, 'bake_tile': [tx, ty]},
        'gpu_layers': len(layers) // 128, 'source': str(args.source),
    }
    if empty_slot8 is not None:
        fixture['empty_control_slot8'] = empty_slot8
    (out / 'fixture.json').write_text(json.dumps(fixture, indent=1) + '\n')
    if empty_slot8 is not None:
        print('the 8th control slot holds %d, which is no picture of the table: an empty slot (the other 7 are pictures)' % empty_slot8, file=sys.stderr)
    print(json.dumps({'mapping': fixture['mapping'], 'textures': len(textures), 'controls': sorted(controls),
                      'gpu_layers': fixture['gpu_layers'], 'distortion': fixture['distortion']['payload_sha256'][:16]}))


if __name__ == '__main__':
    main()
