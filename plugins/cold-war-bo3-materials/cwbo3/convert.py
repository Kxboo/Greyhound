"""Greyhound Cold War exports (material .txt + images) -> one BO3 GDT with the material types of rules/, plus converted images.

    <out>/source_data/<set>.gdt                image.gdf and material.gdf entries
    <out>/texture_assets/<set>/<image>.png     converted images
    <out>/material_report.json                 per material: BO3 type, status, flags, missing images
Nothing is written into the BO3 folder.
"""
import collections
import contextlib
import hashlib
import importlib
import json
import math
import os
import re
import shutil
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import gallery, images, models, planner, ramps

LIMIT = 63            # BO3 asset names
PROTECTED = {'mtl_zm_ndu_dark_aether_bio_01'}   # set by hand, never written
IMAGE_KEYS = ('arabicUnsafe baseImage clampU clampV colorSRGB compositeChannel1 compositeChannel2 compositeChannel3 compositeChannel4 compositeImage1 '
              'compositeImage2 compositeImage3 compositeImage4 compositeSample1 compositeSample2 compositeSample3 compositeSample4 compositeType '
              'compressionMethod coreSemantic doNotResize forceStreaming fromAlpha germanUnsafe glossVarianceScale himipStreaming imageType japaneseUnsafe '
              'legallyApproved matureContent mipBase mipMask mipMode mipNorm noMipMaps noPicMip premulAlpha semantic streamable textureAtlasColumnCount '
              'textureAtlasRowCount type').split()
# Custom techsets the plugin ships (bo3_techsets\\: techsetdef + shader source, copied into BO3 by the map export tool's install step). The planner
# knows the two revealed-layer techsets under the name of the BO4 map they were first made for; a Cold War material gets the Cold War copy
# (reviewed 2026-11-25: the zm_red shader clamps the colour by the detail texture's X channel, which is wrong for a Cold War detail normal map).
CW_TECHSETS = {'zm_red_native_detail_alphatest_reveal': 'cw_lit_detail_alphatest_reveal',
               'zm_red_native_detail_alphatest_reveal_plus': 'cw_lit_detail_alphatest_reveal_plus'}
planner.BO3_T.setdefault('cw_water_cutaway', dict(name='cw_water_cutaway', category='Geometry Custom', origin='custom', textures=[], constants=[], features=['depth_only'], is_include=True, is_csdef=False))          # is_include: never picked by the planner, only by the cutaway rule
# (2026-12-19) Cold War's FFT ocean (ocean_fft below): BO3's water_shore_nonflat fields (it includes water_shore_base + water_shore_scroll_base and runs
# their vertex stage) plus our cg18..cg30; only the FFT-ocean rule picks it
if 'water_shore_nonflat' in planner.BO3_T:
    planner.BO3_T.setdefault('cw_ocean_fft', dict(planner.BO3_T['water_shore_nonflat'], name='cw_ocean_fft', category='Geometry Custom', origin='custom', is_include=True,
                             # (2026-12-20) its noiseMap's own default $white is refused there by the linker ('2d', a mask is expected)
                             textures=[dict(x, default_image='$white_multimask') if x.get('gdt_field') == 'colorMap03' else x for x in planner.BO3_T['water_shore_nonflat']['textures']]))
    if 'water_shore_nonflat' in planner.STOCK and 'cw_ocean_fft' not in planner.STOCK:          # its built-in pictures ($black control map ...) as water_shore_nonflat's
        planner.STOCK['cw_ocean_fft'] = planner.STOCK['water_shore_nonflat']
for _old, _new in CW_TECHSETS.items():
    if _old in planner.BO3_T and _new not in planner.BO3_T:
        planner.BO3_T[_new] = dict(planner.BO3_T[_old], name=_new)
        if _old in planner.STOCK:
            planner.STOCK[_new] = planner.STOCK[_old]
TECH_BUILTINS = {(t, f): m for t, e in planner.STOCK.items() for f, m in e['builtins'].items()}
FIELD_BUILTINS = {}
for (_t, _f), _m in TECH_BUILTINS.items():
    FIELD_BUILTINS.setdefault(_f, collections.Counter()).update(_m)


def _field_semantic(t, f):
    """the image usage a BO3 type expects in a GDT field (a list when it accepts several), or None"""
    for _x in (planner.BO3_T.get(t) or {}).get('textures') or []:
        if _x.get('gdt_field') == f:
            return tuple(_x['semantic']) if isinstance(_x.get('semantic'), list) else _x.get('semantic')
    return None


# BUILT-IN PICTURES BY USAGE (2026-11-28). A built-in picture ($gray_color, $snow, $color ...) is a picture of the engine, not of a material type: one that
# stock BO3 materials bind in a field with a given usage can be bound in that field on any type with the same usage. Before, a Cold War built-in was kept
# only when stock materials of the SAME BO3 type had used it, else the field got that type's most common built-in, an unrelated colour: zm_game_show
# 2026-11-28 (4,238 cached model materials): 124 colour maps changed, e.g. car paint $gray_color -> $black_color on lit_micro_tile_triple_mix_advanced (the
# colour tint then multiplies black: black cars), $snow -> $black_color (gold statue, white pipes), $color -> $white_diffuse on 11 lit_decal_reveal decals.
USAGE_BUILTINS = {}
for (_t, _f), _m in TECH_BUILTINS.items():
    USAGE_BUILTINS.setdefault((_f, _field_semantic(_t, _f)), collections.Counter()).update(_m)


# (2026-11-28, zm_gluboko link) every usage stock BO3 binds each built-in picture with: a built-in never goes into a field whose usage it does not
# have. $black_specular is a specularMask picture; on a *_fullspec* type specColorMap wants a specularMap one: the linker rejected 6 gluboko and 28
# game_show screen materials ("mismatched usage ... no techset for surface") because the field-only fallback let it in. Treyarch's fullspec
# materials use $specular there (94 of 96 in _midgetblaster; 2 $specular_ice).
BUILTIN_USAGES = {}
for (_f, _s), _m in USAGE_BUILTINS.items():
    for _src in _m:
        BUILTIN_USAGES.setdefault(_src, set()).update(_s if isinstance(_s, tuple) else (_s,))


def usage_fits(t, field, src):
    """False only when the field's usage is known and the built-in is known to stock BO3 with other usages only"""
    sem = _field_semantic(t, field)
    if not sem or src not in BUILTIN_USAGES:
        return True
    return bool(set(sem if isinstance(sem, tuple) else (sem,)) & BUILTIN_USAGES[src])


def fitting_builtin(t, field):
    """the built-in stock BO3 binds most in this field with this usage, or None"""
    c = USAGE_BUILTINS.get((field, _field_semantic(t, field)))
    return max(c, key=c.get) if c else None


def builtin_ok(t, field, src):
    """the built-in picture src can stay in this field of BO3 type t"""
    if not usage_fits(t, field, src):
        return False
    return src in (TECH_BUILTINS.get((t, field)) or {}) or src in (USAGE_BUILTINS.get((field, _field_semantic(t, field))) or {}) or (
        not TECH_BUILTINS.get((t, field)) and src in FIELD_BUILTINS.get(field, {}))


def safe(n):
    return ''.join(c if c.isalnum() or c in '_-' else '_' for c in n.replace('/', '_'))


def short(n):
    return n if len(n) <= LIMIT else n[:LIMIT - 8] + '_' + hashlib.sha1(n.encode()).hexdigest()[:7]


# Cold War material names that Black Ops 3 already uses for a material of Treyarch's own: BO3 keeps the FIRST definition, so ours would get Treyarch's,
# whose type the mod tools may not even have (mp_miami 2026-12-02: water_cutaway -> Treyarch's "custom" techset, Radiant "Failed to register techset
# 'custom' for material 'water_cutaway'"). Ours are written under a cw_ name; the models name them the same way (bo3_material_name).
STOCK_NAME_CLASH = {'water_cutaway': 'cw_water_cutaway', 'rope': 'cw_rope_mtl'}          # rope: ropes.py writes its own cw_rope (the rope entities' type)


# (2026-12-11, a user on Nuketown: "Why are radiant tool materials appearing in game" on p9_nt6_stove_kitchen and p9_nt6_ceiling_fan_01)
# Cold War still carries Black Ops 3-era materials under their old names (mtl_p7_con_dark_grey, mtl_p7_zm_tra_stove_kitchen_*): 'p7' is Black
# Ops 3's own prop generation, so the game's own material of that name can win over ours in game. Every Cold War material named like one of
# Black Ops 3's own is written under a cw_ name, as water_cutaway above; the models name it the same way (this function).
STOCK_PREFIXES = ('mtl_p7_',)


# (2026-12-14, the user on the installer's list: "for shadow caster and no draw are you using the correct tools material and techset?") Cold War
# has materials named exactly like Black Ops 3's own tool / code materials (nodraw, nodraw_decal, shadowcaster, caulk, origin, rope, white ...:
# 115 in the material database). Written under the same name they were a second definition: the installer had to rename them per map
# (nodraw_mp_raid ...) and listed them as SERIOUS clashes. Every such name (rules/bo3_stock_material_names.json, the 351 names of BO3's
# tools.gdt / code.gdt) is written under a cw_ name now. BO3's own tool materials are brush tools: on a model shadowcaster draws black.
_STOCK_NAMES = None


def stock_names():
    global _STOCK_NAMES
    if _STOCK_NAMES is None:
        try:
            _STOCK_NAMES = {x.lower() for x in json.loads((Path(__file__).resolve().parents[1] / 'rules' / 'bo3_stock_material_names.json')
                                                           .read_text(encoding='utf8')).get('names') or []}
        except (OSError, ValueError):
            _STOCK_NAMES = set()
    return _STOCK_NAMES


def bo3_material_name(n):
    """the BO3 name of a Cold War material (mc/x -> x), clash-safe"""
    s = short(safe(str(n).split('/', 1)[-1]))
    if s in STOCK_NAME_CLASH:
        return STOCK_NAME_CLASH[s]
    if s.lower().startswith(STOCK_PREFIXES) or s.lower() in stock_names():
        return short('cw_' + s)
    return s


def image_name(src, recipe, params):
    if recipe in ('color', 'single_channel_r', 'color_rgb') and not params:
        return short(safe(src))
    return short(f"{safe(src)}_{recipe.split('_')[0]}{hashlib.sha1(json.dumps([recipe, params], sort_keys=True, default=str).encode()).hexdigest()[:6]}")


def norm_semantic(s):
    """One spelling per texture semantic: the rule file's alias table, unknown hashes in upper case."""
    s = planner.ALIAS.get(s, s)
    return re.sub(r'^unk_semantic_0x([0-9A-Fa-f]+)$', lambda m: 'unk_semantic_0x' + m.group(1).upper(), s)


def finish_material(name, techset, imgs, settings, path=None, source='greyhound'):
    """The checks every material gets before it is planned, whatever it was read from (a Greyhound text file here; the zone
    records in the offline exporter, the offline toolkit's cw_planner_bridge.py): unusable settings dropped, techset key."""
    rr = settings.get('perceptualRoughnessRange')
    dropped = []
    constant = None
    if rr and not (len(rr['value']) == 2 and 0 <= rr['value'][0] < rr['value'][1] <= 1):
        if len(rr['value']) == 2 and 0 < rr['value'][0] == rr['value'][1] <= 1:
            constant = float(rr['value'][0])          # lo == hi: one roughness whatever the map says (303 wz_zoo materials, 0.9036); used by refine()
        elif any(rr['value']):
            dropped.append('REVIEW: exported perceptualRoughnessRange %s is not a usable range; the typical range is used' % rr['value'])
        del settings['perceptualRoughnessRange']
    for k, n in (('colorTint', 3), ('specColorTint', 3), ('revealScale', 2)):   # too short to use
        if k in settings and len(settings[k]['value']) < n:
            del settings[k]
    try:
        key = '%x' % (int(re.sub(r'^(x?techset_|0x)', '', techset or ''), 16) & 0x0fffffffffffffff)
    except ValueError:
        key = None
    return dict(name=name, techset=key, images=imgs, settings=settings, source=source, path=None if path is None else str(path), reader_flags=dropped, roughness_constant=constant)


def read_material(path):
    """Greyhound's per-material text: Name / Techset lines, semantic,image rows, then name,type,x,y,z,w constants."""
    name, techset, imgs, settings, mode = None, None, {}, {}, None
    for ln in Path(path).read_text(encoding='utf8', errors='replace').splitlines():
        ln = ln.strip()
        if ln.startswith('Name:'):
            name = ln[5:].strip()
        elif ln.startswith('Techset:'):
            techset = ln[8:].strip()
        elif ln == 'semantic,image_name':
            mode = 'img'
        elif ln == 'name,type,x,y,z,w':
            mode = 'set'
        elif mode == 'img' and ln and ',' in ln:
            s, i = ln.split(',', 1)
            imgs.setdefault(norm_semantic(s), i.split('/')[-1].split('\\')[-1])
        elif mode == 'set' and ln.count(',') >= 5:
            n, t, *v = ln.split(',')
            k = int((re.match(r'[a-z]+([2-4])?', t) or [0, None])[1] or 1)   # float2; older exports wrote float22 / float33
            try:
                settings[n] = dict(value=[float(x) for x in v[:k]], origin='greyhound_txt')
            except ValueError:
                pass
    return finish_material(name, techset, imgs, settings, path)


EMISSIVE_CONSTANTS = ('hdrScale', 'emissiveTint1', 'emissiveTint', 'emissiveFalloffPower', 'emissiveScale', 'flickerPower')
BACKLIT_CONSTANTS = ('backlightScatterColor', 'backscatterTint')
PUDDLE_CONSTANTS = ('normalTiling', 'normalScrolling', 'normalHeights')
WEATHER_CONSTANTS = ('weatherHarshness', 'weatherThreshold')


def weather_layer_off(m):
    """(2026-12-07, zm_mauer sandbags mtl_p9_lat_sandbag_cover_grime_01 "so much white on it") A micro-tile blend whose techset carries the weather
    constants (weatherHarshness / weatherThreshold) and whose second layer is plain white (colorMapDetail2 a $white built-in or not bound) is
    Cold War's weather layer: snow build-up, revealed by mixMap (here i_t7_glass_snow_buildup_03_backlit_r) only as far as the map's weather
    asks. BO3 has no weather amount, so the layer was drawn at full strength: white patches over the model. Off ($black_reveal, as 73 of
    Treyarch's 248 lit_micro_tile_blend_plus materials have it). On zm_mauer 4 materials carry the weather constants; only this one has the
    white layer (the other 3 blend a real paint / grunge picture and are left alone). -> (m, note or None)"""
    im = m.get('images') or {}
    if not any(k in (m.get('settings') or {}) for k in WEATHER_CONSTANTS):
        return m, None
    mix, layer2 = str(im.get('mixMap') or ''), str(im.get('colorMapDetail2') or '$white_diffuse')
    if not mix or mix.startswith('$') or not layer2.startswith('$white'):
        return m, None
    return dict(m, images=dict(im, mixMap='$black_reveal')), ('weather layer off: layer 2 is plain white (%s) revealed by %s as far as the '
                                                               "map's weather asks; BO3 has no weather amount, so it would be white patches" % (layer2, mix))


def has_emissive(m):
    """the material binds an authored emissive map / flicker lookup or carries an emissive constant"""
    im = m['images']
    return any(k in m['settings'] for k in EMISSIVE_CONSTANTS) or any(not str(im[k]).startswith('$') for k in ('emissiveMap', 'flickerLookupMap', 'edgeEmissiveMap') if k in im)


def backlight_on(m):
    """the material's backlight colour (backlightScatterColor / backscatterTint) is set and not black"""
    s = m.get('settings') or {}
    for k in BACKLIT_CONSTANTS:
        v = s.get(k)
        v = v.get('value') if isinstance(v, dict) else v
        try:
            if v and any(abs(float(x)) > 1e-3 for x in list(v)[:3]):
                return True
        except (TypeError, ValueError):
            continue
    return False


def family_for(m):
    """Family of a techset no shader was read for: decoded surface class + the bound inputs. Always flagged.
    (2026-11-25, from the user's Radiant review of wz_zoo)
    - Class 'emissive' is Cold War's draw group, not a statement that the surface emits light. In the wz_zoo set every emissive-class material with
      an emissive map or an emissive constant sits on its own techsets; the two techsets with neither are the glass family's opaque variant
      (114 catalog materials named glass / painting / screen / bottle: picture frames, liquor bottles) and the backlit one (lamp covers with a
      thicknessMap slot and backlight constants). Planned as emissive they got a glowing, scrolling camo type. Without emissive data the class is
      read as opaque, or as backlit when the material has the backlit inputs.
    - An opaque material with an authored reveal map and no mix is a revealed layer (the reviewed non-decal shaders that sample a revealMap are
      opaque_reveal / opaque_reveal_alphatest, 3 of 3)."""
    u, im = planner.UNCOVERED.get(m['techset']) or {}, m['images']
    cls = u.get('family') if u.get('family') in ('alphatest', 'emissive_alphatest', 'effect') else u.get('cls')
    if cls == 'decal':
        return 'decal_reveal' if 'revealMap' in im else 'decal_alphamap' if 'alphaMap' in im else 'decal_coloralpha', u
    if cls in ('alphatest', 'emissive_alphatest'):
        if 'specColorMapThick' in im:
            return 'foliage_thickness', u
        # (2026-12-09, review of Nuketown) an alpha-tested material with an AUTHORED reveal map is a revealed alpha-test layer, as record_family
        # already plans it for inferred decal families: rust / graffiti decals on cars and the trailer, bookcase damage (7 on Nuketown) lost their
        # reveal as opaque_alphatest; stock lit_alphatest_reveal takes colorMap, normalMap, revealMap, tintMask. Not the impostor cards' depth
        # picture (techset 4b433ddd3263182, see record_family).
        if 'revealMap' in im and not str(im['revealMap']).startswith('$') and str(m.get('techset') or '').lower() != '4b433ddd3263182':
            return 'opaque_reveal_alphatest', u
        return 'opaque_alphatest', u
    if cls == 'blend':
        return 'forward_lit_transparent', u
    if cls == 'emissive':
        if has_emissive(m):
            return 'emissive_lit', u
        if 'thicknessMap' in im or any(k in m['settings'] for k in BACKLIT_CONSTANTS):
            return 'backlit_opaque', u
    if cls == 'opaque' and backlight_on(m):
        # (2026-12-07, the user on mp_kgb: "why is the glass pitch black?" - t9_glass_frosted_02_backlit, class opaque, colorTint 0.1,
        # backlightScatterColor 1 1 1) Cold War draws it lit from BEHIND: the dark colour is only what faces you, the light comes through.
        # Planned as plain opaque (lit_plus) the light-through was lost and the glass was nearly black. An opaque-class material whose
        # backlight is on is backlit, like the emissive-class lamp covers above: 1,173 Cold War materials (light covers, curtains, glass) of
        # the material database; the 1 opaque one with backlight 0 0 0 stays opaque.
        return 'backlit_opaque', u
    if 'specColorMapThick' in im:
        return 'foliage_thickness', u
    if 'mixMap' in im:
        return 'mix_detail_blend', u
    if 'revealMap' in im and not str(im['revealMap']).startswith('$'):
        return 'opaque_reveal', u
    if 'detailMap' in im:
        return 'opaque_detailnormal', u
    return 'opaque_speccolor' if 'specColorMap' in im else 'opaque_lit', u


# ---- material database (optional file rules/cw_material_db.json.gz, built by tools/build_material_db.py from the offline zone reader) ----------------
# Greyhound's material text carries about five shader constants. The database holds, per Cold War material name, the techset hash, the surface class
# of the material record and ALL its constants (layer scales, second-layer tint, roughness ranges, reveal settings ...), read offline from the game's
# zones. With it a live capture is planned from the same inputs as an offline export. Without the file everything works as before.
_DB = None


def material_db():
    """The material database (cwbo3/matdb.py): Cold War material name -> [techset hash, surface class, {constant: floats}, hash], and by hash.
    rules/cw_material_db.json.xz, or the older .json.gz. Optional: without the file a material is planned from Greyhound's text alone.
    CWBO3_NO_MATERIAL_DB=1 ignores it, CWBO3_MATERIAL_DB=<file> uses another one."""
    global _DB
    if _DB is None:
        from . import matdb
        rules = Path(__file__).resolve().parents[1] / 'rules'
        p = os.environ.get('CWBO3_MATERIAL_DB') or next((f for f in (rules / 'cw_material_db.json.xz', rules / 'cw_material_db.json.gz') if f.is_file()), None)
        _DB = matdb.MaterialDB() if os.environ.get('CWBO3_NO_MATERIAL_DB') == '1' or not p or not Path(p).is_file() else matdb.load(p)
    return _DB


def db_row(name):
    """-> (row, name in the database) for a material name as Greyhound prints it. Greyhound prints xmaterial_<hash> for a material its name list
    does not have (474 of the 1,110 materials of the wz_zoo capture); the database knows those by hash, so they are found too."""
    db = material_db(); name = name or ''
    if name in db:
        return db[name], name
    mo = re.fullmatch(r'(?:[a-z0-9]+/)?xmaterial_([0-9a-f]+)', name.lower())
    real = db.by_hash(mo.group(1)) if mo else None
    return (db[real], real) if real else (None, None)


def enrich_from_techset(m):
    """A material that is not in the database, whose techset is: the surface class and the tint constant its techset's other materials have.
    (Across the database the techset alone gives the class of 99.98 % of the materials and the tint constants of 100.00 %, matdb.techset_profile.)
    Greyhound prints every tint as "colorTint"; when all materials of the techset carry one tint constant, the printed value is that constant.
    Values are not taken from other materials: only what the text has. Marks what it did in m['database']."""
    prof = material_db().techset_profile(m.get('techset')) if m.get('techset') else None
    if not prof:
        return m
    s, tint = dict(m['settings']), prof['tint']
    if tint is not None and len(tint) == 1 and 'colorTint' in s and s['colorTint'].get('origin') not in ('material_db', 'zone') and len(s['colorTint']['value']) >= 3:
        v = s.pop('colorTint')
        s[tint[0]] = dict(value=[float(x) for x in v['value']], origin='techset')
    m = dict(m, settings=s)
    if prof['surface_class'] and not m.get('surface_class'):
        m['surface_class'] = prof['surface_class']
    m['database'] = dict(name=None, from_techset=dict(materials=prof['materials'], surface_class=prof['surface_class'], tint=list(tint) if tint is not None else None))
    return m


def enrich(m):
    """Fill a material read from Greyhound text from the database: constants, the surface class, and the techset when the text has none.
    The database's value wins over Greyhound's: where the two differ Greyhound's is a row of zeros it could not read (wz_zoo capture, 2026-11-25:
    specColorTint 82 materials, useColorSpec 7, baseNormalHeight 3; every other captured constant agreed). The material keeps the name Greyhound
    gave it (the model files refer to that name); the real name is kept as information. Marks what it did in m['database']."""
    row, real = db_row(m.get('name'))
    if not row:
        return enrich_from_techset(m) if os.environ.get('CWBO3_NO_TECHSET_PROFILE') != '1' else m
    techset, cls, consts = row[:3]
    added = [k for k in consts if k not in m['settings']]
    changed = [k for k in consts if k in m['settings'] and [round(float(x), 4) for x in m['settings'][k]['value']] != [round(float(x), 4) for x in consts[k]]]
    reader_flags = m.get('reader_flags')
    if 'colorTint' in m['settings'] and 'colorTint' not in consts and any(n in consts for n, _ in TINT_CONSTANTS):
        del m['settings']['colorTint']          # Greyhound prints the soft-light / colour-light tint as "colorTint": the database has it under its real name
    for k, v in consts.items():
        m['settings'][k] = dict(value=[float(x) for x in v], origin='material_db')
    m = finish_material(m['name'], m['techset'] or techset, m['images'], m['settings'], m.get('path'), m.get('source', 'greyhound'))
    if reader_flags is not None:
        m['reader_flags'] = reader_flags
    m['surface_class'] = cls
    m['database'] = dict(name=real, constants_added=len(added), constants_replaced=changed)
    return m


# The Cold War shaders have three base-colour tint constants, and which one a material carries says how its shader applies it (2026-11-25):
#   colorTint             multiply      99 of the 99 reviewed shaders with a known tint mode whose materials carry it
#   colorTintSoftLight    soft light     7 of 7
#   colorTintColorLight   colour light   1 of 1   (const_54b415b9 in data written before the name was found: the name hashes to 0x54b415b9)
# Greyhound prints all three as "colorTint" (wz_zoo capture: its value equals the database's colorTintSoftLight on 17 of 17 materials and the
# database's colorTintColorLight on 14 of 14), so its text alone cannot tell them apart. The database and the zone record can: their names are
# the game's (setting origin 'material_db' / 'zone').
TINT_CONSTANTS = (('colorTint', 'multiply'), ('colorTintSoftLight', 'soft_light'), ('colorTintColorLight', 'color_light'), ('const_54b415b9', 'color_light'))
MASK_VALUE = {'$white_reveal': 1.0, '$reveal': 1.0, '$half_reveal': 0.5, '$black_reveal': 0.0}   # built-in pictures bound as a tint mask ($reveal's value is assumed)
# The colour of Cold War's built-in colour pictures, RGBA 0..255: every pixel of the 8 x 8 picture Greyhound exports for it (--global-images, 21 vault models,
# 2026-11-28; each picture is one colour; $reveal is 255 too, which confirms MASK_VALUE's assumed 1.0). Used when a decal's colour is a built-in and its cut-out
# a real alpha picture: the picture is made from this colour + that alpha (material_fields, images.py builtin_alpha_pack).
BUILTIN_RGBA = {'$white_diffuse': (255, 255, 255, 255), '$black_color': (0, 0, 0, 255), '$blacktransparent_color': (0, 0, 0, 0), '$color': (175, 177, 175, 255),
                '$color_black_40': (44, 45, 44, 255), '$gray_color': (169, 170, 169, 255), '$gray': (32, 32, 32, 255), '$snow': (241, 243, 241, 255)}


def tint_hint(m):
    """-> (m, hint): for a material whose constant names are the game's own, the tint constant it carries and the tint mode that goes with that name.
    The value is put under 'colorTint', where the planner reads it. No hint when the only tint is one Greyhound printed, when there is none, or when
    the material carries two of them (331 clutter materials in the catalog have colorTint and colorTintSoftLight with one value: undecided)."""
    s = m['settings']
    found = [(n, mode) for n, mode in TINT_CONSTANTS if n in s and s[n].get('origin') in ('material_db', 'zone', 'techset') and len(s[n]['value']) >= 3]
    if len(found) != 1:
        return m, None
    n, mode = found[0]
    if n != 'colorTint':
        s = dict(s)
        s['colorTint'] = dict(value=[float(x) for x in s[n]['value'][:3]], origin='%s (%s)' % (s[n].get('origin'), n))
        m = dict(m, settings=s)
    return m, dict(constant=n, mode=mode)


IDENTITY = {'scaleUVs': '1', 'scaleUVsEmissive': '1', 'scaleUVsColor': '1', 'uvScale': '1', 'layerDepth': '0'}          # see refine()
POLICY = dict(unknown_tint=os.environ.get('CW_TINT_UNKNOWN', 'multiply').lower(), copy_constants=os.environ.get('CW_COPY_CONSTANTS', 'on').lower())
_PLANNER_OWN = {'baseNormalHeight', 'colorTint', 'specColorTint', 'glossRange', 'glossRange2', 'glossRange3', 'alphaRevealParms', 'alphaRevealRamp', 'alphaRevealSoftEdge', 'revealScale'}


def _expr_fn(expr):
    """'1.0 / <f>' -> a function of the one field it names, or None (BO3's formula text from the techset definition; numbers, + - * /, srgb_to_linear,
    radians)"""
    fields = set(re.findall(r'<(\w+)>', expr))
    if len(fields) != 1:
        return None, None
    f = fields.pop()
    body = expr.replace('<%s>' % f, 'X')
    # (2026-12-09, Gas Station blending review) radians: the micro-tile blend / mix types take rotateUVs1..3 = radians( <uvRotationRate..> ), the GDT
    # field in degrees ("UV Rotation", micro_tile_mix_base.techsetdef; Treyarch's GDTs write it). Cold War's constant of the same name is the angle in
    # radians (rotate(uv - 0.5, rotateUVs_k), decoded in bo3_techsets\templates\cw_skirt.hlsl). Without it 110 of Gas Station's blend materials drew
    # their second / third layer unrotated (90, 45, 30 degrees and others): "rotateUVsN read but not written" on 3,943 report rows.
    if re.search(r'[^0-9eE.+\-*/() X_a-z]', body) or re.sub(r'srgb_to_linear|radians|X|[eE]', '', body).strip(' 0123456789.+-*/()'):
        return None, None
    s2l = lambda c: ((c + 0.055) / 1.055) ** 2.4 if c > 0.04045 else c / 12.92          # noqa: E731
    try:
        fn = eval('lambda X: ' + body, {'__builtins__': {}, 'srgb_to_linear': s2l, 'radians': math.radians})          # checked above: numbers, X, operators, these two
    except SyntaxError:
        return None, None
    return f, fn


def _solve(fn, target):
    """x with fn(x) = target (monotone pieces): a scan for a sign change, then bisection -> x or None"""
    def g(x):
        try:
            return fn(x) - target
        except (ZeroDivisionError, OverflowError, ValueError):
            return None
    pos = sorted({0.0, 1e-6, 1.0, abs(target)} | {10 ** k for k in range(-6, 7)} | {k / 8.0 for k in range(1, 17)})
    neg = sorted({-x for x in pos if x})
    for grid in (pos, neg):          # an even power has two roots: the positive one is the GDT value (Treyarch's fields are >= 0)
        r = _solve_on(g, grid, target)
        if r is not None:
            return r
    return None


def _solve_on(g, grid, target):
    vals = [(x, g(x)) for x in grid]
    for x, y in vals:
        if y is not None and abs(y) <= 1e-9 * max(1.0, abs(target)):
            return x
    for (a, ya), (b, yb) in zip(vals, vals[1:]):
        if ya is None or yb is None or ya * yb > 0:
            continue
        for _ in range(200):
            c = (a + b) / 2
            yc = g(c)
            if yc is None:
                break
            if ya * yc <= 0:
                b, yb = c, yc
            else:
                a, ya = c, yc
        x = (a + b) / 2
        if g(x) is not None and abs(g(x)) <= 1e-5 * max(1.0, abs(target)):
            return x
    return None


def invert_components(comps, v):
    """A BO3 constant whose components are formulas of GDT fields (bo3_techsets[type].constants[].components) and the Cold War value of the constant
    under the same name -> ({field: text}, problem or '') or None when no component can be inverted. Each component that names ONE field is solved for it;
    a field named by several components must give the same value in all of them (else it is not written and said); fixed components must match."""
    if not isinstance(comps, dict) or not v:
        return None
    got, bad = {}, []
    keys = [k for k in ('value', 'x', 'y', 'z', 'w') if k in comps]
    if keys == ['value'] and len(v) >= 3:          # a colour: srgb_to_linear( <field> ) over the whole vector
        c = comps['value']
        f, fn = _expr_fn(c.get('str') or '<%s>' % ((c.get('placeholder') or {}).get('field') or '')) if isinstance(c, dict) else (None, None)
        if f and 'srgb_to_linear' in (c.get('str') or ''):
            return {f: ' '.join('%.6f' % planner.linear_to_srgb(x) for x in v[:3]) + ' 1'}, ''
    for i, k in enumerate(keys):
        if i >= len(v):
            break
        c, target = comps[k], float(v[i] if k != 'value' else v[0])
        if not isinstance(c, dict):          # a fixed number in BO3's formula
            try:
                if abs(float(c) - target) > 1e-3 * max(1.0, abs(target)):
                    bad.append('%s is fixed at %s in BO3, Cold War has %g' % (k, c, target))
            except ValueError:
                pass
            continue
        expr = c.get('str') or ('<%s>' % (c.get('placeholder') or {}).get('field') if (c.get('placeholder') or {}).get('field') else None)
        f, fn = _expr_fn(expr) if expr else (None, None)
        if f is None:
            continue
        x = _solve(fn, target)
        if x is None:
            bad.append('%s = %s has no solution for %g' % (k, expr, target))
            continue
        got.setdefault(f, []).append((k, x))
    if not got:
        return None
    out = {}
    for f, xs in got.items():
        lo, hi = min(x for _, x in xs), max(x for _, x in xs)
        if hi - lo > 1e-3 * max(1.0, abs(hi)):
            bad.append('%s comes out as %s from different components: not written' % (f, ', '.join('%s %.6g' % (k, x) for k, x in xs)))
            continue
        out[f] = '%.6g' % xs[0][1]
    return out, '; '.join(bad)


def copy_named_constants(q, m):
    """Shader constants the chosen BO3 type takes under the SAME name as the Cold War shader, written to their GDT fields (rule data:
    bo3_techsets[type].constants: name -> gdt_fields / component placeholders). planner.plan_material has exactly this block but runs it only for
    the emissive / backlit / cloth / mix_globaltint families. Without the layer scales a blend tiles wrong: on wz_zoo 987 materials had detailScale1,
    981 detailScale2, 891 colorTint1, 433 detailScale, 190 mixScale read and not written (2026-11-25). Same conversions as the planner's block:
    colours linear -> sRGB field, numbers by component order; a field the planner already set is kept; the constants the planner converts itself
    (tint, gloss ranges, reveal, normal height) are not touched. -> names written"""
    target, consts = q.get('bo3_techset'), q.get('constants')
    if not target or not isinstance(consts, dict):
        return []
    done = []
    for c in planner.BO3_T[target].get('constants') or []:
        name, gf = c.get('name'), c.get('gdt_fields') or []
        if not name or not gf or name in _PLANNER_OWN:
            continue
        v = (m['settings'].get(name) or {}).get('value')
        if v is None:
            continue
        comps = c.get('components') or {}
        # every colour: colorTint*, specColorTint1 (layer-2 specular of the mix types; matched case-blind since 2026-11-29 - before, 'colorTint' in
        # 'specColorTint1' was False and the copper layer of p9_rm_dwn_emblem_soviet_02 kept BO3's white default, silently)
        if 'colortint' in name.lower() or name in ('emissiveTint1', 'backlightScatterColor'):
            if len(gf) == 1 and len(v) >= 3 and gf[0] not in consts:
                consts[gf[0]] = ' '.join('%.6f' % planner.linear_to_srgb(x) for x in v[:3]) + ' 1'
                done.append(name)
            elif not (len(gf) == 1 and gf[0] in consts):
                q['flags'] = list(q.get('flags', [])) + ['REVIEW: colour constant %s read but not written (fields %s, %d values)' % (name, gf, len(v))]
            continue
        order = [comps[k]['placeholder']['field'] for k in ('value', 'x', 'y', 'z', 'w') if isinstance(comps, dict) and isinstance(comps.get(k), dict) and (comps[k].get('placeholder') or {}).get('field')]
        inv = invert_components(comps, v) if not (order and len(order) == len(v)) and os.environ.get('CWBO3_INVERT_CONSTANTS', 'on').lower() not in ('off', '0', 'none') else None
        if inv is not None:          # the BO3 formula run backwards (2026-12-02: the water constants are 1 / x, 1 - x, x^4, sRGB ...)
            fields, bad = inv
            wrote = False
            for f, x in fields.items():
                if f not in consts:
                    consts[f] = x
                    wrote = True
            if bad:
                q['flags'] = list(q.get('flags', [])) + ['REVIEW: constant %s: %s' % (name, bad)]
            if wrote:
                done.append(name)
            continue
        if order and len(order) == len(v):
            wrote = False
            for f, x in zip(order, v):
                if f not in consts:
                    consts[f] = '%g' % x
                    wrote = True
            if wrote:
                done.append(name)
        elif not all(f in consts for f in gf):
            q['flags'] = list(q.get('flags', [])) + ['REVIEW: constant %s read but not written (%d values, fields %s)' % (name, len(v), order or gf)]
    return done


# Cold War's built-in pictures in a roughness slot, as roughness-map values (techset_map\\cw\\semantics.md: $white_gloss = 0, so the result is the
# smooth end of the range; $black_gloss = 1; $gloss = .62). BO3's built-ins of the same names are gloss pictures, the other way round.
BUILTIN_ROUGHNESS = {'$white_gloss': 0.0, '$black_gloss': 1.0, '$gloss': 0.62}
GLOSS_LAYERS = (('glossMap', 'perceptualRoughnessRange', ''), ('unk_semantic_0x5031EE8E', 'perceptualRoughnessRange2', '2'), ('unk_semantic_0x5031EE8F', 'perceptualRoughnessRange3', '3'))


def bo3_gloss(roughness):
    """BO3 gloss (0..17) of a Cold War perceptual roughness: the equation of the roughness_to_bo3_gloss recipe"""
    return min(max(math.log2(max(2.0 / max(float(roughness), 1e-3) ** 4 - 2.0, 1e-9)), 0.0), 17.0)


def gloss_layers(q, m, tt):
    """Gloss of each layer, where the planner's reviewed handling stops (2026-11-25, from the user's Radiant screenshot of a pallet with one glossy layer):
    - the planner bakes the second and third layer's roughness map with the FIRST layer's range (Greyhound's text never had perceptualRoughnessRange2);
      with the range from the database / zone record it is baked with its own: 552 wz_zoo materials have an authored second gloss map whose range
      differs, 489 by more than 0.1;
    - a built-in picture in a roughness slot is one roughness value: the gloss range of that layer is set to that one value (before: the BO3 built-in
      of the same name with range 0..17, i.e. mirror-like whatever the Cold War range said);
    - a range with lo == hi is one roughness value too (finish_material keeps it as m['roughness_constant'])."""
    if not isinstance(q.get('constants'), dict) or not q.get('slots'):
        return
    fields = {f for c in tt.get('constants') or [] for f in c.get('gdt_fields') or []}
    usable = lambda v: bool(v) and len(v) == 2 and 0 <= v[0] < v[1] <= 1
    r1 = (m['settings'].get('perceptualRoughnessRange') or {}).get('value')
    done = []
    for sem, key, n in GLOSS_LAYERS:
        sl = next((x for x in q['slots'].values() if x.get('cw_semantic') == sem), None)
        if sl is None or ('glossRangeMax' + n) not in fields:
            continue
        rr = (m['settings'].get(key) or {}).get('value')
        img = str(sl.get('cw_image', ''))
        const = m.get('roughness_constant') if not n else (float(rr[0]) if rr and len(rr) == 2 and 0 < rr[0] == rr[1] <= 1 else None)
        if const is None and img in BUILTIN_ROUGHNESS:
            lo, hi = rr if usable(rr) else r1 if usable(r1) else (0.0625, 0.9)
            const = lo + BUILTIN_ROUGHNESS[img] * (hi - lo)
        if const is not None:
            q['constants']['glossRangeMin' + n] = q['constants']['glossRangeMax' + n] = '%.2f' % bo3_gloss(const)
            done.append('layer %s roughness %.3g' % (n or '1', const))
        elif n and usable(rr) and sl.get('recipe') == 'roughness_to_bo3_gloss' and not img.startswith('$'):
            sl['params'] = dict(lo=round(float(rr[0]), 6), hi=round(float(rr[1]), 6), origin='captured (layer %s)' % n)
            q['constants'].setdefault('glossRangeMin' + n, '0')
            q['constants'].setdefault('glossRangeMax' + n, '17')
            done.append('layer %s gloss map baked with its own range' % n)
    if done:
        q['notes'] = list(q.get('notes', [])) + ['gloss: ' + '; '.join(done)]


def refine(q, m, unknown_tint=None, copy_constants=None):
    """What is applied to every plan after planner.plan_material, for a Greyhound export and for the offline exporter alike (2026-11-25):
      - tint of a techset whose tint mode was not captured: the planner drops it; here it is written as the multiply the planner writes for a
        'multiply' techset and flagged (99 of 107 reviewed techsets with a known mode multiply, 2,084 of 2,100 reference materials);
      - the constants BO3 takes under the same name (copy_named_constants).
    POLICY / CW_TINT_UNKNOWN=off / CW_COPY_CONSTANTS=off switch them off."""
    if q.get('status') not in ('exact', 'approx'):
        return q
    unknown_tint = POLICY['unknown_tint'] if unknown_tint is None else unknown_tint
    copy_constants = POLICY['copy_constants'] not in ('off', 'none', '0') if copy_constants is None else copy_constants
    if unknown_tint == 'multiply' and isinstance(q.get('constants'), dict) and 'colorTint' not in q['constants'] and any(str(f).startswith('tint mode unknown') for f in q.get('flags', [])):
        ct = (m['settings'].get('colorTint') or {}).get('value')
        if ct and len(ct) >= 3 and not all(abs(x - 1.0) < 1e-3 for x in ct[:3]):
            q['constants']['colorTint'] = ' '.join('%.6f' % planner.linear_to_srgb(x) for x in ct[:3]) + ' 1'
            q['constants']['_colorTint_cw_linear'] = [round(float(x), 6) for x in ct[:3]]
            q['flags'] = list(q.get('flags', [])) + ["REVIEW: tint applied as a multiply; this techset's tint mode was not captured (99% of the captured ones multiply)"]
            q['tint_assumed_multiply'] = True
    # useColorSpec = 1: the shader takes the specular colour from the map and does not use specColorTint, which is then 0 0 0 in the game's data
    # (21,736 of 21,736 database materials with useColorSpec = 1). BO3 multiplies the map by the field, so the black would switch the specular off;
    # the hand-made fullspec materials in a BO3 install leave the field unset (36 of 38 looked at).
    ucs = (m['settings'].get('useColorSpec') or {}).get('value')
    sct = q['constants'].get('specColorTint') if isinstance(q.get('constants'), dict) else None
    if ucs and ucs[0] and sct and not any(float(x) for x in str(sct).split()[:3]):
        del q['constants']['specColorTint']
        q['notes'] = list(q.get('notes', [])) + ['specColorTint 0 0 0 not written: with useColorSpec = 1 the map carries the specular colour']
    # A BO3 type that scales or offsets its UVs takes the scale from fields whose BO3 default is not the identity (deffiles\\material.awi: detailScaleX/Y
    # default 8, waterRoughness 0.1). When the Cold War material has no constant of that name the identity is written: 30 wz_zoo materials on the
    # scrolling emissive types tiled their picture 8 x 8 (the screen of p9_rm_stm_vending_coffee).
    tt = planner.BO3_T.get(q.get('bo3_techset')) or {}
    for c in tt.get('constants') or []:
        if c.get('name') in IDENTITY and c['name'] not in m['settings'] and isinstance(q.get('constants'), dict):
            for f in c.get('gdt_fields') or []:
                q['constants'].setdefault(f, IDENTITY[c['name']])
    # mixLevelsControls (a, b, c, d): the levels the Cold War mix shaders apply to the mix mask before blending the two layers,
    #   m' = c + saturate(saturate(m - a) / max(b - a, 1e-4)) * (d - c)      (disassembly techset_map\\cw\\disasm\\1c8de75b1be45504.txt; skipped by the shader at 0 1 0 1)
    # BO3's mix types have no such setting, so the levels are baked into the mask picture (365 of the 530 wz_zoo materials that carry it are not 0 1 0 1;
    # p9_rus_file_cabinet_wood_01 shows its second wood layer at 0..14 %, without the levels it went to 100 %).
    gloss_layers(q, m, tt)
    lv = (m['settings'].get('mixLevelsControls') or {}).get('value')
    if lv and len(lv) == 4 and [round(float(x), 4) for x in lv] != [0.0, 1.0, 0.0, 1.0]:
        for sl in (q.get('slots') or {}).values():
            if sl.get('cw_semantic') == 'mixMap' and sl.get('recipe') in ('single_channel_r', 'mix_pack'):
                if str(sl.get('cw_image', '')).startswith('$'):
                    q['flags'] = list(q.get('flags', [])) + ['REVIEW: mix levels %s on a built-in mix mask (%s) are not applied' % ([round(float(x), 3) for x in lv], sl['cw_image'])]
                else:
                    sl['params'] = dict(sl.get('params') or {}, levels=[round(float(x), 6) for x in lv])
                    q['notes'] = list(q.get('notes', [])) + ['mix levels %s baked into the mix mask' % ' '.join('%.3g' % float(x) for x in lv)]
    if copy_constants:
        done = copy_named_constants(q, m)
        if done:
            q['constants_copied_by_name'] = done
            q['notes'] = list(q.get('notes', [])) + ['constants copied by name: ' + ', '.join(done)]
    return q


# ---- spline variants (2026-11-27) ------------------------------------------------------------------------------------------------------------------
# A Cold War model bent along a spline (cable, pipe, rail) draws with splm/<base>, the spline variant of a regular material (mc/<base>, wc/<base> ...)
# on a techset that only adds the spline deform in the vertex stage. Measured in the material database: 2,820 of the 3,129 splm/ rows have a regular
# twin by name, 2,820 of 2,820 with the same surface class and 2,776 with the same constants (the rest differ by a decal's unused constants or a mix
# level); 313 of the 316 splm techsets pair with one regular techset only. On mp_sm_vault (81 splm materials, 75 with a twin) the zone records of splm
# and twin bind the same pictures (splm_review, 2026-11-27). BO3 has no spline deform: Treyarch's own cables are curve patches with ordinary world
# materials (zm_giant: t7_plastic_wire_black, t7_metal_worn_iron_dark), so a splm material is planned as its twin's techset, with its own pictures and
# constants. CWBO3_SPLM_TWIN=off switches it off.
SPLM_FOLDERS = ('mc/', 'wc/', '', 'm/', 'mll/', 'me/', 'mlv/', 'mm/', 'mtl/', 'gfx/')
_SPLM_TECHSETS = None


def spline_twin_techset(m):
    """-> (techset, how) of the regular twin of a splm/ material whose own techset no shader was reviewed for, or (None, None).
    The twin by name in the material database first; else the one regular techset the database pairs this splm techset with (when it is one)."""
    name = str(m.get('name') or '')
    if not name.lower().startswith('splm/') or m.get('spline_twin') or planner._CWT.get(m.get('techset')) or os.environ.get('CWBO3_SPLM_TWIN', 'on').lower() in ('off', '0', 'none'):
        return None, None
    db, base = material_db(), name[5:]
    for f in SPLM_FOLDERS:
        row = db.get(f + base)
        if row and row[0] != m.get('techset') and (row[0] in planner._CWT or row[0] in planner.UNCOVERED):
            return row[0], 'twin %s%s' % (f, base)
    global _SPLM_TECHSETS
    if _SPLM_TECHSETS is None:
        _SPLM_TECHSETS = {}
        for n in db:
            if n.startswith('splm/'):
                tw = next((db[f + n[5:]] for f in SPLM_FOLDERS if f + n[5:] in db), None)
                if tw:
                    _SPLM_TECHSETS.setdefault(db[n][0], set()).add(tw[0])
    pair = _SPLM_TECHSETS.get(m.get('techset')) or set()
    if len(pair) == 1 and (next(iter(pair)) in planner._CWT or next(iter(pair)) in planner.UNCOVERED):
        return next(iter(pair)), 'techset pairing'
    return None, None


def emissive_layer1(m):
    """LAYERED SCREENS (2026-11-28). Cold War's screen / flipbook techsets bind their emissive picture as emissiveMap1 (layer 1: emissiveTint1, rowCount,
    columnCount, imageTime, scrollUVs, uvMotionToggle1, flickerSeed ...) and an optional second layer emissiveMap2 (emissiveTint2, rowCount2 ...), with NO
    emissiveMap. The planner has no rule for emissiveMap1: it was dropped and the BO3 emissive type got no emissive picture (zm_game_show 2026-11-28: 15
    model materials - KGB security monitors, server monitors, TV feed / flipbook screens - 'semantic emissiveMap1 has no rule (dropped)', and with it
    'LOST: flickerLookupMap (tv_lookup) has no slot in family emissive_lit' on 14 of them). Layer 1's constants are the ones BO3's lit_emissive_scroll
    takes under the same names (emissive picture, flicker lookup, flipbook rows / columns / time, scroll), so layer 1 is the BO3 emissive picture.
    Layer 2 has no BO3 slot (its own UVs, flipbook and tint): it is LOST and flagged. -> (material, flags)"""
    im = m.get('images') or {}
    e1 = im.get('emissiveMap1')
    if not e1 or str(e1).startswith('$') or ('emissiveMap' in im and not str(im['emissiveMap']).startswith('$')):
        return m, []
    im = dict(im)
    im['emissiveMap'] = im.pop('emissiveMap1')
    fl = ['emissive layer 1 (emissiveMap1 %s) used as the emissive picture (Cold War layered screen; BO3 has one emissive layer)' % e1]
    e2 = im.get('emissiveMap2')
    if e2 and not str(e2).startswith('$'):
        im.pop('emissiveMap2')
        fl.append('LOST: emissiveMap2 (%s), the second emissive layer of a Cold War layered screen: no BO3 type has a second emissive layer' % e2)
    return dict(m, images=im), fl


# ---- flowing water (2026-12-02, mp_sm_market wc/t9_vnm_water_cave_still_brown_01, user: "white, supposed to be moving like sim flowing water").
# Cold War's water shader is the same family as Black Ops 3's lit_water_sim_flow_normal*: its picture inputs carry the BO3 sampler names (flowMap,
# rColorRamp, decalMap, normalMap) and its constants the BO3 constant names (flowParams, invZFeatherDepth, lobeWeightingThicknessRefraction, ssrParams,
# opacityScale, shadowParams, normalsFlowScaleMin, specularLobeRoughnessControl, decalTint ...). The rules had no slot for flowMap / rColorRamp, so the
# planner dropped them and wrote a white lit_nocull. Here: a material that authors a flow map AND a colour ramp is given the stock BO3 water type whose
# samplers hold every input it binds (fewest extras, then Treyarch usage); the pictures go to the samplers of the same name; the constants are written
# back through BO3's own formulas (copy_named_constants, inverted). Treyarch's own pictures for these slots (p7_mp_citadel / p7_mp_banzai): flow map
# not sRGB (multipleMask or diffuseMap), colour ramp uncompressed.
WATER_SEMANTICS = ('flowMap', 'rColorRamp')
# Constants the BO3 water type takes under ANOTHER name with the same use (CW name -> [(CW component, BO3 GDT field, how)]):
#   normalTileScale.x -> normalTile (cg02_x): both are the normal map's UV repeat (BO3: normalMapScale / normalTile = cg02_x; cg fields default to 0 in
#     deffiles\\material.awi, so leaving it out would not tile the normals at all)
#   normalAdjustAndPerceptualRoughness.x / .y -> normalAdjustAndGloss.x / .y = 4 * cg02_y / -2 * cg02_y: Cold War's values keep the same 4 : -2 ratio
#     (0.4, -0.2 on mp_sm_market), so it is the same normal adjust; its .z is a ROUGHNESS where BO3 has a gloss (cg02_w): 1 - roughness, flagged
WATER_ALIASES = {'normalTileScale': [('x', 'cg02_x', 'copy')],
                 'normalAdjustAndPerceptualRoughness': [('x', 'cg02_y', 'div4'), ('z', 'cg02_w', 'one_minus')]}


def _sem_name(sem):
    return _HASH_NAME.get(sem, sem) if str(sem).startswith('unk_semantic_0x') else sem


def water_flow(q, m):
    named = {_sem_name(s): (s, img) for s, img in (m.get('images') or {}).items()}
    # a PAINTED flow map and a colour ramp (painted or one of the game's built-ins: mp_miami xmaterial_44510947e3f4152 binds a built-in ramp, the
    # BO3 sampler's own default is $white too) make the material flowing water
    if not all(k in named for k in WATER_SEMANTICS) or str(named['flowMap'][1]).startswith('$') or os.environ.get('CWBO3_WATER', 'on').lower() in ('off', '0', 'none'):
        return q
    want = set(named)
    best = []
    for name, t in planner.BO3_T.items():
        if t.get('origin') != 'stock' or t.get('is_include') or t.get('is_csdef') or 'water' not in planner.features_of(name):
            continue
        have = {x['name'] for x in t['textures']}
        if not want <= have:
            continue
        best.append((len(have - want), -planner.stock_count(name), name))
    if not best:
        q['flags'] = list(q.get('flags', [])) + ['REVIEW: flowing water (flowMap + rColorRamp) but no stock BO3 water type has samplers for %s: kept as %s' % (sorted(want), q.get('bo3_techset'))]
        return q
    target = sorted(best)[0][2]
    tex = planner.textures_of(target)
    slots = {}
    for nm, (sem, img) in named.items():
        tdef = tex.get(nm)
        if tdef is None:
            continue
        old = next((s for s in (q.get('slots') or {}).values() if s.get('cw_semantic') == sem), None)
        if nm == 'normalMap' and old:          # the water shader has no baseNormalHeight: the normals are used as they are (a 0 would flatten them)
            slots[tdef['gdt_field']] = dict(old, gdt_field=tdef['gdt_field'], params={k: v for k, v in (old.get('params') or {}).items() if k != 'baseNormalHeight'})
            continue
        # the picture kind the BO3 slot asks for (2026-12-02, mp_miami fountain: foamBase is a revealMap slot; written as diffuseMap, the material
        # was refused - Radiant showed it as an error). The flow map keeps multipleMask (one of the kinds its slot takes, as Treyarch's).
        tsem = tdef.get('semantic')
        isem = 'multipleMask' if nm == 'flowMap' else (tsem if isinstance(tsem, str) and tsem else (tsem[0] if isinstance(tsem, list) and tsem else 'diffuseMap'))
        slots[tdef['gdt_field']] = dict(cw_semantic=sem, cw_image=img, recipe='color', image_semantic=isem, confidence='proven', gdt_field=tdef['gdt_field'],
                                        bo3_image_semantic=isem, params=dict(uncompressed=True) if nm == 'rColorRamp' else {})
    if 'controlMap' in tex:
        f = tex['controlMap']['gdt_field']
        slots[f] = dict(cw_semantic='(none: all water, no shore blend)', cw_image=OCEAN_CONTROL_MAP, recipe='color', image_semantic='diffuseMap',
                        bo3_image_semantic='diffuseMap', gdt_field=f, params={}, confidence='proven')
    moved = {s['cw_semantic'] for s in slots.values()}
    q = dict(q, bo3_techset=target, bo3_category=planner.BO3_T[target].get('category') or 'Geometry', bo3_stock_uses=planner.stock_count(target),
             family='water_flow', rule_family='water_flow', status='approx', slots=slots,
             constants={k: v for k, v in (q.get('constants') or {}).items() if not k.startswith('glossRange')},
             dropped_semantics=[s for s in (q.get('dropped_semantics') or []) if s not in moved],
             flags=[f for f in q.get('flags', []) if not any(s in str(f) for s in moved) and 'roughness range not captured' not in str(f)],
             extra_bo3_textures=sorted(set(tex) - set(named)), alternatives=[b[2] for b in sorted(best)[:4]])
    q['notes'] = list(q.get('notes', [])) + ['flowing water: the Cold War water shader binds %s, the samplers of BO3 %s by name (Treyarch uses it %d times); '
                                             'constants through BO3\'s own formulas' % (', '.join(sorted(want)), target, planner.stock_count(target))]
    consts = q['constants']
    for cname, rows in WATER_ALIASES.items():
        v = (m['settings'].get(cname) or {}).get('value')
        if not v:
            continue
        for comp, field, how in rows:
            x = float(v['xyzw'.index(comp)])
            if field in consts:
                continue
            if how == 'copy':
                consts[field] = '%g' % x
            elif how == 'div4':
                y = float(v[1]) if len(v) > 1 else None
                if y is not None and abs(-2 * x / 4 - y) > 1e-3 * max(1.0, abs(y)):
                    q['flags'].append('REVIEW: %s x / y = %g / %g do not keep BO3\'s 4 : -2 ratio: cg02_y not written' % (cname, x, y))
                    continue
                consts[field] = '%g' % (x / 4.0)
            elif how == 'one_minus':
                consts[field] = '%g' % (1.0 - x)
                q['flags'].append('REVIEW: water gloss cg02_w = 1 - Cold War perceptual roughness %g (the conversion is assumed, not measured)' % x)
    return q


# ---- the sea (2026-12-02, mp_miami mc/t9_usa_water_ocean_mp_miami + _vista: a dark surface, "lit_nocull", every input dropped).
# Cold War's ocean shader is Treyarch's Black Ops 3 water_shore shader carried forward: its samplers carry the water_shore sampler names
# (normalMap, normalMapHi "used twice", noiseMap) and its constants the water_shore constant names (normalScaleLoHi, normalUVLo / Hi0 / Hi1,
# normalUVScrollSpeed). Proof: Treyarch's own BO3 material t8_water_lake (water_shore_nonflat) binds THE SAME three pictures as mp_miami's vista ocean
# (i_t8_water_ocean_mp_offshore_far_n / _offshore_n / _offshore_d). The other slot names are proven by their hash (semantic_hash): foamMaskMap
# 0x4BF91F4D, foamCtrlMap 0xF7F07190 (mp_miami: the map-wide coastline picture), shoreWaveControlMap 0xDA23075D (a tiling wave pattern).
# Cold War added shore waves, sea scattering and its own vertex waves; Black Ops 3's water_shore has none of the shore-wave input: said, left out.
OCEAN_NEEDS = ('normalMap', 'normalMapHi', 'noiseMap')
# foamCtrlMap is NOT BO3's controlMap (2026-12-03, mp_miami black/white sea): BO3's water_shore reads controlMap.r = shallow/deep and .g = Shore Map
# blend (1 = all shore colour, no reflection / specular) at the RAW mesh UV, which sea.py makes world units, so any picture there tiles once per unit.
# Cold War's foamCtrlMap is a flow picture: it is LOST, and the controlMap is $black (all water, deep = shallow colour below).
OCEAN_SLOTS = {'normalMap': 'normalMap', 'normalMapHi': 'normalMapHi', 'noiseMap': 'noiseMap', 'foamMaskMap': 'maskMap'}
OCEAN_CONTROL_MAP = '$black'
# water_shore_base divides by these (controlVar0.xy = 2 / cg14_x^2 - 2, controlVar1.x = cg14_z / cg14_x^2, horizonControl.x = -1 / (1.618 cg15_w));
# APE's default is 0 -> NaN (black) or an infinite horizon fade (white). Cold War's block holds none of them (all 0 in ocean_live.json), so
# Treyarch's open-ocean values stand in: mp_knockout mtl_p7_kfu_water_vista (source_data/_midgetblaster/p7_mp_knockout.gdt). Colours: REVIEW.
OCEAN_BASE_CONSTANTS = {'cg14_x': '0.05', 'cg14_y': '0.005', 'cg14_z': '0.1', 'cg14_w': '1.3', 'cg15_x': '1', 'cg15_y': '0', 'cg15_z': '0.3',
                        'cg15_w': '50000', 'cg17_x': '0.05', 'colorTint1': '0 0.396017 0.580392 1', 'colorTint2': '0 0.396017 0.580392 1',
                        'colorTint3': '0.00750744 0.251286 0.478431 1', 'colorTint4': '0.00750744 0.251286 0.478431 1',
                        'backlightScatterColor': '0.529412 0.806195 1 1'}
OCEAN_IMAGE_SEMANTIC = {'noiseMap': 'multipleMask', 'maskMap': 'revealMap', 'controlMap': 'diffuseMap'}          # as Treyarch's water_shore materials keep them
OCEAN_TYPE = 'water_shore_nonflat'          # the type of Treyarch's t8_water_lake, the material with the same pictures


_OCEAN_MEASURED = None


def _ocean_measured(name):
    """the sea's normal UV / scroll constants measured in the game (rules/cw_ocean_measured.json) for this material (by name or by its hashed
    xmaterial_<hash> name) -> (values, how) ; the file's default sea when this material was not measured"""
    global _OCEAN_MEASURED
    if _OCEAN_MEASURED is None:
        try:
            _OCEAN_MEASURED = json.loads((Path(__file__).resolve().parents[1] / 'rules' / 'cw_ocean_measured.json').read_text(encoding='utf8'))
        except (OSError, ValueError):
            _OCEAN_MEASURED = {}
    mats = _OCEAN_MEASURED.get('materials') or {}
    low = str(name or '').split('/', 1)[-1].lower() if not str(name or '').lower().startswith('mc/') else str(name).lower()
    for k, v in mats.items():
        h = 0xcbf29ce484222325
        for b in k.lower().encode():
            h = ((h ^ b) * 0x100000001b3) & 0xffffffffffffffff
        if str(name or '').lower() in (k.lower(), k.lower().split('/', 1)[-1]) or low == 'xmaterial_%x' % (h & ((1 << 60) - 1)):
            return v, 'measured on this material (%s)' % _OCEAN_MEASURED.get('_measured', '')
    d = _OCEAN_MEASURED.get('_default')
    return (mats.get(d), 'NOT measured on this material: the values of %s (%s) stand in' % (d, _OCEAN_MEASURED.get('_measured', ''))) if d in mats else (None, '')


def ocean_shore(q, m):
    named = {_sem_name(s): (s, img) for s, img in (m.get('images') or {}).items()}
    if not all(k in named and not str(named[k][1]).startswith('$') for k in OCEAN_NEEDS) or os.environ.get('CWBO3_OCEAN', 'on').lower() in ('off', '0', 'none'):
        return q
    # the normal UV / scroll constants: Greyhound reads them as 0 (the pixel shader's copy is empty); 0 would make BO3's 1 / tile infinite. The values
    # the game keeps (measured) go into the material's settings, and refine() writes them back through BO3's own formulas like any named constant.
    meas_note = None
    uv_names = ('normalUVLo', 'normalUVHi0', 'normalUVHi1', 'normalUVScrollSpeed')
    if all(not any(float(x) for x in ((m['settings'].get(n) or {}).get('value') or [])) for n in uv_names):
        vals, how = _ocean_measured(m.get('name'))
        if vals:
            for n in uv_names:
                if n in vals:
                    m['settings'][n] = dict((m['settings'].get(n) or {}), value=[float(x) for x in vals[n]])
            meas_note = ('' if how.startswith('measured') else 'REVIEW: ') + 'sea normal tiles / angles / scroll speeds: Greyhound read 0; %s' % how
    if OCEAN_TYPE not in planner.BO3_T:
        q['flags'] = list(q.get('flags', [])) + ['REVIEW: a Cold War sea (normalMap + normalMapHi + noiseMap) but this install has no %s type: kept as %s' % (OCEAN_TYPE, q.get('bo3_techset'))]
        return q
    tex = planner.textures_of(OCEAN_TYPE)
    old_normal = next((s for s in (q.get('slots') or {}).values() if s.get('cw_semantic') == named['normalMap'][0]), None)
    slots, lost, review = {}, [], []
    for nm, (sem, img) in named.items():
        bo3 = OCEAN_SLOTS.get(nm)
        if bo3 is None or bo3 not in tex:
            if nm not in ('normalMap',):
                lost.append('%s (%s)' % (nm, img))
            continue
        field = tex[bo3]['gdt_field']
        if bo3 in ('normalMap', 'normalMapHi'):          # both normal layers as the normal map is converted; the sea has no baseNormalHeight
            base = dict(old_normal) if old_normal else dict(recipe='normal_z', image_semantic='normalMap', bo3_image_semantic='normalMap', confidence='proven')
            slots[field] = dict(base, cw_semantic=sem, cw_image=img, gdt_field=field, params={k: v for k, v in (base.get('params') or {}).items() if k != 'baseNormalHeight'})
            continue
        isem = OCEAN_IMAGE_SEMANTIC.get(bo3, 'diffuseMap')
        slots[field] = dict(cw_semantic=sem, cw_image=img, recipe='color', image_semantic=isem, bo3_image_semantic=isem, gdt_field=field, params={},
                            confidence='proven' if bo3 in ('noiseMap', 'maskMap') else 'likely')
    # the Shore Map (colorMap): Cold War has no such picture; Treyarch's t8_water_lake (the same pictures) leaves it at the type's own default. Left
    # empty, the field would get the built-in other water materials use most there ($black_color: a black shore tint)
    if 'colorMap' in tex and tex['colorMap']['gdt_field'] not in slots:
        f, d = tex['colorMap']['gdt_field'], tex['colorMap'].get('default_image') or '$white_diffuse'
        slots[f] = dict(cw_semantic='(none: the type default)', cw_image=d, recipe='color', image_semantic='diffuseMap', bo3_image_semantic='diffuseMap',
                        gdt_field=f, params={}, confidence='proven')
    moved = {s['cw_semantic'] for s in slots.values()}
    q = dict(q, bo3_techset=OCEAN_TYPE, bo3_category=planner.BO3_T[OCEAN_TYPE].get('category') or 'Geometry', bo3_stock_uses=planner.stock_count(OCEAN_TYPE),
             family='water_shore', rule_family='water_shore', status='approx', slots=slots,
             constants={k: v for k, v in (q.get('constants') or {}).items() if not k.startswith('glossRange')},
             dropped_semantics=[s for s in (q.get('dropped_semantics') or []) if s not in moved],
             flags=[f for f in q.get('flags', []) if not any(s in str(f) for s in moved | set(named)) and 'roughness range not captured' not in str(f)
                    and 'v2 authored textures' not in str(f)] + review +
                   ['LOST: %s: Black Ops 3\'s water_shore has no shore-wave input (Cold War added shore waves)' % x for x in lost if x.startswith('shoreWaveControlMap')] +
                   ['LOST: %s: no water_shore slot' % x for x in lost if not x.startswith('shoreWaveControlMap')] + ([meas_note] if meas_note and meas_note.startswith('REVIEW') else []),
             extra_bo3_textures=sorted(set(tex) - set(OCEAN_SLOTS[n] for n in named if n in OCEAN_SLOTS)))
    # constants Greyhound reads as all 0 (the empty pixel-shader copy): not written, BO3's own default stays (a 0 foam colour is black foam, a 0
    # spacing / scale switches the foam off)
    for n in [k for k, s in m['settings'].items() if k.startswith(('foam', 'specColor', 'wave', 'shore'))]:
        v = (m['settings'].get(n) or {}).get('value')
        try:
            if v is not None and not any(float(x) for x in v):
                m['settings'].pop(n, None)
        except (TypeError, ValueError):
            pass
    # the three normal layers' angles: BO3 keeps (-cos(angle), sin(angle)) in .z / .w of normalUVLo / Hi0 / Hi1 (water_shore_scroll_base); the angle is
    # read back with atan2 (the general inverter solves one value per component and does not take a pair)
    for n, field in (('normalUVLo', 'cg10_y'), ('normalUVHi0', 'cg11_y'), ('normalUVHi1', 'cg12_y')):
        v = (m['settings'].get(n) or {}).get('value') or []
        if len(v) >= 4 and (float(v[2]) or float(v[3])):
            q['constants'][field] = '%g' % round(math.degrees(math.atan2(float(v[3]), -float(v[2]))) % 360.0, 3)
    if meas_note and not meas_note.startswith('REVIEW'):
        q['notes'] = list(q.get('notes', [])) + [meas_note]
    for k, v in OCEAN_BASE_CONSTANTS.items():
        q['constants'].setdefault(k, v)
    q['flags'] = list(q.get('flags', [])) + ['REVIEW: sea colours / specular lobes / horizon = Treyarch mp_knockout open-ocean stand-in (Cold War keeps none): eye-match']
    # the Gerstner waves (decoded from the lit pass's vertex shader, rules/cw_ocean_measured.json "_waves"): written and switched ON, as Cold War
    # draws them (the user, 2026-12-02: "what's accurate to the source, that's what I want to check first"). In Cold War each wave is also scaled
    # by the vertex colour and faded near the shore; whether BO3's water_shore does the same is not known: CWBO3_OCEAN_WAVES=off writes them off.
    wv, _how = _ocean_measured(m.get('name'))
    if wv and wv.get('waves') and _how.startswith('measured'):
        for i, w in enumerate(wv['waves'][:4]):
            # BO3 moves a wave toward +angle (phase dot(UV, K) - w t), Cold War toward -direction: + 180. BO3's sideways part is steepness * amplitude
            # * direction * cos, Cold War's amplitude * direction * cos: steepness 1 (water_shore vs_main, read from the mod tools' compiled shader)
            q['constants'].update({'waterVertexGerstnerWaveAngle%d' % i: '%g' % ((w['angle'] + 180.0) % 360.0), 'waterVertexGerstnerWaveWavelength%d' % i: '%g' % w['wavelength'],
                                   'waterVertexGerstnerWaveAmplitude%d' % i: '%g' % w['amplitude'], 'waterVertexGerstnerWaveSpeed%d' % i: '%g' % w['speed'],
                                   'waterVertexGerstnerWaveSteepness%d' % i: '1' if w['amplitude'] else '0'})
        on = os.environ.get('CWBO3_OCEAN_WAVES', 'on').lower() not in ('off', '0', 'none')
        q['constants']['waterVertexGerstnerWaves'] = '1' if on else '0'
        q['flags'] = list(q.get('flags', [])) + ['REVIEW: %d Gerstner waves (heights %s units) written %s: Cold War fades them near the shore (vertex colour, '
                                                 'shore control); BO3 fades by the vertex colour too, but NOT near the camera (Cold War flattens them within ~390 units); "Use vertex (Gerstner) '
                                                 'waves" in the asset editor switches them; they need the sea step (world UVs, sea.py)' % (len(wv['waves'][:4]), ' / '.join('%g' % w['amplitude'] for w in wv['waves'][:4]),
                                                                                                   'ON, as in Cold War' if on else 'OFF (CWBO3_OCEAN_WAVES=off)')]
    q['notes'] = list(q.get('notes', [])) + ['sea: Cold War\'s ocean shader is BO3\'s water_shore family (same sampler and constant names; Treyarch\'s t8_water_lake '
                                             'binds the same pictures as %s): %s; constants through BO3\'s own formulas' % (OCEAN_TYPE, OCEAN_TYPE)]
    return q


CUTAWAY_TECHSETS = {'82b69e09b863c47'}          # mc/water_cutaway (mp_miami); a material named *water_cutaway is one too


def water_cutaway(q, m):
    """Cold War's water cutaway (the inside of a boat's hull): depth, no colour, so the sea is hidden there -> the shipped cw_water_cutaway type
    (a copy of BO3's depth_only). Before: a white two-sided lit_nocull, drawn as white sheets inside the boats."""
    nm = str(m.get('name') or '').lower()
    if str(m.get('techset') or '').lower().lstrip('0') not in CUTAWAY_TECHSETS and not nm.endswith('water_cutaway'):
        return q
    was = q.get('bo3_techset')
    q = dict(q, bo3_techset='cw_water_cutaway', bo3_category='Geometry Custom', status='exact', slots={}, bake=[], constants={}, two_sided=None,
             custom_techset='cw_water_cutaway', family='water_cutaway', rule_family='water_cutaway',
             flags=[f for f in q.get('flags', []) if 'REVIEW' not in str(f) and 'roughness' not in str(f) and 'tint mode' not in str(f)])
    q['notes'] = list(q.get('notes', [])) + ['water cutaway (the inside of a hull): depth only, no colour, the sea is hidden there: cw_water_cutaway (was planned as %s)' % was]
    return q


# ---- Cold War's FFT ocean (2026-12-19, Armada mp_black_sea; Hijacked mp_hijacked_rm uses the same material and the same shaders) ---------------
# Two materials in the whole game (material database): mc/mtl_p9_rus_water_ocean_mp_black_sea (techset c2b006b52be1c05, with the boat-wake foam) and
# the vista sea mc/mtl_p9_rus_vista_water_ocean_mp_black_sea (ad1d3cf7fe1e58: the same pixel shader without the foam), the same constants. Neither
# binds a wave picture: the waves are the engine's per-frame 4-cascade FFT (code textures); the 7 pictures are the foam. Before: emissive_add (WRONG).
# ON by default (2026-12-19, the user: "if i told you i was testing it why wasnt it turned on by default?"; off is the flat emissive_add sheet,
# known wrong): our cw_ocean_fft type (bo3_techsets; NOT SEEN IN GAME YET), the FFT baked by ocean_fft.py into four looping atlases, Cold War's own
# highlight / refraction constants carried by name. Decoded: research\armada_water_20261219\README.md. CWBO3_OCEAN_FFT=off keeps the old plan;
# either way the export log says which (loud_lines).
OCEAN_FFT_TECHSETS = {'c2b006b52be1c05', 'ad1d3cf7fe1e58'}          # the sea (with boat foam), the vista sea; any material with Cold War's FFT constants too
OCEAN_FFT_TYPE = 'cw_ocean_fft'
OCEAN_FFT_SLOTS = (('normalMap', 0), ('detailMap', 1), ('colorMap10', 2), ('colorMap11', 3))          # GDT field <- Cold War's cascade 0..3 (big .. small); (12-20) not
# colorMap03 / 05: BO3's noiseMap / maskMap slots take mask pictures only and the linker drops the whole sea (mp_hijacked_rm's first link)


def ocean_fft_mode():
    """(2026-12-20) 'stock' (default): Treyarch's own swell water with Cold War's waves (ocean_fft_stock); 'fft': our cw_ocean_fft (TEST: Hijacked
    in game 12-20 showed it pale silver with streaks, cause not proven); 'off': the plain translation"""
    v = os.environ.get('CWBO3_OCEAN_FFT', '').strip().lower()
    return 'off' if v in ('off', '0', 'no', 'none') else 'fft' if v in ('test', 'fft', '1', 'on', 'yes') else 'stock'


def ocean_fft_on():
    return ocean_fft_mode() != 'off'


def ocean_fft_waves_on():
    """(2026-12-20) the swell (Gerstner) waves of Cold War's FFT sea: written, but OFF unless CWBO3_OCEAN_WAVES=on. In game on Hijacked they drew
    thin black stair-stepped rows all over the sea, with Treyarch's water_shore_nonflat and with our cw_ocean_fft alike; the same build with only
    the waves off was clean (the user, 12-20: "LOOKS fixed"). Checked and NOT the cause: the mesh (watertight, no split corners), its UVs (= world
    position), Treyarch's depth pass (same wave code as the colour pass), screen reflections (the water's shader reads none). The scrolling ripples
    (normal maps) are not touched. Miami's cw_ocean keeps its own switch default (not seen striped)."""
    return os.environ.get('CWBO3_OCEAN_WAVES', '').strip().lower() in ('on', '1', 'yes')


# (2026-12-20, Hijacked in game: our FFT sea pale silver with streaks; the user: "any ocean or water shaders we can just use") Cold War's FFT sea as
# TREYARCH'S OWN swell water: their type water_shore_nonflat (also on their far-sea models), their open-ocean pictures (t8_water_lake =
# Treyarch's offshore ocean: shipped with every Mod Tools install, named, never built), and of Cold War what has a BO3 field of the same
# meaning: the map's wave preset as the 4 swell waves (ocean_fft.swell), the two highlight lobes (waterWavesCascadeFFT_SpecularConstants_2 ->
# Specular Roughness Lobe A / B / A weighting, cg14). Normal-layer tiles, angles, drift and strength: Cold War's own values of its water_shore-family
# sea (mp_miami, rules/cw_ocean_measured.json; Hijacked's FFT sea has no such layers). Colours: Cold War keeps none for this sea (engine
# scattering tables): the open-ocean stand-ins of OCEAN_BASE_CONSTANTS, said in a REVIEW flag. sea.py scales tiles and waves to the model's UVs.
OCEAN_STOCK_TYPE = 'water_shore_nonflat'
OCEAN_STOCK_PICTURES = {'normalMap': 'i_t8_water_ocean_mp_offshore_far_n', 'detailMap': 'i_t8_water_ocean_mp_offshore_n',
                        'colorMap03': 'i_t8_water_ocean_mp_offshore_d',          # Treyarch's t8_water_lake (texture_assets), all shipped
                        # (2026-12-20, Hijacked in game: the stock sea drawn WHITE) the control map: its GREEN is how much of the shore map is drawn
                        # (water_shore pixel shader, read in github olie304/BO3-Shader-Research decompiled/water/shore): left out, the type's $white
                        # draws the whole sea as the (white) shore map, sunlit with shadows. Treyarch's open-sea control (Shadows of Evil's choppy
                        # ocean): one colour, R 0.65 (shallow..deep), G 0 (no shore), B 0.07 (foam spacing)
                        'colorMap08': 'i_t7_water_zm_zod_ocean_choppy_control_c'}
OCEAN_STOCK_SEMANTIC = {'normalMap': 'normalMap', 'detailMap': 'normalMap', 'colorMap03': 'multipleMask', 'colorMap08': 'diffuseMap'}
OCEAN_STOCK_SHORE = '$color_black_40'          # the shore map (colorMap) as Treyarch's open oceans keep it (t7_water_cp_sgen_ocean); not drawn with G 0
OCEAN_STOCK_NORMAL_SCALE = ('0.02', '0.04')          # Cold War mp_miami normalScaleLoHi (0.08, -0.04, 0.16, -0.08) = 4 x / -2 x gNormalScale00 / 01


def ocean_fft_stock(q, m, cw):
    if OCEAN_STOCK_TYPE not in planner.BO3_T:
        q['flags'] = list(q.get('flags', [])) + ['REVIEW: Cold War FFT ocean: this install has no %s type: kept as %s' % (OCEAN_STOCK_TYPE, q.get('bo3_techset'))]
        return q
    from . import ocean_fft as fft
    BO3_STOCK_PICTURES.update(OCEAN_STOCK_PICTURES.values())
    slots = {f: dict(cw_semantic='(Treyarch open ocean t8_water_lake %s)' % f, cw_image=img, recipe='color', image_semantic=OCEAN_STOCK_SEMANTIC[f],
                     bo3_image_semantic=OCEAN_STOCK_SEMANTIC[f], gdt_field=f, params={}, confidence='proven') for f, img in OCEAN_STOCK_PICTURES.items()}
    slots['colorMap'] = dict(cw_semantic='(Treyarch open ocean t7_water_cp_sgen_ocean colorMap)', cw_image=OCEAN_STOCK_SHORE, recipe='color',
                             image_semantic='diffuseMap', bo3_image_semantic='diffuseMap', gdt_field='colorMap', params={}, confidence='proven')
    consts = dict(OCEAN_BASE_CONSTANTS)
    s2 = [float(x) for x in (cw.get('waterWavesCascadeFFT_SpecularConstants_2') or [])][:4]
    if len(s2) == 4:          # Cold War: lobe A alpha, lobe B alpha, weight A, weight B (0.09, 0.002025, 0.15, 0.85) = BO3 cg14 x / y / z
        consts.update(cg14_x='%g' % s2[0], cg14_y='%g' % s2[1], cg14_z='%g' % s2[2])
    vals, how = _ocean_measured('')          # the file's default sea: Cold War's own water_shore-family values (mp_miami)
    for name, cg, speed in (('normalUVLo', 'cg10', 0), ('normalUVHi0', 'cg11', 1), ('normalUVHi1', 'cg12', 2)):
        v = (vals or {}).get(name)
        if v and float(v[0]):
            consts['%s_x' % cg] = '%.9g' % (1.0 / float(v[0]))
            consts['%s_y' % cg] = '%g' % round(math.degrees(math.atan2(float(v[3]), -float(v[2]))) % 360.0, 3)
        sp = (vals or {}).get('normalUVScrollSpeed')
        if sp and len(sp) > speed:
            consts['gUVScroll%02d_Speed' % speed] = '%g' % float(sp[speed])
    consts['gNormalScale00'], consts['gNormalScale01'] = OCEAN_STOCK_NORMAL_SCALE
    # (2026-12-20) water casts no sun shadow (written against the stripes on Hijacked's sea; it did NOT cure them, the waves were the cause:
    # ocean_fft_waves_on). Kept: a sea throwing a sun shadow is wrong anyway, and this is the build the user saw clean.
    consts['noCastShadow'] = '1'
    for i, (ang, lam, amp, spd, stp) in enumerate(fft.swell(fft.preset())):
        consts.update({'waterVertexGerstnerWaveAngle%d' % i: '%g' % round(ang, 3), 'waterVertexGerstnerWaveWavelength%d' % i: '%g' % round(lam, 2),
                       'waterVertexGerstnerWaveAmplitude%d' % i: '%g' % round(amp, 3), 'waterVertexGerstnerWaveSpeed%d' % i: '%g' % spd,
                       'waterVertexGerstnerWaveSteepness%d' % i: '%g' % stp})
    consts['waterVertexGerstnerWaves'] = '1' if ocean_fft_waves_on() else '0'
    was = q.get('bo3_techset')
    q = dict(q, bo3_techset=OCEAN_STOCK_TYPE, bo3_category=planner.BO3_T[OCEAN_STOCK_TYPE].get('category') or 'Geometry', custom_techset=None,
             bo3_stock_uses=planner.stock_count(OCEAN_STOCK_TYPE), family='water_shore', rule_family='ocean_fft_stock', status='approx', slots=slots,
             bake=[], constants=consts, two_sided=None, dropped_semantics=[], extra_bo3_textures=[],
             flags=[f for f in q.get('flags', []) if 'unk_semantic' not in str(f) and 'tint mode' not in str(f) and 'techset not in the Nuketown' not in str(f)
                    and 'roughness range not captured' not in str(f)])
    q['notes'] = list(q.get('notes', [])) + ['Cold War FFT ocean (was planned %s) -> Treyarch\'s %s with its open-ocean pictures (t8_water_lake); Cold War\'s '
                                             'own: the wave preset %s as 4 swell waves, highlight lobes %s; normal layers %s' % (
                                                 was, OCEAN_STOCK_TYPE, fft.preset().get('name', ''), ' / '.join('%g' % x for x in s2[:3]), how)]
    q['flags'] = list(q['flags']) + ['REVIEW: sea colours: Cold War keeps none for its FFT sea (engine scattering tables): open-ocean stand-ins (shallow / deep / scatter / '
                                     'horizon, colorTint1-4 + backlightScatterColor); tune them in the asset editor if the sea needs a different colour',
                                     'LOST: Cold War\'s per-frame FFT waves and boat foam: Treyarch\'s scrolling normal maps instead '
                                     '(CWBO3_OCEAN_FFT=test for our FFT sea, a TEST)']
    if consts['waterVertexGerstnerWaves'] == '0':
        q['flags'] = list(q['flags']) + ['WAVES OFF: the map\'s 4 swell waves are written but switched off (they drew black stair-stepped rows on BO3\'s '
                                         'water_shore, Hijacked 2026-12-20); CWBO3_OCEAN_WAVES=on or "Use vertex (Gerstner) waves" in the asset editor turns them on']
    return q


def ocean_fft(q, m):
    cw = {k: (v or {}).get('value') for k, v in (m.get('settings') or {}).items()}
    if str(m.get('techset') or '').lower().lstrip('0') not in OCEAN_FFT_TECHSETS and 'waterWavesCascadeFFT_NormalScale' not in cw:
        return q
    if ocean_fft_mode() == 'stock':
        return ocean_fft_stock(q, m, cw)
    if not ocean_fft_on():
        q['flags'] = list(q.get('flags', [])) + ['REVIEW: Cold War FFT ocean (its waves are the engine\'s per-frame FFT, it has no wave picture): kept as %s, which is NOT '
                                                 'its look, because the translated sea %s is switched OFF (CWBO3_OCEAN_FFT=off). It is on by default '
                                                 '(card: Advanced > Materials > FFT ocean)' % (q.get('bo3_techset'), OCEAN_FFT_TYPE)]
        return q
    if OCEAN_FFT_TYPE not in planner.BO3_T:
        q['flags'] = list(q.get('flags', [])) + ['REVIEW: Cold War FFT ocean, but this install has no water_shore_nonflat type to build %s on: kept as %s' % (OCEAN_FFT_TYPE, q.get('bo3_techset'))]
        return q
    from . import ocean_fft as fft

    def has(k):
        try:
            return any(float(x) for x in (cw.get(k) or []))
        except (TypeError, ValueError):
            return False
    src = 'Greyhound'
    if not (has('waterWavesCascadeFFT_SpecularConstants_2') and has('waterWavesCascadeFFT_Distortion')):
        row, _ = db_row(m.get('name'))          # Greyhound read them as 0 (or not at all): the material database's copy
        if row and len(row) > 2 and isinstance(row[2], dict):
            cw = dict(cw, **row[2])
            src = 'the material database'
    pr = fft.preset()
    bake_id = hashlib.sha1(json.dumps(pr, sort_keys=True).encode()).hexdigest()[:8]          # in the picture names: a new bake never reuses an old picture
    slots = {}
    for field, c in OCEAN_FFT_SLOTS:
        slots[field] = dict(cw_semantic='(baked FFT ocean, cascade %d)' % c, cw_image='cw_ocean_fft_c%d' % c, recipe='ocean_fft', params=dict(cascade=c, bake=bake_id),
                            image_semantic='normalMap', bo3_image_semantic='normalMap', gdt_field=field, confidence='approx')
    # (the control map colorMap08 keeps the type's default: neither BO3's water_shore vertex stage nor our pixel shader reads it)
    slots['colorMap'] = dict(cw_semantic='(none: the type default)', cw_image='$white_diffuse', recipe='color', image_semantic='diffuseMap', bo3_image_semantic='diffuseMap',
                             gdt_field='colorMap', params={}, confidence='proven')          # as ocean_shore: never the $black_color shore tint
    # (2026-12-20) noiseMap / maskMap: bound, not used: built-in MASK pictures ($white is '2d': refused there too, though it is the type's default). Left out, the stock table gave colorMap03 $identitynormalmap, a normal
    # map in a mask slot: the linker's "mismatched usage" again
    for field, image, sem in (('colorMap03', '$white_multimask', 'multipleMask'), ('colorMap05', '$white_reveal', 'revealMap')):
        slots[field] = dict(cw_semantic='(none: the type default)', cw_image=image, recipe='color', image_semantic=sem, bo3_image_semantic=sem, gdt_field=field, params={},
                            confidence='proven')
    consts, notes = fft.gdt_constants(cw, pr)
    refraction = os.environ.get('CWBO3_WATER_REFRACTION', '').strip().lower() in ('1', 'on', 'yes')
    if not refraction:          # (2026-12-13, the user: water refraction off by default) the see-through depth colour stays, nothing is bent
        consts['cg24_y'] = '0'
    for k, v in OCEAN_BASE_CONSTANTS.items():
        consts.setdefault(k, v)
    consts.update({'cg10_x': '1024', 'cg11_x': '1024', 'cg12_x': '1024'})          # the unused normal-map layers: a tile, never 1 / 0 in the vertex stage
    waves = fft.swell(pr)
    for i, (ang, lam, amp, spd, stp) in enumerate(waves):
        consts.update({'waterVertexGerstnerWaveAngle%d' % i: '%g' % round(ang, 3), 'waterVertexGerstnerWaveWavelength%d' % i: '%g' % round(lam, 2),
                       'waterVertexGerstnerWaveAmplitude%d' % i: '%g' % round(amp, 3), 'waterVertexGerstnerWaveSpeed%d' % i: '%g' % spd,
                       'waterVertexGerstnerWaveSteepness%d' % i: '%g' % stp})
    on = ocean_fft_waves_on()
    consts['waterVertexGerstnerWaves'] = '1' if on else '0'
    was = q.get('bo3_techset')
    q = dict(q, bo3_techset=OCEAN_FFT_TYPE, bo3_category='Geometry Custom', bo3_stock_uses=0, custom_techset=OCEAN_FFT_TYPE, family='water_shore',
             rule_family='ocean_fft', status='approx', slots=slots, bake=[], constants=consts, two_sided=None, dropped_semantics=[],
             flags=[f for f in q.get('flags', []) if 'unk_semantic' not in str(f) and 'tint mode' not in str(f) and 'techset not in the Nuketown' not in str(f)
                    and 'roughness range not captured' not in str(f)])
    look = consts
    q['notes'] = list(q.get('notes', [])) + notes + ['FFT sea constants from %s' % src]
    q['flags'] = list(q.get('flags', [])) + [
        'TEST (not seen in game): Cold War FFT ocean -> %s (was planned %s): its per-frame 4-cascade FFT baked into 4 looping atlases of %d frames '
        '(cascades %s units, loops %s s); swell = %d Gerstner waves %s units high' % (
            OCEAN_FFT_TYPE, was, int(pr['cols']) * int(pr['rows']), ' / '.join('%g' % round(float(c['domain_m']) * fft.INCH) for c in pr['cascades']),
            ' / '.join('%g' % float(c['period_s']) for c in pr['cascades']), len(waves), '%g' % round(waves[0][2], 2) if waves else '0'),
        'REVIEW: wave preset decoded from the gfx_map (wind %g m/s from %g deg, dependency %g, Hs %g m, choppiness %s); the spectrum\'s formula is ours '
        '(Phillips: Cold War makes it on the CPU) and so are the random numbers (rules/cw_ocean_fft.json)' % (
            float(pr['wind_speed']), float(pr['wind_dir_deg']), float(pr['wind_dependency']), float(pr['wave_height_m']),
            ' / '.join('%g' % float(c['choppiness']) for c in pr['cascades'])),
        'REVIEW: sea colours are stand-ins (Cold War colours its sea from engine scattering tables): deep %s %s %s, sheen %s %s %s (cg26 / cg27): eye-match' % (
            look['cg26_x'], look['cg26_y'], look['cg26_z'], look['cg27_x'], look['cg27_y'], look['cg27_z']),
        'LOST (not a picture slot): the boat-wake foam (the engine draws the wake at run time; its 7 pictures are not used), the probe / screen-space reflections '
        '(a sky sheen x Fresnel instead)',
        'refraction %s' % ('ON (CWBO3_WATER_REFRACTION=1): Cold War\'s %s px bend' % consts.get('cg24_y') if refraction else
                           'OFF (the default; Water refraction On gives Cold War\'s 64 px bend): the sea is still see-through, coloured by depth')]
    if not on:
        q['flags'] = list(q['flags']) + ['WAVES OFF: the map\'s 4 swell waves are written but switched off (they drew black stair-stepped rows on BO3\'s '
                                         'water_shore, Hijacked 2026-12-20); CWBO3_OCEAN_WAVES=on or "Use vertex (Gerstner) waves" in the asset editor turns them on']
    return q


# ---- rules other plug-ins add (2026-12-20) -----------------------------------------------------------------------------------------------------
# This engine plans the materials of maps. Another plug-in (wherever Greyhound finds plug-ins) can add rules for its own kind of asset without the
# engine knowing them: its plugin.json lists "cwbo3_plan_hooks": ["module:function", ...] (the module is imported from that plug-in's folder),
# and each function takes (plan, material) and returns the plan. They run once, after every rule here, in folder order (2026-12-21: the folders
# Greyhound searches, siblings.roots(); a plug-in id found twice counts once, the first one, as in Greyhound). A hook that cannot be loaded is said
# loudly once and left out; without such a plug-in nothing changes.
PLAN_HOOKS = []
_hooks_read = set()
_hook_ids = set()
_hooks_lock = threading.Lock()


def plan_hooks(root=None):
    """the hooks of every plug-in in the plug-in folders Greyhound searches (or in root alone), read once per folder"""
    if root is None:
        from .siblings import roots
        for r in roots():
            plan_hooks(r)
        return PLAN_HOOKS
    root = Path(root)
    with _hooks_lock:
        if str(root) in _hooks_read:
            return PLAN_HOOKS
        _hooks_read.add(str(root))
        for pj in sorted(root.glob('*/plugin.json')):
            try:
                doc = json.loads(pj.read_text(encoding='utf8'))
                specs = doc.get('cwbo3_plan_hooks') or []
            except (OSError, ValueError):
                continue
            pid = doc.get('id') or pj.parent.name
            if pid in _hook_ids:
                continue
            _hook_ids.add(pid)
            for spec in specs:
                mod, _, fn = str(spec).partition(':')
                try:
                    if str(pj.parent) not in sys.path:
                        sys.path.append(str(pj.parent))
                    hook = getattr(importlib.import_module(mod), fn)
                except Exception as e:          # noqa: BLE001 - whatever another plug-in's code does: said, never fatal here
                    print('!! plug-in %s: its material rule %s was NOT loaded (%s: %s); materials are planned without it' % (
                        pid, spec, type(e).__name__, e), flush=True)
                    continue
                if hook not in PLAN_HOOKS:
                    PLAN_HOOKS.append(hook)
        return PLAN_HOOKS


def plan(m, unknown_tint=None, copy_constants=None):
    """the plan of one material: every rule of this engine (plan_base), then the rules other plug-ins add (plan_hooks)"""
    q = plan_base(m, unknown_tint, copy_constants)
    for hook in plan_hooks():
        q = hook(q, m)
    return q


def plan_base(m, unknown_tint=None, copy_constants=None):
    """every rule of this engine, without the other plug-ins' rules (plan runs those once, on the outer material: 2026-12-21)"""
    m, layer_flags = emissive_layer1(m)
    if layer_flags:
        q = plan_base(m, unknown_tint, copy_constants)
        q['flags'] = list(q.get('flags', [])) + layer_flags
        if q.get('status') == 'exact' and any(f.startswith('LOST') for f in layer_flags):
            q['status'] = 'approx'
        return q
    tw, how = spline_twin_techset(m)
    if tw:          # a spline variant: planned as its regular twin (see spline_twin_techset); the report keeps the splm techset
        q = plan_base(dict(m, techset=tw, spline_twin=how), unknown_tint, copy_constants)
        q['notes'] = list(q.get('notes', [])) + ['spline variant: planned with the techset %s of its regular twin (%s); own pictures and constants; BO3 has no spline deform' % (tw, how)]
        q['spline_twin'] = dict(techset=tw, how=how)
        return q
    t = planner._CWT.get(m['techset'])
    extra = []
    m, hint = tint_hint(m)
    lent = False
    if not t and m['techset'] not in planner.UNCOVERED and m.get('surface_class'):
        # neither a reviewed shader nor a decoded class for this techset: the material record's own class (database / offline reader) stands in, for this call
        planner.UNCOVERED[m['techset']] = dict(cls=m['surface_class'], family=m['surface_class'])
        lent = True
    try:
        q = _plan(m, t, extra, hint)
        if q.get('status') == 'no_target':
            q = fallback(m, t, extra, hint, q)
        elif q.get('status') in ('exact', 'approx') and norm_fam(q.get('rule_family') or '').startswith(('opaque', 'mix')) and (
                surface_class(m) in ('opaque', 'emissive', 'alphatest') and planner.features_of(q['bo3_techset']) & {'emissive', 'water', 'sky', 'character', 'transparent', 'glass'}):
            # a plain surface got an emissive / transparent type because that type happens to have exactly its texture slots (emissive_add for a
            # colour-only rubble material, glass for a painting): not a translation. The fallback finds the nearest lit type. Only for a material
            # whose class is known to be a solid one; tool materials (nodraw, global_invisible: other classes) keep what the planner gave them.
            q2 = fallback(m, t, extra, hint, dict(q, family=q.get('rule_family'), need=sorted(q.get('slots') or {})))
            if q2.get('status') in ('exact', 'approx') and q2.get('fallback'):
                q = q2
    finally:
        if lent:
            planner.UNCOVERED.pop(m['techset'], None)
    q = water_flow(q, m)
    q = ocean_shore(q, m)
    q = ocean_fft(q, m)
    q = water_cutaway(q, m)
    q['techset_knowledge'] = ('reviewed shader' if t and '?' not in str(t.get('family', '')) else 'reviewed, family inferred' if t
                              else 'material record class' if lent else 'decoded class' if m['techset'] in planner.UNCOVERED else 'inputs only')
    if q.get('bo3_techset') in CW_TECHSETS:          # the Cold War copy, under its own name
        was = q['bo3_techset']
        q['bo3_techset'] = CW_TECHSETS[was]
        q['flags'] = [str(f).replace(was, CW_TECHSETS[was]) for f in q.get('flags', [])]
        q['custom_techset'] = CW_TECHSETS[was]
    q = waving_flag(refine(q, m, unknown_tint, copy_constants), m)
    q = backscatter_colour(metal_by_spec_colour(emissive_motion(q, m), m), m)
    return water_refraction(water_ssr(water_stock(named_flags(shadow_only(two_sided(glass_keeps_colour(tool_nodraw(q, m)), m), m)), m)))          # last: (2026-12-13, mp_raid pool / SSR)


def tool_nodraw(q, m):
    """(2026-12-11, a user on Nuketown: "DECAL NO-DRAW" written over the stove's label and oven window and the ceiling fan) Cold War hides
    some model surfaces with its tool material nodraw_decal (picture i_nodraw_decal: the words DECAL NO-DRAW). It was converted as an
    ordinary visible material, so its tool picture showed in game. A Cold War no-draw material now draws NOTHING: lit_decal with the
    fully transparent $blacktransparent_color (that type's own default, 62 Treyarch materials)."""
    base = str(m.get('name') or '').split('/', 1)[-1].lower()
    col = str((m.get('images') or {}).get('colorMap') or '').lower()
    if not (base.startswith('nodraw') or col.startswith('i_nodraw') or col.startswith('nodraw')):
        return q
    q = dict(q, bo3_techset='lit_decal', bo3_category='Decal', status='exact', constants={},
             slots={'colorMap': dict(cw_semantic='(tool: Cold War draws nothing)', cw_image='$blacktransparent_color', recipe='color',
                                     image_semantic='diffuseMap', bo3_image_semantic='diffuseMap', gdt_field='colorMap', params={})})
    q['notes'] = list(q.get('notes', [])) + ['Cold War tool material (no-draw): written to draw nothing (lit_decal, $blacktransparent_color)']
    q['flags'] = [f for f in q.get('flags', []) if 'nodraw' not in str(f).lower()]
    return q


def glass_keeps_colour(q):
    """(2026-12-07, mp_kgb's frosted skylight t9_glass_frosted_02 "still black in game") BO3's glass_nocolor (glass_transparent_nocolor:
    colorMap and colorTint hidden, techsetdefs_stable/geometry/glass_nocolor.techsetdef) has no colour of its own: the pane is black over
    what is behind it at the picture's alpha - right for clear windows ($white_diffuse, tint 0: Treyarch's shards and jars), wrong for a
    pane whose colour is a real picture (frosted, corrugated glass). Those get BO3's glass, the same slots plus a tint mask."""
    if q.get('bo3_techset') != 'glass_nocolor' or q.get('custom_techset') or 'glass' not in planner.BO3_T:
        return q
    cm = (q.get('slots') or {}).get('colorMap') or {}
    img = str(cm.get('cw_image') or '') if isinstance(cm, dict) else ''
    if not img or img.startswith('$'):
        return tinted_glass(q, img)
    q['bo3_techset'] = 'glass'
    q['bo3_category'] = planner.BO3_T['glass'].get('category', q.get('bo3_category'))
    q['notes'] = list(q.get('notes', [])) + ['glass with a colour picture (%s): glass, not glass_nocolor (which draws no colour: black panes)' % img]
    return q


TINTED_GLASS = 'glass_colorswatch_tile'
TINT_MIN = 0.02


def tinted_glass(q, img):
    """(2026-12-07, mp_icbm warning beacons p9_rus_light_cage_warning_01 "what about ... the material itself, its emission") A Cold War
    glass with NO picture of its own (built-in $white_diffuse) and a real colorTint is coloured glass: the red beacon dome (0.31 0.03 0,
    tintAmount 0.9), the white one (0.41 grey), lamp glass. glass_nocolor hides colorTint (see glass_keeps_colour): the domes drew as
    colourless dark glass. BO3's own coloured light glass - Treyarch's brake and indicator lenses (minivan brakelight 0.38 0.013 0.013,
    specAmount 0.7; staff car 0.23 0 0, specAmount 0.9, colorMap a built-in) - is glass_colorswatch_tile: the same slots as glass_nocolor,
    colorTint shown, specAmount = Tint Amount, plus the tile scales of the gloss / normal pictures (cg00_x/y gloss, cg00_z/w normal; 1 =
    Cold War's own UVs). Clear glass (tint 0, Treyarch's shards and jars) stays glass_nocolor."""
    if TINTED_GLASS not in planner.BO3_T or (img and not img.startswith('$')):
        return q
    try:
        tint = [float(x) for x in str((q.get('constants') or {}).get('colorTint') or '').split()[:3]]
    except ValueError:
        return q
    if len(tint) < 3 or max(tint) <= TINT_MIN:
        return q
    q['bo3_techset'] = TINTED_GLASS
    q['bo3_category'] = planner.BO3_T[TINTED_GLASS].get('category', q.get('bo3_category'))
    for k in ('cg00_x', 'cg00_y', 'cg00_z', 'cg00_w'):
        q['constants'].setdefault(k, '1')
    q['notes'] = list(q.get('notes', [])) + ['tinted glass with no picture of its own (%s, colorTint %s): %s (BO3\'s coloured light glass), not glass_nocolor (which hides the tint)' % (
        img or 'no picture', ' '.join('%.3f' % x for x in tint), TINTED_GLASS)]
    return q


def metal_by_spec_colour(q, m):
    """(2026-12-07, mp_kgb xmodel_a984448fc73c3df "looks black is that normal": t9_rus_metal_deco_01) A Cold War metal draws ALL its colour
    from the specular: colorMap $black_color, colorTint 0, specColorMap the flat built-in $white_specular x specColorTint (0.533 0.395 0.25:
    gold), useColorSpec 0. When the BO3 type has no spec colour slot (planner: "texture specColorMap has no slot on ...: dropped" - here the
    cut-out reveal type; BO3's only stock reveal + spec colour type, lit_alphatest_reveal_script_advanced, is used by no Treyarch material
    and reveals by a script value) the piece was black. Its colour is kept as the diffuse colour instead: colorMap $white_diffuse x
    colorTint = specColorTint. Approximate: a coloured matte metal, not a reflective one - said in the flags. Only a flat built-in spec
    picture: a real spec picture would need its own bake."""
    flags = q.get('flags') or []
    if not any(str(f).startswith('texture specColorMap has no slot') for f in flags):
        return q
    s, im = m.get('settings') or {}, m.get('images') or {}

    def val(k, default):
        v = (s.get(k) or {}).get('value')
        return list(v) if v else default
    spec, col = str(im.get('specColorMap') or ''), str(im.get('colorMap') or '$black_color')
    st, ct = val('specColorTint', [])[:3], val('colorTint', [1.0, 1.0, 1.0])[:3]
    if (not spec.startswith('$white') or val('useColorSpec', [0])[0] or len(st) < 3 or max(st) <= 0.02
            or not (col.startswith('$black') or max(ct) < 0.02)):
        return q
    cm = (q.get('slots') or {}).get('colorMap')
    if not isinstance(cm, dict) or not str(cm.get('cw_image', '')).startswith('$'):
        return q
    cm['cw_image'] = '$white_diffuse'
    consts = q.setdefault('constants', {})
    consts['colorTint'] = ' '.join('%.6f' % planner.linear_to_srgb(x) for x in st) + ' 1'
    consts['_colorTint_cw_linear'] = [round(float(x), 6) for x in st]
    q['flags'] = list(flags) + ['APPROX: a metal coloured only by its specular (black colour, spec colour %s) on a type with no spec colour slot: the spec colour is '
                                'carried as the colour ($white_diffuse x colorTint) - a coloured matte metal, not black' % ' '.join('%.3f' % x for x in st)]
    if q.get('status') == 'exact':
        q['status'] = 'approx'
    return q


def backscatter_colour(q, m):
    """(2026-12-07, mp_kgb p9_rus_light_sconce_02_warm "why don't these sconce lights become illuminated by the light like the lamps do?")
    Cold War's lamp-glass techsets carry backscatterTint: in the material database every material with it is a light fixture glass
    (floodlight glass, caged light glass 1 0.23 0 orange, lampshades, Moscow street light glass warm 1 0.99 0.85) and it is the colour of the
    light coming THROUGH the glass; their backlightScatterColor is 0 0 0 (122 of 160) or a vector that is no colour (0 0.009 1). The plan copied
    backlightScatterColor by name: BO3's backlit glass got 0 0 0 and let no light through - the sconce glass stayed dark around its light.
    BO3's backlightScatterColor takes backscatterTint when the material has one."""
    t = q.get('bo3_techset') or ''
    bt = ((m.get('settings') or {}).get('backscatterTint') or {}).get('value')
    if not bt or len(bt) < 3 or not any(abs(float(x)) > 1e-3 for x in bt[:3]) or t not in planner.BO3_T:
        return q
    field = next((c['gdt_fields'][0] for c in planner.BO3_T[t].get('constants') or [] if c.get('name') == 'backlightScatterColor' and c.get('gdt_fields')), None)
    if not field:
        return q
    was = q.setdefault('constants', {}).get(field)
    new = ' '.join('%.6f' % planner.linear_to_srgb(x) for x in bt[:3]) + ' 1'
    if was != new:
        q['constants'][field] = new
        q['notes'] = list(q.get('notes', [])) + ['backlight colour from Cold War\'s backscatterTint %s (lamp glass: the light-through colour), not backlightScatterColor (%s)' % (
            ' '.join('%.3f' % x for x in bt[:3]), was or 'not set')]
    return q


def emissive_motion(q, m):
    """(2026-12-07, mp_kgb xmodel_4d26c18e058e22c "check tiling on this model's screen": mtl_p9_nic_monitor_graphics_tvfeed_plane_flipbook)
    A Cold War screen whose emissive picture is a FLIPBOOK (rowCount 4 x columnCount 2, imageTime 0.2, uvMotionToggle1 1) or a scrolling /
    rotating / zooming picture (uvMotionToggle1 0) was planned as BO3's lit_emissive, which has no UV motion: the whole atlas was drawn on the
    screen (8 small frames). BO3's lit_emissive_scroll* types are the same shader family with the SAME constant names
    (share/raw/techsetdefs_stable/geometry/lit_emissive_scroll.techsetdef + include/flipbook_base.techsetdef: rowCount, columnCount, imageTime,
    "UV Toggle (Flipbook - 1, Scroll/Rotate - 0)" uvMotionToggle1, scrollUVs, rotateUVs, scaleUVs, offsetUVs, zoomUVs, zoomRate, clampU/V,
    flicker*; emissiveMap streamerUvScale 1 / columns, 1 / rows). The material goes to the scroll type of the same kind and its constants are
    copied by name."""
    t = q.get('bo3_techset') or ''
    if not t.startswith('lit_emissive') or 'scroll' in t or q.get('custom_techset'):
        return q
    s = m.get('settings') or {}

    def v(k, n=1, d=0.0):
        x = list((s.get(k) or {}).get('value') or [])
        return (x + [d] * n)[:n]
    toggle = v('uvMotionToggle1')[0]
    flip = toggle >= 0.5 and v('rowCount', d=1.0)[0] * v('columnCount', d=1.0)[0] > 1
    moving = toggle < 0.5 and (any(v('scrollUVs', 2)) or v('rotateUVs', 2)[1] or v('zoomRate')[0])
    if not (flip or moving):
        return q
    f = planner.features_of(t)
    target = ('lit_emissive_scroll_transparent' if 'transparent' in f else 'lit_emissive_scroll_alphatest' if 'alphatest' in f
              else 'lit_emissive_scroll_nocull' if 'nocull' in f else 'lit_emissive_scroll_plus')
    if target not in planner.BO3_T:
        return q
    have = {x.get('gdt_field') for x in planner.BO3_T[target]['textures'] if x.get('gdt_field')}
    slots = q.get('slots') or {}
    lost = [k for k in list(slots) if k not in have]
    for k in lost:
        slots.pop(k)
    q['bo3_techset'] = target
    q['bo3_category'] = planner.BO3_T[target].get('category', q.get('bo3_category'))
    copy_named_constants(q, m)
    if 'flickerRange' not in s:
        # BO3's flicker defaults (deffiles\material.awi: flickerMin 0, flickerMax 1 over the lookup picture) would make a steady Cold War screen
        # flicker; Cold War's material has no flicker constants: the range is pinned to 1 .. 1
        q['constants'].setdefault('flickerMin', '1')
        q['constants'].setdefault('flickerMax', '1')
    q['notes'] = list(q.get('notes', [])) + ['%s: %s, constants by name (was %s, which has no UV motion)' % (
        'flipbook %g x %g frames, %g s each' % (v('columnCount')[0], v('rowCount')[0], v('imageTime')[0]) if flip else 'moving emissive picture', target, t)]
    if lost:
        q['flags'] = list(q.get('flags', [])) + ['LOST: %s has no field on %s (emissive picture with UV motion)' % (', '.join(lost), target)]
    return q


FLAG_TYPES = ('lit_flag', 'lit_flag_plus', 'lit_flag_transparent')


def waving_flag(q, m):
    """(2026-12-07, the user: "yes" to making Cold War's waving flags wave in BO3; mp_kgb's Soviet flags) A Cold War material with flagParams
    whose speed is not 0 waves by its vertex shader. BO3 has the same flag motion (share/raw/techsetdefs_stable/include/flag_motion_base
    .techsetdef): flagParams = (flagSpeed <flagX>, flagPhase <flagY>, flagZ "backlight bleed" <flagZ>, 0), windNParms = (cos, sin) of
    <gFoamScrollAngleN> degrees - Cold War's constants carry the same names and layout. Planned as BO3's own lit_flag (111 Treyarch
    materials; two-sided, cut-out, detail map kept), lit_flag_plus where the plan has gloss / occlusion pictures, lit_flag_transparent for
    a see-through one. Picture slots lit_flag has no field for are dropped and said."""
    s = m.get('settings') or {}

    def val(k):
        v = s.get(k)
        v = v.get('value') if isinstance(v, dict) else v
        try:
            return [float(x) for x in v] if v else None
        except (TypeError, ValueError):
            return None
    fp = val('flagParams')
    t = q.get('bo3_techset')
    if not fp or abs(fp[0]) < 1e-6 or q.get('status') not in ('exact', 'approx') or not t or q.get('custom_techset') or t in FLAG_TYPES:
        return q
    feats = planner.features_of(t)
    if feats & {'decal', 'emissive', 'water', 'sky', 'effect', 'glass', 'character'}:
        return q
    slots = q.get('slots') or {}
    new = 'lit_flag_transparent' if 'transparent' in feats else 'lit_flag_plus' if ('cosinePowerMap' in slots or 'occMap' in slots or 'plus' in feats) else 'lit_flag'
    if new not in planner.BO3_T:
        return q
    # (2026-12-07, mp_kgb link crash) a slot is kept only where lit_flag takes the same KIND of picture: lit_detail_alphatest's colorMap00 is a
    # reveal slot, lit_flag's a colour one - a reveal picture left there ("mismatched usage", "doesn't expose a 'colorMap00' texture") gave
    # the material no techset and the linker crashed
    sem_of = {x['gdt_field']: x.get('semantic') for x in planner.BO3_T[new].get('textures') or []}
    def fits(f, s):
        want, have = sem_of.get(f), (s or {}).get('bo3_image_semantic') if isinstance(s, dict) else None
        return f in sem_of and (not want or not have or want == have)
    gone = sorted(f for f, s in slots.items() if not fits(f, s))
    q['slots'] = {f: v for f, v in slots.items() if fits(f, v)}
    c = dict(q.get('constants') or {})
    for f in ('gFoamScrollAngle0', 'gFoamScrollAngle1', 'gFoamScrollAngle2'):
        c.pop(f, None)
    c['flagX'], c['flagY'] = '%g' % fp[0], '%g' % (fp[1] if len(fp) > 1 else 0.0)
    if len(fp) > 2:
        c['flagZ'] = '%g' % fp[2]
    winds = []
    for i, k in enumerate(('wind1Parms', 'wind2Parms', 'wind3Parms')):
        w = val(k)
        if w and len(w) >= 2 and (abs(w[0]) > 1e-6 or abs(w[1]) > 1e-6):
            c['gFoamScrollAngle%d' % i] = '%g' % round(math.degrees(math.atan2(w[1], w[0])) % 360.0, 3)
            winds.append(c['gFoamScrollAngle%d' % i])
    q['constants'] = c
    q['notes'] = list(q.get('notes', [])) + ['waving flag: Cold War flagParams speed %g phase %g -> %s (flagX / flagY / flagZ%s), two-sided' % (
        fp[0], fp[1] if len(fp) > 1 else 0, new, ', wind angles ' + ' '.join(winds) if winds else '')]
    if gone:
        q['flags'] = list(q.get('flags', [])) + ['waving flag: %s has no slot for %s (dropped)' % (new, ', '.join(gone))]
    q['bo3_techset'] = new
    q['bo3_category'] = planner.BO3_T[new].get('category', q.get('bo3_category'))
    return q


# ---- shadow-only surfaces (2026-11-29). Cold War draws these techsets into the shadow maps only: every material on them, in the database and in the
# learned maps, is a shadow caster (mc/shadowcaster, mc/caulk_shadow_primary, xmaterial_4458a2ddac2f740, xmaterial_c4e48fd4ecf098a on 9013bed4ac68a16;
# wc/shadowcaster on 9242f411519a3a6). Before this they came out as a visible 'lit' surface with Cold War's 'shadow' debug picture: zm_gluboko's
# p9_rus_sculpture_star_large_metal_01 showed the word "shadow". BO3's stock 'shadowcaster' type is the same thing (shadow only).
# NOT 3a0f595c7e72392: the magnolia tree's two _shadowcaster materials use it, but so do 21 visible alpha cards in the learned maps (posters, rope,
# barbed wire, wood debris) - a first version of this rule took it and would have hidden them (caught by tools/corpus.py, same day).
SHADOW_ONLY_TECHSETS = {'9013bed4ac68a16', '9242f411519a3a6'}


# (2026-12-13, the user on Raid: "why is that black box still in raid?") BO3's stock 'shadowcaster' type is NOT shadow-only on a model: it is a BRUSH
# tool texture (cod2map makes it shadow-only); its techset has an ordinary gbuffer pass, so on a model it draws opaque with its colorMap
# ($black_color): Raid's 400 x 240 x 280 shadow box in mp_raid_world_x1_y2_11_00 came out a solid black box (zm_nuke_c had one too; Treyarch's GDTs
# use the type on 0 materials; BO3 has no material entry for its tool textures at all). A custom shadow-only type (cw_shadowcaster) built but
# showed as a missing material in Radiant; the user chose the proven no-draw: these surfaces now draw NOTHING, exactly as tool_nodraw
# (lit_decal + the fully transparent $blacktransparent_color). The box casts no shadow then; the room's real walls and roof still do.
def shadow_only(q, m):
    if str(m.get('techset') or '').lower() not in SHADOW_ONLY_TECHSETS:
        return q
    was = q.get('bo3_techset')
    q = dict(q, bo3_techset='lit_decal', bo3_category='Decal', status='exact', bake=[], constants={}, two_sided=None,
             slots={'colorMap': dict(cw_semantic='(shadow-only in Cold War: drawn nothing)', cw_image='$blacktransparent_color', recipe='color',
                                     image_semantic='diffuseMap', bo3_image_semantic='diffuseMap', gdt_field='colorMap', params={})})
    q['notes'] = list(q.get('notes', [])) + ['shadow-only in Cold War (techset %s): drawn NOTHING in BO3 (lit_decal, $blacktransparent_color; '
                                             'BO3\'s shadowcaster type draws on models; was planned as %s)' % (m.get('techset'), was)]
    return q


# ---- two-sided surfaces (2026-11-29). Cold War marks a techset that does NOT cull back faces with bit 0 of byte +0x12 of the techset record
# clear (rules/cw_techset_cull.json, tools/build_techset_cull.py: set on 91,428 opaque materials, clear on 3,375 - half of them foliage - and on every
# alpha-tested techset). Before this, every world / model material came out one-sided (zm_gluboko's chain-link fence: a single 48-triangle sheet seen
# from one side only). BO3 has a stock two-sided twin for most lit types (lit_nocull, lit_alphatest_nocull_advanced ...): same features plus 'nocull',
# same texture slots; it is used, with "doubleSidedLighting" "1" (1,434 shipped materials have it). A type without such a twin stays one-sided, said.
_CULL = None


def _cull_table():
    global _CULL
    if _CULL is None:
        f = Path(__file__).resolve().parents[1] / 'rules' / 'cw_techset_cull.json'
        _CULL = json.loads(f.read_text(encoding='utf8'))['techsets'] if f.is_file() else {}
        # (2026-12-09, Gas Station's siege flag "double-sided material problem") the techset byte +0x12 bit 0 is NOT the cull state: the running
        # game's pipeline record (technique table slot 0, +0x2C bit 1) is. Measured live per techset (research\user_list_20261209\
        # live_techset_cull.py: 84 materials, the 2sided corrugated sheet and both flags clear, ordinary opaque / decal / blend set); where a
        # techset was measured, that value wins (0 two-sided, 1 culled). Techsets of maps never loaded keep the old reading.
        lf = f.with_name('cw_techset_cull_live.json')
        if lf.is_file():
            try:
                _CULL = dict(_CULL, **json.loads(lf.read_text(encoding='utf8'))['techsets'])
            except (OSError, ValueError, KeyError):
                pass
    return _CULL


def nocull_twin(t):
    """the stock BO3 two-sided type of type t (same features plus 'nocull', same texture slots), t itself when it is two-sided already, or None"""
    if t not in planner.BO3_T:
        return None
    feats = planner.features_of(t)
    if 'nocull' in feats:
        return t
    tex = sorted(x['name'] for x in planner.BO3_T[t].get('textures') or [])
    names = [t + '_nocull']
    for suffix in ('_plus_cc', '_advanced_fullspec', '_plus_bloat', '_plus', '_advanced', '_bloat'):
        if t.endswith(suffix):
            names.append(t[:-len(suffix)] + '_nocull' + suffix)
    minor = {'no_vertex_alpha'}          # (2026-12-08) lit_plus carries it, its twin lit_nocull_plus not: same slots, so the twin was missed
    for c in names:
        if (c in planner.BO3_T and planner.features_of(c) - minor == (feats | {'nocull'}) - minor
                and sorted(x['name'] for x in planner.BO3_T[c].get('textures') or []) == tex):
            return c
    return None


TWO_SIDED_NAME = re.compile(r'(?:^|_)(?:2sided|2_sided|two_?sided|double_?sided)(?:_|$)', re.I)


def named_two_sided(m):
    """(2026-12-08, Gas Station corrugated sheet uk_siding_metal_corrugated_01_2sided: 3,596 one-sided triangles, invisible from behind in BO3)
    Cold War's own material name says two-sided. All 13 such materials in the material database have the techset flag (+0x12 bit 0) SET, which
    cw_techset_cull.json reads as 'culled': that flag is not the whole story (open: the real cull bit). The name is Cold War's own data."""
    return bool(TWO_SIDED_NAME.search(str(m.get('name') or '').split('/')[-1]))


def two_sided(q, m):
    """swap the planned type for its two-sided twin when the Cold War techset draws both sides; decals and blends are left as they are"""
    t = q.get('bo3_techset')
    if q.get('status') not in ('exact', 'approx') or not t or q.get('custom_techset'):
        return q
    culled = _cull_table().get(str(m.get('techset') or '').lower())
    by_name = named_two_sided(m) and culled != 0
    if (culled is None or culled == 1) and not by_name:
        return q
    if by_name:
        q['notes'] = list(q.get('notes', [])) + ['two-sided by Cold War\'s own material name (the techset flag +0x12 says culled; that flag misses all 13 '
                                                 'two-sided-named materials)']
    feats = planner.features_of(t)
    if feats & {'decal', 'transparent', 'effect', 'sky', 'water', 'glass'} or str(q.get('bo3_category', '')).lower().startswith('decal'):
        return q
    tw = nocull_twin(t)
    if tw == t:
        q['two_sided'] = 'already'
    elif tw:
        q['bo3_techset'] = tw; q['two_sided'] = 'written'
        q['notes'] = list(q.get('notes', [])) + ['two-sided in Cold War (%s): %s -> %s, doubleSidedLighting 1' % (
            'by its name' if by_name else 'techset +0x12 bit 0 clear', t, tw)]
    else:
        near = nearest_two_sided(t)
        if near:
            # (2026-12-07, the user on mp_kgb's Soviet flag: "see through on one side even though its a flag") a type with no two-sided twin
            # (lit_detail_alphatest) gives way to the nearest stock two-sided type that keeps its kind (cut-out stays cut-out) and as many of its
            # picture slots as possible - Treyarch's own banners are lit_alphatest_nocull. A slot that type lacks is dropped and said; a
            # see-through side is worse than a missing fine detail.
            c, lost = near
            keep = {x['gdt_field'] for x in planner.BO3_T[c].get('textures') or []}
            gone = sorted(f for f in (q.get('slots') or {}) if f not in keep)
            q['slots'] = {f: s for f, s in (q.get('slots') or {}).items() if f in keep}
            q['bo3_techset'] = c; q['two_sided'] = 'written'
            q['status'] = 'approx'
            q['notes'] = list(q.get('notes', [])) + ['two-sided in Cold War: %s has no two-sided twin, the nearest two-sided type %s is used, doubleSidedLighting 1' % (t, c)]
            if gone or lost:
                q['flags'] = list(q.get('flags', [])) + ['two-sided in Cold War: %s -> %s drops %s (no slot for it)' % (t, c, ', '.join(gone or lost))]
            return q
        q['two_sided'] = 'no BO3 twin'
        q['flags'] = list(q.get('flags', [])) + ['REVIEW: two-sided in Cold War (techset +0x12 bit 0 clear) but %s has no stock two-sided twin: drawn ONE-SIDED' % t]
    return q


def nearest_two_sided(t):
    """(stock two-sided type, [its missing texture slots]) nearest to type t when t has no twin: its features minus 'nocull' are a part of t's
    and still hold t's kind (alphatest stays alphatest), its texture slots are a part of t's; the one keeping the most slots wins. None if none."""
    if t not in planner.BO3_T:
        return None
    feats = planner.features_of(t)
    tex = {x['name'] for x in planner.BO3_T[t].get('textures') or []}
    must = feats & {'alphatest', 'lit', 'unlit', 'emissive', 'backlit'}
    best = None
    for c in planner.BO3_T:
        if planner.BO3_T[c].get('origin') != 'stock':          # the custom audit types (cws_audit_*) are not shipped with the game
            continue
        fc = planner.features_of(c)
        if 'nocull' not in fc or not (fc - {'nocull'}) <= feats or not must <= fc:
            continue
        tc = {x['name'] for x in planner.BO3_T[c].get('textures') or []}
        # only the fine detail normal may be given up (and its 'detail' feature): a type that would lose a second layer, a reveal mask or
        # vegetation's thickness / wind (tried 12-07 on KGB: foliage, micro-tile metals, reveal decals) stays one-sided instead
        if not tc <= tex or not (tex - tc) <= {'detailMap'} or not (feats - (fc - {'nocull'})) <= {'detail'}:
            continue
        key = (len(tc), len(fc))
        if best is None or key > best[0]:
            best = (key, c, sorted(tex - tc))
    return (best[1], best[2]) if best else None


def semantic_hash(name):
    """Greyhound's unk_semantic_0x<HASH> label of a Cold War texture semantic: h = (h * 33) ^ lower(byte), 32 bits (techset_map\\cw\\semantics.md, checked
    there on 19 named pairs; here on the 7 aliases of the rule file, 2026-11-28)"""
    h = 0
    for c in name.lower().encode():
        h = ((h * 33) ^ c) & 0xFFFFFFFF
    return h


# names a hash label can be: the rule file's aliases and semantics, BO3's texture names, and the Cold War semantics seen without a rule (2026-11-28:
# geometryMap = 0x9E4CFF66, one of the three the review had left unresolved)
_SEMANTIC_CANDIDATES = (set(planner.ALIAS) | set(planner.RULES['semantics']) | {x['name'] for t in planner.BO3_T.values() for x in t.get('textures') or []} |
                        {'geometryMap', 'emissiveMap1', 'emissiveMap2', 'breakUpMap', 'detailColorMapSoftlightBase', 'detailNormal1', 'detailNormal2', 'detailNormal3',
                         'detailNormal4', 'detailNormalMask', 'perceptualRoughnessMap2', 'vertexMotionDataTexture', 'wobbleMap', 'coneLUTMap', 'customizeMask',
                         'thinFilmThicknessMap', 'frayMap', 'edgeEmissiveMap', 'edgeColorMap', 'distortionMap', 'tintMask2', 'alphaMask'})
_HASH_NAME = {'unk_semantic_0x%X' % semantic_hash(n): n for n in sorted(_SEMANTIC_CANDIDATES) if not n.startswith('unk_semantic')}
_HASH_NAME.update({v.upper().replace('UNK_SEMANTIC_0X', 'unk_semantic_0x'): k for k, v in planner.ALIAS.items() if v.lower().startswith('unk_semantic_0x')})
# (2026-12-02) the sea's own slots, names proven by their hash against the shader's sampler names (mp_miami ocean, pass 6 7365e9ec77af0bd6)
_HASH_NAME.update({'unk_semantic_0x%X' % semantic_hash(n): n for n in ('foamMaskMap', 'foamCtrlMap', 'shoreWaveControlMap', 'normalMapHi')})


def named_flags(q):
    """a semantic the rules keep under Greyhound's hash label (unk_semantic_0x<HASH>) is said with its name too: 'frayMap (unk_semantic_0x14BA5BF0)'.
    The names: the rule file's alias table, else any known semantic name whose semantic_hash() is the label (zm_game_show 2026-11-28: thinFilmThicknessMap
    40 materials, frayMap 30, detailColorMap 15 ...). The hash label stays in the text, so a search for it still finds the flag."""
    def nm(f):
        return re.sub(r'unk_semantic_0x[0-9A-F]+(?! \()', lambda mo: '%s (%s)' % (_HASH_NAME[mo.group(0)], mo.group(0)) if mo.group(0) in _HASH_NAME else mo.group(0), str(f))
    if q.get('flags'):
        q['flags'] = [nm(f) for f in q['flags']]
    return q


def surface_class(m):
    """the material record's surface class when it is known (zone record / database / decoded class of the techset), else None"""
    return m.get('surface_class') or (planner.UNCOVERED.get(m['techset']) or {}).get('cls')


@contextlib.contextmanager
def forbidding(fam, feats):
    """for one planner call: the family's rule also refuses types with these features (the planner scores a type with exactly the material's
    texture slots first, so a glass or emissive type can win for a plain surface)"""
    r = planner.RULES['families'].get(fam)
    if not r or not feats:
        yield
        return
    old = r.get('forbid_features')
    r['forbid_features'] = sorted(set(old or []) | set(feats))
    try:
        yield
    finally:
        if old is None:
            r.pop('forbid_features', None)          # the rule had none: leave it without (None here crashed the next material of the family)
        else:
            r['forbid_features'] = old


def family_from_inputs(m):
    """the family the bound inputs alone point to (the last rules of family_for), whatever the surface class says"""
    im = m['images']
    return ('foliage_thickness' if 'specColorMapThick' in im else 'mix_detail_blend' if 'mixMap' in im else 'opaque_detailnormal' if 'detailMap' in im
            else 'opaque_speccolor' if 'specColorMap' in im else 'opaque_lit')


SPECIAL_FEATURES = {'emissive', 'transparent', 'backlit', 'water', 'glass', 'sky', 'character', 'camo', 'scroll', 'flag_fxanim', 'bloat', 'decal'}


def fallback(m, t, extra, hint, first):
    """No stock BO3 type takes every input of this material under its family (planner status 'no_target'; 17 of the 4,672 wz_zoo materials: a mix
    whose surface class is alpha-test, an opaque material with a reveal map ...). Tried in this order, the first that gives a type wins and is
    marked approx with a REVIEW flag saying what was given up ("its family" = the planner's family for the material, "the inputs' family" =
    family_from_inputs):
      1. its family, without the inputs bound to one of the game's built-in pictures ($white_reveal, $normal ...: no authored data in them);
      2. the inputs' family, with every input;
      3. the inputs' family, without the built-in pictures;
      4. its family, then the inputs' family, without the built-in pictures and the mask inputs (reveal map, tint masks);
      5. its family, then the inputs' family, with only colour, normal, gloss, specular and occlusion.
    The normal map stays in even when it is a built-in picture (every lit type has the slot; without it the closest type by slots is an unlit one).
    Not accepted: a type with a special feature (emissive, transparent, backlit, decal ...) that the family's own preferred types do not have.
    When nothing works the material stays 'no_target' and is listed, as before."""
    own = first.get('family') or m.get('family')
    alt = family_from_inputs(m)
    keep = {k: v for k, v in m['images'].items() if k == 'normalMap'}
    authored = dict(keep, **{k: v for k, v in m['images'].items() if not str(v).startswith('$')})
    unmasked = {k: v for k, v in authored.items() if k not in ('revealMap', 'tintMask', 'tintMask1', 'tintMask2', 'alphaMaskMap')}
    core = {k: v for k, v in authored.items() if k in ('colorMap', 'normalMap', 'glossMap', 'specColorMap', 'aoMap')}
    plain = alt if alt != 'mix_detail_blend' else 'opaque_lit'
    shape = {k: v for k, v in authored.items() if k in ('colorMap', 'normalMap', 'revealMap', 'alphaMap')}
    tries = [(None, authored, 'inputs bound to built-in pictures left out')]
    if 'reveal' in str(own):          # a revealed layer: the reveal (its cut-out) matters more than occlusion and gloss
        tries.append((None, shape, 'only colour, normal and the reveal map kept'))
    tries += [
             (alt, m['images'], 'planned as %s from its inputs' % alt),
             (alt, authored, 'planned as %s from its inputs, inputs bound to built-in pictures left out' % alt),
             (None, unmasked, 'mask inputs left out'),
             (alt, unmasked, 'planned as %s from its inputs, mask inputs left out' % alt),
             (None, core, 'only colour, normal, gloss, specular and occlusion kept'),
             (plain, core, 'planned as %s with only colour, normal, gloss, specular and occlusion' % plain)]
    allowed = set()
    for fam in (norm_fam(own), alt):
        for name in (planner.RULES['families'].get(fam) or {}).get('prefer') or []:
            allowed |= planner.features_of(name) if name in planner.BO3_T else set()
    if surface_class(m) in ('blend', None):
        allowed |= {'transparent', 'glass'}
    # (2026-12-01, Nuketown p9_nt6_foliage_rattan_dead) an alpha-tested material must stay alpha-tested: its inputs (a mix map) pointed to an opaque
    # mix type, and the leaves' cut-out parts were drawn solid (white). Types without alpha test are refused for it; the own family with fewer
    # inputs comes later in the list and keeps the cut-out.
    must_cut = 'alphatest' in str(norm_fam(own)) or surface_class(m) == 'alphatest'
    seen = []
    for fam, imgs, what in tries:
        if not imgs or (fam, imgs) in seen or (fam is None and imgs == m['images']):
            continue
        seen.append((fam, imgs))
        with forbidding(fam or norm_fam(own), SPECIAL_FEATURES - allowed):
            q = _plan(dict(m, images=dict(imgs)), t, extra, hint, family=fam)
        if q.get('status') not in ('exact', 'approx') or (planner.features_of(q['bo3_techset']) & SPECIAL_FEATURES) - allowed:
            continue
        if must_cut and 'alphatest' not in planner.features_of(q['bo3_techset']):
            continue
        left = sorted(k for k, v in m['images'].items() if k not in imgs and not str(v).startswith('$'))
        q['status'] = 'approx'
        q['flags'] = list(q.get('flags', [])) + ['REVIEW: no stock BO3 type takes every input of family %s (%s): %s%s' % (
            own, ', '.join(first.get('need') or []), what, '; LOST: ' + ', '.join(left) if left else '')]
        q['fallback'] = what
        return q
    return first


def decal_family_from_inputs(m):
    """the decal family the bound inputs point to (family_for's decal rule)"""
    im = m['images']
    authored = lambda k: k in im and not str(im[k]).startswith('$')
    return 'decal_reveal' if authored('revealMap') else 'decal_alphamap' if authored('alphaMap') else 'decal_coloralpha'


def record_family(m):
    """MISFILED decals (2026-11-28). A reviewed techset whose family was only INFERRED from its semantics (no Cold War shader captured: '?' in the family)
    can contradict the material record's own class (database / zone record: the draw group, sort group 6 = decal). The record wins, because it is what the
    game draws with:
      - record class decal, inferred family not a decal -> the decal family of its inputs. mp_sm_vault: mc/mtl_p8_nt4_soviet_military_hat_gray and
        mc/mtl_p8_zm_zod_bag_luggage_decal_leather ('mix_detail_blend?') were drawn as solid lit_micro_tile_blend surfaces.
      - record class opaque, inferred family a decal -> the opaque family of its inputs (family_from_inputs); its revealMap is not used as a cut-out.
        mp_sm_vault: 7 *_proxy_simple materials (the proxy LOD card of hvac, ceiling heater, electrical box, military map roll ..., techset 4b433ddd3263182,
        family 'reveal?(alpha-test or decal: no shader)') became lit_decal_reveal_advanced, i.e. the far LOD of the model was drawn as a decal; Nuketown: 5
        (chimney brick, painted planks). Their revealMap is the card's depth picture (i_..._proxy_depth, the same one the _proxy_fancy twin binds), not a
        reveal; live check 2026-11-28 (decals_live state_table.txt): techset 4b433ddd3263182 writes the G-buffer RGBA with blending off and no depth output,
        like every opaque techset, so no cut-out either (an alpha-test reveal type would punch holes by the depth picture).
      - record class alphatest, inferred family a decal -> opaque_reveal_alphatest with an authored reveal map, else opaque_alphatest.
    A reviewed (captured) shader family is never changed. -> (family, flag) or None"""
    fam = str(m.get('family') or '')
    cls = m.get('surface_class')
    if '?' not in fam or cls not in ('decal', 'opaque', 'alphatest'):
        return None
    is_decal = norm_fam(fam).startswith('decal')
    if cls == 'decal' and not is_decal:
        new = decal_family_from_inputs(m)
    elif cls == 'opaque' and is_decal:
        new = family_from_inputs(m)
    elif cls == 'alphatest' and is_decal:
        im = m['images']
        new = 'opaque_reveal_alphatest' if 'revealMap' in im and not str(im['revealMap']).startswith('$') else 'opaque_alphatest'
    else:
        return None
    return new, 'REVIEW: the techset\'s family %s was only inferred (no shader captured); the material record says %s: planned as %s' % (fam, cls, new)


def norm_fam(f):
    """the rule name of a family as the planner reports it ('opaque_lit?' and 'alphamap?(decal/blend: no shader)' carry a marker)"""
    return planner.norm_family(f)[0] if f else f


def _plan(m, t, extra, hint=None, family=None):
    if t:
        b = t.get('behaviour') or {}
        m = dict(m, family=t['family'], tint_mode=b.get('tint_mode'), tint_strength_source=b.get('tint_strength'), alpha_test=b.get('alpha_test'))
        fam_fix = record_family(m)
        if fam_fix:
            m = dict(m, family=fam_fix[0])
            extra = list(extra) + [fam_fix[1]]
    else:
        fam, u = family_for(m)
        m = dict(m, family=fam)
        extra = ['REVIEW: techset not in the Nuketown reference; ' + ('family from its decoded surface class' if u else 'UNKNOWN surface class, family guessed from the bound inputs')]
    if family:          # fallback(): the family is given
        m = dict(m, family=family)
    m, weather_note = weather_layer_off(m)
    if weather_note:
        extra = list(extra) + [weather_note]
    puddle = None
    same_picture = str(m['images'].get('colorMap', '$'))[:1] not in ('$', '') and m['images'].get('colorMap') == m['images'].get('normalMap')
    if not family and norm_fam(m['family']).startswith('decal') and (same_picture or any(k in m['settings'] for k in PUDDLE_CONSTANTS) and (
            m['images'].get('colorMap') == m['images'].get('normalMap') or str(m['images'].get('colorMap', '$')).startswith('$'))):
        # (2026-12-07, zm_mauer volume decal xmaterial_cb0a056687a4b23: a flow-map wet decal, constants flowParams / normalTileScale, none of
        # PUDDLE_CONSTANTS) one picture bound as colorMap AND normalMap is a normal map whatever the constants say: a picture cannot be both.
        # Drawn as colour it was the RG normal map (mean 128 128 0) on the wall. Same plan as the puddles below.
        # A wetness decal (constants normalTiling / normalScrolling / normalHeights): its colorMap and tintMask slots hold the ripple normal, the same
        # picture as normalMap on 11 of 11 wz_zoo puddle materials (Greyhound's live text shows the same binding). Drawn as colour the puddle is an
        # olive normal map on the floor. Planned as BO3's own puddle kind: a decal that writes normal and gloss inside the reveal shape. The grey
        # colorTint (the wet darkening) has no field there and is not carried.
        puddle = sorted(k for k in ('colorMap', 'tintMask') if k in m['images'])
        m = dict(m, family='decal_reveal', images={k: v for k, v in m['images'].items() if k not in ('colorMap', 'tintMask')},
                 settings={k: v for k, v in m['settings'].items() if k != 'colorTint'})
        hint = None
    note = None
    if hint and not m.get('tint_mode'):
        # no reviewed shader says how this techset tints: the name of the tint constant the material carries does (TINT_CONSTANTS). The strength comes
        # from the tint mask when the material binds one, else from the colour map's alpha (reviewed shaders: 47 of 47 with a tintMask use it, 60 of 60 without use colorMap.w)
        m = dict(m, tint_mode=hint['mode'], tint_strength_source=m.get('tint_strength_source') or ('tintMask.x' if m['images'].get('tintMask') else 'colorMap.w'))
        note = 'tint mode %s from the tint constant the material carries (%s); no shader was reviewed for it' % (hint['mode'], hint['constant'])
    elif hint and m.get('tint_mode') != hint['mode']:
        extra = list(extra) + ['REVIEW: the reviewed shader tints by %s but the material carries %s' % (m.get('tint_mode'), hint['constant'])]
    q = planner.plan_material(m)
    q['flags'] = list(q.get('flags', [])) + extra + m.get('reader_flags', [])
    if extra and q.get('status') == 'exact':
        q['status'] = 'approx'
    if hint:
        q['tint_constant'] = hint['constant']
    if note:
        q['notes'] = list(q.get('notes', [])) + [note]
        q['tint_mode_source'] = 'constant name'
    if puddle is not None and q.get('status') in ('exact', 'approx'):
        q['status'] = 'approx'
        q['notes'] = list(q.get('notes', [])) + ['wetness decal: %s hold ripple normals and are not used as colour; normal + gloss inside the reveal shape' % ' and '.join(puddle or ['its colour slots'])]
    for b in q.get('bake') or []:          # the tint mask of a baked tint, by name: the planner may have given the BO3 tintMask slot to the old colour alpha
        if str(b.get('weight') or '').startswith('tintMask') and m['images'].get('tintMask'):
            b['mask_image'] = m['images']['tintMask']
    return micro_material(reveal_decal_shape(alpha_cutout(q, m), m), m)


BASE_COLOR = 'unk_semantic_0x52BD8CA8'          # the shader's field name is baseColor (BindlessDiffuseConsts)
MICRO = os.environ.get('CWBO3_MICRO', 'on').lower() not in ('off', '0', 'none')


def micro_material(q, m):
    """A 'micro material' (2026-11-26, from the user's Radiant review of U-Bahn: p9_stk_railway_column_dmg_01 "seems to be missing a texture"):
    the material binds a baseColor picture next to its colorMap. Then the surface's own, unique colour is the baseColor (model UV x baseTexScale)
    and colorMap / glossMap / detailMap / specColorMap are one small tiling material laid over it at the detail UV (model UV rotated by
    detailRotation about the centre, x detailScale). Reviewed shader 6dc84c77c6ac7484 (Nuketown capture, techset_map\\cw\\disasm):
        albedo = baseColor(uv * baseTexScale) * lerp(1, colorMap(detail uv), blendStrength) * (1 + colorMap.a * (colorTint - 1)) * vertex colour
        roughness = glossMap(detail uv), normal = normalMap(uv) + detailMap(detail uv) * detailScaleHeight
    The planner has no BO3 input for baseColor and wrote the tiling colour as the colour map, once over the UV: the unique picture was lost and the
    surface was a flat grey. No stock BO3 type multiplies a second colour, so the product is baked: the colour map becomes
    baseColor x lerp(1, colorMap repeated detailScale times, blendStrength) (alpha = the tiling colour's, the tint weight), and the roughness and
    specular-colour maps are repeated the same way; the detail normal already tiles through detailScaleX/Y. Counts: 387 materials of the game's
    database in 85 techsets carry baseTexScale (367 opaque, 8 alpha-test, 12 decal); blendStrength is 1 on 330; baseTexScale is 1 1 on 337.
    Not carried, flagged: a baseTexScale that is not a whole number (the base colour then spans several UV repeats: only its average colour is
    kept), a repeat count that is not whole (a seam where the UV repeats), detailRotation on the detail normal (BO3 has none), and the
    per-instance offset of the tiling layer (useUVOffsets). CWBO3_MICRO=off switches the rule off."""
    im = m['images']
    base, micro = im.get(BASE_COLOR), im.get('colorMap')
    # (2026-11-28) the tiling colour may be a built-in picture of one colour ($white_diffuse ...): then the colour map is the baseColor times that colour.
    # Before, such a material kept the built-in and lost its baseColor: zm_game_show mtl_p8_spa_picture_frame_canvas_square_01_image_03 / _04, the
    # paintings (baseColor i_t8_decal_graphics_artwork_43_c / 44_c), were plain white canvases.
    micro_rgba = BUILTIN_RGBA.get(micro) if micro and str(micro).startswith('$') else None
    if not MICRO or q.get('status') not in ('exact', 'approx') or not base or str(base).startswith('$') or not micro or (str(micro).startswith('$') and micro_rgba is None):
        if MICRO and base and not str(base).startswith('$') and micro and str(micro).startswith('$') and q.get('status') in ('exact', 'approx'):
            q['flags'] = list(q.get('flags', [])) + ['LOST: baseColor (%s): the tiling colour is the built-in %s, whose value is not known' % (base, micro)]
        return q
    col = (q.get('slots') or {}).get('colorMap')
    if not col or col.get('cw_image') != micro:
        return q
    if col.get('recipe') not in ('color', 'color_rgb') or q.get('bake'):
        q['flags'] = list(q.get('flags', [])) + ['REVIEW: baseColor (%s) not applied: the colour map already has another conversion (%s)' % (base, 'tint bake' if q.get('bake') else col.get('recipe'))]
        return q

    def val(k, d):
        v = [float(x) for x in ((m['settings'].get(k) or {}).get('value') or d)]
        return (v + v + d)[:len(d)] if len(v) < len(d) else v[:len(d)]
    ds, bts, rot, blend = val('detailScale', [1.0, 1.0]), val('baseTexScale', [1.0, 1.0]), val('detailRotation', [0.0])[0], val('blendStrength', [1.0])[0]
    whole = lambda v: all(abs(x - round(x)) < 1e-3 and round(x) >= 1 for x in v)
    r6 = lambda v: [round(float(x), 6) for x in v]
    q['slots']['colorMap'] = dict(col, cw_semantic=BASE_COLOR, cw_image=base, recipe='micro_color',
                                  params=dict(dict(micro_builtin=list(micro_rgba)) if micro_rgba is not None else dict(micro_image=micro),
                                              micro_scale=r6(ds), base_scale=r6(bts), rotation=round(rot, 6), blend=round(blend, 6)))
    # (2026-12-12, zm_sat p9_ang_rock_cliff_west_07 named by the user as "wrong coloured") NOT every micro techset multiplies. Satellite's rock
    # cliffs (89bf6ec164c44c6, d1330417660242e, ac3049080eefa9c, f269d9ba2265575, decoded from techset_mp_satellite) mix the two pictures with a
    # SOFT LIGHT, weighted by how flat the normal is: the multiply made those rocks 3.5x too dark and brown (ours 83 52 31, Cold War 140 101 76).
    # The blend of each decoded techset is in rules/cw_micro_blends.json; a multiply techset keeps the old parameters (same picture names), an
    # unknown techset keeps the multiply and is flagged.
    how, extra_flags = micro_blend(m.get('techset')), []
    p_col = q['slots']['colorMap']['params']
    how_text = 'baseColor x (colorMap repeated %g x %g, strength %g)' % (ds[0], ds[1], blend)
    if how and how.get('blend') == 'soft_light':
        p_col.update(blend_mode='soft_light', squared=how.get('squared', 'base'), weight=how.get('weight', 'constant'))
        if p_col['weight'] == 'flatness':
            nimg, dimg = im.get('normalMap'), im.get('detailMap')
            if nimg and not str(nimg).startswith('$'):
                p_col.update(normal_image=nimg, base_normal_height=round(val('baseNormalHeight', [1.0])[0], 6))
                if dimg and not str(dimg).startswith('$'):
                    p_col.update(detail_image=dimg, detail_scale_height=round(val('detailScaleHeight', [1.0])[0], 6))
            else:
                p_col['weight'] = 'constant'
                extra_flags.append('REVIEW: soft-light micro blend weighted by the normal\'s flatness in Cold War, but the material has no normal map: '
                                   'weighted by blendStrength only')
        how_text = 'Cold War\'s soft light of baseColor and colorMap (repeated %g x %g, %s squared, weight %s x %g)' % (
            ds[0], ds[1], p_col['squared'], 'flatness' if p_col['weight'] == 'flatness' else 'constant', blend)
    elif not how:
        extra_flags.append('REVIEW: how techset %s mixes baseColor and colorMap is not decoded (rules/cw_micro_blends.json): multiply assumed; '
                           'decode it from its shader if the colour looks wrong' % (m.get('techset') or '?'))
    tiled = []
    if r6(ds) != [1.0, 1.0] or rot:
        for sl in q['slots'].values():
            if sl.get('cw_semantic') in ('glossMap', 'specColorMap') and not str(sl.get('cw_image', '$')).startswith('$'):
                sl['params'] = dict(sl.get('params') or {}, tile=r6(ds), tile_rotation=round(rot, 6))
                tiled.append(sl['cw_semantic'])
    kept = []
    for f in q.get('flags', []):
        if BASE_COLOR not in f:
            kept.append(f)
        elif 'without a BO3 slot:' in f:          # the list may name other inputs too
            rest = [x.strip() for x in f.split(':', 1)[1].split(',') if x.strip() != BASE_COLOR]
            if rest:
                kept.append(f.split(':', 1)[0] + ': ' + ', '.join(rest))
    if not whole(bts):
        kept.append('REVIEW: baseColor spans %g x %g of the UV square (baseTexScale): only its average colour is kept' % (1 / bts[0] if bts[0] else 0, 1 / bts[1] if bts[1] else 0))
    if not whole(ds):
        kept.append('REVIEW: the tiling layer repeats %g x %g times, not a whole number: a seam shows where the UV repeats' % tuple(ds))
    if rot and any(x.get('cw_semantic') == 'detailMap' for x in q['slots'].values()):
        kept.append('REVIEW: detailRotation %.3g rad is baked into colour and gloss but not carried on the detail normal (BO3 detail maps have no rotation)' % rot)
    if not all(k in m['settings'] for k in ('detailScale', 'baseTexScale')):
        kept.append('REVIEW: micro material without its scale constants (%s): 1 x 1 assumed' % ', '.join(k for k in ('detailScale', 'baseTexScale') if k not in m['settings']))
    kept += extra_flags
    q['flags'] = kept
    if any(str(f).startswith('REVIEW: baseColor spans') or 'not a whole number' in str(f) for f in kept):
        q['status'] = 'approx'
    q['micro_material'] = dict(base=base, tile=micro, repeat=r6(ds), base_scale=r6(bts), blend=round(blend, 6),
                               mix=p_col.get('blend_mode', 'multiply'), techset_decoded=bool(how))
    q['notes'] = list(q.get('notes', [])) + ['micro material: colour map = %s, baked%s; unique picture %s' % (
        how_text, ('; ' + ' and '.join(tiled) + ' repeated the same way') if tiled else '', base)]
    return q


_MICRO_BLENDS = None


def micro_blend(techset):
    """(2026-12-12) how a Cold War micro-material techset mixes baseColor and colorMap, from rules/cw_micro_blends.json (decoded shaders):
    -> dict(blend='multiply' | 'soft_light', squared='micro' | 'base', weight='constant' | 'flatness') or None (not decoded)"""
    global _MICRO_BLENDS
    if _MICRO_BLENDS is None:
        f = Path(__file__).resolve().parents[1] / 'rules' / 'cw_micro_blends.json'
        try:
            _MICRO_BLENDS = {str(k).lower().lstrip('0'): v for k, v in (json.loads(f.read_text(encoding='utf8')).get('techsets') or {}).items()}
        except (OSError, ValueError) as e:
            import sys
            print('!! %s could not be read (%s): every micro material is baked as a multiply' % (f.name, e), file=sys.stderr)
            _MICRO_BLENDS = {}
    return _MICRO_BLENDS.get(str(techset or '').lower().lstrip('0'))


def alpha_cutout(q, m):
    """An alpha-tested material whose cut-out is a separate alphaMap, on a type the planner does not bake it for (it bakes for foliage and decals):
    the planner drops the alphaMap ('texture alphaMap has no slot on lit_alphatest_plus: dropped') and BO3 then tests the colour map's own alpha,
    which is not the cut-out. Seen in Radiant on the branch materials of the wz_zoo oaks and birches. Same treatment as the planner's reviewed
    bake: alphaMap.r becomes the colour map's alpha, the old colour alpha becomes the tint mask when the type has that slot."""
    if q.get('status') not in ('exact', 'approx'):
        return q
    am = m['images'].get('alphaMap')
    dropped = [f for f in q.get('flags', []) if 'alphaMap' in f and ('has no slot' in f or 'without a BO3 slot' in f)]
    # (2026-12-09, mp_kgb p9_rus_mat_plastic_01: "translucent, almost like glass" in Cold War) a blend-class material's alphaMap is its OPACITY;
    # BO3's transparent types (glass, lit_transparent ...) take the opacity from the colour map's alpha, so it is baked there the same way.
    feats = planner.features_of(q['bo3_techset'])
    if not am or str(am).startswith('$') or not dropped or not feats & {'alphatest', 'transparent'}:
        return q
    col = (q.get('slots') or {}).get('colorMap')
    if not col or col.get('recipe') != 'color' or str(col.get('cw_image', '')).startswith('$'):
        return q
    fl = []
    q['slots']['colorMap'] = dict(col, recipe='decal_alpha_pack', params=dict(dict(alpha_image=am), **planner.alpha_scale(m, fl)), image_semantic='diffuseMap')
    tm = planner.textures_of(q['bo3_techset']).get('tintMask')
    if tm and tm.get('gdt_field') and not any(x.get('cw_semantic') == 'tintMask' and not str(x.get('cw_image', '')).startswith('$') for x in q['slots'].values()):
        sem = tm.get('semantic')
        q['slots'][tm['gdt_field']] = dict(cw_semantic='colorMap.a', cw_image=col['cw_image'], recipe='alpha_to_mask', image_semantic='revealMap', confidence='inferred',
                                           gdt_field=tm['gdt_field'], bo3_image_semantic=('revealMap' if isinstance(sem, list) and 'revealMap' in sem else sem[0] if isinstance(sem, list) else sem) or 'revealMap')
    kept = []
    for f in q.get('flags', []):
        if f in dropped and 'without a BO3 slot:' in f:          # the list may name other inputs too
            rest = [x.strip() for x in f.split(':', 1)[1].split(',') if x.strip() != 'alphaMap']
            if rest:
                kept.append(f.split(':', 1)[0] + ': ' + ', '.join(rest))
        elif f not in dropped:
            kept.append(f)
    q['flags'] = kept + fl
    q['notes'] = list(q.get('notes', [])) + (['cut-out: alphaMap.r baked into the colour map alpha (the BO3 alpha test reads colorMap.a); the old colour alpha becomes the tint mask']
                                             if 'alphatest' in feats else
                                             ['opacity: alphaMap.r baked into the colour map alpha (the BO3 transparent type reads colorMap.a); the old colour alpha becomes the tint mask'])
    return q


def _drop_flags(q, sem):
    """q's flags without the ones that say the input `sem` was dropped (a list naming other inputs too keeps those)"""
    kept = []
    for f in q.get('flags', []):
        if sem in f and ('has no slot' in f or 'without a BO3 slot' in f):
            if 'without a BO3 slot:' in f:
                rest = [x.strip() for x in f.split(':', 1)[1].split(',') if x.strip() != sem]
                if rest:
                    kept.append(f.split(':', 1)[0] + ': ' + ', '.join(rest))
            continue
        kept.append(f)
    return kept


def reveal_decal_shape(q, m):
    """(2026-12-07, Gas Station: road sign lettering mtl_p9_tkd_roadsign_atlas_01 / xmaterial_5317ca515bd4a7b invisible, APC / truck / van dirt decals
    drawn as whole cards) a decal whose cut-out is a separate alphaMap, on a BO3 REVEAL decal type: the planner drops the alphaMap ('texture alphaMap
    has no slot on lit_detail_decal_reveal_plus: dropped') and baking it into colorMap.a would not help either, because Black Ops 3's reveal types cut
    by alphaRevealMap ONLY (colorMap.a is never read: techset_map/bo3/compiled/equations.md Q6, certain). Cold War's coverage = alphaMap.r x reveal, so
    the reveal picture is made as Cold War lays it out (repeated revealScale times) x alphaMap.r x alphaScalar, and revealScale becomes 1.
    A built-in all-white reveal: the reveal picture IS the alphaMap. An all-black one: left (BO3 never shows it; revealbake says so)."""
    if q.get('status') not in ('exact', 'approx'):
        return q
    am = m['images'].get('alphaMap')
    feats = planner.features_of(q['bo3_techset'])
    if not am or str(am).startswith('$') or 'decal' not in feats or 'reveal' not in feats:
        return q
    if not any('alphaMap' in f and ('has no slot' in f or 'without a BO3 slot' in f) for f in q.get('flags', [])):
        return q
    slots = q.setdefault('slots', {})
    rv = slots.get('alphaRevealMap')
    fl = []
    scal = planner.alpha_scale(m, fl).get('alpha_scalar')
    consts = q.setdefault('constants', {})
    if rv is not None and str(rv.get('cw_image', '')).startswith('$') and rv['cw_image'] != '$white_reveal':
        return q
    if rv is None or rv['cw_image'] == '$white_reveal':
        slots['alphaRevealMap'] = dict(cw_semantic='alphaMap', cw_image=am, recipe='reveal_r', image_semantic='revealMap', confidence='inferred',
                                       gdt_field='alphaRevealMap', bo3_image_semantic='revealMap', params=dict(alpha_scalar=scal) if scal is not None else {})
        how = 'the reveal is the built-in all-white picture: the reveal picture is alphaMap.r'
    else:
        tile_ = [float(consts.get('revealScaleX') or 1), float(consts.get('revealScaleY') or 1)]
        params = dict(rv.get('params') or {}, shape_image=am)
        if any(abs(x - 1.0) > 1e-6 for x in tile_):
            params['shape_tile'] = tile_
        if scal is not None:
            params['shape_scalar'] = scal
        slots['alphaRevealMap'] = dict(rv, params=params)
        how = 'reveal %s%s x alphaMap.r baked into one reveal picture' % (rv['cw_image'], (' repeated %g x %g' % tuple(tile_)) if 'shape_tile' in params else '')
    consts['revealScaleX'], consts['revealScaleY'] = '1', '1'
    q['flags'] = _drop_flags(q, 'alphaMap') + fl
    q['notes'] = list(q.get('notes', [])) + ['decal shape: %s, revealScale 1 (BO3 reveal decals cut by alphaRevealMap only; Cold War cuts by alphaMap.r x reveal)' % how]
    return q


class Finder:
    """Exported images by name, under the folders the export wrote."""

    def __init__(self, roots):
        self.by = {}
        for r in roots:
            for d, _, fs in os.walk(r):
                for f in fs:
                    s, e = os.path.splitext(f)
                    if e.lower() in ('.png', '.tga', '.tif', '.tiff'):
                        self.by.setdefault(s.lower(), os.path.join(d, f))

    def __call__(self, name):
        return self.by.get(name.lower())


# Pictures Black Ops 3 ships itself: a GDT field names them and the linker takes them from the game; no picture is built and no image entry written.
# i_generic_lookup (2026-11-28): the planner gives Cold War's flicker lookup tv_lookup this name (rule flickerLookupMap: "tv_lookup is rejected by the
# linker"), and convert then looked for a PICTURE called i_generic_lookup, found none and wrote the field's default $white_reveal: no flicker on
# every lit_emissive_scroll* material (zm_game_show 2026-11-28: 28 materials over models and splines, "missing pictures: flickerLookupMap <-
# i_generic_lookup"). Evidence that it is a stock BO3 picture: Treyarch-derived GDTs (source_data\_midgetblaster p7_*.gdt) and the linked zm_silver port
# (black_ops_5\zm_silver\systematic_materials) name it without defining it; it is the same picture as Cold War's tv_lookup (256 x 256, mean 136.2 of 255
# both, correlation 0.89 against the 8-bit copy in model_export\_midgetblaster).
BO3_STOCK_PICTURES = {'i_generic_lookup'}


# ---- Cold War water as Treyarch's own BO3 water (2026-12-13, mp_raid pool). The user on Raid's swimming pool: "why cant we use normal one like black
# ops 3?". rules/cw_water_stock.json names Cold War materials (by NAME, nothing wider) and the Treyarch material whose type, pictures and settings
# they take, read from Treyarch's GDT (t7_water_freerun_01, the pool of zm_advanced). Its pictures are BO3's own: named, never built. Evidence and
# counts: research notes pool_water_20261213. CWBO3_WATER_STOCK=off writes the plain translation (water_flow) instead.
try:
    WATER_STOCK = json.loads((Path(__file__).resolve().parents[1] / 'rules' / 'cw_water_stock.json').read_text(encoding='utf8'))
except FileNotFoundError:          # the rule file is optional: without it the water is translated as before, and said in the report flag below
    WATER_STOCK = {'references': {}, 'materials': {}}
for _r in WATER_STOCK['references'].values():
    BO3_STOCK_PICTURES.update(v for v in _r['pictures'].values() if not v.startswith('$'))
_STOCK_FIELD_SEM = {'colorMap': 'colorMap', 'colorMap01': 'rColorRamp', 'colorMap02': 'flowMap', 'colorMap03': 'decalMap', 'colorMap04': 'noiseMap',
                    'colorMap14': 'foamBase', 'normalMap': 'normalMap'}          # lit_water_sim_flow_normal_color's sampler names by GDT field


def water_stock(q, m):
    """(2026-12-13, mp_raid pool) a Cold War material named in rules/cw_water_stock.json gets its Treyarch reference: 'type' (materialType),
    'pictures' (all of the reference's) or 'pictures:<field>' (that one), 'settings' (every field the water type reads); 'keep_cw' lists
    what stays Cold War's (sampler names, or colorTint)."""
    r = WATER_STOCK['materials'].get(str(m.get('name') or ''))
    # (2026-12-13 4 pm, Raid in game: the pool VANISHED) OFF by default: Treyarch never puts lit_water_sim* on models (40 + 13 materials, 0 on
    # models; lit_transparent_water_flow 16 of 22 on models) and our world pieces ARE models. On only with CWBO3_WATER_STOCK=1.
    if not r or os.environ.get('CWBO3_WATER_STOCK', 'off').lower() not in ('on', '1', 'yes'):
        return q
    ref_name = r['reference']
    ref = WATER_STOCK['references'][ref_name]
    take, keep = set(r['take']), set(r.get('keep_cw') or ())
    if 'type' in take:
        q = dict(q, bo3_techset=ref['materialType'], bo3_category=ref.get('materialCategory') or 'Geometry', custom_techset=None)
    if q.get('bo3_techset') != ref['materialType']:
        q['flags'] = list(q.get('flags', [])) + ['REVIEW: cw_water_stock.json: %s is planned as %s, not %s like %s: Treyarch\'s settings NOT applied' % (
            m.get('name'), q.get('bo3_techset'), ref['materialType'], ref_name)]
        return q
    slots = dict(q.get('slots') or {})
    if 'pictures' in take:
        slots = {}
    fields = set(ref['pictures']) if 'pictures' in take else {x.split(':', 1)[1] for x in take if x.startswith('pictures:')}
    for fld in sorted(fields):
        if _STOCK_FIELD_SEM.get(fld) in keep:
            continue
        slots[fld] = dict(cw_semantic='(Treyarch %s %s)' % (ref_name, fld), cw_image=ref['pictures'][fld], recipe='color', image_semantic='diffuseMap',
                          bo3_image_semantic='diffuseMap', gdt_field=fld, params={}, confidence='proven')
    consts = dict(q.get('constants') or {})
    if 'settings' in take:
        kept = {k: consts[k] for k in keep if k in consts}
        consts = dict(ref['settings'], **kept)
    flags = [f for f in q.get('flags', []) if not str(f).startswith('REVIEW: water gloss') and 'tint mode unknown' not in str(f)]
    q = dict(q, slots=slots, constants=consts, flags=flags, status='approx', family='water_stock', rule_family='water_stock',
             dropped_semantics=[], extra_bo3_textures=[])
    q['notes'] = list(q.get('notes', [])) + ['Treyarch water (cw_water_stock.json): %s of %s (%s)%s' % (
        ', '.join(sorted(take)), ref_name, ref['materialType'], '; kept Cold War\'s ' + ', '.join(sorted(keep)) if keep else '')]
    return q



# ---- (2026-12-13, Raid in game: jagged stepped copies of the stairs on the pool and the jacuzzi; Miami 12-04 the same, fixed by SSR off) BO3's
# screen-space reflection reflects only what is on screen: rays that leave the screen or pass behind something break into steps. Cold War's
# useSSR / useLoopedSSR come through as on; Treyarch's probe reflections are what BO3 water looks right with. OFF by default for every BO3
# lit_transparent_water* / lit_water_sim* material; Advanced options > Materials > "Water screen-space reflections" (CWBO3_WATER_SSR=1) keeps them.
WATER_SSR_KEYS = ('useScreenspaceReflection', 'useLoopedScreenspaceReflection')


def water_ssr(q):
    t = str(q.get('bo3_techset') or '')
    if not t.startswith(('lit_transparent_water', 'lit_water_sim')):
        return q
    if os.environ.get('CWBO3_WATER_SSR', '').strip().lower() in ('1', 'on', 'yes'):
        return q
    c = dict(q.get('constants') or {})
    was = {k: c.get(k) for k in WATER_SSR_KEYS}
    for k in WATER_SSR_KEYS:
        c[k] = '0'
    q = dict(q, constants=c)
    if any(v not in (None, '0') for v in was.values()):
        q['notes'] = list(q.get('notes', [])) + ['screen-space reflections off (Cold War had %s): they break into jagged steps in BO3; '
                                                 'CWBO3_WATER_SSR=1 keeps them' % ', '.join('%s %s' % kv for kv in was.items() if kv[1] not in (None, '0'))]
    return q


# ---- (2026-12-13, Raid in game, the user: "water still has terrible refraction cant we just remove it" -> "Pool is finally fixed make refraction
# default to 0") BO3 water's refraction (cg02_z = refractionS, "Refraction Distortion Amount", every lit_transparent_water* / lit_water_sim* type via
# lit_water_sim_base) shifts the view under the water by refraction x log2(1 + depth) pixels: Raid's pool (32) and river (50) showed the
# stairs and ground copied sideways. Treyarch's own default for it is 0. 0 by default; Advanced options > Materials > "Water refraction"
# (CWBO3_WATER_REFRACTION=1) keeps Cold War's value.
def water_refraction(q):
    t = str(q.get('bo3_techset') or '')
    if not t.startswith(('lit_transparent_water', 'lit_water_sim')):
        return q
    if os.environ.get('CWBO3_WATER_REFRACTION', '').strip().lower() in ('1', 'on', 'yes'):
        return q
    c = dict(q.get('constants') or {})
    was = c.get('cg02_z')
    c['cg02_z'] = '0'
    q = dict(q, constants=c)
    if was not in (None, '0', '0.0', '0.'):
        q['notes'] = list(q.get('notes', [])) + ['refraction off (Cold War had %s): it copies what is under the water sideways in BO3; '
                                                 'CWBO3_WATER_REFRACTION=1 keeps it' % was]
    return q


def material_fields(q, find, jobs, sem_of):
    """GDT fields of a planned material (q = plan(m), status exact or approx) -> (fields, missing images).
    find(image name) gives the image's source (a file path here) or None when it was not exported. Every image to build is added to
    jobs {output name: (recipe, params, source, BO3 image semantic)}; sem_of keeps one semantic per output name."""
    t, missing = q['bo3_techset'], []
    f = dict(materialCategory=q['bo3_category'], materialType=t, template='material.template', usage='<not in editor>')
    if q.get('two_sided') in ('written', 'already'):
        f['doubleSidedLighting'] = '1'          # back faces lit as their own side (two_sided(); 1,434 shipped materials)
    bake = q['bake'][0] if q.get('bake') else None

    def tint_params():
        mask = (bake.get('mask_image') or next((x['cw_image'] for x in q['slots'].values() if x['cw_semantic'] == 'tintMask'), None)) if (bake.get('weight') or '').startswith('tintMask') else None
        if mask and mask.startswith('$'):          # the tint mask is one of the game's built-in pictures: its value, there is no file to read
            return dict(tint=bake.get('tint'), mask=None, strength=MASK_VALUE.get(mask, 1.0))
        return dict(tint=bake.get('tint'), mask=mask)
    for field, s in q['slots'].items():
        src = s['cw_image']
        packed = dict(s.get('params') or {}) if s.get('recipe') == 'decal_alpha_pack' else {}
        if src.startswith('$') and field == 'colorMap' and packed.get('alpha_image') and not str(packed['alpha_image']).startswith('$'):
            # (2026-11-28) LOST CUT-OUT: the planner bakes the cut-out into colorMap.a (decal_alpha_pack) but the colour is a built-in picture. The built-in
            # was written and the alpha dropped while the report said "alpha baked" (mp_sm_vault 6 decals: pottery_brass_02/04 decals, security_gate_folding
            # arrow / handle; Berlin 2; Nuketown 20). Now a real picture: RGB = the built-in's colour (BUILTIN_RGBA), A = alpha.r x alphaScalar; a tint bake
            # (soft / colour light) is applied to that colour too.
            alpha_img = packed['alpha_image']
            if src not in BUILTIN_RGBA:
                missing.append(f'{field} <- {src}: a built-in colour picture of unknown value; its cut-out {alpha_img} could NOT be baked')
                continue
            p = find(alpha_img)
            if p is None:
                missing.append(f'{field} <- {alpha_img} (the cut-out of the built-in colour {src})')
                continue
            params = dict(color=list(BUILTIN_RGBA[src]), alpha_image=alpha_img, alpha_scalar=packed.get('alpha_scalar', 1.0))
            if bake:
                params.update(tint_params(), tint_recipe=bake['recipe'])
            sem = 'diffuseMap'
            n = image_name(src, 'builtin_alpha_pack', params)
            if sem_of.setdefault(n, sem) != sem:
                n = short(n + '_' + sem.lower())
                sem_of[n] = sem
            jobs.setdefault(n, ('builtin_alpha_pack', params, p, sem))
            f[field] = n
            q['notes'] = list(q.get('notes', [])) + ['cut-out: the colour is the built-in %s; a picture of its colour with %s.r as alpha is made%s' % (
                src, alpha_img, ' (tint baked into it)' if bake else '')]
            continue
        if src.startswith('$'):
            if 'transparent' in src and field == 'colorMap' and 'alphatest' in planner.features_of(t):
                # a see-through built-in colour on an alpha-tested type would cut the whole surface away: the type's default colour is used, and said
                q['flags'] = list(q.get('flags', [])) + ['REVIEW: colorMap is the see-through built-in %s on the alpha-tested %s: the type\'s default colour %s is used instead (Cold War draws it see-through)' % (src, t, default_image(t, field) or 'none')]
            elif builtin_ok(t, field, src) or any(tx.get('gdt_field') == field and tx.get('default_image') == src for tx in planner.BO3_T[t]['textures']):
                # (2026-12-02) also when it IS the type's own default for that sampler (water decalMap $white): the engine would use it anyway; before,
                # the most common built-in of that FIELD on other types was written instead ($identitynormalmap in a colour slot)
                f[field] = src
            elif BUILTIN_RGBA.get(src) is not None or 'Map' in field:
                q['flags'] = list(q.get('flags', [])) + ['REVIEW: the built-in picture %s in %s has no use on %s: the type\'s default %s is used instead' % (src, field, t, default_image(t, field) or 'none')]
            continue
        if src in BO3_STOCK_PICTURES:          # a picture BO3 itself ships: named, never built (see BO3_STOCK_PICTURES)
            f[field] = src
            continue
        sem, recipe, params = s.get('bo3_image_semantic') or s['image_semantic'], s['recipe'], dict(s.get('params') or {})
        params.pop('origin', None)
        if sem not in planner.CORE:
            sem = s['image_semantic']
        if bake and field == 'colorMap':
            # (2026-11-25) the colour map of a foliage or decal material already has a recipe: the cut-out baked into its alpha (decal_alpha_pack).
            # The tint bake used to replace it, so 11 tinted wz_zoo foliage materials lost their cut-out. Now the tint is applied to the colour and
            # the alpha still comes from the alpha picture.
            packed = params if recipe == 'decal_alpha_pack' else {}
            recipe = bake['recipe']
            params = tint_params()
            if packed.get('alpha_image'):
                params.update(alpha_image=packed['alpha_image'], alpha_scalar=packed.get('alpha_scalar', 1.0))
        if recipe == 'mix_pack':
            sem = 'multipleMask'
        if t.startswith('vegetation') and field == 'specColorMap':
            sem = 'thicknessMap'
        p = src if recipe == 'ocean_fft' else find(src)          # (2026-12-19) a picture the plug-in computes (the baked FFT ocean): no file to find
        if p is None:
            missing.append(f'{field} <- {src}')
            continue
        n = image_name(src, recipe, params)
        if sem_of.setdefault(n, sem) != sem:
            n = short(n + '_' + sem.lower())
            sem_of[n] = sem
        jobs.setdefault(n, (recipe, params, p, sem))
        f[field] = n
    for tx in planner.BO3_T[t]['textures']:
        fld, dflt = tx['gdt_field'], tx.get('default_image')
        if fld and fld not in f and (dflt or FIELD_BUILTINS.get(fld)):
            c = TECH_BUILTINS.get((t, fld)) or FIELD_BUILTINS.get(fld)
            f[fld] = max(c, key=c.get) if c else dflt
            if tx.get('semantic') in ('specularMask', 'specularMap') and '$black_specular' in FIELD_BUILTINS.get(fld, ()):
                f[fld] = '$black_specular'
            if isinstance(f[fld], str) and f[fld].startswith('$') and not usage_fits(t, fld, f[fld]):          # e.g. $black_specular on a fullspec type
                f[fld] = fitting_builtin(t, fld) or ('$specular' if tx.get('semantic') == 'specularMap' else f[fld])
    for k, v in q['constants'].items():
        if not k.startswith('_'):
            f[k] = v
    if 'glossRangeMin' in f:
        f['glossSurfaceType'] = '<custom>'
    if 'decal' in t and q.get('decal_layer'):
        # (2026-11-28) Cold War's decal layer 1..22 (material record +0x19, read from the game files by decallayers.py) as BO3's layerSortDecal: before, no
        # decal had one (mp_sm_vault package of 2026-11-27: 0 of 897 decal materials) and BO3 drew them all on its default layer.
        from .decallayers import sort_name
        if sort_name(q['decal_layer']):
            f['layerSortDecal'] = sort_name(q['decal_layer'])
    return f, missing


GLOW_CARD_TYPES = {'lit_emissive': 'lit_emissive_transparent', 'lit_emissive_advanced': 'lit_emissive_transparent',
                   'lit_emissive_plus': 'lit_emissive_transparent', 'lit_emissive_scroll': 'lit_emissive_scroll_transparent',
                   'lit_emissive_scroll_nocull': 'lit_emissive_scroll_transparent',
                   'lit_emissive_scroll_advanced_fullspec': 'lit_emissive_scroll_transparent',
                   'lit_emissive_scroll_advanced_fullspec_camo': 'lit_emissive_scroll_transparent'}
GLOW_CARD_FLAG = 'glow card: drawn see-through (Cold War draws this emissive card see-through; its glow picture carries the shape in alpha)'


def glow_cards(entries, done, tex, jobs, by_bo3, say):
    """GLOW CARDS (2026-12-03 zm_miami black sign boxes; user in game 12-03: "most of the signs are fixed now"; wired 2026-12-04).
    Cold War's sign glow cards (*_cast, *_lod_card, glow letters) are see-through: the glow picture carries the shape in its ALPHA (Sundowner:
    white colour, the letters only in alpha; Evermore / Blackwood: glowing letters on black with a soft alpha blob). Converted to an opaque
    lit_emissive* type with a black base, the whole card drew: black rectangles and boxes around the letters. Treyarch's own glow cards are
    lit_emissive_transparent / lit_emissive_scroll_transparent with the base $blacktransparent_color (mtl_p7_spa_travel_kiosk_welcome), so only the
    glow (colorMap00 x colorTint1 x scaleRGB) draws.
    A material is a glow card when (Miami: 62 of the emissive materials; an earlier, wider rule caught 109 and would have erased vista facades):
      - its type is an opaque lit_emissive* (GLOW_CARD_TYPES),
      - its glow picture (colorMap00) is a picture built here with a cut-out: alpha min < 0.05 and alpha mean < 0.85,
      - its lit base adds nothing but black: colorMap $black_color, or colorMap = the glow picture, or colorTint 0 0 0.
    Then: type -> the see-through twin, colorMap $blacktransparent_color, colorTint 1 1 1. A glow picture that is WHITE with the shape only in alpha
    gets a copy <picture>_glow with the shape in its colour too (colour x alpha), because the see-through types add the glow's colour.
    CWBO3_GLOW_CARDS=off turns it off. -> the number of materials changed"""
    if os.environ.get('CWBO3_GLOW_CARDS', '').lower() in ('off', '0', 'no'):
        say('   glow cards: NOT checked (CWBO3_GLOW_CARDS=off): emissive sign cards stay opaque and may draw as black boxes')
        return 0
    from PIL import Image, ImageChops, ImageStat
    stats, n, made = {}, 0, {}
    for name_e, f in entries.items():
        t = f.get('materialType', '')
        if t not in GLOW_CARD_TYPES:
            continue
        pic = f.get('colorMap00', '')
        if not pic or pic.startswith('$') or pic not in done:
            continue
        if pic not in stats:
            p = Path(tex) / f'{pic}.png'
            try:
                with Image.open(p) as im:
                    im = im.convert('RGBA')
                    a = im.getchannel('A')
                    lum = ImageChops.lighter(im.getchannel('R'), ImageChops.lighter(im.getchannel('G'), im.getchannel('B')))
                    sa, sl = ImageStat.Stat(a), ImageStat.Stat(lum)
                    stats[pic] = (a.getextrema()[0] / 255.0, sa.mean[0] / 255.0, sl.mean[0] / 255.0, sl.stddev[0] / 255.0)
            except OSError as e:
                say('   !! glow cards: picture %s of %s could not be read (%s): not checked' % (pic, name_e, e))
                stats[pic] = None
        st = stats[pic]
        if not st or not (st[0] < 0.05 and st[1] < 0.85):
            continue
        try:
            tint_zero = all(abs(float(x)) < 1e-6 for x in str(f.get('colorTint', '1 1 1')).split()[:3])
        except ValueError:
            tint_zero = False
        if not (f.get('colorMap') in ('$black_color', pic) or tint_zero):
            continue          # a real lit base (a facade, glass): its alpha may mean something else, left alone
        white = st[2] > 0.9 and st[3] < 0.05
        f['materialType'] = GLOW_CARD_TYPES[t]
        f['colorMap'] = '$blacktransparent_color'
        f['colorTint'] = '1 1 1 1'
        if white:
            glow = short(pic + '_glow')
            if glow not in made:
                with Image.open(Path(tex) / f'{pic}.png') as im:
                    im = im.convert('RGBA')
                    a = im.getchannel('A')
                    r, g, b = (ImageChops.multiply(im.getchannel(c), a) for c in 'RGB')
                    Image.merge('RGBA', (r, g, b, a)).save(Path(tex) / f'{glow}.png')
                jobs[glow] = ('glow_card', {}, None, jobs[pic][3] if pic in jobs else 'diffuseMap')
                done[glow] = True
                made[glow] = pic
            f['colorMap00'] = glow
        r = by_bo3.get(name_e)
        if r is not None:
            r['type'] = f['materialType']
            r['notes'] = list(r.get('notes') or []) + [GLOW_CARD_FLAG + (' (white picture: <picture>_glow made)' if white else '')]
        n += 1
    if n:
        say('   glow cards: %d emissive sign cards drawn see-through like Cold War (%d white pictures got a _glow copy)' % (n, len(made)))
    return n


COVERAGE_FLAG = 'coverage from vertex alpha only (no coverage picture)'


def decal_coverage(f, done):
    """COVERAGE (2026-11-28): where a BO3 decal's coverage comes from, and whether that is a real picture with see-through pixels. None for a non-decal.
    f = the material's GDT fields, done = {built picture: has see-through pixels}. The coverage slot by BO3 type:
      - a reveal type (lit_decal_reveal*, *_reveal_*): alphaRevealMap;
      - lit_decal_normal / lit_decal_normal_ao: the alphaMaskMap slot (GDT field cosinePowerMap). Cold War's normal-only decal techset 88cf453a1e7afa5
        covers with alphaMaskMap.r x vertex alpha (live 2026-11-28, decals_live findings.txt; its colorMap is only read outside the main view);
      - every other decal type: colorMap's alpha.
    Without a real picture there the decal is drawn with its vertex alpha alone, a full rectangle (mp_sm_vault package of 2026-11-27, coverage.py: 120 of
    897 decal materials: 30 colorMap pictures without alpha, 42 built-in colour pictures, 42 built-in masks, 6 built-in reveal maps) and that was not said."""
    t = f.get('materialType', '')
    if 'decal' not in t:
        return None
    if 'reveal' in t:
        slot, what = 'alphaRevealMap', 'reveal map'
    elif t.startswith('lit_decal_normal'):
        slot, what = 'cosinePowerMap', 'alphaMaskMap (GDT field cosinePowerMap)'
    else:
        slot, what = 'colorMap', 'colorMap alpha'
    img = f.get(slot, '')
    if not img or img.startswith('$'):
        return dict(source=what, slot=slot, image=img, picture=False, why='%s is %s' % (what, img or 'empty'))
    if img not in done:          # built in an earlier set / defined elsewhere: not known here, not flagged
        return dict(source=what, slot=slot, image=img, picture=None, why='picture made elsewhere')
    if slot == 'colorMap' and not done[img]:
        return dict(source=what, slot=slot, image=img, picture=False, why='the colour picture %s has no see-through pixels' % img)
    return dict(source=what, slot=slot, image=img, picture=True, why='')


def default_image(material_type, field):
    """The image a field falls back to when its picture could not be built."""
    c = TECH_BUILTINS.get((material_type, field)) or FIELD_BUILTINS.get(field)
    return max(c, key=c.get) if c else ''


def image_entry(name, sem, alpha, folder, uncompressed=False):
    e = dict.fromkeys(IMAGE_KEYS, '')
    diff = sem in ('diffuseMap', 'effectMap')
    e.update(arabicUnsafe='0', baseImage=f'texture_assets/{folder}/{name}.png', clampU='0', clampV='0', colorSRGB='0',
             compressionMethod=('compressed high color' if alpha else 'compressed no alpha') if diff else 'compressed', coreSemantic=planner.CORE.get(sem, ''),
             doNotResize='0', forceStreaming='0', fromAlpha='0', germanUnsafe='0', glossVarianceScale='1', himipStreaming='0', imageType='Texture', japaneseUnsafe='0',
             legallyApproved='0', matureContent='0', mipBase='1/1', mipMode='Average', mipNorm='0', noMipMaps='0', noPicMip='0', premulAlpha='0', semantic=sem,
             streamable='1', textureAtlasColumnCount='1', textureAtlasRowCount='1', type='image')
    if uncompressed:          # a lookup ramp (water rColorRamp, 128 x 1): Treyarch keeps theirs uncompressed (p7_mp_citadel refraction ramp)
        e['compressionMethod'] = 'uncompressed'
    return e


_IMG = {}


RESIZED_POW2 = '_resized_to_power_of_two.txt'          # (2026-12-08) one line per picture _image_job resized (written by the picture processes)


def _image_init(find, tex):
    """(in each picture process) where pictures are found and where they are written"""
    _IMG['find'], _IMG['tex'] = find, Path(tex)


def _image_job(item):
    """one picture to build -> (name, has it see-through pixels, error text or None)"""
    n, (recipe, params, p, sem) = item
    try:
        if recipe in ('color', 'color_rgb') and not params and str(p).lower().endswith('.png') and not os.environ.get('CWBO3_NO_PASSTHROUGH'):
            from PIL import Image
            with Image.open(p) as src:
                keep = None          # None: not a picture that can go through as it is
                if src.mode == 'RGB':
                    keep = False
                elif src.mode == 'RGBA' and recipe == 'color' and src.getchannel('A').getextrema()[0] < 255:
                    keep = True
                if ramps.needs(*src.size):          # (2026-12-06) a 1-pixel-tall water ramp: padded below, never linked as it is
                    keep = None
                if not (images.is_pow2(src.size[0]) and images.is_pow2(src.size[1])):          # (2026-12-08) resized below
                    keep = None
            if keep is not None:
                dst = _IMG['tex'] / f'{n}.png'
                try:
                    if os.path.lexists(dst):
                        os.remove(dst)
                    os.link(p, dst)
                except OSError:
                    shutil.copyfile(p, dst)
                return n, keep, None
        im = images.convert(recipe, params, p, _IMG['find'])
        if im is None:
            return n, None, 'a second source image was not exported'
        im = ramps.pad(im) or im          # (2026-12-06) Black Ops 3 refuses sides that are not multiples of 4: thin ramps get rows repeated
        p2 = images.to_pow2(im)          # (2026-12-08) and makes no mip maps for sides that are not powers of two: the picture is lost
        if p2 is not None:
            with open(_IMG['tex'] / RESIZED_POW2, 'a', encoding='utf8') as fh:
                fh.write('%s %dx%d -> %dx%d\n' % (n, im.size[0], im.size[1], p2.size[0], p2.size[1]))
            im = p2
        im.save(_IMG['tex'] / f'{n}.png')
        return n, im.mode == 'RGBA' and im.getchannel('A').getextrema()[0] < 255, None
    except Exception as e:   # noqa: BLE001 - reported per image
        return n, None, f'{type(e).__name__}: {e}'


def lod_lines(model_report, out, say, shown=40):
    """(2026-12-03) the models' LOD bias and CUT against Cold War's (models.py "LOD distances"): how many got LODBiasPercent from Cold War's LOD
    scale, EVERY model whose bias had to be clamped, EVERY model BO3 cuts nearer than Cold War (the first `shown` in the log, all of them in
    <out>/lod_cut_early.txt), and how many could not be checked (no Cold War LOD record; <out>/lod_not_checked.txt). -> the number cut early"""
    early = [r for r in model_report if any(fl.startswith(models.CUT_EARLY) for fl in r.get('flags') or [])]
    fixed = [r for r in model_report if any(fl.startswith(models.LOD_FLOOR_FIXED) for fl in r.get('flags') or [])]
    clamped = [(r.get('bo3') or r.get('name'), fl) for r in model_report for fl in r.get('flags') or [] if fl.startswith(models.LOD_BIAS_CLAMPED)]
    biased = sum(1 for r in model_report if r.get('lod_bias'))
    checked = sum(1 for r in model_report if r.get('cold_war_cut'))
    unknown = [r for r in model_report if r.get('lod_check')]
    f, g, h = Path(out) / 'lod_cut_early.txt', Path(out) / 'lod_not_checked.txt', Path(out) / 'lod_cut_fixed.txt'
    for old in (f, g, h, Path(out) / 'lod_distances_missing.txt'):          # from an earlier run of this set (the last one: the 7:09 pm design)
        if old.is_file():
            old.unlink()
    for n, fl in clamped:
        say('!! model %s: %s' % (n, fl))
    if fixed:          # (2026-12-05) Cold War's size floor / missing coarser levels, fixed with a stronger LODBiasPercent (models.py "LOD distances")
        lines = ['%s: %s' % (r.get('bo3') or r.get('name'), next(fl for fl in r['flags'] if fl.startswith(models.LOD_FLOOR_FIXED))[len(models.LOD_FLOOR_FIXED) + 2:]) for r in fixed]
        h.write_text("Models Black Ops 3 would cut nearer than Cold War, given a stronger LODBiasPercent so they reach Cold War's distance.\n"
                     "The bias moves every level of the model out by the same factor: more triangles are drawn far away.\n\n" + '\n'.join(lines) + '\n', encoding='utf8')
        fb = sorted(r.get('lod_floor_bias') or 0 for r in fixed)
        say("%d models BO3 would cut nearer than Cold War were given a stronger LODBiasPercent (median %s more, every level of each switches farther): "
            "listed in %s" % (len(fixed), models.bias_text(fb[len(fb) // 2]), h))
    if early:
        lines = ['%s: %s' % (r.get('bo3') or r.get('name'), next(fl for fl in r['flags'] if fl.startswith(models.CUT_EARLY))[len(models.CUT_EARLY) + 2:]) for r in early]
        f.write_text("Models Black Ops 3 cuts nearer than Cold War (Cold War's coarser levels not written, or its size floor)\n\n" + '\n'.join(lines) + '\n', encoding='utf8')
        say("!! %d MODELS ARE CUT NEARER THAN IN COLD WAR (Cold War's coarser levels not written, or Cold War's size floor, which BO3 has no field "
            'for):' % len(early))
        for ln in lines[:shown]:
            say('   !! ' + ln)
        if len(early) > shown:
            say('   !! ... and %d more: every one is in %s' % (len(early) - shown, f))
    if unknown:
        g.write_text("Models whose LOD cut could not be compared with Cold War's\n\n" + ''.join('%s: %s\n' % (r.get('bo3') or r.get('name'), r['lod_check']) for r in unknown), encoding='utf8')
        say("!! %d models could not be checked against Cold War's LOD distances (no Cold War LOD record): listed in %s" % (len(unknown), g))
    say('LOD: %d models checked against Cold War, %d given LODBiasPercent (%d of them to reach Cold War\'s cut, %d clamped), %d still cut nearer, %d not checked' % (
        checked, biased, len(fixed), len(clamped), len(early), len(unknown)))
    return len(early)


def loud_lines(report, failed):
    """log lines for what the materials lost (ALWAYS BE LOUD): pictures not found, pictures that could not be built, and authored Cold War pictures
    left out because no BO3 slot takes them (by semantic, with how many materials). Before 2026-11-28 the models part said none of this in the log:
    zm_game_show's 27 flicker materials without their lookup picture were only in material_report.json."""
    out = []
    miss = collections.Counter()
    who = collections.defaultdict(list)
    for r in report:
        for x in (r or {}).get('missing_images') or []:
            miss[x.split(' <- ', 1)[-1]] += 1
            who[x.split(' <- ', 1)[-1]].append(r['name'])
    if miss:
        out.append('!! %d materials have pictures that were NOT found (neither exported nor in the game files): their slots use the BO3 default: %s' % (
            len({n for v in who.values() for n in v}), ', '.join('%s (%d)' % (k, v) for k, v in miss.most_common(8)) + (' ...' if len(miss) > 8 else '')))
    if failed:
        out.append('!! %d pictures could NOT be converted (their slots use the BO3 default): %s' % (
            len(failed), '; '.join('%s: %s' % (k, str(v)[:80]) for k, v in list(failed.items())[:5]) + (' ...' if len(failed) > 5 else '')))
    lost = collections.Counter()
    # (2026-12-09, review of Nuketown's 3,099 materials) not lost, so not counted: the "reveal" picture of Cold War's impostor cards (techset
    # 4b433ddd3263182: it is the card's DEPTH picture, rightly unused, live-checked: no cut-out); detail colour on the types extras.py gives it
    # later (extras.BASES); the skirt break-up mask skirts.py uses. Said in the line so the count is not taken for the whole story.
    later = collections.Counter()
    extras_on = os.environ.get('CWBO3_EXTRAS', '').lower() not in ('0', 'off', 'no')
    skirts_on = os.environ.get('CWBO3_SKIRTS', '').lower() not in ('0', 'off', 'no')
    for r in report:
        seen = set()
        for f in (r or {}).get('flags') or []:
            f = str(f)
            for mo in re.finditer(r'LOST: ([A-Za-z0-9_]+(?: \(unk_semantic_0x[0-9A-F]+\))?)', f):
                seen.add(mo.group(1))
            if f.startswith('v2 authored textures without a BO3 slot:'):
                seen |= {x.strip() for x in re.split(r',(?![^(]*\))', f.split(':', 1)[1]) if x.strip()}
        for s in list(seen):
            if s == 'revealMap' and str((r or {}).get('techset') or '').lower() == '4b433ddd3263182':
                seen.discard(s)
                later['impostor-card depth pictures (not used, as in Cold War)'] += 1
            elif s.startswith('detailColorMap') and not s.startswith('detailColorMapSoftlight') and extras_on and (r or {}).get('type') in ('lit', 'lit_plus', 'lit_detail', 'lit_detail_plus'):
                seen.discard(s)
                later['detail colours the detail-colour step adds'] += 1
            elif s.startswith('skirtBreakUpMask') and skirts_on:
                seen.discard(s)
                later['skirt masks the skirts step uses'] += 1
        for s in seen:
            lost[s] += 1
    # (2026-12-19) Cold War's FFT sea, said in the log either way: Hijacked's test export went out as the flat sheet with the switch off and only
    # material_report.json said so
    fft_on = sorted({r['name'] for r in report if r and any(str(f).startswith('TEST (not seen in game): Cold War FFT ocean') for f in r.get('flags') or [])})
    fft_off = sorted({r['name'] for r in report if r and any(str(f).startswith('REVIEW: Cold War FFT ocean') for f in r.get('flags') or [])})
    if fft_on:
        out.append('!! TEST, not seen in game yet: Cold War\'s FFT sea -> cw_ocean_fft (4 baked wave cascades, see-through, sun glint) on %d material(s): %s' % (
            len(fft_on), ', '.join(fft_on)))
    waves_off = sorted({r['name'] for r in report if r and any(str(f).startswith('WAVES OFF: ') for f in r.get('flags') or [])})
    if waves_off:
        out.append('!! sea swell waves OFF on %d material(s): %s. Why: on BO3\'s water_shore they drew black stair-stepped rows on the sea (Hijacked, seen in '
                   'game 2026-12-20); the scrolling ripples stay. CWBO3_OCEAN_WAVES=on switches them back on' % (len(waves_off), ', '.join(waves_off)))
    if fft_off:
        out.append('!! Cold War\'s FFT sea NOT translated on %d material(s), kept as a flat glowing sheet (wrong): %s. Why: material_report.json '
                   '(switched off with CWBO3_OCEAN_FFT=off, or the type could not be built)' % (len(fft_off), ', '.join(fft_off)))
    if lost:
        out.append('!! authored Cold War pictures left out (no BO3 slot takes them; material_report.json flags say which): %s%s' % (
            ', '.join('%s %d' % (k, v) for k, v in lost.most_common(12)) + (' ...' if len(lost) > 12 else ''),
            ('   (not counted, they are not lost: %s)' % ', '.join('%d %s' % (v, k) for k, v in later.most_common())) if later else ''))
    return out


def run(folders, out, name, say=print, image_roots=(), world_rows=None, world_kind='world'):
    import time as _time
    _t = [_time.time()]

    def lap(what):          # how long each stage took: said, so a log shows where the time went
        _t[0] = _time.time()          # (the time of each stage is in the tracer's << lines; no second line for it)
        return
        _t[0] = _time.time()
    from . import trace
    trace.begin('listing the material description files', 'convert.run')
    texts = []
    for r in folders:
        for d, dirs, fs in os.walk(r):
            trace.item(len(texts), None, d)
            dirs[:] = [x for x in dirs if x != '_images']
            texts += [os.path.join(d, f) for f in fs if f.lower().endswith('.txt')]
    trace.end()
    trace.begin('reading %d material descriptions' % len(texts), 'convert.read_material + enrich')
    mats, seen = [], set()
    for k, t in enumerate(texts):
        trace.item(k + 1, len(texts), os.path.basename(t))
        m = enrich(read_material(t))
        if m['name'] and m['techset'] and m['images'] and m['name'] not in seen:
            seen.add(m['name'])
            mats.append(m)
    trace.end()
    lap('reading %d material descriptions' % len(mats))
    trace.begin('listing the exported pictures', 'convert.Finder')
    find, ext, jobs, entries, report, skipped = Finder(list(folders) + list(image_roots)), {}, {}, {}, [], 0
    trace.end()
    lap('listing the exported pictures (%d found)' % len(find.by))
    # A picture the game had not streamed in is not in the export (Greyhound: image_data_unavailable): it is taken from the game files instead
    # (gamepictures.py), before any material is planned, so the material gets it like any other picture.
    absent = {i for m in mats for s, i in (m.get('images') or {}).items() if i and not str(i).startswith('$') and s != 'thermalHeatmap' and find(i) is None}
    if absent:
        from . import gamepictures
        got, _why, line = gamepictures.fetch(absent, Path(str(out) + '_pictures_from_game_files'), say)
        find.by.update({n.lower(): p for n, p in got.items()})
        if line:
            say(line)
    sem_of, names, planned = {}, set(), []
    trace.begin('choosing a Black Ops 3 material type for %d materials' % len(mats), 'convert.plan')
    for k_m, m in enumerate(mats):
        trace.item(k_m + 1, len(mats), m.get('name') or '')
        short_name = bo3_material_name(m['name'])
        if short_name in PROTECTED:
            skipped += 1
            report.append(dict(name=m['name'], status='protected', flags=['set by hand; left alone']))
            continue
        try:
            q = plan(m)
        except Exception as e:          # one material that cannot be planned must not stop the export: it is reported and said
            import traceback
            where = traceback.extract_tb(e.__traceback__)[-1]
            why = '%s: %s (%s line %d)' % (type(e).__name__, e, Path(where.filename).name, where.lineno)
            report.append(dict(name=m['name'], status='failed', flags=['the material planner failed on this material: ' + why]))
            print('!! MATERIAL NOT CONVERTED: %s: %s' % (m['name'], why), flush=True)
            continue
        if q.get('status') not in ('exact', 'approx'):
            report.append(dict(name=m['name'], status=q.get('status'), flags=q.get('flags')))
            continue
        if short_name in names:
            report.append(dict(name=m['name'], status='duplicate_name', flags=['another material already has this BO3 name']))
            continue
        names.add(short_name)
        planned.append((len(report), m, q, short_name))
        report.append(None)          # filled below, once the decal layers are known
    trace.end()
    # (2026-11-28) the decal layer of every decal material, read once from the game files (decallayers.py); Greyhound's text does not carry it
    decal_names = sorted({m['name'] for _, m, q, _ in planned if 'decal' in q['bo3_techset']})
    if decal_names:
        from . import decallayers
        try:
            layers, _why, line = decallayers.fetch(decal_names, Path(str(out) + '_decal_layers'))
        except Exception as e:          # noqa: BLE001 - the layer is a nicety: it never stops the export, and it is said
            layers, line = {}, '!! decal layer (layerSortDecal) NOT written on %d decal materials: %s: %s' % (len(decal_names), type(e).__name__, e)
        for _, m, q, _ in planned:
            if m['name'] in layers:
                q['decal_layer'] = layers[m['name']]
        if line:
            say(line)
    no_mask = [(m['name'], m['techset']) for _, m, q, _ in planned if (q.get('decal_write') or {}).get('status') == 'techset not in the write-mask table']
    if no_mask:          # (2026-11-28) planner fix (d): these keep the type chosen by their inputs
        say('!! %d decal materials (%d techsets) are not in the decal write-mask table (rules/cw_decal_writes.json): their type is chosen by the inputs only' % (
            len(no_mask), len({t for _, t in no_mask})))
    by_bo3 = {}
    for k_r, m, q, short_name in planned:
        f, missing = material_fields(q, find, jobs, sem_of)
        entries[short_name] = f
        report[k_r] = by_bo3[short_name] = dict(
            name=m['name'], bo3=short_name, type=q['bo3_techset'], status=q['status'], missing_images=missing, flags=q['flags'], notes=q.get('notes') or [],
            techset=m['techset'], techset_knowledge=q.get('techset_knowledge'), two_sided=q.get('two_sided'), database=m.get('database'), tint_constant=q.get('tint_constant'),
            tint_mode_source=q.get('tint_mode_source'), tint_assumed_multiply=bool(q.get('tint_assumed_multiply')),
            settings={k: v for k, v in q['constants'].items() if not k.startswith('_')},
            bake=[[b.get('recipe'), b.get('tint'), b.get('weight')] for b in q.get('bake') or []], decal_layer=q.get('decal_layer'), decal_write=q.get('decal_write'))
    lap('choosing a Black Ops 3 material type for %d materials' % len(mats))
    out = Path(out)
    (out / 'source_data').mkdir(parents=True, exist_ok=True)
    tex = out / 'texture_assets' / name
    tex.mkdir(parents=True, exist_ok=True)
    done, failed = {}, {}

    if (tex / RESIZED_POW2).is_file():
        (tex / RESIZED_POW2).unlink()
    # (2026-12-16, export speed) BY DEFAULT the pictures are converted by THREADS in this process (below). Measured on Amerika's 763 world
    # pictures, the same output byte for byte (research\\export_speed_20261216\\worker_memory): threads 48 / 42 / 51 s against 4 worker
    # processes 68 / 44 / 82 s, alternated with Cold War running; each worker process re-imports the exporter and reserved 780 MB (numpy's
    # maths library, a buffer per core) - what the old free-memory rule guarded (2026-12-11, a user's Satellite export: "MemoryError" with 12
    # workers beside Cold War). A number in CWBO3_IMAGE_JOBS still runs that many worker processes, each with one maths thread.
    want = os.environ.get('CWBO3_IMAGE_JOBS')
    n_proc = int(want) if want and want.isdigit() else 1
    n_threads = min(8, os.cpu_count() or 2)
    results = None
    trace.begin('converting %d pictures into the Black Ops 3 form (%s)' % (
        len(jobs), '%d worker processes' % n_proc if n_proc > 1 and len(jobs) >= 32 else '%d threads' % n_threads), 'convert._image_job')
    order = list(jobs)
    if n_proc > 1 and len(jobs) >= 32:
        blas = os.environ.get('OPENBLAS_NUM_THREADS')
        os.environ['OPENBLAS_NUM_THREADS'] = '1'          # the workers inherit it: 41 MB reserved each instead of 780 (same pictures)
        try:
            from concurrent.futures import ProcessPoolExecutor
            with ProcessPoolExecutor(max_workers=n_proc, initializer=_image_init, initargs=(find, str(tex))) as ex:
                results = []
                for k, r in enumerate(ex.map(_image_job, jobs.items(), chunksize=8)):
                    results.append(r)
                    trace.item(k + 1, len(order), '%s (%s)' % (order[k], jobs[order[k]][0]))
        except Exception as e:   # noqa: BLE001 - no process could be started: the same work in threads, and said
            print('!! the pictures could not be converted in worker processes (%s: %s): using threads in this process' % (type(e).__name__, e), flush=True)
            results = None
        finally:
            if blas is None:
                os.environ.pop('OPENBLAS_NUM_THREADS', None)
            else:
                os.environ['OPENBLAS_NUM_THREADS'] = blas
    if results is None:
        _image_init(find, str(tex))
        with ThreadPoolExecutor(max_workers=n_threads) as ex:
            results = []
            for k, r in enumerate(ex.map(_image_job, jobs.items())):
                results.append(r)
                trace.item(k + 1, len(order), '%s (%s)' % (order[k], jobs[order[k]][0]))
    trace.end()
    for n, alpha, err in results:
        if err:
            failed[n] = err
        else:
            done[n] = alpha
    lap('converting %d pictures' % len(jobs))
    rz = tex / RESIZED_POW2
    if rz.is_file():          # (2026-12-08) said, then taken out of the picture folder
        lines = [x for x in rz.read_text(encoding='utf8').splitlines() if x.strip()]
        rz.unlink()
        say('%d pictures were not a power of two on each side (Black Ops 3 makes no mip maps for them and drops them): resized to the nearest one: %s%s' % (
            len(lines), '; '.join(lines[:12]), ' ...' if len(lines) > 12 else ''))
    for f in entries.values():      # an image that could not be built falls back to the type's default
        for k in [k for k, v in f.items() if v in failed]:
            c = TECH_BUILTINS.get((f['materialType'], k)) or FIELD_BUILTINS.get(k)
            f[k] = max(c, key=c.get) if c else ''
    glow_cards(entries, done, tex, jobs, by_bo3, say)          # see-through sign glow cards (2026-12-04): needs the built pictures
    vertex_only = 0
    for n_e, f in entries.items():
        cov = decal_coverage(f, done)
        if cov is None:
            continue
        r = by_bo3.get(n_e)
        if r is None:
            continue
        r['coverage'] = cov
        if cov['picture'] is False:
            vertex_only += 1
            r['flags'] = list(r['flags'] or []) + [COVERAGE_FLAG + ' (%s)' % cov['why']]
            if r['status'] == 'exact':
                r['status'] = 'approx'
    if vertex_only:
        say('!! %d decal materials have no coverage picture: they are drawn with coverage from vertex alpha only (flag "%s" in material_report.json)' % (vertex_only, COVERAGE_FLAG))
    body =''.join('\t"%s" ( "image.gdf" )\n\t{\n%s\t}\n' % (n, ''.join(f'\t\t"{k}" "{v}"\n' for k, v in image_entry(n, jobs[n][3], a, name, bool((jobs[n][1] or {}).get('uncompressed'))).items())) for n, a in done.items())
    body += ''.join('\t"%s" ( "material.gdf" )\n\t{\n%s\t}\n' % (n, ''.join(f'\t\t"{k}" "{v}"\n' for k, v in f.items())) for n, f in entries.items())
    # the models of the export (XMODEL_BIN / XMODEL_EXPORT levels), when it has any: xmodel entries with the LOD chain (models.py)
    def _pictures(m):          # picture slots of a material this GDT writes (the linker counts them per model level: models.MAX_TEX_SIZES)
        f = entries.get(m) or {}
        return sum(1 for k, v in f.items() if re.search(r'map\d*$', k.lower()) and isinstance(v, str) and v and not v.startswith('$'))          # colorMap, colorMap02 ...
    model_body, model_report = models.run(folders, out, name, bo3_material_name, set(entries) | PROTECTED, lambda n: short(safe(n)), _pictures)
    for r in model_report:          # never silent: a model that lost detail levels to the linker's limit is said here
        for fl in r.get('flags') or []:
            if fl.startswith('TEX SIZES'):
                say('!! model %s: %s' % (r.get('bo3') or r.get('name'), fl))
    lod_lines(model_report, out, say)
    body += model_body
    lap('writing %d models' % len(model_report))
    (out / 'source_data' / f'{name}.gdt').write_text('{\n' + body + '}\n', encoding='utf8', newline='\n')
    written = [r for r in model_report if r['status'] == 'written']
    # world pieces (world.py) are not gallery items: they stand at the map origin in a prefab of their own, which puts the world back together
    world_names = {short(safe(r['model'])) for r in (world_rows or [])}
    gallery_map = gallery.write(out, name, [(r['bo3'], r.get('bounds')) for r in written if r['bo3'] not in world_names])          # one prefab that places every model once
    world_map = None
    if world_rows:
        from . import world as world_mod
        ok = {r['bo3'] for r in written}
        world_map = world_mod.prefab(out, name, [r for r in world_rows if short(safe(r['model'])) in ok], lambda n: short(safe(n)), world_kind)
    res = dict(materials=len(entries), images=len(done), image_failures=failed, protected=skipped, status=dict(collections.Counter(r['status'] for r in report)),
               review=sum(any(x.startswith(('REVIEW', 'LOST', 'v2 authored')) for x in r.get('flags') or []) for r in report),
               material_database=dict(used=len(material_db()) > 0, found=sum(1 for r in report if (r.get('database') or {}).get('name')),
                                      class_and_tint_from_the_techset=sum(1 for r in report if (r.get('database') or {}).get('from_techset')),
                                      not_found=[r['name'] for r in report if 'bo3' in r and not r.get('database')][:200],
                                      note='a material not found is planned from the exported text alone: fewer settings, tint mode assumed'),
               report=report,
               models=len(written), model_levels=sum(r['levels'] for r in written), models_to_review=sum(bool(r['flags']) for r in model_report), model_report=model_report,
               gallery_prefab=None if gallery_map is None else str(gallery_map.relative_to(out)),
               world_prefab=None if world_map is None else str(world_map.relative_to(out)), world_pieces=len(world_names),
               decals_vertex_alpha_only=vertex_only, decals_with_layer=sum(1 for f in entries.values() if 'layerSortDecal' in f))
    (out / 'material_report.json').write_text(json.dumps(res, indent=1), encoding='utf8')
    for line in loud_lines(report, failed):          # (2026-11-28) what the materials lost, in the log, not only in material_report.json
        say(line)
    say(f"{len(entries)} materials, {len(done)} images, {len(failed)} image failures, {res['review']} materials to review, "
        f"{vertex_only} decals with coverage from vertex alpha only, "
        f"{len(written)} models with {res['model_levels']} levels ({res['models_to_review']} to review) -> {out}")
    return res
