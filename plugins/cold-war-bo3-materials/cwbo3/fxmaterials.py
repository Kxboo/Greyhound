"""The materials the effects of a Cold War map draw with -> Black Ops 3 effect materials, and the effect files rewritten to name them.

Input is what the Map Kit saved with the map (cache source/fx_effects): materials.json (per material: shader set hash, its numbers, the
pictures it binds; the colour ramps whole), material_images/ (the pictures as PNG) and material_images.json {picture hash: name}.

Rules (found on zm_silver, where they were checked in game; none of them names a map):
  * the shader set decides the family of the Black Ops 3 material type (SHADER_SET: culled or not, cloud, distortion, decal). A set not in
    the table is taken as the plain family and SAID in the report.
  * whether the material glows is the material's own: it glows when it binds a colour ramp, or a real picture (not the engine's
    placeholder) in its mask slot. This agrees with 201 of the 206 materials of the checked zm_silver port.
  * a sprite drawn by a cloud element uses the cloud type of the same family; a decal uses the impact-decal type.
  * Cold War draws its bright sprites from a mask picture looked up in a colour ramp, added to the screen. Black Ops 3 has no ramp stage,
    so the look-up is done here: the result is a colour picture with a real alpha (REBUILT below), drawn blended.
    (Correction 2026-11-27: BO3 DOES have an added effect type, effect_lit_emissive_add - techsetdefs_stable/effect/effect_lit_emissive_add
    .techsetdef, ps_emissive_add, scaleRGB -> hdrScale; used with scaleRGB 128 / 512 in source_data/ieu_beam_glow.gdt. Whether the added
    sprites look closer to Cold War as _add than rebuilt + blend was never compared in game; the blend route is kept until it is.)
  * scaleRGB is read only by the emissive effect types (takes_scale); on effect_lit_blend / cloud_lit_blend / distortion none is written.
  * in the emissive effect types alphaRevealMap is bound as the "Emissive Mask" (effect_lit_emissive_blend.techsetdef: emissiveMap =
    <alphaRevealMap, $white_reveal>); effect_lit_blend binds no alphaRevealMap at all.
  * brightness (scaleRGB): Cold War states it as stops on the material and on each element; the two engines are many stops apart and the
    values that looked right in game on zm_silver were set by eye per effect family, so no formula of Cold War's numbers gives them (the
    same ramp sits at 128 in one effect and 8 in another; picture brightness does not predict them either). Cold War's pictures, ramps and
    materials are the game's own assets, shared by every map, so the checked values are shipped as a table (rules/cw_fx_brightness.json,
    made by tools/build_fx_brightness.py) and looked up in this order: the same material -> the same picture with the same ramp -> the
    same picture -> the same ramp -> the rule for its kind with Cold War's material and element stops -> its kind. What came from the
    last two is a rule, not a checked value, and is SAID in the report (zm_silver, scored as if never seen: 136 of 218 by the whole
    order, 114 of 218 by the rule alone; the material itself: all of them).
  * the reveal mask slots are Black Ops 3's alphaRevealMap; the one number of the distortion shader set is distortionScaleX/Y at 0.4 of
    Cold War's (20 -> 8, 40 -> 16 on the checked port).
  * pictures: an atlas clamps and mips by alpha; a picture whose colour is brighter than its alpha is a straight-alpha source (premulAlpha 1).
"""
import base64
import collections
import json
import math
import re
import shutil
import struct
from pathlib import Path

M60 = (1 << 60) - 1
PACK, GRAD_HDR, REVEAL, WHITE = 'A0AB1041', 'C0838455', '34614347', '0A301628'
DISTORTION_SET = '7b4c003f3faecf8'
# shader sets whose lit pass remaps the picture by levelsControls at constant block 3 row 4 (Converter._levels); only a layout checked in the shader is listed
LEVELS_SETS = {int('a697ec498b19a1d', 16)}
SHADER_SET = {          # Cold War shader set -> Black Ops 3 material type
    '161530fa8d89f2a': 'effect_lit_emissive_blend_nocull', '5b544de6ff8a188': 'effect_lit_emissive_blend', '7c7d0c528676b34': 'effect_cloud_lit_blend',
    'a697ec498b19a1d': 'effect_lit_blend', 'afd0aed625c2e23': 'effect_cloud_lit_emissive_blend', 'e80f32123881f1d': 'effect_lit_emissive_blend',
    '1d64c07657aee4b6': 'effect_lit_emissive_blend', '26d7fb2c9fe65ae2': 'effect_lit_emissive_blend', '2c542427a4b92098': 'effect_cloud_lit_emissive_blend',
    '2d480d76707fb0ec': 'effect_lit_blend_nocull', '3020b6c08a0f6d58': 'effect_lit_emissive_blend_nocull', '3036d5d4b48632f1': 'effect_lit_emissive_blend_nocull',
    '308d699ec94198be': 'effect_lit_emissive_blend_nocull', '3eb23fc4a4110c95': 'lit_weapon_impact', '3ef35fe156e86bf1': 'effect_lit_blend_nocull',
    '47b4c003f3faecf8': 'effect_distortion', '496d7426f305384f': 'effect_lit_emissive_blend', '637ebc70937bb55d': 'effect_lit_emissive_blend',
    '65a63bc4dc333ad0': 'effect_lit_emissive_blend_nocull', '7284f374de8fdce4': 'effect_cloud_lit_emissive_blend', '776425398e9073c8': 'effect_cloud_lit_blend',
    '785264eef874a4e8': 'effect_lit_emissive_blend', '7ba89833f6fb0c97': 'effect_lit_emissive_blend',
}
SHADER_SET = {int(k, 16) & M60: v for k, v in SHADER_SET.items()}
BRIGHT = dict(ramp='128', glow='64', lit='32')          # last resort when the shipped table is missing
# LIGHT PICTURES (2026-12-04, confirmed in game on mp_miami by the user: "that glow fix worked", vehicle head / tail lights). A light, glow,
# fire, spark or flare picture drawn with a lit type (effect_lit_blend: lit by the scene) goes dark at night. Treyarch draws these families
# with the emissive types at scaleRGB 8 (fx_light_headlight_generic: gfx_light_phosphorous_em 8; fire_candle / spark_blink _em 8). Smoke,
# rain, fog, dust and the like stay lit. Miami's 7: fxt_light_glow_square, fxt9_lf_artifact_14, fxt8_light_ray_cone, fxt_fire_flicker_base,
# fxt_fire_flame_base, fxt_spark_single (x2). CWBO3_LIGHT_PICTURES=off turns the rule off.
LIGHT_PICTURE = re.compile(r'(^|_)(light|glow|fire|flame|spark|flare|lf|ember|blink|bulb|neon)(_|\d|$)', re.I)
# Cold War spells smoke "smk" (Miami test: fxt8_smk_sm_thick_bulb_anim, fxt_smk_puff_light_varied would have glowed): smoke words stay lit
NOT_LIGHT_PICTURE = re.compile(r'smoke|smk|puff|vapou?r|exhaust|rain|fog|mist|dust|steam|cloud|water|splash|debris|ash|leaf|snow|sand|dirt|blood', re.I)
LIGHT_PICTURE_SCALE = '8'


def light_picture(pic):
    """a picture that gives light (see LIGHT_PICTURE): drawn emissive, never lit by the scene"""
    import os
    if os.environ.get('CWBO3_LIGHT_PICTURES', '').lower() == 'off':
        return False
    return bool(pic) and bool(LIGHT_PICTURE.search(pic)) and not NOT_LIGHT_PICTURE.search(pic)
BRIGHTNESS_FILE = Path(__file__).resolve().parents[1] / 'rules' / 'cw_fx_brightness.json'
CHECKED_TIERS = ('material', 'variant', 'picture+ramp', 'picture', 'ramp')
DISTORTION = 0.4
STUBS = ('$',)
SPRITES = ('billboardSprite', 'orientedSprite', 'rotatedSprite', 'tail', 'line', 'trail', 'cloud', 'decal')
VISUALS = SPRITES + ('model', 'runner', 'lensFlare')


def _pow2(v):
    return v > 1.0 and math.isfinite(v) and abs(math.log2(v) - round(math.log2(v))) < 1e-6


def _blocks(m):
    raw = base64.b64decode(m.get('constants') or '')
    return [[struct.unpack_from('<4f', raw, b * 256 + r * 16) for r in range(16)] for b in range(len(raw) // 256)]


def _ramp(img):
    """a colour ramp saved whole -> (256 sRGB colours, peak in linear light), or None"""
    import numpy as np
    raw = base64.b64decode(img.get('data') or '')
    w, h, f = int(img.get('width') or 0), int(img.get('height') or 0), int(img.get('format') or 0)
    if not raw or w < 2 or h < 1:
        return None
    if f == 10 and len(raw) >= w * h * 8:
        a = np.frombuffer(raw[:w * h * 8], dtype='<f2').astype(np.float32).reshape(h, w, 4)
    elif f == 28 and len(raw) >= w * h * 4:
        a = np.frombuffer(raw[:w * h * 4], dtype=np.uint8).reshape(h, w, 4).astype(np.float32) / 255.0
    else:
        return None
    rgb = np.nan_to_num(a[0, :, :3], nan=0.0, posinf=65504.0, neginf=0.0)
    peak = float(rgb.max()) or 1.0
    c = np.clip(rgb / peak, 0, 1)
    s = np.where(c <= 0.0031308, c * 12.92, 1.055 * c ** (1 / 2.4) - 0.055)
    lut = np.rint(s * 255).astype(np.uint8)
    if w != 256:
        lut = lut[np.minimum(np.arange(256) * w // 256, w - 1)]
    return lut, peak


def h60(h):
    return '%x' % (int(h, 16) & M60) if h else None


def takes_scale(shader):
    """does this Black Ops 3 effect type read scaleRGB at all?
    Evidence: BO3 share/raw/techsetdefs_stable/effect/*.techsetdef - scaleRGB reaches the shader only through 'float1( "hdrScale" ) { x = <scaleRGB> }',
    which 19 effect techsets have: every *_emissive_* blend / scroll / add type and lensflare. effect_lit_blend(_nocull/_outdoor/_planeclip),
    effect_cloud_lit_blend*, effect_distortion, geotrail_lit_blend and effect_cloud_emissive_add* have no <scaleRGB> (nor does effect_base or
    effect_cloud_base they include): on those types scaleRGB in the GDT is never read. Stock: the 3 Treyarch fx materials of zm_giant / mp_combine
    that ship as GDT (gfx_fire_inferno_tall_1_anim_em 256, gfx_smk_billow_sm_anim_em 256, gfx_smk_billow_thick_anim_em 32) are all emissive."""
    return 'emissive' in shader and not shader.startswith('effect_cloud_emissive_add')


def family(shader):
    """a Black Ops 3 effect material type -> the brightness family (emissive or not, cloud or not, distortion)"""
    if 'distortion' in shader:
        return 'distortion'
    return ('cloud_' if 'cloud' in shader else '') + ('emis' if 'emissive' in shader else 'lit')


def brightness_keys(mat_hash, cols, rows, picture, ramp, fam, intensity, el_stops, variant=''):
    """the keys, in look-up order, one material's brightness is found under (the same ones tools/build_fx_brightness.py learns)"""
    st = sorted(el_stops)
    stop = ('%g' % st[0]) if len(st) == 1 else 'mixed' if st else '-'
    kind = '%s|%s' % (fam, 'ramp' if ramp else 'noramp')
    return [('material', '%s_%dx%d%s' % (h60(mat_hash), cols, rows, variant)), ('material', h60(mat_hash) + variant), ('material', h60(mat_hash)),
            ('picture+ramp', '%s|%s' % (h60(picture), h60(ramp))) if picture and ramp else None,
            ('picture', h60(picture)) if picture else None, ('ramp', h60(ramp)) if ramp else None,
            ('kind+stops', '%s|%s|%s' % (kind, '%g' % intensity if intensity else '-', stop)), ('kind+elstops', '%s|%s' % (kind, stop)), ('kind', kind)]


FX_PICTURE_CAP = 2048          # longest side; Treyarch's 8x8 flipbooks are 2048 (256 px per frame)


def cap_pictures(tex_dir, cap=FX_PICTURE_CAP):
    """halves every effect picture whose longest side is over cap until it fits; returns the file names changed. Effect pictures are
    resident (never streamed): 20 sheets of 4096 on Miami were 263 MB of the 1,441 MB that ran BO3 out of memory (2026-12-03)."""
    import struct
    from PIL import Image
    Image.MAX_IMAGE_PIXELS = None
    out = []
    for f in sorted(Path(tex_dir).glob('*.png')) if Path(tex_dir).is_dir() else []:
        with open(f, 'rb') as fh:
            head = fh.read(24)
        if head[:4] != bytes([0x89]) + b'PNG':
            continue
        w, h = struct.unpack('>II', head[16:24])
        k = 1
        while max(w, h) // k > cap:
            k *= 2
        if k > 1:
            with Image.open(f) as im:
                im.load()
                im.resize((w // k, h // k), Image.LANCZOS).save(f)
            out.append('%s %dx%d -> %dx%d' % (f.name, w, h, w // k, h // k))
    return out


BO3_BRIGHTNESS_FILE = Path(__file__).resolve().parents[1] / 'rules' / 'bo3_fx_picture_brightness.json'
# 2026-12-02, Miami ("flares so bright from far away and close"): against Treyarch's own effects that draw the SAME picture (66 of 129 emissive
# materials), the values of the zm_silver-learned table were 2 stops brighter at the median and up to 10 stops (sparks 8192 / 2048 where Treyarch
# draws fxt_spark_blink_anim and fxt8_spark_rndhit_* at 8). Rule since then: a picture Treyarch draws takes Treyarch's usual value for it
# (tools/build_bo3_fx_brightness.py); every other emissive effect material comes down by that measured median gap, never below the BO3 default 8.
TREYARCH_GAP_STOPS = 2.0
BO3_DEFAULT_SCALE = 8.0


def picture_key(name):
    """a picture or a Treyarch effect material name -> the name both share: fxt8_spark_rndhit_core_hdr and gfx8_spark_rndhit_core_em_i16 ->
    spark_rndhit_core (prefix gfx/fxt + generation, _em, _i<N> and the render-variant words dropped)"""
    s = re.sub(r'^(gfx|fxt)[0-9]*_', '', (name or '').lower())
    s = re.sub(r'_(em|emissive)(_|$)', r'\2', s)
    for suf in ('_nocull', '_pb', '_hdr', '_add', '_blend', '_lit', '_outdoor', '_ndl', '_ndn'):
        s = s.replace(suf, '')
    return re.sub(r'_i\d+', '', s).strip('_')


class Bo3Brightness:
    """Treyarch's usual scaleRGB per effect picture (rules/bo3_fx_picture_brightness.json); empty when the file is missing (SAID by the caller)"""
    def __init__(self, path=BO3_BRIGHTNESS_FILE):
        try:
            self.pictures = json.loads(Path(path).read_text(encoding='utf8'))['pictures']
        except (OSError, ValueError, KeyError):
            self.pictures = None

    def family(self, k, least=50):
        """Treyarch's usual value over every picture of the same first word (spark_*, fire_*, light_*), when that family has >= least uses
        (2026-12-02: every Treyarch spark picture is drawn at 8 by most of its uses; Cold War's spark_round / spark_streak_* have no
        same-named Treyarch picture) -> (value, uses) or None"""
        head = k.split('_')[0] if k else ''
        c = collections.Counter()
        for name, t in (self.pictures or {}).items():
            if head and name.split('_')[0] == head:
                for v, n in t['values'].items():
                    c[float(v)] += n
        if not c or sum(c.values()) < least:
            return None
        v = max(c.items(), key=lambda kv: (kv[1], -kv[0]))[0]
        return v, sum(c.values())

    def adjust(self, picture, v):
        """(scaleRGB from the Cold War table) -> (Treyarch-grounded scaleRGB, how)"""
        if not v or self.pictures is None:
            return v, None
        old = float(v)
        k = picture_key(picture) if picture else ''
        k = re.sub(r'_pack$', '', k)          # Cold War's packed pictures (fxt9_*_pack) are the same picture kind
        t = self.pictures.get(k)
        if t:
            return '%g' % float(t['usual']), 'Treyarch draws this picture at %g (%d uses); was %g' % (float(t['usual']), sum(t['values'].values()), old)
        fam = self.family(k)
        if fam:
            return '%g' % fam[0], 'Treyarch draws its "%s" pictures at %g (%d uses); was %g' % (k.split('_')[0], fam[0], fam[1], old)
        new = old if old <= BO3_DEFAULT_SCALE else max(old / 2.0 ** TREYARCH_GAP_STOPS, BO3_DEFAULT_SCALE)
        return '%g' % new, ('%g stops down (median gap to Treyarch); was %g' % (TREYARCH_GAP_STOPS, old) if new != old else None)


class Brightness:
    """the shipped table: {tier: {key: scaleRGB or null}}; null = the checked port writes no scaleRGB"""
    def __init__(self, path=BRIGHTNESS_FILE):
        try:
            doc = json.loads(Path(path).read_text(encoding='utf8'))
            self.tiers, self.source, self.types = doc['tiers'], doc.get('source', '?'), doc.get('types') or {}
        except (OSError, ValueError, KeyError):
            self.tiers, self.source, self.types = None, None, {}

    def lookup(self, keys):
        """-> (value or None, tier) ; tier None when the table is missing"""
        if self.tiers is None:
            return None, None
        for k in keys:
            if k and k[1] in self.tiers.get(k[0], {}):
                return self.tiers[k[0]][k[1]], k[0]
        return None, 'none'


def intensity_slots(mats, blocks):
    """per shader set: the register and channel that holds the brightness (a power of two). The slot most materials of the set fill with one."""
    votes = collections.defaultdict(collections.Counter)
    for m in mats:
        for blk in blocks[m['hash']]:
            for r, v in enumerate(blk):
                for c in range(4):
                    if _pow2(v[c]):
                        votes[m['techset']][(r, c)] += 1
    return {ts: max(v, key=lambda s: (v[s], -s[0], -s[1])) for ts, v in votes.items() if v}


class Converter:
    def __init__(self, eff_dir, out, name, say=print):
        self.eff, self.out, self.name, self.say = Path(eff_dir), Path(out), name, say
        doc = json.loads((self.eff / 'materials.json').read_text(encoding='utf8'))
        self.mats = doc.get('materials') or []
        self.by = {int(m['hash'], 16) & M60: m for m in self.mats}
        self.blocks = {m['hash']: _blocks(m) for m in self.mats}
        self.slots = intensity_slots(self.mats, self.blocks)
        try:
            self.pics = {int(h, 16) & M60: n for h, n in json.loads((self.eff / 'material_images.json').read_text(encoding='utf8')).items()}
        except (OSError, ValueError):
            self.pics = {}
        self.img_src = self.eff / 'material_images'
        self.stops = collections.defaultdict(collections.Counter)          # material -> the stops of the elements that draw it
        for f in self.eff.rglob('*.bocwfx'):
            for el in re.split(r'(?m)^element \d+ \{', f.read_text(encoding='utf8', errors='replace'))[1:]:
                st = re.search(r'(?m)^\thdrIntensityStops ([-\d.]+);', el)
                vis = re.search(r'\tvisuals\s*\{(.*?)\}', el, re.S)
                for n in re.findall(r'"material_([0-9a-fA-F]+)"', vis.group(1) if vis else ''):
                    self.stops[int(n, 16) & M60][float(st.group(1)) if st else 0.0] += 1
        self.tex = self.out / 'bo3' / 'texture_assets' / 'cold_war' / name / 'fx'
        self.images, self.materials, self.records = {}, {}, {}
        self.guessed, self.no_picture, self.unknown, self.rebuilt = set(), set(), set(), 0
        self.ramps, self.premul = {}, {}
        self.bright, self.bright_tiers = Brightness(), collections.Counter()
        self.bo3_bright, self.bo3_bright_changes = Bo3Brightness(), []          # Treyarch's values per picture (2026-12-02)
        self.lights_set, self.light_mismatch, self.variants = 0, 0, 0
        self.emptied = set()          # material names an effect file had that are not in the package: their slots were emptied
        cdir = self.eff.parent / 'light_cookies'          # the Map Kit saves the cookies of world lights and effect lights there
        self.cookie_pictures = {f.stem: f for f in cdir.glob('*.png')} if cdir.is_dir() else {}
        self.cookies_made, self.cookies_used, self.cookies_missing = {}, collections.Counter(), set()
        self.zfeather = collections.defaultdict(list)          # Cold War material -> zFeather of every element that draws it
        self.levels_written = {}          # Cold War material -> BO3 levels fields written (_levels)

    def scan(self, text):
        """before any material is made: the depth feather of each element, per material it draws"""
        for block in re.split(r'(?m)(?=^\{\s*$)', text)[1:]:
            z = re.search(r'(?m)^	zFeather ([-\d.]+);', block)
            if not z:
                continue
            for tok in re.findall(r'material_([0-9a-fA-F]+)"', block):
                self.zfeather[int(tok, 16) & M60].append(float(z.group(1)))

    # -- pictures
    def _pic(self, img):
        n = self.pics.get(int(img['hash'], 16) & M60) if img and img.get('hash') else None
        return n if n and (self.img_src / (n + '.png')).is_file() else None

    def _image(self, file_stem, src, cols, rows, semantic, clamp=False):
        """one image definition for a picture file (copied or written into the package once)"""
        name = 'cw_fx_%s_%dx%d%s' % (file_stem, cols, rows, '' if semantic == 'effectMap' else '_' + semantic.lower()[:6])
        if name not in self.images:
            self.tex.mkdir(parents=True, exist_ok=True)
            dst = self.tex / (file_stem + '.png')
            if src is not None and not dst.is_file():
                shutil.copyfile(src, dst)
            data = semantic == 'revealMap'
            atlas = cols * rows > 1
            clamp = clamp or atlas
            p = dict(baseImage='texture_assets\\\\cold_war\\\\%s\\\\fx\\\\%s.png' % (self.name, file_stem), imageType='Texture', semantic=semantic,
                     compressionMethod='compressed' if data else 'compressed high color', noMipMaps='0', streamable='0', clampU=str(int(clamp)), clampV=str(int(clamp)),
                     type='image', textureAtlasColumnCount=str(cols), textureAtlasRowCount=str(rows), coreSemantic='Linear1ch' if data else 'sRGB3chAlpha',
                     mipMode='Alpha' if atlas else 'Average')
            if not data:
                pm = self._premul(self.tex / (file_stem + '.png'))
                if pm is not None:
                    p['premulAlpha'] = pm
            self.images[name] = p
        return name

    def _premul(self, path):
        """'1' when the picture is a straight-alpha source (its colour is brighter than its alpha), '0' when not, None when it cannot be told"""
        if path not in self.premul:
            import numpy as np
            from PIL import Image
            v = None
            try:
                with Image.open(path) as f:
                    f.thumbnail((128, 128))
                    a = np.asarray(f.convert('RGBA'), dtype=np.int16)
                sel = a[..., 3] < 250
                if sel.sum() >= 50:
                    v = '1' if float((a[..., :3].max(axis=2)[sel] > a[..., 3][sel] + 8).mean()) > 0.05 else '0'
            except Exception:          # noqa: BLE001 - an unreadable picture is left without the key
                v = None
            self.premul[path] = v
        return self.premul[path]

    def _rebuild(self, m, pic, ramp, has_reveal):
        """Cold War's mask + colour ramp, looked up here -> file stem of an RGBA picture, or None when the picture already has a real alpha"""
        import numpy as np
        from PIL import Image
        stem = '%s_rgba_%s' % (pic, m['hash']) if ramp is not None else pic + '_rgba'
        dst = self.tex / (stem + '.png')
        key = ('rebuilt', stem)
        if key in self.ramps:
            return self.ramps[key]
        a = np.asarray(Image.open(self.img_src / (pic + '.png')).convert('RGBA'))
        res = None
        if int(a[..., 3].min()) == 255:
            if ramp is not None:
                ch = a[..., :3].reshape(-1, 3).max(axis=0)
                mask = a[..., int(ch.argmax())].astype(np.uint32)
                peak = int(mask.max()) or 255
                v = np.minimum(255, mask * 255 // peak).astype(np.uint8)
                rgba = np.dstack([ramp[0][v], v])
                res = stem
            elif has_reveal:
                rgba = np.dstack([a[..., :3], a[..., :3].max(axis=2)])
                res = stem
            if res:
                self.tex.mkdir(parents=True, exist_ok=True)
                Image.fromarray(rgba.astype(np.uint8), 'RGBA').save(dst)
                self.rebuilt += 1
        self.ramps[key] = res
        return res

    # -- one material
    def _levels(self, m, ts, shader):
        """Cold War's "levels" remap of the picture -> BO3's levelsInput/Output fields, or {}.
        Cold War's lit smoke shader set a697ec498b19a1d (techset_core_bootstrap, lit pass PS) un-premultiplies the picture, desaturates it, then remaps it
        with $Globals.levelsControls (+64: inBlack, inWhite, outBlack, outWhite; +52 .y desaturation) and lights it from the per-particle lighting
        atlas: the picture's baked grey shading is mostly washed out (billow fxt_smk_billow_thick_anim: 0 1 0.8235 1 -> 0.82..1.0, near white) and the
        smoke's shape comes from the world's light. Without it BO3 drew the baked shading at full contrast, spinning with the sprite: smoke that reads
        as a flat card (mp_sm_vault fx_1a11a64b4099acb0, 2026-11-28; 21 of the 59 materials of this set have non-identity levels). Decoded layout:
        constant block 3, row 4 = levels, row 3 .y = desaturation (blocks 3..5 equal), checked on 4bb69807d283096 and bc4b2343f53cb66.
        BO3 effect_base.techsetdef has the same levelsControls, built from the GDT as (srgb_to_linear(levelsInputMin/255),
        srgb_to_linear(levelsInputMax/255), levelsOutputMin/255, levelsOutputMax/255) (deffiles/material.awi), so the inverse is written here."""
        if ts not in LEVELS_SETS or not shader.startswith('effect_'):
            return {}
        b = self.blocks.get(m['hash']) or []
        if len(b) < 4 or len(b[3]) < 5:
            return {}
        v, des = b[3][4], b[3][3][1]
        if not all(math.isfinite(x) for x in v) or tuple(round(x, 4) for x in v) in ((0, 1, 0, 1), (0, 0, 0, 0)):
            return {}          # identity (or nothing stored): BO3's default already is it

        def to_srgb(x):
            x = min(max(x, 0.0), 1.0)
            return x * 12.92 if x <= 0.0031308 else 1.055 * x ** (1 / 2.4) - 0.055
        out = dict(levelsInputMin=str(int(round(255 * to_srgb(v[0])))), levelsInputMax=str(int(round(255 * to_srgb(v[1])))),
                   levelsOutputMin=str(int(round(255 * min(max(v[2], 0.0), 1.0)))), levelsOutputMax=str(int(round(255 * min(max(v[3], 0.0), 1.0)))))
        if out['levelsInputMin'] == out['levelsInputMax']:
            # an empty input range (Cold War's fog: 1 1 1 1, the picture maps to out-black everywhere) would divide by zero in a shader: one
            # step of range gives the same result without the risk
            lo = int(out['levelsInputMin'])
            out['levelsInputMin'], out['levelsInputMax'] = (str(lo - 1), str(lo)) if lo > 0 else ('0', '1')
        if math.isfinite(des) and des:
            out['desaturationAmount'] = '%g' % round(des, 4)
        self.levels_written[m['hash']] = out
        return out

    def material(self, token, cols, rows, kind, at_stops=None):
        """the name an effect file uses for a material -> the Black Ops 3 material made for it ('' = an unused slot; None = not known)"""
        try:
            h = int(token.rsplit('_', 1)[-1], 16) & M60
        except ValueError:
            return None
        m = self.by.get(h)
        if m is None:
            self.unknown.add(token)
            return None
        slots = {i['semantic']: i for i in m.get('images') or []}
        if not slots:
            return ''          # no shader set pictures at all: an unused slot of the element
        name = 'cw_fx_%s_%dx%d%s' % (m['hash'], cols, rows, '_cloud' if kind == 'cloud' else '_decal' if kind == 'decal' else '_trail' if kind == 'trail' else '')
        if at_stops is not None:          # drawn here at higher Cold War stops than elsewhere: a variant of its own (the port's split_conflicted rule)
            name += '_s%g' % at_stops
        if name in self.materials:
            return name
        pic = self._pic(slots.get(PACK))
        if pic is None:
            self.no_picture.add(m['hash'])
            return None
        ts = int(m.get('techset') or '0', 16) & M60
        ramp = self.ramps.get(m['hash'])
        if ramp is None and GRAD_HDR in slots:
            ramp = self.ramps[m['hash']] = _ramp(slots[GRAD_HDR]) or False
        ramp = ramp or None
        intensity = None
        slot = self.slots.get(m.get('techset'))
        if slot:
            vals = {blk[slot[0]][slot[1]] for blk in self.blocks[m['hash']] if _pow2(blk[slot[0]][slot[1]])}
            intensity = vals.pop() if len(vals) == 1 else None
        rev = slots.get(REVEAL) or slots.get(WHITE)
        rp = self.pics.get(int(rev['hash'], 16) & M60) if rev and rev.get('hash') else None
        real_mask = bool(rp) and not rp.startswith(STUBS) and (self.img_src / (rp + '.png')).is_file()
        shader = SHADER_SET.get(ts)
        basis = 'shader set'
        if not shader:
            shader = 'effect_lit_blend'
            basis = 'GUESSED: the plain family (a shader set not seen before: %s)' % m.get('techset')
            self.guessed.add(m.get('techset') or '?')
        if shader.startswith('effect_') and 'distortion' not in shader:
            glow = ramp is not None or real_mask
            shader = shader.replace('_emissive', '')
            if glow:
                shader = shader.replace('_lit_', '_lit_emissive_', 1)
        if kind == 'cloud':
            shader = shader.replace('effect_lit_', 'effect_cloud_lit_', 1)
        if kind == 'decal':
            shader = 'lit_weapon_impact'
            if basis.startswith('GUESSED'):          # a decal is the impact-decal type whatever its shader set: not a guess
                basis = 'decal element'
                self.guessed.discard(m.get('techset') or '?')
        checked = self.bright.types.get('%s_%dx%d' % (h60(m['hash']), cols, rows))
        if checked and kind not in ('cloud', 'decal', 'trail') and checked != shader and checked.startswith('effect_'):
            shader, basis = checked, 'checked in game on the port this table was learned from (the rule gives %s)' % shader
        lit_light = False
        if (kind != 'decal' and shader.startswith(('effect_lit_', 'effect_cloud_lit_')) and '_emissive' not in shader
                and 'distortion' not in shader and light_picture(pic)):
            # a light / glow / fire / spark picture drawn lit goes dark at night: Treyarch draws these emissive (LIGHT_PICTURE above)
            shader = shader.replace('_lit_', '_lit_emissive_', 1)
            basis = 'light picture rule (%s): emissive like Treyarch\'s light / fire / spark effects' % pic
            lit_light = True
        if kind == 'trail' and shader.startswith('effect_') and 'distortion' not in shader and not shader.endswith('_nocull'):
            shader += '_nocull'          # a trail is seen from both sides (all 14 trail materials of the zm_silver port)
        if at_stops is not None and not takes_scale(shader):
            # a variant differs from its base only in scaleRGB; this type never reads scaleRGB (takes_scale), so the variant would be the same
            # material twice: the elements draw the base one. (mp_sm_vault 11-27 export: 2 such variants, both effect_lit_blend, one at scaleRGB 65504.)
            return self.material(token, cols, rows, kind, None)
        stem =self._rebuild(m, pic, ramp, rev is not None) if 'blend' in shader else None
        im = self._image(stem or pic, None if stem else self.img_src / (pic + '.png'), cols, rows, 'diffuseMap' if kind == 'decal' else 'effectMap')
        p = dict(materialType=shader, template='material.template', colorMap=im, colorTint='1 1 1 1', zFeather='1', sort='<default>*' if kind == 'decal' else 'effect - auto sort',
                 usage='<not in editor>', surfaceType='<none>', filterColor='linear (mip linear)', tileColor='tile both*', useOldHDRScale='0',
                 textureAtlasColumnCount=str(cols), textureAtlasRowCount=str(rows))
        p['materialCategory'] = 'Effect' if shader.startswith('effect_') else 'Geometry'
        zf = self.zfeather.get(int(m['hash'], 16) & M60)
        if zf:          # the elements' own depth feather: 0 when none of the elements drawing it feathers (zm_silver port, fix_variant_zfeather)
            p['zFeather'] = '0' if max(zf) == 0 else '1'
        if kind == 'trail':
            p['zFeather'] = '0'          # a ribbon has no depth to feather into (zm_silver port: every trail material)
        if real_mask:
            p.update(alphaRevealMap=self._image(rp, self.img_src / (rp + '.png'), cols, rows, 'revealMap', clamp=True), alphaRevealRamp='0.5', alphaRevealSoftEdge='0.01')
        elif rp and rp.startswith(STUBS):          # the engine's own placeholder: Black Ops 3 ships the same one under the same name
            p.update(alphaRevealMap=rp, alphaRevealRamp='0.5', alphaRevealSoftEdge='0.01')
        levels = self._levels(m, ts, shader)
        if levels:
            p.update(levels)
        if ts == int(DISTORTION_SET, 16) and shader == 'effect_distortion' and self.blocks[m['hash']]:
            v = self.blocks[m['hash']][0][3]
            if all(math.isfinite(x) for x in v[:2]):
                p.update(distortionScaleX='%g' % round(v[0] * DISTORTION, 4), distortionScaleY='%g' % round(v[1] * DISTORTION, 4))
        cw = intensity or (ramp[1] if ramp is not None else None)
        el = self.stops.get(int(m['hash'], 16) & M60) or {}
        bright_from = None
        if shader.startswith('effect_') and not takes_scale(shader):
            # BO3 never reads scaleRGB on this type (takes_scale): none is written and its brightness is not a rule to review. Before 2026-11-27
            # these got a looked-up value too (mp_sm_vault: 18 of the 25 "by rule" materials were such lit / distortion ones, values 32..65504,
            # all without effect); the zm_silver port's values on its lit materials were likewise never visible, so they check nothing.
            bright_from = 'not read by %s' % shader
        elif shader.startswith('effect_'):
            keys = brightness_keys(m['hash'], cols, rows, (slots.get(PACK) or {}).get('hash'), (slots.get(GRAD_HDR) or {}).get('hash'),
                                   family(shader), intensity, el, '_trail' if kind == 'trail' else '')
            v, bright_from = self.bright.lookup(keys)
            if bright_from is None:          # no shipped table: the one usual value per kind
                bright_from = 'NO TABLE: one value per kind'
                if 'emissive' in shader:
                    v = BRIGHT['ramp'] if ramp is not None else BRIGHT['glow']
                elif 'distortion' not in shader and (cw or any(el)):
                    v = BRIGHT['lit']
            if at_stops is not None:
                vv = self.bright.tiers.get('variant', {}).get('%s_%dx%d_s%g' % (h60(m['hash']), cols, rows, at_stops)) if self.bright.tiers else None
                if vv:
                    v, bright_from = vv, 'variant'
                else:
                    # the base value times 2 ^ (the stops these elements are ABOVE the others drawing it): Cold War adds element stops to the
                    # material's, so the elements at 16 of a material also drawn at 8 are 8 stops brighter, not 16 (Cold War clamps at 65504).
                    # Before 2026-11-27: base x 2^stops (absolute), which gave 32 x 2^16 -> 65504 on mp_sm_vault's e634663acf5a643 (drawn at 8
                    # and 16). No checked value settles the factor: the port's 5 variants are all effect_lit_blend, whose scaleRGB BO3 never reads
                    # (takes_scale), and they contradict 2^stops anyway (base 1 -> 32/64/32/64, base 32 -> 2048 at +8 stops, not 256 / 8192).
                    lower = [x for x in el if x < at_stops]
                    v, bright_from = '%g' % min(float(v or 1) * 2.0 ** (at_stops - (min(lower) if lower else 0.0)), 65504.0), 'kind+stops'
            if lit_light and at_stops is None:
                v, bright_from = LIGHT_PICTURE_SCALE, 'light picture rule: Treyarch\'s scaleRGB 8 for light / fire / spark effects'
            if v and 'emissive' in shader:
                v, how = self.bo3_bright.adjust(pic, v)
                if how:
                    self.bo3_bright_changes.append((name, how))
            if v:
                p['scaleRGB'] = v
            self.bright_tiers[bright_from] += 1
        self.materials[name] = p
        self.records[name] = dict(cold_war_material=m['hash'], shader_set=m.get('techset'), type=shader, type_from=basis, picture=pic, rebuilt=bool(stem),
                                  ramp=ramp is not None, cold_war_brightness=cw, cold_war_element_stops=sorted(el), scaleRGB=p.get('scaleRGB'),
                                  scaleRGB_from=bright_from, scaleRGB_checked=bright_from in CHECKED_TIERS,
                                  scaleRGB_label='port_choice' if bright_from in CHECKED_TIERS else 'not_used' if (bright_from or '').startswith('not read') else 'tool_rule' if bright_from else None,
                                  type_label='port_choice' if basis.startswith('checked in game') else 'tool_rule' if basis.startswith('GUESSED') else 'cold_war', columns=cols, rows=rows, element=kind,
                                  levels=levels or None)
        return name

    def light_cookie(self, block, cl):
        """a light inside an effect whose Cold War record names a cookie -> its BO3 light block with def (+ tile, scroll, offset, rotation).
        BO3 effect lights take a light definition as stock effects do (229 of them); the definition is cwfx_<cookie> with Cold War's picture."""
        from . import lights as LT
        cname = (cl.get('lightDefCookieName') or '').strip().strip('"')
        if not cname:
            return block

        def nums(k, n):
            try:
                v = [float(x) for x in (cl.get(k) or '').split()]
                return v if len(v) == n else None
            except ValueError:
                return None
        d = dict(cookie=cname, cookie_tile=nums('lightDefCookieTileScale', 2) or [1.0, 1.0], cookie_scroll=nums('lightDefCookieScrollRate', 2) or [0.0, 0.0],
                 cookie_rotation=(nums('lightDefCookieRotationRadiansAtZero', 1) or [0.0])[0], cookie_rotation_rate=(nums('lightDefCookieRotationRate', 1) or [0.0])[0])
        k, flags = LT.cookie_def(d, self.cookie_pictures, self.cookies_made, self.out, self.name, prefix='cwfx_')
        if cname not in self.cookie_pictures:
            self.cookies_missing.add(cname)
            return block          # no picture: the light keeps no cookie rather than naming one that does not exist
        off = nums('lightDefCookieOffset', 2)
        if off and any(abs(x) > 1e-6 for x in off):
            k['def_offset'] = '%.6g %.6g' % tuple(off)
        self.cookies_used[cname] += 1
        for key, v in k.items():
            if re.search(r'(?m)^\t+' + key + r' ', block):
                block = re.sub(r'(?m)^(\t+' + key + r' ).*$', lambda m_, v=v: m_.group(1) + v, block)
            else:          # a key the decoder did not write: put it beside the other def keys
                block = re.sub(r'(?m)^(\t+)(def_tile .*)$', lambda m_, key=key, v=v: '%s%s %s\n%s%s' % (m_.group(1), key, v, m_.group(1), m_.group(2)), block, count=1)
        return block

    # -- the effect files
    def effect(self, text, cw_text=''):
        """one effect file (+ the decoder's own .bocwfx of it) -> (rewritten text, {sounds emptied}, lights in it)"""
        # efUseBoundingBox is dropped: Cold War stores no box for it and the zm_silver port, checked in game, has it on none of its effects
        text = re.sub(r'(?m)^(\tefFlags[^;\n]*?) ?\befUseBoundingBox\b', r'\1', text)
        # the lights inside the effect, in order: Cold War's stored cone and volumetric samples (the zm_silver port: FOV 90 where the
        # decoder wrote the cone's cosine, samples 7)
        cw_lights = [dict(re.findall(r'(?m)^\t(lightDef\w+) ([^;\n]*);', e)) for e in re.split(r'(?m)^element \d+ \{', cw_text)[1:] if 'lightDefBO3Type' in e]
        chunks = re.split(r'(?m)(?=^\{\s*$)', text)
        out, sounds, lights = [chunks[0]], set(), 0
        queue = collections.defaultdict(list)          # Cold War material -> stops of the elements drawing it, in order
        for e in re.split(r'(?m)^element \d+ \{', cw_text)[1:]:
            st = re.search(r'(?m)^\thdrIntensityStops ([-\d.]+);', e)
            vis = re.search(r'\tvisuals\s*\{(.*?)\}', e, re.S)
            for tok in dict.fromkeys(re.findall(r'material_([0-9a-fA-F]+)"', vis.group(1) if vis else '')):
                queue[int(tok, 16) & M60].append(float(st.group(1)) if st else 0.0)
        n_dl = sum(1 for b in chunks[1:] if (re.findall(r'(?m)^	(\w+)\s*$', b) or [''])[-1] == 'dynamicLight2')
        if cw_lights and len(cw_lights) != n_dl:
            self.light_mismatch += 1
            cw_lights = []
        for block in chunks[1:]:
            kinds = re.findall(r'(?m)^\t(\w+)\s*$', block)
            etype = kinds[-1] if kinds else ''
            if etype != 'lensFlare':
                block = re.sub(r'(?m)^\tlfSourceDir .*;$', '\tlfSourceDir 0 0 0;', block)
                block = re.sub(r'(?m)^\tlfSourceSize .*;$', '\tlfSourceSize 0;', block)
            if etype != 'dynamicLight2':
                for k in ('spotLightFovInnerFraction', 'spotLightStartRadius', 'spotLightEndRadius'):
                    block = re.sub(r'(?m)^\t' + k + r' .*;$', '\t' + k + ' 0;', block)
            else:
                cl = cw_lights[lights] if lights < len(cw_lights) else None
                lights += 1
                if cl:
                    if cl.get('lightDefBO3Type') == 'PRIMARY_SPOT' and cl.get('lightDefStoredOuterFov'):
                        block = re.sub(r'(?m)^(	+fov_outer ).*$', lambda m_: m_.group(1) + '%g' % float(cl['lightDefStoredOuterFov']), block)
                    sc = (cl.get('lightDefVolumetricSampleCounts') or '').split()
                    if sc:
                        block = re.sub(r'(?m)^(	+volumetricSampleCount ).*$', lambda m_: m_.group(1) + sc[0], block)
                    bl = cl.get('lightDefVolumetricBoostLinear')
                    if bl:
                        try:
                            block = re.sub(r'(?m)^(	+volumetricIntensityBoost ).*$', lambda m_: m_.group(1) + '%g' % (math.log2(float(bl)) if float(bl) > 0 else 0), block)
                        except ValueError:
                            pass
                    block = self.light_cookie(block, cl)
                    self.lights_set += 1
            mc, mr = re.search(r'atlasColIndexBits (\d+);', block), re.search(r'atlasRowIndexBits (\d+);', block)
            cols, rows = 1 << int(mc.group(1)) if mc else 1, 1 << int(mr.group(1)) if mr else 1

            def visual(m, cols=cols, rows=rows):
                typ, body = m.group(1), m.group(2)
                if typ not in SPRITES:
                    return m.group(0)

                taken = {}

                def val(v):
                    at = None
                    try:
                        h = int(v.group(1).rsplit('_', 1)[-1], 16) & M60 if v.group(1) else None
                    except ValueError:
                        h = None
                    if h is not None:
                        if h not in taken:
                            taken[h] = queue[h].pop(0) if queue.get(h) else None
                        st, used = taken[h], self.stops.get(h) or {}
                        pos = [x for x in used if x > 0]
                        if st is not None and len(used) > 1 and pos and st == max(pos):
                            at = st
                            self.variants += 1
                    new = self.material(v.group(1), cols, rows, typ, at) if v.group(1) else ''
                    if new is None:          # a material that was not read or made: BO3 would not link an effect naming it, so the slot is emptied (said)
                        self.emptied.add(v.group(1))
                        return ''
                    return '"%s"' % new if new else ''
                return '\t' + typ + '\n\t{' + re.sub(r'"([^"]*)"', val, body) + '\t};'
            block = re.sub(r'\t(' + '|'.join(VISUALS) + r')\s*\{(.*?)\t\};', visual, block, flags=re.S)

            def sound(m):
                # (2026-12-10, a user's log: "10 sounds the effects play: sounds are not brought") the sound stays, as a placeholder the
                # sound step (audio.py) swaps for the alias it brings; one it cannot bring is emptied at the end (the effect still links)
                names = re.findall(r'"([^"]+)"', m.group(2))
                sounds.update(names)
                keep = ['cwsnd_%s' % x.lower().zfill(16) for x in names if re.fullmatch(r'[0-9a-fA-F]{1,16}', x)]
                return '\t' + m.group(1) + '\n\t{\n' + ''.join('\t\t"%s"\n' % k for k in keep) + '\t};'
            block = re.sub(r'\t(elemSpawnSound|elemFollowSound)\s*\{(.*?)\t\};', sound, block, flags=re.S)
            out.append(block)
        return ''.join(out), sounds, lights

    def write_gdt(self):
        if not self.materials:
            return None
        gdt = self.out / 'bo3' / 'source_data' / ('%s_cw_fx_materials.gdt' % self.name)
        gdt.parent.mkdir(parents=True, exist_ok=True)
        body = ''
        for kind, entries in (('image', self.images), ('material', self.materials)):
            for n, p in sorted(entries.items()):
                body += '\t"%s" ( "%s.gdf" )\n\t{\n%s\t}\n' % (n, kind, ''.join('\t\t"%s" "%s"\n' % kv for kv in sorted(p.items())))
        gdt.write_text('{\n' + body + '}\n', encoding='utf8', newline='\r\n')
        return gdt


def beams(c, eff_dir, out, name, say=print):
    """the beams the effects name (Map Kit cache fx_effects/beams/<name>.gdt, BO3 beam.gdf entries written by the decoder) -> the package's
    <name>_cw_fx_beams.gdt, their materials made like the effect sprites (1 x 1). -> ({beam names made}, [not-exportable-yet rows])"""
    src = Path(eff_dir) / 'beams'
    files = sorted(src.glob('*.gdt')) if src.is_dir() else []
    if not files:
        return set(), []
    raw_fx = Path(out) / 'bo3' / 'share' / 'raw' / 'fx'
    have_fx = {f.stem for f in raw_fx.rglob('*.efx')} if raw_fx.is_dir() else set()
    body, made, lost_mat, lost_fx = '', set(), [], set()
    TAB, NL = chr(9), chr(10)
    for f in files:
        text = f.read_text(encoding='utf8', errors='replace')
        for bname, kv in re.findall(r'"([^"]+)"\s*\(\s*"beam\.gdf"\s*\)\s*\{(.*?)\n\t?\}', text, re.S):
            p = dict(re.findall(r'"([^"]+)"\s+"([^"]*)"', kv))
            p.setdefault('breakAngle', '180')          # Cold War stores none; the zm_silver port writes 180 on every beam (146 of 149 keys otherwise equal)
            for k in ('material', 'perpendicularMaterial'):
                if p.get(k):
                    new = c.material(p[k], 1, 1, 'beam')
                    if new:
                        p[k] = new
                    else:
                        lost_mat.append('%s (%s)' % (bname, p[k]))
            for k, v in p.items():
                if k.endswith('Effect') and v and Path(v.replace(chr(92), '/')).name not in have_fx:
                    lost_fx.add(v)
            body += TAB + '"%s" ( "beam.gdf" )' % bname + NL + TAB + '{' + NL + ''.join(TAB * 2 + '"%s" "%s"' % kv_ + NL for kv_ in sorted(p.items())) + TAB + '}' + NL
            made.add(bname)
    if body:
        gdt = Path(out) / 'bo3' / 'source_data' / ('%s_cw_fx_beams.gdt' % name)
        gdt.parent.mkdir(parents=True, exist_ok=True)
        gdt.write_text('{' + NL + body + '}' + NL, encoding='utf8', newline=chr(13) + chr(10))
    say('   beams: %d made (%s)' % (len(made), ', '.join(sorted(made)[:6])))
    notes = []
    if lost_mat:
        notes.append(dict(what='the material of %d beams' % len(lost_mat), why='it was not read from the game: those beams draw nothing (%s)' % ', '.join(lost_mat[:6])))
    if lost_fx:
        notes.append(dict(what='%d effects the beams start' % len(lost_fx), why='they were not decoded with the map: the beams play without them (%s)' % ', '.join(sorted(lost_fx)[:6])))
    return made, notes


def convert(eff_dir, out, name, say=print):
    """-> ({Cold War material hashes made}, [not-exportable-yet rows], report dict). The effect files already in <out>/bo3/share/raw/fx are rewritten."""
    eff_dir, out = Path(eff_dir), Path(out)
    if not (eff_dir / 'materials.json').is_file():
        return set(), [dict(what='the materials the effects draw with', why='THIS MAP WAS READ BEFORE THE TOOL SAVED THEM: read the map again with the game on it (Prepare), then export again. Until then the effects draw nothing')], {}
    c = Converter(eff_dir, out, name, say)
    raw = out / 'bo3' / 'share' / 'raw' / 'fx'
    sounds, lights, files = set(), 0, 0
    for f in sorted(raw.rglob('*.efx')):
        c.scan(f.read_text(encoding='utf8', errors='replace'))
    for f in sorted(raw.rglob('*.efx')):
        text = f.read_text(encoding='utf8', errors='replace')
        cwf = eff_dir / (f.stem + '.bocwfx')
        new, s, l = c.effect(text, cwf.read_text(encoding='utf8', errors='replace') if cwf.is_file() else '')
        sounds |= s
        lights += l
        if new != text:
            f.write_text(new, encoding='utf8', newline='')
        files += 1
    beams_made, beam_notes = beams(c, eff_dir, out, name, say)
    c.write_gdt()
    capped = cap_pictures(c.tex)
    if capped:
        say('   effect pictures over %d px halved to fit (effect pictures never stream: Miami 2026-12-03 had 560 MB of them resident and BO3 ran '
            'out of memory loading the map): %d pictures, %s' % (FX_PICTURE_CAP, len(capped), ', '.join(capped[:6]) + (' ...' if len(capped) > 6 else '')))
    made = {r['cold_war_material'] for r in c.records.values()}
    kinds = collections.Counter(r['type'] for r in c.records.values())
    say('   effect materials: %d made for %d Cold War materials (%d pictures; %d sprites rebuilt from mask + colour ramp)' % (len(c.materials), len(made), len(c.images), c.rebuilt))
    for k, n in kinds.most_common():
        say('      %-38s %d' % (k, n))
    notes = []
    bt = c.bright_tiers
    checked = sum(bt[t] for t in CHECKED_TIERS)
    if bt:
        say('   effect brightness: %d of %d from values checked in game (%s), %d by rule (%s)' % (
            checked, sum(bt.values()), ', '.join('%s %d' % (t, bt[t]) for t in CHECKED_TIERS if bt[t]) or 'none',
            sum(bt.values()) - checked, ', '.join('%s %d' % (t, n) for t, n in bt.items() if t not in CHECKED_TIERS) or 'none'))
    if c.bo3_bright.pictures is None and c.materials:
        say('   !! effect brightness NOT checked against Treyarch: rules/bo3_fx_picture_brightness.json is missing (tools/build_bo3_fx_brightness.py makes it)')
        notes.append(dict(what='Treyarch brightness of the effect materials', why='rules/bo3_fx_picture_brightness.json is missing: the zm_silver-learned values are written as they are (often 2+ stops brighter than Treyarch)'))
    elif c.bo3_bright_changes:
        same = sum(1 for _, h in c.bo3_bright_changes if h.startswith('Treyarch'))
        say('   effect brightness set from Treyarch\'s own effects: %d materials take Treyarch\'s value for the same picture, %d come down by the measured gap (%g stops) '
            '(fx_materials_report.json: scaleRGB_treyarch)' % (same, len(c.bo3_bright_changes) - same, TREYARCH_GAP_STOPS))
        for n, h in c.bo3_bright_changes:
            if n in c.records:
                c.records[n]['scaleRGB_treyarch'] = h
                c.records[n]['scaleRGB'] = c.materials.get(n, {}).get('scaleRGB')
    if c.bright.tiers is None and c.materials:
        notes.append(dict(what='how bright the %d effect materials are' % len(c.materials), why='THE BRIGHTNESS TABLE (rules/cw_fx_brightness.json) IS MISSING FROM THE PLUGIN: one usual value per kind is written (scaleRGB); REVIEW in game'))
    elif sum(bt.values()) > checked:
        notes.append(dict(what='how bright %d of the %d effect materials are' % (sum(bt.values()) - checked, sum(bt.values())),
                          why='their material, picture and ramp were never checked in game: scaleRGB comes from the rule for their kind and Cold War\'s stops (that rule alone matched 114 of 218 checked zm_silver materials); REVIEW them in game (fx_materials_report.json, scaleRGB_checked false)'))
    if c.guessed:
        n = sum(1 for r in c.records.values() if r['type_from'].startswith('GUESSED'))
        notes.append(dict(what='the material type of %d effect materials' % n, why='their shader sets were not seen before (%s): the plain type is used; review them in game' % ', '.join(sorted(c.guessed))))
    if c.no_picture:
        notes.append(dict(what='%d effect materials' % len(c.no_picture), why='the picture they draw was not among the game\'s loaded pictures or is of a kind not handled: those sprites are not drawn (%s)' % ', '.join(sorted(c.no_picture)[:8])))
    if c.emptied:
        notes.append(dict(what='%d materials the effect files name' % len(c.emptied), why='they were not read from the game or could not be made: their slots are EMPTIED so the effects still link; those sprites are not drawn (%s)' % ', '.join(sorted(c.emptied)[:8])))
    if sounds:
        notes.append(dict(what='%d sounds the effects play' % len(sounds), why='brought by the sound step (the "Entities + sounds" extra) from the zones that '
                          'define them; without that extra, or one that is in no sound bank, is left out at the end (that effect is silent): the export log says which'))
    say('   lights inside effects: %d, %d with the shape, cone and volumetric samples of Cold War' % (lights, c.lights_set))
    if c.light_mismatch:
        notes.append(dict(what='the cone of the lights in %d effect files' % c.light_mismatch, why='the light records of the decoder and the effect file do not pair one to one: those lights keep the values of the decoder (a spot may be too narrow); REVIEW them'))
    from . import lights as LT
    LT.write_cookie_gdt(c.cookies_made, out, name, file='%s_cw_fx_cookies.gdt' % name)
    if c.cookies_used:
        say('   cookies of lights inside effects: %d lights, %d cookies (%s)' % (sum(c.cookies_used.values()), len(c.cookies_made), ', '.join(sorted(c.cookies_made)[:6])))
    if c.cookies_missing:
        notes.append(dict(what='the cookies %s of lights inside effects' % ', '.join(sorted(c.cookies_missing)), why='their pictures are not in the cache (read the map again with the game on it: the Map Kit now saves them): those lights shine without a cookie'))
    notes += beam_notes
    rep = dict(schema='cw-bo3-fx-materials-v1', beams=sorted(beams_made), materials=c.records, by_type=dict(kinds), pictures=len(c.images), rebuilt=c.rebuilt, effect_files=files)
    return made, notes, rep
