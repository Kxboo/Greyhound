"""A Radiant prefab that places every model of a set once, in rows, so the whole set can be looked at by dropping one prefab into a map.

    map_source/_prefabs/<set>/<set>_gallery.map      misc_model entities, angles zero, smallest models first, 64 units between neighbours

Each model stands on z = 0 centred on its row position, from its bounds when they are known (XMODEL_EXPORT / CAST); a model known only as
XMODEL_BIN gets a 256-unit cell. Editor review only: nothing here is compiled or scripted.
"""
import uuid
from pathlib import Path

GAP, ROW, UNKNOWN = 64.0, 4096.0, 256.0


def layout(models):
    """models: [(name, bounds or None)] -> [(name, (x, y, z), cell size)]"""
    rows = []
    for name, bb in models:
        if bb:
            (x0, y0, z0), (x1, y1, z1) = bb
            rows.append((max(x1 - x0, y1 - y0, 16.0), name, ((x0 + x1) / 2, (y0 + y1) / 2, z0)))
        else:
            rows.append((UNKNOWN, name, (0.0, 0.0, 0.0)))
    rows.sort(key=lambda r: (r[0], r[1].lower()))
    out, x, y, depth = [], 0.0, 0.0, 0.0
    for size, name, (cx, cy, base) in rows:
        if x and x + size > ROW:
            x, y, depth = 0.0, y + depth + GAP, 0.0
        out.append((name, (x + size / 2 - cx, y + size / 2 - cy, -base), size))
        x += size + GAP
        depth = max(depth, size)
    return out


def write(out, set_name, models):
    """models: [(bo3 model name, bounds or None)] -> path of the prefab written, or None when there are no models"""
    if not models:
        return None
    lines = ['iwmap 4', '"000_Global" flags  active', '"000_Global/%s gallery" flags  expanded' % set_name, '// entity 0', '{', '"classname" "worldspawn"', '}']
    for i, (name, (x, y, z), _size) in enumerate(layout(models)):
        guid = str(uuid.uuid5(uuid.NAMESPACE_URL, set_name + '/gallery/' + name)).upper()
        lines += ['// entity %d' % (i + 1), '{', 'guid "{%s}"' % guid, 'layer "000_Global/%s gallery"' % set_name, '"classname" "misc_model"', '"angles" "0 0 0"',
                  '"model" "%s"' % name, '"origin" "%.3f %.3f %.3f"' % (x, y, z), '"static" "1"', '}']
    p = Path(out) / 'map_source' / '_prefabs' / set_name / ('%s_gallery.map' % set_name)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text('\n'.join(lines) + '\n', encoding='utf8', newline='\n')
    return p
