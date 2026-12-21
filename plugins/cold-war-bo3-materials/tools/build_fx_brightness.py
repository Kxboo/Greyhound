r"""Learn rules/cw_fx_brightness.json (effect material brightness, scaleRGB) from a port that was checked in game.

    python tools/build_fx_brightness.py [--cache MAP_KIT_CACHE_OF_THAT_MAP] [--gdt ITS_FX_MATERIAL_GDT] [--prefix NAME_PREFIX] [--check]

Folders come from the arguments, else CW_RULEBOOK_CACHE / CW_RULEBOOK_FX_GDT, else tools\local_paths.json keys rulebook_cache and
rulebook_fx_gdt (your own file, not shared). The port's material names are <prefix><cold war material hash>_<cols>x<rows>[_variant]
(zm_silver: gfx_bo5_silver_).

Why a table: the checked values were set by eye per effect family; no formula of Cold War's numbers gives them. Cold War's materials,
pictures and ramps are the game's own assets, shared by every map, so a value checked for one of them holds wherever it is drawn. The
keys are the ones cwbo3/fxmaterials.brightness_keys makes at export time (the same function). --check scores every material of the port
as if it had never been seen (leave-one-out) and prints the result.
"""
import argparse
import collections
import json
import re
import sys
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from _local import folder  # noqa: E402
from cwbo3 import fxmaterials as FM  # noqa: E402

STRICT = ('material', 'picture+ramp', 'picture', 'ramp')          # kept only where the port agrees with itself (a strict majority)


def gdt_materials(p):
    t = Path(p).read_text(encoding='utf8', errors='replace')
    return {n: dict(re.findall(r'"([^"]+)" "([^"]*)"', b)) for n, b in re.findall(r'"([^"]+)" \( "material\.gdf" \)\s*\{(.*?)\n\t\}', t, re.S)}


def samples(cache, gdt, prefix):
    """-> [(keys, value)] one per effect material of the port that names a Cold War material of the cache"""
    c = FM.Converter(Path(cache) / 'source' / 'fx_effects' if (Path(cache) / 'source').is_dir() else cache, '.', 'x', say=lambda *a: None)
    out = []
    pat = re.compile(re.escape(prefix) + r'([0-9a-f]+)_(\d+)x(\d+)(_\w+)?$')
    for n, p in sorted(gdt_materials(gdt).items()):
        m = pat.match(n)
        shader = p.get('materialType', '')
        if not m or not shader.startswith('effect_'):
            continue
        cm = c.by.get(int(m.group(1), 16) & FM.M60)
        if cm is None:
            continue
        slots = {i['semantic']: i for i in cm.get('images') or []}
        intensity = None
        slot = c.slots.get(cm.get('techset'))
        if slot:
            vals = {blk[slot[0]][slot[1]] for blk in c.blocks[cm['hash']] if FM._pow2(blk[slot[0]][slot[1]])}
            intensity = vals.pop() if len(vals) == 1 else None
        variant = m.group(4) if m.group(4) == '_trail' else ''
        keys = FM.brightness_keys(cm['hash'], int(m.group(2)), int(m.group(3)), (slots.get(FM.PACK) or {}).get('hash'),
                                  (slots.get(FM.GRAD_HDR) or {}).get('hash'), FM.family(shader), intensity, c.stops.get(int(cm['hash'], 16) & FM.M60) or {}, variant)
        if m.group(4) and m.group(4).startswith('_i'):          # the port's variant for the elements at the material's highest stops
            used = c.stops.get(int(cm['hash'], 16) & FM.M60) or {}
            pos = [x for x in used if x > 0]
            if pos and p.get('scaleRGB'):
                VARIANTS['%s_%sx%s_s%g' % (FM.h60(cm['hash']), m.group(2), m.group(3), max(pos))] = p['scaleRGB']
        if m.group(4) and not variant:          # a variant made for other element stops: not the material's own value
            keys = [k for k in keys if not (k and k[0] == 'material')]
        out.append((keys, p.get('scaleRGB')))
        if not m.group(4):
            TYPES['%s_%sx%s' % (FM.h60(cm['hash']), m.group(2), m.group(3))] = shader
    return out


TYPES = {}
VARIANTS = {}          # Cold War material _ cols x rows _s<stops> -> the port's value for its elements at those stops          # Cold War material _ cols x rows -> the material type the checked port uses (the type rule is overridden only where they differ)


def learn(rows):
    votes = collections.defaultdict(lambda: collections.defaultdict(collections.Counter))
    for keys, v in rows:
        for k in keys:
            if k:
                votes[k[0]][k[1]][v] += 1
    tiers = {}
    for tier, d in votes.items():
        tiers[tier] = {}
        for key, c in d.items():
            top = sorted(c.items(), key=lambda kv: (-kv[1], float(kv[0] or 0)))
            if tier in STRICT and len(top) > 1 and top[0][1] == top[1][1]:
                continue
            if tier in STRICT and top[0][1] * 2 <= sum(c.values()):
                continue
            tiers[tier][key] = top[0][0]
    return tiers


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--cache')
    ap.add_argument('--gdt')
    ap.add_argument('--prefix', default='gfx_bo5_silver_')
    ap.add_argument('--source', default='zm_silver port (checked in game)')
    ap.add_argument('--check', action='store_true', help='leave-one-out score; the table is not written')
    a = ap.parse_args()
    cache = folder('rulebook_cache', a.cache, 'the Map Kit cache folder of the checked map')
    gdt = folder('rulebook_fx_gdt', a.gdt, 'the fx material GDT of the checked port')
    rows = samples(cache, gdt, a.prefix)
    print('%d effect materials of the port name a Cold War material of the cache' % len(rows))
    if a.check:
        for skip in ((), STRICT):
            ok, by = 0, collections.Counter()
            for i, (keys, v) in enumerate(rows):
                t = learn(rows[:i] + rows[i + 1:])
                k2 = [k for k in keys if k and k[0] not in skip]
                got, tier = FM.Brightness.__new__(FM.Brightness), None
                got.tiers = t
                pv, tier = got.lookup(k2)
                by[(tier, pv == v)] += 1
                ok += pv == v
            print('%s: %d of %d right as if never seen   %s' % ('rule only' if skip else 'whole order', ok, len(rows),
                                                              ', '.join('%s %s %d' % (t, 'ok' if r else 'off', n) for (t, r), n in sorted(by.items(), key=str))))
        return
    tiers = learn(rows)
    tiers['variant'] = dict(VARIANTS)
    doc = dict(schema='cw-fx-brightness-v1', source=a.source, order=[t for t in ('material', 'picture+ramp', 'picture', 'ramp', 'kind+stops', 'kind+elstops', 'kind')],
               checked_tiers=list(STRICT), note='value null = the checked port writes no scaleRGB; keys are 60-bit Cold War hashes in hex, see cwbo3/fxmaterials.brightness_keys',
               tiers=tiers, types=TYPES)
    FM.BRIGHTNESS_FILE.write_text(json.dumps(doc, indent=0, sort_keys=True), encoding='utf8')
    print('wrote %s  (%s)' % (FM.BRIGHTNESS_FILE, ', '.join('%s %d' % (t, len(v)) for t, v in tiers.items())))


if __name__ == '__main__':
    main()
