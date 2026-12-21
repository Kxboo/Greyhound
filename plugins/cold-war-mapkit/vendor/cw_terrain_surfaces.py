"""Read Cold War's per-sample terrain surface types from the running game (read-only).

Cold War's terrain collision is a heightfield in the CLIP_MAP asset, laid out as
BO4's (Greyhound docs/bo4-terrain-research.md, Terrain collision), with one
difference: layer surface records are 24 bytes, surfaceFlags at +0x08.

* module + 0x1A109E60 -> CLIP_MAP header (472 bytes; +0x00 is the map hash, the
  TerrainGfx hash); header +0xA0 -> sector, whose grid record sits at +0x48.
* grid record: tile count, tiles across X/Y, cells per tile (32), half size,
  80-byte tile records at +0x18, bounds +0x20/+0x2C, layer surface pointers
  +0x98 / count +0xA0, units per sample +0xA8.
* tile: u16 count/width/height/kind at +0x20, hole mask +0x30 (kind 2),
  surface block +0x38 (palette of layer slots, then bit-packed indices, LSB
  first), palette size / bits +0x44/+0x46 (palette of one: +0x46 is the slot).
* layer surface: material hash +0x00, surfaceFlags +0x08 (type = bits 20-25,
  the same word as the material's own +0x20), contents +0x0C, a float +0x10.

Rows run along +Y and columns along +X from the grid's bounds minimum.

usage: cw_terrain_surfaces.py OUT_STEM  ->  OUT_STEM.json, OUT_STEM_slots.npy
"""
import ctypes
import ctypes.wintypes as wt
import json
import struct
import sys
from collections import Counter

import numpy as np

CLIP_ROOT_RVA = 0x1A10BA60          # 2026-12-04: Cold War's update of 12-03 moved it here from 0x1A109E60 (+0x1C00); see clip_root_rva()
KNOWN_CLIP_ROOT_RVAS = (0x1A10BA60, 0x1A109E60)          # newest first; the scan below finds it again after the next update
_CLIP_ROOT = {}          # (pid, base) -> rva found for that running game; (pid, base, 'miss') -> time of the last scan that found nothing


def looks_like_clip_header(p, ptr):
    """a CLIP_MAP header (the docstring): +0x00 the map hash (non-zero), +0xA0 -> sector whose first grid record (+0x48) looks like a grid"""
    try:
        hdr = p.read(ptr, 0xA8)
        sector = struct.unpack_from('<Q', hdr, 0xA0)[0]
        if not struct.unpack_from('<Q', hdr, 0)[0] or not 0x10000 < sector < 0x7FFFFFFFFFFF:
            return False
        g = p.read(sector + 0x48, 0xB0)
    except OSError:
        return False
    ntiles, tx, ty, cells = struct.unpack_from('<4I', g, 0)
    ups = struct.unpack_from('<f', g, 0xA8)[0]
    return 0 < ntiles <= 1 << 20 and 0 < tx <= 4096 and 0 < ty <= 4096 and ntiles == tx * ty and 0 < cells <= 1024 and 0 < ups <= 4096


def clip_root_rva(p):
    """The RVA of the global that points to the loaded map's CLIP_MAP header (2026-12-04). The known ones first; when none holds a header (a game
    update moved the global - 12-03: +0x1C00 - or no map is loaded yet), the module image +-16 MB around them is scanned for a pointer to a
    structure of that shape (about 2-3 s; READ ONLY). Found -> used, and said on stderr so the constant gets updated. Nothing found -> the
    newest known one (the caller then reports "no map loaded"); that miss is remembered for 30 s so status polling does not scan every time."""
    import time
    key = (p.pid, p.base)
    if key in _CLIP_ROOT:
        return _CLIP_ROOT[key]
    for rva in KNOWN_CLIP_ROOT_RVAS:
        try:
            ptr = p.u64(p.base + rva)
        except OSError:
            continue
        if ptr and looks_like_clip_header(p, ptr):
            _CLIP_ROOT[key] = rva
            return rva
    miss = (p.pid, p.base, 'miss')
    if time.time() - _CLIP_ROOT.get(miss, 0) < 30:
        return KNOWN_CLIP_ROOT_RVAS[0]
    hits = set()
    for centre in KNOWN_CLIP_ROOT_RVAS:
        for a in range(max(0, centre - (16 << 20)) & ~7, centre + (16 << 20), 1 << 22):
            try:
                buf = p.read(p.base + a, 1 << 22)
            except OSError:
                continue
            q = np.frombuffer(buf[:len(buf) // 8 * 8], '<u8')
            for i in np.nonzero((q > 0x10000) & (q < 0x7FFFFFFFFFFF))[0]:
                if looks_like_clip_header(p, int(q[i])):
                    hits.add(a + int(i) * 8)
    if len(hits) == 1:
        rva = hits.pop()
        print('!! Cold War moved the pointer to the loaded map (an update): found at module + %#x (known: %s). Put it first in '
              'KNOWN_CLIP_ROOT_RVAS in cw_terrain_surfaces.py.' % (rva, ', '.join('%#x' % r for r in KNOWN_CLIP_ROOT_RVAS)), file=sys.stderr)
        _CLIP_ROOT[key] = rva
        return rva
    if len(hits) > 1:
        print('!! Cold War: %d places look like the pointer to the loaded map (%s): none used' % (len(hits), ', '.join('%#x' % r for r in sorted(hits))), file=sys.stderr)
    _CLIP_ROOT[miss] = time.time()
    return KNOWN_CLIP_ROOT_RVAS[0]
SURFACE_NAMES = ('none bark brick carpet cloth concrete dirt flesh foliage glass grass gravel ice metal mud '
                 'paper plaster rock sand snow water wood asphalt ceramic plastic rubber cushion fruit '
                 'paintedmetal player tallgrass riotshield').split()

k32 = ctypes.WinDLL('kernel32', use_last_error=True)
k32.CreateToolhelp32Snapshot.restype = wt.HANDLE
k32.OpenProcess.restype = wt.HANDLE
k32.ReadProcessMemory.argtypes = [wt.HANDLE, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t,
                                  ctypes.POINTER(ctypes.c_size_t)]


class PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [('dwSize', wt.DWORD), ('cntUsage', wt.DWORD), ('th32ProcessID', wt.DWORD),
                ('th32DefaultHeapID', ctypes.c_size_t), ('th32ModuleID', wt.DWORD), ('cntThreads', wt.DWORD),
                ('th32ParentProcessID', wt.DWORD), ('pcPriClassBase', ctypes.c_long), ('dwFlags', wt.DWORD),
                ('szExeFile', ctypes.c_wchar * 260)]


class MODULEENTRY32W(ctypes.Structure):
    _fields_ = [('dwSize', wt.DWORD), ('th32ModuleID', wt.DWORD), ('th32ProcessID', wt.DWORD),
                ('GlblcntUsage', wt.DWORD), ('ProccntUsage', wt.DWORD), ('modBaseAddr', ctypes.c_void_p),
                ('modBaseSize', wt.DWORD), ('hModule', wt.HMODULE), ('szModule', ctypes.c_wchar * 256),
                ('szExePath', ctypes.c_wchar * 260)]


class Process:
    """Read-only handle on a running process, found by executable name."""

    def __init__(self, name='BlackOpsColdWar.exe'):
        snap = k32.CreateToolhelp32Snapshot(0x2, 0)
        e = PROCESSENTRY32W(); e.dwSize = ctypes.sizeof(e)
        ok, self.pid = k32.Process32FirstW(snap, ctypes.byref(e)), None
        while ok:
            if e.szExeFile.lower() == name.lower():
                self.pid = e.th32ProcessID
                break
            ok = k32.Process32NextW(snap, ctypes.byref(e))
        k32.CloseHandle(snap)
        if self.pid is None:
            raise SystemExit(f'{name} is not running')
        snap = k32.CreateToolhelp32Snapshot(0x18, self.pid)
        m = MODULEENTRY32W(); m.dwSize = ctypes.sizeof(m)
        ok, self.base = k32.Module32FirstW(snap, ctypes.byref(m)), None
        while ok:
            if m.szModule.lower() == name.lower():
                self.base = m.modBaseAddr
                break
            ok = k32.Module32NextW(snap, ctypes.byref(m))
        k32.CloseHandle(snap)
        self.handle = k32.OpenProcess(0x410, False, self.pid)  # VM_READ | QUERY_INFORMATION
        if not self.handle:
            raise SystemExit(f'OpenProcess failed: {ctypes.get_last_error()}')

    def read(self, address, size):
        buf, done = ctypes.create_string_buffer(size), ctypes.c_size_t()
        if not k32.ReadProcessMemory(self.handle, ctypes.c_void_p(address), buf, size, ctypes.byref(done)):
            raise OSError(f'unreadable {size} bytes at {address:#x}')
        return buf.raw[:done.value]

    def u64(self, address):
        return struct.unpack('<Q', self.read(address, 8))[0]


class NoTerrainGrid(RuntimeError):
    """this map has no terrain height grid: an ordinary error, so a caller that can go on without terrain does"""


def grid_count(p):
    """(2026-11-30) how many height grids the terrain sector holds (u32 at sector +0x40). Nuketown: 2, the whole map at 64 units and the play
    area at 32 units (-4096..4064, its own TerrainGfx mapping); grid records are 0xB0 apart from +0x48"""
    # (2026-12-02, mp_miami) the count is the u32 at sector +0x3C; +0x40 is the POINTER to the grid records (= sector + 0x48), whose low dword
    # passed for a count on Nuketown by luck. Miami: +0x3C = 2, +0x40 = 885,715,320 -> the old read fell back to 1 and the town grid (16 units a
    # sample, -16376..16376) was never read: the town had no ground. Now: the count at +0x3C, checked against the records themselves (each one
    # must look like a grid); disagreement is said on stderr, never silent.
    header = p.read(p.u64(p.base + clip_root_rva(p)), 472)
    sector = struct.unpack_from('<Q', header, 0xA0)[0]
    s = p.read(sector, 0x48 + 0xB0 * 16)
    stated = struct.unpack_from('<I', s, 0x3C)[0]

    def looks(k):
        ntiles, tx, ty, cells = struct.unpack_from('<4I', s, 0x48 + 0xB0 * k)
        ups = struct.unpack_from('<f', s, 0x48 + 0xB0 * k + 0xA8)[0]
        return 0 < ntiles <= 1 << 20 and 0 < tx <= 4096 and 0 < ty <= 4096 and 0 < cells <= 1024 and ntiles == tx * ty and 0 < ups <= 4096
    valid = 0
    while valid < 16 and looks(valid):
        valid += 1
    n = stated if 0 < stated <= 16 else valid
    if n != valid:
        print('!! terrain: the sector states %d height grid(s), %d grid record(s) look valid: %d used' % (stated, valid, min(n, valid) or 1), file=sys.stderr)
        n = min(n, valid) or 1
    return max(n, 1)


def decode(p, grid=0):
    header = p.read(p.u64(p.base + clip_root_rva(p)), 472)
    grid_at = struct.unpack_from('<Q', header, 0xA0)[0] + 0x48 + 0xB0 * grid
    g = p.read(grid_at, 0xB0)
    ntiles, tx, ty, cells = struct.unpack_from('<4I', g, 0)
    tiles_at = struct.unpack_from('<Q', g, 0x18)[0]
    bmin, bmax = struct.unpack_from('<3f', g, 0x20), struct.unpack_from('<3f', g, 0x2C)
    layers_at, layer_count = struct.unpack_from('<QI', g, 0x98)
    # A map without a terrain height grid has other data here: the numbers then make no sense (Game Show: 25 GB of "layers").
    if not (0 < ntiles <= 1 << 20 and 0 < tx <= 4096 and 0 < ty <= 4096 and 0 < cells <= 1024 and 0 <= layer_count <= 4096 and tiles_at > 0x10000):
        raise NoTerrainGrid('NO TERRAIN GRID on this map: its collision data has no height grid (tiles %d, %d x %d, cells %d, layers %d). '
                         'On such a map the ground is part of the world surfaces or of the placed models.' % (ntiles, tx, ty, cells, layer_count))
    ups = struct.unpack_from('<f', g, 0xA8)[0]

    layers = []
    for slot, at in enumerate(struct.unpack(f'<{layer_count}Q', p.read(layers_at, layer_count * 8))):
        r = p.read(at, 24)
        h, flags, contents, value = struct.unpack_from('<QIIf', r, 0)
        layers.append({'slot': slot, 'hash': f'{h & 0x0FFFFFFFFFFFFFFF:015x}', 'surfaceFlags': f'{flags:08x}',
                       'surface_type': (flags >> 20) & 0x3F, 'contents': f'{contents:08x}', 'f10': value,
                       'bytes': r.hex()})

    z_offset, z_scale = struct.unpack_from('<f', g, 0x70)[0], struct.unpack_from('<f', g, 0x94)[0]
    slots = np.full((ty * cells + 1, tx * cells + 1), -1, np.int16)
    heights = np.full(slots.shape, np.nan, np.float32)
    records = p.read(tiles_at, ntiles * 80)
    worst = 0.0
    for k in range(ntiles):
        rec = records[k * 80:(k + 1) * 80]
        count, w, h, kind = struct.unpack_from('<4H', rec, 0x20)
        if not count:
            continue
        raw = np.frombuffer(p.read(struct.unpack_from('<Q', rec, 0x28)[0], count * 2), '<u2')
        z = raw * np.float64(z_scale) + z_offset
        lo, hi = struct.unpack_from('<f', rec, 0x08)[0], struct.unpack_from('<f', rec, 0x14)[0]
        worst = max(worst, abs(z.min() - lo), abs(z.max() - hi))
        mask_at, surf_at = struct.unpack_from('<QQ', rec, 0x30)
        pal_n, bits = struct.unpack_from('<HH', rec, 0x44)
        if pal_n == 1:
            tile = np.full(count, bits, np.int16)
        else:
            block = np.frombuffer(p.read(surf_at, struct.unpack_from('<I', rec, 0x48)[0]), np.uint8)
            stream = np.unpackbits(block[pal_n:], bitorder='little')
            index = np.zeros(count, np.int64)
            for b in range(bits):
                index |= stream[b:count * bits:bits][:count].astype(np.int64) << b
            tile = block[:pal_n][index].astype(np.int16)
        solid = np.ones(count, bool)
        if kind == 2:
            solid = np.unpackbits(np.frombuffer(p.read(mask_at, (count + 7) // 8), np.uint8),
                                  bitorder='little')[:count].astype(bool)
        row, col = divmod(k, tx)
        view = slots[row * cells:row * cells + h, col * cells:col * cells + w]
        view[...] = np.where(solid.reshape(h, w), tile.reshape(h, w), view)
        hview = heights[row * cells:row * cells + h, col * cells:col * cells + w]
        hview[...] = np.where(solid.reshape(h, w), z.reshape(h, w), hview)
    if worst > 0.01:
        raise ValueError(f'height decode disagrees with the tile z ranges by {worst:.3f}')

    counts = Counter(slots[slots >= 0].tolist())
    for layer in layers:
        layer['samples'] = counts.get(layer['slot'], 0)
        layer['surface'] = SURFACE_NAMES[layer['surface_type']]
    meta = {'schema': 'cw-terrain-surfaces-v1', 'map_hash': f'{struct.unpack_from("<Q", header, 0)[0]:016x}',
            'grid': {'tiles': [tx, ty], 'cells': cells, 'units_per_sample': ups, 'bounds_min': bmin,
                     'bounds_max': bmax, 'rows': '+y', 'columns': '+x',
                     'height': {'z_scale': z_scale, 'z_offset': z_offset, 'max_tile_range_error': worst}},
            'layers': layers}
    return meta, slots, heights


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    grid = 0
    if len(argv) == 3 and argv[1] == '--grid':          # OUT_STEM --grid N: another height grid of the sector (grid_count)
        grid, argv = int(argv[2]), argv[:1]
    if len(argv) != 1:
        raise SystemExit(__doc__.strip().splitlines()[-1] + '   [--grid N]')
    try:
        p = Process()
        meta, slots, heights = decode(p, grid)
        meta['grid_index'], meta['grid_count'] = grid, grid_count(p)
    except NoTerrainGrid as e:          # run as a program: said in one line, no traceback
        raise SystemExit(str(e))
    with open(argv[0] + '.json', 'w') as f:
        json.dump(meta, f, indent=1)
    np.save(argv[0] + '_slots.npy', slots)
    np.save(argv[0] + '_heights.npy', heights)
    by = Counter()
    for layer in meta['layers']:
        by[layer['surface']] += layer['samples']
    total = sum(by.values())
    print(json.dumps({k: f'{100 * v / total:.1f}%' for k, v in by.most_common()}))


if __name__ == '__main__':
    main()
