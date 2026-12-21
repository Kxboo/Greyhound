"""The entity translator (2026-12-06): Cold War map entities -> Black Ops 3 entities, by the recipe table rules/cw_entity_recipes.json.

Cold War's entity system is Black Ops 3's carried forward: the same classes, keys, spawnflag bits and targetname conventions that BO3's own
scripts look for (triggers, script structs, sound emitters, zombie doors, spawns). So most entities translate straight; what differs is in the
recipe table, one row per class or role, with the reason.

Source: the map's prepared zone, offline (the toolkit's cw_entity_dump.py -> <cache>/source/entities_offline.json): every entity and trigger
with its keys and the trigger shapes (hulls) and brush models. Without a prepared zone the live capture (<cache>/source/entities/) is used, and
triggers that need a shape are left out (said).

What it writes: <map prefab folder>/entities/<name>_cw_entities.map (one Radiant layer per role), placed in the map's prefab; and
report/entities.json, a ledger: every Cold War entity is counted once as written, parked, handled by another pass, or left out with the rule's
reason (in == out, checked). Links: every target of a written entity must name a written entity (or a model the model pass names, or a rope
end); a link to something not written is parked as cw_target and listed.

"Parked" = written, but the keys BO3 would act on get the prefix cw_ (cw_script_label ...), so BO3's scripts and engine ignore the entity until
its other part exists (the sound, the door, the barrier). The shape, position and every setting are in the map; un-parking is a key rename.
"""
import collections
import json
import math
import os
import re
import subprocess
import sys
import uuid
from pathlib import Path
from . import trace as _trace

RULES = Path(__file__).resolve().parent.parent / 'rules' / 'cw_entity_recipes.json'
FILE = 'entities_offline.json'
SERVER_ENTITY_LIMIT = 1024          # the usual Call of Duty game entity table; not measured on BO3 (said in the report)
NAMED_FLAG_CLASSES = ('trigger_multiple', 'trigger_once', 'trigger_radius', 'trigger_box')          # bits of named flags are only these classes' bits
CLAMP_MARGIN = 4096.0


def recipes(path=RULES):
    return json.loads(Path(path).read_text(encoding='utf8'))


# ---------------------------------------------------------------- source rows
def dump(cache, say=print, zone=None):
    """runs the offline toolkit's cw_entity_dump.py for the map's prepared zone -> (path of <cache>/source/entities_offline.json or None, why)"""
    from . import gamepictures, vehicles
    out = Path(cache) / 'source' / FILE
    probe = gamepictures.probe_folder()
    why = ''
    if not zone:
        zone, why = vehicles.zone_for(cache)
    if not zone or probe is None or not (probe / 'cw_entity_dump.py').is_file():
        return (out if out.is_file() else None), (why or 'the offline toolkit (cw_entity_dump.py) is not set up on this install')
    zf = probe / ('zone_%s.patched.zone' % zone)
    tool = probe / 'cw_entity_dump.py'
    if out.is_file() and zf.is_file() and out.stat().st_mtime > max(zf.stat().st_mtime, tool.stat().st_mtime):          # read before, by this tool version
        try:
            if json.loads(out.read_text(encoding='utf8')).get('zone') == zone:
                return out, ''
        except (OSError, ValueError):
            pass
    r = subprocess.run([sys.executable, '-I', str(probe / 'cw_entity_dump.py'), zone, str(out)], cwd=str(probe), capture_output=True, text=True, errors='replace')
    tail = ((r.stdout or '') + (r.stderr or '')).strip()
    if r.returncode or not out.is_file():
        return None, 'the offline entity read failed: ' + ' | '.join(tail.splitlines()[-2:])[:300]
    for line in tail.splitlines():
        say(('   ' if not line.startswith('!!') else '') + line)
    return out, ''


def live_rows(cache):
    """the live capture's entities (no trigger shapes) in the dump's row form"""
    rows = []
    base = Path(cache) / 'source' / 'entities'
    for lst, sub in (('entities', 'entitylist'), ('triggers', 'triggers')):
        for f in sorted((base / sub).glob('class_*.json')):
            try:
                data = json.loads(f.read_text(encoding='utf8'))
            except (OSError, ValueError):
                continue
            for e in data:
                p = dict(e.get('Properties') or {})
                o = p.pop('origin', None) or [0, 0, 0]
                a = p.pop('angles', None) or [0, 0, 0]
                rows.append(dict(list=lst, index=e.get('index'), keys=p, origin=list(o), angles=list(a), live=True))
    return rows


def rows_for(cache, say=print, zone=None):
    """-> (rows, source line)"""
    f, why = dump(cache, say, zone)
    if f is not None:
        d = json.loads(f.read_text(encoding='utf8'))
        return d['entities'], 'offline, from the prepared zone %s (%s)' % (d.get('zone'), d.get('made'))
    rows = live_rows(cache)
    return rows, 'the live capture (no trigger shapes: %s)' % why


# ---------------------------------------------------------------- matching and keys
def _val(v):
    if isinstance(v, (list, tuple)):
        return ' '.join(_num(x) for x in v)
    if isinstance(v, float):
        return _num(v)
    return str(v)


def _num(x):
    if isinstance(x, str):
        return x
    s = ('%.4f' % float(x)).rstrip('0').rstrip('.')
    return '0' if s in ('-0', '') else s


def match(rule, keys, kind):
    m = rule.get('match') or {}
    c = m.get('class')
    if c is not None and keys.get('classname') not in ([c] if isinstance(c, str) else c):
        return False
    if m.get('class_prefix') and not str(keys.get('classname') or '').startswith(m['class_prefix']):
        return False
    for k, v in (m.get('keys') or {}).items():
        if keys.get(k) not in ([v] if isinstance(v, str) else v):
            return False
    for k in m.get('has') or []:
        if keys.get(k) in (None, ''):
            return False
    if rule.get('kinds') and kind not in rule['kinds']:
        return False
    return True


def rule_for(rec, keys, kind):
    for i, r in enumerate(rec['rules']):
        if match(r, keys, kind):
            return i, r
    return None, None


def spawnflags(keys, cls, rec, notes):
    """BO3 spawnflags: Cold War's own value when it has one, else its named flags (only for classes whose flag names are BO3's), masked to
    the bits the BO3 class has; dropped bits are noted"""
    allowed = rec['bo3_flags'].get(cls)
    v = keys.get('spawnflags')
    try:
        bits = int(float(v)) if v not in (None, '') else None
    except ValueError:
        bits = None
    if bits is None and cls in NAMED_FLAG_CLASSES:
        bits = 0
        for k, b in rec['named_flags'].items():
            if str(keys.get(k, '')) == '1':
                bits |= b
    if bits is None:
        return None
    if allowed is not None and bits & ~allowed:
        notes.append('spawnflags bits %d not in BO3 %s (dropped)' % (bits & ~allowed, cls))
        bits &= allowed
    return bits or None


def clean(keys, rule, rec, notes):
    """the BO3 keys of one entity (without classname / origin / angles) and the notes about what changed"""
    drop = set(rec['drop_keys'])
    pre = tuple(rec['drop_prefixes'])
    out = {}
    teams = {k for k in ('TEAM_ALLIES', 'TEAM_AXIS', 'TEAM_NEUTRAL', 'TEAM_THREE') if str(keys.get(k, '')) == '1'}
    if teams and not {'TEAM_ALLIES', 'TEAM_AXIS'} <= teams:
        notes.append('only %s set it off in Cold War: BO3 triggers have no team filter' % ', '.join(sorted(teams)))
    ren = rule.get('rename') or {}
    drop = drop | set(rule.get('drop') or [])
    if rule.get('class_key') and rule.get('bo3_class') and keys.get('classname') != rule['bo3_class']:
        out[rule['class_key']] = str(keys.get('classname'))          # the Cold War class, kept when the BO3 class differs
    for k, v in keys.items():
        if k in ('classname', 'origin', 'angles', 'spawnflags') or k in drop or k.startswith(pre):
            continue
        k2 = ren.get(k, k)
        if isinstance(v, str) and v.startswith('#') and re.fullmatch(r'#[0-9a-f]+', v):
            k2 = rec['hash_prefix'] + k2          # a hashed name: kept, not used
            notes.append('a hashed %s kept as %s' % (k, k2))
        out[k2] = _val(v)
    for k, v in (rule.get('set') or {}).items():
        out[k] = v
    return out


# ---------------------------------------------------------------- geometry
def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def side(n, d, mat):
    """one iwmap side on the plane n . x = d (outward normal n): three points, (p3 - p1) x (p2 - p1) = n (cw_mapsource.side)"""
    L = math.sqrt(sum(x * x for x in n))
    n = tuple(x / L for x in n)
    d = d / L
    a = (1.0, 0.0, 0.0) if abs(n[0]) < 0.9 else (0.0, 1.0, 0.0)
    u = _cross(n, a)
    lu = math.sqrt(sum(x * x for x in u))
    u = tuple(x / lu for x in u)
    v = _cross(n, u)
    p1 = tuple(x * d for x in n)
    p2 = tuple(p1[i] + v[i] * 8192 for i in range(3))
    p3 = tuple(p1[i] + u[i] * 8192 for i in range(3))
    return ' ( %s ) ( %s ) ( %s ) %s 64 64 0 0 0 0 lightmap_gray 16384 16384 0 0 0 0' % (
        ' '.join(_num(x) for x in p1), ' '.join(_num(x) for x in p2), ' '.join(_num(x) for x in p3), mat)


def axis_box(planes):
    """(lo, hi) when the brush is a plain axis box (six axis planes), else None"""
    lo, hi = [None] * 3, [None] * 3
    for nx, ny, nz, d in planes:
        n = (nx, ny, nz)
        ax = [i for i in range(3) if abs(n[i]) > 1 - 1e-6]
        if len(ax) != 1 or sum(abs(x) for x in n) > 1 + 1e-6:
            return None
        i = ax[0]
        if n[i] > 0:
            hi[i] = d
        else:
            lo[i] = -d
    if None in lo or None in hi:
        return None
    return lo, hi


def clamp_planes(planes, box, margin=CLAMP_MARGIN):
    """an axis box hull cut to the map area box (lo, hi): on each axis it keeps its part within `margin` of the area, and a box wholly outside
    the area on an axis keeps its `margin`-thick side nearest the map (a kill plane far below the map stays a kill plane below it)"""
    ab = axis_box(planes)
    if ab is None:
        return planes
    lo, hi = [], []
    for i in range(3):
        a, b = ab[0][i], ab[1][i]
        lo.append(max(a, min(b, box[0][i]) - margin))
        hi.append(min(b, max(a, box[1][i]) + margin))
    return [[1, 0, 0, hi[0]], [-1, 0, 0, -lo[0]], [0, 1, 0, hi[1]], [0, -1, 0, -lo[1]], [0, 0, 1, hi[2]], [0, 0, -1, -lo[2]]]


# ---------------------------------------------------------------- translation
def _team_of(r, starts):
    """1 or 2: the team side of a spawn point with no group_index: the nearer start-spawn centroid (a guess, said in the report)"""
    g = str(r['keys'].get('group_index') or '')
    if g in ('1', '2'):
        return int(g), False
    best = None
    for t, c in starts.items():
        dd = sum((r['origin'][i] - c[i]) ** 2 for i in range(3))
        if best is None or dd < best[0]:
            best = (dd, t)
    return (best[1] if best else 1), True


def split_spawn(r, rec, starts, notes):
    """-> [BO3 class] for one Cold War mp_spawn_point"""
    modes = rec['spawn_modes']
    k = r['keys']
    start = str(k.get('useAsStartSpawn', '')) == '1'
    out = []
    unused = []
    for m, spec in modes.items():
        if m.startswith('_') or str(k.get(m, '')) != '1':
            continue
        which = spec.get('start') if start else spec.get('spawn')
        if not which:
            unused.append(m + (' start' if start else ''))
            continue
        if isinstance(which, list):
            t, guessed = _team_of(r, starts)
            if guessed:
                notes.append('team guessed from the nearer start spawns')
            out.append(which[t - 1])
        else:
            out.append(which)
    for m in modes.get('_no_bo3_mode', []):
        if str(k.get(m, '')) == '1':
            unused.append(m)
    if unused:
        notes.append('modes with no BO3 twin: ' + ', '.join(sorted(set(unused))))
    return out


def coop_spawn(rec, counter, has_mp_spawns, notes):
    """(2026-12-16, mp_hub from cp_ger_hub: its 3 cp_coop_spawn were left out, so players spawned at the template's points, not in the map)
    -> [BO3 class] for one campaign co-op spawn: on a map with no mp_spawn_point, BO3's free-for-all and team deathmatch spawns and starts at
    the same spot (rec['coop_spawn_classes']), the team starts alternating; with the map's own multiplayer spawns, none"""
    if has_mp_spawns:
        notes.append('the map has its own multiplayer spawn points (mp_spawn_point): those are used')
        return []
    spec = rec.get('coop_spawn_classes') or {}
    team = spec.get('team_start') or []
    out = list(spec.get('spawn') or [])
    if team:
        out.append(team[counter[0] % len(team)])
    counter[0] += 1
    notes.append('a campaign co-op spawn: a multiplayer spawn and start of the free-for-all and team deathmatch modes')
    return out


def mode_piece(r, kind, rec, brush_models, model_names):
    """(2026-12-07, mp_kgb / mp_icbm: the user, "how can we ensure those mode markings!") a multiplayer game-mode piece the other passes drop
    -> (BO3 keys, layer, note) or None.
      - a script_brushmodel whose brush model the world part exported (<map>_world_bm<N>): Domination's flag ground markings (KGB doma /
        domb / domc, 6 pieces), the Gunfight zone border (2). Placed as a script_model where its entity is.
      - a script_model with a mode tag (script_gameobjectname) that the model pass did not write: Domination's flag_primary models
        (p7_mp_flag_neutral, script_label _a/_b/_c, target flag_trigger_a ...) - not in the game's model list, so they were lost, and BO3's
        dom.gsc stops the match ("Not enough domination flags found in level!") with fewer than 2. Cold War's layout is BO3's: kept as is.
    Their keys are kept (targetname, target, script_label, script_gameobjectname: BO3 removes them in the other modes, as Cold War does)."""
    k = r['keys']
    cls = k.get('classname')
    if cls == 'script_brushmodel':
        mdl = brush_models.get(r.get('brush_model'))
        if not mdl:
            return None
        keys = clean(k, {}, rec, [])
        keys.pop('model', None)
        keys['model'] = mdl
        keys['cw_from'] = 'script_brushmodel *%s (the world part exported it as %s)' % (r.get('brush_model'), mdl)
        return keys, 'mode pieces', 'a game-mode piece (flag ground marking, zone border ...): its exported brush model placed as a script_model, mode tag kept'
    if cls == 'script_model' and k.get('script_gameobjectname') and k.get('targetname') and str(k.get('model') or '')[:1] not in ('', '#', '*'):
        if k['targetname'] in model_names:
            return None
        keys = clean(k, {}, rec, [])
        return keys, 'mode pieces', 'a game-mode model (Domination flag ...) the model pass did not write: written with its keys (BO3 dom.gsc needs flag_primary)'
    return None


def translate(rows, kind, rec, named=(), extra_names=(), brush_models=None, model_names=None):
    """-> dict(ents=[(rule index, layer, classname, origin, angles, keys, brushes, material)], ledger, links, notes, counts)
    brush_models: {Cold War brush model index: exported BO3 model} (the world part); model_names: targetnames the model pass wrote"""
    ents, ledger = [], {}
    notes_by_class = {}
    starts = {}
    for r in rows:
        k = r['keys']
        if k.get('classname') == 'mp_spawn_point' and str(k.get('useAsStartSpawn', '')) == '1' and str(k.get('group_index') or '') in ('1', '2'):
            starts.setdefault(int(k['group_index']), []).append(r['origin'])
    starts = {t: [sum(p[i] for p in ps) / len(ps) for i in range(3)] for t, ps in starts.items()}
    has_mp_spawns = any(r['keys'].get('classname') == 'mp_spawn_point' for r in rows)          # (2026-12-16) campaign co-op spawns only without them
    coop = [0]
    # the area the map's entities cover: far kill boxes are cut to it (plus a margin)
    pts = [r['origin'] for r in rows if r['keys'].get('classname') not in ('trigger_hurt', 'trigger_out_of_bounds', 'worldspawn') and any(r['origin'])]
    box = None
    if pts:
        box = ([min(p[i] for p in pts) for i in range(3)], [max(p[i] for p in pts) for i in range(3)])
    for r in rows:
        k = r['keys']
        cls = k.get('classname') or '?'
        ri, rule = rule_for(rec, k, kind)
        L = ledger.setdefault(cls, dict(n=0, written=0, parked=0, handled=0, left=0, why={}, by=None, bo3={}))
        L['n'] += 1
        piece = mode_piece(r, kind, rec, brush_models or {}, model_names or set()) if kind == 'mp' else None
        if piece:
            keys_, layer_, why_ = piece
            ents.append(dict(rule=-1, layer=layer_, cls='script_model', origin=r['origin'], angles=r['angles'], keys=keys_, brushes=[], material='trigger',
                             server=True, parked=False, src=(r['list'], r['index'], cls)))
            L['written'] += 1
            L['bo3']['script_model'] = L['bo3'].get('script_model', 0) + 1
            nc = notes_by_class.setdefault(cls, {})
            nc[why_] = nc.get(why_, 0) + 1
            continue
        if rule is None:
            L['left'] += 1
            L['why']['no rule yet for this class'] = L['why'].get('no rule yet for this class', 0) + 1
            continue
        do = rule['do']
        if do in ('handled', 'leave'):
            L['handled' if do == 'handled' else 'left'] += 1
            w = rule.get('by') if do == 'handled' else rule.get('why')
            L['why'][w] = L['why'].get(w, 0) + 1
            continue
        notes = []
        if do == 'coop_spawns':
            classes = coop_spawn(rec, coop, has_mp_spawns, notes)
        else:
            classes = split_spawn(r, rec, starts, notes) if do == 'split_spawns' else [rule.get('bo3_class') or cls]
        if not classes:
            L['left'] += 1
            w = 'a spawn point in no BO3 game mode (%s)' % (', '.join(x for x in notes if x.startswith(('modes', 'the map has'))) or 'no mode flag')
            L['why'][w] = L['why'].get(w, 0) + 1
            continue
        keys = clean(k, rule, rec, notes)
        if 'script_gameobjectname' in keys and any(re.match(r'mp_\w*spawn', c) for c in classes):
            # (2026-12-07, found by a mod test, checked in share\raw\scripts\shared\gameobjects_shared.gsc main /
            # entity_is_allowed) BO3 DELETES every entity whose script_gameobjectname names no mode of the match: Cold War tags its spawns
            # ("tdm koth conf", "gunfight gunfight_3v3", "ffa", "control" ...), so KGB's Gunfight-tagged TDM starts vanished in TDM and a
            # spawn tagged only with Cold War names (ffa = BO3 dm, control, spy, prop, *_cdl) in every mode. Treyarch tags almost no spawn
            # (Combine 0 of 445; only Aquarium 40 and Fringe 8, "koth" = Hardpoint-only), and Cold War's tag names rarely are BO3 mode names.
            # Offline: kept as script_gameobjectname, Gunfight would lose 44 points on Nuketown, 8 Express, 66 Miami,
            # all S&D spawns on Nuketown and Miami. The tag is kept, unchanged, as script_noteworthy (stock spawn code never reads it).
            tag = keys.pop('script_gameobjectname')
            if keys.get('script_noteworthy') not in (None, tag):
                keys['cw_script_noteworthy'] = keys.pop('script_noteworthy')
                notes.append('its own script_noteworthy kept as cw_script_noteworthy')
            keys['script_noteworthy'] = tag
            notes.append("Cold War's mode tags moved to script_noteworthy: BO3 deletes a spawn whose script_gameobjectname names no mode of the match")
        brushes = []
        geo = rule.get('geometry', 'point')
        if geo == 'hulls':
            hulls = r.get('hulls')
            if not hulls:
                L['left'] += 1
                w = 'its shape is not known (%s)' % ('the live capture has no trigger shapes: prepare the zone for offline use' if r.get('live') else 'no hull in the zone')
                L['why'][w] = L['why'].get(w, 0) + 1
                continue
            for h in hulls:
                pl = h['planes']
                if rule.get('clamp') and box is not None:
                    c = clamp_planes(pl, box)
                    if axis_box(c) != axis_box(pl):
                        notes.append('cut to the map area (kept within %d units of it)' % CLAMP_MARGIN)
                    pl = c
                brushes.append(pl)
            if not brushes:
                L['left'] += 1
                L['why']['entirely outside the map area'] = L['why'].get('entirely outside the map area', 0) + 1
                continue
        elif geo == 'brush_model':
            brushes = [b['planes'] for b in r.get('brushes') or []]
        if do == 'park':
            for pk in rule.get('park') or []:
                if pk in keys:
                    keys['cw_' + pk] = keys.pop(pk)
        sf = None
        for bo3cls in classes:
            nb = list(notes)
            sf = spawnflags(k, bo3cls, rec, nb)
            kk = dict(keys)
            if sf:
                kk['spawnflags'] = str(sf)
            ents.append(dict(rule=ri, layer=rule.get('layer', 'misc'), cls=bo3cls, origin=r['origin'], angles=r['angles'], keys=kk,
                             brushes=brushes, material=rule.get('material', 'trigger'), server=bool(rule.get('server_entity')) and not (sf and sf & 128 and not sf & 2048),
                             parked=do == 'park', src=(r['list'], r['index'], cls)))
            L['bo3'][bo3cls] = L['bo3'].get(bo3cls, 0) + 1
            for x in nb:
                nc = notes_by_class.setdefault(cls, {})
                nc[x] = nc.get(x, 0) + 1
        L['parked' if do == 'park' else 'written'] += 1
    # (2026-12-07, the user: "isn't the intermission entities placement potentially in there?") the intermission view: Cold War's own
    # mp_global_intermission is copied as it is (Nuketown 6, Miami 2, KGB 2). A map with none (Express) gets one where Treyarch put a view of
    # the map on purpose: the perf_camera (performance camera; Nuketown 16, Express 8, Miami 26) nearest the middle of its spawns, with that
    # camera's angles - not the MP template's fixed spot (-256 -384 200), which knows nothing of the map.
    if kind == 'mp' and not any(e['cls'] == 'mp_global_intermission' for e in ents):
        cams = [r for r in rows if r['keys'].get('classname') == 'perf_camera']
        if cams:
            pts = [r['origin'] for r in rows if r['keys'].get('classname') == 'mp_spawn_point'] or [r['origin'] for r in cams]
            mid = [sum(p[i] for p in pts) / len(pts) for i in range(3)]
            r = min(cams, key=lambda c: sum((c['origin'][i] - mid[i]) ** 2 for i in range(3)))
            ents.append(dict(rule=-1, layer='spawns', cls='mp_global_intermission', origin=r['origin'], angles=r['angles'],
                             keys={'cw_from': 'perf_camera %d (the map has no intermission of its own)' % r['index']}, brushes=[], material='trigger',
                             server=True, parked=False, src=(r['list'], r['index'], 'perf_camera')))
            ledger.setdefault('perf_camera', dict(n=0, written=0, parked=0, handled=0, left=0, why={}, by=None, bo3={}))['bo3']['mp_global_intermission (made)'] = 1
            nc = notes_by_class.setdefault('perf_camera', {})
            nc['the map has no intermission: the performance camera nearest the middle of the spawns became mp_global_intermission'] = 1
    # links: a target must name something in the BO3 map
    have = set(named) | set(extra_names)
    for e in ents:
        if 'targetname' in e['keys']:
            have.add(e['keys']['targetname'])
        if 'script_linkname' in e['keys']:
            have.add(e['keys']['script_linkname'])
    src_by_name = {}
    for r in rows:
        tn = r['keys'].get('targetname')
        if isinstance(tn, str):
            src_by_name.setdefault(tn, set()).add(r['keys'].get('classname'))
    links = dict(kept=0, parked={})
    for e in ents:
        for lk in [x for x in list(e['keys']) if x in ('target', 'script_linkto') or re.fullmatch(r'target\d', x)]:
            v = e['keys'][lk]
            if v in have:
                links['kept'] += 1
                continue
            e['keys']['cw_' + lk] = e['keys'].pop(lk)
            to = ', '.join(sorted(c or '?' for c in src_by_name.get(v, {'(nothing of that name in the source)'})))
            key = '%s -> %s' % (e['src'][2], to)
            links['parked'][key] = links['parked'].get(key, 0) + 1
    counts = dict(rows=len(rows), entities=len(ents), server=sum(e['server'] for e in ents), parked=sum(e['parked'] for e in ents),
                  brushes=sum(len(e['brushes']) for e in ents))
    tot = dict(n=sum(L['n'] for L in ledger.values()), out=sum(L['written'] + L['parked'] + L['handled'] + L['left'] for L in ledger.values()))
    if tot['n'] != tot['out'] or tot['n'] != len(rows):
        raise RuntimeError('entity ledger does not add up: %d rows, %d counted, %d accounted for' % (len(rows), tot['n'], tot['out']))
    return dict(ents=ents, ledger=ledger, links=links, notes=notes_by_class, counts=counts)


# ---------------------------------------------------------------- writing
def prefab_text(res, name):
    layers = sorted({'000_Global/%s entities/%s' % (name, e['layer']) for e in res['ents']})
    lines = ['iwmap 4', '"000_Global" flags  active'] + ['"%s" flags  expanded' % x for x in layers] + ['// entity 0', '{', '"classname" "worldspawn"', '}']
    for n, e in enumerate(res['ents'], 1):
        g = str(uuid.uuid5(uuid.NAMESPACE_URL, '%s/entity/%s/%s/%s' % (name, e['src'][0], e['src'][1], e['cls']))).upper()
        lines += ['// entity %d' % n, '{', 'guid "{%s}"' % g, 'layer "000_Global/%s entities/%s"' % (name, e['layer']), '"classname" "%s"' % e['cls']]
        if not e['brushes']:
            lines.append('"origin" "%s"' % _val(e['origin']))
            if any(abs(a) > 1e-6 for a in e['angles']):
                lines.append('"angles" "%s"' % _val(e['angles']))
        for k, v in sorted(e['keys'].items()):
            lines.append('"%s" "%s"' % (k, str(v).replace('"', "'")))
        lines.append('"cw_source" "%s %s"' % (e['src'][0], e['src'][1]))
        for b, planes in enumerate(e['brushes']):
            lines += ['// brush %d' % b, '{', 'layer "000_Global/%s entities/%s"' % (name, e['layer'])]
            lines += [side(p[:3], p[3], e['material']) for p in planes]
            lines.append('}')
        lines.append('}')
    return '\r\n'.join(lines) + '\r\n'


def report_lines(res, source):
    c = res['counts']
    out = ['entities: %d Cold War entities read (%s)' % (c['rows'], source)]
    w = sum(L['written'] for L in res['ledger'].values())
    p = sum(L['parked'] for L in res['ledger'].values())
    h = sum(L['handled'] for L in res['ledger'].values())
    lft = sum(L['left'] for L in res['ledger'].values())
    out.append('   %d translated, %d parked (in the map, disarmed until their sound / door / barrier exists), %d written by other passes, %d LEFT OUT'
               % (w, p, h, lft) + ' -> %d BO3 entities, %d trigger / volume brushes' % (c['entities'], c['brushes']))
    out.append('   game entities: %d of the %d-entity table (the usual Call of Duty limit, not measured on BO3; the template and named script models count too)'
               % (c['server'], SERVER_ENTITY_LIMIT))
    for cls, L in sorted(res['ledger'].items(), key=lambda x: -x[1]['n']):
        if L['left']:
            why = '; '.join('%s (%d)' % (k, v) for k, v in sorted(L['why'].items(), key=lambda x: -x[1]) if k)
            out.append('   !! left out: %s x%d: %s' % (cls, L['left'], why[:300]))
    if res['links']['parked']:
        out.append('   !! links to something not in the map, parked as cw_target: ' + '; '.join('%s x%d' % kv for kv in sorted(res['links']['parked'].items(), key=lambda x: -x[1])[:8]))
    return out


ENTITY_GROUPS = ('triggers', 'volumes', 'spawns', 'structs', 'audio', 'zombies', 'vehicles', 'misc')          # the card's Advanced options chips


def entity_group(layer):
    """the Advanced options group of a translated entity, from its Radiant layer (rules/cw_entity_recipes.json 'layer')"""
    top = str(layer or 'misc').split('/')[0].strip().lower()
    return {'vehicle paths': 'vehicles', 'origins': 'misc'}.get(top, top if top in ENTITY_GROUPS else 'misc')


def choose_groups(res, wanted, say=print):
    """(2026-12-09, the user: "have a advanced selection option especially for things like ents ... volumes, triggers, you name it") keep only
    the entity groups the user ticked (CWBO3_ENTITY_TYPES, comma list; empty = all). What is left out BY CHOICE is counted and said, and so is
    every link from a kept entity to a left-out one (that link then points at nothing). -> dict(groups, links_to_left_out) or None"""
    want = {x.strip().lower() for x in str(wanted or '').split(',') if x.strip()}
    if not want or want >= set(ENTITY_GROUPS):
        return None
    unknown = sorted(want - set(ENTITY_GROUPS))
    if unknown:
        say('!! entity types not known (ignored): %s; the groups are %s' % (', '.join(unknown), ', '.join(ENTITY_GROUPS)))
    keep, gone, groups = [], set(), collections.Counter()
    for e in res['ents']:
        g = entity_group(e.get('layer'))
        if g in want:
            keep.append(e)
        else:
            groups[g] += 1
            if e['keys'].get('targetname'):
                gone.add(e['keys']['targetname'])
    links = sum(1 for e in keep for k, v in e['keys'].items() if (k in ('target', 'script_linkto') or re.fullmatch(r'target\d', k)) and v in gone)
    res['ents'] = keep
    res['counts']['entities'] = len(keep)
    say('entities LEFT OUT BY YOUR CHOICE (Advanced options): %s - %d kept%s' % (
        ', '.join('%s %d' % kv for kv in sorted(groups.items())) or 'none', len(keep),
        '; !! %d links of kept entities point at left-out ones (those links lead nowhere in the map)' % links if links else ''))
    return dict(groups=dict(groups), kept=len(keep), links_to_left_out=links, wanted=sorted(want))


@_trace.step('entities: Cold War entities -> BO3')          # (2026-12-10) timed in the log: a user's step 16 took 4 min with no part timed
def apply(final, name, cache, say=print, kind=None, zone=None):
    """the package gets <name>_cw_entities.map, placed in its map prefab, and report/entities.json -> report dict"""
    from . import mapexport
    final, cache = Path(final), Path(cache)
    kind = kind or ('mp' if name.lower().startswith('mp_') else 'zm')
    rec = recipes()
    rows, source = rows_for(cache, say, zone)
    rep = dict(kind=kind, source=source, written=0, lost=[])
    if not rows:
        rep['lost'].append('no Cold War entities: the map was not prepared for offline use and its live entities were not captured')
        say('!! entities: ' + rep['lost'][-1])
        return rep
    named = set(mapexport.named_models(cache).values())
    rope_ends = set()
    try:
        rope_ends = {'cw_rope_end_%s' % r['index'] for r in json.loads((cache / 'source' / 'ropes.json').read_text(encoding='utf8')).get('ropes') or []}
    except (OSError, ValueError):
        pass
    # (2026-12-07) game-mode pieces: the brush models the world part exported (report/world/world_report.json rows with brush_model) and the
    # targetnames of the script models the model pass really wrote (the package's model prefabs), so mode_piece writes only what is missing
    brush_models, model_names = {}, set()
    try:
        for wr in (final / 'report').rglob('world_report.json'):
            for m in json.loads(wr.read_text(encoding='utf8')).get('models') or []:
                if m.get('brush_model') and m.get('model'):
                    brush_models[m['brush_model']] = m['model']
    except (OSError, ValueError):
        pass
    for pfile in (final / 'bo3' / 'map_source' / '_prefabs').rglob('*.map'):
        if pfile.name.endswith('_cw_entities.map') or 'collision' in pfile.parts:
            continue
        try:
            model_names.update(re.findall(r'^"targetname" "([^"]*)"', pfile.read_text(encoding='utf8', errors='replace'), re.M))
        except OSError:
            pass
    res = translate(rows, kind, rec, named, rope_ends, brush_models=brush_models, model_names=model_names)
    for line in report_lines(res, source):
        say(line)
    chosen = choose_groups(res, os.environ.get('CWBO3_ENTITY_TYPES', ''), say)          # (2026-12-09) Advanced options: entity types
    if chosen:
        rep['left_out_by_choice'] = chosen
        rep['lost'].append('LEFT OUT BY YOUR CHOICE (Advanced options, entity types): %s' % ', '.join('%s x%d' % kv for kv in sorted(chosen['groups'].items())))
    rdir = final / 'report'
    rdir.mkdir(parents=True, exist_ok=True)
    (rdir / 'entities.json').write_text(json.dumps(dict(kind=kind, source=source, counts=res['counts'], ledger=res['ledger'], links=res['links'],
                                                         notes=res['notes'], recipes=str(RULES.name), left_out_by_choice=chosen), indent=1), encoding='utf8')
    rep.update(written=res['counts']['entities'], counts=res['counts'],
               lost=['%s x%d left out' % (c, L['left']) for c, L in res['ledger'].items() if L['left']])
    if not res['ents']:
        return rep
    masters = list((final / 'bo3' / 'map_source' / '_prefabs').rglob(name + '_cold_war.map'))
    if not masters:
        rep['lost'].append('the map prefab is not in the package: the %d translated entities were not placed' % len(res['ents']))
        say('!! entities: ' + rep['lost'][-1])
        return rep
    master = masters[0]
    pf = master.parent / 'entities' / ('%s_cw_entities.map' % name)
    pf.parent.mkdir(parents=True, exist_ok=True)
    pf.write_bytes(prefab_text(res, name).encode('utf8'))
    rel = '_prefabs/' + pf.relative_to(final / 'bo3' / 'map_source' / '_prefabs').as_posix()
    from .patch import _append
    body = '\n'.join(['guid "{%s}"' % str(uuid.uuid5(uuid.NAMESPACE_URL, name + '/prefab/entities')).upper(), 'layer "000_Global/%s entities"' % name,
                      '"classname" "misc_prefab"', '"angles" "0 0 0"', '"model" "%s"' % rel, '"origin" "0 0 0"'])
    added, had = _append(master, [body], {'000_Global/%s entities' % name}, say)
    say('entities: written to %s%s' % (rel, '' if added else ' (the prefab was already placed)'))
    return rep
