"""Image conversions, Cold War -> BO3. Same maths as techset_map/imagelib/recipes.py; each returns a PIL image."""
import sys

import numpy as np
from PIL import Image


def rgba(path):
    return np.asarray(Image.open(path).convert('RGBA'))


def _out(a):
    return Image.fromarray(np.ascontiguousarray(a.astype(np.uint8)))


def _fit(a, shape):
    if a.shape[:2] == shape:
        return a
    return np.asarray(Image.fromarray(a).resize((shape[1], shape[0]), Image.BILINEAR))


def normal_z(a):
    """R,G kept, B rebuilt as Z (CW keeps gloss variance there; BO3's converter computes its own)."""
    x, y = a[..., 0] / 127.5 - 1.0, a[..., 1] / 127.5 - 1.0
    z = np.sqrt(np.clip(1.0 - x * x - y * y, 0.0, 1.0))
    o = a[..., :3].copy()
    o[..., 2] = np.rint((z + 1.0) * 127.5)
    return o


def to_linear(c):
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)


def to_srgb(c):
    c = np.clip(c, 0.0, 1.0)
    return np.where(c <= 0.0031308, c * 12.92, 1.055 * c ** (1 / 2.4) - 0.055)


def tint(a, t, w, colour_light):
    c = to_linear(a[..., :3] / 255.0)
    t = np.asarray(t, float)
    if colour_light:
        hi = c.mean(axis=2, keepdims=True) > 0.5
        r = np.where(hi, np.maximum(2 * c - 1, 0) * np.sqrt(t) + 2 * t * (1 - c), ((1 - 2 * c) * t + 2 * c) * t)
    elif t.mean() > 0.5:
        r = np.maximum(2 * t - 1, 0) * np.sqrt(c) + 2 * (1 - t) * c
    else:
        r = (c * (1 - 2 * t) + 2 * t) * c
    o = a.copy()
    o[..., :3] = np.rint(to_srgb(c + (r - c) * w[..., None]) * 255)
    return o


def levels(r, lv):
    """Cold War's mix levels on an 8-bit mask: m' = c + saturate(saturate(m - a) / max(b - a, 1e-4)) * (d - c), lv = (a, b, c, d)"""
    a, b, c, d = [float(x) for x in lv]
    m = r.astype(np.float64) / 255.0
    t = np.clip(np.clip(m - a, 0, 1) / max(b - a, 1e-4), 0, 1)
    return np.clip(np.rint((c + t * (d - c)) * 255), 0, 255).astype(np.uint8)


TILE_CAP = 2048          # longest side of a picture made by repeating a smaller one (a larger source keeps its own size)


def _pow2(n):
    return 1 << max(int(round(n)) - 1, 0).bit_length()


def is_pow2(n):
    return n > 0 and not n & (n - 1)


def to_pow2(im):
    """(2026-12-08, mp_diesel link: "ERROR: (image .../ximage_4594a72ed93aa3.png) mip maps not supported for non power of two", the rug
    p9_rus_amk_vs_carpet_rug_a lost its mix mask and drew with no techset) Black Ops 3 makes mip maps only for sides that are powers of two;
    Cold War has 960 x 540 pictures. -> the picture resized to the nearest power of two on each side (in log2, at least 4), or None when both
    sides already are one"""
    w, h = im.size
    if is_pow2(w) and is_pow2(h):
        return None
    import math
    nw, nh = (max(4, 1 << int(round(math.log2(max(v, 1))))) for v in (w, h))
    src = im if im.mode in ('RGB', 'RGBA', 'L', 'LA', 'I;16', 'I', 'F') else im.convert('RGBA')
    return src.resize((nw, nh), Image.LANCZOS)


def tile_shape(sizes, cap=TILE_CAP):
    """(rows, columns) of a baked picture: sizes = [(source rows, source columns, repeat y, repeat x)]; every source at its own resolution, rounded up
    to a power of two, at most `cap` a side unless a source that is not repeated is larger"""
    out = []
    for ax in (0, 1):
        want = max(s[ax] * max(abs(float(s[2 + ax])), 1e-6) for s in sizes)
        keep = max([s[ax] for s in sizes if abs(float(s[2 + ax])) <= 1.0] + [4])
        out.append(int(max(4, min(_pow2(want), max(cap, _pow2(keep))))))
    return tuple(out)


def tile(a, scale, rotation=0.0, shape=None):
    """The picture as Cold War's detail UV lays it over the unit square, resampled to shape (rows, columns):
        u' = cos*(u - .5) + sin*(v - .5) + .5,   v' = cos*(v - .5) - sin*(u - .5) + .5,   then x scale, wrapped
    (shader 6dc84c77c6ac7484). One repeat is first reduced to the size it gets in the output, so a picture repeated many times does not alias."""
    sx, sy = float(scale[0]), float(scale[1])
    if shape is None:
        shape = tile_shape([(a.shape[0], a.shape[1], sy, sx)])
    H, W = shape
    if a.ndim == 2:
        a = a[..., None]
    th, tw = max(1, min(a.shape[0], int(round(H / max(abs(sy), 1e-6))))), max(1, min(a.shape[1], int(round(W / max(abs(sx), 1e-6)))))
    if (th, tw) != a.shape[:2]:
        a = np.dstack([np.asarray(Image.fromarray(np.ascontiguousarray(a[..., c])).resize((tw, th), Image.LANCZOS)) for c in range(a.shape[2])])
    a = a.astype(np.float32)
    c, s = float(np.cos(rotation)), float(np.sin(rotation))
    out = np.empty((H, W, a.shape[2]), np.uint8)
    u = ((np.arange(W, dtype=np.float64) + 0.5) / W - 0.5)[None, :]
    for r0 in range(0, H, 256):          # in strips: the exporter builds pictures in threads
        v = ((np.arange(r0, min(r0 + 256, H), dtype=np.float64) + 0.5) / H - 0.5)[:, None]
        X = (c * u + s * v + 0.5) * sx * tw - 0.5
        Y = (c * v - s * u + 0.5) * sy * th - 0.5
        x0, y0 = np.floor(X), np.floor(Y)
        fx, fy = (X - x0).astype(np.float32)[..., None], (Y - y0).astype(np.float32)[..., None]
        x0, y0 = x0.astype(np.int64) % tw, y0.astype(np.int64) % th
        x1, y1 = (x0 + 1) % tw, (y0 + 1) % th
        o = (a[y0, x0] * (1 - fx) + a[y0, x1] * fx) * (1 - fy) + (a[y1, x0] * (1 - fx) + a[y1, x1] * fx) * fy
        out[r0:r0 + o.shape[0]] = np.clip(np.rint(o), 0, 255)
    return out


def flatness(shape, normal, detail, p):
    """(2026-12-12) Cold War's soft-light weight of a micro material, per pixel of the baked picture: 1 - |n.xy| of
        n = (((normal.rg - .5) x baseNormalHeight + .5) x 1.99219 - 1) + (detail.rg x 1.99219 - 1) x detailScaleHeight,  z = 1 - 0.6 |xy|^2,
    normalised (techset_mp_satellite 89bf / d133 / ac30 ps0). The normal map lies once over the UV, the detail normal as the tiling layer does."""
    nb = tile(normal[..., :2], [1.0, 1.0], 0.0, shape).astype(np.float64) / 255.0
    bnh = float(p.get('base_normal_height', 1.0))
    x = ((nb[..., 0] - 0.5) * bnh + 0.5) * 1.99219 - 1.0
    y = ((nb[..., 1] - 0.5) * bnh + 0.5) * 1.99219 - 1.0
    if detail is not None:
        ms = [float(v) for v in (p.get('micro_scale') or [1, 1])[:2]]
        nd = tile(detail[..., :2], ms, float(p.get('rotation') or 0.0), shape).astype(np.float64) / 255.0
        dsh = float(p.get('detail_scale_height', 1.0))
        x = x + (nd[..., 0] * 1.99219 - 1.0) * dsh
        y = y + (nd[..., 1] * 1.99219 - 1.0) * dsh
    xy2 = x * x + y * y
    z = 1.0 - 0.6 * xy2
    return np.clip(1.0 - np.sqrt(xy2 / np.maximum(xy2 + z * z, 1e-12)), 0.0, 1.0)


def micro_color(a, m, p, normals=None):
    """Colour map of a micro material in linear light, the alpha of the tiling colour. b = base colour a (uv x base_scale), t = tiling colour m:
    multiply (shader 6dc84c77c6ac7484):  b x lerp(1, t, blend)
    soft light (2026-12-12, Satellite's rock cliffs, rules/cw_micro_blends.json): lerp(b, S, w), S = (1 - 2b) t^2 + 2 b t (squared = micro) or
        (1 - 2t) b^2 + 2 t b (squared = base); w = blend, or blend x flatness() when the weight is the normal's flatness (normals = (normal, detail))"""
    bs, ms = [float(x) for x in (p.get('base_scale') or [1, 1])[:2]], [float(x) for x in (p.get('micro_scale') or [1, 1])[:2]]
    rot, blend = float(p.get('rotation') or 0.0), float(1.0 if p.get('blend') is None else p['blend'])
    whole = all(abs(x - round(x)) < 1e-3 and round(x) >= 1 for x in bs)
    shape = tile_shape([(a.shape[0], a.shape[1], bs[1] if whole else 1.0, bs[0] if whole else 1.0), (m.shape[0], m.shape[1], ms[1], ms[0])])
    t = tile(m, ms, rot, shape)
    if whole:
        b = to_linear(tile(a[..., :3], bs, 0.0, shape) / 255.0)
    else:          # the base colour spans several UV repeats: no picture over one repeat can hold it, its average colour stands in
        b = to_linear(a[..., :3].reshape(-1, 3) / 255.0).mean(0)[None, None, :]
    tl = to_linear(t[..., :3] / 255.0)
    if p.get('blend_mode') == 'soft_light':
        s = (1.0 - 2.0 * b) * tl * tl + 2.0 * b * tl if p.get('squared') == 'micro' else (1.0 - 2.0 * tl) * b * b + 2.0 * tl * b
        w = blend
        if p.get('weight') == 'flatness' and normals is not None and normals[0] is not None:
            w = (blend * flatness(shape, normals[0], normals[1], p))[..., None]
        lin = b + (s - b) * w
    else:
        lin = b * (1.0 + blend * (tl - 1.0))
    o = np.empty(shape + (4,), np.uint8)
    o[..., :3] = np.rint(to_srgb(lin) * 255)
    o[..., 3] = t[..., 3] if t.shape[2] > 3 else 255
    return o


def convert(recipe, params, src, find):
    """recipe + params + source path -> PIL image. `find(name)` gives the path of another exported image, or None."""
    p = params or {}
    if recipe == 'ocean_fft':          # (2026-12-19) not a Cold War picture: the plug-in's baked FFT ocean, one cascade's looping atlas (ocean_fft.py)
        from . import ocean_fft
        return ocean_fft.atlas_image(p)
    a = rgba(src)
    if recipe == 'micro_color':
        if p.get('micro_builtin') is not None:          # the tiling colour is one of the game's built-in pictures: one colour (convert.BUILTIN_RGBA)
            m = np.empty((4, 4, 4), np.uint8)
            m[...] = np.asarray((list(p['micro_builtin']) + [255])[:4], np.uint8)
        else:
            q = find(p['micro_image'])
            if q is None:
                return None
            m = rgba(q)
        normals = None
        if p.get('blend_mode') == 'soft_light' and p.get('weight') == 'flatness' and p.get('normal_image'):
            qn = find(p['normal_image'])
            qd = find(p['detail_image']) if p.get('detail_image') else None
            if qn is None:          # loud: the weight falls back to blendStrength alone
                print('!! micro colour of %s: its normal map %s was not found: the soft-light weight is blendStrength only' % (
                    getattr(src, 'name', src), p['normal_image']), file=sys.stderr)
            else:
                if p.get('detail_image') and qd is None:
                    print('!! micro colour of %s: its detail normal %s was not found: the flatness uses the normal map only' % (
                        getattr(src, 'name', src), p['detail_image']), file=sys.stderr)
                normals = (rgba(qn), rgba(qd) if qd is not None else None)
        o = micro_color(a, m, p, normals)
        return _out(o[..., :3] if o[..., 3].min() == 255 else o)
    if p.get('tile'):          # a map of the tiling layer of a micro material: repeated over the unit square as the detail UV does
        a = tile(a, p['tile'], float(p.get('tile_rotation') or 0.0))
    if recipe in ('color', 'color_rgb'):
        if recipe == 'color_rgb' or a[..., 3].min() == 255:
            return _out(a[..., :3])
        return _out(a)
    if recipe in ('normal_z', 'normal_variance_to_z'):
        h = p.get('baseNormalHeight')
        if h is not None:   # xy = ((rg - .5) * h + .5) * 1.99951 - 1
            a = a.copy()
            a[..., :2] = np.clip(np.rint(((a[..., :2] / 255.0 - 0.5) * h + 0.5) * 255), 0, 255)
        return _out(normal_z(a))
    if recipe in ('single_channel_r', 'gray_r', 'reveal_r', 'fullspec_to_mask'):
        shape_pic = None
        if p.get('shape_image'):
            # (2026-12-07) a reveal decal's own cut-out (Cold War alphaMap, Gas Station road sign lettering, APC dirt): Black Ops 3's reveal types cut by
            # alphaRevealMap ONLY (colorMap.a is never read, techset_map/bo3/compiled/equations.md Q6). The reveal is laid out as Cold War repeats it
            # (shape_tile = its revealScale) and multiplied by shape.r x shape_scalar; the material's revealScale becomes 1 (convert.reveal_decal_shape).
            q = find(p['shape_image'])
            if q is None:
                return None
            shape_pic = rgba(q)
            st = [float(x) for x in (p.get('shape_tile') or [1, 1])[:2]]
            shape = tile_shape([(a.shape[0], a.shape[1], st[1], st[0]), (shape_pic.shape[0], shape_pic.shape[1], 1, 1)])
            a = tile(a, st, 0.0, shape) if any(abs(x - 1.0) > 1e-6 for x in st) else _fit(a, shape)
            shape_pic = _fit(shape_pic, shape)
        r = a[..., 0]
        if p.get('levels'):
            r = levels(r, p['levels'])
        if p.get('alpha_scalar') is not None:          # a coverage mask in its own slot (lit_decal_normal* alphaMaskMap): Cold War's mask.r x alphaScalar (2026-11-28)
            r = np.clip(np.rint(r * float(p['alpha_scalar'])), 0, 255).astype(np.uint8)
        if p.get('invert_if_bright_border') and not p.get('invert'):          # (2026-12-12) planner: Cold War's invert setting was not read
            ring = np.concatenate([r[:2].ravel(), r[-2:].ravel(), r[:, :2].ravel(), r[:, -2:].ravel()]).astype(np.float64)
            if ring.mean() > 128 and float(r.mean()) < ring.mean():          # bright border, darker shape inside: the picture is inverted
                p = dict(p, invert=True)
                print('reveal picture with a bright border (mean %.0f): inverted, its shape is the dark part (Cold War\'s invert setting was not read)'
                      % ring.mean(), file=sys.stderr)
        r = 255 - r if p.get('invert') else r
        if shape_pic is not None:
            r = np.clip(np.rint(r.astype(np.float64) * shape_pic[..., 0] / 255.0 * float(p.get('shape_scalar', 1.0))), 0, 255).astype(np.uint8)
        return _out(r)
    if recipe == 'alpha_to_mask':
        return _out(a[..., 3])
    if recipe == 'roughness_to_bo3_gloss':
        q = np.clip(p.get('lo', 0.0) + a[..., 0] / 255.0 * (p.get('hi', 1.0) - p.get('lo', 0.0)), 1e-3, 1.0)
        return _out(np.rint(np.clip(np.log2(np.maximum(2.0 / q ** 4 - 2.0, 1e-9)) / 17.0, 0, 1) * 255))
    if recipe == 'decal_alpha_pack':
        q = find(p['alpha_image'])
        if q is None:
            return None
        m = rgba(q)
        shape = max(a.shape[:2], m.shape[:2], key=lambda s: s[0] * s[1])
        a, m = _fit(a, shape), _fit(m, shape)
        o = a.copy()
        o[..., 3] = np.clip(np.rint(m[..., 0] * float(p.get('alpha_scalar', 1.0))), 0, 255)
        return _out(o)
    if recipe == 'builtin_alpha_pack':
        # (2026-11-28) the colour is one of the game's built-in pictures ($white_diffuse, $black_color ...: one colour) and the cut-out a real alpha picture:
        # src IS the alpha picture. RGB = the built-in's colour (p['color'], the value Greyhound exports for it), A = alpha.r x alphaScalar, as decal_alpha_pack.
        # Before, the built-in was written and the alpha dropped (mp_sm_vault 6, Berlin 2, Nuketown 20 decals lost their shape).
        o = np.empty(a.shape[:2] + (4,), np.uint8)
        o[..., :3] = np.asarray(p['color'][:3], np.uint8)
        o[..., 3] = np.clip(np.rint(a[..., 0] * float(p.get('alpha_scalar', 1.0))), 0, 255)
        if p.get('tint_recipe') and p.get('tint'):          # a soft-light / colour-light tint baked into that colour (the tint-bake branch of convert.material_fields)
            w = np.full(a.shape[:2], float(p['color'][3] if len(p['color']) > 3 else 255) / 255.0)          # strength from the colour's own alpha, as tint_softlight
            if p.get('strength') is not None:
                w = np.full(a.shape[:2], float(p['strength']))
            if p.get('mask'):
                q = find(p['mask'])
                if q is None:
                    return None
                w = _fit(rgba(q), a.shape[:2])[..., 0] / 255.0
            o = tint(o, p['tint'][:3], w, p['tint_recipe'] == 'tint_colorlight')
        return _out(o)
    if recipe == 'mix_pack':
        q = find(p['g_image'])
        g = None if q is None else rgba(q)[..., 0]
        shape = a.shape[:2] if g is None else max(a.shape[:2], g.shape[:2], key=lambda s: s[0] * s[1])
        r = _fit(a, shape)[..., 0]
        if p.get('levels'):
            r = levels(r, p['levels'])
        g = np.zeros_like(r) if g is None else _fit(g, shape)
        return _out(np.dstack([r, g, np.zeros_like(r), np.full_like(r, 255)])) if q is not None else None
    if recipe in ('tint_softlight', 'tint_colorlight'):
        w = a[..., 3] / 255.0
        if p.get('strength') is not None:          # a built-in picture is bound as the tint mask: one value everywhere
            w = np.full(a.shape[:2], float(p['strength']))
        if p.get('mask'):
            q = find(p['mask'])
            if q is None:
                return None
            w = _fit(rgba(q), a.shape[:2])[..., 0] / 255.0
        o = tint(a, p['tint'][:3], w, recipe == 'tint_colorlight') if p.get('tint') else a.copy()
        if p.get('alpha_image'):          # the material's cut-out: alpha picture .r into the alpha, as decal_alpha_pack does
            q = find(p['alpha_image'])
            if q is None:
                return None
            m = rgba(q)
            if m.shape[:2] != o.shape[:2]:
                shape = max(o.shape[:2], m.shape[:2], key=lambda s: s[0] * s[1])
                o, m = _fit(o, shape), _fit(m, shape)
            o = o.copy()
            o[..., 3] = np.clip(np.rint(m[..., 0] * float(p.get('alpha_scalar', 1.0))), 0, 255)
        return _out(o)
    raise ValueError('unknown recipe ' + recipe)
