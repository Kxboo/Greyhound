r"""The play area of a Cold War map, and what has to be left out of it to fit Black Ops 3's static model limit.

Why (2026-11-29, Nuketown '84): Cold War places 82,398 static models there, 71,153 of them distant vista foliage, and Black Ops 3 compiles at
most 65,536 static models (the Map Kit's measured limit). Its collision is 29 million pieces for the same reason: 95% of it is the desert
around the map, which nobody can reach. The Map Kit viewer already cuts foliage by distance from the play area (its "foliage kept within"
slider); the Greyhound card exported everything and said nothing. This module is that rule for the export, for models AND collision:

  play area   the middle of the map's non-foliage static placements: x and y from their 2nd to 98th percentile, rounded to 100 units
              (the same as the viewer's pack.py)
  auto        everything is kept while it fits the limit. Over it, foliage is cut farthest-from-the-play-area first until it fits; only when all
              foliage outside the play area is gone, other models outside it are cut the same way. Every cut placement is listed.
  off         nothing is cut; an export over the limit says so loudly (the map will not compile as it is)
  <number>    foliage farther than this many units from the play area is cut (and the limit is still checked)
Collision uses the same play area, grown by a margin (COLLISION_MARGIN, or the foliage radius when that is larger): collision placements
whose position lies outside it are left out and listed, the level's own collision is always kept.
"""
import numpy as np

LIMIT = 65536                 # Black Ops 3 static model limit (cold-war-mapkit/mapkit_core/pack.py LIMIT, measured by compiling a test map)
HEADROOM = 1024               # kept free under the limit for what the map itself and the user add
COLLISION_MARGIN = 2048       # collision kept this far around the play area (Nuketown: 505,192 pieces instead of 29,048,895)
# (2026-12-07, mp_sm_gas_station) when the play area is the map's own MINIMAP (its playable bounds), the terrain needs to collide only a little
# past it: nobody stands farther out. 512 instead of 2048 is what let Gas Station's terrain fit the 62,000 colliding triangles finer than 16 units
TERRAIN_MARGIN_MINIMAP = 512
FOLIAGE_WORDS = ('foliage', 'grass', 'brush', 'bush', 'yucca', 'palm', 'weed', 'tumble')          # pack.py model_class


def is_foliage(name):
    n = name.lower()
    return any(k in n for k in FOLIAGE_WORDS)


def play_rect(names, rows):
    """[x0, y0, x1, y1] from the non-foliage static placements (rows: [name index, x, y, z, ...])"""
    pts = np.array([(float(r[1]), float(r[2])) for r in rows if not is_foliage(names[int(r[0])])], dtype=float)
    if not len(pts):
        return [-2000.0, -2000.0, 2000.0, 2000.0]
    x0, y0 = np.percentile(pts, 2, axis=0)
    x1, y1 = np.percentile(pts, 98, axis=0)
    return [float(round(x0, -2)), float(round(y0, -2)), float(round(x1, -2)), float(round(y1, -2))]


def outside_distance(rect, x, y):
    dx = max(rect[0] - x, 0.0, x - rect[2])
    dy = max(rect[1] - y, 0.0, y - rect[3])
    return (dx * dx + dy * dy) ** 0.5


def plan(names, rows, mode='auto', limit=LIMIT - HEADROOM, rect=None, rect_source=None, other=None):
    """-> dict(rect, rect_source, mode, before, after, limit, radius, cut={row index}, cut_by_model={name: count}, foliage_cut, other_cut, over)
    rect: the play area when the caller knows it (a multiplayer map's minimap corners); else the middle of the placements
    other: {source: count} of the static models the export writes BESIDES these placements (the spline pieces, world pieces ...): they take
    room under the same limit (2026-12-12, the user: "why isnt it included for maps": splines were added after this rule and only the
    1,024 headroom covered them)"""
    other = {k: int(v) for k, v in (other or {}).items() if int(v)}
    extra = sum(other.values())
    limit = limit - extra
    rect = [float(v) for v in rect] if rect else play_rect(names, rows)
    rect_source = rect_source or 'placements'
    n = len(rows)
    dist = np.array([outside_distance(rect, float(r[1]), float(r[2])) for r in rows], dtype=float)
    fol = np.array([is_foliage(names[int(r[0])]) for r in rows], dtype=bool)
    cut = np.zeros(n, dtype=bool)
    radius = None
    m = str(mode or 'auto').strip().lower()
    if m not in ('auto', 'off'):
        radius = float(m)
        cut |= fol & (dist > radius)
    elif m == 'auto' and n > limit:
        need = n - limit
        order = np.argsort(-dist[fol & (dist > 0)])
        fol_out = np.flatnonzero(fol & (dist > 0))[order]          # foliage outside the play area, farthest first
        take = fol_out[:need]
        cut[take] = True
        if len(take):
            radius = float(dist[take].min())
        if need > len(take):          # all foliage outside is gone and it still does not fit: other models outside, farthest first
            other = np.flatnonzero(~fol & (dist > 0) & ~cut)
            other = other[np.argsort(-dist[other])][:need - len(take)]
            cut[other] = True
    idx = np.flatnonzero(cut)
    by = {}
    for i in idx:
        nm = names[int(rows[i][0])]
        by[nm] = by.get(nm, 0) + 1
    after = n - len(idx)
    return dict(rect=rect, rect_source=rect_source, mode=m, before=n, after=after, limit=limit, hard_limit=LIMIT, radius=radius, cut=set(int(i) for i in idx),
                cut_by_model=by, foliage_cut=int((cut & fol).sum()), other_cut=int((cut & ~fol).sum()), over=after + extra > LIMIT,
                other=other, other_total=extra)


def collision_rect(p, margin=None):
    """the rectangle collision placements are kept in: the play area grown by the margin. Not by the foliage radius: in Auto that can be tens of
    thousands of units (Nuketown ~56,000) and would bring back the desert nobody can reach. (2026-12-07, mp_sm_gas_station: 1,554,684 collision
    pieces, over the exporter's 750,000) a play area that is the MINIMAP is the playable bound itself: grown by TERRAIN_MARGIN_MINIMAP, not 2048."""
    if margin is None:
        margin = TERRAIN_MARGIN_MINIMAP if p.get('rect_source') == 'minimap' else COLLISION_MARGIN
    g = float(margin)
    r = p['rect']
    return [r[0] - g, r[1] - g, r[2] + g, r[3] + g]


def terrain_rect(p):
    """where the terrain collides: the play area + COLLISION_MARGIN, or + TERRAIN_MARGIN_MINIMAP when the play area is the minimap -> (rect, margin)"""
    g = TERRAIN_MARGIN_MINIMAP if p.get('rect_source') == 'minimap' else COLLISION_MARGIN
    return collision_rect(p, g), g


def report_lines(p):
    """the lines the export says and writes, loud when something is cut or the map is over the limit"""
    ex, other = p.get('other_total') or 0, p.get('other') or {}
    out = ['STATIC MODEL LIMIT: Black Ops 3 compiles at most %s static models; this map places %s%s.' % (
        format(LIMIT, ','), format(p['before'], ','), ' + %s other static models the export writes (%s) = %s' % (
            format(ex, ','), ', '.join('%s %s' % (k, format(v, ',')) for k, v in sorted(other.items())), format(p['before'] + ex, ',')) if ex else '')]
    r = p['rect']
    out.append('   play area (%s): x %.0f .. %.0f, y %.0f .. %.0f' % (
        'the minimap corners, with every spawn point inside' if p.get('rect_source') == 'minimap' else 'middle of the non-foliage placements', r[0], r[2], r[1], r[3]))
    if p['cut']:
        out.append('!! LEFT OUT ON PURPOSE to fit the limit: %s placements (%s foliage%s)%s -> %s kept. List: left_out_play_area.txt' % (
            format(len(p['cut']), ','), format(p['foliage_cut'], ','), ', %s other models outside the play area' % format(p['other_cut'], ',') if p['other_cut'] else '',
            ', foliage farther than %.0f units from the play area' % p['radius'] if p['radius'] else '', format(p['after'], ',')))
    elif p['mode'] == 'off' and p['before'] + ex > LIMIT:
        out.append('!! OVER THE LIMIT by %s and "Play area" is off: this map will NOT compile as it is. Export with "Play area: Auto", or cut in the Map Kit viewer.' % format(p['before'] + ex - LIMIT, ','))
    else:
        out.append('   fits: nothing cut (%s free)' % format(LIMIT - p['after'] - ex, ','))
    if p['over'] and p['cut']:
        out.append('!! STILL OVER THE LIMIT after the cut (%s): the map will not compile as it is.' % format(p['after'] + ex, ','))
    return out


def left_out_text(p, names_note=''):
    t = ['%s placements are not in this map: they were left out to fit Black Ops 3\'s static model limit (%s).' % (format(len(p['cut']), ','), format(LIMIT, ',')),
         'Rule: %s. Play area x %.0f .. %.0f, y %.0f .. %.0f.' % (
             'Auto - foliage farthest from the play area first' + (' (cut beyond %.0f units)' % p['radius'] if p['radius'] else '') if p['mode'] == 'auto'
             else 'foliage farther than %s units' % p['mode'], p['rect'][0], p['rect'][2], p['rect'][1], p['rect'][3]),
         'To have more of them: export with a larger "Play area" radius (it must still fit the limit), or choose and cut by hand in the Map Kit viewer.', '', 'placements  model']
    t += ['%10d  %s' % (c, n) for n, c in sorted(p['cut_by_model'].items(), key=lambda kv: (-kv[1], kv[0]))]
    return '\n'.join(t) + '\n'
