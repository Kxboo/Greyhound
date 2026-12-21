r"""Cold War's ground lift BAKED into a picture, for the terrain under the play area (2026-12-10).

The user, after Gas Station and Nuketown were set up by hand on 12-09 / 12-10: "update lift for the export, I don't want parallax, how it is
in my Nuketown right now is perfect". So the export makes exactly that (research\terrain_draw_shader_20261209: bake_lift_page.py,
bake_lift_full.py, apply_lift_nuketown_m1.py; the in-game choice of 12-10 ~12:30 am):
  1. the PAGE: Cold War's terrain decals over the layers' push (page = push x (1 - a) + d x a; terrain_decals.py): keep (R) and the part of
     the decals' displacement the 32-unit height grid cannot carry (residual, G); a map without terrain decals: keep 1, residual 0;
  2. the BAKE: the BO3 terrain shader's own composition (the code the game runs) through the offline harness (cw_terrain_harness.exe, our
     own small D3D11 program: d3d11.dll + d3dcompiler_47.dll, in every Windows 10 / 11) over the square, 2 x 2 samples a texel;
     lift = max(push x keep + residual, 0), written into B (B = lift / 8 units x 255);
  3. the shader (install_bo3.py --lift baked): the lift at the drawn point written as DEPTH, no parallax (the colour stays where it is drawn).
The square: the play area (the minimap + 512) grown by 2,048 units, 4,096 texels of 2 / 3 / 4 units (8,192 / 12,288 / 16,384 units); the
lift fades out over its last 1,024 units.
"""
import json
import math
import os
import shutil
import struct
import subprocess
import time
from pathlib import Path

import numpy as np
from PIL import Image

HERE = Path(__file__).resolve().parent
SHADER_DIR = HERE / 'terrain_shader'
HARNESS_EXE = SHADER_DIR / 'bin' / 'cw_terrain_harness.exe'
BAKE_EXE = SHADER_DIR / 'bin' / 'cw_terrain_bake.exe'          # (2026-12-11) one compile for all tiles, on the graphics card
REGISTERS = {('colour', 0): 0, ('colour', 1): 1, ('normal', 0): 2, ('normal', 1): 3, **{('scalar', i): 4 + i for i in range(5)}}
LIFT_RANGE = 8.0          # B = lift / 8 units x 255
RES_RANGE = 4.0           # G = residual / 4 + 128/255
TEXELS = 4096
MARGIN = 2048.0
HARNESS = r'''#define CW_HARNESS
#include "cw_terrain_data.hlsli"
#include "cw_terrain_resources.hlsli"
#include "cw_terrain_composition.hlsli"
RWTexture2D<float4> cwVt0 : register(u0);
RWTexture2D<float4> cwVt1 : register(u1);
RWTexture2D<float4> cwVt2 : register(u2);
[numthreads(8, 8, 1)]
void cs_main(uint3 tid : SV_DispatchThreadID, uint gi : SV_GroupIndex)
{
    float4 g = asfloat(kCwGenericBits[0]);
    float2 world = float2(g.z * (float)tid.x + g.x, g.w * (float)tid.y + g.y);
    cwFootprintRatio = 1.0;
    float2 px = float2(g.z + world.x, world.y);
    float2 py = float2(world.x, g.w + world.y);
    CwComposeOutput o = CwTerrainCompose(world, px, py, tid, gi);
    cwVt0[tid.xy] = o.vt0;
    cwVt1[tid.xy] = float4(0, 0, 0, 0);
    cwVt2[tid.xy] = o.vt2;
}
'''


# the same per-sample work as HARNESS; the tile's constant from the buffer, each strip of rows offset by cwTileBase.y (no early return: the
# composition may share work in the group; writes past the tile are dropped by the target's size, as in HARNESS)
HARNESS_CB = r'''#define CW_HARNESS
#define CW_BAKE_CB
#include "cw_terrain_data.hlsli"
#include "cw_terrain_resources.hlsli"
#include "cw_terrain_composition.hlsli"
RWTexture2D<float4> cwVt0 : register(u0);
RWTexture2D<float4> cwVt1 : register(u1);
RWTexture2D<float4> cwVt2 : register(u2);
[numthreads(8, 8, 1)]
void cs_main(uint3 tid : SV_DispatchThreadID, uint gi : SV_GroupIndex)
{
    uint3 p = uint3(tid.x, tid.y + cwTileBase.y, 0u);
    float4 g = asfloat(cwTileGeneric0);
    float2 world = float2(g.z * (float)p.x + g.x, g.w * (float)p.y + g.y);
    cwFootprintRatio = 1.0;
    float2 px = float2(g.z + world.x, world.y);
    float2 py = float2(world.x, g.w + world.y);
    CwComposeOutput o = CwTerrainCompose(world, px, py, p, gi);
    cwVt0[p.xy] = o.vt0;
    cwVt1[p.xy] = float4(0, 0, 0, 0);
    cwVt2[p.xy] = o.vt2;
}
'''


def _take(res, sx, sy, rr):
    """one tile's result folder -> its lift texels (the mean of rr x rr samples), the folder removed"""
    vt2 = np.fromfile(res / 'vt2.f32', '<f4').reshape(sy, sx, 4)[..., 1]
    hole = np.fromfile(res / 'vt0.f32', '<f4').reshape(sy, sx, 4)[..., 3] <= 0.5
    shutil.rmtree(res, ignore_errors=True)
    p = np.maximum((vt2 - 0.5) * 1280.0, 0.0).astype(np.float32)
    p[hole] = 0.0          # holes in the terrain: no lift
    del vt2, hole
    if rr > 1:
        p = p.reshape(sy // rr, rr, sx // rr, rr).mean(axis=(1, 3))
    return p


def square(play):
    """the picture's square for the play area [x0, y0, x1, y1] -> (origin [x, y], units a texel, texels)"""
    w, h = play[2] - play[0], play[3] - play[1]
    need = max(w, h) + 2 * MARGIN
    step = next((s for s in (2.0, 3.0, 4.0) if need <= s * TEXELS), 4.0)
    side = step * TEXELS
    cx, cy = 0.5 * (play[0] + play[2]), 0.5 * (play[1] + play[3])
    return [round(cx - side / 2), round(cy - side / 2)], step, TEXELS


def page(cache, grid, origin, step, size, say=print):
    """keep, residual (size x size, rows +y) from the map's terrain decals; none: keep 1, residual 0 -> (keep, residual, line)"""
    keep = np.ones((size, size), np.float64)
    residual = np.zeros((size, size), np.float64)
    src = Path(cache) / 'source' / 'terrain_decals' if cache else None
    if src is None or not (src / 'decal_records.bin').is_file() or not (src / 'decals.json').is_file():
        return keep, residual, 'no terrain decals: keep 1, residual 0'
    from . import terrain_decals as TD, terrain_decal_shapes as shapes, convert as cv
    rec = shapes.load_records(src / 'decal_records.bin')
    if not rec.get('count'):
        return keep, residual, 'no terrain decals: keep 1, residual 0'
    doc = json.loads((src / 'decals.json').read_text(encoding='utf8'))
    db = cv.material_db()
    by_key = {}
    for m in doc.get('materials') or []:
        nm = m.get('name') or db.by_hash(m['hash60']) or ('xmaterial_' + m['hash60'])
        by_key[int(m['pointer'], 16) if m.get('pointer') else int(m['hash60'], 16)] = nm
    inputs, why = TD._material_inputs(src)
    o = shapes.recover(rec)
    x0, y0 = origin[0] + 0.5 * step, origin[1] + 0.5 * step
    fine = np.zeros((size, size), np.float64)
    pics, used, skipped = {}, 0, {}
    for i in range(rec['count']):
        n = by_key.get(int(rec['asset'][i]))
        m = inputs.get(n)
        if m is None:
            skipped[n] = why.get(n, 'its material was not exported')
            continue
        ux, uy, L, W = float(o['dir_x'][i]), float(o['dir_y'][i]), float(o['length'][i]), float(o['width'][i])
        cx, cy = float(rec['x'][i]), float(rec['y'][i])
        r = 0.5 * math.hypot(L, W)
        c0, c1 = max(int(math.floor((cx - r - x0) / step)), 0), min(int(math.ceil((cx + r - x0) / step)), size - 1)
        r0, r1 = max(int(math.floor((cy - r - y0) / step)), 0), min(int(math.ceil((cy + r - y0) / step)), size - 1)
        if c0 > c1 or r0 > r1:
            continue
        C, R = np.meshgrid(np.arange(c0, c1 + 1), np.arange(r0, r1 + 1))
        dx, dy = x0 + C * step - cx, y0 + R * step - cy
        s, q = dx * ux + dy * uy, -dx * uy + dy * ux
        inside = (np.abs(s) <= L / 2) & (np.abs(q) <= W / 2)
        if not inside.any():
            continue
        a_u, a_v = (q / W + 0.5, s / L + 0.5) if m['turned'] else (s / L + 0.5, q / W + 0.5)
        if (n, 'h') not in pics:
            pics[(n, 'h')] = TD._picture(m['height'], 0)
            pics[(n, 'a')] = TD._picture(*m['coverage'])
        hh = TD._bilinear(pics[(n, 'h')], a_u[inside], a_v[inside])
        a = TD._bilinear(pics[(n, 'a')], a_u[inside], a_v[inside])
        dd = m['range'][0] + (m['range'][1] - m['range'][0]) * hh
        rr, cc = R[inside], C[inside]
        fine[rr, cc] = fine[rr, cc] * (1 - a) + dd * a
        keep[rr, cc] = keep[rr, cc] * (1 - a)
        used += 1
    gstep = float(grid['units_per_sample'])
    gmin = [float(grid['bounds_min'][0]), float(grid['bounds_min'][1])]
    gshape = (int(round((grid['bounds_max'][1] - gmin[1]) / gstep)) + 1, int(round((grid['bounds_max'][0] - gmin[0]) / gstep)) + 1)
    coarse_grid, _rep = TD.displacement(cache, gshape, gmin, gstep, say=lambda *a: None)
    coarse = np.zeros_like(fine)
    if coarse_grid is not None:
        gx = (origin[0] + (np.arange(size) + 0.5) * step - gmin[0]) / gstep
        gy = (origin[1] + (np.arange(size) + 0.5) * step - gmin[1]) / gstep
        xi = np.clip(np.floor(gx).astype(np.int64), 0, gshape[1] - 2)
        yi = np.clip(np.floor(gy).astype(np.int64), 0, gshape[0] - 2)
        fx = np.clip(gx - xi, 0.0, 1.0)[None, :]
        fy = np.clip(gy - yi, 0.0, 1.0)[:, None]
        g = coarse_grid
        coarse = ((g[np.ix_(yi, xi)] * (1 - fx) + g[np.ix_(yi, xi + 1)] * fx) * (1 - fy)
                  + (g[np.ix_(yi + 1, xi)] * (1 - fx) + g[np.ix_(yi + 1, xi + 1)] * fx) * fy)
    residual = fine - coarse
    line = '%d terrain decal records, %d drawn into the lift page%s' % (rec['count'], used, ('; LEFT OUT (no displacement inputs): %s' % ', '.join(
        sorted(str(k) for k in skipped))[:300]) if skipped else '')
    return keep, residual, line


def bake(resources, keep, residual, origin, step, size, work, say=print, sample=None):
    """the lift over the square through the harness -> (lift array (size x size, units), seconds) or (None, why)"""
    if not HARNESS_EXE.is_file():
        return None, 'the bake program is missing (%s)' % HARNESS_EXE
    resources, work = Path(resources).resolve(), Path(work).resolve()          # full paths: the helpers run inside the work folder
    work.mkdir(parents=True, exist_ok=True)
    for n in ('cw_terrain_resources.hlsli', 'cw_terrain_composition.hlsli'):
        shutil.copy(SHADER_DIR / n, work / n)
    data0 = (resources / 'cw_terrain_data.hlsli').read_text(encoding='utf8')
    manifest = json.loads((resources / 'resources.json').read_text(encoding='utf8'))
    lines = []

    def raw(png, register, srgb, mips):
        path = work / (Path(png).stem + '.rgba')
        im = Image.open(resources / png)
        if not path.exists():
            path.write_bytes(im.convert('RGBA').tobytes())
        lines.append('%d %d %d %d %d %s' % (register, im.size[0], im.size[1], int(srgb), int(mips), path))
    for atlas in manifest['atlases']:
        raw(atlas['file'], REGISTERS[(atlas['kind'], atlas['index'])], atlas['colour_space'] == 'srgb', True)
    for control in manifest['controls']:
        raw(control['file'], 9 + control['slot'], False, False)
    raw(manifest['distortion']['file'], 16, False, True)
    (work / 'bindings.txt').write_text('\n'.join(lines) + '\n', encoding='utf8')
    (work / 'harness.hlsl').write_text(HARNESS, encoding='utf8')
    sample = float(sample or step / 2.0)          # 2 x 2 samples a texel, as the user's Nuketown (12-10)
    n = int(round(size * step / sample))
    rr = max(1, int(round(step / sample)))
    # (2026-12-10, Satellite: the bake "stopped on tile 0 0" with 0.5 GB of memory free) LOW MEMORY: tiles of 2,048 samples (64 MB a result
    # file, not 256), each averaged into the final picture as it comes out; the full-resolution push is never held (it was 256 MB + 2 x 256 MB
    # of tile results at once). The same numbers: the mean of the same rr x rr samples per texel.
    mean = np.zeros((size, size), np.float32)
    t0 = time.time()
    # (2026-12-10) 4,096-sample tiles again: the bake program compiles the whole terrain shader for EVERY tile (~2 min each), so 2,048 tiles
    # made 16 compiles instead of 4 (Tundra). Satellite's "stopped on tile 0 0" was a shader limit, not memory. Each tile still goes straight
    # into the final picture (the full-size push is never held).
    tile = max(rr, (4096 // rr) * rr)
    count = ((n + tile - 1) // tile) ** 2
    i = data0.index('static const uint4 kCwGenericBits[16] = {')
    j = data0.index('uint4(', i)
    k = data0.index(')', j)
    done = 0
    # (2026-12-11, speed: Raid 2 x 5 min, Tundra 57 min) ALL tiles in one run of cw_terrain_bake.exe: the terrain shader compiled ONCE, run on
    # the graphics card (the old helper compiled it per tile and ran on WARP, Windows' software renderer, on the CPU). The same samples and
    # the same averaging; a graphics card's floating point may differ from WARP's in the last bits. CWBO3_LIFT_BAKER=old: the old helper.
    # Any failure falls back to the old helper, said.
    if not BAKE_EXE.is_file():
        say('!! terrain lift: the one-run bake program is missing (%s): baking tile by tile with the older, slower helper' % BAKE_EXE)
    if BAKE_EXE.is_file() and os.environ.get('CWBO3_LIFT_BAKER', '').lower() != 'old':
        tiles, rows = [], []
        for ty in range(0, n, tile):
            for tx in range(0, n, tile):
                sx, sy = min(tile, n - tx), min(tile, n - ty)
                start = (origin[0] + (tx + 0.5) * sample, origin[1] + (ty + 0.5) * sample)
                bits = struct.unpack('<4I', struct.pack('<4f', start[0], start[1], sample, sample))
                tiles.append((tx, ty, sx, sy))
                rows.append('t%d_%d %d %d %d %d %d %d' % (tx, ty, sx, sy, *bits))
        (work / 'cw_terrain_data.hlsli').write_text(data0, encoding='utf8')
        (work / 'harness_cb.hlsl').write_text(HARNESS_CB, encoding='utf8')
        (work / 'tiles.txt').write_text('\n'.join(rows) + '\n', encoding='utf8')
        out_dir = work / 'results'
        say('   terrain lift: baking %d tile(s) in one run (the terrain shader compiled once, on the graphics card when there is one)...' % len(tiles))
        r = subprocess.run([str(BAKE_EXE), str(work / 'harness_cb.hlsl'), str(work / 'bindings.txt'), str(work / 'tiles.txt'), str(out_dir)],
                           capture_output=True, text=True, errors='replace', cwd=str(work))
        if r.returncode == 0 and all((out_dir / ('t%d_%d' % (tx, ty)) / 'vt2.f32').is_file() for tx, ty, _sx, _sy in tiles):
            dev = next((ln.strip() for ln in (r.stdout or '').splitlines() if 'hardware' in ln or 'warp' in ln), '')
            for tx, ty, sx, sy in tiles:
                p = _take(out_dir / ('t%d_%d' % (tx, ty)), sx, sy, rr)
                mean[ty // rr:ty // rr + p.shape[0], tx // rr:tx // rr + p.shape[1]] = p
            shutil.rmtree(out_dir, ignore_errors=True)
            say('   terrain lift: %d tile(s) baked in %.0f s%s' % (len(tiles), time.time() - t0, (' (' + dev + ')') if dev else ''))
            return np.maximum(mean * keep + residual, 0.0), time.time() - t0
        text = ' | '.join(ln.strip() for ln in ((r.stdout or '') + '\n' + (r.stderr or '')).splitlines() if ln.strip() and 'warning X' not in ln)
        say('!! terrain lift: the one-run bake did not finish (exit %d: %s): baking tile by tile with the older helper instead (slower)' % (r.returncode, text[:500] or 'no message'))
        shutil.rmtree(out_dir, ignore_errors=True)
        t0 = time.time()
    # (2026-12-10, a user: "it's been like this for 15 mins") said before the first tile, and after EVERY tile (it said every 4th: Nuketown has
    # 4, so nothing appeared until the end); each tile compiles the terrain shader once, minutes on a slower PC
    say('   terrain lift: baking %d tile(s) on the graphics card; each one compiles the terrain shader first (about 2 - 4 minutes a tile; '
        'cw_terrain_harness.exe in Task Manager while it works)...' % count)
    for ty in range(0, n, tile):
        for tx in range(0, n, tile):
            sx, sy = min(tile, n - tx), min(tile, n - ty)
            start = (origin[0] + (tx + 0.5) * sample, origin[1] + (ty + 0.5) * sample)
            bits = struct.unpack('<4I', struct.pack('<4f', start[0], start[1], sample, sample))
            (work / 'cw_terrain_data.hlsli').write_text(data0[:j] + 'uint4(' + ', '.join('0x%08Xu' % b for b in bits) + data0[k:], encoding='utf8')
            res = work / ('results_%d_%d' % (tx, ty))
            r = subprocess.run([str(HARNESS_EXE), str(work / 'harness.hlsl'), str(work / 'bindings.txt'), str(res), str(sx), str(sy)],
                               capture_output=True, text=True, errors='replace', cwd=str(work))
            if r.returncode:          # the whole message (it was cut to its last 300 characters: "...possible.")
                text = ' | '.join(ln.strip() for ln in ((r.stdout or '') + '\n' + (r.stderr or '')).splitlines() if ln.strip() and 'warning X' not in ln)
                return None, 'the bake program stopped on tile %d %d (exit %d): %s' % (tx, ty, r.returncode, text[:700] or 'no message')
            p = _take(res, sx, sy, rr)
            mean[ty // rr:ty // rr + p.shape[0], tx // rr:tx // rr + p.shape[1]] = p
            done += 1
            say('   terrain lift: baked %d of %d tiles (%.0f s)' % (done, count, time.time() - t0))
    return np.maximum(mean * keep + residual, 0.0), time.time() - t0


def make(cache, grid, resources, play, out_png, work, say=print):
    """the whole lift picture for this terrain material -> dict(png, origin, step, size, units, stats) or (None, why)"""
    origin, step, size = square(play)
    say('   terrain lift: square %.0f x %.0f units from (%.0f, %.0f), %d texels of %g units (the play area + %.0f)' % (
        size * step, size * step, origin[0], origin[1], size, step, MARGIN))
    keep, residual, pline = page(cache, grid, origin, step, size, say)
    say('   terrain lift: ' + pline)
    lift, secs = bake(resources, keep, residual, origin, step, size, work, say)
    if lift is None:
        return None, secs
    img = np.zeros((size, size, 4), np.uint8)
    img[..., 0] = np.clip(np.round(keep * 255.0), 0, 255)
    img[..., 1] = np.clip(np.round(residual / RES_RANGE * 255.0) + 128, 0, 255)
    img[..., 2] = np.clip(np.round(lift / LIFT_RANGE * 255.0), 0, 255)
    img[..., 3] = 255
    out_png = Path(out_png)
    out_png.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(img, 'RGBA').save(out_png)
    stats = dict(mean=float(lift.mean()), p99=float(np.percentile(lift, 99)), max=float(lift.max()), clipped=float((lift > LIFT_RANGE).mean()))
    say('   terrain lift: baked in %.0f s: mean %.2f, 99%% under %.2f, max %.2f units' % (secs, stats['mean'], stats['p99'], stats['max']))
    shutil.rmtree(work, ignore_errors=True)
    return dict(png=str(out_png), origin=origin, step=step, size=size, units=step * size, stats=stats), ''
