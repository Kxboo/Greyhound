r"""What may hide what in game (Umbra), decided by SHAPE (2026-12-14, the user: "rethinking how world pieces are baked ... by occluders").

Black Ops 3's linker gives Umbra every static model and splits each one by MATERIAL TYPE: opaque types occlude, see-through types (alpha
test, glass, decals) are only hidden (research\umbra_review_20261208; per-placement keys such as umbra_target_only are read by no mod tool).
Umbra closes every gap smaller than the map's smallest hole (Treyarch: 7 units). An opaque fence, railing, blind or grate whose gaps are smaller
than that becomes a solid wall to it, and what is seen through the gaps vanishes ("flicker"). Measured: Drive's rustic wood fence rows are
47 % covered, 94 % after Umbra closes 7-unit gaps (research\umbra_flicker_20261212\false_walls.py, the same measurement as here).

The rule, for every spline piece and prop model of a package, per opaque material:
  - a thin panel (its triangles spread over two axes, thin on the third), really less than COVER_MAX covered, that closing gaps under HOLE
    units makes at least GAIN more covered, is a FALSE WALL;
  - its triangles get a copy of the material in BO3's alpha-test twin of the same type (lit_detail -> lit_detail_alphatest ...): same slots,
    same picture; a picture without an alpha channel (or with alpha >= 128 everywhere) passes the test everywhere, so it draws exactly the same,
    but the linker hands it to Umbra as a target, not an occluder. The rest of the model (posts, frames) stays an occluder.
  - a material whose type has no twin in BO3 (the micro-tile blends) or whose picture would be cut by the alpha test is listed, not changed.
Merged world pieces are not looked at yet (every material of a 1,024-unit cell mixed: needs a grouping by nearness first): counted in the report.
TAKEN OUT 2026-12-16 (the user: "it never worked and it was regressive"): the card row, the export step and the patch step are gone. The
same alpha-test twin drew Drive's fence materials INVISIBLE in game on 12-14 (reverted that morning), and the flicker it was meant to fix
was the world pieces (fixed by world injection, 12-14/15). Only _faces() is still used (terrain_contact reads model faces with it).
"""
import json
import re
from pathlib import Path

import numpy as np

HOLE = 7.0          # Treyarch's umbraSmallestHole (mp_combine / mp_sector, and what CWBO3_UMBRA_TREYARCH writes)
COVER_MAX = 0.8          # really covered below this ...
GAIN = 0.25          # ... and this much more covered once Umbra closes the gaps: a false wall
MIN_SPAN = 24.0          # units: a panel at least this tall
THIN = 0.2          # its thickness at most this share of its height
MAX_LEN = 4096.0
CHUNK = 96.0          # units: a curving / bending fence is measured in lengths this long
SUFFIX = '_ut'          # the twin copy's name: <material>_ut ("umbra target")
TWINS = {'lit': 'lit_alphatest', 'lit_plus': 'lit_alphatest_plus', 'lit_advanced': 'lit_alphatest_advanced',
         'lit_nocull': 'lit_alphatest_nocull', 'lit_nocull_plus': 'lit_alphatest_nocull_plus', 'lit_nocull_advanced': 'lit_alphatest_nocull_advanced',
         'lit_detail': 'lit_detail_alphatest', 'lit_detail_plus': 'lit_detail_alphatest_plus', 'lit_detail_advanced': 'lit_detail_alphatest_advanced',
         'lit_bloat': 'lit_alphatest_bloat', 'lit_advanced_bloat': 'lit_alphatest_advanced_bloat', 'lit_detail_plus_bloat': 'lit_detail_alphatest_plus_bloat',
         'lit_advanced_fullspec': 'lit_alphatest_advanced_fullspec'}
SEE_THROUGH = re.compile(r'alphatest|decal|glass|transparent|water|emissive|effect|vegetation|hair|cloth|sky|shadowcaster|tools|reveal|backlit')
NAMES = re.compile(rb'\x00\xa7..([A-Za-z0-9_/\-\.\$]{2,128})\x00', re.S)


RETIRED = ('the fences / railings see-through to Umbra test drew materials invisible on Drive (12-14) and the flicker it was for came from '
           'the world pieces (fixed by world injection).')


def wanted():
    import os
    return (os.environ.get('CWBO3_UMBRA_ROLES') or '').strip().lower() in ('1', 'on', 'yes', 'true')


def measure(T):
    """triangles (n, 3, 3) of one material of one model -> dict(coverage, closed, size) for a thin panel, or None (not a panel)"""
    from PIL import Image, ImageDraw
    from scipy import ndimage
    P = T.reshape(-1, 3)
    a = np.linalg.norm(np.cross(T[:, 1] - T[:, 0], T[:, 2] - T[:, 0]), axis=1) / 2
    if a.sum() <= 0:
        return None
    c = T.mean(1)
    mu = (c * a[:, None]).sum(0) / a.sum()
    cov = ((c - mu).T * a) @ (c - mu) / a.sum()
    _w, vec = np.linalg.eigh(cov)
    ax = vec[:, ::-1]
    Q = (P - mu) @ ax
    ext = Q.max(0) - Q.min(0)
    if ext[1] < MIN_SPAN or ext[2] > THIN * ext[1] or ext[0] > MAX_LEN:
        return None
    W, H = int(np.ceil(ext[0])) + 2, int(np.ceil(ext[1])) + 2
    if W * H > 6e6:
        return None
    img = Image.new('1', (W, H), 0)
    dr = ImageDraw.Draw(img)
    q = Q.reshape(-1, 3, 3)[:, :, :2] - Q[:, :2].min(0) + 1
    for tri in q:
        dr.polygon([tuple(p) for p in tri], fill=1)
    disk = lambda d: (lambda r: np.add.outer(np.arange(-r, r + 1) ** 2, np.arange(-r, r + 1) ** 2) <= r * r)(max(1, int(round(d / 2))))
    m = np.pad(np.asarray(img, bool), 72)
    # the panel's outline (its gaps filled): closed with a 64-unit disk on a quarter-size copy (16 times fewer pixels, the same outline to
    # within a few units), back to full size
    h4, w4 = (m.shape[0] + 3) // 4, (m.shape[1] + 3) // 4
    m4 = np.zeros((h4 * 4, w4 * 4), bool)
    m4[:m.shape[0], :m.shape[1]] = m
    m4 = m4.reshape(h4, 4, w4, 4).any(axis=(1, 3))
    o4 = ndimage.binary_fill_holes(ndimage.binary_closing(m4, disk(16)))
    outline = np.repeat(np.repeat(o4, 4, axis=0), 4, axis=1)[:m.shape[0], :m.shape[1]] | m
    area = outline.sum()
    if area < 400:
        return None
    return dict(coverage=float(m.sum() / area), closed=float((ndimage.binary_closing(m, disk(HOLE)) | m).sum() / area),
                size=[round(float(x)) for x in ext])


def false_wall(T):
    """the measurement of a material's triangles; a fence that bends or curves is no single panel, so it is cut into CHUNK-unit lengths along
    its run (nearly straight even on a curve) and is a false wall when most of the lengths that are panels are -> measurement dict or None"""
    fw = lambda r: r is not None and r['coverage'] < COVER_MAX and r['closed'] - r['coverage'] >= GAIN
    r = measure(T)
    if r is not None:
        return r if fw(r) else None
    c = T.mean(1)
    cc = c - c.mean(0)
    _w, vec = np.linalg.eigh(cc.T @ cc)
    s = cc @ vec[:, -1]          # along the run
    rows, hits = [], 0
    for k in range(int(np.floor(s.min() / CHUNK)), int(np.floor(s.max() / CHUNK)) + 1):
        sel = (s >= k * CHUNK) & (s < (k + 1) * CHUNK)
        if sel.sum() < 4:
            continue
        m = measure(T[sel])
        if m is None:
            continue
        rows.append(m)
        hits += fw(m)
    if len(rows) >= 2 and hits >= 0.5 * len(rows):
        return dict(coverage=float(np.mean([m['coverage'] for m in rows])), closed=float(np.mean([m['closed'] for m in rows])),
                    size=[round(float(x)) for x in (T.reshape(-1, 3).max(0) - T.reshape(-1, 3).min(0))], lengths=len(rows), false_lengths=hits)
    return None


def _faces(d, f):
    """{material index: [(i, j, k)]}, [names], positions of a decoded XMODEL_BIN: the vectorised reader (colour_sets), else the walker"""
    from . import colour_sets as CS, glow_glass as GG, siege
    fm = CS._face_materials(d)
    blk = CS._material_block(d)
    P = siege.bin_positions(d)
    if fm is not None and blk is not None and P is not None:
        offs, vidx = fm
        mats = np.frombuffer(d, np.uint8)[np.asarray(offs, np.int64)]
        tris = {}
        for i in np.unique(mats):
            tris[int(i)] = vidx[mats == i].tolist()
        names = [''] * (max(k for _o, k, _n in blk[1]) + 1 if blk[1] else 0)
        for _o, k, n in blk[1]:
            names[k] = n
        return tris, names, np.asarray(P, float)
    return GG.material_triangles(f)


def _thin(V):
    """the model's corners spread over two axes and thin on the third (a panel: fence, railing, blind, grate)"""
    c = V - V.mean(0)
    _w, vec = np.linalg.eigh(c.T @ c)
    Q = c @ vec[:, ::-1]
    ext = Q.max(0) - Q.min(0)
    return ext[1] >= MIN_SPAN and ext[2] <= THIN * ext[1] and ext[0] <= MAX_LEN


IMAGE = re.compile(r'^\t"([^"\n]+)" \( "image\.gdf" \)\r?\n\t\{\r?\n(.*?)^\t\}', re.M | re.S)
BASE = re.compile(r'^\t\t"baseImage" "([^"]*)"', re.M)


def image_files(bo3):
    """{picture name (lower): its file} of every image entry in the package's GDTs (colour_sets.gdt_entries reads models and materials only)"""
    out = {}
    for g in sorted(Path(bo3, 'source_data').rglob('*.gdt')):
        try:
            t = g.read_text(encoding='utf8', errors='replace')
        except OSError:
            continue
        for m in IMAGE.finditer(t):
            b = BASE.search(m.group(2))
            if b:
                out.setdefault(m.group(1).lower(), Path(bo3) / b.group(1).replace('\\\\', '\\'))
    return out


def picture_alpha_ok(images, colour_map):
    """True when the material's colour picture lets an alpha test through everywhere (no alpha channel, or alpha >= 128 everywhere)"""
    if not colour_map or colour_map.startswith('$'):
        return True
    p = images.get(colour_map.lower())
    if p is None:
        return False
    if not p.is_file():
        return False
    try:
        from PIL import Image
        im = Image.open(p)
        if im.mode not in ('RGBA', 'LA', 'PA') and 'transparency' not in im.info:
            return True
        return int(np.asarray(im.convert('RGBA'))[..., 3].min()) >= 128
    except Exception:          # noqa: BLE001 - unreadable: not changed (listed)
        return False


def plan(final, say=print):
    """-> (changes {model file: {material: twin name}}, twins {twin name: (material, twin type)}, report dict). Read only."""
    from . import colour_sets as CS, glow_glass as GG, siege
    final = Path(final)
    bo3 = final / 'bo3'
    entries = CS.gdt_entries(bo3 / 'source_data', deep=True)
    world = set()
    for f in final.joinpath('report').rglob('world_report.json'):
        try:
            world |= {str(r.get('model') or '').lower() for r in json.loads(f.read_text(encoding='utf8')).get('models') or []}
        except (OSError, ValueError):
            pass
    rep = dict(schema='cw-bo3-umbra-roles-v1', hole=HOLE, models_checked=0, world_pieces_not_checked=0, false_walls=[], no_twin=[], picture_cut=[])
    changes, twins = {}, {}
    seen_mat, images = {}, None
    for (kind, mname), (mdl, kv, _g) in entries.items():
        if kind != 'xmodel':
            continue
        if mname in world:
            rep['world_pieces_not_checked'] += 1
            continue
        lods = [kv[f] for f in CS.XFIELDS if f in kv]
        if not lods:
            continue
        f0 = bo3 / 'model_export' / lods[0].replace('\\\\', '\\')
        if not f0.is_file():
            continue
        try:
            d, _p = siege._load_bin(f0)
            names = [m.group(1).decode('latin1') for m in NAMES.finditer(d)]
            types = {n: (entries.get(('material', n.lower())) or (None, {}))[1].get('materialType', '') for n in names}
            if not any(t and not SEE_THROUGH.search(t) for t in types.values()):
                continue
            tris, names2, P = _faces(d, f0)
        except Exception:          # noqa: BLE001 - a model this reader does not take
            continue
        rep['models_checked'] += 1
        for i, n in enumerate(names2):
            t = types.get(n) or (entries.get(('material', n.lower())) or (None, {}))[1].get('materialType', '')
            if not t or SEE_THROUGH.search(t) or i not in tris or len(tris[i]) < 4:
                continue
            r = false_wall(P[np.array(tris[i], np.int64)])
            if r is None:
                continue
            row = dict(model=mdl, material=n, type=t, coverage=round(r['coverage'], 3), closed_at_hole=round(r['closed'], 3), size=r['size'])
            twin = TWINS.get(t)
            if twin is None:
                rep['no_twin'].append(row)
                continue
            ok = seen_mat.get(n.lower())
            if ok is None:
                if images is None:
                    images = image_files(bo3)
                ok = seen_mat[n.lower()] = picture_alpha_ok(images, (entries.get(('material', n.lower())) or (None, {}))[1].get('colorMap', ''))
            if not ok:
                rep['picture_cut'].append(row)
                continue
            new = (n[:63 - len(SUFFIX)] + SUFFIX)
            twins[new] = (n, twin)
            for lf in lods:
                changes.setdefault(str(bo3 / 'model_export' / lf.replace('\\\\', '\\')), {})[n] = new
            rep['false_walls'].append(dict(row, twin=twin, copy=new))
    return changes, twins, rep


def apply(final, name, say=print, backup=None):
    """the package's false walls become see-through to Umbra (module text) -> report"""
    from . import colour_sets as CS, material_conflicts as MC
    final = Path(final)
    bo3 = final / 'bo3'
    changes, twins, rep = plan(final, say)
    entries = CS.gdt_entries(bo3 / 'source_data', deep=True)
    lines = ['{']
    for new, (old, twin) in sorted(twins.items()):
        kv = dict(entries[('material', old.lower())][1], materialType=twin)
        kv.setdefault('alphaTest', 'GE128')
        lines += ['\t"%s" ( "material.gdf" )' % new, '\t{'] + ['\t\t"%s" "%s"' % x for x in kv.items()] + ['\t}']
    files = 0
    for f, ren in sorted(changes.items()):
        p = Path(f)
        if not p.is_file():
            continue
        raw = MC.read_bin(p)
        n_all = 0
        for old, new in ren.items():
            raw, n = MC.rename_material(raw, old, new)
            n_all += n
        if n_all:
            if backup:
                b = Path(backup) / p.relative_to(final)
                b.parent.mkdir(parents=True, exist_ok=True)
                if not b.exists():
                    b.write_bytes(p.read_bytes())
            MC.write_bin(p, raw)
            files += 1
    if len(lines) > 1:
        g = bo3 / 'source_data' / 'cold_war' / name / ('%s_umbra_roles.gdt' % name)
        g.parent.mkdir(parents=True, exist_ok=True)
        g.write_bytes(('\r\n'.join(lines + ['}']) + '\r\n').encode('utf8'))
    rep['files_changed'] = files
    rep['twins'] = len(twins)
    (final / 'report').mkdir(parents=True, exist_ok=True)
    (final / 'report' / 'umbra_roles.json').write_text(json.dumps(rep, indent=1), encoding='utf8')
    say('what hides what (Umbra, TEST): %d false walls (thin parts with gaps under %g units) made see-through to Umbra in %d model files with %d '
        'twin materials; %d models checked, %d merged world pieces not checked yet' % (len(rep['false_walls']), HOLE, files, len(twins),
                                                                                    rep['models_checked'], rep['world_pieces_not_checked']))
    for r in rep['false_walls'][:12]:
        say('   %s  %s: %.0f%% covered, %.0f%% to Umbra -> %s (%s)' % (r['model'], r['material'], 100 * r['coverage'], 100 * r['closed_at_hole'], r['copy'], r['twin']))
    for r in rep['no_twin'][:12]:
        say('   !! %s  %s (%s): a false wall (%.0f%% covered, %.0f%% to Umbra) LEFT AS IT IS: BO3 has no alpha-test twin of that type' % (
            r['model'], r['material'], r['type'], 100 * r['coverage'], 100 * r['closed_at_hole']))
    for r in rep['picture_cut'][:12]:
        say('   !! %s  %s: a false wall LEFT AS IT IS: its picture has see-through alpha, an alpha test would cut it' % (r['model'], r['material']))
    return rep
