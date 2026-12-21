"""EXPERIMENTAL, off by default. Cold War primary lights -> Black Ops 3 light entities, with WHO CONTROLS each light said per light.

Input: the map's light records as Cold War stores them (688 bytes each, com_map +0x10) and, when there is one, its light-exploder table.
    lights_capture.json  {"map": name, "records": [hex of 688 bytes, ...], "exploders": [{"name": str or "", "hash": "0x..",
                          "members": [{"light": index, "don": ms, "doff": ms, "fin": ms, "fout": ms, "kind": n}]}]}
  (a "lights_decoded.json" of the zm_silver research, with RawRecordHex per light, is read too.)

Every offset below is where the stored value equals the live zm_silver capture on 948 of 948 lights (2026-11-26, tools/test_lights.py repeats it
when that capture is on the PC). The translation to Black Ops 3 keys is the one fitted for zm_silver against both engines' own formulas
(light_review/translate_lights.v2.py): the light's falloff, cone, window and box are sampled in space and the BO3 keys are fitted to it.

WHO CONTROLS A LIGHT (the `cw_control` key, the layer it is put in, and the report):
    world            nothing switches it: no exploder names it, it is on in every lighting state, no controller. Placed as a plain light.
    lighting_state   its state mask (+0x1FC) is not "all four": written as lightingstate1..4 keys, which BO3 switches by itself.
    exploder         one or more named groups hold it: a SCRIPT plays and stops these. Written with the BO3 exploder keys and
                     exploderDisabled, so it is dark until a script plays its group (ready-made lines are in light_groups.txt).
    controller       an effect controller animates it (+0x268): NOT EXPORTABLE YET, the light is written with its resting values.
    cutscene         only cutscene / test groups hold it: written like any switched light (dark until its group plays), in a layer of its own.
    aether_state     only Dark Aether groups hold it: on in lighting states 2 and 3, no exploder keys (the zm_silver port's rule, AETHER below).
A light can be several of these; the first that applies in the order  cinematic, exploder, lighting_state, controller, world  names its layer.

Review 2026-11-27 (mp_sm_vault, against zm_giant + mp_combine's 852 Treyarch lights and docs_modtools/Lighting_Parameters.pdf): ENABLE_FALLOFF is
written; Cold War's emitter size -> bulbRadius / bulbLength is OPT-IN (CW_LIGHT_BULB=1, see bulb()); spots wider than Treyarch's 144 are flagged.
Review 2026-11-28 (mp_sm_game_show, 1267 lights; key list of cod2map64.exe itself): the cookie OFFSET (+0x1DC) is carried as def_offset (956
marquee bulbs chase instead of blinking together); spawnflags written as Treyarch does (2 omni / 4 spot / 16 no shadow / 64 falloff, 852 of 852);
volumetricIntensityBoost left out when Cold War's boost is neutral (1); Cold War's distance fade -> culling_falloff / culling_cutoff is OPT-IN
(CW_LIGHT_LOD=1, see lod()); what is read but not carried (NOT_CARRIED, UNDECODED) is said in the log with counts.
"""
import collections
import json
import math
import re
import struct
import uuid
from pathlib import Path

import numpy as np

RECORD = 0x2B0
F = lambda o, n=1: (o, n)          # noqa: E731
FLOATS = dict(origin=F(0x68, 3), up=F(0x74, 3), back=F(0x80, 3), right=F(0x8C, 3), box_axes=F(0x98, 9), box_offset=F(0xBC, 3), rgb=F(0xC8, 3),
              cos_outer=F(0xDC), feather=F(0xE0), edge=F(0xE4), range=F(0xE8), virtual_offset=F(0xF0), shadow_virtual_offset=F(0xF4),
              size_w=F(0xF8), size_h=F(0xFC), box_neg=F(0x100, 3), box_pos=F(0x10C, 3), box_neg_blend=F(0x118, 3), box_pos_blend=F(0x124, 3),
              shadow_softness=F(0x138), shadow_near=F(0x13C), fov=F(0x150), cookie_rotation=F(0x1C4), cookie_rotation_rate=F(0x1C8),
              cookie_tile=F(0x1CC, 2), cookie_scroll=F(0x1D4, 2), cookie_offset=F(0x1DC, 2), volumetric_boost=F(0x1F0), lod_fade_range=F(0x200), lod_fade_start=F(0x204),
              script_radius_limit=F(0x208), bounds_min=F(0x218, 3), bounds_max=F(0x224, 3), intensity=F(0x270))
CUT_PREFIX = ('fxexp_cin_', 'lgtexp_cin_')
PREVIEW_KINDS = ('cutscene', 'exploder (unnamed group)')          # their lights go to <name>_cw_lights_preview.map, which the map does not place
# Groups that only follow the Dark Aether (Cold War zombies turns them on with set_lighting_state( 1 ) and off with it): the zm_silver port
# switches their lights by lighting state instead of by exploder, to stay under BO3's limit of exploder triggers. BO3 states are counted
# from 1: Cold War state 1 (Dark Aether) = lightingstate2, state 2 (the lightning flash inside it) = lightingstate3. 376 of 376 on zm_silver.
AETHER = re.compile(r'dark_aether', re.I)          # zm_silver: every group the installed port switches by state, lights and effects alike
AETHER_OFF = re.compile(r'_off(_|$)', re.I)          # a group played when the Aether is OFF ("dark_aether_off_bio_01") switches its light as an exploder
AETHER_MASK = 0b0110
SHADOW_SCALE = {0: '4', 1: '2', 2: '1', 3: '0.5'}          # Cold War +0x144 -> BO3 shadowmapScale: BO3's own choices in the same order (2 and 3 proven on zm_silver)
SHADOW_UPDATE = {0: 'AlwaysNoCache', 1: 'Always', 2: 'Never'}          # Cold War +0x14C -> BO3 shadowUpdate: BO3's own choices in the same order (0 and 2 proven on zm_silver)
FADE = 64.0          # Cold War's range window: from R + k - 64 to R + k (CPU c789d43..c789daf)


def decode(raw):
    """one 688-byte record -> its fields"""
    if len(raw) < RECORD:
        raise ValueError('a light record is %d bytes, got %d' % (RECORD, len(raw)))
    d = {}
    for k, (o, n) in FLOATS.items():
        v = struct.unpack_from('<%df' % n, raw, o)
        d[k] = v[0] if n == 1 else list(v)
    d.update(type=raw[0x40], box=bool(raw[0x44]), spot=bool(raw[0x45]), guid=struct.unpack_from('<I', raw, 0x48)[0],
             shadow_mode=struct.unpack_from('<I', raw, 0x130)[0], shadow_resolution=struct.unpack_from('<I', raw, 0x144)[0],
             cookie=raw[0x184:0x1C4].split(b'\0')[0].decode('latin1'), volumetric=bool(raw[0x1E4]), volumetric_mode=raw[0x1E5],
             volumetric_samples=struct.unpack_from('<H', raw, 0x1E8)[0], state_mask=struct.unpack_from('<I', raw, 0x1FC)[0] & 15,
             controller=struct.unpack_from('<Q', raw, 0x268)[0], shadow_update=struct.unpack_from('<I', raw, 0x14C)[0], shadow_perspective=bool(raw[0x160]))
    return d


def penumbra(d):
    """BO3 penumbraRadius (pixels of the shadow map) from Cold War's shadow softness (+0x138), else from the size of the light's source;
    a perspective shadow spreads it over its field of view (+0x150). The zm_silver translation, pass 3; kept between 1 and 6."""
    soft = d['shadow_softness']
    uv = soft / 100 if soft > 0 else math.sqrt(max(d['size_w'], d['size_h'], .5)) / math.sqrt(.5) / 512
    tan = math.tan(math.radians(min(d['fov'], 170)) / 2) if d['shadow_perspective'] and d['fov'] > 0 else 1.0
    return min(6.0, max(1.0, 512 * max(uv, 1 / 512) / max(tan, .05)))


COOKIE_SPOT_LIMIT = 256          # Radiant: "p->cookieIndex not in [0, 255]" with more spot lights with a cookie (limits review R1)
COOKIE_SPOT_KEEP = 248           # Express 2026-12-05: 248 kept, a little room for the map's own lights; omni lights with a cookie do not count
COOKIE_KEYS = ('def', 'def_offset', 'def_scroll', 'def_tile', 'def_rotation', 'animmode', 'animscale')


def cap_spot_cookies(text, keep=COOKIE_SPOT_KEEP, limit=COOKIE_SPOT_LIMIT):
    """(2026-12-07, zm_mauer: 654 spot lights with a cookie but only 58 cookie pictures -> the limit counts LIGHTS, one cookieIndex each)
    A lights prefab with more than `limit` spot lights carrying a cookie: the least important lose the cookie (def, def_*, animmode,
    animscale) and keep their light; importance = brightness x reach = stops + 2 x log2(radius), the Express rule. Line ends kept.
    -> (text, [dict(impact, cookie, origin)] of the lights that lost it, number of spot cookies before)"""
    import re as _re
    nl = '\r\n' if '\r\n' in text else '\n'
    lines = text.split(nl)
    ents, cur = [], None
    for i, ln in enumerate(lines):
        if ln == '{' and cur is None:
            cur = [i]
        elif ln == '}' and cur is not None:
            cur.append(i)
            ents.append(tuple(cur))
            cur = None
    spots = []
    for a, b in ents:
        kv = dict(_re.findall(r'^"([^"]+)" "([^"]*)"$', nl.join(lines[a + 1:b]), _re.M))
        if kv.get('classname') == 'light' and kv.get('def') and kv.get('PRIMARY_TYPE') == 'PRIMARY_SPOT':
            try:
                imp = float(kv.get('stops', 0)) + 2 * math.log2(max(float(kv.get('radius', 1)), 1e-3))
            except ValueError:
                imp = 0.0
            spots.append((imp, a, b, kv))
    if len(spots) <= limit:
        return text, [], len(spots)
    spots.sort(key=lambda s: s[0])
    gone, drop = [], set()
    for imp, a, b, kv in spots[:len(spots) - keep]:
        for j in range(a + 1, b):
            m = _re.match(r'^"([^"]+)" ', lines[j])
            if m and m.group(1) in COOKIE_KEYS:
                drop.add(j)
        gone.append(dict(impact=round(imp, 2), cookie=kv.get('def'), origin=kv.get('origin')))
    return nl.join(ln for j, ln in enumerate(lines) if j not in drop), gone, len(spots)


def cookie_limit_report(gone, before, keep=COOKIE_SPOT_KEEP):
    """the text of report/lights_cookie_limit.txt"""
    out = ['Radiant closes with "p->cookieIndex not in [0, 255]" when a map has more than %d spot lights with a cookie.' % COOKIE_SPOT_LIMIT,
           'This map had %d. The %d below kept their light but lost the cookie (%s): the least important by brightness x reach'
           ' (stops + 2 x log2(radius)); %d kept it.' % (before, len(gone), ', '.join(COOKIE_KEYS), keep), '', 'impact  cookie  origin']
    out += ['%6.2f  %s  %s' % (g['impact'], g['cookie'], g['origin']) for g in sorted(gone, key=lambda g: -g['impact'])]
    return '\n'.join(out) + '\n'

def angles(d):
    """BO3 angles (pitch, yaw, roll) of the light's frame: forward = -Back, up = Up (948 of 948 against the capture's own angles)"""
    f, u = -np.array(d['back'], float), np.array(d['up'], float)
    pitch = -math.degrees(math.asin(max(-1.0, min(1.0, float(f[2])))))
    if abs(f[2]) > 0.99999:          # straight up or down: roll 0, the yaw comes from Right
        r = np.array(d['right'], float)
        return [pitch, math.degrees(math.atan2(r[0], -r[1])), 0.0]
    yaw = math.degrees(math.atan2(f[1], f[0]))
    cp = math.cos(math.radians(pitch))
    r = np.array(d['right'], float)
    roll = math.degrees(math.atan2(-r[2] / cp, u[2] / cp))
    return [pitch, yaw, roll]


def to_srgb(c):
    return c * 12.92 if c <= 0.0031308 else 1.055 * c ** (1 / 2.4) - 0.055


def control(d, groups):
    """-> (the class that names its layer, [every class that applies], the group names that are not cutscene ones)"""
    live = list(groups)          # every group switches it in Black Ops 3 too; cutscene groups only decide the layer
    kinds = []
    if groups and all(g.startswith(CUT_PREFIX) for g in groups):
        kinds.append('cutscene')
    elif live and all(AETHER.search(g) and not AETHER_OFF.search(g) for g in live):
        kinds.append('aether_state')
    elif live:
        kinds.append('exploder')
    if d['state_mask'] != 15:
        kinds.append('lighting_state')
    if d['controller']:
        kinds.append('controller')
    if not kinds:
        kinds.append('world')
    return kinds[0], kinds, live


# ------------------------------------------------------------------ the fit (translate_lights.v2.py, without its zm_silver file names)
sat = lambda x: np.clip(x, 0.0, 1.0)          # noqa: E731
sm = lambda x: (lambda t: t * t * (3 - 2 * t))(sat(x))          # noqa: E731


def least_squares(f, x0, bounds, max_nfev=60, diff_step=1e-3):
    """bounded Levenberg-Marquardt: steps clipped to the bounds, parameters scaled by their range"""
    lo, hi = np.array(bounds[0], float), np.array(bounds[1], float)
    sc = np.maximum(hi - lo, 1e-9)
    x = np.clip(np.array(x0, float), lo, hi)
    r = f(x)
    c = r @ r
    lam = 1e-2
    for _ in range(max_nfev):
        J = np.empty((len(r), len(x)))
        for j in range(len(x)):
            h = diff_step * sc[j] * (1 if x[j] + diff_step * sc[j] <= hi[j] else -1)
            y = x.copy()
            y[j] += h
            J[:, j] = (f(y) - r) / (h / sc[j])
        A, g = J.T @ J, J.T @ r
        done = True
        for _ in range(8):
            step = np.linalg.solve(A + lam * np.diag(np.diag(A) + 1e-9 * np.trace(A) + 1e-15), -g)
            y = np.clip(x + step * sc, lo, hi)
            ry = f(y)
            cy = ry @ ry
            if cy < c:
                done = (c - cy) < 1e-7 * c
                x, r, c, lam = y, ry, cy, max(lam / 4, 1e-9)
                break
            lam *= 4
        if done:
            break
    return x


class CW:
    def __init__(s, d):
        s.type, s.spot, s.box = d['type'], d['spot'], d['box']
        s.rgb = np.array(d['rgb'], float)
        s.R, s.k = d['range'], d['virtual_offset']
        s.cosO, s.feather = d['cos_outer'], d['feather']
        s.fov = d['fov'] if d['fov'] > 0 else (math.degrees(2 * math.acos(max(-1.0, min(1.0, s.cosO)))) if s.cosO > -1 else 360.0)
        s.w, s.h = d['size_w'], d['size_h']
        s.r0 = s.w
        back, right, up = (np.array(d[n], float) for n in ('back', 'right', 'up'))
        s.frame = np.array([-up, right, back])          # axis (both games shine along -Up), x = Right, y = Back
        s.boxax = np.array(d['box_axes'], float).reshape(3, 3)
        s.boxoff = np.array(d['box_offset'], float)
        s.bn, s.bp = np.array(d['box_neg'], float), np.array(d['box_pos'], float)
        s.ben, s.bep = np.array(d['box_neg_blend'], float), np.array(d['box_pos_blend'], float)
        s.pos, s.mn, s.mx = (np.array(d[n], float) for n in ('origin', 'bounds_min', 'bounds_max'))
        s.bounded = bool(np.isfinite(s.mn).all() and np.isfinite(s.mx).all() and (s.mx > s.mn).all() and (s.pos > s.mn - 1).all() and (s.pos < s.mx + 1).all())
        near = d['shadow_near'] if d['shadow_mode'] != 1 else 0.0          # the shadow near plane past the light plane = BO3 cut_on
        s.near = float(near) if math.isfinite(near) and 0 < near < max(d['range'], 1.0) * .9 else 0.0
        if s.box:          # box lights have no range window
            s.a, s.b = 0.0, 1.0
        else:
            outer = s.R + s.k
            inner = max(outer - FADE, 0.0)
            den = outer * outer - inner * inner
            s.a, s.b = (-1.0 / den, outer * outer / den) if den > 0 else (0.0, 1.0)

    def mask(s, P):
        m = np.ones(len(P))
        ap = P + np.array([s.k, 0, 0])
        dv2 = (ap * ap).sum(1)
        if s.spot and s.feather > 0:
            c = ap[:, 0] / np.sqrt(np.maximum(dv2, 1e-9))
            m = m * sat((c - s.cosO) / ((1 - s.cosO) * s.feather)) ** 2
        if s.box:
            u = -(P @ s.frame + s.boxoff) @ s.boxax.T
            m = m * (sat((u + s.bn + s.ben) / np.maximum(s.ben, 1e-3)) * sat((s.bp + s.bep - u) / np.maximum(s.bep, 1e-3))).prod(1)
        else:
            m = m * sm(dv2 * s.a + s.b)
            if s.k > 0:
                m = m * (1 - sat(-s.k * P[:, 0]))
        return m

    def inbox(s, P):
        """the light's own bounds: Cold War's shader rejects every pixel outside them"""
        if not s.bounded:
            return np.ones(len(P), bool)
        X = s.pos + P @ s.frame
        return ((X > s.mn) & (X < s.mx)).all(1)

    def clipped(s):
        """do the bounds cut into what the light's own formula would light? (then they enter the fit)"""
        reach = max(s.R + s.k, 1.0)
        return s.bounded and (s.box or s.spot or bool(((s.pos - s.mn) < reach * .97).any() or ((s.mx - s.pos) < reach * .97).any()))

    def att(s, P):
        d2 = (P * P).sum(1)
        if s.type == 2:
            return np.minimum(1, 1 / np.maximum(d2, s.r0 ** 2)) * s.mask(P)
        cor = np.array([[0, -s.h, s.w], [0, s.h, s.w], [0, s.h, -s.w], [0, -s.h, -s.w]], float)
        v = cor[None] - P[:, None]
        v = v / np.linalg.norm(v, axis=2, keepdims=True)
        Fv = np.zeros((len(P), 3))
        for i in range(4):
            p, q = v[:, i], v[:, (i + 1) % 4]
            c = np.clip((p * q).sum(1), -.9999, .9999)
            Fv += np.cross(p, q) * (np.arccos(c) / np.sqrt(1 - c * c))[:, None]
        Fv /= 2 * math.pi
        n = -P / np.sqrt(np.maximum(d2, 1e-9))[:, None]
        if (Fv * n).sum() < 0:
            Fv = -Fv
        l2 = (Fv * Fv).sum(1)
        val = np.maximum(0, (l2 + (Fv * n).sum(1)) / (np.sqrt(l2) + 1))
        return np.where(P[:, 0] > 0, val, 0) * s.mask(P)


def bo3_spot(P, g, Fd, R, far, tx, ty, ix, iy, rnd, b, cut=0.0):
    z = P[:, 0]
    d2 = (P * P).sum(1)
    ap = np.maximum(z + b, 1e-6)
    x, y = np.abs(P[:, 1]) / ap / tx, np.abs(P[:, 2]) / ap / ty
    if rnd < 1 / 2048:
        m = sm((1 - x) / max(1 - ix, 1e-3)) * sm((1 - y) / max(1 - iy, 1e-3))
    else:
        e = 2 / rnd
        o = np.maximum((np.minimum(x, 50) ** e + np.minimum(y, 50) ** e) ** (1 / e), 1e-9)
        i = np.maximum((np.minimum(x / max(ix, 1e-3), 5e4) ** e + np.minimum(y / max(iy, 1e-3), 5e4) ** e) ** (1 / e), 1e-9)
        m = sm((1 - o) / np.maximum(i * 0 + 1 - o / i, 1e-6))
    w = sm((R - z) / ((1 - min(far, .999)) * max(R - cut, 1)))
    return g * np.minimum(1, Fd * Fd / np.maximum(d2, 1e-9)) * m * w * ((z > cut) & (z + b > 1))


def bo3_omni(P, g, Fd, R, far, cut=0.0):
    d = np.sqrt((P * P).sum(1))
    return g * np.minimum(1, Fd * Fd / np.maximum(d * d, 1e-9)) * sm((R - d) / ((1 - min(far, .999)) * max(R - cut, 1))) * (d >= cut)


def samples(c, rng, n=2600):
    """points the light is compared on: inside its bounds when those cut it (as Cold War draws it), else all around it"""
    if not c.clipped():
        return samples_all(c, rng, n)
    out, have = [], 0
    for _ in range(14):
        P = samples_all(c, rng, n)
        P = P[c.inbox(P)]
        out.append(P)
        have += len(P)
        if have >= n:
            break
    P = np.concatenate(out)[:n]
    return P if len(P) >= 200 else samples_all(c, rng, n)


def samples_all(c, rng, n=2600):
    v = rng.normal(size=(n, 3))
    v /= np.linalg.norm(v, axis=1, keepdims=True)
    if c.spot or c.type == 4:
        f = rng.random(n) < .75
        v[f, 0] = np.abs(v[f, 0])
        if c.cosO > -1 and c.k == 0 or c.fov < 120:
            half = math.radians(min(89, c.fov / 2 * 1.25 + (8 if c.k else 0)))
            m = rng.random(n) < .5
            ct = 1 - rng.random(m.sum()) * (1 - math.cos(half))
            ph = rng.random(m.sum()) * 2 * math.pi
            st = np.sqrt(1 - ct * ct)
            v[m] = np.stack([ct, st * np.cos(ph), st * np.sin(ph)], 1)
    far = c.R * 1.25
    if c.box:
        far = max(far, float(np.linalg.norm(np.maximum(c.bn + c.ben, c.bp + c.bep) + np.abs(c.boxoff))))
    return v * (rng.random(n) * far + .5)[:, None]


def fit_points(c, rng, n=2600):
    """(2026-12-07, mp_kgb, the user: rectangle lights "way too wide") the points a light is fitted and scored on, with Cold War's value there.
    Before, a light whose bounds cut it was compared ONLY inside them: nothing stopped the BO3 light from spilling outside, where Cold War
    draws nothing (its shader rejects every pixel outside the bounds) and BO3 lights through walls and past the edges. KGB's fluorescent
    strips (rectangles 2 x 140, a 90 degree cone, a box) came out as 164 degree spots with 1.7 to 4 times Cold War's whole light outside the
    box. Now the points inside the bounds AND all around the light are used; outside the bounds the target is 0, so spill costs as much as
    missing light. -> (P, T)"""
    P = samples(c, rng, n)
    if c.clipped():
        P = np.concatenate([P, samples_all(c, rng, n)])
    return P, c.att(P) * c.inbox(P)


def spill(c, f, p, rng, n=4000):
    """the BO3 light's energy outside Cold War's bounds / Cold War's whole energy (0 for a light the bounds do not cut)"""
    if not c.clipped():
        return 0.0
    P = samples_all(c, rng, n)
    inb, w = c.inbox(P), weight(c, P)
    return float((f(P, *p) * w * ~inb).sum() / max((c.att(P) * inb * w).sum(), 1e-12))


def weight(c, P):
    near = max(c.r0, 1) if c.type == 2 else math.sqrt(4 * c.w * c.h / math.pi)
    return np.maximum((P * P).sum(1), near * near)


def rms(a, b, w):
    return float(np.sqrt(((a - b) ** 2 * w * w).mean()) / max(np.sqrt((b * b * w * w).mean()), 1e-12))


WIDEST_SPOT = 172          # the widest cone the spot fit tries; a Cold War spot wider than this also tries an omni (fit())


def fit(d):
    """one decoded light -> {kind, p, err (on points the fit has not seen), energy}"""
    rng = np.random.default_rng(1)
    c = CW(d)
    P, T = fit_points(c, rng)
    w = weight(c, P) * ((P * P).sum(1) > c.near ** 2)          # inside the near plane the two games differ by design
    norm = max(np.sqrt((T * T * w * w).mean()), 1e-12)
    best = None
    near = max(c.r0, 1.0) if c.type == 2 else math.sqrt(4 * c.w * c.h / math.pi)
    g0 = 1 / near ** 2 if c.type == 2 else 1.0
    farof = lambda R: min(.98, max(.05, 1 - 64 / R)) if R > 80 else .33          # noqa: E731

    def consider(kind, f, x0, lo, hi, unpack):
        nonlocal best
        x0 = np.clip(np.array(x0, float), np.array(lo) + 1e-6, np.array(hi) - 1e-6)
        try:
            x = least_squares(lambda x: (f(P, *unpack(x)) - T) * w / norm, x0, bounds=(lo, hi))
        except Exception:          # noqa: BLE001 - a start that does not converge is one candidate fewer
            return
        e = rms(f(P, *unpack(x)), T, w)
        if best is None or e < best['err'] * .985:
            best = {'kind': kind, 'p': [float(v) for v in unpack(x)], 'err': e}

    R = max(c.R, 1.0)
    if c.spot or c.type == 4:
        tc = math.tan(math.radians(min(172, c.fov if c.spot else 172) / 2))
        b = min(c.k, 400.0)
        fi = max(.02, min(.95, 1 - c.feather))
        shapes = [1.0] if (c.type == 2 and not c.box) else [1.0, .5, 0.0]
        for rnd in shapes:
            sym = c.type == 2 and not c.box
            for inn in ((fi, .3) if c.type == 4 or c.feather > .4 else (fi,)):
                if sym:
                    consider('spot', bo3_spot, [R, farof(R), tc * (1 if c.feather < .4 or c.fov < 120 else .3), inn], [R * .5, 0, tc * .08, .05], [R * 1.1, .98, max(tc * 1.25, .01), .97],
                             lambda x, rnd=rnd: (g0, near, x[0], x[1], x[2], x[2], x[3], x[3], rnd, b, c.near))
                else:
                    consider('spot', bo3_spot, [1, near, R, farof(R), tc * .95, tc * .95, inn, inn],
                             [.2, near * .4, R * .4, 0, tc * .08, tc * .08, .05, .05], [5, near * 2.5, R * 1.25, .98, max(tc * 1.4, .05), max(tc * 1.4, .05), .97, .97],
                             lambda x, rnd=rnd: (g0 * x[0], x[1], x[2], x[3], x[4], x[5], x[6], x[7], rnd, b, c.near))
        if c.spot and not c.box and c.fov > WIDEST_SPOT:
            # (2026-12-07, mp_kgb sconces, the user: "336 sounds like omni to me almost") a Cold War spot wider than any BO3 spot can be: KGB's
            # wall sconces are 336 degree spots, dark only in a 24 degree cone straight down where the arm is. Only spot shapes were tried
            # (capped at 172), so each came out a 174 degree half-space aimed up, with a hard cut at the bulb's height and the lower half of
            # the glass unlit. An omni competes on the same points; the closer one is written (the light says so).
            consider('omni', bo3_omni, [R, farof(R)], [R * .5, 0], [R * 1.1, .98], lambda x: (g0, near, x[0], x[1], c.near))
    else:
        consider('omni', bo3_omni, [R, farof(R)], [R * .5, 0], [R * 1.1, .98], lambda x: (g0, near, x[0], x[1], c.near))
        if c.box:
            consider('omni', bo3_omni, [1, near, R * .7, .3], [.2, near * .5, R * .1, 0], [3, near * 2, R * 1.2, .98], lambda x: (g0 * x[0], x[1], x[2], x[3], c.near))
    if best is None:
        return None
    Q, TQ = fit_points(c, rng)
    wQ = weight(c, Q) * ((Q * Q).sum(1) > c.near ** 2)
    if c.box:
        best = _box_candidate(c, P, T, w, norm, near, g0, best, Q, TQ, wQ)
    f = bo3_spot if best['kind'] == 'spot' else bo3_omni
    best['near'], best['inside_bounds'] = c.near, c.clipped()
    best['err'] = rms(f(Q, *best['p']), TQ, wQ)
    best['energy'] = float((f(Q, *best['p']) * wQ).sum() / max((TQ * wQ).sum(), 1e-12))
    best['spill'] = spill(c, f, best['p'], rng)
    return best


def _box_candidate(c, P, T, w, norm, near, g0, best, Q, TQ, wQ):
    """A Cold War box light lights a prism. A BO3 spot whose apex sits far behind it (ortho_effect) has nearly parallel sides, so it is a
    prism too: fit with the apex distance, both widths, the cut_on plane and a rectangle / rounded mask free, and keep it only when it is
    closer on points neither fit has seen (zm_silver's 57 box lights: mean error 0.353 -> 0.296, 22 better by more than a tenth)."""
    ext = np.maximum(c.bn + c.ben, c.bp + c.bep)
    reach = float(np.linalg.norm(ext) + np.abs(c.boxoff).max())
    R = max(c.R, 1.0)
    cands = []
    for rnd in (0.0, 0.5, 1.0):
        for lb0 in (math.log(50), math.log(2000), math.log(12000)):
            def unpack(x, rnd=rnd):
                return (g0 * x[0], x[1], x[2], x[3], x[4], x[5], x[6], x[7], rnd, math.exp(x[8]), x[9])
            lo = [.05, near * .2, 10, 0, 1e-3, 1e-3, .05, .05, 0.0, 0]
            hi = [20, near * 5, max(R, reach) * 1.5, .98, 3, 3, .97, .97, math.log(16000), max(reach * .5, 1)]
            x0 = np.clip([1, near, max(R, reach * .8), .5, .3, .3, .6, .6, lb0, c.near], np.array(lo) + 1e-6, np.array(hi) - 1e-6)
            try:
                x = least_squares(lambda x: (bo3_spot(P, *unpack(x)) - T) * w / norm, x0, bounds=(lo, hi), max_nfev=80)
            except Exception:          # noqa: BLE001 - a start that does not converge is one candidate fewer
                continue
            cands.append((rms(bo3_spot(P, *unpack(x)), T, w), [float(v) for v in unpack(x)]))
    if not cands:
        return best
    p = min(cands)[1]
    f = bo3_spot if best['kind'] == 'spot' else bo3_omni
    if rms(bo3_spot(Q, *p), TQ, wQ) < rms(f(Q, *best['p']), TQ, wQ):
        return {'kind': 'spot', 'p': p, 'err': None, 'box_prism': True, 'cut': p[10]}
    return best


def signature(d):
    """lights with the same shape share one fit (colour and place do not enter it)"""
    r = lambda v, n=3: tuple(round(float(x), n) for x in (v if isinstance(v, (list, tuple)) else [v]))          # noqa: E731
    s = (d['type'], d['spot'], d['box'], r(d['range'], 2), r(d['virtual_offset']), r(d['fov']), r(d['cos_outer'], 5), r(d['feather']), r(d['size_w'], 2), r(d['size_h'], 2))
    if d['box']:
        s += (r(d['box_axes']), r(d['box_offset'], 2), r(d['box_neg'], 2), r(d['box_pos'], 2), r(d['box_neg_blend'], 2), r(d['box_pos_blend'], 2), r(d['up']), r(d['back']))
    c = CW(d)
    s += (round(c.near, 2),)
    if c.clipped():          # its bounds cut the light: they are part of its shape (seen from the light), so is the way it faces
        s += (r(list(c.mn - c.pos), 1), r(list(c.mx - c.pos), 1), r(d['up']), r(d['back']))
    return s


def keys_of(d, r):
    """the BO3 light keys of a decoded light and its fit"""
    mx = max(max(d['rgb']), 1e-9)
    k = {'_color': ' '.join('%.6g' % to_srgb(max(c, 0.0) / mx) for c in d['rgb'])}
    p = r['p']
    g, Fd, R, far = p[:4]
    k['stops'] = '%.6g' % math.log2(max(mx * g, 1e-6))
    k['falloffdistance'] = '%.5g' % Fd
    # the fit (bo3_spot / bo3_omni) is BO3's inverse-square falloff, which BO3 applies only when ENABLE_FALLOFF is on ("falloffdistance ...
    # Enable_falloff needs to be true for this to take effect", docs_modtools/Lighting_Parameters.pdf p.2). Radiant's default is on, but
    # Treyarch writes it on every light (zm_giant + mp_combine: 852 of 852 lights carry the key, 824 = 1), so it is said, not left to a default
    k['ENABLE_FALLOFF'] = '1'
    k['radius'] = '%.5g' % R
    k['far_edge'] = '%.4g' % far
    k['near_edge'] = '0'
    k['cut_on'] = '%g' % round(r['cut'] if r.get('box_prism') else (r.get('near') or 0.0), 3)          # Cold War's shadow near plane past the light plane (a box: its fitted near face); BO3 cuts the light there too
    if r['kind'] == 'spot':
        tx, ty, ix, iy, rnd, b = p[4:10]
        t = max(tx, ty)
        k['PRIMARY_TYPE'] = 'PRIMARY_SPOT'
        k['fov_outer'] = '%.6g' % min(179, 2 * math.degrees(math.atan(t * (R + b) / R)))
        k['ortho_effect'] = '%.6g' % (min(1.0, (b / (16384 - R)) ** .25) if b > 0 and R < 16384 else 0)          # (a light longer than BO3's own limit has no such value)
        k['roundness'] = '%g' % rnd
        k['superellipse'] = '%.4g %.4g %.4g %.4g' % (ix * tx / t, tx / t, iy * ty / t, ty / t)
    else:
        k['PRIMARY_TYPE'] = 'PRIMARY_OMNI'
    k['PRIMARY_NOSHADOWMAP'] = '1' if d['shadow_mode'] == 1 else '0'          # Cold War shadow mode 1 = this light casts none
    if d['shadow_resolution'] in SHADOW_SCALE:          # the size class of its shadow map
        k['shadowmapScale'] = SHADOW_SCALE[d['shadow_resolution']]
    if d['shadow_update'] in SHADOW_UPDATE:          # drawn once, every frame, or every frame without keeping it
        k['shadowUpdate'] = SHADOW_UPDATE[d['shadow_update']]
    if all(math.isfinite(d[x]) for x in ('shadow_softness', 'size_w', 'size_h', 'fov')):
        k['penumbraRadius'] = '%.3g' % penumbra(d)
    k['volumetric'] = '1' if d['volumetric'] else '0'
    # volumetricIntensityBoost: Treyarch leaves it out on 178 of 191 volumetric lights (zm_giant + mp_combine) and BO3's own default is not
    # known (linear 1 or 0 stops). A boost of 1 (Cold War's neutral value, 1220 of 1267 lights on mp_sm_game_show) is therefore NOT written:
    # BO3's default is then neutral whichever unit it uses. Until 2026-11-28 "0" was written on every light, which is dark if the key is linear.
    # Any other boost is written as stops (log2), the zm_silver choice; the light says so (flag in run()).
    b = d['volumetric_boost']
    if math.isfinite(b) and b > 0 and abs(b - 1) > 1e-6:
        k['volumetricIntensityBoost'] = '%.5g' % math.log2(b)
    k['volumetricSampleCount'] = str(d['volumetric_samples'] or 7)
    k['client_server'] = 'ClientSide'          # every light of the zm_silver port; a light no server script reads
    k['spawnflags'] = str(spawnflags(k))
    return k


def spawnflags(k):
    """Radiant's check boxes of a light, from its keys: 2 = PRIMARY_OMNI, 4 = PRIMARY_SPOT, 16 = PRIMARY_NOSHADOWMAP, 64 = ENABLE_FALLOFF.
    852 of 852 Treyarch lights (zm_giant + mp_combine, map + prefabs) carry spawnflags and every one equals this sum of its keys. cod2map64
    reads the keys, not spawnflags (its key list has no spawnflags): this only keeps Radiant's boxes in step with the keys."""
    f = 2 if k.get('PRIMARY_TYPE') == 'PRIMARY_OMNI' else 4 if k.get('PRIMARY_TYPE') == 'PRIMARY_SPOT' else 0
    f |= 16 if k.get('PRIMARY_NOSHADOWMAP') == '1' else 0
    f |= 64 if k.get('ENABLE_FALLOFF') == '1' else 0
    return f


BULB_ENV = 'CW_LIGHT_BULB'          # opt-in (=1): write Cold War's emitter size as BO3's bulbRadius / bulbLength (SHAPING keys)


def bulb(d):
    """OPT-IN (CW_LIGHT_BULB=1), NOT SEEN IN GAME. Cold War's emitter size -> BO3 bulbRadius / bulbLength -> (keys, flags).
    Cold War: type 2 = sphere, +0xF8 = +0xFC = its radius (the near clamp r0 of 1 / max(d^2, r0^2); mp_sm_vault 108 of 108 have w == h, 0..9 units,
    median 2); type 4 = rectangle, +0xF8 / +0xFC = half width along Back / half height along Right (zm_silver 58 of 58 corners).
    BO3: bulbRadius / bulbLength are Radiant SHAPING keys, default 0.01 (a point); Treyarch uses 0.01 on 741 and 2 on 59 of zm_giant + mp_combine's
    852 lights, and bulbLength 28.5 with bulbRadius 2 on 2 tube lights (mp_combine_light.map). BO3's decoded attenuation (light_review/
    translate_lights.v2.py header: core_patch deferred cs, cod2map64) has no bulb term, so the fitted falloff keys stay valid; what the bulb DOES
    change in BO3 (highlight size, baked probes) is not known: that is why this is opt-in."""
    if (__import__('os').environ.get(BULB_ENV) or '').strip().lower() not in ('1', 'on', 'yes', 'true'):
        return {}, []
    w, h = d['size_w'], d['size_h']
    if not (math.isfinite(w) and math.isfinite(h)) or max(w, h) <= 0.01:
        return {}, []
    if d['type'] == 2:
        return {'bulbRadius': '%.4g' % w}, ([] if w <= 2 else ['bulb (opt-in): sphere radius %g is above every Treyarch light (max 2): REVIEW its highlight in game' % w])
    lo, hi = min(w, h), max(w, h)
    if hi >= 4 * lo:          # a strip (mp_sm_vault: 6 lights of 48 x 1) -> a tube as long as the strip, as thick as it is wide
        return {'bulbRadius': '%.4g' % max(lo, 0.01), 'bulbLength': '%.4g' % (2 * hi)}, [
            'bulb (opt-in): Cold War strip light %g x %g written as a BO3 tube; its long axis is Cold War\'s %s, which BO3 axis bulbLength runs along is NOT KNOWN: REVIEW in Radiant / game' % (2 * w, 2 * h, 'Back' if w >= h else 'Right')]
    r = math.sqrt(4 * w * h / math.pi)          # a sphere of the rectangle's area (the fit's own near distance for type 4)
    return {'bulbRadius': '%.4g' % r}, ['bulb (opt-in): Cold War rectangle %g x %g written as a sphere bulb of the same area (radius %.3g)' % (2 * w, 2 * h, r)]


LOD_ENV = 'CW_LIGHT_LOD'          # opt-in (=1): Cold War's distance fade of a light -> BO3 culling_falloff / culling_cutoff (screen pixels)
LOD_PX = 540 / math.tan(math.radians(39.3) / 2)          # pixels per unit of radius at distance 1: 1080p, 39.3 degrees high (cg_fov 65 at 16:9)
LOD_NEVER = 40000.0          # Cold War writes 50000 on a light that never fades


CULLBOX_ENV = 'CW_LIGHT_CULLBOX'          # opt-in (=1, 2026-12-07 IN-GAME TEST): Cold War's light bounds -> BO3 wldCullMin / wldCullMax


def cullbox(d):
    """(2026-12-07, the user: rectangle lights 'way too wide') Cold War's shader drops every pixel outside a light's own bounds (+0x218 / +0x224,
    world space: CW.inbox). cod2map64 reads two light keys of its own next to radius / fov_outer / ortho_effect: wldCullMin / wldCullMax (no
    Treyarch map uses them). If BO3 clips a light to them, the bounds are carried exactly. NOT KNOWN what BO3 does with them: opt-in only,
    for the in-game test. -> (keys, flags)"""
    if not opt_in(CULLBOX_ENV):
        return {}, []
    c = CW(d)
    if not c.clipped():
        return {}, []
    return ({'wldCullMin': '%.6g %.6g %.6g' % tuple(c.mn), 'wldCullMax': '%.6g %.6g %.6g' % tuple(c.mx)},
            ['TEST (CW_LIGHT_CULLBOX=1): the Cold War bounds written as wldCullMin / wldCullMax; what BO3 does with them is not known yet'])


def opt_in(env):
    return (__import__('os').environ.get(env) or '').strip().lower() in ('1', 'on', 'yes', 'true')


def lod(d, radius):
    """OPT-IN (CW_LIGHT_LOD=1), NOT SEEN IN GAME. Cold War fades a light out between lod_fade_start and lod_fade_start + lod_fade_range
    (+0x204 / +0x200, inches: the live capture's LODFadeStartInches / LODFadeRangeInches; mp_sm_game_show 1500 / 500 on 866 of 1267 lights).
    BO3 fades by the light's radius on screen in pixels at 1080p (Lighting_Parameters.pdf, LOD): culling_falloff = where the fade starts,
    culling_cutoff = where it is gone (Treyarch: 300 / 200 and 25 / 5 most often). The pixels are radius * 540 / (distance * tan(fov / 2)) at
    BO3's default field of view: which field of view BO3 measures with is NOT KNOWN (zoomed weapons, other aspect ratios differ) -> (keys, flags)."""
    if not opt_in(LOD_ENV):
        return {}, []
    s, w = d['lod_fade_start'], d['lod_fade_range']
    if not (math.isfinite(s) and math.isfinite(w)) or s <= 0 or s >= LOD_NEVER or radius <= 0:
        return {}, []
    falloff = LOD_PX * radius / s
    cutoff = LOD_PX * radius / (s + max(w, 1.0))
    return {'culling_falloff': '%.4g' % falloff, 'culling_cutoff': '%.4g' % cutoff}, [
        'LOD (opt-in): Cold War fades it out from %g to %g units away, written as BO3 culling_falloff %.3g / culling_cutoff %.3g pixels (at BO3\'s default field of view): REVIEW in game' % (s, s + w, falloff, cutoff)]


# Cold War record fields that are read but have NO Black Ops 3 key (or none that is known): said in the log, counted per map
NOT_CARRIED = (
    ('emitter size (+0xF8 / +0xFC: sphere radius, rectangle half sizes)', lambda d: max(d['size_w'], d['size_h']) > 0.01 and not opt_in(BULB_ENV),
     'BO3 bulbRadius / bulbLength exist; what they change in BO3 is not known: opt in with CW_LIGHT_BULB=1'),
    ('distance fade (LOD, +0x200 / +0x204)', lambda d: 0 < d['lod_fade_start'] < LOD_NEVER and not opt_in(LOD_ENV),
     'BO3 culls by pixels on screen (culling_falloff / culling_cutoff), the conversion assumes BO3\'s field of view: opt in with CW_LIGHT_LOD=1; without it the light never fades (more lights drawn far away)'),
    ('light bounds (+0x218 / +0x224) that cut the light', lambda d: CW(d).clipped() and not opt_in(CULLBOX_ENV),
     'BO3 has no known per-light clip box (cod2map reads wldCullMin / wldCullMax, meaning not known): the fit takes the cut into account, the light can still reach past it'),
)
# record bytes whose meaning is NOT DECODED; when they differ between the lights of a map, the log says so (they may hold something visible)
UNDECODED = ((0x134, 4, '+0x134 (4 switches)'), (0x140, 4, '+0x140 (flags)'), (0x1F4, 4, '+0x1F4 (a number: 0.5 / 2 / 10 / 60 on mp_sm_game_show)'),
             (0x1E5, 1, '+0x1E5 (volumetric mode)'), (0x290, 12, '+0x290..+0x29B (a switch and two numbers)'), (0x4C, 0x1C, '+0x4C..+0x67 (a position and switches)'))


def cookie_def(d, pictures, made, out, name, prefix='cw_'):
    """The Black Ops 3 light definition for this light's cookie -> (keys to add, flags). pictures: {cookie name: PNG path}; made: {def name: tif
    path relative to the BO3 folder} filled here. The definition is named cw_<cookie> so a cookie the game has under the same name is not replaced.
    Tiling and scrolling are Cold War's own numbers (both games use the same small-tile-and-scroll trick for flicker cookies); a rotation of a
    quarter turn is made in the picture, any other rotation and a rotation over time are said."""
    src = pictures.get(d['cookie'])
    if src is None:
        # no picture, no definition: naming one the package does not bring would be a reference to nothing (Radiant and the linker look for it)
        return {}, ['uses the cookie picture "%s", which the game did NOT GIVE (not in the cache): written WITHOUT its cookie, so it lights as an open light' % d['cookie']]
    flags, tile = [], list(d['cookie_tile'])
    quarter = int(round(d['cookie_rotation'] / (math.pi / 2))) if abs(d['cookie_rotation'] / (math.pi / 2) - round(d['cookie_rotation'] / (math.pi / 2))) < 1e-3 else None
    angle = None
    if quarter is None:          # any other angle: BO3's own key for it (a quarter turn is made in the picture, which needs no key)
        angle = math.degrees(d['cookie_rotation']) % 360
        flags.append('its cookie is turned by %.1f degrees in Cold War: written as def_angle; REVIEW which way it turns in Black Ops 3' % angle)
        quarter = 0
    quarter %= 4
    scroll, offset = list(d['cookie_scroll']), list(d.get('cookie_offset') or (0.0, 0.0))
    if quarter % 2:
        tile.reverse()
    # the picture is turned instead of the light: its scroll and offset turn with it, as the tile does (a half turn: both negated, which holds
    # whichever way Cold War turns; a quarter turn: swapped like the tile, the SIGN of the turned axis is not known, so it is said)
    if quarter == 2:
        scroll, offset = [-x for x in scroll], [-x for x in offset]
    elif quarter % 2:
        scroll.reverse()
        offset.reverse()
        if any(abs(x) > 1e-6 for x in scroll + offset):
            flags.append('its cookie is turned a quarter turn (made in the picture) AND scrolls or is offset: scroll / offset swapped with the tile, which way the turned axis runs is NOT KNOWN: REVIEW the pattern in game')
    spin = math.degrees(d['cookie_rotation_rate']) if abs(d['cookie_rotation_rate']) > 1e-6 else None
    if spin is not None:
        flags.append('its cookie spins in Cold War: written as def_rotation %.4g degrees per second; REVIEW the speed and the way it turns' % spin)
    dn = '%s%s%s' % (prefix, d['cookie'], '_r%d' % (90 * quarter) if quarter else '')
    if dn not in made:
        from PIL import Image
        rel = 'texture_assets\\cold_war\\%s\\lights\\%s.tif' % (name, dn)
        dst = Path(out) / 'bo3' / rel.replace('\\', '/')
        dst.parent.mkdir(parents=True, exist_ok=True)
        im = Image.open(src).convert('RGB')          # 8-bit RGB, as the game's own cookies; alpha is 255 everywhere
        if quarter:
            im = im.rotate(90 * quarter)
        if im.size != (512, 512):          # Black Ops 3 packs every cookie into one 512 x 512 array
            im = im.resize((512, 512), Image.LANCZOS)
        im.save(dst, compression='tiff_adobe_deflate')
        made[dn] = rel
    k = {'def': dn}
    if angle is not None:
        k['def_angle'] = '%.6g' % angle
    if spin is not None:
        k['def_rotation'] = '%.6g' % max(-720.0, min(720.0, spin))
    if any(abs(t - 1) > 1e-6 for t in tile):
        k['def_tile'] = '%.6g %.6g' % tuple(tile)
    if any(abs(s) > 1e-6 for s in scroll):
        k['def_scroll'] = '%.6g %.6g' % tuple(scroll)
    # Cold War's cookie offset (+0x1DC, the live capture's CookieTransform.Offset): where in the picture the light starts. Lights that share a
    # scrolling cookie differ only by it (mp_sm_game_show: 956 marquee bulbs, offsets 0 / 0.2 / 0.25 / 0.5 / -0.5 ...: a CHASE). Without it
    # every bulb blinks at once. BO3's def_offset (Lighting_Parameters.pdf: shifts the tiled texture; Treyarch's flicker lights use it the same
    # way, 0.01 .. 0.2 beside def_tile 0.008 .. 0.12). Until 2026-11-28 it was not read.
    if any(abs(x) > 1e-6 and math.isfinite(x) for x in offset):
        k['def_offset'] = '%.6g %.6g' % tuple(offset)
    return k, flags


def _graph(e, name):
    """a graph of an effect element's text -> (scale, [curve A, curve B]); a curve is [(t, v...)]"""
    m = re.search(r'\t' + name + r' ([\d.eE+-]+)\s*\{(.*?)\n\t\};', e, re.S)
    if not m:
        return None
    curves = re.findall(r'\{\s*([^{}]*?)\s*\}', m.group(2))
    return float(m.group(1)), [[tuple(map(float, ln.split())) for ln in c.strip().splitlines()] for c in curves]


def _sample(curve, t):
    for (t0, *v0), (t1, *v1) in zip(curve, curve[1:]):
        if t0 <= t <= t1:
            f = 0 if t1 == t0 else (t - t0) / (t1 - t0)
            return [a + (b - a) * f for a, b in zip(v0, v1)]
    return list(curve[-1][1:])


def controllers(fx_dir):
    """every world-light controller in the decoded effects of the map (<fx_dir>/*.bocwfx) -> {update id: element text, life ms, loop ms}"""
    out = {}
    for f in sorted(Path(fx_dir).glob('*.bocwfx')) if fx_dir and Path(fx_dir).is_dir() else []:
        for e in re.split(r'\nelement \d+ \{', f.read_text(encoding='utf8', errors='replace'))[1:]:
            m = re.search(r'\tworldLightUpdateId (0x[0-9A-Fa-f]+);', e)
            life, loop = re.search(r'\tlifeSpanMsec (\d+)', e), re.search(r'\tspawnLooping (\d+)', e)
            if m and life and loop and int(m.group(1), 16) not in out:
                out[int(m.group(1), 16)] = dict(text=e, life=max(int(life.group(1)), 1), loop=max(int(loop.group(1)), 1), effect=f.stem)
    return out


def controller_cookie(uid, ctl, made, out, name, width=512, cycles_random=8):
    """the animated cookie of one controller -> keys for the light (def, def_tile, def_scroll, def_offset), colour multiplier, notes; or None.
    The curve is normalised to its peak (the light only dims from its own brightness); a controller with two different curves (a random mix
    per cycle in Cold War) gets 8 cycles, each a seeded mix, so the pattern does not visibly repeat."""
    import random
    gi, gc = _graph(ctl['text'], 'lightIntensityGraph'), _graph(ctl['text'], 'colorGraph')
    if gi is None or len(gi[1]) < 2:
        return None
    scale, (c0, c1) = gi[0], gi[1][:2]
    randomised = c0 != c1
    cycles = cycles_random if randomised else 1
    rnd, vals = random.Random(uid), []
    for _cyc in range(cycles):
        r = rnd.random() if randomised else 0.0
        for x in range(width // cycles):
            t = x / (width // cycles) * ctl['loop'] / ctl['life']          # the controller lives for `life` of each loop; after it the light is itself
            if t > 1.0:
                vals.append(None)
                continue
            a, b = _sample(c0, t)[0], _sample(c1, t)[0]
            vals.append((a + (b - a) * r) * scale)
    peak = max((v for v in vals if v is not None), default=0.0) or 1.0
    vals = [1.0 if v is None else max(0.0, v / peak) for v in vals]
    dn = 'cwctl_%x' % uid
    if dn not in made:
        from PIL import Image
        rel = 'texture_assets\\cold_war\\%s\\lights\\%s.tif' % (name, dn)
        dst = Path(out) / 'bo3' / rel.replace('\\', '/')
        dst.parent.mkdir(parents=True, exist_ok=True)
        img = Image.new('RGB', (len(vals), 512))          # the curve runs along U; the texel is the linear factor written as sRGB
        px = img.load()
        for x, v in enumerate(vals):
            c = int(round(to_srgb(min(1.0, v)) * 255))
            for y in range(512):
                px[x, y] = (c, c, c)
        if img.size != (512, 512):
            img = img.resize((512, 512), Image.NEAREST)
        img.save(dst, compression='tiff_adobe_deflate')
        made[dn] = rel
    tint = [1.0, 1.0, 1.0]
    if gc is not None and gc[1] and len(gc[1][0][0]) >= 4:
        rgb = _sample(gc[1][0], 0.0)[:3]
        m = max(rgb) or 1.0
        tint = [max(0.0, c) / m for c in rgb]
    keys = {'def': dn, 'def_tile': '0.002 0.002', 'def_scroll': '%g 0' % round(1.0 / (cycles * ctl['loop'] / 1000.0), 6), 'def_offset': '0 0'}
    return keys, tint, dict(period_ms=ctl['loop'], controller_life_ms=ctl['life'], randomised=randomised, min_factor=round(min(vals), 4), effect=ctl['effect'])


def _controller_curve(uid, ctl, cycles_random=8):
    """the controller's brightness at time t (seconds) -> 0..1 of its peak, and how long its pattern takes to repeat (s)"""
    import random
    gi = _graph(ctl['text'], 'lightIntensityGraph')
    if gi is None or len(gi[1]) < 2:
        return None, None
    scale, (c0, c1) = gi[0], gi[1][:2]
    randomised = c0 != c1
    cycles = cycles_random if randomised else 1
    rnd = random.Random(uid)
    mix = [rnd.random() if randomised else 0.0 for _ in range(cycles)]
    loop, life = ctl['loop'] / 1000.0, ctl['life'] / 1000.0
    peak = max(max(abs(p[1]) for p in c0), max(abs(p[1]) for p in c1)) * scale or 1.0

    def f(t):
        n = int(t // loop) % cycles
        tau = (t % loop) / life
        if tau > 1.0:
            return 1.0          # after its life the light is itself
        a, b = _sample(c0, tau)[0], _sample(c1, tau)[0]
        return max(0.0, (a + (b - a) * mix[n]) * scale / peak)
    return f, cycles * loop


def merged_cookie(d, ctl, pictures, made, out, name, width=512, cap=60.0):
    """A light whose own cookie is a flicker (Cold War tiles it to a point, < 0.05, and scrolls it) and which a controller animates too:
    both only change its brightness over time, so they are one curve: the cookie picture sampled where its scroll puts the point, times the
    controller. Written as one scrolling cookie over the time both repeat in (at most `cap` s). -> (keys, tint, info) or None."""
    tile, scroll = d['cookie_tile'], d['cookie_scroll']
    src = pictures.get(d['cookie'])
    if src is None or max(abs(x) for x in tile) > 0.05 or not any(abs(s) > 1e-6 for s in scroll):
        return None
    f, ctl_period = _controller_curve(d['controller'], ctl)
    if f is None:
        return None
    from fractions import Fraction
    from math import lcm
    import numpy as np
    from PIL import Image
    periods = [Fraction(1 / abs(s)).limit_denominator(1000) for s in scroll if abs(s) > 1e-6] + [Fraction(ctl_period).limit_denominator(1000)]
    num = lcm(*[p.numerator for p in periods])
    den = math.gcd(*[p.denominator for p in periods])
    T = float(Fraction(num, den))
    seam = T > cap
    if seam:
        T = cap
    img = np.asarray(Image.open(src).convert('L'), dtype=np.float64) / 255.0
    lin = np.where(img <= 0.04045, img / 12.92, ((img + 0.055) / 1.055) ** 2.4)
    h, w = lin.shape
    ts = (np.arange(width) + 0.5) / width * T
    off = d.get('cookie_offset') or (0.0, 0.0)          # where the point starts (bulbs of one chase differ only by it)
    u = (off[0] + d['cookie_scroll'][0] * ts) % 1.0
    v = (off[1] + d['cookie_scroll'][1] * ts) % 1.0
    vals = lin[(v * h).astype(int) % h, (u * w).astype(int) % w] * np.array([f(t) for t in ts])
    vals = vals / (vals.max() or 1.0)
    dn = 'cwctl_%x_%s' % (d['controller'], d['cookie'])
    if any(abs(x) > 1e-6 for x in off):          # another start point is another curve: a picture of its own
        dn += '_o%s' % '_'.join(('%g' % round(x, 4)).replace('-', 'm').replace('.', 'p') for x in off)
    if dn not in made:
        rel = 'texture_assets\\cold_war\\%s\\lights\\%s.tif' % (name, dn)
        dst = Path(out) / 'bo3' / rel.replace('\\', '/')
        dst.parent.mkdir(parents=True, exist_ok=True)
        row = np.array([int(round(to_srgb(min(1.0, x)) * 255)) for x in vals], dtype=np.uint8)
        Image.fromarray(np.repeat(row[None, :], 512, axis=0)).convert('RGB').save(dst, compression='tiff_adobe_deflate')
        made[dn] = rel
    per_cycle = width / T * (ctl['loop'] / 1000.0)
    note = 'repeats every %.3g s (the flicker path and the controller together%s); %.1f samples per controller cycle%s; NOT SEEN IN GAME' % (
        T, ', cut at %g s: a small jump once per loop' % cap if seam else '', per_cycle, ' (a fast controller is coarse here)' if per_cycle < 8 else '')
    keys = {'def': dn, 'def_tile': '0.002 0.002', 'def_scroll': '%g 0' % round(1.0 / T, 6), 'def_offset': '0 0'}
    tint = [1.0, 1.0, 1.0]
    gc = _graph(ctl['text'], 'colorGraph')
    if gc is not None and gc[1] and len(gc[1][0][0]) >= 4:
        rgb = _sample(gc[1][0], 0.0)[:3]
        m = max(rgb) or 1.0
        tint = [max(0.0, c) / m for c in rgb]
    return keys, tint, dict(period_s=round(T, 4), samples_per_controller_cycle=round(per_cycle, 2), cookie=d['cookie'], note=note)


def sub_layer(first, groups, state_mask, seen):
    """the layer of a light or an effect under its kind: its script group (the first by name; a thing in several groups is in one layer), or
    the lighting / effect states it is on in. `seen` collects the sub-layers so they can be declared."""
    if first in ('exploder', 'exploder (unnamed group)', 'cutscene', 'aether_state') and groups:
        sub = '%s/%s' % (first, groups[0])
    elif first in ('lighting_state', 'fx_state'):
        sub = '%s/on in state %s' % (first, ' '.join(str(k + 1) for k in range(4) if (state_mask >> k) & 1) or 'none')
    else:
        return first
    seen.add(sub)
    return sub


def write_cookie_gdt(made, out, name, file=None):
    """the light definitions of the cookies -> the .gdt (or None when there is none)"""
    if not made:
        return None
    gdt = Path(out) / 'bo3' / 'source_data' / (file or '%s_cw_lights.gdt' % name)
    gdt.parent.mkdir(parents=True, exist_ok=True)
    body = ''.join('\t"%s" ( "light.gdf" )\n\t{\n\t\t"cookieImage" "%s"\n\t}\n' % (dn, rel.replace('\\', '\\\\')) for dn, rel in sorted(made.items()))
    gdt.write_text('{\n' + body + '}\n', encoding='utf8', newline='\r\n')
    return gdt


def _fit_job(d):
    return fit(d)


def read_capture(path):
    """-> (map name, [record bytes], [exploder dict])"""
    j = json.loads(Path(path).read_text(encoding='utf8'))
    if isinstance(j, list):          # lights_decoded.json of the research
        return Path(path).stem, [bytes.fromhex(l['RawRecordHex']) for l in j], []
    return j.get('map') or Path(path).stem, [bytes.fromhex(h) for h in j['records']], j.get('exploders') or j.get('light_exploders') or []


_GROUP_NAMES = None


def known_group_names():
    """{63-bit hash hex: name} of rules/cw_group_names.json (tools/build_group_names.py): names checked against Cold War's own hash"""
    global _GROUP_NAMES
    if _GROUP_NAMES is None:
        try:
            _GROUP_NAMES = json.loads((Path(__file__).resolve().parents[1] / 'rules' / 'cw_group_names.json').read_text(encoding='utf8'))['names']
        except (OSError, ValueError, KeyError):
            _GROUP_NAMES = {}
    return _GROUP_NAMES


def exploder_name(e):
    """the group's name: as captured, else from the shipped list of hash-checked names, else cw_exploder_<hash>"""
    if e.get('name'):
        return e['name']
    h = str(e.get('hash') or '0x0')
    try:
        known = known_group_names().get('%016x' % (int(h, 16) & ((1 << 63) - 1)))
    except ValueError:
        known = None
    return known or 'cw_exploder_' + h[2:]


def run(o, say=print):
    """lights CAPTURE.json [--exploders FILE] --out FOLDER [--name NAME] [--jobs N]"""
    say('EXPERIMENTAL: lights. The values are fitted to Cold War\'s own falloff; what a script switches is written switched off.')
    name, records, exploders = read_capture(o.capture)
    if getattr(o, 'exploders', None):
        ex = json.loads(Path(o.exploders).read_text(encoding='utf8'))
        exploders = ex.get('light_exploders') or ex.get('exploders') or []
    name = getattr(o, 'name', None) or name
    out = Path(o.out)
    out.mkdir(parents=True, exist_ok=True)
    lights = [decode(r) for r in records]
    member = collections.defaultdict(list)
    for e in exploders:
        for m in e.get('members') or []:
            member[int(m['light'])].append((exploder_name(e), m))
    try:
        found = bool(json.loads(Path(o.capture).read_text(encoding='utf8')).get('exploders_found'))
    except (ValueError, AttributeError, OSError):
        found = False
    if not exploders and found:
        say('This map has no light groups that scripts switch (its table of them is empty): every light is simply on.')
    elif not exploders:
        say('!! NO EXPLODER TABLE was given: every light is written as if nothing switches it. Lights a script switches will all be on at once.')
    sigs = {}
    for i, d in enumerate(lights):
        sigs.setdefault(signature(d), []).append(i)
    todo = [(s, lights[ix[0]]) for s, ix in sigs.items() if lights[ix[0]]['type'] in (2, 4)]
    say('%d lights, %d different shapes to fit' % (len(lights), len(todo)))
    fits = {}
    # CWBO3_LIGHT_JOBS: how many fits run at once (1 while the user compiles / links; the same kind of setting as CWBO3_IMAGE_JOBS)
    import os
    jobs = int(getattr(o, 'jobs', 0) or 0) or int(os.environ.get('CWBO3_LIGHT_JOBS') or 0) or 8
    if jobs > 1 and len(todo) > 8:
        from concurrent.futures import ProcessPoolExecutor
        try:
            with ProcessPoolExecutor(jobs) as ex:
                for (s, _), r in zip(todo, ex.map(_fit_job, [d for _, d in todo], chunksize=2)):
                    fits[s] = r
        except Exception as e:          # noqa: BLE001 - (2026-12-02, mp_miami) a helper could not start: "the paging file is too small" (Cold War held 12.5 GB)
            say('!! the light fits could not run in parallel (%s: %s - usually too little memory): the %d left are fitted one after another, which is slower'
                % (type(e).__name__, str(e)[:160], len(todo) - len(fits)))
            for s, d in todo:
                if s not in fits:
                    fits[s] = fit(d)
    else:
        for s, d in todo:
            fits[s] = fit(d)
    pictures, cookie_made, cookies_with, cookies_without = {}, {}, set(), set()
    cdir = Path(o.cookies) if getattr(o, 'cookies', None) else None
    if cdir is not None and cdir.is_dir():
        pictures = {f.stem: f for f in cdir.glob('*.png')}
    ctls = controllers(getattr(o, 'effects', None))          # the map's world-light controllers, when its effects were decoded
    animated, anim_missing, anim_has_cookie = collections.Counter(), set(), 0
    merged_n = 0
    layers = ['world', 'lighting_state', 'exploder', 'exploder (unnamed group)', 'cutscene', 'controller']
    sub_layers = set()
    lines = ['iwmap 4', '"000_Global" flags  active'] + ['"000_Global/%s lights %s" flags  expanded' % (name, x) for x in layers] + ['// entity 0', '{', '"classname" "worldspawn"', '}']
    rows, n, counts, groups_used, not_yet = [], 1, collections.Counter(), collections.Counter(), []
    preview, n_pv = [], 1          # lights only a cutscene or an unnamed group switches on: exported in a prefab of their own, NOT placed by the map
    aether_used = collections.Counter()
    not_carried = collections.Counter()
    for i, d in enumerate(lights):
        first, kinds, live = control(d, [g for g, _ in member.get(i, [])])
        row = dict(light=i, control=kinds, groups=[g for g, _ in member.get(i, [])], type=d['type'], spot=d['spot'], box=d['box'], cookie=d['cookie'], controller=d['controller'],
                   state_mask=d['state_mask'], origin=d['origin'])
        rows.append(row)
        r = fits.get(signature(d))
        if d['type'] not in (2, 4) or r is None:
            row.update(written=False, why='light type %d is not known' % d['type'] if d['type'] not in (2, 4) else 'no Black Ops 3 light could be fitted to it')
            counts['not written'] += 1
            continue
        k = keys_of(d, r)
        row.update(written=True, fit_error=round(r['err'], 4), energy=round(r['energy'], 4), keys=k)
        flags = []
        bk, bflags = bulb(d)
        k.update(bk)
        flags += bflags
        ck, cflags = cullbox(d)
        k.update(ck)
        flags += cflags
        lk, lflags = lod(d, float(k['radius']))
        k.update(lk)
        flags += lflags
        if 'volumetricIntensityBoost' in k and d['volumetric']:
            flags.append('volumetric boost %g in Cold War written as volumetricIntensityBoost %s (stops); whether BO3 reads this key as stops or as a factor is NOT KNOWN: REVIEW its light shafts' % (d['volumetric_boost'], k['volumetricIntensityBoost']))
        for what, test, _why in NOT_CARRIED:
            if test(d):
                not_carried[what] += 1
        if d['type'] == 4:
            flags.append('a rectangle light in Cold War: Black Ops 3 has none, a spot light fitted to it is written')
        if d['spot'] and not d['box'] and r['kind'] == 'omni':
            flags.append('a Cold War spot of %.0f degrees (wider than any BO3 spot) written as an OMNI, the closer fit; its dark cone of %.0f degrees '
                         'is not carried' % (CW(d).fov, max(0.0, 360 - CW(d).fov)))
            counts['wide spot -> omni'] += 1
        if r['kind'] == 'spot' and float(k['fov_outer']) > 144:
            # BO3: "Lights larger than 120 degrees tend to suffer from artifacts and low-res shadows" (Lighting_Parameters.pdf p.2); the widest
            # Treyarch spot in zm_giant + mp_combine is 144 (533 spots). mp_sm_vault 2026-11-27: lights fitted up to 172
            flags.append('fov_outer %s is wider than any Treyarch spot (max 144; BO3 warns of artifacts and low-res shadows above 120): REVIEW its shadow in game' % k['fov_outer'])
        if d['box']:
            flags.append('limited to a box in Cold War: %s; REVIEW its edges in Radiant' % ('a near-parallel spot (ortho_effect) stands in for the box' if r.get('box_prism') else 'the fitted cone / range stands in for the box'))
        if d['cookie']:
            ck, cflags = cookie_def(d, pictures, cookie_made, out, name)
            if ck:          # a cookie that could be made (its picture is there)
                ck.setdefault('def_tile', '%.6g %.6g' % tuple(d['cookie_tile']) if all(math.isfinite(x) and x > 0 for x in d['cookie_tile']) else '1 1')
                ck.update(animmode='loop', animscale='1')          # a light with a cookie of its own plays it (every such light of the zm_silver port)
            k.update(ck)
            flags += cflags
            (cookies_with if d['cookie'] in pictures else cookies_without).add(d['cookie'])
        if first == 'exploder' and all(g.startswith('cw_exploder_') for g in live):          # only groups whose name is not known switch it
            first = 'exploder (unnamed group)'
            flags.append('only groups whose name could not be spelled switch it: in a layer of its own, written dark like every switched light (light_groups.txt lists each such group by its number)')
        if d['shadow_mode'] != 1 and d['shadow_update'] not in SHADOW_UPDATE:
            flags.append('how often its shadow is redrawn (Cold War value %d) is NOT KNOWN YET: left at the Black Ops 3 default' % d['shadow_update'])
        if d['shadow_mode'] != 1 and d['shadow_resolution'] not in SHADOW_SCALE:
            flags.append('the size class of its shadow map (Cold War value %d) is NOT KNOWN YET: left at the Black Ops 3 default' % d['shadow_resolution'])
        if d['controller']:
            ctl = ctls.get(d['controller'])
            res = controller_cookie(d['controller'], ctl, cookie_made, out, name) if ctl is not None and 'def' not in k else None
            if res is not None:          # the animation as a scrolling cookie (a light has one cookie: only when it has none of its own)
                ck, tint, info = res
                k.update(ck)
                if tint != [1.0, 1.0, 1.0]:
                    col = [float(x) * t for x, t in zip(k['_color'].split(), tint)]
                    mcol = max(col) or 1.0
                    k['_color'] = ' '.join('%.6g' % (x / mcol) for x in col)
                animated[ck['def']] += 1
                row['animation'] = info
            elif ctl is not None and 'def' in k:
                merged = merged_cookie(d, ctl, pictures, cookie_made, out, name)
                if merged:          # its own cookie is a flicker (a point of the picture, scrolled): both animations in one scrolling cookie
                    ck, tint, info = merged
                    for x in ('def_rotation', 'def_angle'):
                        k.pop(x, None)
                    k.update(ck)
                    if tint != [1.0, 1.0, 1.0]:
                        col = [float(x) * t for x, t in zip(k['_color'].split(), tint)]
                        mcol = max(col) or 1.0
                        k['_color'] = ' '.join('%.6g' % (x / mcol) for x in col)
                    animated[ck['def']] += 1
                    merged_n += 1
                    row['animation'] = info
                    flags.append('its own flicker cookie and the controller 0x%x are ONE cookie: %s' % (d['controller'], info['note']))
                else:
                    anim_has_cookie += 1
                    flags.append('Cold War animates it (controller 0x%x) AND it has a cookie of its own that is a picture, not a flicker: a Black Ops 3 light has one cookie, so its own cookie is kept and the animation is NOT carried' % d['controller'])
            else:
                anim_missing.add(d['controller'])
                flags.append('animated by effect controller 0x%x, which is not among the decoded effects of this map: NOT EXPORTABLE, written with its resting values' % d['controller'])
        if r['err'] > 0.5:
            flags.append('REVIEW: the fitted light differs from the Cold War light by %.0f%% (rms)' % (100 * r['err']))
        row['flags'] = flags
        to_pv = first in PREVIEW_KINDS
        ent = ['// entity %d' % (n_pv if to_pv else n), '{', 'guid "{%s}"' % str(uuid.uuid5(uuid.NAMESPACE_URL, '%s/light/%d' % (name, i))).upper(), 'layer "000_Global/%s lights %s"' % (name, sub_layer(first, sorted(g for g, _ in member.get(i, [])), d['state_mask'], sub_layers)),
               '"classname" "light"', '"origin" "%s"' % ' '.join('%.6g' % x for x in d['origin']), '"angles" "%s"' % ' '.join('%.6g' % x for x in angles(d))]
        ent += ['"%s" "%s"' % kv for kv in sorted(k.items())]
        smask = d['state_mask'] & AETHER_MASK if first == 'aether_state' else d['state_mask']
        for s in range(4):
            ent.append('"lightingstate%d" "%d"' % (s + 1, (smask >> s) & 1))
        if first == 'aether_state':
            for g, _ in member.get(i, []):
                aether_used[g] += 1
        elif live:
            mem = list(member[i])
            ent += ['"exploderDisabled" "1"', '"exploderFade" "1"', '"exploder_count" "%d"' % len(mem)]
            for q, (g, m) in enumerate(mem):
                ent.append('"exploder_index_%d" "ver=2 don=%d doff=%d fin=%d fout=%d off=%d name=%s"' % (q, m.get('don', 0), m.get('doff', 0), m.get('fin', 0), m.get('fout', 0), m.get('kind', 0), g))
                groups_used[g] += 1
        ent += ['"cw_light_index" "%d"' % i, '"cw_control" "%s"' % '+'.join(kinds), '}']
        if to_pv:
            preview += ent
            n_pv += 1
            row['prefab'] = 'preview'
        else:
            lines += ent
        n += 1
        counts[first] += 1
    at = lines.index('// entity 0')          # one layer per script group / set of lighting states, under its kind
    lines[at:at] = ['"000_Global/%s lights %s" flags  expanded' % (name, x) for x in sorted(sub_layers)]
    prefab = out / 'bo3' / 'map_source' / '_prefabs' / name / ('%s_cw_lights.map' % name)
    prefab.parent.mkdir(parents=True, exist_ok=True)
    ptext, cookie_gone, cookie_before = cap_spot_cookies('\n'.join(lines) + '\n')          # (2026-12-07) Radiant's 256 spot-cookie limit
    prefab.write_text(ptext, encoding='utf8', newline='\n')
    if cookie_gone:
        (out / 'lights_cookie_limit.txt').write_text(cookie_limit_report(cookie_gone, cookie_before), encoding='utf8')
        say('   !! %d spot lights with a cookie (Radiant takes %d): the %d least important keep their light WITHOUT the cookie (lights_cookie_limit.txt)'
            % (cookie_before, COOKIE_SPOT_LIMIT, len(cookie_gone)))
    preview_prefab = None
    if preview:          # same header and layers; the map's prefab does not place it: add it in Radiant to see or use these lights
        at0 = lines.index('// entity 0')
        preview_prefab = prefab.with_name('%s_cw_lights_preview.map' % name)
        preview_prefab.write_text('\n'.join(lines[:at0 + 4] + preview) + '\n', encoding='utf8', newline='\n')
        say('   %d lights only a cutscene or an unnamed group switches on: in their own prefab %s (exported, NOT placed in the map: add it in Radiant)' % (
            n_pv - 1, preview_prefab.name))
    cut =sorted({g for i in member for g, _ in member[i] if g.startswith(CUT_PREFIX)})
    text = ['Light groups of %s that a SCRIPT switches (Cold War: exploder::exploder / stop_exploder / kill_exploder).' % name, '',
            'Every light of these groups is written with exploderDisabled: it is DARK until a script plays its group.',
            'Which group plays when is in the map\'s game script and is NOT in the map data: it cannot be exported.',
            'To see a group, put its line in your map script (after the map has started); groups whose names say the opposite', '(on / off, powered / unpowered, normal / dark aether) are meant to be played one at a time.', '',
            '#using scripts\\shared\\exploder_shared;', '']
    text += ['    exploder::exploder( "%s" );          // %d lights' % (g, c) for g, c in sorted(groups_used.items()) if not g.startswith(CUT_PREFIX + ('cw_exploder_',))]
    if aether_used:
        text += ['', 'Dark Aether groups: their lights are NOT exploders, they are on in lighting states 2 and 3 only (layer "%s lights aether_state").' % name,
                 'Cold War switches them with set_lighting_state( 1 ); in Black Ops 3 the same line turns them on:', '',
                 '    level util::set_lighting_state( 1 );          // Dark Aether on (0 = back to normal)', '']
        text += ['    // %s          %d lights' % (g, c) for g, c in sorted(aether_used.items())]
    if cut:
        text += ['', 'Cutscene groups (their lights are in the layer "%s lights cutscene", dark like the others):' % name]
        text += ['    exploder::exploder( "%s" );          // %d lights' % (g, groups_used.get(g, 0)) for g in cut]
    nameless = sorted(g for g in groups_used if g.startswith('cw_exploder_'))
    if nameless:          # the game holds these names only as a number: each is described by what it switches, so it can be found in Radiant
        text += ['', 'Groups whose NAME IS NOT IN THE GAME (only its number is; no script text or name list spells it). What each one switches:']
        for g in nameless:
            mem_l = [(i_, m_) for i_ in member for g_, m_ in member[i_] if g_ == g]
            pts = np.array([lights[i_]['origin'] for i_, _ in mem_l], float)
            fades = sorted({(m_.get('don', 0), m_.get('doff', 0), m_.get('fin', 0), m_.get('fout', 0)) for _, m_ in mem_l})
            others = sorted({g_ for i_, _ in mem_l for g_, _m in member[i_] if g_ != g})
            text += ['    exploder::exploder( "%s" );          // %d lights (Cold War light numbers %s)' % (g, len(mem_l), ', '.join(str(i_) for i_, _ in mem_l[:12]) + (' ...' if len(mem_l) > 12 else '')),
                     '        where: centre %s, spread %s units' % (' '.join('%.0f' % x for x in pts.mean(0)), ' x '.join('%.0f' % x for x in (pts.max(0) - pts.min(0)))),
                     '        delays (on, off, fade in, fade out, in ms): %s' % '; '.join('%d %d %d %d' % f_ for f_ in fades[:4]),
                     '        its lights are also in: %s' % (', '.join(others[:6]) if others else 'no other group')]
    if groups_used or aether_used or cut:
        (out / 'light_groups.txt').write_text('\n'.join(text) + '\n', encoding='utf8')
    elif (out / 'light_groups.txt').is_file():          # a map without script groups gets no file of empty headers (mp_sm_amsterdam 2026-11-27)
        (out / 'light_groups.txt').unlink()
    cookie_gdt = write_cookie_gdt(cookie_made, out, name)
    if cookie_made:
        say('   cookies: %d light definitions with Cold War\'s own pictures (%s) -> %s' % (len(cookie_made), ', '.join(sorted(cookie_made)[:8]) + (' ...' if len(cookie_made) > 8 else ''), cookie_gdt))
    if cookies_without:
        nl = sum(1 for d_ in lights if d_['cookie'] in cookies_without)
        not_yet.append(dict(what='%d cookie pictures (%d lights)' % (len(cookies_without), nl),
                            why='the game did not give these pictures, so those lights are written WITHOUT their cookie (they light as open lights; '
                                'naming a cookie the package does not bring would break in Radiant): ' + ', '.join(sorted(cookies_without)[:12])))
    if animated:
        say('   animated lights: %d lights flicker / pulse as in Cold War, through %d scrolling cookies' % (sum(animated.values()), len(animated)))
    if merged_n:
        say('   %d lights with a flicker cookie of their own AND a controller: both in one scrolling cookie (not seen in game yet)' % merged_n)
    if anim_has_cookie:
        not_yet.append(dict(what='the animation of %d lights that also have a cookie of their own' % anim_has_cookie, why='a Black Ops 3 light has one cookie: their own cookie is kept, the animation is left out'))
    if anim_missing:
        nmiss = sum(1 for d in lights if d['controller'] in anim_missing)
        not_yet.append(dict(what='the animation of %d lights (%d controllers)' % (nmiss, len(anim_missing)),
                            why='their controllers are not among the decoded effects of this map (%s): written with their resting values' % ('no effects were decoded: load the map and export again' if not ctls else 'they belong to effects the map does not place')))
    if groups_used:
        not_yet.append(dict(what='when each of the %d light groups plays' % len(groups_used), why='it is in the game script, not in the map data (light_groups.txt has a line per group)'))
    for what, _test, why in NOT_CARRIED:
        if not_carried.get(what):
            not_yet.append(dict(what='%s of %d lights' % (what, not_carried[what]), why=why))
    varies = []
    for o_, n_, label in UNDECODED:
        vals = collections.Counter(bytes(r_[o_:o_ + n_]) for r_ in records if len(r_) >= o_ + n_)
        if len(vals) > 1:
            varies.append('%s: %d different values, the most common on %d of %d lights' % (label, len(vals), vals.most_common(1)[0][1], len(records)))
    if varies:
        not_yet.append(dict(what='record fields whose meaning is NOT DECODED (%d differ between the lights of this map)' % len(varies),
                            why='not written; they may change how a light looks: ' + '; '.join(varies)))
    offs = sum(1 for r_ in rows if 'def_offset' in (r_.get('keys') or {}))
    if offs:
        say('   cookie offsets: %d lights start their cookie elsewhere in the picture (def_offset; chase / marquee lights): carried' % offs)
    errs = [r_['fit_error'] for r_ in rows if r_.get('written')]
    report = dict(schema='cw-bo3-lights-v1', experimental=True, map=name, lights=len(lights), written=n - 1, by_control=dict(counts), groups=dict(groups_used), aether_groups=dict(aether_used), cutscene_groups=cut,
                  fit_error_median=float(np.median(errs)) if errs else None, fit_error_over_half=sum(1 for e in errs if e > 0.5), animated=dict(animated), cookie_definitions=cookie_made, cookie_gdt=str(cookie_gdt) if cookie_gdt else None, not_exportable_yet=not_yet, rows=rows, prefab=str(prefab),
                  preview_prefab=str(preview_prefab) if preview_prefab else None, preview_lights=n_pv - 1)
    (out / 'lights_report.json').write_text(json.dumps(report, indent=1), encoding='utf8')
    say('lights: %d of %d written  ->  %s' % (n - 1, len(lights), prefab))
    for kname in ('world', 'lighting_state', 'exploder', 'exploder (unnamed group)', 'cutscene', 'controller', 'not written'):
        if counts.get(kname):
            say('   %-22s %d' % (kname, counts[kname]))
    for x in not_yet:
        say('   NOT EXPORTABLE YET: %s: %s' % (x['what'], x['why']))
    return 0
