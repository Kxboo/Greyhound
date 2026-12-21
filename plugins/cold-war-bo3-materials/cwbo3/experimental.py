"""EXPERIMENTAL, off by default: the lights, placed effects and reflection probes of a Cold War map as prefabs of the exported map.

Everything comes from the Map Kit cache of the map (<cache>/source), which the placements step saved from the game:
    lights_capture.json      raw light records + the light groups scripts switch     -> lights.py   (<name>_cw_lights.map)
    fx_placements.json       placed effects + the effect groups scripts switch       -> fxplace.py  (<name>_cw_fx.map)
    reflection_probes.json   reflection probe records                                -> here        (<name>_cw_probes.map)
Each prefab is its own layer set in Radiant, so it can be hidden or deleted as one. Nothing here needs the game.

What every entity keeps of Cold War: its lighting states / effect states (the four bits, as lightingstate1..4 / fxstate1..4, which Black Ops 3
switches by itself), the script groups that switch it with Cold War's own delays and fades (the BO3 exploder keys), and what cannot be carried
over yet is said per entity in the report and in the read-me.
"""
import json
import math
import os
import struct
import uuid
from argparse import Namespace
from pathlib import Path
from . import trace

KINDS = ('lights', 'fx', 'probes', 'sky', 'grade', 'siege', 'entities')          # 'grade' (Cold War's LUT, fog, vbloom/vcolor) and 'siege' (animated props,
# siege.py, 2026-12-02) are NOT in 'all': asked for by name only, until the user has reviewed them in game
BY_NAME_ONLY = ('grade', 'siege', 'entities')          # 'entities' (2026-12-06): the entity translator + Cold War's sounds, being tested
PROBE = 376
SUBVOLUME = 604                      # one influence volume of a probe (box, blend, faces); BO3/BO4 keep the same 0x25c layout
MAX_FACES = 24                       # faces of one multi-face volume (BO3 Multiface_Probes.pdf: "up to 24 faces"; Cold War keeps 24 face blends)
PROBES_PER_SUN_VOLUME = 249          # Radiant refuses more than 250 probes in one sun volume; the map's own global probe is one of them
# (2026-12-08, KGB) the TOP face of every probe box (not of subtract pieces) is raised by this much. Cold War's artists put box faces exactly on
# floors and ceilings (KGB: 22 of 92 boxes have their top face on the ceiling, 52 their bottom face on the floor), and the box of the room above
# starts on that same ceiling. In Black Ops 3 that ceiling went to the room above (the "leaking ceiling" of probes 26, 29, 30, 31, 32, 33; the good
# rooms, probes 8 and 27, have their box tops 2-10 units above the ceiling). The user moved probe 26 up 0.5 by hand (its top 0.5 above the ceiling,
# the box above untouched): fixed in game. Only the top moves, as in that fix: pushing every face out would also lower the box above onto the same
# ceiling and make the two claim it again. Floors on the bottom face look right and stay. Snapping faces ONTO surfaces (probe_snap.py, test v1)
# made it worse.
# RESULT (3:17 pm build, KGB v6): NO DIFFERENCE in game, so this is OFF by default (CWBO3_PROBE_BOX_MARGIN=0.5 turns it on). Treyarch's own snap
# tool puts faces on surfaces too. The real cause (4 pm): the bad rooms have OPEN SKY right above hollow, open-topped ceiling beams / cornices
# inside the probe box (single-storey rooms, a 2-unit roof skin or none); the bounce-light grid points inside those hollows see the sky. Test v7 =
# invisible caulk slabs capping them (research\probe_snap_20261208\make_v7_lids.py). Not in the exporter until the user has seen it in game.
PROBE_BOX_MARGIN = float(os.environ.get('CWBO3_PROBE_BOX_MARGIN', '0') or 0)
PROBE_KEYS = {'adaptive_quality_boost': 'Off', 'blend_maxs': '3 3 3', 'blend_mins': '3 3 3', 'box': '1', 'client_server': 'ClientSide', 'debugColor': '1 1 1',
              'grid_density': '0', 'high_detail': '1', 'in_play_space': '1', 'inpaint_occluded_rays': '1', 'name': 'probe', 'placement_offset': '72'}


def wanted(text):
    """'lights,fx' / 'all' -> the kinds asked for, in order"""
    asked = {x.strip().lower() for x in str(text or '').replace(';', ',').split(',') if x.strip()}
    if 'all' in asked:
        return [k for k in KINDS if k not in BY_NAME_ONLY] + [k for k in BY_NAME_ONLY if k in asked]
    asked = {'fx' if x in ('effects', 'fx-placements') else x for x in asked}
    return [k for k in KINDS if k in asked]


def g(v):
    return '%g' % (round(float(v), 4) + 0.0)


def _axes(p, y, r):
    """the game's AnglesToAxis (degrees) -> forward, left, up"""
    p, y, r = (math.radians(x) for x in (p, y, r))
    cp, sp, cy, sy, cr, sr = math.cos(p), math.sin(p), math.cos(y), math.sin(y), math.cos(r), math.sin(r)
    right = (-sr * sp * cy + cr * sy, -sr * sp * sy - cr * cy, -sr * cp)
    return (cp * cy, cp * sy, -sp), tuple(-x for x in right), (cr * sp * cy + sr * sy, cr * sp * sy - sr * cy, cr * cp)


def _angles(f, l, u):
    """forward / left / up -> (pitch, yaw, roll) that rebuild them, or None when the three are not a rotation"""
    yaw = math.degrees(math.atan2(f[1], f[0]))
    pitch = math.degrees(math.atan2(-f[2], math.hypot(f[0], f[1])))
    _, l0, u0 = _axes(pitch, yaw, 0.0)
    roll = math.degrees(math.atan2(-sum(a * b for a, b in zip(l, u0)), sum(a * b for a, b in zip(l, l0))))
    for r in (roll, -roll):
        back = _axes(pitch, yaw, r)
        if max(abs(a - b) for x, y in zip(back, (f, l, u)) for a, b in zip(x, y)) < 2e-3:
            return pitch, yaw % 360, r
    return None


def _f3(r, o):
    return struct.unpack_from('<3f', r, o)


def _dot(a, b):
    return sum(x * y for x, y in zip(a, b))


def _to_world(v, axes):
    """local vector -> world (axis rows are the local basis in world coordinates)"""
    return tuple(sum(v[i] * axes[i][k] for i in range(3)) for k in range(3))


def _orthonormal(axes):
    return all(math.isfinite(x) for a in axes for x in a) and all(abs(_dot(axes[j], axes[k]) - (j == k)) < 2e-3 for j in range(3) for k in range(3))


def subvolume(raw):
    """one 604-byte Cold War influence volume -> dict, or None when the bytes are not one. Layout (= BO3/BO4 0x25c; measured on zm_silver's
    live capture 2026-11-28, 306 volumes): +0x00 origin, +0x0C axes (forward, left, up), +0x30 / +0x3C inner extents on the - / + side,
    +0x48 / +0x54 blend on the - / + side, +0x60 face count (0 = box), +0x64 faces of 16 bytes (local inward normal n, D: the face is n.p = D,
    inside n.p >= D), +0x1E4 one blend per face (24 floats), +0x244 stored centre of the outer box (checks the read), +0x258 1 = subtract."""
    if len(raw) < SUBVOLUME:
        return None
    origin, axes, minus, plus, bmin, bmax, centre = _f3(raw, 0), (_f3(raw, 0xC), _f3(raw, 0x18), _f3(raw, 0x24)), _f3(raw, 0x30), _f3(raw, 0x3C), _f3(raw, 0x48), _f3(raw, 0x54), _f3(raw, 0x244)
    nf, role = struct.unpack_from('<I', raw, 0x60)[0], raw[0x258]
    vals = origin + minus + plus + bmin + bmax + centre
    if nf > MAX_FACES or role > 1 or not all(math.isfinite(x) and abs(x) < 1e7 for x in vals) or not _orthonormal(axes):
        return None
    if min(bmin + bmax) < 0 or min(a + b for a, b in zip(minus, plus)) < 0:
        return None
    mid = [((plus[k] + bmax[k]) - (minus[k] + bmin[k])) / 2 for k in range(3)]
    err = max(abs(a - b) for a, b in zip([o + w for o, w in zip(origin, _to_world(mid, axes))], centre))
    if err > 0.05:
        return None
    faces = [struct.unpack_from('<4f', raw, 0x64 + 16 * i) for i in range(nf)]
    blends = list(struct.unpack_from('<%df' % nf, raw, 0x1E4)) if nf else []
    if not all(math.isfinite(x) for f in faces for x in f) or not all(math.isfinite(x) and x >= 0 for x in blends):
        return None
    return dict(origin=origin, axes=axes, minus=minus, plus=plus, blend_min=bmin, blend_max=bmax, faces=faces, face_blends=blends, subtract=role == 1)


def _face_box(faces):
    """the box around the convex shape of the faces (inside n.p >= D), or None when the faces do not close a shape (a check: tools/test_probes.py)"""
    pts = []
    for i in range(len(faces)):
        for j in range(i + 1, len(faces)):
            for k in range(j + 1, len(faces)):
                a, b, c = (faces[x][:3] for x in (i, j, k))
                det = _dot(a, (b[1] * c[2] - b[2] * c[1], b[2] * c[0] - b[0] * c[2], b[0] * c[1] - b[1] * c[0]))
                if abs(det) < 1e-6:
                    continue
                d = (faces[i][3], faces[j][3], faces[k][3])
                bc, ca, ab = [(u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0]) for u, v in ((b, c), (c, a), (a, b))]
                p = tuple((d[0] * bc[x] + d[1] * ca[x] + d[2] * ab[x]) / det for x in range(3))
                if all(_dot(f[:3], p) >= f[3] - 1e-2 for f in faces):
                    pts.append(p)
    if not pts or max(abs(x) for p in pts for x in p) > 1e6:
        return None
    lo, hi = [min(p[x] for p in pts) for x in range(3)], [max(p[x] for p in pts) for x in range(3)]
    return [-x for x in lo], hi          # as BO3's size_min (on the - side) / size_max


def _volume_keys(v, shift=(0.0, 0.0, 0.0)):
    """an influence volume -> its BO3 shape keys; shift = where the volume's origin lies in the entity's own frame (0 when the entity sits on it)"""
    kv = dict(blend_mins=' '.join(map(g, v['blend_min'])), blend_maxs=' '.join(map(g, v['blend_max'])), box='0' if v['faces'] else '1')
    # the inner box as Cold War keeps it, also for a face shape: BO3 keeps size_min / size_max beside the faces too (zm_giant: not the faces' own
    # box), and lays its light grid in it; Cold War's box always holds the shape of the faces (all 1,404 sides of zm_silver + mp_sm_game_show)
    M = 0.0 if v['subtract'] else PROBE_BOX_MARGIN          # the top face up by M (see PROBE_BOX_MARGIN); a subtract piece is left as it is
    kv.update(size_min=' '.join(g(a - s) for a, s in zip(v['minus'], shift)),
              size_max=' '.join(g(b + s + (M if k == 2 else 0.0)) for k, (b, s) in enumerate(zip(v['plus'], shift))))
    for i, (f, bl) in enumerate(zip(v['faces'], v['face_blends'])):          # BO3 facePlane = the same local plane n.p = D, normal inward
        ln = math.sqrt(_dot(f[:3], f[:3])) or 1.0
        top = f[2] / ln < -0.7          # a top face: its inward normal points down
        kv['facePlane%d' % i] = ' '.join(map(g, f[:3] + (f[3] + _dot(f[:3], shift) - (M * ln if top else 0.0),)))
        kv['faceBlend%d' % i] = g(bl)
    if v['subtract']:
        kv['subtract'] = '1'
    return kv


def _bounds(cache):
    """source/reflection_probe_bounds.json (Greyhound's 604-byte influence volumes, saved with the placements since 2026-11-28, or recovered from
    the game files by the toolkit's cw_probe_bounds.py) -> ({(sun volume, set): {index: raw}}, where they came from) or (None, why)"""
    f = Path(cache) / 'source' / 'reflection_probe_bounds.json'
    if not f.is_file():
        return None, 'this map\'s cache has no reflection_probe_bounds.json (caches read before 2026-11-28 kept only the probe records)'
    out, src = {}, set()
    for b in json.loads(f.read_text(encoding='utf8')):
        try:
            raw = bytes.fromhex(b.get('RawRecordHex') or '')
        except ValueError:
            continue
        out.setdefault((int(b.get('SunVolumeIndex', 0)), int(b.get('ProbeDescriptorSlot', 0))), {})[int(b.get('BoundIndex', 0))] = raw
        src.add(b.get('Source') or 'the live game')
    return out, ', '.join(sorted(src))


SKIP_SAID = (('no record', 'the record was not kept in the cache'), ('empty placeholder', 'an empty placeholder record of an unused probe set (no position, no box): not a probe'),
             ('no size', 'the box has no size'), ('global probe', 'the global (sky) probe of a probe set: Black Ops 3 makes its own from the sun volume'),
             ('same probe in another set', 'the same probe again in another Cold War lighting-state set: written once'))


def probes(cache, name, out, say=print):
    """reflection_probes.json (+ reflection_probe_bounds.json) -> <name>_cw_probes.map.
    Probe record (376 bytes; zm_silver live capture and offline zones, byte-checked 2026-11-28): +0x5C capture origin, +0x68 axes (forward, left,
    up), +0x8C / +0x98 the OUTER box (all influence volumes, blend included) on the - / + side, +0x58 / +0x5A first / count of its influence
    volumes, +0xB4 resolution, +0xD0 ao range / strength / double-sided strength / power, +0xE4 reflection plane count (<= 6), +0xE8 planes of
    16 bytes (local inward normal n, d: n.p + d = 0), +0x148 GUID. The influence volumes (subvolume()) carry the real box, the blend, the
    extra boxes (BO3 multi-box children), the multi-face shapes and the subtract pieces.
    -> (prefab path or None, report)"""
    f = Path(cache) / 'source' / 'reflection_probes.json'
    rows = json.loads(f.read_text(encoding='utf8')) if f.is_file() else []
    bounds, bounds_from = _bounds(cache)
    recs, skipped, seen = {}, [], {}
    for i, p in enumerate(rows):
        try:
            r = bytes.fromhex(p.get('RawRecordHex') or '')
        except ValueError:
            r = b''
        vol, slot, guid = int(p.get('SunVolumeIndex') or 0), int(p.get('ProbeDescriptorSlot') or 0), int(p.get('Guid') or 0)
        if len(r) < PROBE:
            skipped.append(dict(probe=i, kind='no record', why='its record was not kept in the cache'))
            continue
        a, b = _f3(r, 0x8C), _f3(r, 0x98)
        vals = _f3(r, 0x5C) + a + b
        if guid == 0 and not any(r[0x10:0x148]):
            skipped.append(dict(probe=i, kind='empty placeholder', set=slot, sun_volume=vol, why='an empty placeholder record of probe set %d of sun volume %d (no position, no box): not a probe' % (slot, vol)))
            continue
        if not all(math.isfinite(x) for x in vals) or min(x + y for x, y in zip(a, b)) <= 0:
            skipped.append(dict(probe=i, kind='no size', why='its box has no size'))
            continue
        # the sun volume's global (sky) probe: no GUID and no influence volume (zm_silver, mp_sm_game_show: record 0 of every set); Black Ops 3 makes
        # its own from its sun volume
        if (guid == 0 and struct.unpack_from('<H', r, 0x5A)[0] == 0) or max(x + y for x, y in zip(a, b)) > 20000:
            skipped.append(dict(probe=i, kind='global probe', set=slot, sun_volume=vol, why='the global (sky) probe of probe set %d of sun volume %d: Black Ops 3 makes its own from the sun volume' % (slot, vol)))
            continue
        if guid and (vol, guid) in seen:          # the same probe again in another lighting-state set (zm_silver: 3 sets of the same 283)
            skipped.append(dict(probe=i, kind='same probe in another set', set=slot, sun_volume=vol, written_as=seen[(vol, guid)],
                                why='the same probe (GUID %08x) again in probe set %d of sun volume %d (another Cold War lighting state): one is written' % (guid, slot, vol)))
            continue
        seen[(vol, guid)] = i
        recs[i] = (r, vol, slot)

    def volumes(i):
        """the record's influence volumes, or (None, why)"""
        r, vol, slot = recs[i]
        first, count = struct.unpack_from('<2H', r, 0x58)
        if bounds is None:
            return None, bounds_from
        have = bounds.get((vol, slot)) or {}
        vs = [subvolume(have[k]) if k in have else None for k in range(first, first + count)]
        if not count or any(v is None for v in vs):
            return None, 'its %d influence volume(s) (%d..%d of set %d) are %s' % (count, first, first + count - 1, slot, 'missing' if count else 'none')
        return vs, ''

    # the probes as BO3 entities: [(record index, [parent keys, child keys...], flags)]
    made = []
    counts = dict(children=0, multiface=0, subtract=0, planes=0, outer_only=0, resolution=0)
    for i, (r, vol, slot) in recs.items():
        org, fwd, left, up = _f3(r, 0x5C), _f3(r, 0x68), _f3(r, 0x74), _f3(r, 0x80)
        axes = (fwd, left, up)
        res = struct.unpack_from('<f', r, 0xB4)[0]
        ao = struct.unpack_from('<4f', r, 0xD0)
        common, flags = dict(PROBE_KEYS), []
        # BO3's resolution list (bin	7.def.json): 0.125x 0.25x 0.5x 1x .. 16x (whole numbers). 2026-11-29: only 0.5 / 1 / 2 / 4 were accepted,
        # so mp_sm_game_show's 3.0 got the default
        if res in (0.125, 0.25, 0.5) or (res == int(res) and 1 <= res <= 16):
            common['resolution'] = '%gx' % res
        else:
            flags.append('resolution %r is not one Black Ops 3 has: left at its default' % res)
            counts['resolution'] += 1
        # (2026-12-08, KGB) +0xB8 = the GI grid's count along the longest side, +0xBC / +0xC0 / +0xC4 = the counts along x / y / z (outer box /
        # count = ~8 units a cell at resolution 4, ~10 at 3) = BO3's grid_density ("maximum resolution along the longest sides", hidden in
        # t7.def.json); written 0 before, so BO3 chose its own grid
        grid = struct.unpack_from('<4I', r, 0xB8)
        cell = None
        if 4 <= grid[0] <= 128 and all(1 <= n <= 512 for n in grid[1:]):
            common['grid_density'] = str(min(range(4, 129, 4), key=lambda e: abs(e - grid[0])))
            outer = [x + y for x, y in zip(_f3(r, 0x8C), _f3(r, 0x98))]
            cell = sum(o / n for o, n in zip(outer, grid[1:])) / 3
            counts['grid_density'] = counts.get('grid_density', 0) + 1
        if all(math.isfinite(x) and 0 <= x <= 1024 for x in ao):
            # Cold War's AO range is in UNITS (16 / 32 / 64; 64 / its 8-unit cells = 8 = BO3's default); BO3's ao_range is in VOXELS (t7.def.json)
            ao_range = min(128.0, max(1.0, round(ao[0] / cell * 2) / 2)) if cell else ao[0]
            common.update(ao_range=g(ao_range), ao_strength=g(ao[1]), ao_strength_double_sided=g(ao[2]), ao_power=g(ao[3]))
            if not cell:
                flags.append('its GI grid is not readable: ao_range written as Cold War\'s units, not voxels')
        else:          # (2026-12-08) this else sat under the override test below, so every probe without override was said to have unreadable AO
            flags.append('its ambient-occlusion values are not readable: left at the defaults')
        # (2026-12-08) +0xCC: a per-probe exposure in 0.5 steps (KGB: -2 on 4 probes, 0.5 .. 1.5 on 7) = BO3 evcomp ("EV compensation to final
        # probe exposure") or brightnessAdjust ("scale the brightness of the bounce during bake"), both -10 .. 10 in 0.5 steps: NOT proven which.
        # evcomp by default; CWBO3_PROBE_EXPOSURE=brightnessAdjust writes it there instead
        ev = struct.unpack_from('<f', r, 0xCC)[0]
        if math.isfinite(ev) and ev and abs(ev) <= 10:
            key = 'brightnessAdjust' if os.environ.get('CWBO3_PROBE_EXPOSURE', '').lower() == 'brightnessadjust' else 'evcomp'
            common[key] = g(ev)
            counts[key] = counts.get(key, 0) + 1
        # (2026-12-08) +0xE0 = 0..3: BO3 adaptive_quality_boost Off / Low / Medium / High (KGB 14 probes at 3; Gas Station 1s and 2s)
        aq = struct.unpack_from('<I', r, 0xE0)[0]
        if 0 < aq <= 3:
            common['adaptive_quality_boost'] = ('Off', 'Low', 'Medium', 'High')[aq]
            counts['adaptive_quality'] = counts.get('adaptive_quality', 0) + 1
        # +0x150 u32 = 1: LIKELY BO3's `override` ("override other overlapping probes that are not marked override"). 2026-11-29, 7 Cold War maps:
        # set on 0-81 probes per map, mostly the smaller probe inside an unflagged bigger one (game_show 10/10, 3632844f 12/12, 4620998d 12/12,
        # 6b4834a5 8/9); without it BO3 AVERAGES the small probe with its container. Not proven against the shader: labelled likely.
        if struct.unpack_from('<I', r, 0x150)[0] == 1:
            common['override'] = '1'
            counts['override'] = counts.get('override', 0) + 1

        def angles_of(ax):
            if max(abs(ax[0][0] - 1), abs(ax[1][1] - 1), abs(ax[2][2] - 1)) <= 1e-4:
                return None, ''
            ang = _angles(*ax)
            return (None, 'its rotation is not a plain rotation: written unrotated') if ang is None else (' '.join(map(g, ang)), '')

        parent = dict(common, origin=' '.join(map(g, org)), cw_probe_index=str(i))
        ang, why = angles_of(axes)
        if ang:
            parent['angles'] = ang
        if why:
            flags.append(why)
        np_ = struct.unpack_from('<I', r, 0xE4)[0]
        if 0 < np_ <= 6:          # the reflection planes (BO3 targetPlane0..5: WORLD planes n.p = d, normal toward the probe)
            for k in range(np_):
                n = struct.unpack_from('<4f', r, 0xE8 + 16 * k)
                nw = _to_world(n[:3], axes)
                parent['targetPlane%d' % k] = ' '.join(map(g, nw + (_dot(nw, org) - n[3],)))
            counts['planes'] += 1
        elif np_:
            flags.append('%d reflection planes: Black Ops 3 takes 6 at most: none written' % np_)
        vs, why = volumes(i)
        children = []
        if vs is None:          # Cold War's outer box: the blend is inside it; BO3 adds its blend outside, so the BO3 default blend is taken off
            a, b = _f3(r, 0x8C), _f3(r, 0x98)
            d = float(PROBE_KEYS['blend_mins'].split()[0])
            M = PROBE_BOX_MARGIN          # the top face up by M
            parent.update(size_min=' '.join(g(x - d if x + y > 4 * d else x) for x, y in zip(a, b)),
                          size_max=' '.join(g((y - d if x + y > 4 * d else y) + (M if k == 2 else 0.0)) for k, (x, y) in enumerate(zip(a, b))))
            flags.append('written as ONE box from its outer edge (the blend and any extra boxes / faces are not known: %s)' % why)
            counts['outer_only'] += 1
        else:
            v0, rest = vs[0], vs[1:]
            if max(abs(x - y) for p_, q in zip(v0['axes'], axes) for x, y in zip(p_, q)) >= 1e-3:          # never seen (zm_silver, mp_sm_game_show)
                ang, why = angles_of(v0['axes'])          # the probe is turned as its first volume: the cube is taken at the same point either way
                parent.pop('angles', None)
                if ang:
                    parent['angles'] = ang
                flags.append('its first influence volume is turned against the capture record: the probe is turned as the volume')
            local = [_dot([a_ - b_ for a_, b_ in zip(v0['origin'], org)], v0['axes'][k]) for k in range(3)]
            parent.update(_volume_keys(v0, local))
            counts['multiface'] += bool(v0['faces'])
            counts['subtract'] += v0['subtract']
            for k, v in enumerate(rest):
                tn = 'cw_probe_%d' % i
                parent['targetname'] = tn
                # (2026-12-08, KGB probes 26 / 31: their shared doorway box had size_max z -24.25, its origin 24 units above the box) a child box
                # whose origin lies outside it is written from its own centre: the same box, positive sizes (a child captures nothing; its
                # origin only places the box). Not proven that BO3 mishandles the negative form; this form leaves it nothing to mishandle.
                c = [(p_ - m_) / 2 for m_, p_ in zip(v['minus'], v['plus'])]
                outside = min(list(v['minus']) + list(v['plus'])) < 0
                corg = [o_ + sum(c[a] * v['axes'][a][k_] for a in range(3)) for k_, o_ in enumerate(v['origin'])] if outside else v['origin']
                ch = dict(common, origin=' '.join(map(g, corg)), target=tn, cw_probe_index='%d.%d' % (i, k + 1))
                cang, why = angles_of(v['axes'])
                if cang:
                    ch['angles'] = cang
                if why:
                    flags.append('child box %d: %s' % (k + 1, why))
                ch.update(_volume_keys(v, [-x for x in c]) if outside else _volume_keys(v))
                if outside:
                    counts['recentred'] = counts.get('recentred', 0) + 1
                children.append(ch)
                counts['children'] += 1
                counts['multiface'] += bool(v['faces'])
                counts['subtract'] += v['subtract']
        made.append((i, [parent] + children, flags))

    dropped = {}
    # the limit counts probes (cube maps), not their child boxes: a child shares its parent's cube, as a Cold War / BO3 record owns a range of
    # influence volumes (BO3 Reflection_Probes.pdf: only probes with their own cube "take up a probe slot")
    total = len(made)
    if total > PROBES_PER_SUN_VOLUME:          # the smallest probes that lie wholly inside a bigger straight one are left out (with their child boxes)
        def box(i):
            r = recs[i][0]
            o, a, b, F, L, U = _f3(r, 0x5C), _f3(r, 0x8C), _f3(r, 0x98), _f3(r, 0x68), _f3(r, 0x74), _f3(r, 0x80)
            cs = [[o[k] + sx * F[k] + sy * L[k] + sz * U[k] for k in range(3)] for sx in (-a[0], b[0]) for sy in (-a[1], b[1]) for sz in (-a[2], b[2])]
            return ([min(c[k] for c in cs) for k in range(3)], [max(c[k] for c in cs) for k in range(3)], (a[0] + b[0]) * (a[1] + b[1]) * (a[2] + b[2]),
                    max(abs(F[0] - 1), abs(L[1] - 1), abs(U[2] - 1)) < 1e-4)
        boxes = {i: box(i) for i, _, _ in made}
        nested = {}
        for i, (mn, mx, vol, _) in boxes.items():
            for j, (qmn, qmx, qvol, straight) in boxes.items():
                if j != i and straight and qvol > vol and all(qmn[k] - 0.5 <= mn[k] and mx[k] <= qmx[k] + 0.5 for k in range(3)):
                    nested[i] = j
                    break
        for i in sorted(nested, key=lambda i: boxes[i][2]):
            if total <= PROBES_PER_SUN_VOLUME:
                break
            dropped[i] = nested[i]
            total -= 1
        for i in sorted((i for i in boxes if i not in dropped), key=lambda i: boxes[i][2]):          # still too many: the smallest of the rest
            if total <= PROBES_PER_SUN_VOLUME:
                break
            dropped[i] = None
            total -= 1
        made = [m for m in made if m[0] not in dropped]

    layer = '000_Global/%s reflection probes' % name
    lines = ['iwmap 4', '"000_Global" flags  active', '"%s" flags  expanded' % layer, '// entity 0', '{', '"classname" "worldspawn"', '}']
    report, n = [], 1
    first = ['origin', 'angles']
    for i, ents, flags in made:
        for k, kv in enumerate(ents):
            lines += ['// entity %d' % n, '{', 'guid "{%s}"' % str(uuid.uuid5(uuid.NAMESPACE_URL, '%s/probe/%d%s' % (name, i, '' if k == 0 else '/%d' % k))).upper(),
                      'layer "%s"' % layer, '"classname" "reflection_probe"']
            lines += ['"%s" "%s"' % (x, kv[x]) for x in first + sorted(x for x in kv if x not in first) if x in kv]
            lines.append('}')
            n += 1
        p = ents[0]
        report.append(dict(probe=i, origin=[round(x, 3) for x in _f3(recs[i][0], 0x5C)], rotated='angles' in p, child_boxes=len(ents) - 1,
                           shape='faces' if p.get('box') == '0' else 'box', reflection_planes=sum(x.startswith('targetPlane') for x in p), flags=flags))
    written = len(made)
    ents_all = [kv for _, ents, _ in made for kv in ents]          # what is said is what was written (after the probes left out for the limit)
    counts.update(children=sum(len(e) - 1 for _, e, _ in made), multiface=sum(kv.get('box') == '0' for kv in ents_all), subtract=sum(kv.get('subtract') == '1' for kv in ents_all),
                  planes=sum('targetPlane0' in e[0] for _, e, _ in made), outer_only=sum(any(f.startswith('written as ONE box') for f in fl) for _, _, fl in made),
                  resolution=sum(any(f.startswith('resolution ') for f in fl) for _, _, fl in made))
    not_yet = [dict(what='the baked light inside the %d reflection probes' % written, why='Black Ops 3 bakes its own when the map is lit in Radiant: only where each probe is, its shape and blends come from Cold War'),
               dict(what='which probes win where they overlap (Black Ops 3 "override")', why='where Cold War keeps that in the probe record is not known yet: no probe is written as override')]
    if counts['outer_only']:
        not_yet.append(dict(what='the blend distances, extra boxes and face shapes of %d probes' % counts['outer_only'],
                            why='written as one box from Cold War\'s outer edge with the Black Ops 3 default blend of 3 units: %s. Read the map again '
                                '(Prepare this map > Update) to get them' % bounds_from))
    if counts['resolution']:
        not_yet.append(dict(what='the resolution of %d probes' % counts['resolution'], why='Cold War uses a value Black Ops 3 does not have: left at the BO3 default'))
    other_sets = sorted({(s['sun_volume'], s['set']) for s in skipped if s['kind'] == 'same probe in another set'})
    if other_sets:
        not_yet.append(dict(what='the other lighting-state probe sets (%s)' % ', '.join('set %d of sun volume %d' % (b, a) for a, b in other_sets),
                            why='they hold the same probes for another Cold War lighting state: Black Ops 3 bakes its own per lighting state, so each probe is written once'))
    if dropped:
        loose = sum(v is None for v in dropped.values())
        not_yet.append(dict(what='%d small reflection probes' % len(dropped), why='Radiant accepts %d probes in one sun volume; the smallest ones that lie wholly inside a bigger probe were left out%s' % (
            PROBES_PER_SUN_VOLUME + 1, ('; %d more of the smallest were left out although no bigger probe covers them: their rooms get the nearest probe' % loose) if loose else '')))
    doc = dict(schema='cw-bo3-probes-v2', experimental=True, map=name, probes=len(rows), written=written, entities=n - 1, influence_volumes_from=bounds_from if bounds is not None else None,
               child_boxes=counts['children'], face_shapes=counts['multiface'], subtract_pieces=counts['subtract'], with_reflection_planes=counts['planes'],
               one_box_from_outer_edge=counts['outer_only'], box_tops_raised_by=PROBE_BOX_MARGIN, skipped=skipped, left_out_inside_a_bigger_one=dropped,
               rows=report, not_exportable_yet=not_yet)
    if written == 0:
        say('probes: NONE WRITTEN (%d in the cache; %s)' % (len(rows), '; '.join(sorted({s['why'] for s in skipped})) or 'the cache has no reflection_probes.json'))
        return None, doc
    prefab = Path(out) / 'bo3' / 'map_source' / '_prefabs' / name / ('%s_cw_probes.map' % name)
    prefab.parent.mkdir(parents=True, exist_ok=True)
    prefab.write_text('\n'.join(lines) + '\n', encoding='utf8', newline='\n')
    doc['prefab'] = str(prefab)
    say('probes: %d of %d written (%d entities: %d child boxes, %d face shapes, %d subtract pieces, %d with reflection planes)  ->  %s' % (
        written, len(rows), n - 1, counts['children'], counts['multiface'], counts['subtract'], counts['planes'], prefab))
    if bounds is not None:
        say('   probes: shapes and blends from the influence volumes (%s)' % bounds_from)
    say('   probes: every box top raised by %g units, so a ceiling that lies exactly on it stays in its own room\'s probe (CWBO3_PROBE_BOX_MARGIN)' % PROBE_BOX_MARGIN
        if PROBE_BOX_MARGIN else '   probes: box faces written exactly as Cold War has them (CWBO3_PROBE_BOX_MARGIN=0): ceilings on a box top may take the probe above')
    why_skip = {}
    for x in skipped:
        why_skip[x['kind']] = why_skip.get(x['kind'], 0) + 1
    for k, c in sorted(why_skip.items()):
        say('   probes NOT WRITTEN: %d x %s' % (c, dict(SKIP_SAID).get(k, k)))
    say('   probes: place the prefab at 0 0 0 without turning it: the reflection planes (targetPlane) are world positions')
    for x in not_yet:
        say('   NOT EXPORTABLE YET: %s: %s' % (x['what'], x['why']))
    return prefab, doc


def fx_capture(cache):
    """the cache's fx_placements.json in the form fxplace.py reads, or None when the cache has none"""
    f = Path(cache) / 'source' / 'fx_placements.json'
    if not f.is_file():
        return None
    out = []
    for p in json.loads(f.read_text(encoding='utf8')):
        h = str(p.get('EffectHashMasked') or p.get('EffectHash') or '0x0').lower()
        out.append(dict(fx_hash=h[2:] if h.startswith('0x') else h, raw=p.get('RawRecordHex') or '',
                        attached_names=[dict(name=a.get('Name') or '', raw=a.get('RawRecordHex') or '') for a in p.get('AttachedNameRecords') or []]))
    return [p for p in out if len(p['raw']) >= 160]


@trace.step('lights, effects, probes and sky (experimental)')
def build(cache, name, out, kinds, say=print, sky_width=None):
    """the asked kinds -> ([prefab path relative to map_source, with forward slashes], [not-exportable-yet rows], {kind: report})"""
    from . import fxplace, lights, package, sky
    cache, out = Path(cache), Path(out)
    rep_dir = out / 'report'
    rep_dir.mkdir(parents=True, exist_ok=True)
    work = out / 'report' / 'experimental'
    work.mkdir(parents=True, exist_ok=True)
    prefabs, not_yet, reports = [], [], {}
    # what the reflection probes do is said only when they were asked for (zm_gluboko 2026-11-28: "lights, fx, sky" also said "the reflection probes: a
    # prefab in the package", and the user looked for one); when not asked, how to get them is said instead
    say('EXPERIMENTAL parts asked for: %s. They are prefabs of their own in the map%s: hide or delete their layers in Radiant if they are not right.%s' % (
        ', '.join(kinds), ' (the reflection probes: a prefab in the package, NOT placed)' if 'probes' in kinds else '',
        '' if 'probes' in kinds else ' Reflection probes were not asked for (choose "Everything" on the export card to get them as a prefab).'))

    def fail(kind, why):
        say('!! EXPERIMENTAL %s NOT MADE: %s' % (kind.upper(), why))
        not_yet.append(dict(what='the %s of the Cold War map (experimental, asked for)' % dict(lights='lights', fx='placed effects', probes='reflection probes', sky='sun and sky')[kind], why='NOT MADE: ' + why))

    for kind in kinds:
        try:
            if kind == 'lights':
                cap = cache / 'source' / 'lights_capture.json'
                if not cap.is_file():
                    fail(kind, 'this map\'s cache was made before lights were captured. Load the map in Cold War and press "Prepare this map" > Update (or delete the map from the Map Kit and export again): the light records are then saved with the placements')
                    continue
                doc = json.loads(cap.read_text(encoding='utf8'))
                usable = work / 'lights_capture.json'          # lights whose record could not be read back are left out, and said
                gone = [i for i, r in enumerate(doc.get('records') or []) if not r]
                if gone:
                    say('!! %d lights have no record in the cache (the game moved them while they were read): they are not written' % len(gone))
                    doc['records'] = [r or '00' * lights.RECORD for r in doc['records']]
                usable.write_text(json.dumps(doc), encoding='utf8')
                if doc.get('note'):
                    say('!! ' + doc['note'])
                rc = lights.run(Namespace(capture=str(usable), exploders=None, out=str(out), name=name, jobs=0, cookies=str(cache / 'source' / 'light_cookies'), effects=str(cache / 'source' / 'fx_effects')), say)
                rp = out / 'lights_report.json'
            elif kind == 'fx':
                cap = fx_capture(cache)
                if not cap:
                    fail(kind, 'the cache of this map has no placed effects (fx_placements.json)')
                    continue
                usable = work / 'fx_capture.json'
                usable.write_text(json.dumps(cap), encoding='utf8')
                from . import destructfx          # vehicle lights: the effects destructible props play (read offline from the map's zone)
                say(destructfx.build(cache, say=say)[1])
                rc = fxplace.run(Namespace(capture=str(usable), out=str(out), name=name, fx_folder=None, effects=str(cache / 'source' / 'fx_effects')), say)
                rp = out / 'fx_report.json'
            elif kind == 'grade' and 'sky' in kinds:
                continue          # written by the sky step (sky.run grade=True)
            elif kind in ('siege', 'entities'):          # 'entities': mapexport runs entity_translate + audio after the layout
                continue          # written after the package layout (mapexport -> siege.for_package): it needs the laid-out models and prefab
            elif kind in ('sky', 'grade'):          # no prefab: definitions the installer names in the map it creates ('grade' alone brings the sky step)
                rc = sky.run(Namespace(cache=str(cache), out=str(out), name=name, sky_width=sky_width, grade='grade' in kinds), say)
                rp = out / 'sky_report.json'
                rep = json.loads(rp.read_text(encoding='utf8')) if rp.is_file() else {}
                if rp.is_file():
                    rp.unlink()
                    (rep_dir / rp.name).write_text(package.scrub(json.dumps(rep, indent=1)), encoding='utf8')          # the report in the package names no folder of this PC
                reports[kind] = rep
                if rc == 0:
                    for x in rep.get('not_exportable_yet') or []:
                        not_yet.append(dict(what='(experimental sky) %s' % x['what'], why=x['why']))
                else:
                    fail(kind, rep.get('error') or 'nothing could be written (see the lines above)')
                continue
            else:
                prefab, doc = probes(cache, name, out, say)
                (out / 'probes_report.json').write_text(json.dumps(doc, indent=1), encoding='utf8')
                rc, rp = (0 if prefab is not None else 2), out / 'probes_report.json'
            rep = json.loads(rp.read_text(encoding='utf8')) if rp.is_file() else {}
            if rp.is_file():
                rp.unlink()
                (rep_dir / rp.name).write_text(package.scrub(json.dumps(rep, indent=1)), encoding='utf8')          # the report in the package names no folder of this PC
            reports[kind] = rep
            pf = rep.get('prefab')
            if rc == 0 and pf and Path(pf).is_file():
                prefabs.append('_prefabs/%s/%s' % (name, Path(pf).name))
                for x in rep.get('not_exportable_yet') or []:
                    not_yet.append(dict(what='(experimental %s) %s' % (kind, x['what']), why=x['why']))
            else:
                fail(kind, 'nothing could be written (see the lines above)')
        except Exception as e:          # noqa: BLE001 - an experimental part never takes the map down with it; it is said
            fail(kind, '%s: %s' % (type(e).__name__, e))
    try:          # where each rule comes from: Cold War, the zm_silver port, a BO3 workaround or a tool rule (rule_sources.py)
        from . import rule_sources
        rule_sources.write(out, kinds, say)
    except Exception as e:          # noqa: BLE001 - said; the parts are made
        say('!! the list of where the rules come from (report/rules_used.txt) was NOT written: %s: %s' % (type(e).__name__, e))
    return prefabs, not_yet, reports
