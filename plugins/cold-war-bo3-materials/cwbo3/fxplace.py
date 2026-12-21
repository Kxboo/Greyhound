"""EXPERIMENTAL, off by default. Cold War placed effects -> Black Ops 3 `fx` entities, with WHO CONTROLS each one said per effect.

Input: the map's level-effect table as Cold War stores it (asset pool 0x7F: 80 bytes per placement, 32 bytes per attached group name).
    fx_capture.json   [{"fx_hash": hex, "raw": hex of 80 bytes, "attached_names": [{"name": str, "raw": hex of 32 bytes}]}, ...]
  (the "placements.json" of the zm_silver research is this format.)

Record (checked on 2,482 of 2,482 zm_silver placements against the capture's own origin and angles, tools/test_lights.py):
    +0x08 origin (3 floats)   +0x14 angles (3 floats)   +0x20 start delay (int32 ms, -> "delay")   +0x24 1.0 on every placement
    +0x28 a distance squared (float: 1500^2, 2000^2, ... or 0; likely a cull distance; BO3 fx entities have no such key)   +0x34 effect-state mask (4 bits)   +0x38 number of group names   +0x48 -> names
    name record: +0x08 delay on (ms)   +0x0C delay off (ms)   +0x10 off   +0x18 sound hash

WHO CONTROLS AN EFFECT (the `cw_control` key, its layer, the report):
    world       nothing switches it: no group names it and it plays in every effect state. Placed as a plain looping effect.
    fx_state    its state mask is not "all four": written as fxstate1..4 keys, which BO3 switches with the lighting state.
    exploder    one or more named groups hold it: a SCRIPT plays and stops these. Written with the BO3 exploder keys, so it does
                not play until a script plays its group (fx_groups.txt has a line per group).
    aether_state only Dark Aether groups hold it: fxstate2 / fxstate3 (Dark Aether, lightning) instead of exploder keys, as the lights.
    cutscene    only cutscene / test groups hold it: written like any switched effect (it does not play until its group does), in a layer of its own.
What is NOT made here: the effect definitions themselves (the .efx files and their pictures). The entities name them as
<folder>/fx_<hash>; until those files exist in the BO3 folder Radiant shows the placements without an effect.
"""
import collections
import json
import struct
import uuid
from pathlib import Path

CUT_PREFIX = ('fxexp_cin_', 'lgtexp_cin_')
CUT_NAMES = ('fxexp_nuke_test_fx',)


def is_cut(name):
    return name.startswith(CUT_PREFIX) or name in CUT_NAMES


def decode(p):
    raw = bytes.fromhex(p['raw'])
    d = dict(origin=list(struct.unpack_from('<3f', raw, 0x08)), angles=list(struct.unpack_from('<3f', raw, 0x14)), state_mask=struct.unpack_from('<I', raw, 0x34)[0] & 15,
             name_count=struct.unpack_from('<I', raw, 0x38)[0], fx_hash=str(p.get('fx_hash') or '').lower(), names=[],
             # +0x20 (int32, ms) = the placement's start delay, the BO3 fx entity's "delay" key (negative = starts already running, desynced).
             # Evidence: mp_sm_vault 305 placements -29897..0 (median -21370, 8 zero); zm_silver 2,482: -29973..4800 (143 zero, 75 positive).
             # Treyarch writes the same thing: zm_giant + mp_combine fx prefabs, 950 of 989 fx entities "delay" -29988..-15000 (uniform), 3 at +30.
             # Before 2026-11-27 every placement was written "delay" "0": every copy of an effect started in step at map load.
             delay=struct.unpack_from('<i', raw, 0x20)[0] if len(raw) >= 0x24 else 0)
    for a in p.get('attached_names') or []:
        r = bytes.fromhex(a['raw']) if a.get('raw') else bytes(32)
        don, doff, off = struct.unpack_from('<3I', r, 0x08)
        d['names'].append(dict(name=a.get('name') or 'cw_exploder_unnamed', don=don, doff=doff, off=off, sound=struct.unpack_from('<Q', r, 0x18)[0]))
    return d


def control(d):
    live = [a for a in d['names'] if not is_cut(a['name'])]
    kinds = []
    if d['names'] and not live:
        kinds.append('cinematic')
    from .lights import AETHER, AETHER_OFF
    if live and all(AETHER.search(a['name']) and not AETHER_OFF.search(a['name']) for a in live):
        kinds.append('aether_state')          # only Dark Aether groups: on in effect states 2 and 3, no exploder keys (the lights' rule)
    elif live:
        kinds.append('exploder')
    if d['state_mask'] != 15:
        kinds.append('fx_state')
    if not kinds:
        kinds.append('world')
    return kinds[0], kinds, live


# ---- lens flare values -> Black Ops 3's ranges
# The decoder's .klf carries Cold War's NUMBERS right (intensities, sizes, gradient values) but not its CHOICES: every element comes out
# with scaleType SCREEN, every gradient PROCEDURAL, colour depth fade 0/0/0/0 with colorDepthEnabled 1. Checked on the one flare Cold War
# kept from Black Ops 3 under the same uuid: 2451567b-... = BO3 lf_flash_spark_sm.klf (share/raw/lensflares): all its numbers match ours,
# but BO3 has WORLD scale on 2 of its 5 elements and 23 of its 50 gradient types differ from ours (NO_GRADIENT where we wrote PROCEDURAL).
# A SCREEN-scale sprite keeps its size on screen at any distance (50 = about half the screen), and with Cold War's grime 10 the lens dirt
# covered the screen. The rules below are measured on BO3's 21 stock flares (share/raw/lensflares/lf_*.klf, 78 elements), 2026-11-27; on
# lf_flash_spark_sm they give back BO3's own scale type on 5 of 5 elements and every one of its 50 gradient types.
FLARE_GRIME_MAX = 3.0          # stock grimeIntensity 0 .. 3 (78 of 78)
FLARE_GRIME_ONLY = 1.5         # stock grime-only elements (colorIntensity 0) use 0.7 .. 1.5; Cold War's 10 (5 of our 8 flares) -> 1.5
# 2026-12-03 (Miami, "the flares are so bright / overblown"): Cold War's grime is on another SCALE, not just above the caps. Decoded Miami
# flares (28, 62 elements) vs Treyarch's 21 stock flares (78 elements): grime-only elements median 10 vs 1.0, colour elements median 0.7 vs
# 0.2 (stock lf_light_* 0.05), total grime per flare (sum count x grime) median 10 / max 129.4 vs 1.5 / 8.5. Capping alone left every
# colour element at Cold War's scale: fx_27215e23c8aa76e2's flare kept a total of ~35. All grime is scaled by 0.15 (Cold War's 10 -> 1.5,
# its median total 10 -> 1.5), then capped per element and per flare. Colour intensity is on the same scale (median 1.0 vs 0.55) and is only
# held to the stock maximum. Measured by the research script flare_grime_scale.py (not shipped).
FLARE_GRIME_SCALE = 0.15
FLARE_GRIME_TOTAL_MAX = 8.5    # stock: the largest total of any flare (lf_light_veh_headlight_gen); lamps 1.0 .. 1.5
FLARE_COLOR_MAX = 3.0          # stock colorIntensity 0 .. 3 (78 of 78); Cold War up to 10
GRIME_SCALED_REPORT = 'lensflares_grime_scaled.json'   # report/experimental: the flares whose grime is already scaled (patch.py scales the rest once)
# 2026-12-04 (Miami road flare fx_443a1160f5e0b4bb: "nice and faint" in Cold War, a giant orange ball in BO3): the COLOUR strength is on Cold
# War's scale too, not only the grime. Same measurement as above: colour elements median 0.7 (Cold War, decoded Miami) vs 0.2 (Treyarch's 21
# stock placed-light flares) -> x 0.2/0.7, applied exactly ONCE (COLOR_SCALED_REPORT), then the stock maximum. Applied to Miami 1:19 am.
FLARE_COLOR_SCALE = 0.2 / 0.7
COLOR_SCALED_REPORT = 'lensflares_colour_scaled.json'   # report/experimental: the flares whose colour strength is already scaled
# Lens-dirt pictures Cold War took over from Black Ops 3 under the SAME name: every one of Treyarch's 21 stock flares uses
# fxt_lf_grime_dusty_01 (share/raw/lensflares/lf_*.klf), and it is in every user's Black Ops 3. Our converted copy (cw_...) was fully
# opaque (alpha 1 everywhere): a grime-only element drew it as a solid dark rectangle at the light (Miami 2026-12-03, "black box").
# A flare's grime that names one of these gets Treyarch's own picture; nothing of ours is written for it.
BO3_STOCK_GRIME = {'fxt_lf_grime_dusty_01'}
FLARE_WORLD_ROUND = 20.0       # stock placed flares: a round sprite (sides within 4:1) of size >= 20 is WORLD scale (35 of 36); smaller ones are SCREEN (1 .. 16)
FLARE_WORLD_STREAK = 4.0       # stock: a streak whose thin side is >= 4 is WORLD scale (19 of 20); thin ones (0.2 .. 1.6) are SCREEN
FLARE_ROUND = 4.0
FLARE_FADE_FROM = 900.0        # stock lf_light_*: colour depth fade-in starts at 900 units (bulb, warm, cool, direction, fluorescent); invisible beyond
FLARE_FADE_GRIME_FULL = 500.0  # stock grime-only light flare elements reach full at 500 (lf_light_bulb_cool, lf_light_bulb_warm_sm); colour ones at 0
# a gradient whose values are Black Ops 3's untouched defaults for its slot is NO_GRADIENT in the stock flares (CenterValue, CenterPos,
# Power, EdgeValue, EdgePos); stock never uses PROCEDURAL on scaleGradient2 / offsetGradient2 at all (0 of 78); all-zero = NO_GRADIENT (stock 14 of 14)
FLARE_GRADIENT_DEFAULT = {'colorGradient2': {(1, 0, 1, 1, 1), (0, 0, 1, 1, 1)}, 'offsetGradient2': {(1, 0, 2, 0, 1)},
                          'scaleGradient1': {(1, 0, 1, 2, 1)}, 'scaleGradient2': {(0, 0, 1, 1, 1)}}
FLARE_NEVER_GRADIENT = ('offsetGradient1', 'offsetGradient2', 'scaleGradient2')   # stock PROCEDURAL 1, 0, 0 of 78 (lf_flash_spark_sm's streaks: NO_GRADIENT with other values)
FLARE_SCALE_GRADIENT_MAX = 2.0  # stock scaleGradient1 Center/EdgeValue 0 .. 2 (78 of 78): a sprite at most doubles toward the screen edge; Cold War has 6 on 2 streaks
# WHAT THE DECODER LOSES (bin/fx/HydraX.Library.dll, BlackOpsColdWar+KLFDef.WriteElem, read from its IL 2026-11-27; the DLL is compiled, no
# source in this repo). Of Cold War's 0x2C8-byte flare element it reads only: +0x08 count, +0xAC offset gradient, +0x130 rotation, +0x164
# scale gradient, +0x1C0..+0x1D8 scales, +0x1EC colour gradient, +0x214 colour strength, +0x224 rgb, +0x290 texture, +0x298 / +0x2A0 colour /
# grime intensity. A gradient's TYPE is not read either: it writes NO_GRADIENT only when Center and EdgeValue are both 1, else PROCEDURAL.
# FIXED TEXT, whatever Cold War holds: scaleType SCREEN, colorDepthEnabled 1 with all four colorDepth fades 0, colorDepthMin/Max 0/1, every
# gradient Mode (SOURCE_TO_SCREEN; stock also uses _X / _Y / SPRITE_TO_SCREEN), scaleRatio OFF, positionType, offsetType, seeds, facing.
# Where Cold War keeps those in the element is NOT known yet: it needs the raw bytes of a flare with the game running (the read-only probe
# cw_klf_probe dumps them); until then the rules above are inferences. On lf_flash_spark_sm the inference gives back every scale type and
# gradient type, but the depth fades are lost: stock 1000/700 (streaks), 100/100 (grime_near), 1200/900 + 100/100 (grime_far).
# FLARES BLACK OPS 3 ALREADY HAS: an effect names its flare by UUID (stock .efx `lensFlare { "2451567b-..." }`, 26 stock effects, while the
# file is lf_flash_spark_sm.klf whose name is lf_flash_spark_sm), Radiant keeps the flares in a manifest by uuid (strings of Radiant_modtools:
# info.lensFlareUuidData1..4, 'Lens Flare "%s" has an unrecognized uuid'), so two files with one uuid are one flare and only one of them is
# used. Treyarch's 21 flares (share/raw/lensflares/lf_*.klf, the 2026-09-10 install batch; name -> uuid inside each file):
BO3_STOCK_FLARES = {
    '9b5953b6-2218-4efb-9be4-6358992c5d0c': 'lf_chest_glow_corvus', '6f61eb74-98ad-4c11-b9b6-a64fdd70b7b5': 'lf_flash_exp_grenade',
    '96fc17b8-7219-4710-ac5c-e21b43039bfe': 'lf_flash_fire_grime', '5b6970dd-b50e-4728-9fdf-a2017dda3471': 'lf_flash_hero_gravity_spike',
    '6f91e146-34a6-40c3-8136-b02e63fdebaf': 'lf_flash_rez_in_dirty', 'e1702a86-eb36-4efd-9b9f-689dbae76804': 'lf_flash_spark_bounce_lg',
    '2130c766-437a-45c8-981f-3aef80383930': 'lf_flash_spark_bounce_sm', '2451567b-9d07-4c6d-869d-fb46e03f9adc': 'lf_flash_spark_sm',
    'fa73328f-fc48-465a-a8c4-4a2b6bf49b2b': 'lf_light_bulb_basic', '6b86f665-cc88-4d85-8f5c-1f28a37327dd': 'lf_light_bulb_cool',
    '67ea347c-9641-457f-a5c8-ec1fc82b50d4': 'lf_light_bulb_warm_sm', '6ed99170-d828-4440-9651-2b1894f235ff': 'lf_light_cool_grime_sector',
    'ac9511d6-5339-4ed7-97d2-6788c1e9ed13': 'lf_light_direction_basic', '0b69c22b-e776-494f-af12-123305f965c7': 'lf_light_fluorescent_streak',
    'b44f5bfd-5b1c-4f55-aec1-a734e161148a': 'lf_light_fluorescent_streak_large', '22be5420-fe3b-4ccf-9111-cfd465c44764': 'lf_light_grime01',
    'c35ee281-297a-4021-b1e7-617e4517a4a5': 'lf_light_grime_md_white', 'c6dea0d3-219a-4c8d-bac2-09539cfa3e6f': 'lf_light_sodium_lamp_sm',
    '2c9e86c8-ae82-4b63-b71a-e7852c5d2cc2': 'lf_light_spot_vtol', '4d8a4954-832e-4d54-b1ac-c99f50c00f0f': 'lf_light_veh_headlight_gen',
    'b52d9ac8-e1ad-4915-9a35-9733a11e9538': 'lf_sun_mp_sector'}
# One of these is NOT written: the effect keeps its uuid and gets Treyarch's own flare, with the real depth fades the decoder loses.
# Every OTHER flare gets a uuid of this map (uuid5 of cold_war/<map>/lensflare/<Cold War uuid>): Cold War's uuid can already be in a user's
# BO3 from another port (a3379b28-... = t9_abom_a3379b28-....klf, written 2026-10-13 with grime 10 and SCREEN scale: if that copy won, the
# fix above would not reach the game), and two ports of maps that share a flare must not fight over it. File name = name = uuid = what the
# effect names, as BO3's uuid-named flares (e.g. f0359902-....klf): it resolves whether the tools look a flare up by uuid or by its file.


def flare_occlusion(text):
    """every lens flare element gets lfOccludeGeometry (hidden behind walls and props). 2026-11-28, zm_gluboko: our flares drew through
    objects; the decoder writes an empty `extraFlags;`. Treyarch's own effects: 826 of 882 lens flare elements carry lfOccludeGeometry
    (share/raw/fx, 792 stock effects; 41 empty). Returns (text, elements changed)."""
    import re
    out, n = [], 0
    for blk in re.split(r'(?=\n\s*name ")', text):
        if re.search(r'\n\s*lensFlare\s*\n', blk):
            m = re.search(r'(\n\s*extraFlags)([^;]*);', blk)
            if m and 'lfOccludeGeometry' not in m.group(2):
                blk = blk[:m.start()] + m.group(1) + (m.group(2).rstrip() + ' lfOccludeGeometry') + ';' + blk[m.end():]
                n += 1
        out.append(blk)
    return ''.join(out), n


def flare_uuid(name, cw_uuid):
    return str(uuid.uuid5(uuid.NAMESPACE_URL, 'cold_war/%s/lensflare/%s' % (name, cw_uuid.lower())))


def flare_to_bo3(text, scale_grime=True, scale_color=True):
    """one decoded .klf text -> (the text with its values in Black Ops 3's ranges, [(element, field, old, new), ...]). For placed flares
    (the ones effects draw); a sun flare would stay SCREEN scale everywhere, as BO3's lf_sun_mp_sector.
    scale_grime: Cold War's grime is on another scale (FLARE_GRIME_SCALE) and must be scaled exactly ONCE: True for the decoder's text,
    False for a flare that was already scaled (patch.py keeps a list, see GRIME_SCALED_REPORT); the caps apply either way.
    scale_color: the same for the colour strength (FLARE_COLOR_SCALE, COLOR_SCALED_REPORT)."""
    import re
    lines = text.split('\n')
    changes = []
    grime_rows = []                                 # [element, (line, indent), count, grime written by the per-element rules]
    in_elems, i = False, 0
    while i < len(lines):
        s = lines[i].strip()
        if s == 'elems [':
            in_elems = True
        elif in_elems and s == ']':
            in_elems = False
        if not (in_elems and s == '{'):
            i += 1
            continue
        depth, j, at = 0, i, {}
        while j < len(lines):                       # one element: its own lines until its closing brace
            t = lines[j].strip()
            depth += t.count('{') - t.count('}')
            m = re.match(r'(\s*)(\w+) (\S.*?)\s*$', lines[j])
            if m and depth == 1:
                at[m.group(2)] = (j, m.group(1))
            if depth == 0:
                break
            j += 1
        i = j + 1
        if 'scaleType' not in at:
            continue
        elem = lines[at['name'][0]].split('"')[1] if 'name' in at else '?'

        def get(k):
            return lines[at[k][0]].strip().split(' ', 1)[1].strip('"') if k in at else None

        def put(k, v):
            old = get(k)
            if old is not None and old != v:
                lines[at[k][0]] = '%s%s %s' % (at[k][1], k, v) + ('\r' if lines[at[k][0]].endswith('\r') else '')
                changes.append((elem, k, old, v))

        def num(k):
            try:
                return float(get(k))
            except (TypeError, ValueError):
                return None
        g = num('grimeIntensity')
        # Cold War's grime is on a scale about 7 to 10 times Black Ops 3's (FLARE_GRIME_SCALE): scaled, then held to the stock ranges
        # (grime-only elements 0.7 .. 1.5, the others 0 .. 3); the flare's total is held to the stock maximum after all elements.
        cap = FLARE_GRIME_ONLY if not num('colorIntensity') else FLARE_GRIME_MAX
        if g is not None and 'grimeIntensity' in at:
            new = min(g * FLARE_GRIME_SCALE if scale_grime else g, cap)
            try:
                count = max(float(get('count') or 1), 1.0)
            except ValueError:
                count = 1.0
            grime_rows.append([elem, at['grimeIntensity'], count, g, new])
        c = num('colorIntensity')
        if c is not None and c > 0 and scale_color:   # Cold War's colour strength -> Black Ops 3's scale, once (FLARE_COLOR_SCALE)
            c = round(c * FLARE_COLOR_SCALE, 4)
            put('colorIntensity', '%g' % c)
        if c is not None and c > FLARE_COLOR_MAX:     # Cold War has up to 10; every stock flare element is 0 .. 3
            put('colorIntensity', '%g' % FLARE_COLOR_MAX)
        for slot, defaults in FLARE_GRADIENT_DEFAULT.items():
            if get(slot + 'Type') == 'FX_LENSFLARE_PROCEDURAL_GRADIENT':
                v = tuple(num(slot + k) for k in ('CenterValue', 'CenterPos', 'Power', 'EdgeValue', 'EdgePos'))
                if v in defaults or v == (0, 0, 0, 0, 0):
                    put(slot + 'Type', 'FX_LENSFLARE_NO_GRADIENT')
        for slot in FLARE_NEVER_GRADIENT:
            if get(slot + 'Type') == 'FX_LENSFLARE_PROCEDURAL_GRADIENT':
                put(slot + 'Type', 'FX_LENSFLARE_NO_GRADIENT')
        if get('scaleGradient1Type') == 'FX_LENSFLARE_PROCEDURAL_GRADIENT':
            for k in ('scaleGradient1CenterValue', 'scaleGradient1EdgeValue'):
                if (num(k) or 0) > FLARE_SCALE_GRADIENT_MAX:
                    put(k, '%g' % FLARE_SCALE_GRADIENT_MAX)
        if get('scaleType') == 'FX_LENSFLARE_SCREEN_SCALE':
            x, y = num('maxXScale'), num('maxYScale')
            if x and y:
                lo, hi = min(x, y), max(x, y)
                if (hi <= FLARE_ROUND * lo and lo >= FLARE_WORLD_ROUND) or (hi > FLARE_ROUND * lo and lo >= FLARE_WORLD_STREAK):
                    put('scaleType', 'FX_LENSFLARE_WORLD_SCALE')     # size in world units: shrinks with distance as BO3's placed flares do
        if all(num(k) == 0 for k in ('colorDepthBeginFadeIn', 'colorDepthEndFadeIn', 'colorDepthBeginFadeOut', 'colorDepthEndFadeOut')):
            # The decoder loses Cold War's depth fades (above), so a flare shone at full strength from any distance: Miami 2026-12-02, "so bright
            # from far away and close". Treyarch's placed light flares fade in with distance (lf_light_*.klf: 900 units is the usual start, 0 or
            # 500 the end for grime-only elements; 86 of 113 stock elements have colour depth on). Treyarch's usual values are written.
            grime_only = not num('colorIntensity')
            put('colorDepthEnabled', '1')
            put('colorDepthBeginFadeIn', '%g' % FLARE_FADE_FROM)
            put('colorDepthEndFadeIn', '%g' % (FLARE_FADE_GRIME_FULL if grime_only else 0))
    # the flare's whole lens dirt (sum of count x grime) within the stock maximum: brought down evenly when above it
    total = sum(cnt * new for _e, _a, cnt, _g, new in grime_rows)
    f = min(1.0, FLARE_GRIME_TOTAL_MAX / total) if total > 0 else 1.0
    for elem, (li, ind), _cnt, _g, new in grime_rows:
        v = '%g' % round(new * f, 4)
        old = lines[li].strip().split(' ', 1)[1].strip('"')
        if old != v:
            lines[li] = '%sgrimeIntensity %s' % (ind, v) + ('\r' if lines[li].endswith('\r') else '')
            changes.append((elem, 'grimeIntensity', old, v))
    return '\n'.join(lines), changes


def lens_flares(eff_dir, out, name, say=print):
    """the lens flares saved with the effects -> share/raw/lensflares/<uuid of this map>.klf (the package's effects renamed to it), their
    pictures as cw_<picture> with a definition each; Treyarch's own flares are not written (BO3_STOCK_FLARES)
    -> ({Cold War flare uuids the package or stock BO3 brings}, [not-exportable-yet rows])"""
    import re
    import shutil
    src = Path(eff_dir) / 'lensflares'
    klf = sorted(src.glob('*.klf')) if src.is_dir() else []
    if not klf:
        return set(), []
    try:
        names = json.loads((Path(eff_dir) / 'lensflare_images.json').read_text(encoding='utf8'))
    except (OSError, ValueError):
        names = {}
    m60 = (1 << 60) - 1
    by60 = {int(h, 16) & m60: n for h, n in names.items()}
    img_src = Path(eff_dir) / 'lensflare_images'
    tex = Path(out) / 'bo3' / 'texture_assets' / 'cold_war' / name / 'fx'
    raw = Path(out) / 'bo3' / 'share' / 'raw' / 'lensflares'
    raw.mkdir(parents=True, exist_ok=True)
    used, missing, made = {}, set(), set()
    flare_fixes = []

    def swap(m):
        try:
            v = int(m.group(2).split('_')[-1], 16) & m60
        except ValueError:
            return m.group(0)
        n = by60.get(v)
        if n in BO3_STOCK_GRIME and m.group(1).startswith('grimeName'):
            return '%s"%s"' % (m.group(1), n)       # Treyarch's own lens-dirt picture, the one every stock flare uses (BO3_STOCK_GRIME)
        if n is None or not (img_src / (n + '.png')).is_file():
            missing.add(m.group(2))
            return m.group(0)
        used['cw_' + n] = n
        return '%s"cw_%s"' % (m.group(1), n)
    stock, renamed = {}, {}
    for f in klf:
        text = f.read_text(encoding='utf8', errors='replace')
        mu = re.search(r'(?m)^\s*uuid "([^"]+)"', text)
        cw = (mu.group(1) if mu else f.stem).lower()
        if cw in BO3_STOCK_FLARES:                   # Treyarch's own flare under this uuid: the effect keeps the uuid and gets it (see BO3_STOCK_FLARES)
            stock[cw] = BO3_STOCK_FLARES[cw]
            made.add(f.stem)
            continue
        text = re.sub(r'((?:textureName|grimeName)\s+)"((?:image_)?[0-9a-fA-F]{8,16})"', swap, text)
        text, fixed = flare_to_bo3(text)             # the decoder's default scale / gradient / depth choices -> Black Ops 3's (see FLARE_*)
        new = flare_uuid(name, cw)                   # this map's uuid: never the uuid another port already put in BO3 (see BO3_STOCK_FLARES)
        text = re.sub(r'(?m)^([ \t]{1,4}(?:name|uuid) )"[^"]*"', lambda m: '%s"%s"' % (m.group(1), new), text, count=2)   # the flare's own lines, not elemN
        for elem, k, old, new_v in fixed:
            flare_fixes.append(dict(flare=new, cold_war_uuid=cw, element=elem, field=k, decoded=old, written=new_v))
        (raw / (new + '.klf')).write_text(text, encoding='utf8', newline='')
        if (raw / f.name).is_file() and f.name.lower() != new + '.klf':
            (raw / f.name).unlink()                  # left by an earlier run of this export under Cold War's uuid
        renamed[cw] = new
        made.add(f.stem)
    fx_raw = Path(out) / 'bo3' / 'share' / 'raw' / 'fx'
    refs = 0
    if renamed and fx_raw.is_dir():                  # the package's effects name the flare by the new uuid
        def _block(m):
            return re.sub(r'"([^"]+)"', lambda q: '"%s"' % renamed.get(q.group(1).lower(), q.group(1)), m.group(0))
        for e in fx_raw.rglob('*.efx'):
            t = e.read_bytes().decode('utf8', 'replace')          # bytes: the effect's own line ends stay
            t2 = re.sub(r'\tlensFlare\s*\{.*?\t\};', _block, t, flags=re.S)
            if t2 != t:
                refs += 1
                e.write_bytes(t2.encode('utf8'))
    entries = []
    for bo3, n in sorted(used.items()):
        tex.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(img_src / (n + '.png'), tex / (bo3 + '.png'))
        fields = dict(type='image', imageType='Texture', semantic='effectMap', compressionMethod='compressed high color', coreSemantic='sRGB3chAlpha', noMipMaps='0',
                      streamable='0', clampU='1', clampV='1', textureAtlasColumnCount='1', textureAtlasRowCount='1',
                      baseImage='texture_assets\\\\cold_war\\\\%s\\\\fx\\\\%s.png' % (name, bo3))
        entries.append('\t"%s" ( "image.gdf" )\n\t{\n%s\t}\n' % (bo3, ''.join('\t\t"%s" "%s"\n' % kv for kv in sorted(fields.items()))))
    if entries:
        gdt = Path(out) / 'bo3' / 'source_data' / ('%s_cw_fx.gdt' % name)
        gdt.parent.mkdir(parents=True, exist_ok=True)
        gdt.write_text('{\n' + ''.join(entries) + '}\n', encoding='utf8', newline='\r\n')
    say('   lens flares: %d put in the package (share/raw/lensflares) with %d pictures, under uuids of this map (%d effect files name them)'
        % (len(renamed), len(used), refs))
    if stock:                # said: these come from the user's Black Ops 3, not from the package
        say('   lens flares Black Ops 3 already has (Treyarch\'s, same uuid): %d NOT written, the effects use the stock one: %s'
            % (len(stock), ', '.join('%s = %s.klf' % kv for kv in sorted(stock.items()))))
    rep = Path(out) / 'report' / 'experimental'
    rep.mkdir(parents=True, exist_ok=True)
    (rep / 'lensflares_bo3_uuids.json').write_text(json.dumps(dict(schema='cw-bo3-lensflare-uuids-v1', renamed=renamed, stock=stock, effect_files_rewritten=refs,
                                                                   why='BO3 knows a flare by its uuid; Treyarch\'s are used as they are, the others get a uuid of this map'), indent=1), encoding='utf8')
    (rep / GRIME_SCALED_REPORT).write_text(json.dumps(dict(schema='cw-bo3-lensflare-grime-scaled-v1', scale=FLARE_GRIME_SCALE, flares=sorted(renamed.values()),
                                                           why='Cold War grime is ~7-10x BO3\'s scale: these flares are scaled; patch.py must not scale them again'), indent=1), encoding='utf8')
    (rep / COLOR_SCALED_REPORT).write_text(json.dumps(dict(schema='cw-bo3-lensflare-colour-scaled-v1', scale=FLARE_COLOR_SCALE, flares=sorted(renamed.values()),
                                                           why='Cold War flare colour strength is ~3.5x BO3\'s scale: these flares are scaled; patch.py must not scale them again'), indent=1), encoding='utf8')
    if flare_fixes:          # said, not only logged: these values differ from what the decoder wrote
        by = collections.Counter('%s %s -> %s' % (x['field'], x['decoded'], x['written']) for x in flare_fixes)
        say('   lens flares set to Black Ops 3\'s ranges (the decoder does not carry these choices): %d values in %d flares: %s'
            % (len(flare_fixes), len({x['flare'] for x in flare_fixes}), '; '.join('%s x%d' % kv for kv in by.most_common())))
        rep = Path(out) / 'report' / 'experimental'
        rep.mkdir(parents=True, exist_ok=True)
        (rep / 'lensflares_bo3_ranges.json').write_text(json.dumps(dict(schema='cw-bo3-lensflare-ranges-v1', why='decoded scale type / gradient types / depth fade are decoder defaults; grime above stock max', changes=flare_fixes), indent=1), encoding='utf8')
    notes = []
    if missing:
        notes.append(dict(what='%d pictures the lens flares name' % len(missing), why='they were not among the game\'s loaded pictures when the map was read: those flare parts stay empty (%s)' % ', '.join(sorted(missing)[:8])))
    return made, notes


def effect_files(eff_dir, out, name, eff_rows, empty_fx=(), say=print):
    """the decoded effect files -> <out>/bo3/share/raw/fx under their own names (Cold War's draw intensity folded in, lens flares hidden
    behind geometry), and what they draw: lens flares, materials (fxmaterials), models (fxmodels); fx_needs.txt lists what is not brought.
    Used by the map's placed effects (run) and by other plug-ins that bring effects. -> [not-exportable-yet rows]"""
    eff_dir, out = Path(eff_dir), Path(out)
    not_yet, placed_files, dropped_all, assets = [], 0, [], set()
    from . import fxintensity
    raw = out / 'bo3' / 'share' / 'raw' / 'fx'
    inten = collections.Counter()
    inten_notes = []
    for e in eff_rows:
        src = eff_dir / (str(e.get('name')) + '.efx')
        if e.get('status') == 'exported' and src.is_file() and e['name'] not in empty_fx:
            dst = raw / (e['name'] + '.efx')
            dst.parent.mkdir(parents=True, exist_ok=True)
            text = src.read_text(encoding='utf8', errors='replace')
            cw = eff_dir / (str(e.get('name')) + '.bocwfx')          # Cold War's own decoded effect: its per-element draw intensity
            if cw.is_file():
                text, ir = fxintensity.apply(text, cw.read_text(encoding='utf8', errors='replace'))
                inten['effects'] += bool(ir['changed'])
                for k in ('changed', 'clamped', 'skipped', 'unmatched'):
                    inten[k] += len(ir[k])
                inten_notes += ['%s: %s %s' % (e['name'], k, x) for k in ('clamped', 'unmatched') for x in ir[k]]
            else:
                inten['no Cold War effect file'] += 1
            text, nocc = flare_occlusion(text)
            inten['lens flares hidden behind geometry'] += nocc
            dst.write_text(text, encoding='utf8', newline='\n')
            placed_files += 1
            dr = eff_dir / (e['name'] + '.dropped.txt')
            if dr.is_file():
                dropped_all.append((e['name'], dr.read_text(encoding='utf8', errors='replace').strip().splitlines()))
            al = eff_dir / (e['name'] + '_assets.txt')
            if al.is_file():
                assets |= {ln.strip() for ln in al.read_text(encoding='utf8', errors='replace').splitlines() if ln.strip() and not ln.startswith('#')}
    say('   effect files: %d put in the package (share/raw/fx)' % placed_files)
    say('   draw intensity (Cold War drawIntensityGraph, folded into each part\'s colour): %d parts of %d effects%s' % (
        inten['changed'], inten['effects'], ''.join('; %d %s' % (inten[k], w) for k, w in (('skipped', 'parts without a colour left as they are'), ('clamped', 'brighter than BO3 can draw (rest NOT carried)'), ('unmatched', 'parts NOT FOUND in the BO3 file (NOT carried)'), ('no Cold War effect file', 'effects without the decoded Cold War file (NOT checked)')) if inten[k])))
    if inten['clamped'] or inten['unmatched'] or inten['no Cold War effect file']:
        say('   !! draw intensity not fully carried: %s' % '; '.join(inten_notes[:6]))
        not_yet.append(dict(what='the draw intensity of %d effect parts' % (inten['clamped'] + inten['unmatched'] + inten['no Cold War effect file']),
                            why='brighter than a BO3 colour can be, or the part / Cold War file was not found: ' + '; '.join(inten_notes[:6])))
    mats = sorted(a.split(',', 1)[1] for a in assets if a.startswith('material,'))
    flares = sorted(a.split(',', 1)[1] for a in assets if a.startswith('lensflare,'))
    flares_made, flare_notes = lens_flares(eff_dir, out, name, say)
    flares = [f for f in flares if f not in flares_made]
    not_yet += flare_notes
    from . import fxmaterials
    mats_made, mat_notes, mat_report = fxmaterials.convert(eff_dir, out, name, say)
    if mat_report:
        (out / 'fx_materials_report.json').write_text(json.dumps(mat_report, indent=1), encoding='utf8')
    made60 = {int(h, 16) & ((1 << 60) - 1) for h in mats_made}

    def _made(m):
        try:
            return int(m.split(' ')[0].rsplit('_', 1)[-1], 16) & ((1 << 60) - 1) in made60
        except ValueError:
            return False
    mats = [m for m in mats if not _made(m)]
    not_yet += mat_notes
    from . import fxmodels
    extra, off_notes = recover_fx_models(eff_dir, out, name, say)
    models_made, model_notes, model_report = fxmodels.convert(eff_dir, out, name, say, extra=extra)
    model_notes = off_notes + model_notes
    if model_report:
        (out / 'fx_models_report.json').write_text(json.dumps(model_report, indent=1), encoding='utf8')
    not_yet += model_notes
    beams_made = set(mat_report.get('beams') or []) if mat_report else set()
    other = sorted(a for a in assets if not a.startswith(('material,', 'lensflare,', 'fx,')) and not (a.startswith('xmodel,') and a.split(',', 1)[1].split(' ')[0] in models_made)
                   and not (a.startswith('beam,') and a.split(',', 1)[1].strip() in beams_made))
    (out / 'fx_needs.txt').write_text(
        'What the effect files of %s name and this package does NOT bring yet. Until these exist in Black Ops 3 the effects play without them.\n\n'
        'MATERIALS (%d)\n%s\n\nLENS FLARES (%d)\n%s\n\nOTHER (%d)\n%s\n' % (name, len(mats), '\n'.join('  ' + m for m in mats), len(flares), '\n'.join('  ' + m for m in flares), len(other), '\n'.join('  ' + m for m in other)), encoding='utf8')
    if mats:
        not_yet.append(dict(what='%d materials the effects name' % len(mats), why='not made: no sprite of the effects draws them, or they could not be converted (fx_needs.txt lists them)'))
    if flares:
        not_yet.append(dict(what='%d lens flares the effects use' % len(flares), why='the flare files are not exported yet (fx_needs.txt lists them)'))
    if other:
        not_yet.append(dict(what='%d other things the effects name (sounds, beams, vector fields, models that were not exported)' % len(other), why='not brought by this package yet (fx_needs.txt lists them)'))
    empty = [n for n, lines in dropped_all if any('every element was dropped' in ln for ln in lines)]
    if empty:
        not_yet.append(dict(what='%d effects that have no Black Ops 3 form at all' % len(empty), why='every element of them is of a kind Black Ops 3 does not have (for example the controllers that animate lights, which the lights part handles): ' + ', '.join(empty[:8])))
    return not_yet


def run(o, say=print):
    """fx-placements CAPTURE.json --out FOLDER --name NAME [--fx-folder FOLDER_IN_RAW_FX]"""
    say('EXPERIMENTAL: placed effects: where they are, what switches them, and the effect files the decoder wrote for them.')
    eff_dir = Path(o.effects) if getattr(o, 'effects', None) else None
    names, eff_rows = {}, []
    if eff_dir is not None and (eff_dir / 'result.json').is_file():          # hash -> the name the effect file has (the names inside the files line up with these)
        eff_rows = json.loads((eff_dir / 'result.json').read_text(encoding='utf8')).get('effects') or []
        names = {str(e['hash']).lower().lstrip('0'): e['name'] for e in eff_rows if e.get('status') == 'exported' and e.get('name') and (eff_dir / (e['name'] + '.efx')).is_file()}
    cap = json.loads(Path(o.capture).read_text(encoding='utf8'))
    cap = cap.get('placements') if isinstance(cap, dict) else cap
    name = o.name
    folder = (getattr(o, 'fx_folder', None) or 'cold_war/' + name).strip('/\\').replace('\\', '/')
    out = Path(o.out)
    out.mkdir(parents=True, exist_ok=True)
    layers = ['world', 'fx_state', 'exploder', 'aether_state', 'cutscene']
    sub_layers = set()
    from .lights import sub_layer
    lines = ['iwmap 4', '"000_Global" flags  active'] + ['"000_Global/%s fx %s" flags  expanded' % (name, x) for x in layers] + ['// entity 0', '{', '"classname" "worldspawn"', '}']
    counts, groups, cut, sounds, rows, n = collections.Counter(), collections.Counter(), collections.Counter(), set(), [], 1
    aether = collections.Counter()
    # An effect whose every element was dropped (e.g. only Cold War light controllers, which the lights part handles) is a header with no
    # element block: Radiant's effect reader then fails on it ("normalsShapeAngles", "unknown field ''" at the last line; zm_game_show
    # fx_6f347a8c4f84cc47, 2026-11-28). Such an effect is neither written nor placed, and that is said.
    empty_fx = set()
    for e in eff_rows:
        src = eff_dir / (str(e.get('name')) + '.efx') if eff_dir is not None else None
        if e.get('status') == 'exported' and src is not None and src.is_file():
            if not any(ln.startswith('{') for ln in src.read_text(encoding='utf8', errors='replace').splitlines()):
                empty_fx.add(e['name'])
    skipped_empty = collections.Counter()
    for i, p in enumerate(cap):
        d = decode(p)
        if names.get(d['fx_hash'].lstrip('0')) in empty_fx:
            rows.append(dict(placement=i, effect=d['fx_hash'], control=[], groups=[], state_mask=d['state_mask'], origin=d['origin'], written=False,
                             why='the effect has no element Black Ops 3 can draw: not written, not placed'))
            skipped_empty[names[d['fx_hash'].lstrip('0')]] += 1
            continue
        first, kinds, live = control(d)
        rows.append(dict(placement=i, effect=d['fx_hash'], control=kinds, groups=[a['name'] for a in d['names']], state_mask=d['state_mask'], origin=d['origin'], written=True))
        if first == 'cinematic':          # only cutscene groups play it: nothing is left out, it gets a layer of its own
            first, live = 'cutscene', list(d['names'])
            for a in d['names']:
                cut[a['name']] += 1
        ent = ['// entity %d' % n, '{', 'guid "{%s}"' % str(uuid.uuid5(uuid.NAMESPACE_URL, '%s/fx/%d' % (name, i))).upper(), 'layer "000_Global/%s fx %s"' % (name, sub_layer(first, sorted(a_['name'] for a_ in d['names']), d['state_mask'], sub_layers)),
               '"classname" "fx"', '"fxdef" "%s"' % (names.get(d['fx_hash'].lstrip('0')) or '%s/fx_%s' % (folder, d['fx_hash'])), '"origin" "%s"' % ' '.join('%.6g' % x for x in d['origin']),
               '"angles" "%s"' % ' '.join('%.6g' % x for x in d['angles']), '"delay" "%d"' % d['delay'], '"timescale" "1"', '"primaryLightFraction" "1"']
        from .lights import AETHER_MASK
        smask = d['state_mask'] & AETHER_MASK if first == 'aether_state' else d['state_mask']
        ent += ['"fxstate%d" "%d"' % (s + 1, (smask >> s) & 1) for s in range(4)]
        if first == 'aether_state':
            for a in live:
                aether[a['name']] += 1
        elif live:
            ent.append('"exploder_count" "%d"' % len(live))
            for k, a in enumerate(live):
                ent.append('"exploder_index_%d" "ver=2 don=%d doff=%d snd= off=%d name=%s"' % (k, a['don'], a['doff'], a['off'], a['name']))
                groups[a['name']] += 1
                if a['sound']:
                    sounds.add('0x%016x' % a['sound'])
        ent += ['"cw_fx_index" "%d"' % i, '"cw_control" "%s"' % '+'.join(kinds), '}']
        lines += ent
        n += 1
        counts[first] += 1
    # vehicle lights (2026-12-03): the looping effects Cold War's destructible props play while whole (police light bars, blinkers, head
    # lights). Not placed effects in Cold War: read from the map's zone by destructfx.build into the cache; one entity each, own layer.
    from . import destructfx
    dfx_notes, dfx_written = [], 0
    dfx = destructfx.placements(eff_dir.parent.parent) if eff_dir is not None else None
    if dfx is None:
        say('   !! vehicle lights (police light bars, blinkers, head lights) NOT in the effects: the cache has no %s (read when the effects part runs with the offline toolkit)' % destructfx.FILE)
        dfx_notes.append(dict(what='the lights of destructible props (police light bars, blinkers, head lights)', why='not read: the cache has no %s' % destructfx.FILE))
    elif dfx:
        new, k, miss = destructfx.entities(dfx, name, folder, names, first=n)
        lines += new
        n += k
        counts['vehicle lights'] += k
        sub_layers.add(destructfx.LAYER)
        rows += [dict(placement=None, effect=destructfx.key(r['effect']), control=[destructfx.CONTROL], groups=[], state_mask=15, origin=r['origin'], written=True,
                      destructible=r['destructible'], tag=r.get('tag_name') or r['tag']) for r in dfx if destructfx.key(r['effect']) in names]
        dfx_written = k
        say('   vehicle lights (effects destructible props play while whole): %d of %d placed on the layer "%s fx %s"; in BO3 they always play (shooting the glass does not stop them)' % (k, len(dfx), name, destructfx.LAYER))
        if miss:
            say('   !! %d vehicle lights NOT placed: their effect files were not decoded: %s' % (len(miss), ', '.join(sorted(set(miss)))))
            dfx_notes.append(dict(what='%d vehicle lights' % len(miss), why='their effect files were not decoded from the game: ' + ', '.join(sorted(set(miss)))))
    at = lines.index('// entity 0')          # one layer per script group / set of effect states, under its kind
    lines[at:at] = ['"000_Global/%s fx %s" flags  expanded' % (name, x) for x in sorted(sub_layers)]
    prefab = out / 'bo3' / 'map_source' / '_prefabs' / name / ('%s_cw_fx.map' % name)
    prefab.parent.mkdir(parents=True, exist_ok=True)
    prefab.write_text('\n'.join(lines) + '\n', encoding='utf8', newline='\n')
    text = ['Effect groups of %s that a SCRIPT switches (Cold War: exploder::exploder / stop_exploder / kill_exploder).' % name, '',
            'An effect of these groups does not play until a script plays its group. Which group plays when is in the map\'s game',
            'script and is NOT in the map data: it cannot be exported. To see a group, put its line in your map script.', '',
            '#using scripts\\shared\\exploder_shared;', '']
    text += ['    exploder::exploder( "%s" );          // %d effects' % (g, c) for g, c in sorted(groups.items())]
    if aether:
        text += ['', 'Dark Aether groups: their effects are NOT exploders, they play in effect states 2 and 3 only (layer "%s fx aether_state"),' % name,
                 'which follow the lighting state: level util::set_lighting_state( 1 ); turns them on.'] + ['    // %s          %d effects' % (g, c) for g, c in sorted(aether.items())]
    if cut:
        text += ['', 'Cutscene groups (their effects are in the layer "%s fx cutscene"; they do not play until the group does):' % name] + ['    exploder::exploder( "%s" );          // %d effects' % (g, c) for g, c in sorted(cut.items())]
    if groups or aether or cut:
        (out / 'fx_groups.txt').write_text('\n'.join(text) + '\n', encoding='utf8')
    elif (out / 'fx_groups.txt').is_file():          # a map without script groups gets no file of empty headers (mp_sm_amsterdam 2026-11-27)
        (out / 'fx_groups.txt').unlink()
    effects = sorted({r['effect'] for r in rows if r['written']})
    not_yet = list(dfx_notes)
    if names:          # the effect files, and the effects they start, go to share/raw/fx under their own names
        not_yet += effect_files(eff_dir, out, name, eff_rows, empty_fx, say)
    if empty_fx:
        say('   !! %d effects have no element Black Ops 3 can draw: NOT written and NOT placed (%d placements; an effect file without elements stops Radiant\'s effect reader): %s'
            % (len(empty_fx), sum(skipped_empty.values()), ', '.join(sorted(empty_fx)[:8])))
    missing_fx = sorted({r['effect'] for r in rows if r['written'] and r['effect'].lstrip('0') not in names})
    if missing_fx:
        not_yet.append(dict(what='the effect files of %d placed effects' % len(missing_fx), why=('they were not decoded from the game (load the map and export again): ' if not names else 'the decoder did not write them: ') + ', '.join(missing_fx[:10])))
    if groups:
        not_yet.append(dict(what='when each of the %d effect groups plays' % len(groups), why='it is in the game script, not in the map data (fx_groups.txt has a line per group)'))
    if sounds:
        not_yet.append(dict(what='%d sounds that groups start' % len(sounds), why='only their hashes are known'))
    script_fx = sorted(e['name'] for e in eff_rows if e.get('script') and e.get('status') == 'exported' and e.get('name') and (out / 'bo3' / 'share' / 'raw' / 'fx' / (e['name'] + '.efx')).is_file())
    if script_fx:          # loaded with the map, placed by nothing: what its scripts start. In the package, registered by a script, never played
        say('   effects only scripts start: %d put in the package; a generated script registers them and plays none (hidden)' % len(script_fx))
    (out / 'fx_report.json').write_text(json.dumps(dict(schema='cw-bo3-fx-placements-v1', experimental=True, map=name, placements=len(cap), written=n - 1, by_control=dict(counts), groups=dict(groups), script_effects=script_fx,
                                                        cutscene_groups=dict(cut), effects=effects, not_exportable_yet=not_yet, rows=rows, prefab=str(prefab)), indent=1), encoding='utf8')
    say('effects: %d of %d placements written%s  ->  %s' % (n - 1 - dfx_written, len(cap), ' (+ %d vehicle lights)' % dfx_written if dfx_written else '', prefab))
    for k in ('world', 'fx_state', 'exploder', 'cutscene'):
        if counts.get(k):
            say('   %-22s %d' % (k, counts[k]))
    for x in not_yet:
        say('   NOT EXPORTABLE YET: %s: %s' % (x['what'], x['why']))
    return 0


def _fnv64(t):
    h = 0xcbf29ce484222325
    for c in t.lower().encode('utf8'):
        h = ((h ^ c) * 0x100000001b3) & 0xFFFFFFFFFFFFFFFF
    return h


def recover_fx_models(eff_dir, out, name, say=print):
    """The models the effects draw that the game did not give (not loaded when the map was read, or the read stopped): exported now from the
    GAME FILES by the offline toolkit (no game needed), like the map's own missing models, and put into the package with their materials.
    The effect files name a model by the hash of its name (xmodel_<FNV-1a 64>): the offline export gives the names, the hash ties them back.
    -> ({token: Black Ops 3 model name}, [notes])"""
    import time
    from . import fill, fxmodels, package
    miss = fxmodels.missing_tokens(eff_dir)
    if not miss:
        return {}, []
    work = Path(out) / 'report' / 'experimental' / 'fx_models_offline'
    set_dir, why, note = fill.export_offline(miss, '%s_fxprops_%s' % (name, time.strftime('%m%d_%H%M%S')), work, say)
    say('   ' + note)
    if set_dir is None:
        return {}, [dict(what='%d models the effects draw that the game did not give' % len(miss), why='NOT RECOVERED: ' + note)]
    names = sorted(d.name for d in (Path(set_dir) / 'model_export').glob('*/*') if d.is_dir())
    got, _why, notes, texts = fill.take(names, [set_dir], Path(out) / 'bo3', name + '_fx_models_offline', lambda s_, d_: package._place(s_, d_, True), say)
    package.place_techsets(Path(out) / 'bo3', texts)
    by_tok = {'xmodel_%016x' % _fnv64(n): b for n, b in got.items()}
    extra = {t: by_tok[t] for t in miss if t in by_tok}
    say('   fx props recovered from the game files: %d of %d (materials by the map-model rules, not the fx shader families)' % (len(extra), len(miss)))
    out_notes = []
    if len(extra) < len(miss):
        out_notes.append(dict(what='%d of %d models the effects draw' % (len(miss) - len(extra), len(miss)),
                              why='neither the game nor its files gave them: their slot in the effect is left empty (%s)' % ', '.join(sorted(set(miss) - set(extra))[:8])))
    if extra:
        out_notes.append(dict(what='the materials of %d fx props recovered from the game files' % len(extra),
                              why='made by the map-model rules, not translated from their fx shader family (motion like scrolling is not carried for these)'))
    return extra, out_notes


def fx_gallery(out, name, script_effects=(), spacing=512.0, per_row=16):
    """an effects gallery for debugging: every effect the map places (from <name>_cw_fx.map) and every effect only its scripts start, ONCE each,
    in rows `spacing` apart, at the angles the map most often places it with (script ones: pointing up, as most placed ones). Each entity has
    targetname = the effect's name (find it in Radiant's entity list) and a layer per kind. -> prefab path relative to map_source, or None"""
    import re
    src = Path(out) / 'bo3' / 'map_source' / '_prefabs' / name / ('%s_cw_fx.map' % name)
    angles = collections.defaultdict(collections.Counter)
    if src.is_file():
        for b in re.findall(r'\{\n(.*?)\n\}', src.read_text(encoding='utf8', errors='replace'), re.S):
            kv = dict(re.findall(r'"([^"]+)" "([^"]*)"', b))
            if kv.get('classname') == 'fx' and kv.get('fxdef'):
                angles[kv['fxdef']][kv.get('angles', '0 0 0')] += 1
    common = collections.Counter(a for c in angles.values() for a in c.elements()).most_common(1)
    up = common[0][0] if common else '-90 0 0'
    items = [(fx, c.most_common(1)[0][0], 'placed') for fx, c in sorted(angles.items())]
    items += [(fx, up, 'script') for fx in sorted(set(script_effects) - set(angles))]
    if not items:
        return None
    lines = ['iwmap 4', '"000_Global" flags  active', '"000_Global/%s fx gallery placed" flags  expanded' % name, '"000_Global/%s fx gallery script" flags  expanded' % name,
             '// entity 0', '{', '"classname" "worldspawn"', '}']
    for i, (fx, ang, kind) in enumerate(items):
        x, y = (i % per_row) * spacing, (i // per_row) * spacing
        lines += ['// entity %d' % (i + 1), '{', 'guid "{%s}"' % str(uuid.uuid5(uuid.NAMESPACE_URL, '%s/fx_gallery/%s' % (name, fx))).upper(),
                  'layer "000_Global/%s fx gallery %s"' % (name, kind), '"classname" "fx"', '"fxdef" "%s"' % fx, '"targetname" "%s"' % fx.replace('/', '_'),
                  '"origin" "%g %g 0"' % (x, y), '"angles" "%s"' % ang, '"delay" "0"', '"timescale" "1"', '"primaryLightFraction" "1"',
                  '"fxstate1" "1"', '"fxstate2" "1"', '"fxstate3" "1"', '"fxstate4" "1"', '}']
    rel = '_prefabs/%s/%s_fx_gallery.map' % (name, name)
    p = Path(out) / 'bo3' / 'map_source' / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text('\n'.join(lines) + '\n', encoding='utf8', newline='\n')
    (Path(out) / 'fx_gallery.txt').write_text('Effects gallery of %s: %d effects once each, %g units apart, %d to a row (row 0 starts at the prefab\'s origin).\n'
                                              'Placed effects first (in the map\'s own angles), then the ones only scripts start. targetname = the effect.\n\n' % (name, len(items), spacing, per_row)
                                              + '\n'.join('%4d  row %2d col %2d  %-7s %s' % (i, i // per_row, i % per_row, k, fx) for i, (fx, _a, k) in enumerate(items)) + '\n', encoding='utf8')
    return rel
