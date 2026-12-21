r"""Zombies traversals from Cold War's OWN negotiation volumes and mantles, offline (2026-12-06).

What the user's Black Ops 3 zm_silver does (route 3 of REVIEW - Zombies.md, 11-01): every Cold War negotiation-volume pair becomes one BO3
begin/end node pair on the volumes' outer faces; a custom zombie type (spawner_zm_cw_zombie) plays Cold War's own traversal animations along
the data in scripts\zm\cw_source_volume_data.gsc. That data was captured from the LIVE navigation graph. This module rebuilds all of it from
the offline entities and the offline collision, so any Cold War zombies map gets the same thing with no game running.

Proven on zm_silver (research\zm_silver_zombie_placements\check_traversal_nodes_offline.py, check_traversal_pairs_offline.py):
  pairs       61 volume pairs from the target / targetname links (volume -> volume, or volume -> mantle -> volume) = the live graph's 61
  numbering   the game's node index = the entity's place among the map's node_* entities (zm_silver: 84 path nodes first, so 84 .. 237)
  seed        volume: origin + width/2 along the volume's forward axis, on the side AWAY from the partner; mantle: its origin
  yaw         along the volume's own axis, facing the partner (not the line between the two nodes: pairs are not always in line)
  width       entity length - 2
  edge[]      seed +- (length/2 - 1) along the face, every 8 units from the node's left to its right, the last point on the far end
  z           the walkable ground under the point (highest face-up collision not above the entity's origin) + 0.125, the navigation lift
  allowed     'zombie' not in the START volume's movementtype_ignore; crawlers: 'zombie_no_legs' not in it; hanging: hanging_traversal
  crest       the mantle that links the two volumes
  two-way     both directions allowed: the lower-numbered node is the begin node, the end node also targets it with its own animscript
  links       Cold War's own node_negotiation_begin / end (hand-placed, with an animscript): copied as they are, named cw_dm_source_node_<index>

Writes (per map; the shared traversal kit is not made here, see KIT):
  <map>_cw_traversals.map                 prefab of begin / end nodes, Cold War coordinates (+ offset)
  scripts\zm\cw_source_volume_data.gsc    the data the traversal scripts read (same layout as the user's zm_silver file)
Nothing is guessed silently: every volume without a partner, every point with no ground under it, is in the result's 'notes'.
"""
import math
import re
from pathlib import Path

NAV_LIFT = 0.125            # the navigation graph's points sit this far above the collision (zm_silver: 0.12 / 0.13 at every world-collision hit)
EDGE_STEP = 8.0
PREFIX = 'cw_dm_vol_node_'
LINK_PREFIX = 'cw_dm_source_node_'
ANIM_PREFIX = 'cw_dm_volume_n'
BO3_MOVEMENT = ('human,bot,civilian,hero,advanced,robot,riotshield,dog,gorilla,vehicle,zombie,zombie_no_legs,zombie_keeper,zombie_dog,'
                'zombie_boss,mannequin,monkey,zombie_quad').split(',')
# The shared kit the data drives (in the user's BO3 since 11-01; per zombie type, not per map). The map zone needs these lines.
KIT = {
    'zone': ['aitype,spawner_zm_cw_zombie', 'behaviortree,cw_zombie.ai_bt', 'animselectortable,cw_zombie.ai_ast', 'animmappingtable,cw_zombie.ai_am',
             'animstatemachine,cw_zombie.ai_asm', 'scriptparsetree,scripts/zm/cw_zombie_traversal.gsc', 'scriptparsetree,scripts/zm/cw_source_edges.gsc',
             'scriptparsetree,scripts/zm/cw_source_volume.gsc', 'scriptparsetree,scripts/zm/cw_source_volume_motion.gsc',
             'scriptparsetree,scripts/zm/cw_source_volume_data.gsc', 'scriptparsetree,scripts/zm/cw_source_volume_policy.gsc',
             'scriptparsetree,scripts/zm/cw_source_volume_phases.gsc'],
    'gdt': 'source_data/cw_traversals_anims.gdt',
}


# ---------------------------------------------------------------- input rows
def _vec(v):
    if isinstance(v, str):
        return [float(x) for x in v.split()]
    return [float(x) for x in v]


def flat(row):
    """an entity as one dict of keys: a .map block's keys, or an entities_offline.json row (keys + origin + angles)"""
    if 'keys' in row:
        d = dict(row['keys'])
        d['origin'] = row.get('origin', d.get('origin', [0, 0, 0]))
        d['angles'] = row.get('angles', d.get('angles', [0, 0, 0]))
        return d
    return dict(row)


def _ignore(e):
    return {s.strip() for s in str(e.get('movementtype_ignore', '')).split(',') if s.strip()}


# ---------------------------------------------------------------- ground
class Ground:
    """the highest face-up collision surface under a point, from a collision package (.npz with vertices + triangles)"""

    def __init__(self, npz, max_slope_deg=72.5):
        import numpy as np
        self.np = np
        z = np.load(str(npz))
        V, T = z['vertices'].astype(np.float64), z['triangles'].astype(np.int64)
        A, B, C = V[T[:, 0]], V[T[:, 1]], V[T[:, 2]]
        N = np.cross(B - A, C - A)
        n = np.linalg.norm(N, axis=1)
        up = (n > 0) & (N[:, 2] > math.cos(math.radians(max_slope_deg)) * n)
        self.A, self.B, self.C = A[up], B[up], C[up]
        self.lo = np.minimum(np.minimum(self.A, self.B), self.C)
        self.hi = np.maximum(np.maximum(self.A, self.B), self.C)
        self.triangles = int(up.sum())

    def at(self, x, y, top):
        np = self.np
        lo, hi = self.lo, self.hi
        k = (lo[:, 0] <= x) & (hi[:, 0] >= x) & (lo[:, 1] <= y) & (hi[:, 1] >= y) & (lo[:, 2] <= top)
        if not k.any():
            return None
        a, b, c = self.A[k], self.B[k], self.C[k]
        v0, v1 = b - a, c - a
        d = v0[:, 0] * v1[:, 1] - v1[:, 0] * v0[:, 1]
        ok = np.abs(d) > 1e-9
        dd = np.where(ok, d, 1)
        px, py = x - a[:, 0], y - a[:, 1]
        u = np.where(ok, (px * v1[:, 1] - v1[:, 0] * py) / dd, -1)
        w = np.where(ok, (v0[:, 0] * py - px * v0[:, 1]) / dd, -1)
        inside = ok & (u >= -1e-6) & (w >= -1e-6) & (u + w <= 1 + 1e-6)
        zz = a[:, 2] + u * v0[:, 2] + w * v1[:, 2]
        zz = zz[inside & (zz <= top + 1e-3)]
        return float(zz.max()) if len(zz) else None


# ---------------------------------------------------------------- build
def build(rows, ground=None):
    """rows: the map's entities (flat dicts or entities_offline rows). ground: Ground or None (then z = the entity's origin z, said in notes).
    -> dict(nodes={index: node}, directions=[...], pairs=[(a, b)], begins=[...], reverse=[...], notes=[...])"""
    ents = [flat(r) for r in rows]
    nav = [e for e in ents if str(e.get('classname', '')).startswith('node_')]
    index = {id(e): i for i, e in enumerate(nav)}          # the game's node index: place among the map's node_* entities
    vm = [e for e in nav if e['classname'] in ('node_negotiation_volume', 'node_negotiation_mantle')]
    notes = []
    if ground is None:
        notes.append('no collision given: every z is the entity origin z, NOT the ground (the nodes float)')
    by_name = {}
    for e in vm:
        if e.get('targetname'):
            by_name.setdefault(e['targetname'], []).append(e)
    vols = [e for e in vm if e['classname'] == 'node_negotiation_volume']
    mants = [e for e in vm if e['classname'] == 'node_negotiation_mantle']

    # pairs: volume -> volume, or volume -> mantle -> volume (links either way round)
    pairs = {}
    for e in vols:
        for f in by_name.get(e.get('target'), []) if e.get('target') else []:
            if f['classname'] == 'node_negotiation_volume':
                pairs.setdefault(frozenset((index[id(e)], index[id(f)])), None)
    for m in mants:
        ends = [f for f in by_name.get(m.get('target'), []) if f['classname'] == 'node_negotiation_volume'] if m.get('target') else []
        ends += [v for v in vols if m.get('targetname') and v.get('target') == m.get('targetname')]
        ends = sorted({index[id(v)] for v in ends})
        if len(ends) == 2:
            pairs[frozenset(ends)] = index[id(m)]
        else:
            notes.append('mantle %s at %s links %d volumes, not 2: left out' % (m.get('targetname'), _fmt(_vec(m['origin'])), len(ends)))
    by_index = {index[id(e)]: e for e in vm}
    paired = set().union(*pairs.keys()) if pairs else set()
    for e in vols:
        if index[id(e)] not in paired:
            notes.append('volume %s at %s has no partner volume: left out' % (e.get('targetname'), _fmt(_vec(e['origin']))))

    # nodes
    nodes, partner = {}, {}
    for p in pairs:
        a, b = sorted(p)
        partner[a], partner[b] = b, a
    no_ground = 0
    for i in sorted(set(partner) | {m for m in pairs.values() if m is not None}):
        e = by_index[i]
        o = _vec(e['origin'])
        yaw = math.radians(_vec(e.get('angles', [0, 0, 0]))[1])
        fwd = (math.cos(yaw), math.sin(yaw))
        half_w, half_l = float(e.get('width', 0)) / 2, float(e.get('length', 0)) / 2
        if e['classname'] == 'node_negotiation_mantle':
            sx, sy = o[0], o[1]
            face = fwd
        else:
            q = _vec(by_index[partner[i]]['origin'])
            s = -1.0 if (q[0] - o[0]) * fwd[0] + (q[1] - o[1]) * fwd[1] > 0 else 1.0
            sx, sy = o[0] + s * half_w * fwd[0], o[1] + s * half_w * fwd[1]
            face = (-s * fwd[0], -s * fwd[1])          # facing the partner
        left = (-face[1], face[0])
        L = half_l - 1.0
        steps = [L - EDGE_STEP * k for k in range(int((2 * L) // EDGE_STEP) + 1)]
        if abs(steps[-1] + L) > 1e-6:
            steps.append(-L)
        pts = [(sx, sy)] + [(sx + t * left[0], sy + t * left[1]) for t in steps]
        zs = []
        for x, y in pts:
            g = ground.at(x, y, o[2]) if ground is not None else None
            if g is None:
                if ground is not None:
                    no_ground += 1
                zs.append(o[2])
            else:
                zs.append(g + NAV_LIFT)
        edge = [(x, y, z) for (x, y), z in zip(pts[1:], zs[1:])]
        nodes[i] = dict(index=i, kind=e['classname'][17:], origin=o, seed=(sx, sy, zs[0]), width=2 * half_l - 2, edge=edge,
                        yaw=math.degrees(math.atan2(face[1], face[0])) % 360.0,
                        height_variation=max(z for _, _, z in edge) - min(z for _, _, z in edge) if edge else 0.0,
                        ignore=_ignore(e), hanging=str(e.get('hanging_traversal', '0')) not in ('0', '', 'None'), name=e.get('targetname'))
    if no_ground:
        notes.append('%d node points have no collision under them: they keep the entity origin z (check them in Radiant)' % no_ground)

    # directions, begin / reverse
    directions, begins, reverse = [], [], []
    for p_no, p in enumerate(sorted(pairs, key=sorted)):
        a, b = sorted(p)
        crest = pairs[p]
        for s, t in ((a, b), (b, a)):
            ig = nodes[s]['ignore']
            directions.append(dict(id='vol_p%03d_n%03d' % (p_no, s), start=s, end=t, allowed='zombie' not in ig,
                                   crawler='zombie' not in ig and 'zombie_no_legs' not in ig, crest=-1 if crest is None else crest,
                                   hanging=nodes[s]['hanging']))
        da, db = directions[-2]['allowed'], directions[-1]['allowed']
        if da and db:
            begins.append((a, b)); reverse.append(b)
        elif da:
            begins.append((a, b))
        elif db:
            begins.append((b, a))
        else:
            notes.append('volume pair %d/%d is closed to zombies both ways: its nodes are placed for completeness, zombies never use them' % (a, b))
            begins.append((a, b))

    # Cold War's own begin / end links (hand-placed traversals with their own animscript): copied as they are
    links = []
    bl = [e for e in nav if e['classname'] in ('node_negotiation_begin', 'node_negotiation_end')]
    by_tn = {e.get('targetname'): e for e in bl if e.get('targetname')}
    for e in bl:
        t = by_tn.get(e.get('target')) if e.get('target') else None
        if e.get('target') and t is None:
            notes.append('%s %s at %s targets %s, which is not a begin / end node: its target is dropped' % (
                e['classname'], e.get('targetname'), _fmt(_vec(e['origin'])), e.get('target')))
        if not e.get('animscript'):
            notes.append('%s %s at %s has no animscript' % (e['classname'], e.get('targetname'), _fmt(_vec(e['origin']))))
        links.append(dict(index=index[id(e)], classname=e['classname'], origin=_vec(e['origin']), yaw=_vec(e.get('angles', [0, 0, 0]))[1],
                          animscript=e.get('animscript', ''), cost=e.get('cost_modifier', '1'), ignore=_ignore(e),
                          target=None if t is None else index[id(t)], previewanim=e.get('previewanim1', '')))
    return dict(nodes=nodes, directions=directions, pairs=sorted(tuple(sorted(p)) for p in pairs), begins=begins, reverse=reverse, links=links,
                animscripts=sorted({k['animscript'] for k in links if k['animscript']}), notes=notes)


# ---------------------------------------------------------------- writers
def _num(v):
    s = ('%.6f' % v).rstrip('0').rstrip('.')
    return '0' if s in ('-0', '') else s


def _fmt(p):
    return ' '.join(_num(v) for v in p)


def ignore_for_link(cw_ignore):
    """BO3's movement types for one of Cold War's own begin / end nodes: open to zombies (and crawlers) as Cold War's node is"""
    drop = set()
    if 'zombie' not in cw_ignore:
        drop.add('zombie')
        if 'zombie_no_legs' not in cw_ignore:
            drop.add('zombie_no_legs')
    return ','.join(t for t in BO3_MOVEMENT if t not in drop)


def prefab_text(res, offset=(0.0, 0.0, 0.0), header=''):
    """begin / end nodes as a BO3 prefab (.map), Cold War coordinates + offset"""
    nodes = res['nodes']
    two_way = set(res['reverse'])
    out = ['iwmap 4', '// ' + (header or 'Cold War negotiation volumes -> BO3 traversal nodes (cwbo3/zm_traversals.py)'), '{', '"classname" "worldspawn"', '}']

    def ignore_for(i, start):
        ig = nodes[i]['ignore']
        drop = set()
        if start and 'zombie' not in ig:
            drop.add('zombie')
            if 'zombie_no_legs' not in ig:
                drop.add('zombie_no_legs')
        return ','.join(t for t in BO3_MOVEMENT if t not in drop)

    for s, t in res['begins']:
        a, b = nodes[s], nodes[t]
        pa = [a['seed'][k] + offset[k] for k in range(3)]
        pb = [b['seed'][k] + offset[k] for k in range(3)]
        out += ['{', '"classname" "node_negotiation_begin"', '"origin" "%s"' % _fmt(pa), '"angles" "0 %s 0"' % _num(a['yaw']),
                '"targetname" "%s%d"' % (PREFIX, s), '"target" "%s%d"' % (PREFIX, t), '"animscript" "%s%d"' % (ANIM_PREFIX, s),
                '"width" "%s"' % _num(a['width']), '"cost_modifier" "1.0"', '"movementtype_ignore" "%s"' % ignore_for(s, True), '}']
        end = ['{', '"classname" "node_negotiation_end"', '"origin" "%s"' % _fmt(pb), '"angles" "0 %s 0"' % _num(b['yaw']),
               '"targetname" "%s%d"' % (PREFIX, t)]
        if t in two_way:
            end += ['"target" "%s%d"' % (PREFIX, s), '"animscript" "%s%d"' % (ANIM_PREFIX, t)]
        end += ['"width" "%s"' % _num(b['width']), '"cost_modifier" "1.0"', '"movementtype_ignore" "%s"' % ignore_for(t, t in two_way), '}']
        out += end
    for k in res.get('links', []):
        out += ['{', '"classname" "%s"' % k['classname'], '"origin" "%s"' % _fmt([k['origin'][j] + offset[j] for j in range(3)]),
                '"angles" "0 %s 0"' % _num(k['yaw']), '"targetname" "%s%d"' % (LINK_PREFIX, k['index'])]
        if k['animscript']:
            out.append('"animscript" "%s"' % k['animscript'])
        out += ['"movementtype_ignore" "%s"' % ignore_for_link(k['ignore']), '"cost_modifier" "%s"' % k['cost']]
        if k['target'] is not None:
            out.append('"target" "%s%d"' % (LINK_PREFIX, k['target']))
        out.append('}')
    return '\n'.join(out) + '\n'


def _v(p):
    return '( %s )' % ', '.join(repr(float(x)) if x != int(x) else '%.1f' % x for x in p)


def data_gsc(res, mapname, offset=(0.0, 0.0, 0.0), crawlers=True):
    """scripts\\zm\\cw_source_volume_data.gsc for one map (the layout of the user's zm_silver file, plus reverse_start_node_names)"""
    L = ['// Made by the Cold War -> BO3 plug-in (cwbo3/zm_traversals.py) from Cold War\'s offline entities and collision. Do not edit by hand.',
         '#namespace cw_source_volume_data;', '', 'function includes_crawlers()', '{', '    return %s;' % ('true' if crawlers else 'false'), '}', '',
         'function offset_for_map( mapname )', '{', '    if ( mapname == "%s" )' % mapname, '        return %s;' % _v(offset), '    return undefined;', '}', '']
    for fn, names in (('begin_node_names', [s for s, _ in res['begins']]), ('reverse_start_node_names', res['reverse'])):
        L += ['function %s()' % fn, '{', '    names = [];'] + ['    names[%d] = "%s%d";' % (k, PREFIX, n) for k, n in enumerate(names)] + ['    return names;', '}', '']
    idx = sorted(res['nodes'])
    L += ['function get_node( index, offset )', '{', '    n = undefined;', '    switch ( index )', '    {']
    L += ['        case %d: n = node_%d(); break;' % (i, i) for i in idx]
    L += ['    }', '    if ( isdefined( n ) && isdefined( offset ) )', '    {', '        n.origin += offset;', '        n.seed += offset;',
          '        for ( i = 0; i < n.edge.size; i++ )', '            n.edge[i] += offset;', '    }', '    return n;', '}', '']
    L += ['function direction( native_start_name, offset )', '{', '    d = SpawnStruct();', '    d.allowed = false;', '    switch ( native_start_name )', '    {']
    for d in res['directions']:
        L += ['        case "%s%d":' % (PREFIX, d['start']), '            d.id = "%s";' % d['id'], '            d.start_index = %d;' % d['start'],
              '            d.end_index = %d;' % d['end'], '            d.allowed = %s;' % str(d['allowed']).lower(),
              '            d.crawler_allowed = %s;' % str(d['crawler']).lower(), '            d.crest_index = %d;' % d['crest'],
              '            d.hanging = %s;' % str(d['hanging']).lower(), '            break;']
    L += ['    }', '    if ( !isdefined( d.id ) )', '        return undefined;', '    d.start = get_node( d.start_index, offset );', '    d.end = get_node( d.end_index, offset );',
          '    if ( d.crest_index >= 0 )', '        d.crest = get_node( d.crest_index, offset );', '    return d;', '}', '']
    for i in idx:
        n = res['nodes'][i]
        L += ['function node_%d()' % i, '{', '    n = SpawnStruct();', '    n.source_index = %d;' % i, '    n.origin = %s;' % _v(n['origin']),
              '    n.seed = %s;' % _v(n['seed']), '    n.width = %s;' % repr(float(n['width'])), '    n.height_variation = %s;' % repr(float(n['height_variation'])),
              '    n.edge = [];'] + ['    n.edge[%d] = %s;' % (k, _v(p)) for k, p in enumerate(n['edge'])] + ['    return n;', '}', '']
    return '\n'.join(L)


def write(out_dir, mapname, rows, collision_npz=None, offset=(0.0, 0.0, 0.0), say=print):
    """-> (prefab path, data path, result) or (None, None, result) when the map has no negotiation volumes"""
    ground = Ground(collision_npz) if collision_npz and Path(collision_npz).is_file() else None
    res = build(rows, ground)
    if not res['pairs']:
        return None, None, res
    out_dir = Path(out_dir)
    pre = out_dir / ('%s_cw_traversals.map' % mapname)
    dat = out_dir / 'scripts' / 'zm' / 'cw_source_volume_data.gsc'
    dat.parent.mkdir(parents=True, exist_ok=True)
    pre.write_text(prefab_text(res, offset), encoding='utf8', newline='\n')
    dat.write_text(data_gsc(res, mapname, offset), encoding='utf8', newline='\n')
    say('zombie traversals: %d volume pairs (%d two-way), %d volume / mantle records, %d of Cold War\'s own begin / end nodes (animscripts: %s); %d notes' % (
        len(res['pairs']), len(res['reverse']), len(res['nodes']), len(res['links']), ', '.join(res['animscripts']) or 'none', len(res['notes'])))
    for n in res['notes']:
        say('   !! traversals: ' + n)
    return pre, dat, res
