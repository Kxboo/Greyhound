"""The sky box a map needs: six sky brushes that enclose everything the package places.

The game's map template has a tiny sky box (x/y -2080 .. 2080, floor at z -96 .. -64). A Cold War map is far bigger and often lower:
whatever lies inside the floor brush or outside the box is cut away when the map compiles (holes in the ground, no ground at all),
while Radiant still draws it. So the package measures what it places and install.bat swaps the template's sky box for one that encloses it.

The walls go no further than +-65536: Treyarch's own maps (mp_combine) put their sky walls there. Anything beyond is said, never hidden."""
import re
import uuid
from pathlib import Path
from . import trace as _trace

LIMIT = 65536.0          # outer face of the walls, as in Treyarch's mp_combine
WALL = 16.0              # wall thickness
PAD_XY, PAD_DOWN, PAD_UP = 512.0, 512.0, 2048.0

_V = re.compile(r'^\s*v\s+(-?[\d.eE+-]+)\s+(-?[\d.eE+-]+)\s+(-?[\d.eE+-]+)')
_ORIGIN = re.compile(r'^\s*"origin"\s+"(-?[\d.eE+-]+)\s+(-?[\d.eE+-]+)\s+(-?[\d.eE+-]+)"')
_PLANE = re.compile(r'\(\s*(-?[\d.eE+-]+)\s+(-?[\d.eE+-]+)\s+(-?[\d.eE+-]+)\s*\)')


def measure(map_source, skip=('preview',), rect=None):
    """mins / maxs of every mesh vertex, brush point and entity origin in the .map files under map_source (galleries left out)."""
    lo, hi, files, far = [float('inf')] * 3, [float('-inf')] * 3, 0, []
    for p in Path(map_source).rglob('*.map'):
        if any(part.lower() in skip for part in p.parts) or 'gallery' in p.name.lower():
            continue
        files += 1
        with open(p, encoding='utf8', errors='replace') as f:
            for line in f:
                pts = []
                m = _V.match(line) or _ORIGIN.match(line)
                if m:
                    pts.append(m.groups())
                elif line.lstrip().startswith('('):
                    pts.extend(_PLANE.findall(line))
                for g in pts:
                    try:
                        v = [float(x) for x in g]
                    except ValueError:
                        continue
                    if rect and not (rect[0] <= v[0] <= rect[2] and rect[1] <= v[1] <= rect[3]):
                        continue
                    if max(abs(x) for x in v) > LIMIT:          # no sky box can hold it (Cold War puts some sky effects 100k+ out): listed, not sized for
                        far.append('%s: %s' % (p.name, ' '.join('%g' % x for x in v)))
                        continue
                    for i in range(3):
                        if v[i] < lo[i]:
                            lo[i] = v[i]
                        if v[i] > hi[i]:
                            hi[i] = v[i]
    if files == 0 or lo[0] == float('inf'):
        return None
    return dict(mins=lo, maxs=hi, files=files, far=far)


NOT_DRAWN = ('_entities', '_clipmap', '_fx', 'collision', 'volume_decals')          # map files of triggers / clip / effects: not what the camera stands in


def heights(map_source, rect, skip=('preview',), keep=0.001):
    """(2026-12-08, mp_diesel: umbra and sun volumes 45,712 units tall from trigger and clip brushes at -16,384 .. 98,304, umbraconvert ground
    on for many minutes) the height of the DRAWN things inside rect: (lowest, highest) after dropping the `keep` share at each end, from
    the mesh vertices, brush points and origins of every .map but the trigger / clip / effect ones. None when nothing is there."""
    zs = []
    for p in Path(map_source).rglob('*.map'):
        if any(part.lower() in skip for part in p.parts) or 'gallery' in p.name.lower() or any(w in p.name.lower() for w in NOT_DRAWN):
            continue
        with open(p, encoding='utf8', errors='replace') as f:
            for line in f:
                m = _V.match(line) or _ORIGIN.match(line)
                pts = [m.groups()] if m else (_PLANE.findall(line) if line.lstrip().startswith('(') else [])
                for g in pts:
                    try:
                        v = [float(x) for x in g]
                    except ValueError:
                        continue
                    if rect[0] <= v[0] <= rect[2] and rect[1] <= v[1] <= rect[3] and max(abs(x) for x in v) <= LIMIT:
                        zs.append(v[2])
    if not zs:
        return None
    zs.sort()
    k = int(len(zs) * keep)
    return zs[k], zs[len(zs) - 1 - k]


def box(measured):
    """The inside of the sky box: what is placed plus a margin, no further out than the walls allow. Says what pokes out."""
    lo, hi = measured['mins'], measured['maxs']
    inner = LIMIT - WALL
    mins = [max(lo[0] - PAD_XY, -inner), max(lo[1] - PAD_XY, -inner), max(lo[2] - PAD_DOWN, -inner)]
    maxs = [min(hi[0] + PAD_XY, inner), min(hi[1] + PAD_XY, inner), min(hi[2] + PAD_UP, inner)]
    mins = [float(int(v // 16) * 16) for v in mins]
    maxs = [float(-int(-v // 16) * 16) for v in maxs]
    outside = [round(max(mins[i] - lo[i], hi[i] - maxs[i], 0.0), 1) for i in range(3)]
    return dict(mins=mins, maxs=maxs, content_mins=[round(v, 1) for v in lo], content_maxs=[round(v, 1) for v in hi], outside_by=outside)


def _brush(a, b, material='sky'):
    """One axis-aligned brush from corner a to corner b, every face sky (Radiant's own plane order and winding)."""
    (x0, y0, z0), (x1, y1, z1) = a, b
    f = lambda p, q, r: '( %g %g %g ) ( %g %g %g ) ( %g %g %g ) ' % (p + q + r) + material + ' 16 16 0 0 0 0 lightmap_gray 16384 16384 0 0 0 0'
    faces = [f((x1, y1, z0), (x0, y1, z0), (x0, y0, z0)),          # bottom (orientation checked against the template's own brushes)
             f((x0, y1, z1), (x1, y1, z1), (x0, y0, z1)),          # top
             f((x0, y0, z1), (x1, y0, z1), (x1, y0, z0)),          # -y
             f((x1, y1, z1), (x0, y1, z1), (x0, y1, z0)),          # +y
             f((x0, y1, z1), (x0, y0, z1), (x0, y0, z0)),          # -x
             f((x1, y0, z1), (x1, y1, z1), (x1, y1, z0))]          # +x
    gid = '{%s}' % str(uuid.uuid5(uuid.NAMESPACE_URL, 'cw_sky_box:' + repr((a, b, material)))).upper()
    return '{\n guid "%s"\n ' % gid + '\n '.join(faces) + '\n}\n'


def brushes(b):
    """Six sky brushes (floor, ceiling, four walls) around the inside b['mins'] .. b['maxs'], WALL thick."""
    (x0, y0, z0), (x1, y1, z1), w = b['mins'], b['maxs'], WALL
    parts = [((x0 - w, y0 - w, z0 - w), (x1 + w, y1 + w, z0)),          # floor
             ((x0 - w, y0 - w, z1), (x1 + w, y1 + w, z1 + w)),          # ceiling
             ((x0 - w, y0 - w, z0), (x0, y1 + w, z1)),                  # -x wall
             ((x1, y0 - w, z0), (x1 + w, y1 + w, z1)),                  # +x wall
             ((x0, y0 - w, z0), (x1, y0, z1)),                          # -y wall
             ((x0, y1, z0), (x1, y1 + w, z1))]                          # +y wall
    return ''.join('// brush cw_sky_%d\n' % i + _brush(a, c) for i, (a, c) in enumerate(parts))


def global_probe_box(cache):
    """Cold War's own extent of the map's sun volume: the global (sky) probe of a probe set carries CompiledOuterExtent (half-size) around its
    Position (Nuketown 2026-12-01: (-928, -699, 12994) +- (66970, 66355, 14654) = z -1660 .. 27648, against z -1792 .. 26464 measured from the
    package). -> dict(mins, maxs, source) or None. The half-size reading is inferred from that match, not from a decoded field name: said as such."""
    f = Path(cache) / 'source' / 'reflection_probes.json' if cache else None
    if not f or not f.is_file():
        return None
    import json
    try:
        rows = json.loads(f.read_text(encoding='utf8'))
    except ValueError:
        return None
    rows = rows if isinstance(rows, list) else rows.get('probes') or []
    for r in rows:
        ext, pos = r.get('CompiledOuterExtentMax'), r.get('Position')
        if not r.get('Guid') and pos and ext and any(abs(float(v)) > 0 for v in ext):
            inner = LIMIT - WALL          # Cold War's box may reach past BO3's +-65536 walls: only what BO3 can hold is asked for (its own walls are not content)
            lo = [max(float(pos[i]) - abs(float(ext[i])), -inner) for i in range(3)]
            hi = [min(float(pos[i]) + abs(float(ext[i])), inner) for i in range(3)]
            return dict(mins=lo, maxs=hi, source='Cold War global probe of sun volume %s set %s (extent read as half-size: inferred)' % (
                r.get('SunVolumeIndex'), r.get('ProbeDescriptorSlot')))
    return None


@_trace.step('sky box and lighting volumes')          # (2026-12-10) timed in the log: a user's step 16 took 4 min with no part timed
def for_package(final, name, say=print, cache=None):
    """The sky box entry for map.json: Cold War's own sun-volume extent (global probe) when the cache has it, grown to hold everything the package
    places (measured from its prefabs); None (said) when nothing could be measured."""
    root = Path(final) / 'bo3' / 'map_source' / '_prefabs'
    m = measure(root)
    g = global_probe_box(cache)
    if g:
        if m:
            grow = [round(max(g['mins'][i] - m['mins'][i], m['maxs'][i] - g['maxs'][i], 0.0)) for i in range(3)]
            say('sky box from %s: %s .. %s; what the package places reaches %s units past it on x / y / z%s' % (
                g['source'], [int(v) for v in g['mins']], [int(v) for v in g['maxs']], grow, ' (the box is grown to hold it)' if any(grow) else ''))
            m = dict(m, mins=[min(g['mins'][i], m['mins'][i]) for i in range(3)], maxs=[max(g['maxs'][i], m['maxs'][i]) for i in range(3)])
        else:
            m = dict(mins=g['mins'], maxs=g['maxs'], files=0, far=[])
    if not m:
        say('!! THE SKY BOX COULD NOT BE SIZED: no prefab of the package could be measured. The template\'s small sky box stays: '
            'ground lower than z -64 or further out than 2080 units WILL BE CUT AWAY when the map compiles.')
        return None
    b = box(m)
    b['brushes'] = brushes(b)
    b['far'] = m['far']
    b['from_cold_war'] = g
    if m['far']:
        say('!! %d points of the package lie beyond +-%d, where no Black Ops 3 sky box reaches; they are cut away when the map compiles: %s'
            % (len(m['far']), int(LIMIT), '; '.join(m['far'][:5])))
    say('sky box: inside %s .. %s (what the package places: %s .. %s, %d prefab files)' % (
        [int(v) for v in b['mins']], [int(v) for v in b['maxs']], [int(v) for v in b['content_mins']], [int(v) for v in b['content_maxs']], m['files']))
    if any(b['outside_by']):
        say('!! the sky box cannot reach everything the package places (walls stop at +-%d, as in Treyarch\'s maps): up to %s units on x / y / z '
            'stay outside and are cut away when the map compiles' % (int(LIMIT), b['outside_by']))
    return b


# The volumes the template brings are sized for its little room. Treyarch's mp_combine (map_source\_prefabs\mp\mp_combine\mp_combine_light.map,
# mp_combine.map): the sun volume spans nearly its whole sky box (grid_density 64), the umbra and fps-tool volumes only the play area.
SUN_GRID_DENSITY = '64'
PLAY_PAD_XY, PLAY_PAD_DOWN, PLAY_PAD_UP = 256.0, 128.0, 1024.0
SUN_PAD, SUN_DOWN, SUN_UP = 4096.0, 1024.0, 2560.0          # sun volume around the play area (2026-12-02)


def volume(mins, maxs, material):
    """one brush filling mins .. maxs, every face the volume's own tool material"""
    return '// brush 0\n' + _brush(tuple(mins), tuple(maxs), material)


def volumes(final, sky, play_rect, say=print):
    """map.json 'volumes': the sun volume = the inside of the sky box; umbra / fps-tool volumes = the play area (its ground and a storey of air).
    None for a volume that cannot be sized (said)."""
    out = {}
    if sky and play_rect:
        # 2026-12-02, Miami: the sky-sized sun volume (131,040 x 131,040 x 34,832 = 2.3 billion grid cells at 64; Treyarch's mp_combine is
        # 632 million) ran Radiant's lighting out of memory (std::bad_alloc, embree access violation). The play area + SUN_PAD on every
        # side instead, inside the sky box, from SUN_DOWN below its lowest ground to SUN_UP above its highest placement.
        h = heights(Path(final) / 'bo3' / 'map_source' / '_prefabs', play_rect)
        lo_z = (h[0] if h else sky['mins'][2]) - SUN_DOWN
        hi_z = (h[1] if h else sky['maxs'][2]) + SUN_UP
        mins = [max(sky['mins'][0], play_rect[0] - SUN_PAD), max(sky['mins'][1], play_rect[1] - SUN_PAD), max(sky['mins'][2], lo_z)]
        maxs = [min(sky['maxs'][0], play_rect[2] + SUN_PAD), min(sky['maxs'][1], play_rect[3] + SUN_PAD), min(sky['maxs'][2], hi_z)]
        mins = [float(int(v // 64) * 64) for v in mins]
        maxs = [float(-int(-v // 64) * 64) for v in maxs]
        cells = (maxs[0] - mins[0]) * (maxs[1] - mins[1]) * (maxs[2] - mins[2]) / float(SUN_GRID_DENSITY) ** 3
        out['volume_sun'] = dict(mins=mins, maxs=maxs, brush=volume(mins, maxs, 'sun_volume'), keys=dict(grid_density=SUN_GRID_DENSITY))
        say('sun volume: the play area + %d units, x %d .. %d, y %d .. %d, z %d .. %d, grid density %s (%.1f million grid cells; the sky-sized one '
            'ran lighting out of memory on Miami)' % (SUN_PAD, mins[0], maxs[0], mins[1], maxs[1], mins[2], maxs[2], SUN_GRID_DENSITY, cells / 1e6))
    elif sky:
        out['volume_sun'] = dict(mins=sky['mins'], maxs=sky['maxs'], brush=volume(sky['mins'], sky['maxs'], 'sun_volume'), keys=dict(grid_density=SUN_GRID_DENSITY))
        say('!! sun volume: no play area is known, so it fills the sky box (grid density %s): on a big map lighting can run out of memory; '
            'shrink it to the play area in Radiant' % SUN_GRID_DENSITY)
    else:
        say('!! THE SUN VOLUME WAS NOT SIZED (no sky box): the template\'s 4096-unit one stays; outside it there is no sun shadow or sun lighting.')
    if play_rect:
        h = heights(Path(final) / 'bo3' / 'map_source' / '_prefabs', play_rect)
        if h:
            mins = [play_rect[0] - PLAY_PAD_XY, play_rect[1] - PLAY_PAD_XY, h[0] - PLAY_PAD_DOWN]
            maxs = [play_rect[2] + PLAY_PAD_XY, play_rect[3] + PLAY_PAD_XY, h[1] + PLAY_PAD_UP]
            mins = [float(int(v // 16) * 16) for v in mins]
            maxs = [float(-int(-v // 16) * 16) for v in maxs]
            for cls, mat in (('umbra_volume', 'umbra_volume'), ('volume_fpstool', 'volume_fpstool')):
                out[cls] = dict(mins=mins, maxs=maxs, brush=volume(mins, maxs, mat))
            say('umbra and fps-tool volumes: the play area, x %d .. %d, y %d .. %d, z %d .. %d' % (mins[0], maxs[0], mins[1], maxs[1], mins[2], maxs[2]))
    if 'umbra_volume' not in out:
        say('!! THE UMBRA VOLUME WAS NOT SIZED (no play area): the template\'s one stays; outside it the game does no occlusion culling.')
    return out
