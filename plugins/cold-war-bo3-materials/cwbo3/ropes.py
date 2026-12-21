"""Ropes and wires (2026-12-06): Cold War's `rope` entities as Black Ops 3 `rope` entities, end points included.

A Cold War rope entity has BO3's own keys (length, length_scale, width, ropemodel, slice_count, wind / bullet / explosion_force_scale,
spawnflags 16 = NO_PHYSICS) but its `target` names a prefab info_null the map compile removed: the end point is in no entity. It IS in the
map's zone: a table of 488-byte rope records, one per rope entity, in entity order. Decoded on mp_nuketown6 (29 of 29):
    start - 12   end point   (3 floats)
    start + 0    start point (3 floats, = the entity record's position)
    start + 40   length      (= length x length_scale; = the span when the entity has no length: pulled straight)
    start + 56   wind / bullet / explosion force scales (3 floats)
    start + 80   width
    start + 108  slice count (int)
Records are found by each rope's own start point and accepted only when the length field agrees with the entity's keys (or the span).

Black Ops 3: classname `rope` (bin\\t7.def.json), its end an `info_null` it targets. Radiant and the game simulate the rope themselves;
`length` and `length_scale` give the sag.
THE MATERIAL (2026-12-06, 5:25 am): Cold War's rope entities and rope records name no material (the 488-byte record holds only numbers,
also in the running game: live vs zone only a state word and one link differ), and its worldspawn has no ropematerial: every rope draws
the engine's default rope material. Black Ops 3's default is the material `mc/rope` in core_gfx (zone_source/all/assetlist/core_gfx.csv,
shader set mc/rope, pictures decal_thickrope1); Cold War has a material of the same name, `mc/rope`, in core_bootstrap (the first zone it
loads): pictures global_rope_fast_c / _n (a dark brown braid, 64x64), colour tint 1 1 1. That is what the ropes draw with.
(Before 5:25 am this module guessed mc/t7_rope_nylon_02, the only rope-named material in core_common; it was never synced or shipped.)
It is taken from the game files (gamepictures.materials, offline) and converted like any material, then renamed cw_rope (BO3's own `rope`
already exists) with BO3's `rope` material type (techsetdefs_stable/geometry/rope.techsetdef); every BO3 rope gets "material" "cw_rope".
The colour lives in the material (its pictures and colorTint), not on the rope entity: BO3's rope has no colour key.
"""
import json
import math
import re
import shutil
import struct
from pathlib import Path
from . import trace as _trace

REC = 488
ROPE_MATERIAL = 'mc/rope'          # Cold War's default rope material, in core_bootstrap (module text "THE MATERIAL")
BO3_ROPE_MATERIAL = 'cw_rope'      # its BO3 name: BO3's own default is already called `rope`
BO3_ROPE_TYPE = 'rope'             # BO3's rope material type (techsetdefs_stable/geometry/rope.techsetdef)


def _as_bo3_rope(gdt_text, cw_name, bo3_name=BO3_ROPE_MATERIAL):
    """the converted GDT text with the rope material renamed to BO3_ROPE_MATERIAL and given BO3's rope material type -> (text, done?)"""
    head = '"%s" ( "material.gdf" )' % cw_name
    i = gdt_text.find(head)
    if i < 0:
        return gdt_text, False
    j = gdt_text.find('}', i)
    entry = gdt_text[i:j]
    new = entry.replace(head, '"%s" ( "material.gdf" )' % bo3_name, 1)
    new, n = re.subn(r'"materialType" "[^"]*"', '"materialType" "%s"' % BO3_ROPE_TYPE, new, count=1)
    return gdt_text[:i] + new + gdt_text[j:], n == 1


def rope_material(final, name, say=print, cw_name=ROPE_MATERIAL, bo3_name=BO3_ROPE_MATERIAL):
    """a Cold War rope material into the package (its GDT + pictures) as a BO3 rope material: Cold War's default, or (2026-12-12, mp_rush:
    14 of 80 ropes name their own, base_metal_cable_rope_enabled_01 / techrope_powerlines_dark) a rope's own -> (BO3 name or None, why not)"""
    from . import convert, gamepictures, package
    ROPE, BO3 = cw_name, bo3_name
    work = Path(final) / '_cwwork' / ('rope_material_' + re.sub(r'[^A-Za-z0-9_]', '_', bo3_name))
    if work.exists():
        shutil.rmtree(work, ignore_errors=True)
    root, line = gamepictures.materials([ROPE], work / 'from_game', say)
    if not root:
        return None, 'Cold War\'s rope material %s could not be taken from the game files: %s' % (ROPE, line)
    # (2026-12-12) one definition file per rope material: the second material's file replaced the first's (and the default's) when they shared one
    set_name = name + '_cw_ropes' + ('' if BO3 == BO3_ROPE_MATERIAL else '_' + BO3[len('cw_rope_'):] if BO3.startswith('cw_rope_') else '_' + BO3)
    res = convert.run([str(root)], work / set_name, set_name, say=lambda *_: None, image_roots=[str(root)])
    conv = {r['name'].split('/', 1)[-1]: r for r in res.get('report') or []}
    c = conv.get(ROPE.split('/', 1)[-1])
    if not c or not c.get('bo3'):
        return None, 'Cold War\'s rope material %s was not converted (%s)' % (ROPE, (c or {}).get('status', 'no report'))
    made = work / set_name / 'source_data' / (set_name + '.gdt')
    raw = made.read_bytes() if made.is_file() else b''
    text, ok = _as_bo3_rope(raw.decode('utf8', 'replace'), c['bo3'], BO3)
    if not ok:
        return None, 'Cold War\'s rope material %s was converted, but its GDT entry "%s" could not be made a BO3 rope material' % (ROPE, c['bo3'])
    made.write_bytes(text.encode('utf8'))
    bo3 = Path(final) / 'bo3'
    for sub in ('source_data', 'texture_assets'):
        d = work / set_name / sub
        for src in sorted(d.rglob('*')) if d.is_dir() else []:
            if src.is_file():
                package._place(src, bo3 / src.relative_to(work / set_name), True)
    gdt = bo3 / 'source_data' / (set_name + '.gdt')
    if gdt.is_file():
        package.place_techsets(bo3, [gdt.read_text(encoding='utf8', errors='replace')])
    shutil.rmtree(work, ignore_errors=True)
    return BO3, ''


def _ents(cache):
    f = Path(cache) / 'source' / 'entities' / 'entitylist' / 'class_rope.json'
    return json.loads(f.read_text(encoding='utf8')) if f.is_file() else []


def decode(zone_bytes, ents):
    """-> (ropes [dict], not_found [why]) for the rope entities (Properties + Position) of one map"""
    out, lost = [], []
    for e in ents:
        p = e.get('Properties') or {}
        pos = [e['Position'][k] for k in 'XYZ'] if e.get('Position') else p.get('origin')
        cands = []
        for pt in (pos, p.get('origin')):
            if not pt:
                continue
            pat = struct.pack('<3f', *pt)
            i = zone_bytes.find(pat)
            while i >= 0:
                cands.append(i)
                i = zone_bytes.find(pat, i + 1)
        key_len = float(p['length']) if p.get('length') not in (None, '', '0') else None
        scale = float(p.get('length_scale') or 1) or 1.0
        hit = None
        for c in sorted(set(cands)):
            if c < 12 or c + 112 > len(zone_bytes):
                continue
            start = struct.unpack_from('<3f', zone_bytes, c)
            end = struct.unpack_from('<3f', zone_bytes, c - 12)
            ln = struct.unpack_from('<f', zone_bytes, c + 40)[0]
            if not all(math.isfinite(v) and abs(v) < 1e6 for v in end + (ln,)):
                continue
            span = math.dist(start, end)
            # (2026-12-12, mp_rush: 16 of 80 ropes "no rope record agrees") the record's length is the rope's length x length_scale, and a rope
            # with no length key is the SPAN x length_scale (it sags by its scale): measured on all 16 (1.05 .. 1.2), to the last digit
            want = (key_len if key_len else span) * scale
            if ln > 0 and abs(ln - want) <= max(0.05, 1e-4 * want) and span > 1:
                hit = (c, start, end, ln, False)
                break
            # (2026-12-12, mp_rush rope 112, length 390) a rope tied at ONE point: its record's end is its start. It hangs straight down by its length
            if key_len and ln > 0 and abs(ln - key_len * scale) <= max(0.05, 1e-4 * ln) and span <= 1e-3 and hit is None:
                hit = (c, start, (start[0], start[1], start[2] - ln), ln, True)
        if hit is None:
            lost.append('rope %s at %s (target %s): no rope record in the zone agrees with its keys' % (e.get('index'), pos, p.get('target')))
            continue
        c, start, end, ln, hanging = hit
        row = dict(index=e.get('index'), start=[round(v, 4) for v in start], end=[round(v, 4) for v in end], length=round(ln, 4),
                   span=round(math.dist(start, end), 3), keys={k: v for k, v in p.items() if k in KEYS}, zone_offset=c)
        if hanging:
            row['hanging'] = True          # tied at one end in Cold War: its end is placed straight below, at its length
        out.append(row)
    return out, lost


KEYS = ('length', 'length_scale', 'width', 'ropemodel', 'slice_count', 'wind_force_scale', 'bullet_force_scale', 'explosion_force_scale',
        'spawnflags', 'NO_PHYSICS', 'material', 'health', 'target2')


def catenary(a, b, length, n=24):
    """points of a rope of `length` hanging between a and b (straight when it is not longer than the span)"""
    ax, ay, az = a
    bx, by, bz = b
    dx, dy, dz = bx - ax, by - ay, bz - az
    h = math.hypot(dx, dy)
    span = math.sqrt(h * h + dz * dz)
    pts = []
    if length <= span * 1.0005 or h < 1e-3:
        return [(ax + dx * t, ay + dy * t, az + dz * t) for t in (i / (n - 1) for i in range(n))]
    # solve sqrt(L^2 - v^2) = 2 k sinh(h / 2k) for k (bisection on log k)
    target = math.sqrt(max(length * length - dz * dz, 1e-9))
    lo, hi = 1e-3, 1e7
    for _ in range(200):
        k = math.sqrt(lo * hi)
        if 2 * k * math.sinh(min(h / (2 * k), 700)) > target:
            lo = k
        else:
            hi = k
    k = math.sqrt(lo * hi)
    x0 = h / 2 - k * math.asinh(dz / (2 * k * math.sinh(h / (2 * k))))
    c0 = -k * math.cosh(-x0 / k)
    for i in range(n):
        x = h * i / (n - 1)
        z = k * math.cosh((x - x0) / k) + c0
        t = x / h
        pts.append((ax + dx * t, ay + dy * t, az + z))
    return pts


def from_zone(cache, zone_path):
    z = Path(zone_path).read_bytes()
    return decode(z, _ents(cache))


def write_cache(cache, zone_path, say=print):
    """the decoded ropes into the map cache (source/ropes.json): the viewer and the export read them from there"""
    ropes, lost = from_zone(cache, zone_path)
    f = Path(cache) / 'source' / 'ropes.json'
    f.write_text(json.dumps(dict(zone=str(Path(zone_path).name), ropes=ropes, not_found=lost), indent=1), encoding='utf8')
    say('ropes: %d of %d decoded from the zone (end points, lengths)%s' % (len(ropes), len(ropes) + len(lost), ''.join('\n   !! ' + x for x in lost)))
    return ropes, lost


def prefab_text(ropes, name, material=None, own=None):
    """a BO3 prefab: one `rope` + its end `info_null` per Cold War rope (the same header, layers and fixed guids as the other parts);
    material: the BO3 rope material every rope gets (Cold War's default, rope_material())"""
    import uuid
    layer = '000_Global/%s ropes' % name
    lines = ['iwmap 4', '"000_Global" flags  active', '"%s" flags  expanded' % layer, '// entity 0', '{', '"classname" "worldspawn"', '}']
    k = 1

    def guid(what):
        return 'guid "{%s}"' % str(uuid.uuid5(uuid.NAMESPACE_URL, '%s/rope/%s' % (name, what))).upper()
    for r in ropes:
        tn = 'cw_rope_end_%s' % r['index']
        keys = dict(r['keys'])
        keys.pop('target2', None)          # a Cold War entity name: not in the BO3 map
        if keys.get('material'):          # (2026-12-12) a rope's own material: its BO3 rope material, or the default when it was not made
            if (own or {}).get(keys['material']):
                keys['material'] = own[keys['material']]
            else:
                keys.pop('material')
        body = ['"classname" "rope"', '"origin" "%.4f %.4f %.4f"' % tuple(r['start']), '"target" "%s"' % tn]
        for kk in KEYS:
            if kk in keys and kk not in ('NO_PHYSICS', 'target2'):
                body.append('"%s" "%s"' % (kk, keys[kk]))
        if 'length' not in keys:          # no length key: the span, written out (BO3 multiplies it by length_scale, as Cold War's record does)
            sc = float(keys.get('length_scale') or 1) or 1.0
            body.append('"length" "%.4f"' % (r['length'] / sc))
        if material and 'material' not in keys:
            body.append('"material" "%s"' % material)
        lines += ['// entity %d' % k, '{', guid('rope%s' % r['index']), 'layer "%s"' % layer] + body + ['}']
        k += 1
        lines += ['// entity %d' % k, '{', guid('end%s' % r['index']), 'layer "%s"' % layer, '"classname" "info_null"',
                  '"origin" "%.4f %.4f %.4f"' % tuple(r['end']), '"targetname" "%s"' % tn, '}']
        k += 1
    return '\r\n'.join(lines) + '\r\n'


@_trace.step('ropes')          # (2026-12-10) timed in the log: a user's step 16 took 4 min with no part timed
def apply(final, name, cache, say=print, zone=None):
    """the package gets <name>_cw_ropes.map (rope + info_null per Cold War rope), placed in its map prefab. -> dict(ropes, lost)"""
    import uuid
    from . import vehicles
    final, cache = Path(final), Path(cache)
    rep = dict(ropes=0, lost=[])
    ents = _ents(cache)
    if not ents:
        say('ropes: none on this map (or the map\'s entities were not captured)')
        return rep
    if zone is None:
        zname, why = vehicles.zone_for(cache)
        from . import gamepictures
        probe = gamepictures.probe_folder()
        zone = (probe / ('zone_%s.patched.zone' % zname)) if zname and probe else None
        if zone is None or not zone.is_file():
            rep['lost'].append('%d ropes LEFT OUT: their end points are in the map\'s zone, which is not prepared on this PC (%s)' % (len(ents), why or 'no zone'))
            say('!! ' + rep['lost'][-1])
            return rep
    ropes, lost = write_cache(cache, zone, say)
    rep['lost'] += lost
    rep['ropes'] = len(ropes)
    if not ropes:
        return rep
    masters = list((final / 'bo3' / 'map_source' / '_prefabs').rglob(name + '_cold_war.map'))
    if not masters:
        rep['lost'].append('the map prefab is not in the package: the %d ropes were not placed' % len(ropes))
        say('!! ' + rep['lost'][-1])
        return rep
    master = masters[0]
    try:
        mat, why = rope_material(final, name, say)
    except Exception as e:          # noqa: BLE001 - said; the ropes draw BO3's default rope texture, as before
        mat, why = None, '%s: %s' % (type(e).__name__, e)
    if mat:
        say('ropes: material %s (Cold War\'s default rope material %s, from the game files)' % (mat, ROPE_MATERIAL))
    else:
        rep['lost'].append('the rope material: %s - the ropes draw BO3\'s default rope texture' % why)
        say('!! ' + rep['lost'][-1])
    rep['material'] = mat
    own = {}
    for cw in sorted({r['keys'].get('material') for r in ropes if r['keys'].get('material')}):
        n_r = sum(1 for r in ropes if r['keys'].get('material') == cw)
        got, why2 = None, ''
        for cand in (cw, 'mc/' + cw) if '/' not in cw else (cw,):          # the entity key may leave out the mc/ folder
            try:
                got, why2 = rope_material(final, name, say, cw_name=cand, bo3_name='cw_rope_' + re.sub(r'[^A-Za-z0-9_]', '_', cw.split('/')[-1]))
            except Exception as e:          # noqa: BLE001 - said below
                got, why2 = None, '%s: %s' % (type(e).__name__, e)
            if got:
                break
        if got:
            own[cw] = got
            say('ropes: %d ropes use their own material %s -> %s (from the game files)' % (n_r, cw, got))
        else:
            rep['lost'].append('%d ropes\' own material %s: %s - they draw %s instead' % (n_r, cw, why2, mat or 'BO3\'s default rope texture'))
            say('!! ' + rep['lost'][-1])
    for r in ropes:
        if r.get('hanging'):
            say('ropes: rope %s is tied at one end in Cold War: it hangs straight down %.0f units' % (r['index'], r['length']))
    pf = master.parent / 'ropes' / ('%s_cw_ropes.map' % name)
    pf.parent.mkdir(parents=True, exist_ok=True)
    pf.write_bytes(prefab_text(ropes, name, mat, own).encode('utf8'))
    rel = '_prefabs/' + pf.relative_to(final / 'bo3' / 'map_source' / '_prefabs').as_posix()
    from .patch import _append
    body = '\n'.join(['guid "{%s}"' % str(uuid.uuid5(uuid.NAMESPACE_URL, name + '/prefab/ropes')).upper(), 'layer "000_Global/%s ropes"' % name,
                      '"classname" "misc_prefab"', '"angles" "0 0 0"', '"model" "%s"' % rel, '"origin" "0 0 0"'])
    added, had = _append(master, [body], {'000_Global/%s ropes' % name}, say)
    say('ropes: %d of %d Cold War ropes written as BO3 rope entities with their end points (%s)%s' % (
        len(ropes), len(ents), rel, '' if added else ' - the prefab was already placed'))
    return rep
