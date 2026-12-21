"""Effects that a scene's Cold War animation carries on a bone -> Black Ops 3 effects that move the same way. EXPERIMENTAL (2026-12-07).

Why: on mp_sm_central (ICBM) each warning beacon throws a red or cyan beam that sweeps the wall it hangs on, and a lens flare turns with it.
Neither the map's 77 lights nor its placed effects make it (the 8 bulb lights stop at 2.25 units: checked offline and live, unchanged while
the beacons spin). The beam is an EFFECT the beacon's spin clip attaches to the reflector bone: the xanim's +0x48 list (cwxanim.read 'fx'):
    red beacon   fx 33f0f8b8a589d969 (looping spot light, red 1 0.106 0, 90 degrees, reach 150) + fx 6aa87d3b80ab2591 (lens flare)
    blue beacon  fx 2cf420999682396b (the same spot, cyan 0 0.635 0.996, ribbed diffuser cookie) + fx 3834a54fa8104d39 (lens flare)
The effects themselves are decoded into the package by the effects step (share/raw/fx/cold_war/<map>/fx_<hash>.efx).

Black Ops 3 cannot attach an effect to a bone of a siege model. What it can do (Treyarch's own spinning warning light,
share/raw/fx/dlc3/mp_cryogen/fx_light_spin_warning_yellow.efx): an effect whose element lives several turns and turns at a fixed rate
(angleVelYaw). So, for every attached effect:
  - the bone turns at a steady rate about its own Z (the beacon: 360 degrees in 38 frames at 30 a second, about the beacon's axis):
    a copy of the decoded effect, fx_<hash>_spin<ms>.efx, whose loop is <ms> (a whole number of turns that is a whole number of
    milliseconds: 3 turns = 3800 ms for the beacon), placed at the bone with the bone's own axes at the clip's first frame (effect X = the
    bone's X, where Cold War points the effect; effect Z = the turn axis) and delay 0, so it starts at map load with the siege animation.
    Every element of the effect is cut into SLICES of SLICE_DEG (45) degrees: slice k is born at d_k ms into the loop (spawnDelayMsec),
    lives until the next one is born, starts at the angle the turn has at d_k (spawnAngleYaw) and turns at the clip's rate (angleVelYaw);
    every slice re-spawns every <ms>. (2026-12-07, in game on mp_icbm: ONE element living the whole 3800 ms with angleVelYaw -284 turned
    "for a split second, stopped, then reset after being almost frozen for a couple seconds": BO3 does not turn one effect element through
    whole turns. Short slices never ask for more than SLICE_DEG.)
  - any other motion (a camera's pan, a swing) or a scene placed still: the decoded effect placed still at the bone's first pose, said.
Every attached effect is counted in the ledger (spinning / still / not made, with the reason): none is dropped silently.
UNVERIFIED in game (2026-12-07): the sign of BO3's angleVelYaw (SPIN_SIGN: +1 = counter-clockwise seen from the effect's +Z, the right-hand
rule) and whether the beam starts in step with the reflector. If the beam turns the wrong way, SPIN_SIGN is the one value to flip.
"""
import json
import math
import re
import struct
from pathlib import Path

import numpy as np

M63 = 0x7FFFFFFFFFFFFFFF
M60 = (1 << 60) - 1
SPIN_SIGN = 1.0          # BO3 angleVelYaw > 0 = counter-clockwise about the effect's +Z (right-hand rule): UNVERIFIED, see the docstring
AXIS_TOL = 0.999          # |cos| between each frame's turn axis and the first one
RATE_TOL_DEG = 1.0          # largest gap between the turned angle and a steady turn, degrees
MAX_TURNS = 40          # whole turns tried for an element life that is a whole number of milliseconds
SLICE_DEG = 45.0          # largest turn one effect element is asked for (see the docstring: BO3 stops one element turning far)
FX_LAYER = '000_Global/%s scenes'


def _qmul(a, b):
    ax, ay, az, aw = a
    bx, by, bz, bw = b
    return np.array([aw * bx + ax * bw + ay * bz - az * by, aw * by - ax * bz + ay * bw + az * bx,
                     aw * bz + ax * by - ay * bx + az * bw, aw * bw - ax * bx - ay * by - az * bz])


def _qrot(q, v):
    x, y, z, w = q
    u = np.array([x, y, z])
    v = np.asarray(v, float)
    return v + 2 * np.cross(u, np.cross(u, v) + w * v)


def spin_of(P, Q, i, frames, rate):
    """the motion of bone i over a clip (positions P (F,N,3), model-space rotations Q (F,N,4), frames 0..frames)
    -> dict(kind='spin', axis (model space, unit), deg_per_s about axis (> 0), turns) | dict(kind='still') | dict(kind='other', why)"""
    q0 = Q[0, i]
    inv0 = q0 * np.array([-1, -1, -1, 1.0])
    moved = float(np.abs(P[:, i] - P[0, i]).max())
    angles, axes = [], []
    for f in range(Q.shape[0]):
        r = _qmul(Q[f, i], inv0)
        if r[3] < 0:
            r = -r
        s = float(np.linalg.norm(r[:3]))
        angles.append(2 * math.degrees(math.atan2(s, r[3])))
        axes.append(r[:3] / s if s > 1e-9 else None)
    if max(angles) < 0.05 and moved < 0.01:
        return dict(kind='still')
    if moved > 0.01:
        return dict(kind='other', why='the bone moves %.3g units' % moved)
    ref = next((a for a, g in zip(axes, angles) if a is not None and g > 1.0), None)
    if ref is None:
        return dict(kind='other', why='the bone turns less than a degree')
    signed = []
    for a, g in zip(axes, angles):
        if a is None or g < 1e-6:
            signed.append(0.0)
            continue
        c = float(np.dot(a, ref))
        if abs(c) < AXIS_TOL and 1.0 < g < 359.0:
            return dict(kind='other', why='the turn axis changes during the clip')
        signed.append(g if c > 0 else -g)
    # unwrap: the angle about ref grows steadily (a spin) -> 0 .. 360 * turns
    un = [0.0]
    for a in signed[1:]:
        d = (a - un[-1] + 180.0) % 360.0 - 180.0
        un.append(un[-1] + d)
    un = np.array(un)
    if abs(un[-1]) < 1.0:
        return dict(kind='other', why='the bone turns back and forth (a pan or swing), not round')
    steady = np.linspace(0, un[-1], len(un))
    if float(np.abs(un - steady).max()) > RATE_TOL_DEG:
        return dict(kind='other', why='the bone does not turn at a steady rate (off by %.1f degrees)' % float(np.abs(un - steady).max()))
    seconds = frames / rate if rate else 0.0
    if seconds <= 0:
        return dict(kind='other', why='the clip has no length')
    sgn = 1.0 if un[-1] > 0 else -1.0
    return dict(kind='spin', axis=ref * sgn, deg_per_s=abs(un[-1]) / seconds, turns=abs(un[-1]) / 360.0, clip_ms=seconds * 1000.0)


def life_ms(clip_ms, turns):
    """(element life in whole ms, turns in it): the first whole number of clips whose length is a whole number of milliseconds (+-0.05 ms),
    so that every re-spawn starts where the last one ended"""
    for m in range(1, MAX_TURNS + 1):
        t = m * clip_ms
        if abs(t - round(t)) < 0.05:
            return int(round(t)), turns * m
    return int(round(clip_ms)), turns


def _set(block, key, val):
    out, n = re.subn(r'^(\t%s) [^;\n]*;' % key, lambda m: '%s %s;' % (m.group(1), val), block, count=1, flags=re.M)
    if n == 0:
        raise ValueError('the effect element has no %s line to change' % key)
    return out


def slices(period, deg_per_s, slice_deg=SLICE_DEG):
    """[(birth ms, life ms, start angle)] cutting a loop of `period` ms that turns deg_per_s into pieces of at most slice_deg degrees;
    births are whole ms and each piece starts at the angle the turn has at its birth (seamless)"""
    n = max(1, int(math.ceil(abs(deg_per_s) * period / 1000.0 / slice_deg - 1e-9)))
    d = [int(round(k * period / n)) for k in range(n + 1)]
    return [(d[k], d[k + 1] - d[k], deg_per_s * d[k] / 1000.0) for k in range(n)]


def spin_efx(text, life, deg_per_s, slice_deg=SLICE_DEG):
    """a decoded effect -> the same effect turning deg_per_s about the effect's Z, as a loop of `life` ms in which every element is cut into
    slices (see slices()): each slice is a copy of the element, born spawnDelayMsec into the loop, living until the next slice is born,
    re-spawning every `life` ms, starting at its own spawnAngleYaw and turning at angleVelYaw"""
    start = re.search(r'^\{\r?\n\tname ', text, re.M)
    if not start:
        raise ValueError('the effect has no element')
    head, body = text[:start.start()], text[start.start():]
    elems = re.findall(r'^\{\r?\n\tname .*?^\}\r?\n?', body, re.M | re.S)
    if not elems or ''.join(elems).strip() != body.strip():
        raise ValueError('the effect\'s elements could not be split cleanly')
    nl = '\r\n' if '\r\n' in text else '\n'
    out = [head]
    for e in elems:
        e = _set(e, 'lifeSpanMsec', '0 0')          # checks the line is there before copying
        m = re.search(r'^\tspawnAngleYaw ([-0-9.eE+]+) ([-0-9.eE+]+);', e, re.M)
        if not m:
            raise ValueError('the effect element has no spawnAngleYaw line')
        base, spread = float(m.group(1)), m.group(2)
        for k, (birth, span, ang) in enumerate(slices(life, deg_per_s, slice_deg)):
            s = re.sub(r'^(\tname "[^"]*)"', lambda mm: '%s_s%02d"' % (mm.group(1), k), e, count=1, flags=re.M)
            a = (base + ang + 180.0) % 360.0 - 180.0
            for key, val in (('spawnLooping', '%d 0' % life), ('spawnOneShot', '%d 0' % span), ('spawnDelayMsec', '%d 0' % birth),
                             ('lifeSpanMsec', '%d 0' % span), ('spawnLoopingSpawnCount', '1 0'), ('spawnAngleYaw', '%.4f %s' % (a, spread)),
                             ('angleVelYaw', '%.4f 0' % deg_per_s)):
                s = _set(s, key, val)
            out.append(s if s.endswith(('\n',)) else s + nl)
    return ''.join(out)


def _axes(p, y, r):
    """the game's AnglesToAxis (degrees) -> forward, left, up"""
    from .experimental import _axes as ax
    return [np.array(v, float) for v in ax(p, y, r)]


def _angles(f, l, u):
    from .experimental import _angles as an
    return an(tuple(f), tuple(l), tuple(u))


def bone_pose(origin, angles, scale, p_model, q_model):
    """a bone's place and axes in the map -> (origin (3,), (pitch, yaw, roll)) for an effect that sits on it"""
    f, l, u = _axes(*angles)
    R = np.stack([f, l, u], 1)          # model x, y, z -> map
    pos = np.asarray(origin, float) + R @ (np.asarray(p_model, float) * scale)
    bx, by, bz = (R @ _qrot(q_model, e) for e in np.eye(3))
    return pos, _angles(bx, by, bz)


def _fmt(v):
    return ' '.join('%.6g' % (0.0 if abs(x) < 5e-7 else x) for x in v)


def for_package(final, name, cache, say=print):
    """EXPERIMENTAL 'scene_fx': the effects the scenes' clips carry on bones (see the module docstring) -> spinning copies of the decoded
    effects and fx entities in the scenes prefab (<map>_scenes.map, layer "<map> scenes"). Needs report/scenes.json (the scenes step) and the
    decoded effects (the effects step). -> ledger dict, or None when there is nothing to do or no prepared zone"""
    from . import cwxanim, gamepictures, scenes, vehicles
    from .siege import zone_index
    final = Path(final)
    bo3 = final / 'bo3'
    rep_file = final / 'report' / 'scenes.json'
    if not rep_file.is_file():
        say('scene effects: no report/scenes.json (run the scenes step first): nothing done')
        return None
    rep = json.loads(rep_file.read_text(encoding='utf8'))
    rows = [r for r in rep.get('rows') or [] if r.get('decision') in ('animated', 'still') and r.get('objects')]
    zone, why = vehicles.zone_for(cache)
    probe = gamepictures.probe_folder()
    zf = probe / ('zone_%s.patched.zone' % zone) if (probe and zone) else None
    tsv = probe / 'patched' / ('%s.tsv' % zone) if (probe and zone) else None
    if not zf or not zf.is_file() or not tsv.is_file():
        say('!! SCENE EFFECTS NOT MADE: the map\'s zone is not prepared for offline reading (%s)' % (why or 'no zone file / .tsv'))
        return None
    pz = scenes._pzone(zf, tsv)
    zi = zone_index(tsv)
    anim_at = {struct.unpack_from('<Q', pz.raw, a + 0x70)[0] & M63: a for _i, a, _b in zi.get('xanim', [])}
    # (2026-12-07, mp_kgb's camera pan) the +0x48 list also holds entries that are not effects (asset hash 0, other strings): an entry is an
    # effect only when its hash names an effect of this zone; the others are counted and said, not treated as failures
    zone_fx = {struct.unpack_from('<Q', pz.raw, a)[0] & M63 for _i, a, _b in zi.get('fx', [])}
    fxdir = bo3 / 'share' / 'raw' / 'fx' / 'cold_war' / name
    led = dict(attached=0, spinning=0, still=0, not_made=0, not_effects=0, problems=[], effects_written=[])
    cache_motion, written, ents, rows_fx = {}, {}, [], {}
    for r in rows:
        for o in r['objects']:
            if not o.get('model') or not o.get('anims'):
                continue
            mh, ah = int(o['model'], 16) & M63, int(o['anims'][0], 16) & M63
            key = (mh, ah)
            if key not in cache_motion:
                R = anim_at.get(ah)
                an = cwxanim.read(pz, R) if R is not None else None
                if not an or not an.get('fx'):
                    cache_motion[key] = None
                else:
                    e = pz.models.get(mh & M60)
                    sk = pz.skeleton(e) if e is not None else None
                    by_id = {b['id']: i for i, b in enumerate(sk['bones'])} if sk else {}
                    _rest, _rq, P, Q, _miss = cwxanim.pose(an, sk) if sk else (None, None, None, None, None)
                    items = []
                    others = [x for x in an['fx'] if x['fx'] not in zone_fx]
                    if others:
                        led['not_effects'] += len(others)
                        led['problems'].append('clip %x: %d entr%s of its bone list name no effect of the zone (hash %s): not effects, left as they are' % (
                            ah, len(others), 'y' if len(others) == 1 else 'ies', ', '.join('%x' % x['fx'] for x in others)))
                    for x in an['fx']:
                        if x['fx'] not in zone_fx:
                            continue
                        i = by_id.get(x['bone'])
                        mot = (spin_of(P, Q, i, an['frames'], an['rate']) if i is not None
                               else dict(kind='none', why='its bone (string %d) is not in the model\'s skeleton' % x['bone']))
                        items.append(dict(fx=x['fx'], bone=i, motion=mot, p0=P[0, i].tolist() if i is not None else None,
                                          q0=Q[0, i].tolist() if i is not None else None))
                    cache_motion[key] = items
            items = cache_motion[key]
            if not items:
                continue
            for it in items:
                led['attached'] += 1
                src = fxdir / ('fx_%016x.efx' % it['fx'])
                mot = it['motion']
                tag = '%s %016x' % (r['index'], it['fx'])
                if mot['kind'] == 'none' or not src.is_file():
                    led['not_made'] += 1
                    why_not = mot.get('why') if mot['kind'] == 'none' else 'its effect fx_%016x is not in the package (run the effects step)' % it['fx']
                    led['problems'].append('scene %s: effect %016x NOT MADE: %s' % (r['index'], it['fx'], why_not))
                    continue
                spin = r['decision'] == 'animated' and mot['kind'] == 'spin'
                fxdef = 'cold_war/%s/fx_%016x' % (name, it['fx'])
                note = ''
                if spin:
                    zb = _qrot(it['q0'], (0, 0, 1))
                    c = float(np.dot(mot['axis'], zb))
                    if abs(c) < AXIS_TOL:
                        spin, note = False, 'its turn axis is not the bone\'s Z: placed still'
                if spin:
                    life, turns = life_ms(mot['clip_ms'], mot['turns'])
                    rate = SPIN_SIGN * (1.0 if c > 0 else -1.0) * 360.0 * turns / (life / 1000.0)
                    out_name = 'fx_%016x_spin%d' % (it['fx'], life)
                    if out_name not in written:
                        (fxdir / (out_name + '.efx')).write_text(spin_efx(src.read_text(encoding='utf8'), life, rate), encoding='utf8', newline='')
                        written[out_name] = dict(source=src.name, life_ms=life, turns=round(turns, 3), deg_per_s=round(rate, 4))
                    fxdef = 'cold_war/%s/%s' % (name, out_name)
                    led['spinning'] += 1
                else:
                    led['still'] += 1
                    note = note or (mot.get('why') if mot['kind'] == 'other' else 'the scene is placed still' if r['decision'] != 'animated' else 'the bone does not move')
                pos, ang = bone_pose(r['origin'], r['angles'], r.get('scale', 1.0), it['p0'], it['q0'])
                if ang is None:
                    led['not_made'] += 1
                    led['problems'].append('scene %s: effect %016x NOT MADE: the bone\'s axes are not a rotation' % (r['index'], it['fx']))
                    continue
                body = ['layer "%s"' % (FX_LAYER % name), '"classname" "fx"', '"fxdef" "%s"' % fxdef, '"origin" "%s"' % _fmt(pos),
                        '"angles" "%s"' % _fmt(ang), '"delay" "0"', '"timescale" "1"', '"primaryLightFraction" "1"']
                states = r.get('states') or ['lightingstate1', 'lightingstate2', 'lightingstate3', 'lightingstate4']
                body += ['"fxstate%d" "%s"' % (k, '1' if 'lightingstate%d' % k in states else '0') for k in (1, 2, 3, 4)]
                body.append('"cw_scene_fx" "%s"' % tag)
                ents.append(body)
                rows_fx.setdefault(str(r['index']), []).append(dict(fx='%016x' % it['fx'], fxdef=fxdef, motion=mot['kind'],
                                                                    note=note or ('spins %s' % written.get(fxdef.rsplit('/', 1)[-1], ''))))
    if not led['attached']:
        say('scene effects: the scenes\' clips carry no effects%s' % (
            ' (%d bone-list entr%s not an effect, left as %s)' % (led['not_effects'], 'y is' if led['not_effects'] == 1 else 'ies are',
                                                                  'it is' if led['not_effects'] == 1 else 'they are')
            if led['not_effects'] else ''))
        return led
    # the scenes prefab: earlier scene effects out, these in (safe to repeat)
    pf = bo3 / 'map_source' / '_prefabs' / 'cold_war' / name / 'scenes' / ('%s_scenes.map' % name)
    if not pf.is_file():
        say('!! SCENE EFFECTS NOT PLACED: %s is missing (run the scenes step)' % pf)
        led['problems'].append('the scenes prefab is missing')
        return led
    text = pf.read_text(encoding='utf8')
    nl = '\r\n' if '\r\n' in text else '\n'
    head, _, rest = text.partition('// entity 0')
    blocks = re.findall(r'// entity \d+\r?\n\{\r?\n.*?\r?\n\}\r?\n?', '// entity 0' + rest, re.S)
    keep = [b for b in blocks if '"cw_scene_fx"' not in b]
    bodies = [re.sub(r'^// entity \d+\r?\n\{\r?\n', '', b).rstrip('\r\n')[:-1].rstrip('\r\n') for b in keep]
    for b in ents:
        bodies.append(nl.join(b))
    out = head + ''.join('// entity %d%s{%s%s%s}%s' % (i, nl, nl, bb, nl, nl) for i, bb in enumerate(bodies))
    pf.write_text(out, encoding='utf8', newline='')
    led['effects_written'] = written
    rep['fx'] = dict(ledger=led, per_scene=rows_fx)
    rep_file.write_text(json.dumps(rep, indent=1, default=str), encoding='utf8')
    say('scene effects: %d effects the clips carry on bones: %d spin with their bone (%s), %d placed still, %d not made -> %s' % (
        led['attached'], led['spinning'], ', '.join('%s %d ms %.1f deg/s' % (k, v['life_ms'], v['deg_per_s']) for k, v in written.items()) or 'none',
        led['still'], led['not_made'], pf.name))
    for p in led['problems']:
        say('!! scene effects: ' + p)
    if led['spinning'] + led['still'] + led['not_made'] != led['attached']:
        say('!! scene effects ledger: %d attached, %d spinning + %d still + %d not made: the counts do not add up' % (
            led['attached'], led['spinning'], led['still'], led['not_made']))
    if led['spinning']:
        say('   UNVERIFIED in game: the turn direction of BO3 effects (SPIN_SIGN in scene_fx.py) and the start in step with the siege animation')
    return led
