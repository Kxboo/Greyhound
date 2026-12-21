r"""Black Ops 3's game entity table (1,024): every game entity the map will have, counted from the map files it really places.

Why (2026-12-09, the user: "how is the map ent limit handled, remember we ran into that"): zm_nuke_b (12-06) and mp_miami (12-03) stopped with
"G_Spawn: no free entities". Each source of game entities was counted on its own (the entity translator's "game entities: N of 1024", the
script model warning above 600), so together they could pass 1,024 with no warning at all. Here ONE total over everything the map places:
the template's map (with its prefabs), the Cold War models prefab and every prefab it places (entities, siege, ropes, ...), each prefab
counted on its own line so the biggest is easy to delete in Radiant. The game's own scripts spawn more at run time (players, zombies, weapons,
effects): HEADROOM is kept free for them.

What counts (the entity translator's rule, rules/cw_entity_recipes.json server_entity): trigger_* (not client-only triggers: spawnflags 128
without 2048), info_volume, script_model, script_brushmodel, script_origin, script_vehicle*, actor_* / *spawner*, zbarrier_*, mp_* spawn points
(counted as the translator counts them), info_player_start. Not: misc_model (static models), script_struct, lights, probes, volumes, nodes,
misc_prefab itself (its contents are counted), worldspawn.
"""
import re
from pathlib import Path

LIMIT = 1024                 # the usual Call of Duty game entity table (MAX_GENTITIES); not measured on BO3
HEADROOM = 256               # kept free for what the game spawns while it runs (players, zombies, weapons, pick-ups)
_KV = re.compile(r'^\s*"([^"]*)"\s+"([^"]*)"\s*$')


def is_game_entity(cls, keys):
    c = (cls or '').lower()
    if c.startswith('trigger_'):
        try:
            sf = int(keys.get('spawnflags') or 0)
        except ValueError:
            sf = 0
        return not (sf & 128 and not sf & 2048)          # client-only triggers do not take a game entity
    return (c in ('info_volume', 'script_model', 'script_brushmodel', 'script_origin', 'info_player_start')
            or c.startswith(('script_vehicle', 'actor_', 'zbarrier_', 'mp_')) or 'spawner' in c)


def read_entities(path):
    """[(classname, keys)] of one .map file (iwmap text; brushes / patches inside an entity are skipped)"""
    out, depth, keys = [], 0, None
    with open(path, encoding='utf8', errors='replace') as f:
        for line in f:
            s = line.strip()
            if s == '{':
                depth += 1
                if depth == 1:
                    keys = {}
            elif s == '}':
                if depth == 1 and keys is not None:
                    out.append((keys.get('classname', ''), keys))
                    keys = None
                depth = max(depth - 1, 0)
            elif depth == 1 and keys is not None:
                m = _KV.match(line)
                if m:
                    keys[m.group(1)] = m.group(2)
    return out


def count(top, roots, label=None, seen=None, rows=None):
    """game entities of the map file TOP and every prefab it places, one row per file: rows = [(label, file, own count, classes)].
    roots: map_source folders a prefab path is looked up in, in order (the package's first, then Black Ops III's)."""
    seen = set() if seen is None else seen
    rows = [] if rows is None else rows
    top = Path(top)
    key = str(top.resolve()).lower()
    if key in seen:
        return rows
    seen.add(key)
    own, classes, prefabs = 0, {}, []
    for cls, keys in read_entities(top):
        if cls == 'misc_prefab' and keys.get('model'):
            prefabs.append(keys['model'])
        elif is_game_entity(cls, keys):
            own += 1
            classes[cls] = classes.get(cls, 0) + 1
    rows.append((label or top.name, top, own, classes))
    for rel in prefabs:
        for r in roots:
            p = Path(r) / rel.replace('\\', '/')
            if p.is_file():
                count(p, roots, rel.replace('\\', '/'), seen, rows)
                break
        else:
            rows.append((rel, None, 0, {}))          # a prefab not found here (the game's own, or not installed yet): said by the caller
    return rows


def template_map(bo3, template, kind):
    if not bo3 or not template:
        return None
    p = Path(bo3) / 'rex' / 'templates' / template / 'map_source' / kind / 'template.map'
    return p if p.is_file() else None


def budget(package, name, kind, bo3=None, template=None):
    """the whole map's game entities: dict(total, rows, template, missing). package = the ..._bo3_package folder"""
    package = Path(package)
    ms = package / 'bo3' / 'map_source'
    roots = [ms] + ([Path(bo3) / 'map_source'] if bo3 else [])
    rows = []
    tpl = template_map(bo3, template, kind)
    if tpl is not None:
        count(tpl, roots + [tpl.parent.parent], 'the template "%s" (its own map)' % template, rows=rows)
    top = ms / '_prefabs' / 'cold_war' / name / ('%s_cold_war.map' % name)
    if top.is_file():
        count(top, roots, 'the Cold War models prefab (%s_cold_war.map)' % name, rows=rows)
    total = sum(r[2] for r in rows)
    # (2026-12-10, mp_tundra: 937 counted, 720 of them spawn points of 8 game modes) Black Ops 3's multiplayer scripts DELETE the spawn
    # points of every mode not being played when the match starts (t7 scripts/mp/gametypes/_spawning.gsc remove_unused_spawn_entities, the
    # classes in MODE_SPAWNS). So all of them exist only while the map loads (that total must fit LIMIT itself); while it runs: the rest +
    # the biggest one mode's spawns + team deathmatch's (several modes fall back on them), which must leave HEADROOM free.
    by_mode = {}
    for r in rows:
        for c, n in r[3].items():
            m = mode_of_spawn(c)
            if m:
                by_mode[m] = by_mode.get(m, 0) + n
    spawns = sum(by_mode.values())
    keep = max([by_mode[m] + (by_mode.get('tdm', 0) if m != 'tdm' else 0) for m in by_mode] or [0])
    running = total - spawns + keep
    return dict(total=total, running=running, spawns_by_mode=by_mode, limit=LIMIT, headroom=HEADROOM, rows=rows, template=bool(tpl),
                top=top.is_file(), missing=[r[0] for r in rows if r[1] is None])


# the spawn classes BO3's remove_unused_spawn_entities deletes when their mode is not played (t7 _spawning.gsc), by mode
MODE_SPAWNS = {
    'dm': ('mp_dm_spawn',),
    'tdm': ('mp_tdm_spawn', 'mp_tdm_spawn_allies_start', 'mp_tdm_spawn_axis_start') + tuple('mp_tdm_spawn_team%d_start' % i for i in range(1, 7)),
    'ctf': ('mp_ctf_spawn_allies_start', 'mp_ctf_spawn_axis_start', 'mp_ctf_spawn_allies', 'mp_ctf_spawn_axis'),
    'dom': ('mp_dom_spawn_allies_start', 'mp_dom_spawn_axis_start', 'mp_dom_spawn_flag_a', 'mp_dom_spawn_flag_b', 'mp_dom_spawn_flag_c', 'mp_dom_spawn'),
    'sab': ('mp_sab_spawn_allies_start', 'mp_sab_spawn_axis_start', 'mp_sab_spawn_allies', 'mp_sab_spawn_axis'),
    'sd': ('mp_sd_spawn_attacker', 'mp_sd_spawn_defender'),
    'dem': ('mp_dem_spawn_attacker_start', 'mp_dem_spawn_defender_start', 'mp_dem_spawn_attacker', 'mp_dem_spawn_defender',
            'mp_dem_spawn_defender_a', 'mp_dem_spawn_defender_b', 'mp_dem_spawn_attacker_remove_a', 'mp_dem_spawn_attacker_remove_b'),
}
_MODE_OF = {c: m for m, cs in MODE_SPAWNS.items() for c in cs}


def mode_of_spawn(cls):
    return _MODE_OF.get((cls or '').lower())


def too_many(b):
    """True when the map may run out of game entities: at load (every entity) or while it runs (one mode's spawns)"""
    return b['total'] > LIMIT or b.get('running', b['total']) > LIMIT - HEADROOM


def split_script_models(master, name, say=print):
    """(2026-12-09, the user: "a separate prefab for those too many ent ones so they are easy to delete") the named script models
    ("cw_kind" "named for scripts") move out of the models prefab into entities/<map>_cw_script_models.map, placed by the models prefab as ONE
    prefab: one Delete in Radiant removes them all. Run at the end of the export, after every step that edits placements in the models prefab
    (colour sets, vehicle poses). Line endings and every other entity are kept; -> how many moved."""
    master = Path(master)
    raw = master.read_bytes()
    text = raw.decode('utf8')
    nl = '\r\n' if '\r\n' in text else '\n'
    lines = text.split(nl)
    keep, moved, block, depth = [], [], [], 0
    for ln in lines:
        s = ln.strip()
        if depth == 0 and s.startswith('// entity '):
            block = [ln]
            continue
        if s == '{':
            depth += 1
            if depth == 1 and not block:
                block = []
            if depth == 1:
                block.append(ln)
                continue
        if depth >= 1:
            block.append(ln)
            if s == '}':
                depth -= 1
                if depth == 0:
                    body = nl.join(block)
                    named = '"classname" "script_model"' in body and '"cw_kind" "named for scripts"' in body
                    (moved if named else keep).append(block)
                    block = []
            continue
        if block:          # a '// entity' line that no block followed
            keep.append(block)
            block = []
        keep.append([ln])
    if not moved:
        return 0
    layers = sorted({m.group(1) for b in moved for m in [re.search(r'^layer "([^"]+)"', nl.join(b), re.M)] if m})
    out_keep, n = [], 0
    for b in keep:
        for ln in b:
            if ln.strip().startswith('// entity '):
                ln = '// entity %d' % n
                n += 1
            if any(ln.strip() == '"%s" flags  expanded' % x for x in layers):
                continue          # the moved layers are declared in their own file
            out_keep.append(ln)
    sm = master.parent / 'entities' / ('%s_cw_script_models.map' % name)
    sm.parent.mkdir(parents=True, exist_ok=True)
    old_blocks, old_layers = [], []
    if sm.is_file():          # a later patch (attached parts) added more: merged, a guid already there is not written twice
        prev = sm.read_bytes().decode('utf8')
        old_layers = re.findall(r'^"([^"]+)" flags  expanded', prev, re.M)
        old_blocks = [b for b in re.split(r'(?m)^// entity \d+\r?$', prev)[1:] if '"classname" "worldspawn"' not in b]
        have = set(re.findall(r'^guid "\{([^}]+)\}"', prev, re.M))
        moved = [b for b in moved if (re.search(r'^guid "\{([^}]+)\}"', nl.join(b), re.M) or [None, None])[1] not in have]
        layers = sorted(set(layers) | set(old_layers))
    body = ['iwmap 4', '"000_Global" flags  active'] + ['"%s" flags  expanded' % x for x in layers] + ['// entity 0', '{', '"classname" "worldspawn"', '}']
    k = 1
    for blk in old_blocks:
        body.append('// entity %d' % k)
        body += blk.strip('\r\n').replace('\r\n', '\n').split('\n')
        k += 1
    for b in moved:
        for ln in b:
            if ln.strip().startswith('// entity '):
                body.append('// entity %d' % k)
                k += 1
            else:
                body.append(ln)
    sm.write_bytes((nl.join(body) + nl).encode('utf8'))
    master.write_bytes(nl.join(out_keep).encode('utf8'))
    import uuid
    from .patch import _append
    rel = '_prefabs/' + sm.relative_to(master.parents[2]).as_posix()
    guid = str(uuid.uuid5(uuid.NAMESPACE_URL, name + '/prefab/script_models')).upper()
    _append(master, [nl.join(['guid "{%s}"' % guid, 'layer "000_Global/%s script models"' % name, '"classname" "misc_prefab"', '"angles" "0 0 0"',
                              '"model" "%s"' % rel, '"origin" "0 0 0"'])], {'000_Global/%s script models' % name}, say)
    say('script models: the %d named for scripts are their own prefab now, %s (one Delete in Radiant removes them all)' % (len(moved), rel))
    return len(moved)


def report_lines(b, name):
    """the lines for the export log and READ ME; the first one says the verdict"""
    total, room = b['total'], LIMIT - HEADROOM
    running = b.get('running', total)
    bad = too_many(b)
    if running != total:
        head = ('GAME ENTITIES: %d while the map loads (of Black Ops 3\'s %d), %d while a match runs (%d kept free for what the game spawns): %s'
                % (total, LIMIT, running, HEADROOM, 'TOO MANY - the map may stop with "G_Spawn: no free entities"' if bad else 'fits'))
    else:
        head = ('GAME ENTITIES: %d of Black Ops 3\'s %d (%d kept free for what the game spawns while it runs): %s'
                % (total, LIMIT, HEADROOM, 'TOO MANY - the map may stop with "G_Spawn: no free entities"' if bad else 'fits'))
    out = [('!! ' if bad else '') + head]
    if b.get('spawns_by_mode'):
        out.append('   spawn points by mode: %s; Black Ops 3 deletes the modes not being played when a match starts (the running count keeps the '
                   'biggest mode + team deathmatch)' % ', '.join('%s %d' % kv for kv in sorted(b['spawns_by_mode'].items(), key=lambda kv: -kv[1])))
    for label, f, own, classes in sorted(b['rows'], key=lambda r: -r[2]):
        if own:
            out.append('   %5d  %s  (%s)' % (own, label, ', '.join('%s %d' % kv for kv in sorted(classes.items(), key=lambda kv: -kv[1])[:5])))
    if not b['template']:
        out.append('   (the template\'s own entities are not counted: its map was not found; they are usually under 100)')
    for m in b['missing']:
        out.append('   (not counted: the prefab %s was not found)' % m)
    if bad:
        out.append('   To fit: delete the biggest prefab above in Radiant (select it in the map, Delete), or the layers inside it you do not need; then compile again.')
    return out
