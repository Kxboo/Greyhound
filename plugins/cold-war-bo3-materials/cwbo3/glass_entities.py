r"""TEST (2026-12-12, off by default): Cold War's window glass (`glass` entities) placed in Black Ops 3.

What was missing (Raid audit 12-12, research notes raid_dropped_20261212, section 5): every Cold War window pane is a
`glass` entity that names a BRUSH MODEL (its pane: geometry + brushes, stored around the entity's own origin). The world part exports each brush
model as <map>_world_bm<N> but leaves it out of the world prefab ("its place on the map is not read yet"), the entity translator leaves `glass`
out (BO3 has no glass entity in Radiant), and the clip map leaves the brush-model brushes out. Result: the windows are open holes with no
collision (Raid 46 panes, Drive 8).

What this does: for every `glass` entity whose brush model the world part exported:
  - a misc_model of <map>_world_bm<N> at the entity's origin and angles (the pane as Cold War draws it, its own glass material);
  - its brushes, moved from the entity's frame to the map, as world brushes with BO3's stock `glass_clip` (art_assets\t6_legacy\texture_assets\
    clip.gdt; Cold War's glass contents 0x130210 = BO3 glass_clip, bo3-clip-materials-measured): players and AI are stopped like at a window.
All in ONE prefab <map>_cw_glass.map (layer "<map> glass (TEST)"), placed by the map prefab: delete that layer in Radiant to take it out.
Not carried: Cold War's shattering (BO3's breakable glass is a different system: the panes are solid and do not break).

(2026-12-13, the user's swim_water_break_glass_example.map: "im exporting with glass hoping for the glass ent") BREAKABLE is the switch's
first setting now, done as Treyarch does it (map_source\_prefabs\mp\mp_combine\geo\mp_combine_residential_small_window.map): one
`"classname" "glass"` entity per pane brush, `"type" "glass_t7_clear_mp"` (BO3's one shipped glass type, texture_assets\t7_glass.gdt: health
120, cracked + shard materials, shatter effect destruct\fx_dest_window_glass_edge, glass sounds), the brush with t7_glass_dirty_streaks on
every side (the type's baseMaterial, as Treyarch's brush). Radiant makes the `glass` class from the glass asset (bin\t7.def.json
template_glass, key "type"). No pane model on top: it would stay in the air after the glass breaks. The look is BO3's glass, not Cold War's
own pane material (a glass type of our own with Cold War's material is the next step). CWBO3_GLASS=solid keeps the first version above.

Switch: export with CWBO3_GLASS=1 (needs the "Entities + sounds" extra), or `cw_bo3.py patch ... --steps glass` on any package.
"""
import json
import math
import uuid
from pathlib import Path

CLIP_MATERIAL = 'glass_clip'
LAYER = 'glass (TEST)'
GLASS_TYPE = 'glass_t7_clear_mp'          # BO3's shipped glass type (texture_assets\t7_glass.gdt)
GLASS_MATERIAL = 't7_glass_dirty_streaks'          # its baseMaterial: the brush sides, as Treyarch's glass brushes


def mode():
    """the switch CWBO3_GLASS: 'breakable' (unset = the default since 2026-12-13 4 pm, the user: "glass ents ... should be default on now";
    1 / on / breakable), 'solid' (the first version: pane model + glass_clip), or None (0 / off / no)"""
    import os
    v = (os.environ.get('CWBO3_GLASS') or '').strip().lower()
    if v in ('0', 'off', 'no', 'none', 'false'):
        return None
    if v == 'solid':
        return 'solid'
    return 'breakable'


def _angles_matrix(a):
    """Radiant angles (pitch, yaw, roll) -> rows of the rotation (forward, left, up) as Quake's AngleVectors"""
    p, y, r = (math.radians(float(x)) for x in (list(a or [0, 0, 0]) + [0, 0, 0])[:3])
    sp, cp, sy, cy, sr, cr = math.sin(p), math.cos(p), math.sin(y), math.cos(y), math.sin(r), math.cos(r)
    fwd = (cp * cy, cp * sy, -sp)
    right = (-sr * sp * cy + cr * sy, -sr * sp * sy - cr * cy, -sr * cp)
    up = (cr * sp * cy + sr * sy, cr * sp * sy - sr * cy, cr * cp)
    return fwd, tuple(-x for x in right), up


def to_world(plane, origin, angles):
    """a plane n . x = d in the entity's frame -> the same plane on the map: n' = R n, d' = d + n' . origin"""
    f, l, u = _angles_matrix(angles)
    n = plane[:3]
    nw = tuple(f[i] * n[0] + l[i] * n[1] + u[i] * n[2] for i in range(3))
    return list(nw) + [plane[3] + sum(nw[i] * float(origin[i]) for i in range(3))]


def brush_models(final):
    """{Cold War brush model number: exported BO3 model} from the world part's report"""
    out = {}
    for wr in Path(final, 'report').rglob('world_report.json'):
        try:
            for m in json.loads(wr.read_text(encoding='utf8')).get('models') or []:
                if m.get('brush_model') and m.get('model'):
                    out[int(m['brush_model'])] = m['model']
        except (OSError, ValueError):
            pass
    return out


def build(rows, models, name, how='breakable'):
    """-> (prefab text or None, ledger dict). how: 'breakable' (BO3 glass entities) or 'solid' (pane models + glass_clip brushes)"""
    from .entity_translate import side, _val
    glass = [r for r in rows if str((r.get('keys') or {}).get('classname', '')).lower() == 'glass']
    led = dict(glass=len(glass), placed=0, brushes=0, no_model=[], no_brushes=0, types={}, how=how)
    if how == 'breakable':
        return _breakable(glass, name, led, side, _val)
    ents, world = [], []
    for r in glass:
        k = r.get('keys') or {}
        led['types'][k.get('type', '?')] = led['types'].get(k.get('type', '?'), 0) + 1
        bm = r.get('brush_model')
        mdl = models.get(int(bm)) if bm not in (None, '') else None
        if not mdl:
            led['no_model'].append('entity %s (brush model %s): its pane was not exported by the world part' % (r.get('index'), bm))
            continue
        o, a = r.get('origin') or [0, 0, 0], r.get('angles') or [0, 0, 0]
        g = str(uuid.uuid5(uuid.NAMESPACE_URL, '%s/glass/%s' % (name, r.get('index')))).upper()
        e = ['{', 'guid "{%s}"' % g, 'layer "000_Global/%s %s"' % (name, LAYER), '"classname" "misc_model"', '"model" "%s"' % mdl,
             '"origin" "%s"' % _val(list(o))]
        if any(abs(float(x)) > 1e-6 for x in a):
            e.append('"angles" "%s"' % _val(list(a)))
        e += ['"cw_source" "glass entity %s, brush model %s, %s"' % (r.get('index'), bm, k.get('type', '?')), '}']
        ents.append(e)
        led['placed'] += 1
        bl = r.get('brushes') or []
        if not bl:
            led['no_brushes'] += 1
        for b in bl:
            planes = [to_world(p, o, a) for p in b['planes']]
            world.append(['{', 'layer "000_Global/%s %s"' % (name, LAYER)] + [side(p[:3], p[3], CLIP_MATERIAL) for p in planes] + ['}'])
            led['brushes'] += 1
    if not ents:
        return None, led
    lines = ['iwmap 4', '"000_Global" flags  active', '"000_Global/%s %s" flags  expanded' % (name, LAYER), '// entity 0', '{',
             '"classname" "worldspawn"']
    for n, b in enumerate(world):
        lines += ['// brush %d' % n] + b
    lines.append('}')
    for n, e in enumerate(ents, 1):
        lines += ['// entity %d' % n] + e
    return '\r\n'.join(lines) + '\r\n', led


def _breakable(glass, name, led, side, _val):
    """one BO3 glass entity per pane brush (Treyarch's way, module text) -> (prefab text or None, ledger)"""
    ents = []
    led['glass_type'] = GLASS_TYPE
    for r in glass:
        k = r.get('keys') or {}
        led['types'][k.get('type', '?')] = led['types'].get(k.get('type', '?'), 0) + 1
        o, a = r.get('origin') or [0, 0, 0], r.get('angles') or [0, 0, 0]
        bl = r.get('brushes') or []
        if not bl:
            led['no_brushes'] += 1
            continue
        for j, b in enumerate(bl):
            g = str(uuid.uuid5(uuid.NAMESPACE_URL, '%s/glass/%s/%d' % (name, r.get('index'), j))).upper()
            planes = [to_world(p, o, a) for p in b['planes']]
            ents.append(['{', 'guid "{%s}"' % g, 'layer "000_Global/%s %s"' % (name, LAYER), '"classname" "glass"', '"_color" "1 0 0"',
                         '"type" "%s"' % GLASS_TYPE, '"cw_source" "glass entity %s, brush model %s, %s"' % (r.get('index'), r.get('brush_model'), k.get('type', '?')),
                         '// brush 0', '{'] + [side(p[:3], p[3], GLASS_MATERIAL) for p in planes] + ['}', '}'])
            led['brushes'] += 1
        led['placed'] += 1
    if not ents:
        return None, led
    lines = ['iwmap 4', '"000_Global" flags  active', '"000_Global/%s %s" flags  expanded' % (name, LAYER), '// entity 0', '{',
             '"classname" "worldspawn"', '}']
    for n, e in enumerate(ents, 1):
        lines += ['// entity %d' % n] + e
    return '\r\n'.join(lines) + '\r\n', led


def apply(final, name, cache, say=print, zone=None):
    """the package gets <map>_cw_glass.map beside its entities prefab, placed by the map prefab, and report/glass.json -> ledger or None"""
    from . import entity_translate
    final = Path(final)
    rows, source = entity_translate.rows_for(Path(cache), say, zone)
    models = brush_models(final)
    how = mode() or 'breakable'          # a patch step asked by name: breakable unless CWBO3_GLASS=solid
    text, led = build(rows or [], models, name, how)
    led['source'] = source
    rdir = final / 'report'
    rdir.mkdir(parents=True, exist_ok=True)
    (rdir / 'glass.json').write_text(json.dumps(led, indent=1), encoding='utf8')
    if not led['glass']:
        say('glass (TEST): this map has no Cold War glass entities')
        return led
    for x in led['no_model']:
        say('   !! glass (TEST): %s' % x)
    if text is None:
        say('!! glass (TEST): none of the %d glass panes could be placed (see above)' % led['glass'])
        return led
    masters = list((final / 'bo3' / 'map_source' / '_prefabs').rglob(name + '_cold_war.map'))
    if not masters:
        say('!! glass (TEST): the map prefab is not in the package: the glass prefab is not written')
        return None
    master = masters[0]
    pf = master.parent / 'glass' / ('%s_cw_glass.map' % name)
    pf.parent.mkdir(parents=True, exist_ok=True)
    pf.write_bytes(text.encode('utf8'))
    rel = '_prefabs/' + pf.relative_to(final / 'bo3' / 'map_source' / '_prefabs').as_posix()
    from .patch import _append
    body = '\n'.join(['guid "{%s}"' % str(uuid.uuid5(uuid.NAMESPACE_URL, name + '/prefab/glass')).upper(), 'layer "000_Global/%s %s"' % (name, LAYER),
                      '"classname" "misc_prefab"', '"angles" "0 0 0"', '"model" "%s"' % rel, '"origin" "0 0 0"'])
    added, _had = _append(master, [body], {'000_Global/%s %s' % (name, LAYER)}, say)
    if how == 'breakable':
        say('glass (TEST): %d of %d Cold War window panes are BREAKABLE BO3 glass (%d glass entities, type %s, Cold War types %s) -> %s%s' % (
            led['placed'], led['glass'], led['brushes'], GLASS_TYPE, ', '.join('%s x%d' % kv for kv in sorted(led['types'].items())), rel,
            '' if added else ' (the prefab was already placed)'))
        if led['no_brushes']:
            say('   !! glass (TEST): %d panes have no brushes in Cold War: NOT placed (a glass entity is its brush)' % led['no_brushes'])
        return led
    say('glass (TEST): %d of %d Cold War window panes placed (%s), %d glass_clip brushes -> %s%s' % (
        led['placed'], led['glass'], ', '.join('%s x%d' % kv for kv in sorted(led['types'].items())), led['brushes'], rel,
        '' if added else ' (the prefab was already placed)'))
    if led['no_brushes']:
        say('   !! glass (TEST): %d panes have no brushes in Cold War: drawn, but nothing stops a player there' % led['no_brushes'])
    return led
