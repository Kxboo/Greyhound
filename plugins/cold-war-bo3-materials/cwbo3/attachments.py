r"""Attached models of placed models (2026-12-01): wheels, decal overlays, cargo, lids... put where the game draws them.

A Cold War model can carry an attachment table (its zone record: child model, bone, offset, angles). The game itself places the children
on bone 0 (lids, railings, overlays: they come in the placement list already at parent * (offset, angles)), but a child on a REAL bone
of the parent's skeleton comes in the placement list at the PARENT's own origin and angles: the game puts it on the bone when it draws.
Nuketown's four M35 trucks: 4 rear wheels, 3 front wheels (one the spare), decals, cargo and canvas all at the truck's origin.

The offline toolkit reads the tables (cw_offline_probe/cw_vehicles.py --attachments) into the map's cache (source/attachment_tables.json);
apply() then moves every such child row to  parent * bone * (offset, angles), generically for any map:
* a child row is one of the parent's table rows only when it has the table row's model and EXACTLY the parent's transform (and kind);
* identical rows of one model are interchangeable; when the game's per-placement bounds are in the cache (placement_bounds.json) each
  row gets the position inside its own bounds, and every moved row is checked against its bounds;
* rows are only moved, never added or dropped: a ledger says rows in == rows out, and every table row that found no child row,
  and every child row that is not inside its game bounds after the move, is said.
"""
import json
import math
import subprocess
import sys
from pathlib import Path

FILE = 'attachment_tables.json'


# ---- math: rows = local axes in the parent (Radiant's convention; the same as cw_vehicles.py / mapexport.quat_to_angles)
def basis(a):
    p, y, r = (math.radians(v) for v in a)
    cp, sp, cy, sy, cr, sr = math.cos(p), math.sin(p), math.cos(y), math.sin(y), math.cos(r), math.sin(r)
    return [[cp * cy, cp * sy, -sp], [sr * sp * cy - cr * sy, sr * sp * sy + cr * cy, sr * cp], [cr * sp * cy + sr * sy, cr * sp * sy - sr * cy, cr * cp]]


def quat_axes(x, y, z, w):
    n = math.sqrt(x * x + y * y + z * z + w * w) or 1.0
    x, y, z, w = x / n, y / n, z / n, w / n
    return [[1 - 2 * (y * y + z * z), 2 * (x * y + z * w), 2 * (x * z - y * w)],
            [2 * (x * y - z * w), 1 - 2 * (x * x + z * z), 2 * (y * z + x * w)],
            [2 * (x * z + y * w), 2 * (y * z - x * w), 1 - 2 * (x * x + y * y)]]


def axes_quat(ax):
    m = [[ax[j][i] for j in range(3)] for i in range(3)]          # columns = local axes
    t = m[0][0] + m[1][1] + m[2][2]
    if t > 0:
        s = math.sqrt(t + 1.0) * 2; w = 0.25 * s; x = (m[2][1] - m[1][2]) / s; y = (m[0][2] - m[2][0]) / s; z = (m[1][0] - m[0][1]) / s
    elif m[0][0] > m[1][1] and m[0][0] > m[2][2]:
        s = math.sqrt(1.0 + m[0][0] - m[1][1] - m[2][2]) * 2; w = (m[2][1] - m[1][2]) / s; x = 0.25 * s; y = (m[0][1] + m[1][0]) / s; z = (m[0][2] + m[2][0]) / s
    elif m[1][1] > m[2][2]:
        s = math.sqrt(1.0 + m[1][1] - m[0][0] - m[2][2]) * 2; w = (m[0][2] - m[2][0]) / s; x = (m[0][1] + m[1][0]) / s; y = 0.25 * s; z = (m[1][2] + m[2][1]) / s
    else:
        s = math.sqrt(1.0 + m[2][2] - m[0][0] - m[1][1]) * 2; w = (m[1][0] - m[0][1]) / s; x = (m[0][2] + m[2][0]) / s; y = (m[1][2] + m[2][1]) / s; z = 0.25 * s
    return [x, y, z, w]


def _vm(v, m):          # row vector * matrix
    return [v[0] * m[0][k] + v[1] * m[1][k] + v[2] * m[2][k] for k in range(3)]


def _mm(a, b):
    return [_vm(r, b) for r in a]


def under(child, parent, scale=1.0):
    """(origin, axes) given in parent's space -> in parent's parent space; positions in the parent scale with it"""
    (oc, ac), (op, ap) = child, parent
    v = _vm([c * scale for c in oc], ap)
    return [op[k] + v[k] for k in range(3)], _mm(ac, ap)


# ---- the tables, read offline from the map's zone
def build(cache, zone=None, say=print):
    """-> (tables dict or None, one line to say). Runs the offline toolkit on the map's zone; the game is not needed."""
    from . import gamepictures, vehicles
    out = Path(cache) / 'source' / FILE
    if out.is_file():
        out.unlink()          # built in THIS run or not at all
    probe = gamepictures.probe_folder()
    zwhy = ''
    if not zone:
        zone, zwhy = vehicles.zone_for(cache)
    why = ('the offline toolkit (with cw_vehicles.py) is not set up on this install' if probe is None or not (probe / 'cw_vehicles.py').is_file() else
           'the map\'s zone was not found: ' + zwhy if not zone else None)
    if why:
        return None, '!! ATTACHED MODELS NOT CHECKED (wheels, overlays on bones stay at their parent\'s origin): %s' % why
    tmp = out.with_suffix('.tmp.json')
    inst = Path(cache) / 'source' / 'instances.json'
    r = subprocess.run([sys.executable, '-I', str(probe / 'cw_vehicles.py'), '--attachments', zone, str(inst), str(tmp)],
                       cwd=str(probe), capture_output=True, text=True, errors='replace')
    if r.returncode or not tmp.is_file():
        last = ' | '.join(((r.stdout or '') + (r.stderr or '')).strip().splitlines()[-2:])[:300]
        return None, '!! ATTACHED MODELS NOT CHECKED: the toolkit could not read the tables from zone %s (%s)' % (zone, last)
    tmp.replace(out)
    d = json.loads(out.read_text(encoding='utf8'))
    return d, 'attachment tables: %d models of the map carry one (%d rows), read from zone %s' % (len(d['tables']), sum(len(t['rows']) for t in d['tables'].values()), zone)


SPAWNED_KINDS = ('dynamic', 'entity')          # parents whose children the game spawns at run time (not in its placement list)


def load(cache):
    f = Path(cache) / 'source' / FILE
    if not f.is_file():
        return None
    try:
        return json.loads(f.read_text(encoding='utf8'))
    except ValueError:
        return None


def _key(r):
    return tuple(round(float(v), 3) for v in r[1:9])


def _inside(p, b, margin):
    return all(b[k] - margin <= p[k] <= b[k + 3] + margin for k in range(3))


def _identity(t):
    """the row puts its child exactly on the parent: bone 0 (or a bone whose bind pose is the origin, e.g. wz_zoo's rock moss caps), no offset"""
    if max(abs(v) for v in t['offset']) > 1e-3 or any(abs(math.remainder(v, 360.0)) > 1e-3 for v in t['angles']):
        return False
    if t['bone'] == 0:
        return True
    b = t.get('bind')
    return bool(b) and max(abs(v) for v in b[0]) < 1e-3 and all(abs(b[1][i][j] - (1.0 if i == j else 0.0)) < 1e-5 for i in range(3) for j in range(3))


def _box_dist(p, b):
    return math.sqrt(sum(max(b[k] - p[k], 0.0, p[k] - b[k + 3]) ** 2 for k in range(3)))


def apply(cache, names, rows, tables=None, bounds=None, margin=2.0):
    """moves every child row the game gives at its parent's transform to parent * bone * (offset, angles), in place (row count and order
    unchanged, so row indexes stay valid) -> ledger dict. rows: {kind: [[name index, x, y, z, qx, qy, qz, qw, scale, ...]]}.
    (2026-12-02) children of DYNAMIC / ENTITY parents that the game list does not have (it spawns them at run time: decanter liquids, skateboard
    wheels, folders in holders - 741 on mp_miami) are ADDED as rows of a new kind 'attached' after every other row, the parent's kind as the last
    value; existing rows keep their indexes. Children of static parents that are not in the list are listed, not added."""
    if tables is None:
        doc = load(cache)
        tables = (doc or {}).get('tables')
    led = dict(tables=0, rows_in={}, rows_out={}, moved=0, moved_by_model={}, at_parent_already_right=0, placed_by_game=0,
               not_found=[], outside_bounds=[], no_bind=[], parents=0, available=tables is not None, added=0, added_by_model={})
    for k, v in rows.items():
        led['rows_in'][k] = len(v)
    extra = []          # (2026-12-02) parts the game spawns on dynamic / entity parents at run time: new rows, kind 'attached', after every other row
    name_at_ = {n: i for i, n in enumerate(names)}

    def add(kind, pi, child, o, ax, ps):
        if child not in name_at_:
            names.append(child)
            name_at_[child] = len(names) - 1
        extra.append([name_at_[child]] + [round(float(v), 4) for v in o] + [round(float(v), 7) for v in axes_quat(ax)] + [float(ps), kind])
        led['added'] += 1
        led['added_by_model'][child] = led['added_by_model'].get(child, 0) + 1
    if not tables:
        led['rows_out'] = dict(led['rows_in'])
        return led
    if bounds is None:
        f = Path(cache) / 'source' / 'placement_bounds.json'
        try:
            bounds = json.loads(f.read_text(encoding='utf8')) if f.is_file() else {}
        except ValueError:
            bounds = {}
    led['tables'] = len(tables)
    for kind, kr in rows.items():
        if kind == 'vehicle':
            continue          # built from the assemblies already composed (vehicles.py)
        kb = bounds.get(kind) if bounds and len(bounds.get(kind) or []) == len(kr) else None
        at, of_model = {}, {}
        for i, r in enumerate(kr):
            at.setdefault((names[int(r[0])], _key(r)), []).append(i)
            of_model.setdefault(names[int(r[0])], []).append(i)
        claimed = set()
        # parents in row order; a moved child with a table of its own is queued as a parent too (its children sit at the root's key)
        queue = [(i, _key(r), (list(map(float, r[1:4])), quat_axes(*r[4:8])), float(r[8])) for i, r in enumerate(kr) if names[int(r[0])] in tables]
        while queue:
            pi, pkey, P, ps = queue.pop(0)
            pname = names[int(kr[pi][0])]
            tab = tables.get(pname)
            if not tab:
                continue
            led['parents'] += 1
            groups = {}
            for t in tab['rows']:
                groups.setdefault(t['child'], []).append(t)
            for child, ts in groups.items():
                cand = [j for j in at.get((child, pkey), []) if j not in claimed and j != pi]
                need = [t for t in ts if not _identity(t)]
                ident = len(ts) - len(need)
                # identity rows (bone 0, no offset) are right where they are: they take their child rows first, unmoved
                taken = min(ident, len(cand))
                for _ in range(taken):
                    claimed.add(cand.pop(0))
                    led['at_parent_already_right'] += 1
                # (2026-12-02) identity rows with no row of their own were not counted at all: on a dynamic / entity parent the game spawns them at the
                # parent (decanter liquids, cooler ice ...) and they are added; elsewhere they are listed
                for _ in range(ident - taken):
                    if kind in SPAWNED_KINDS:
                        add(kind, pi, child, P[0], P[1], ps)
                    else:
                        led['not_found'].append(dict(kind=kind, parent=pname, row=pi, at=[round(v, 2) for v in P[0]], child=child, bone=0))
                if not need:
                    continue
                if any(t['bind'] is None for t in need):
                    for t in need:
                        if t['bind'] is None:
                            if cand:          # its child row stays where the game listed it (the parent's origin): said
                                cand.pop(0)
                                led['no_bind'].append(dict(kind=kind, parent=pname, row=pi, child=child, why=t['why']))
                            else:
                                led['not_found'].append(dict(kind=kind, parent=pname, row=pi, at=[round(v, 2) for v in P[0]], child=child, bone=t['bone']))
                    need = [t for t in need if t['bind'] is not None]
                    if not need:
                        continue
                targets = [under(under((t['offset'], basis(t['angles'])), (t['bind'][0], t['bind'][1])), P, ps) for t in need]
                # (2026-12-10, mp_moscow) where the child's MESH is: its model's own bounds centre placed with it (a bus seat is modelled at its
                # place in the bus, 140 units from its origin); the origin when the toolkit did not give the bounds
                def _mesh_at(t, o, ax):
                    cb = t.get('child_bounds')
                    if not cb:
                        return o, False
                    lc = [(cb[0][k] + cb[1][k]) / 2 * ps for k in range(3)]
                    v = _vm(lc, ax)
                    return [o[k] + v[k] for k in range(3)], True
                centres = [_mesh_at(t, o, ax) for t, (o, ax) in zip(need, targets)]
                if not cand:
                    # bone-0 children are placed by the game itself at parent * (offset, angles): look there before saying anything
                    for t, (o, ax) in zip(need, targets):
                        if t['bone'] == 0 and any(all(abs(kr[j][1 + c] - o[c]) < 0.05 for c in range(3)) for j in of_model.get(child, ())):
                            led['placed_by_game'] += 1
                        elif kind in SPAWNED_KINDS:          # the game spawns it on a dynamic / entity parent at run time: added where the table says
                            add(kind, pi, child, o, ax, ps)
                        else:
                            led['not_found'].append(dict(kind=kind, parent=pname, row=pi, at=[round(v, 2) for v in P[0]], child=child, bone=t['bone']))
                    continue
                # pair rows to targets: by the game's bounds when known (each row gets the spot inside its own bounds), else in order
                use = cand[:len(targets)]
                pairs = []
                if kb:
                    free = list(range(len(targets)))
                    for j in use:
                        b = kb[j]
                        c = [(b[0] + b[3]) / 2, (b[1] + b[4]) / 2, (b[2] + b[5]) / 2]
                        best = min(free, key=lambda q: sum((centres[q][0][a] - c[a]) ** 2 for a in range(3)))
                        free.remove(best)
                        pairs.append((j, best))
                else:
                    pairs = list(zip(use, range(len(targets))))
                for j, q in pairs:
                    o, ax = targets[q]
                    old_key = _key(kr[j])
                    old_o = [float(v) for v in kr[j][1:4]]
                    kr[j][1:4] = [round(v, 4) for v in o]
                    kr[j][4:8] = [round(v, 7) for v in axes_quat(ax)]
                    claimed.add(j)
                    led['moved'] += 1
                    led['moved_by_model'][child] = led['moved_by_model'].get(child, 0) + 1
                    # (2026-12-10) the MESH centre must lie in the game's bounds of the row (exact for any child whose model bounds are known);
                    # without them, as before: a model's origin need not be inside its mesh, only a move that did not bring it nearer is said
                    mc, known = centres[q]
                    if kb and known:
                        if not _inside(mc, kb[j], margin):
                            led['outside_bounds'].append(dict(kind=kind, parent=pname, row=j, child=child, at=[round(v, 2) for v in mc], bounds=kb[j],
                                                              what='mesh centre'))
                        else:
                            led['checked_mesh_centre'] = led.get('checked_mesh_centre', 0) + 1
                    elif kb and not _inside(o, kb[j], margin) and _box_dist(o, kb[j]) >= _box_dist(old_o, kb[j]) - 1e-3:
                        led['outside_bounds'].append(dict(kind=kind, parent=pname, row=j, child=child, at=[round(v, 2) for v in o], bounds=kb[j]))
                    if child in tables:
                        queue.append((j, old_key, (o, ax), ps))
                for t, (o, ax) in zip(need[len(use):], targets[len(use):]):
                    if kind in SPAWNED_KINDS:
                        add(kind, pi, child, o, ax, ps)
                    else:
                        led['not_found'].append(dict(kind=kind, parent=pname, row=pi, at=[round(v, 2) for v in P[0]], child=child, bone=t['bone']))
    if extra:
        rows['attached'] = extra
    for k, v in rows.items():
        led['rows_out'][k] = len(v)
    return led


def summary(led):
    """-> lines to say (each problem starts with !!)"""
    if not led.get('available'):
        return ['!! ATTACHED MODELS NOT CHECKED: no attachment tables in the cache (children on bones, e.g. truck wheels, stay at their parent\'s origin)']
    added = led.get('added', 0)
    lines = ['attached models: %d moved onto their bones (%s); %d already right at the parent, %d placed by the game itself; rows in %d + %d added = rows out %d' % (
        led['moved'], ', '.join('%s x%d' % kv for kv in sorted(led['moved_by_model'].items())) or 'none', led['at_parent_already_right'], led['placed_by_game'],
        sum(led['rows_in'].values()), added, sum(led['rows_out'].values()))]
    if added:
        lines.append('attached parts ADDED: %d parts the game spawns on dynamic / entity props at run time, placed where their tables say (%s)' % (
            added, ', '.join('%s x%d' % kv for kv in sorted(led['added_by_model'].items(), key=lambda kv: -kv[1])[:30])))
    same = all(led['rows_out'].get(k) == v for k, v in led['rows_in'].items())
    if not same or sum(led['rows_in'].values()) + added != sum(led['rows_out'].values()):
        lines.append('!! ATTACHED MODELS: the placement count changed (%s -> %s, %d added): this must never happen' % (led['rows_in'], led['rows_out'], added))
    if led['not_found']:
        by = {}
        for x in led['not_found']:
            by[(x['kind'], x['parent'], x['child'])] = by.get((x['kind'], x['parent'], x['child']), 0) + 1
        lines.append('!! %d attached models of the tables have NO placement in the game\'s list (not added; the game spawns them some other way or not at all): %s' % (
            len(led['not_found']), '; '.join('%s %s -> %s x%d' % (k[0], k[1], k[2], c) for k, c in sorted(by.items()))[:1500]))
    if led['no_bind']:
        lines.append('!! %d attached models LEFT AT THEIR PARENT\'S ORIGIN: their bone is not in the parent\'s skeleton (%s)' % (
            len(led['no_bind']), '; '.join('%s -> %s' % (x['parent'], x['child']) for x in led['no_bind'][:20])))
    if led.get('checked_mesh_centre'):
        lines.append('attached models checked: %d moved ones have their mesh centre inside the game\'s own bounds of their placement' % led['checked_mesh_centre'])
    if led['outside_bounds']:
        lines.append('!! %d moved attached models are NOT inside the game\'s own bounds of that placement: %s' % (
            len(led['outside_bounds']), '; '.join('%s -> %s at %s' % (x['parent'], x['child'], x['at']) for x in led['outside_bounds'][:20])))
    return lines
