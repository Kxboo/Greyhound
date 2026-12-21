"""The volume decals of a Cold War map -> Black Ops 3 misc_volume_decal entities, in a prefab of their own, with their decal materials.

    <cache>/source/volume_decals.json        the table the Map Kit's placements step read from the game (mapkit_core/voldecals.py)
    the decal materials                      exported from the running game through Greyhound by every export (never kept for a later one)
Written into the package:
    source_data/<map>_decals.gdt             the decal materials, converted by convert.run like every other material (their class: decal)
    texture_assets/<map>_decals/             their pictures (layout.py: cold_war/<map>/decals/)
    map_source/_prefabs/<map>/<map>_cw_volume_decals.map   one misc_volume_decal per decal, layer "000_Global/<map> volume decals"
                                             (layout.py: _prefabs/cold_war/<map>/decals/)

One record -> one entity, the way Greyhound's BO4 decal exporter writes them (tools/black_ops_4/decals/export_bo3.py placement(): the CW record
is BO4's GfxVolumeDecal layout; its maths is copied here so the plugin needs nothing outside itself):
    model vol_decal_cube, modeloverridematerial = the BO3 name of the material, origin, angles from the three axes, decalsize = half extents,
    decalLayerSortEnum = priority - 1 and decalLayerSort its name (22 layers, Debris (top) .. Asphalt (bottom)), uvBaseAndScale u0 v0 (u2-u0) (v1-v0),
    textureTiling 1 1, revealDataSize / revealData = the decal's cell of the reveal atlas, edgeFeatherX/Y/Z = 1 - the runtime feather,
    decalEditorSortEnum -1.
What has no tested Black Ops 3 key is LEFT OUT and listed (REVIEW), never guessed: a forward material, a target name, a facing threshold other
than cos 60 degrees (0.5; CWBO3_VOLDECAL_FACING=wide writes wider ones for a TEST only), mirrored / rotated UVs, a hidden decal, a reveal cell that is not 4x4 / 8x8 / 16x16.
"""
import base64
import json
import math
import os
import shutil
import uuid
from pathlib import Path

DECAL_LAYERS = ('Debris (top)', 'Damage - New', 'Paper', 'Water', 'Snow', 'Ice', 'Foliage', 'Grass', 'Mud', 'Sand', 'Gravel', 'Dirt', 'Signage - New',
                'Carpet', 'Grunge', 'Damage - Old', 'Signage - Old', 'Plaster', 'Concrete', 'Brick', 'Rock', 'Asphalt (bottom)')
PREFAB_SUFFIX = '_cw_volume_decals.map'
LEFT_OUT_SUFFIX = '_cw_volume_decals_left_out.map'          # (2026-12-12) left out for how they look: their own prefab, NOT placed
SET_SUFFIX = '_decals'


class Skip(Exception):
    pass


def fmt(value):
    if not math.isfinite(value):
        raise Skip('a number is not finite')
    return format(0.0 if abs(value) < 1e-8 else value, '.9g')


def basis(angles):
    p, y, r = map(math.radians, angles)
    cp, sp, cy, sy, cr, sr = math.cos(p), math.sin(p), math.cos(y), math.sin(y), math.cos(r), math.sin(r)
    return [[cp * cy, cp * sy, -sp], [sr * sp * cy - cr * sy, sr * sp * sy + cr * cy, sr * cp], [cr * sp * cy + sr * sy, cr * sp * sy - sr * cy, cr * cp]]


def cod_angles(axes):
    """three axes -> pitch yaw roll (BO4 exporter's cod_angles, unchanged)"""
    for i in range(3):
        for j in range(3):
            if abs(sum(axes[i][k] * axes[j][k] for k in range(3)) - (1.0 if i == j else 0.0)) > 2e-4:
                raise Skip('its axes are not a rotation')
    pitch = math.asin(max(-1.0, min(1.0, -axes[0][2])))
    if math.hypot(axes[0][0], axes[0][1]) < 1e-4:
        pitch = math.copysign(math.pi / 2, pitch)
        yaw = 0.0
        roll = math.atan2(axes[1][0] * (1 if pitch > 0 else -1), axes[1][1])
    else:
        yaw = math.atan2(axes[0][1], axes[0][0])
        roll = math.atan2(axes[1][2], axes[2][2])
    angles = list(map(math.degrees, (pitch, yaw, roll)))
    if max(abs(a - b) for ra, rb in zip(axes, basis(angles)) for a, b in zip(ra, rb)) > 2e-4:
        raise Skip('its axes cannot be written as angles')
    return [a % 360 for a in angles]


def align_uv(d, reveal=True):
    """(2026-12-11, the user at Nuketown's bus: "it literally looks like a whole other material layered on top") Black Ops 3's uvBaseAndScale
    holds an offset and a scale only, so 77 of Nuketown's 602 decals (texture turned on the decal) and 26 more (turned 180 degrees, read as
    "mirrored") were left out: among them the 672 x 648 orange dirt layer and the clay debris at the bus. The decal box is turned instead,
    about its projection axis, by the texture's own angle: the texture is then axis-aligned in the new box and every texel lands where Cold
    War puts it. A quarter / half turn is exact (the box keeps its footprint, its two sides swapped); another angle keeps the box's size, so
    its footprint turns by the angle left over (said: 'approx_turn'). The 8 x 8 reveal grid and the edge feather turn with it.
    -> (a record whose UVs are axis-aligned, or the record unchanged, note or None)"""
    u, w, h = d['u_corners'], d['v_corners'], d['half_extents']
    dui, duj, dvi, dvj = u[2] - u[0], u[1] - u[0], w[2] - w[0], w[1] - w[0]
    if abs(duj) <= 1e-4 and abs(dvi) <= 1e-4 and dui > 0 and dvj > 0:
        return d, None                                               # already axis-aligned
    if max(abs(u[3] - (u[0] + dui + duj)), abs(w[3] - (w[0] + dvi + dvj))) > 1e-3 or min(h[1], h[2]) <= 0:
        return d, None                                               # not affine: the checks below say why
    A = [[dui / (2 * h[1]), duj / (2 * h[2])], [dvi / (2 * h[1]), dvj / (2 * h[2])]]   # texture units per unit along the two box axes
    nu, nv = math.hypot(*A[0]), math.hypot(*A[1])
    if nu < 1e-9 or nv < 1e-9:
        return d, None
    if abs(A[0][0] * A[1][0] + A[0][1] * A[1][1]) / (nu * nv) > 0.05:          # (12-11) up to ~3 degrees of shear is taken as square (Nuketown: 1.4 - 1.8)
        return d, None                                               # sheared: "rotated or sheared" stays the reason
    th = math.atan2(A[0][1], A[0][0])                                # the direction u grows in, in the box's own plane
    c, s = math.cos(th), math.sin(th)
    sv_sign = 1.0 if (-s * A[1][0] + c * A[1][1]) > 0 else -1.0      # v along the new second axis (negative = a true mirror)
    q = round(th / (math.pi / 2))
    quarter = abs(th - q * math.pi / 2) < math.radians(0.5)
    plain_note = ''
    if not quarter and not reveal:
        # (2026-12-11, the user: burnt marks "getting worse, specifically the boxy one") a PLAIN decal type ignores the reveal grid, so a
        # grown box cannot be masked to Cold War's footprint: it painted the whole square. Plain decals keep Cold War's footprint exactly
        # (the nearest quarter turn) and their texture is off by the angle left over instead.
        plain_note = ' (plain decal: footprint kept, texture off by %.1f degrees)' % math.degrees(th - q * math.pi / 2)
        th = q * math.pi / 2
        quarter = True
        c, s = float(round(math.cos(th))), float(round(math.sin(th)))
        sv_sign = 1.0 if (-s * A[1][0] + c * A[1][1]) > 0 else -1.0
    if q % 2:
        g1, g2, e1, e2 = h[2], h[1], d['edge_feather'][2], d['edge_feather'][1]
    else:
        g1, g2, e1, e2 = h[1], h[2], d['edge_feather'][1], d['edge_feather'][2]
    if not quarter:
        # (2026-12-11, the user: "boxy burnt marks") another angle: the box turned with the texture and GROWN to hold Cold War's whole
        # footprint (its corners in the new frame); turn_mask zeroes the reveal outside that footprint, so nothing is painted past it
        g1 = h[1] * abs(c) + h[2] * abs(s)
        g2 = h[1] * abs(s) + h[2] * abs(c)          # the edge feather stays Cold War's (softens the grown box's rim)
    a0, a1, a2 = d['axes']
    b1 = [c * x + s * y for x, y in zip(a1, a2)]
    b2 = [-s * x + c * y for x, y in zip(a1, a2)]
    tu, tv = u[0] + (dui + duj) / 2, w[0] + (dvi + dvj) / 2          # texture at the box's centre
    su, sv = nu * 2 * g1, sv_sign * nv * 2 * g2
    uc, vc = tu - nu * g1, tv - sv_sign * nv * g2                    # texture at the new first corner
    out = dict(d, axes=[a0, b1, b2], half_extents=[h[0], g1, g2], edge_feather=[d['edge_feather'][0], e1, e2],
               u_corners=[uc, uc, uc + su, uc + su], v_corners=[vc, vc + sv, vc, vc + sv], turned=dict(degrees=round(math.degrees(th), 3), old_half=list(h),
               exact=quarter, cos=c, sin=s))
    return out, ('turned %.1f degrees%s%s' % (math.degrees(th), '' if quarter else ' (approx_turn: box grown to the footprint, reveal masked)', plain_note))


def turn_mask(mask, n, rec):
    """the n x n reveal grid of the original box, sampled for the turned box (cell centres mapped back; exact for quarter turns)"""
    t = rec.get('turned')
    if not t:
        return mask
    (h1, h2), (g1, g2), c, s = t['old_half'][1:], rec['half_extents'][1:], t['cos'], t['sin']
    out = []
    for j in range(n):
        for i in range(n):
            xp, yp = (-1 + (2 * i + 1) / n) * g1, (-1 + (2 * j + 1) / n) * g2     # cell centre in the new box
            x, y = c * xp - s * yp, s * xp + c * yp                               # the same point in the old box
            if not t.get('exact') and (abs(x) > h1 or abs(y) > h2):
                out.append(0)                                         # outside Cold War's footprint: nothing
                continue
            oi = min(n - 1, max(0, int((x / h1 + 1) / 2 * n)))
            oj = min(n - 1, max(0, int((y / h2 + 1) / 2 * n)))
            out.append(mask[oj * n + oi])
    return out


def keys(d, atlas, reveal=True):
    """one record -> (the entity's keys without the material, [REVIEW reasons]); raises Skip for what is not a decal Black Ops 3 can show.
    reveal: its Black Ops 3 type reads the reveal grid (a plain decal does not)"""
    d, _turn_note = align_uv(d, reveal)
    review = []
    if d.get('hidden'):
        review.append('the decal is hidden in Cold War (a script shows it)')
    # (2026-12-11) a decal with a second, forward material is placed with its main one (before: left out; 7 on Nuketown). Black Ops 3 has
    # one material a decal; the row keeps the forward one as 'forward_material_not_drawn'.
    if d.get('target_name'):
        review.append('it is limited to a target (name %#x): Black Ops 3 has no key for it' % d['target_name'])
    # Black Ops 3's misc_volume_decal has no facing key (t7.def.json: none) and paints surfaces within 60 degrees (cos 0.5). A decal with
    # another facing is LEFT OUT for accuracy (the user, 12-09: "we dropped them cause of accuracy"; Gas Station 119 of 267, among them the
    # orange paint along the wall tops, KGB 5). TEST ONLY, never the default: CWBO3_VOLDECAL_FACING=wide writes a wider one (cos < 0.5:
    # BO3 paints a part of what Cold War paints) and one up to 7 degrees narrower (cos <= 0.6), each with a facing_note in its row.
    fc = d['angle_threshold_cos']
    wide = os.environ.get('CWBO3_VOLDECAL_FACING', '').lower() == 'wide'
    # (2026-12-11, the user at Nuketown's bus: "I see no decals in Radiant" there) Cold War's big ground layers paint only nearly flat ground
    # (cos 0.97 = 15 degrees); BO3's fixed 60 degrees paints steeper surfaces too. Leaving them out lost the whole sand layer over the bus
    # ground (record 554, 672 x 648 units). A THIN box facing straight down or up (half depth <= 16 units, projection within 25 degrees of
    # vertical) is placed anyway: the extra BO3 paints is only steeper faces within that thin slab of the ground (rock and slab edges, tyre
    # bottoms). Said in the row as 'facing_note'; CWBO3_VOLDECAL_THIN_GROUND=off leaves them out again.
    _ax0, _half0 = d['axes'][0], d['half_extents'][0]
    _deg = math.degrees(math.acos(max(-1.0, min(1.0, fc))))
    # (2026-12-11, the user: "ensure nothing like that is dropped") BO3 paints within a fixed 60 degrees. Cold War's other thresholds:
    #  - WIDER (66, 69 degrees: graffiti, tyre tracks): placed; BO3 paints a little less on the steepest faces.
    #  - NARROWER on a THIN box (half depth <= 16, any direction: ground layers, wall graffiti): placed; the extra BO3 paints is only
    #    steeper faces inside that thin slab. A thick box with a narrow threshold stays out (it would paint whole props).
    #  CWBO3_VOLDECAL_FACING=strict leaves both out again.
    strict = os.environ.get('CWBO3_VOLDECAL_FACING', '').lower() == 'strict'
    if abs(fc - .5) <= 1e-4:
        pass
    elif strict:
        review.append('its facing threshold is cos %.4f (%.0f degrees), not 0.5: Black Ops 3 has no key for it (CWBO3_VOLDECAL_FACING=strict)' % (fc, _deg))
    elif fc < .5 and _deg <= 70:
        d = dict(d, facing_note='Cold War paints within %.0f degrees, BO3 within 60: the steepest faces are not painted' % _deg)
    elif fc < .5 and not wide:
        # (12-09, the user on Gas Station: "we dropped them cause of accuracy": the orange wall tops at 108 degrees) far wider: still out
        review.append('its facing threshold is cos %.4f (%.0f degrees), far wider than Black Ops 3\'s fixed 60: left out for accuracy '
                      '(test: CWBO3_VOLDECAL_FACING=wide; TEST ONLY, never the default)' % (fc, _deg))
    elif fc < .5:
        d = dict(d, facing_note='TEST (CWBO3_VOLDECAL_FACING=wide): Cold War paints within %.0f degrees, BO3 within 60' % _deg)
    elif _half0 <= 16:
        d = dict(d, facing_note='Cold War paints within %.0f degrees, BO3 within 60: steeper faces in this %.1f-unit-thin slab are painted too' % (_deg, 2 * _half0))
    else:
        review.append('its facing threshold is cos %.4f (%.0f degrees), narrower than Black Ops 3\'s fixed 60 on a %.0f-unit-deep box: '
                      'it would paint whole props' % (fc, _deg, 2 * _half0))
    # (2026-12-11, Nuketown's bus: the sand layer missed our ground, 4 - 10 units under Cold War's) a thin box facing the ground reaches
    # GROUND_REACH units further DOWN; its top stays Cold War's, so nothing higher is painted. CWBO3_VOLDECAL_GROUND_REACH=0: off.
    reach = float(os.environ.get('CWBO3_VOLDECAL_GROUND_REACH', '8') or 0)
    if reach > 0 and _half0 <= 16 and abs(_ax0[2]) >= math.cos(math.radians(25)):
        sgn = 1.0 if _ax0[2] > 0 else -1.0
        d = dict(d, origin=[o - reach * sgn * a for o, a in zip(d['origin'], _ax0)],
                 half_extents=[_half0 + reach] + list(d['half_extents'][1:]), ground_reach=reach)
    u, v = d['u_corners'], d['v_corners']
    if max(abs(u[0] - u[1]), abs(u[2] - u[3]), abs(v[0] - v[2]), abs(v[1] - v[3])) > 1e-4:
        review.append('its UVs are rotated or sheared: uvBaseAndScale cannot hold that')
    su, sv = u[2] - u[0], v[1] - v[0]
    if su <= 0 or sv <= 0:
        if os.environ.get('CWBO3_VOLDECAL_MIRROR', 'negative').lower() != 'negative' or su == 0 or sv == 0:          # (12-11) on by default; user checks in game
            review.append('its UVs are mirrored (scale %s %s): no tested Black Ops 3 form (test: CWBO3_VOLDECAL_MIRROR=negative)' % (fmt(su), fmt(sv)))
    pr = d['priority']
    if not 1 <= pr <= len(DECAL_LAYERS):
        review.append('its priority %d is outside the 22 decal layers' % pr)
    edge = d['edge_feather']
    if any(x < 0 or x > 1 for x in edge):
        review.append('its edge feather %r is outside 0..1' % (edge,))
    half = d['half_extents']
    if any(x < .25 or x > 65536 for x in half):
        review.append('its size %r is outside what Radiant takes (0.25 .. 65536)' % (half,))
    if atlas is None:
        review.append('the reveal atlas of the map was not captured')
        cell = None
    else:
        px, width, height = atlas
        x, y, w, h = [round(a * b) for a, b in zip(d['atlas_rect'], (width, height, width, height))]
        exact = all(abs(a * b - c) <= 1e-4 for a, b, c in zip(d['atlas_rect'], (width, height, width, height), (x, y, w, h)))
        if not exact or w != h or w not in (4, 8, 16) or x < 0 or y < 0 or x + w > width or y + h > height:
            review.append('its reveal cell (%d %d %dx%d) is not a 4x4 / 8x8 / 16x16 cell of the atlas' % (x, y, w, h))
            cell = None
        else:
            cell = (w, [px[(y + j) * width + x + i] for j in range(h) for i in range(w)])
    if review:
        return None, review
    angles = cod_angles(d['axes'])
    w, mask = cell
    mask = turn_mask(mask, w, d)
    return {'origin': ' '.join(map(fmt, d['origin'])), 'angles': ' '.join(map(fmt, angles)),
            'decalLayerSort': DECAL_LAYERS[pr - 1], 'decalLayerSortEnum': str(pr - 1), 'decalsize': ' '.join(map(fmt, half)), 'textureTiling': '1 1',
            'uvBaseAndScale': ' '.join(map(fmt, (u[0], v[0], su, sv))), 'revealDataSize': '%dx%d' % (w, w), 'revealData': ' '.join(map(str, mask)) + ' ',
            'edgeFeatherX': fmt(1 - edge[0]), 'edgeFeatherY': fmt(1 - edge[1]), 'edgeFeatherZ': fmt(1 - edge[2])}, []


def prefab_text(name, entities):
    """[(record index, keys)] -> the prefab, in the form of the other prefabs of the export (experimental.probes)"""
    layer = '000_Global/%s volume decals' % name
    lines = ['iwmap 4', '"000_Global" flags  active', '"%s" flags  expanded' % layer, '// entity 0', '{', '"classname" "worldspawn"', '}']
    for n, (i, kv) in enumerate(entities, 1):
        guid = str(uuid.uuid5(uuid.NAMESPACE_URL, '%s/volume_decal/%d' % (name, i))).upper()
        lines += ['// entity %d' % n, '{', 'guid "{%s}"' % guid, 'layer "%s"' % layer]
        lines += ['"%s" "%s"' % (k, v) for k, v in kv.items()]
        lines.append('}')
    return '\n'.join(lines) + '\n'


def _texts_by_name(root):
    """{material name: its exported .txt} under a Greyhound material export"""
    out = {}
    for f in Path(root).rglob('*.txt'):
        try:
            for ln in f.read_text(encoding='utf8', errors='ignore').splitlines()[:6]:
                if ln.startswith('Name:'):
                    out[ln[5:].strip()] = f
                    break
        except OSError:
            pass
    return out


def materials(cache, wanted, work, say):
    """wanted: {material name: its 60-bit hash (hex)} -> (folder of Greyhound's export, how, why-not or None, {name: why it is missing}).
    From the running game, every export (2026-12-17: never what an earlier export left in the map's cache).

    Asked for BY HASH, the exact asset the decal names: Greyhound lists most vd/ materials as xmaterial_<hash>, and the bare-name lookup the
    world export uses (world.listed_names) would pick the mc/ material of the same base name, another asset. The exported text's Name line is
    then set to the real name, so the Black Ops 3 material is called by it (without vd/)."""
    names = sorted(wanted)
    if os.environ.get('CWBO3_NO_GAME'):
        return None, None, 'their materials were not exported yet and the game is not on this map: load the map in Cold War and export again', {}
    from . import world
    root = Path(work) / 'greyhound_export'
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True)
    try:
        _common, gh = world._mapkit()
        listed = world.material_names(gh)          # {60-bit hash: the name Greyhound lists it under}
        ask, missing = {}, {}
        for n, h in wanted.items():
            got = listed.get(int(h, 16)) if h else None
            if got is None:
                missing[n] = 'Greyhound does not list it (the map is not loaded, or it is another map)'
            else:
                ask[got] = n
        if not ask:
            return None, None, 'Greyhound lists none of their %d materials (is Cold War running with this map loaded?)' % len(names), missing
        nf = root / 'decal_material_names.json'
        nf.write_text(json.dumps(sorted(ask)), encoding='utf8')
        stop = world.heartbeat('exporting %d decal materials and their pictures' % len(ask), root / 'materials', say)
        env_auto = os.environ.get('CWBO3_AUTO')
        os.environ['CWBO3_AUTO'] = 'off'          # only the material files here
        try:
            code, out, err = gh.run(['assets', 'export', '--type', 'material', '--names-file', nf, '--bo4-name-database', gh.NAME_DB, '--image-format', 'png',
                                     '--image-names', '--export-root', root / 'materials', '--json'], timeout=3600)          # the name table of the listing
        finally:
            stop()
            if env_auto is None:
                os.environ.pop('CWBO3_AUTO', None)
            else:
                os.environ['CWBO3_AUTO'] = env_auto
    except Exception as e:          # noqa: BLE001 - said by the caller
        return None, None, 'Greyhound could not export their materials (%s: %s)' % (type(e).__name__, e), {}
    c = gh.json_result(out).get('counts') or {}
    say('decal materials through Greyhound: %d asked, %s exported, %s failed (exit %s)' % (len(ask), c.get('exported'), c.get('failed'), code))
    mroot = root / 'materials'
    got = {}
    for listed_name, f in _texts_by_name(mroot).items():          # the Name line -> the real name
        real = ask.get(listed_name)
        if real is None:
            continue
        if real != listed_name:
            text = f.read_text(encoding='utf8', errors='ignore')
            f.write_text(text.replace('Name: ' + listed_name, 'Name: ' + real, 1) if ('Name: ' + listed_name) in text
                         else text.replace('Name:' + listed_name, 'Name: ' + real, 1), encoding='utf8')
        got[real] = f
    for listed_name, real in ask.items():
        if real not in got:
            missing[real] = 'Greyhound did not export it (asked for as %s)' % listed_name
    if not got:
        return None, None, 'Greyhound exported none of their %d materials (is Cold War running with the map loaded?)' % len(names), missing
    return mroot, 'exported from the running game through Greyhound', None, missing


def _gdt_entries(gdt):
    from . import fill
    text = Path(gdt).read_text(encoding='utf8', errors='replace').replace('\r\n', '\n')
    return {(m.group(2).lower(), m.group(1).lower()): dict(fill.KV.findall(m.group(3))) for m in fill.ENTRY.finditer(text)}


def grid_shaped(bo3, names, defs, say=print):
    """(2026-12-11, the user: the burnt wood decal "just a square") Cold War shapes EVERY volume decal with its reveal grid; Black Ops 3 reads
    the grid (revealData) only on a REVEAL decal type. A volume decal whose material came out a PLAIN decal type and whose colour picture has
    no cut-out (alpha over 97% of it) would paint its whole box; made a reveal decal (white reveal, the grid alone) it was drawn as BLOCKS
    in game, with a hard or a soft edge (the user, 12-11: "still terrible, please remove them"). Such decals are LEFT OUT, said loudly
    (Nuketown: the burnt wood debris, dirt footprints, a scorch mark). -> [material names]"""
    import re
    import numpy as np
    from PIL import Image
    pics, where = {}, {}
    for g in (Path(bo3) / 'source_data').rglob('*.gdt'):
        for (kind, n), kv in _gdt_entries(g).items():
            if kind == 'image' and kv.get('baseImage'):
                pics.setdefault(n, kv['baseImage'])
            elif kind == 'material':
                where.setdefault(n, g)
    done = []
    for n in sorted(x for x in names if x):
        g = where.get(n.lower())
        typ = (defs.get(n.lower()) or ('', ''))[1].lower()
        if g is None or 'reveal' in typ or 'decal' not in typ:
            continue
        kv = _gdt_entries(g).get(('material', n.lower())) or {}
        col = kv.get('colorMap') or ''
        f = Path(bo3) / pics.get(col.lower(), '').replace('\\\\', '/').replace('\\', '/') if col and not col.startswith('$') else None
        if f is None or not f.is_file():
            continue
        try:
            a = np.asarray(Image.open(f).convert('RGBA'))[..., 3]
        except Exception:          # noqa: BLE001 - a picture this reader does not take: left as it is
            continue
        if (a > 128).mean() <= 0.97:
            continue                                                  # its own cut-out shapes it
        done.append(n)
    if done:
        say('   !! volume decals: %d decal materials have NO shape of their own (no cut-out): Cold War shapes them with its reveal grid, which '
            'Black Ops 3 draws as blocks (tested 12-11 on Nuketown, reveal and soft edge): their decals are LEFT OUT: %s' % (len(done), ', '.join(done)))
    return done


def fetch_from_game(cache, work, say=print):
    """(2026-12-12, the user: "fix the volume decals so export does it itself!") a map cache made before volume decals were captured: the table
    is read from the running game now (the Map Kit's reader, mapkit_core/voldecals.read, as its placements step does) when Cold War has THIS
    map loaded, and saved in the cache like the placements step saves it. -> (True, what was done) or (False, why not)"""
    cache = Path(cache)
    try:
        from .world import _mapkit
        _mapkit()
        from mapkit_core import pipeline, gh
        from mapkit_core import voldecals as mk_voldecals
        from mapkit_core.common import write_json
    except Exception as e:          # noqa: BLE001 - said by the caller
        return False, 'the Map Kit\'s game reader could not be loaded (%s)' % e
    try:
        proc, h = pipeline.peek_hash()
    except (Exception, SystemExit) as e:          # noqa: BLE001 - the reader says "not running" with SystemExit
        return False, 'Cold War is not running with a map loaded (%s)' % e
    if 'cw_' + h != cache.name:
        return False, 'Cold War has another map loaded (%s), not this one (%s)' % ('cw_' + h, cache.name)
    try:
        pools = gh.list_pools(Path(work) / 'gh_pools')
        doc = mk_voldecals.read(proc, pools, say=say)
    except (Exception, SystemExit) as e:          # noqa: BLE001
        return False, 'reading them from the running game failed (%s)' % e
    (cache / 'source').mkdir(parents=True, exist_ok=True)
    write_json(cache / 'source' / 'volume_decals.json', doc, indent=None)
    return True, '%d volume decals read from the running game and saved in the map cache (the cache was made before they were captured)' % doc.get('count', 0)


def drop_stale_set(bo3, set_name, say=print):
    """(2026-12-13, mp_drive: the linker "Material xmaterial_34baac60620e28c was not found in gdtDB" x7 after `patch --steps volume_decals`)
    a package that already has this set holds its OLD GDT, sorted into source_data/cold_war/<map>/. The new one is placed at
    source_data/<set>.gdt, and fill.dedupe kept the OLD copy's definitions (the same stem, so by path: cold_war/... first) and cut them from
    the new one; layout then moved the new, cut GDT over the old: the 7 decal materials no other GDT defines were defined nowhere.
    The old copy is this same set's earlier version (the patch has a backup of it): taken out before the new one is placed. -> files removed"""
    target = (Path(bo3) / 'source_data' / (set_name + '.gdt')).resolve()
    gone = []
    for old in sorted((Path(bo3) / 'source_data').rglob('*.gdt')):
        if old.name.lower() == (set_name + '.gdt').lower() and old.resolve() != target:
            old.unlink()
            gone.append(old)
    if gone:
        say('volume decals: the earlier copy of %s.gdt (%s) is replaced by this one' % (set_name, ', '.join(str(g.relative_to(bo3)) for g in gone)))
    return gone


def build(cache, name, final, work, convert, say=print):
    """-> ([prefab path under map_source], [not-exportable-yet rows], report). Writes into <final>/bo3 and <final>/report. Never raises."""
    from . import package
    cache, final, work = Path(cache), Path(final), Path(work)
    not_yet, report = [], dict(schema='cw-bo3-volume-decals-v1', map=name)

    def fail(why):
        say('!! VOLUME DECALS NOT MADE: ' + why)
        not_yet.insert(0, dict(what='the volume decals of the Cold War map', why='NOT MADE: ' + why))
        report['error'] = why
        _write_report(final, report, package)
        return [], not_yet, report
    try:
        f = cache / 'source' / 'volume_decals.json'
        if not f.is_file():
            # (2026-12-12) prepare on demand: the export reads them itself instead of asking the user to prepare the map again
            say('volume decals: this map\'s cache has none yet (made before volume decals were captured): reading them from the running game...')
            got, why = fetch_from_game(cache, work, say)
            if got:
                say('volume decals: ' + why)
            else:
                return fail('this map\'s cache was made before volume decals were captured, and they could not be read now: %s. Load this map in '
                            'Cold War and export again (or run the patch step volume_decals): the export reads them itself' % why)
        doc = json.loads(f.read_text(encoding='utf8'))
        recs = doc.get('records') or []
        report.update(captured=doc.get('captured'), header_offset=doc.get('header_offset'), decals=len(recs))
        if not recs:
            say('volume decals: this map has none (the game\'s table is empty)')
            report['note'] = 'the map has no volume decals'
            _write_report(final, report, package)
            return [], [], report
        a = doc.get('atlas') or {}
        atlas = (base64.b64decode(a['pixels_b64']), int(a['width']), int(a['height'])) if a.get('pixels_b64') else None
        if atlas is None:
            say('!! volume decals: the reveal atlas was not captured (%s)' % (a.get('note') or 'no pixels in the cache'))
        wanted = {d['material']: d.get('material_hash') for d in recs if d.get('material')}
        names = sorted(wanted)
        unnamed = [n for n in names if n.startswith('xmaterial_')]
        if unnamed:
            say('   !! %d decal materials have no known name (Greyhound lists them by hash): their Black Ops 3 materials are called %s'
                % (len(unnamed), ', '.join(unnamed)))
            not_yet.append(dict(what='the names of %d decal materials' % len(unnamed),
                                why='not known (no name list has them): exported and used under their hash names ' + ', '.join(unnamed)))
        work.mkdir(parents=True, exist_ok=True)
        mroot, how, why, gh_missing = materials(cache, wanted, work, say)
        for n, w in sorted(gh_missing.items()):
            say('   !! decal material %s: %s' % (n, w))
        if mroot is None:
            return fail(why)
        say('volume decals: %d decals, %d materials (%s)' % (len(recs), len(names), how))
        set_name = name + SET_SUFFIX
        set_dir = work / set_name
        if set_dir.exists():
            shutil.rmtree(set_dir)
        res = convert.run([str(mroot)], set_dir, set_name, say=say, image_roots=[str(mroot)])
        conv = {r['name']: r for r in res.get('report') or []}
        # the set into the package: its GDT and pictures (layout.py sorts texture_assets/<map>_decals into cold_war/<map>/decals)
        bo3 = final / 'bo3'
        drop_stale_set(bo3, set_name, say)
        placed = 0
        for sub in ('source_data', 'texture_assets'):
            for src in sorted((set_dir / sub).rglob('*')) if (set_dir / sub).is_dir() else []:
                if src.is_file():
                    package._place(src, bo3 / src.relative_to(set_dir), True)
                    placed += 1
        gdt = bo3 / 'source_data' / (set_name + '.gdt')
        if gdt.is_file():
            package.place_techsets(bo3, [gdt.read_text(encoding='utf8', errors='replace')])
            # one name, one definition: a material or picture another part already defines stays there (fill.dedupe keeps the first)
            from . import fill
            others = sorted(g.stem for g in (bo3 / 'source_data').rglob('*.gdt') if g.stem.lower() != set_name.lower())
            _cut, _files, rows = fill.dedupe(bo3, first=others)
            shared = {r[1].lower(): r[2] for r in rows if r[0] == 'material' and r[3].lower() == gdt.name.lower()}
        else:
            shared = {}
        defs = {}
        for g in (bo3 / 'source_data').rglob('*.gdt'):
            for (kind, n), kv in _gdt_entries(g).items():
                if kind == 'material':
                    defs.setdefault(n, (g.name, kv.get('materialType') or ''))
        squared = grid_shaped(bo3, {(conv.get(d.get('material') or '') or {}).get('bo3') or convert.bo3_material_name(d.get('material') or '')
                                    for d in recs}, defs, say)
        # (2026-12-12, the user: "why are these fucking included when i told you not to") the 12-11 rule above checks PLAIN decal types only.
        # A reveal-type decal whose Cold War reveal settings were NOT read (revealScale 0: Satellite's sand footprint / drag / divot decals,
        # unnamed materials) has no known shape: it drew as a box. Those are LEFT OUT too, whatever their type, and said.
        unread = sorted({(conv.get(d.get('material') or '') or {}).get('bo3') or convert.bo3_material_name(d.get('material') or '')
                         for d in recs if any('revealScale 0' in str(nt) for nt in ((conv.get(d.get('material') or '') or {}).get('notes') or []))} - {None, ''})
        if unread:
            n_un = sum(1 for d in recs if ((conv.get(d.get('material') or '') or {}).get('bo3') or '') in unread)
            say('   !! volume decals: %d decal materials (%d decals) have NO known shape (Cold War\'s reveal settings were not read): they draw as '
                'boxes in Black Ops 3, so they are LEFT OUT: %s' % (len(unread), n_un, ', '.join(unread)))
            squared = list(squared) + [x for x in unread if x not in squared]
        report['left_out_grid_shaped'] = squared
        _grid = {x.lower() for x in squared}
        _unread = {x.lower() for x in unread}
        ents, rows, left, aside = [], [], [], []
        for d in recs:
            i, m = d['index'], d.get('material')
            row = dict(index=i, material=m, origin=[round(x, 3) for x in d['origin']], priority=d['priority'], side=d.get('side'))
            _c0 = conv.get(m or '') or {}
            _bo3n = (_c0.get('bo3') or convert.bo3_material_name(m or '')).lower()
            _rev = 'reveal' in (defs.get(_bo3n) or ('', ''))[1].lower() or not defs.get(_bo3n)
            _t = align_uv(d, _rev)[1]
            if _t:
                row['turned'] = _t          # (2026-12-11) the box turned to fit its texture (approx_turn: not a quarter turn)
            if d.get('forward_material'):
                row['forward_material_not_drawn'] = d['forward_material']
            held = None          # (2026-12-12, the user: "have the problem decals in their own prefab so i can still place them by hand")
            try:
                kv, review = keys(d, atlas, _rev)
                if kv is not None and _bo3n in _unread:
                    held, kv, review = kv, None, ['its material\'s reveal settings were not read (no known shape): it would draw as a box']
                elif kv is not None and _bo3n in _grid:
                    held, kv, review = kv, None, ['its material has no shape of its own: Cold War shapes it with the reveal grid, Black Ops 3 draws that as blocks']
            except Skip as e:
                kv, review = None, [str(e)]
                if 'facing threshold' in str(e):          # its keys with the wider facing written out, for the left-out prefab only
                    _keep = os.environ.get('CWBO3_VOLDECAL_FACING')
                    os.environ['CWBO3_VOLDECAL_FACING'] = 'wide'
                    try:
                        held = keys(d, atlas, _rev)[0]
                    except Skip:
                        held = None
                    finally:
                        if _keep is None:
                            os.environ.pop('CWBO3_VOLDECAL_FACING', None)
                        else:
                            os.environ['CWBO3_VOLDECAL_FACING'] = _keep
            c = conv.get(m or '')
            bo3_name = (c or {}).get('bo3')
            if not m:
                review = review + ['its material is not known']
            elif c is None:
                review = review + ['its material %s was not exported (%s)' % (m, gh_missing.get(m) or 'Greyhound wrote no description for it')]
            elif not bo3_name:
                review = review + ['its material %s has no Black Ops 3 type yet (%s)' % (m, c.get('status'))]
            else:
                where, mtype = defs.get(bo3_name.lower(), (None, ''))
                if where is None:
                    review = review + ['its material %s is not defined in the package' % bo3_name]
                elif 'decal' not in mtype.lower():
                    review = review + ['its material %s is a %s, not a decal type%s' % (bo3_name, mtype or 'material of no type',
                                                                                       (' (defined by %s)' % where) if bo3_name.lower() in shared else '')]
            if review:
                row.update(written=False, review=review)
                left.append(row)
                _w, _t = defs.get((bo3_name or '').lower(), (None, ''))
                if held is not None and bo3_name and _w is not None and 'decal' in _t.lower() and len(review) == 1:
                    aside.append((i, dict({'classname': 'misc_volume_decal', 'model': 'vol_decal_cube', 'modeloverridematerial': bo3_name,
                                           'decalEditorSortEnum': '-1'}, **held)))
                    row['in_left_out_prefab'] = True
            else:
                ents.append((i, dict({'classname': 'misc_volume_decal', 'model': 'vol_decal_cube', 'modeloverridematerial': bo3_name, 'decalEditorSortEnum': '-1'}, **kv)))
                row.update(written=True, bo3_material=bo3_name, bo3_type=defs[bo3_name.lower()][1],
                           flags=list((c or {}).get('flags') or [])[:6], missing_images=(c or {}).get('missing_images') or [])
                if bo3_name.lower() in shared:
                    row['note'] = 'its material is defined once, by %s' % shared[bo3_name.lower()]
                fc = d['angle_threshold_cos']
                if abs(fc - .5) > 1e-4:
                    row['facing_note'] = 'Cold War paints surfaces up to %.0f degrees off its axis, Black Ops 3 up to 60 (no key): part of it painted' % (
                        math.degrees(math.acos(max(-1.0, min(1.0, fc)))))
            rows.append(row)
        report.update(materials=len(names), materials_converted=sum(1 for n in names if (conv.get(n) or {}).get('bo3')), written=len(ents),
                      left_out=len(left), rows=rows, materials_source=how,
                      side_note='each decal has a second value (0/1) next to it in the game, meaning not known yet: kept in the rows as "side", not written')
        prefabs = []
        if ents:
            pf = bo3 / 'map_source' / '_prefabs' / name / (name + PREFAB_SUFFIX)
            pf.parent.mkdir(parents=True, exist_ok=True)
            pf.write_text(prefab_text(name, ents), encoding='utf8', newline='\n')
            prefabs.append('_prefabs/%s/%s' % (name, pf.name))
            report['prefab'] = pf.name
        say('volume decals: %d of %d written as misc_volume_decal  ->  %s' % (len(ents), len(recs), (name + PREFAB_SUFFIX) if ents else 'NO PREFAB'))
        if aside:          # in the package, NOT placed: dropped into the map in Radiant when wanted
            pf2 = bo3 / 'map_source' / '_prefabs' / name / (name + LEFT_OUT_SUFFIX)
            pf2.parent.mkdir(parents=True, exist_ok=True)
            pf2.write_text(prefab_text(name, aside).replace('%s volume decals' % name, '%s volume decals LEFT OUT' % name), encoding='utf8', newline='\n')
            report['left_out_prefab'] = pf2.name
            say('   the %d decals left out for how they look are in their own prefab, NOT placed: _prefabs/%s/%s (add it in Radiant to place them)'
                % (len(aside), name, pf2.name))
        wide = sum(1 for r in rows if r.get('facing_note'))
        if wide:
            say('   %d of them face wider in Cold War than Black Ops 3 can (BO3 paints within 60 degrees, no key): those paint part of what '
                'Cold War paints (facing_note in volume_decals_report.json)' % wide)
        groups = {}          # the reasons, one row each, with the decals they hold
        for r in left:
            for x in r['review']:
                groups.setdefault(x, []).append(r)
        for text, rs in sorted(groups.items(), key=lambda kv: -len(kv[1])):
            what = '%d volume decal%s (record %s)' % (len(rs), '' if len(rs) == 1 else 's', ', '.join(str(r['index']) for r in rs)[:200])
            not_yet.append(dict(what=what, why='LEFT OUT (REVIEW): ' + text))
            say('   NOT EXPORTABLE YET: %s: %s' % (what, text))
        for n in names:
            c = conv.get(n)
            if c and c.get('missing_images'):
                not_yet.append(dict(what='pictures of decal material ' + n, why='not exported: ' + ', '.join(c['missing_images'])))
                say('   !! pictures of decal material %s not exported: %s' % (n, ', '.join(c['missing_images'])))
        if res.get('image_failures'):
            say('   !! %d decal pictures could not be converted: %s' % (len(res['image_failures']), ', '.join(list(res['image_failures'])[:8])))
            not_yet.append(dict(what='%d decal pictures' % len(res['image_failures']), why='could not be converted: their materials use the default picture'))
        _write_report(final, report, package)
        return prefabs, not_yet, report
    except Exception as e:          # noqa: BLE001 - the decals never take the map down with them; said
        import traceback
        where = traceback.extract_tb(e.__traceback__)[-1]
        return fail('%s: %s (%s line %d)' % (type(e).__name__, e, Path(where.filename).name, where.lineno))


def _write_report(final, report, package):
    try:
        d = Path(final) / 'report'
        d.mkdir(parents=True, exist_ok=True)
        (d / 'volume_decals_report.json').write_text(package.scrub(json.dumps(report, indent=1)), encoding='utf8')
    except OSError:
        pass
