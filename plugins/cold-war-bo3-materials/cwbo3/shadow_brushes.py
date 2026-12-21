r"""TEST (2026-12-14, off by default): Cold War's shadow-only surfaces as Black Ops 3 SHADOWCASTER BRUSHES.

The user on the installer's clash list: "for shadow caster and no draw are you using the correct tools material and techset?"
Cold War draws some surfaces into its shadow maps only (techsets convert.SHADOW_ONLY_TECHSETS: mc/shadowcaster, wc/shadowcaster,
mc/caulk_shadow_primary ...): invisible boxes that cast a room's shadow. Black Ops 3's own tool for that is a BRUSH with its `shadowcaster`
material (texture_assets/code.gdt: type shadowcaster, casts shadows, draws nothing); on a model that type draws an opaque black surface
(Raid's black box, 12-13), so the model surfaces stay drawn-nothing (convert.shadow_only) and these brushes bring the shadow back.

For every placed model (world pieces included) that uses a shadow-only material, its shadow triangles are grouped into pieces (corners
shared by position) and each piece becomes one brush:
    closed and convex (a box)  -> its own planes, exact;
    anything else              -> the convex hull of its corners (casts a little more shadow than the shape), said;
    flat (a card)              -> a slab HALF_THICK thick on each side of it, said.
The planes are moved to the map with the placement (origin, angles, scale). All brushes go into one prefab, <map>_cw_shadow_brushes.map,
layer "<map> shadow casters (TEST)", placed by the map prefab: delete that layer in Radiant to take them out. report/shadow_brushes.json
counts every placement, piece and brush.
Switch: export with CWBO3_SHADOW_BRUSHES=1 (Advanced options > Lighting), or `cw_bo3.py patch ... --steps shadow_brushes` on any package.
"""
import json
import uuid
from pathlib import Path

import numpy as np

SHADOW_MATERIAL = 'shadowcaster'          # BO3's own brush tool (texture_assets/code.gdt)
LAYER = 'shadow casters (TEST)'
SNAP = 0.01          # units: corners closer than this are the same corner
PLANE_EPS = 0.25          # units: a corner this far outside a plane still counts as on it (exported positions are rounded)
HALF_THICK = 0.5          # units: a flat card becomes a slab this thick on each side
MIN_SIZE = 0.5          # units: pieces smaller than this on every side are left out (said)
NAMES = __import__('re').compile(rb'\x00\xa7..([A-Za-z0-9_/\-\.\$]{2,128})\x00', __import__('re').S)          # material records of an XMODEL_BIN


def wanted():
    import os
    return (os.environ.get('CWBO3_SHADOW_BRUSHES') or '').strip().lower() in ('1', 'on', 'yes', 'true')


def world_pieces_with(final, cw_names):
    """(world pieces that use one of these Cold War materials, every world piece) from report/world/world_report.json (its rows list each
    piece's Cold War materials): the world is most of a map's model files, and reading one is slow, so only those pieces are read"""
    use, every = set(), set()
    for f in Path(final, 'report').rglob('world_report.json'):
        try:
            rows = json.loads(f.read_text(encoding='utf8')).get('models') or []
        except (OSError, ValueError):
            continue
        for r in rows:
            m = str(r.get('model') or '').lower()
            every.add(m)
            if cw_names & {str(x).lower() for x in r.get('materials') or []}:
                use.add(m)
    return use, every


def shadow_materials(final, cw=None):
    """{BO3 material name (lower)} of the package's shadow-only materials (their Cold War techset, from the material reports); cw (a set)
    gets their Cold War names"""
    from .convert import SHADOW_ONLY_TECHSETS
    out = set()
    for f in Path(final, 'report').rglob('material_report.json'):
        try:
            d = json.loads(f.read_text(encoding='utf8'))
        except (OSError, ValueError):
            continue
        rows = d.get('report') if isinstance(d, dict) else d          # convert's report: the rows are under 'report' ('materials' is a count)
        for r in rows if isinstance(rows, list) else []:
            if isinstance(r, dict) and str(r.get('techset') or '').lower() in SHADOW_ONLY_TECHSETS and (r.get('bo3') or r.get('name')):
                out.add(str(r.get('bo3') or r.get('name')).lower())
                if cw is not None and r.get('name'):
                    cw.add(str(r['name']).lower())
    return out


def _pieces(P, tris):
    """the triangles grouped into pieces that share corners (by position) -> [array of corner positions]"""
    key = np.round(P / SNAP).astype(np.int64)
    _u, inv = np.unique(key, axis=0, return_inverse=True)
    inv = inv.reshape(-1)
    parent = list(range(int(inv.max()) + 1 if len(inv) else 0))

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a
    for t in tris:
        a = find(int(inv[t[0]]))
        for v in t[1:]:
            b = find(int(inv[v]))
            if a != b:
                parent[b] = a
    groups = {}
    for t in tris:
        groups.setdefault(find(int(inv[t[0]])), []).append(t)
    return [P[np.unique(np.array(g).reshape(-1))] for g in groups.values()]


def _planes_of(X):
    """corners (n, 3) -> (list of (normal, d) with n . x <= d inside, how) or (None, why)"""
    lo, hi = X.min(0), X.max(0)
    if (hi - lo).max() < MIN_SIZE:
        return None, 'smaller than %.1f units' % MIN_SIZE
    c = X.mean(0)
    try:
        from scipy.spatial import ConvexHull, QhullError
    except ImportError:          # the bundled runtime has scipy; a box from the corners' extent otherwise
        n = [np.eye(3)[i] * s for i in range(3) for s in (1, -1)]
        return [(v, float(v @ (hi if v.sum() > 0 else lo))) for v in n], 'box of its extent (no scipy)'
    try:
        eq = ConvexHull(X).equations          # rows (n, off): n . x + off <= 0 inside, n unit length
        how = 'hull'
    except QhullError:
        # flat: the outline of the corners in their own plane (2-D hull), made a slab HALF_THICK on each side
        _u, _s, vt = np.linalg.svd(X - c)
        e0, e1, nrm = vt[0], vt[1], vt[2]
        try:
            h2 = ConvexHull(np.c_[(X - c) @ e0, (X - c) @ e1])
        except QhullError:
            return None, 'a line, not a surface'
        eq = [np.r_[a * e0 + b * e1, off - (a * e0 + b * e1) @ c] for a, b, off in h2.equations]
        d0 = float(nrm @ c)
        eq += [np.r_[nrm, -(d0 + HALF_THICK)], np.r_[-nrm, d0 - HALF_THICK]]
        how = 'flat card -> slab %.1f thick' % (2 * HALF_THICK)
    planes = []
    for e in eq:          # qhull splits a box face into two triangles: coplanar facets merged
        L = float(np.linalg.norm(e[:3]))
        n, d = e[:3] / L, -float(e[3]) / L
        if not any(n @ m > 1 - 1e-5 and abs(d - dm) < 1e-3 for m, dm in planes):
            planes.append((n, d))
    return planes, how


def _exact(X, tris_pos, planes):
    """True when every triangle of the piece lies in one of the brush planes (the piece is its own convex hull: a closed convex shape)"""
    for T in tris_pos:
        if not any(all(abs(n @ v - d) < PLANE_EPS for v in T) for n, d in planes):
            return False
    return True


def build(final, name, say=print):
    """-> (prefab text or None, ledger)"""
    from . import glow_glass, siege, terrain_contact as TC
    from .entity_translate import side
    final = Path(final)
    bo3 = final / 'bo3'
    cw = set()
    mats = shadow_materials(final, cw)
    led = dict(schema='cw-bo3-shadow-brushes-v1', map=name, materials=sorted(mats), models=0, placements=0, pieces=0, brushes=0,
               exact=0, hull=0, slab=0, left_out=[], material=SHADOW_MATERIAL)
    if not mats:
        return None, led
    files = TC.model_files([bo3], None)
    use_world, every_world = world_pieces_with(final, cw)
    per_model = {}
    for mdl, f in files.items():
        if mdl.lower() in every_world and mdl.lower() not in use_world:
            continue          # a world piece its report says has no shadow-only material
        try:          # the material names first (one scan of the file); its faces are walked only when it uses a shadow-only material
            d, _packed = siege._load_bin(f)
            if not any(m.group(1).decode('latin1').lower() in mats for m in NAMES.finditer(d)):
                continue
        except Exception:          # noqa: BLE001 - read in full below, which says what is wrong
            pass
        try:
            tris, names, P = glow_glass.material_triangles(f)
        except Exception:          # noqa: BLE001 - a model this reader does not take: said
            continue
        T = [t for i, n in enumerate(names) if n.lower() in mats for t in tris.get(i, [])]
        if not T:
            continue
        out = []
        for X in _pieces(P, T):
            planes, how = _planes_of(X)
            if planes is None:
                led['left_out'].append('%s: a piece %s' % (mdl, how))
                continue
            key = np.round(X / SNAP).astype(np.int64)
            ks = {tuple(k) for k in key}
            tp = [P[np.array(t)] for t in T if tuple(np.round(P[t[0]] / SNAP).astype(np.int64)) in ks]
            if how == 'hull':
                how = 'exact' if _exact(X, tp, planes) else 'hull'
            out.append((planes, how))
        if out:
            per_model[mdl.lower()] = out
    led['models'] = len(per_model)
    brushes = []
    for mdl, o, R, s in TC.placements([bo3]):
        pcs = per_model.get(mdl.lower())
        if not pcs:
            continue
        led['placements'] += 1
        for planes, how in pcs:
            led['pieces'] += 1
            sides = []
            for n, d in planes:
                n2 = R @ n
                sides.append(side(tuple(float(x) for x in n2), float(s * d + n2 @ o), SHADOW_MATERIAL))
            brushes.append(['{', 'layer "000_Global/%s %s"' % (name, LAYER)] + sides + ['}'])
            led['brushes'] += 1
            led['exact' if how == 'exact' else ('slab' if how.startswith('flat') else 'hull')] += 1
    if not brushes:
        return None, led
    lines = ['iwmap 4', '"000_Global" flags  active', '"000_Global/%s %s" flags  expanded' % (name, LAYER), '// entity 0', '{',
             '"classname" "worldspawn"']
    for k, b in enumerate(brushes):
        lines += ['// brush %d' % k] + b
    lines.append('}')
    return '\r\n'.join(lines) + '\r\n', led


def apply(final, name, say=print):
    """the package gets <map>_cw_shadow_brushes.map, placed by the map prefab, and report/shadow_brushes.json -> ledger or None"""
    final = Path(final)
    text, led = build(final, name, say)
    rdir = final / 'report'
    rdir.mkdir(parents=True, exist_ok=True)
    (rdir / 'shadow_brushes.json').write_text(json.dumps(led, indent=1), encoding='utf8')
    for x in led['left_out'][:12]:
        say('   !! shadow casters (TEST): left out: %s' % x)
    if text is None:
        say('shadow casters (TEST): %s' % ('this map has no Cold War shadow-only surfaces' if not led['materials'] else
                                           'none of its %d shadow-only materials is on a placed model' % len(led['materials'])))
        return led
    masters = list((final / 'bo3' / 'map_source' / '_prefabs').rglob(name + '_cold_war.map'))
    if not masters:
        say('!! shadow casters (TEST): the map prefab is not in the package: the brushes are not written')
        return None
    master = masters[0]
    pf = master.parent / 'shadow' / ('%s_cw_shadow_brushes.map' % name)
    pf.parent.mkdir(parents=True, exist_ok=True)
    pf.write_bytes(text.encode('utf8'))
    rel = '_prefabs/' + pf.relative_to(final / 'bo3' / 'map_source' / '_prefabs').as_posix()
    from .patch import _append
    body = '\n'.join(['guid "{%s}"' % str(uuid.uuid5(uuid.NAMESPACE_URL, name + '/prefab/shadow_brushes')).upper(),
                      'layer "000_Global/%s %s"' % (name, LAYER), '"classname" "misc_prefab"', '"angles" "0 0 0"', '"model" "%s"' % rel,
                      '"origin" "0 0 0"'])
    added, _had = _append(master, [body], {'000_Global/%s %s' % (name, LAYER)}, say)
    led['prefab'] = rel
    (rdir / 'shadow_brushes.json').write_text(json.dumps(led, indent=1), encoding='utf8')
    say('shadow casters (TEST): %d BO3 shadowcaster brushes for %d placements of %d models (%d exact shapes, %d convex hulls, %d flat cards as '
        'slabs) -> %s%s' % (led['brushes'], led['placements'], led['models'], led['exact'], led['hull'], led['slab'], rel,
                            '' if added else ' (the prefab was already placed)'))
    return led
