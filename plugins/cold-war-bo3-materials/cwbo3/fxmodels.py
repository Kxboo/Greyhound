"""The models the effects of a Cold War map draw (fx props) -> Black Ops 3 models with materials of their own, and the effect files
rewritten to name them.

Input is what the Map Kit saved with the map (cache source/fx_effects): models.json {name in the effect files: Cold War model} and
models/<that name>/ (the model file, _mat_info/<material>.txt with the pictures by slot, _images/<material>/<picture>.png).

The material rule (found and checked in game on zm_silver; decided from the material's own picture slots, never from a name):
  * Cold War keeps opacity in a separate alphaMask picture. Black Ops 3's see-through shaders read opacity only from the colour picture's
    alpha, so a mask that has a shape is baked into the colour picture's alpha and the material is see-through.
  * a real emissive picture makes the material glow (lit_emissive / lit_emissive_transparent); that picture is also bound to colorMap00,
    which is where those shaders read it. A material whose colour is only a placeholder but which has a real emissive picture uses the
    emissive picture as its colour.
  * otherwise the type follows the slots that are filled: spec colour, or gloss + occlusion -> lit_advanced; gloss or a real normal map
    -> lit_plus; nothing -> lit. A detail map moves to the detail type of the same family; a see-through one with spec or gloss to
    lit_transparent_advanced.
  * fx props cast no shadow and have no bullet collision.
Moving materials: a Cold War fx shader family that scrolls / distorts / glows its pictures (FAMILY) is written on the BO3 type that does
the same (TARGET: the zm_silver port's cw_fxp_scroll / portal types, shipped in bo3_techsets, or the stock lit_emissive_scroll types), every
Cold War number on the key that type reads for the parameter of the same name. Other moving families, and vertex animation, come out still.
"""
import collections
import json
import shutil
from pathlib import Path

M60 = (1 << 60) - 1
SLOTS = (('normalMap', ('normalMap',), 'normalMap', '$identitynormalmap'), ('cosinePowerMap', ('glossMap',), 'glossMap', None),
         ('occMap', ('aoMap',), 'occlusionMap', None), ('specColorMap', ('specColorMap', 'specColorMapThick'), 'specularMask', None),
         ('alphaRevealMap', ('alphaMask',), 'revealMap', None), ('detailMap', ('detailMap', 'detailMap1'), 'normalMap', None))
CATEGORY = {'lit': 'Geometry', 'lit_plus': 'Geometry Plus', 'lit_advanced': 'Geometry Advanced', 'lit_detail_plus': 'Geometry Plus', 'lit_detail_advanced': 'Geometry Advanced',
            'lit_transparent': 'Geometry', 'lit_transparent_advanced': 'Geometry Advanced', 'lit_emissive': 'Geometry', 'lit_emissive_transparent': 'Geometry'}
XMODEL = dict(type='rigid', lodPresets='custom', LodColorPriority='0.008', LodUvPriority='3.5', lodNormalPriority='1.54', lodPositionPriority='12',
              autogenMediumLod='0', autogenMediumLodPercent='50', autogenLowLod='0', autogenLowLodPercent='30', autogenLowestLod='0', autogenLowestLodPercent='15',
              BulletCollisionLOD='None', scale='1')
MOTION = ('scroll', 'distortionMap', 'flowMap', 'uvScroll', 'panner')          # slot/number names that mean the Cold War shader moves its pictures


def semantics(path, values=False):
    """a material text of Greyhound -> ({slot: picture name}, [names of its numbers]); values=True: + {name: [x, y, z, w]}, techset"""
    slots, consts, vals, part, techset = {}, [], {}, 0, ''
    for line in Path(path).read_text(encoding='utf8', errors='replace').splitlines():
        if line.startswith('Techset:'):
            techset = line.split(':', 1)[1].strip()
        v = line.strip().split(',')
        if v[0] == 'semantic':
            part = 1
        elif v[0] == 'name' and len(v) > 2:
            part = 2
        elif part == 1 and len(v) == 2 and v[0]:
            slots[v[0]] = v[1]
        elif part == 2 and len(v) > 2:
            consts.append(v[0])
            try:
                vals[v[0]] = [float(x) for x in v[2:6]]
            except ValueError:
                pass
    return (slots, consts, vals, techset) if values else (slots, consts)


# ---- the Cold War fx shaders that move their pictures -> the BO3 types that do (the zm_silver port's translate_fxp_materials.py, its
# custom types are shipped in bo3_techsets\techsetdefs_stable\specialty). Keys: Cold War shader sets (global assets, the same on every map).
FAMILY = {'techset_544d770cc372aab6': 'fx', 'techset_79e99ed7f076dc41': 'fx',          # shockwave / lightning glow
          'techset_522df18c69958e57': 'portal', 'techset_5563d1a119e81a28': 'portal',          # portal centre / heat wave
          'techset_538c9a2f2a10c4dc': 'portal_nocull', 'techset_6da05649db10913c': 'layer3',          # crystals
          'techset_439b2b5b23ba5e0c': 'layer2', 'techset_6274e41e2f93b4c7': 'scroll'}          # starfield ghost, dark aether blob
TARGET = {'fx': 'cw_fxp_scroll_transparent', 'portal': 'cw_fxp_portal_transparent', 'portal_nocull': 'cw_fxp_portal_transparent_nocull',
          'layer3': 'lit_emissive_scroll_3layer', 'layer2': 'lit_emissive_scroll_2layer', 'scroll': 'lit_emissive_scroll'}
_KEYS = None


def techset_keys():
    """rules/cw_fxp_techset_keys.json (tools/build_fxp_keys.py): per BO3 type, shader parameter -> GDT keys, texture -> GDT key + semantic"""
    global _KEYS
    if _KEYS is None:
        try:
            _KEYS = json.loads((Path(__file__).resolve().parents[1] / 'rules' / 'cw_fxp_techset_keys.json').read_text(encoding='utf8'))['types']
        except (OSError, ValueError, KeyError):
            _KEYS = {}
    return _KEYS


def _fmt(v):
    s = ('%.6f' % v).rstrip('0').rstrip('.')
    return s if s not in ('', '-0') else '0'


def _tint(v):
    def s(x):
        x = max(0.0, min(1.0, x))
        return 12.92 * x if x <= 0.0031308 else 1.055 * x ** (1 / 2.4) - 0.055
    return ' '.join(_fmt(s(x)) for x in (list(v) + [0, 0, 0])[:3]) + ' 1'          # Cold War tints are linear; BO3 reads colorTint as sRGB


def real(v):
    return bool(v) and not v.startswith('$') and not v.startswith('ximage_')


# (2026-12-15, the user on mp_drive: "this tumble weed type fx or something is wrong fix it universal" - a dark solid blob) The tumbleweed's
# branch cards (Cold War foliage-card shader techset_23b74ba460122b75, colour picture alpha < 128 on 94 % of its pixels) came out as plain
# lit_advanced with Cold War's built-in "$reveal" (its thickness stand-in) in BO3's specColorMap: BO3's $reveal is a reveal mask, the linker
# printed "mismatched usage ... no techset for surface 0" on every Drive link and the cards drew as one solid dark shape. Now:
#   * a Cold War built-in name ($reveal, $occlusion, $white_gloss ...) is never written into a BO3 slot: the slot keeps the BO3 type's own
#     default, and such a stand-in no longer counts as a filled slot when the type is picked;
#   * Cold War's techset table (rules/cw_techset_cull.json, the same as convert.two_sided) marks the shader two-sided - the flag is clear on
#     every alpha-tested Cold War techset - and when the colour picture's alpha also has a shape, the material is a CUT-OUT on BO3's
#     two-sided alpha-test type (lit_alphatest_nocull*); any other two-sided shader gets its stock two-sided twin (convert.nocull_twin);
#   * Cold War's colorTint is carried (it was always written white).
def techset_two_sided(techset):
    """Cold War's own techset table: True two-sided, False culled, None not in the table"""
    from . import convert
    try:
        key = '%x' % (int(str(techset).rsplit('_', 1)[-1], 16) & M60)
    except ValueError:
        return None
    v = convert._cull_table().get(key)
    return None if v is None else not v


def alpha_shape(path, lo=0.01, hi=0.99):
    """the colour picture's alpha has a shape (part of it under 128, part above): (share under 128) or None"""
    from PIL import Image
    im = Image.open(path)
    if 'A' not in im.getbands():
        return None
    a = im.getchannel('A')
    hist = a.histogram()
    n = sum(hist)
    below = sum(hist[:128]) / float(n) if n else 0.0
    return below if lo <= below <= hi else None


class Models:
    def __init__(self, eff_dir, out, name):
        self.eff, self.out, self.name = Path(eff_dir), Path(out), name
        self.tex = self.out / 'bo3' / 'texture_assets' / 'cold_war' / name / 'fx_models'
        self.images, self.materials, self.xmodels, self.records = {}, {}, {}, {}
        self.moving, self.no_text, self.no_colour, self.translated = set(), [], set(), set()

    def _image(self, src, semantic, stem=None):
        stem = stem or Path(src).stem
        key = 'cw_fxm_%s_%s' % (stem.lstrip('$'), semantic.lower())
        if key not in self.images:
            self.tex.mkdir(parents=True, exist_ok=True)
            dst = self.tex / (stem.lstrip('$') + Path(src).suffix)
            if not dst.is_file():
                shutil.copyfile(src, dst)
            data = semantic in ('normalMap', 'glossMap', 'occlusionMap', 'specularMask', 'revealMap')
            p = dict(baseImage='texture_assets\\\\cold_war\\\\%s\\\\fx_models\\\\%s' % (self.name, dst.name), imageType='Texture', semantic=semantic,
                     compressionMethod='compressed' if data else 'compressed high color', noMipMaps='0', streamable='0', clampU='0', clampV='0', type='image', mipMode='Average')
            if semantic == 'normalMap':
                p['coreSemantic'] = 'Normal'
            elif semantic == 'revealMap':
                p['coreSemantic'] = 'Linear1ch'
            elif not data:
                p['coreSemantic'] = 'sRGB3chAlpha'
            self.images[key] = p
        return key

    def _bake(self, colour, mask, mat):
        """Cold War's alphaMask into the colour picture's alpha -> the baked file, or None when the mask has no shape"""
        from PIL import Image
        m = Image.open(mask).convert('L')
        if len(set(m.getextrema())) == 1:
            return None
        im = Image.open(colour).convert('RGB')
        if m.size != im.size:
            m = m.resize(im.size, Image.LANCZOS)
        self.tex.mkdir(parents=True, exist_ok=True)
        dst = self.tex / ('%s_alpha.png' % mat)
        Image.merge('RGBA', im.split() + (m,)).save(dst)
        return dst

    def moving_material(self, folder, mat, sem, c, techset):
        """a Cold War fx shader that moves its pictures -> (BO3 type, keys, notes) on the type that does the same, or None when the family or
        its key table is not known. Every Cold War number goes to the GDT key(s) the BO3 type reads for the parameter of the same name."""
        fam = FAMILY.get(techset)
        shader = TARGET.get(fam)
        ts = techset_keys().get(shader) if shader else None
        if not ts:
            return None
        P, T, TS = ts['params'], ts['textures'], ts['texture_semantics']
        c, sem, out, notes = dict(c), dict(sem), {}, []
        pics = folder / '_images' / mat
        if fam.startswith('portal'):          # the portal types carry every Cold War UV set and the edge layer under Cold War's names
            if 'zFeather' in c:
                c['zFeatherDistance'] = c['zFeather']
            if 'emissiveFalloffPow' in c:
                c['emissiveFalloffPower'] = c['emissiveFalloffPow']
            if 'unk_semantic_0x2D0BC3' in sem:
                sem['edgeAlphaMask'] = sem.pop('unk_semantic_0x2D0BC3')
            c['alphaMapMode'] = [1.0 if 'alphaMap' in sem else 0.0]
            if 'alphaMap' in sem:
                sem.pop('colorMap', None)
        if 'emissiveMap1' in sem and 'emissiveMap' not in sem:
            sem['emissiveMap'] = sem['emissiveMap1']
        if fam == 'fx':
            out.update(tileColor='tile both*', filterColor='linear (mip linear)')
        if 'distortionAmount' in c and c['distortionAmount'][0] > 1 and not fam.startswith('portal'):
            notes.append('distortionAmount %s clamped to the BO3 maximum 1' % _fmt(c['distortionAmount'][0]))
            c['distortionAmount'] = [1.0]
        for slot, key in T.items():          # pictures: by slot, at the semantic the BO3 type reads them with; engine placeholders stay default
            n = sem.get(slot)
            if slot == 'thermalHeatmap' or not n or n.startswith('$'):
                continue
            f = pics / (n + '.png')
            if f.is_file():
                out[key] = self._image(f, TS[slot] if TS[slot] in ('diffuseMap', 'revealMap', 'normalMap') else 'diffuseMap')
            else:
                notes.append('picture %s (%s) was not exported: the slot keeps its default' % (n, slot))
        for s, n in sem.items():
            if s not in T and s not in ('thermalHeatmap', 'emissiveMap1', 'unk_semantic_0x2D0BC3') and not n.startswith('$'):
                notes.append('Cold War %s (%s) has no slot in %s' % (s, n, shader))
        if 'colorTint' in c:
            out['colorTint'] = _tint(c['colorTint'])
        if fam.startswith('portal') and 'colorTint2' in c:
            out['colorTint2'] = _tint(c['colorTint2'])
        for i in (1, 2, 3):
            if 'emissiveTint%d' % i in c and ('emissiveMap%d' % i in sem or (i == 1 and 'emissiveMap' in sem)):
                out['colorTint%d' % i] = _tint(c['emissiveTint%d' % i])
        skip = {'colorTint', 'colorTint2', 'emissiveTint1', 'emissiveTint2', 'emissiveTint3'}
        for name, vals in c.items():
            keys = P.get(name)
            if name in skip or not keys or (len(set(keys)) == 1 and len(keys) > 1):
                continue
            for k, v in zip(keys, vals):
                out[k] = _fmt(v)
        dropped = sorted(n for n, v in c.items() if n not in P and n not in skip and n not in ('zFeather', 'emissiveFalloffPow') and any(abs(x) > 1e-9 for x in v))
        if dropped:
            notes.append('no BO3 parameter for: ' + ', '.join(dropped))
        out.setdefault('colorMap', '$white_diffuse')
        if 'normalMap' in T:
            out.setdefault('normalMap', '$identitynormalmap')
        out.update(materialType=shader, materialCategory=ts.get('category') or 'Specialty', template='material.template', surfaceType='<none>', usage='<not in editor>', noCastShadow='1')
        out.update(textureAtlasColumnCount='1', textureAtlasRowCount='1')          # as the port: one picture, no atlas
        return shader, out, notes

    def material(self, folder, mat):
        """one material of one model -> its Black Ops 3 material name, or None when it has no material text"""
        txt = folder / '_mat_info' / (mat + '.txt')
        new = 'cw_fxm_' + mat
        if new in self.materials:
            return new
        if not txt.is_file():
            return None
        info, consts, values, techset = semantics(txt, values=True)
        moved = self.moving_material(folder, mat, info, values, techset)
        if moved:
            shader, p, notes = moved
            self.materials[new] = p
            self.translated.add(mat)
            self.records[new] = dict(cold_war_material=mat, cold_war_techset=techset, type=shader, type_from='the Cold War shader family (zm_silver port recipe)',
                                     motion='carried: every Cold War number on the BO3 key of the same parameter', limitations=notes, cold_war_slots=info)
            return new
        pics = folder / '_images' / mat

        def src(n):
            f = pics / (n + '.png') if n else None
            return f if f is not None and f.is_file() else None

        def bind(n, semantic):
            f = src(n) if real(n) else None
            return self._image(f, semantic) if f else None          # (2026-12-15) a Cold War built-in name never goes into a BO3 slot
        colour, emis = info.get('colorMap'), info.get('emissiveMap') or info.get('emissiveMap1')
        see = 'transparent' in (colour or '') or real(info.get('alphaMap'))
        if real(emis) and not real(colour):
            colour = emis
        if not colour and (emis or '').startswith('$'):
            colour = emis
        cs = src(colour) if real(colour) else None
        baked = self._bake(cs, src(info.get('alphaMask')), mat) if cs and real(info.get('alphaMask')) and src(info.get('alphaMask')) else None
        if baked:
            see = True
            im = self._image(baked, 'diffuseMap')
        elif cs:
            im = self._image(cs, 'diffuseMap')
        elif (colour or '').startswith('$'):
            im = colour
        else:
            im = '$white_diffuse'
            self.no_colour.add(mat)
        slots = {}
        for slot, keys, semantic, default in SLOTS:
            b = bind(next((info[k] for k in keys if info.get(k)), None), semantic) or default
            if b:
                slots[slot] = b
        glow = real(emis) and src(emis) is not None
        two = techset_two_sided(techset)
        cut = (not glow and not see and not baked and two is True and cs is not None and alpha_shape(cs) is not None)
        notes = []
        if glow:
            shader = 'lit_emissive_transparent' if see else 'lit_emissive'
        elif see:
            shader = 'lit_transparent'
        elif 'specColorMap' in slots or ('cosinePowerMap' in slots and 'occMap' in slots):
            shader = 'lit_advanced'
        elif 'cosinePowerMap' in slots or slots.get('normalMap', '$identitynormalmap') != '$identitynormalmap':
            shader = 'lit_plus'
        else:
            shader = 'lit'
        if glow:
            slots['colorMap00'] = self._image(src(emis), 'diffuseMap')
        if cut:          # Cold War's alpha-tested foliage / card shaders: BO3's alpha-test type of the same family
            shader = {'lit': 'lit_alphatest', 'lit_plus': 'lit_alphatest_plus', 'lit_advanced': 'lit_alphatest_advanced'}[shader]
            if slots.pop('detailMap', None):
                notes.append('detail map dropped: BO3\'s alpha-test types have no detail slot')
        elif 'detailMap' in slots and shader in ('lit_advanced', 'lit_plus'):
            shader = 'lit_detail_advanced' if shader == 'lit_advanced' else 'lit_detail_plus'
        elif shader == 'lit_transparent' and ('specColorMap' in slots or 'cosinePowerMap' in slots):
            shader = 'lit_transparent_advanced'
        extra = {}
        if two is True and not shader.startswith('lit_emissive'):
            from . import convert
            twin = convert.nocull_twin(shader)
            if twin:
                shader = twin
                extra['doubleSidedLighting'] = '1'
            else:
                notes.append('Cold War draws it two-sided; %s has no two-sided twin: one-sided' % shader)
        from . import planner
        cat = (planner.BO3_T.get(shader) or {}).get('category') or CATEGORY.get(shader, 'Geometry')
        tint = _tint(values['colorTint']) if values.get('colorTint') else '1 1 1 1'
        p = dict(materialType=shader, materialCategory=cat, template='material.template', colorMap=im, colorTint=tint, surfaceType='<none>',
                 usage='<not in editor>', noCastShadow='1', **slots, **extra)
        if 'alphaRevealMap' in slots:
            p.update(alphaRevealRamp='0.5', alphaRevealSoftEdge='0.01')
        if 'detailMap' in slots:
            p.update(detailScaleX='8', detailScaleY='8')
        if shader.startswith('lit_emissive'):
            p['scaleRGB'] = '8'
        moves = sorted(k for k in list(info) + consts if any(w.lower() in k.lower() for w in MOTION))
        if moves:
            self.moving.add(mat)
        self.materials[new] = p
        self.records[new] = dict(cold_war_material=mat, cold_war_techset=techset, type=shader, see_through=see, glows=glow, alpha_baked=bool(baked),
                                 cut_out=cut, two_sided=two, cold_war_motion=moves, cold_war_slots=info, limitations=notes)
        return new

    def model(self, token, cw_name):
        folder = self.eff / 'models' / token
        f = folder / (token + '.xmodel_bin')
        if not f.is_file():
            return None
        try:
            h = int(token.rsplit('_', 1)[-1], 16) & M60
            new = 'cw_fxm_%015x' % h
        except ValueError:
            new = 'cw_fxm_' + token
        if new in self.xmodels:
            return new
        dst = self.out / 'bo3' / 'model_export' / 'cold_war' / self.name / 'fx' / (new + '.xmodel_bin')
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(f, dst)
        mats = sorted(x.stem for x in (folder / '_mat_info').glob('*.txt')) if (folder / '_mat_info').is_dir() else []
        skin = ''
        for m in mats:
            n = self.material(folder, m)
            if n:
                skin += '%s %s\\r\\n' % (m, n)
        if not mats:
            self.no_text.append(cw_name or token)
        self.xmodels[new] = dict(XMODEL, filename='cold_war\\\\%s\\\\fx\\\\%s.xmodel_bin' % (self.name, new), skinOverride=skin)
        return new

    def write_gdt(self):
        if not self.xmodels:
            return None
        gdt = self.out / 'bo3' / 'source_data' / ('%s_cw_fx_models.gdt' % self.name)
        gdt.parent.mkdir(parents=True, exist_ok=True)
        body = ''
        for kind, entries in (('image', self.images), ('material', self.materials), ('xmodel', self.xmodels)):
            for n, p in sorted(entries.items()):
                body += '\t"%s" ( "%s.gdf" )\n\t{\n%s\t}\n' % (n, kind, ''.join('\t\t"%s" "%s"\n' % kv for kv in sorted(p.items())))
        gdt.write_text('{\n' + body + '}\n', encoding='utf8', newline='\r\n')
        return gdt


def refresh_materials(root, name, eff_dir, say=print, backup=None):
    """(2026-12-15, patch step 'fx_models') the effect models' MATERIALS of a package's bo3 folder or an installed Black Ops III made again with
    today's rule (cut-outs and two-sided from Cold War's techset table, no Cold War built-in names in BO3 slots, Cold War's tint): the material
    entries of <map>_cw_fx_models.gdt are replaced IN PLACE; model files, pictures, image entries and effect files are not touched. A material
    whose new entry names a picture the GDT does not define keeps its old entry (said). backup: a folder; the GDT is copied there first.
    -> dict(gdt, changed {old type -> new type: n}, same, kept [why], missing)"""
    import re
    import tempfile
    root, eff_dir = Path(root), Path(eff_dir)
    gdts = sorted(root.joinpath('source_data').rglob('%s_cw_fx_models.gdt' % name)) if root.joinpath('source_data').is_dir() else []
    if not gdts:
        return dict(gdt=None, changed={}, same=0, kept=[], missing='no %s_cw_fx_models.gdt under %s' % (name, root))
    try:
        names = json.loads((eff_dir / 'models.json').read_text(encoding='utf8'))
    except (OSError, ValueError):
        return dict(gdt=str(gdts[0]), changed={}, same=0, kept=[], missing='the map cache has no effect models (%s): read the map again' % eff_dir)
    with tempfile.TemporaryDirectory() as td:
        c = Models(eff_dir, Path(td), name)
        for tok, cw in sorted(names.items()):
            c.model(tok, cw)
        new_mats, img_keys = dict(c.materials), set(c.images)
    gdt = gdts[0]
    raw = gdt.read_bytes()
    nl = '\r\n' if b'\r\n' in raw else '\n'
    text = raw.decode('utf8')
    ent = re.compile(r'^\t"([^"\n]+)" \( "(xmodel|material|image)\.gdf" \)\r?\n\t\{\r?\n(.*?)^\t\}\r?\n', re.M | re.S)
    kv = re.compile(r'^\t\t"([^"]+)" "([^"]*)"\r?$', re.M)
    defined = {m.group(1) for m in ent.finditer(text) if m.group(2) == 'image'}
    out, last, rep = [], 0, dict(gdt=str(gdt), changed={}, same=0, kept=[], missing=None)
    for m in ent.finditer(text):
        n, kind = m.group(1), m.group(2)
        if kind != 'material' or n not in new_mats:
            continue
        p = new_mats[n]
        need = {v for v in p.values() if v in img_keys}
        if not need <= defined:
            rep['kept'].append('%s: needs pictures the GDT does not define (%s): old entry kept' % (n, ', '.join(sorted(need - defined))))
            continue
        old = dict(kv.findall(m.group(3)))
        if old == {k: str(v) for k, v in p.items()}:
            rep['same'] += 1
            continue
        k = '%s -> %s' % (old.get('materialType'), p['materialType'])
        rep['changed'][k] = rep['changed'].get(k, 0) + 1
        body = ''.join('\t\t"%s" "%s"%s' % (a, b, nl) for a, b in sorted(p.items()))
        out += [text[last:m.start()], '\t"%s" ( "material.gdf" )%s\t{%s%s\t}%s' % (n, nl, nl, body, nl)]
        last = m.end()
    if not rep['changed']:
        say('fx models: materials already as today\'s rule makes them (%d same) in %s' % (rep['same'], gdt))
        return rep
    out.append(text[last:])
    if backup:
        b = Path(backup) / gdt.relative_to(root)
        if not b.exists():
            b.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(gdt, b)
    gdt.write_bytes(''.join(out).encode('utf8'))
    say('fx models: %d effect-model materials made again (%s), %d already right, in %s' % (
        sum(rep['changed'].values()), ', '.join('%s x%d' % kv_ for kv_ in sorted(rep['changed'].items())), rep['same'], gdt))
    for k in rep['kept']:
        say('   !! fx models: %s' % k)
    return rep


def missing_tokens(eff_dir):
    """the models the effect files draw (their _assets.txt) that the Map Kit cache has no model file of"""
    eff_dir = Path(eff_dir)
    want = set()
    for al in eff_dir.glob('*_assets.txt'):
        for line in al.read_text(encoding='utf8', errors='replace').splitlines():
            if line.startswith('xmodel,'):
                want.add(line.split(',', 1)[1].strip().split(' ')[0])
    have = {d.name for d in (eff_dir / 'models').iterdir() if (d / (d.name + '.xmodel_bin')).is_file()} if (eff_dir / 'models').is_dir() else set()
    return sorted(want - have)


def convert(eff_dir, out, name, say=print, extra=None):
    """-> ({name in the effect files: Black Ops 3 model}, [not-exportable-yet rows], report). The effect files in <out>/bo3/share/raw/fx are rewritten."""
    import re
    eff_dir, out = Path(eff_dir), Path(out)
    try:
        names = json.loads((eff_dir / 'models.json').read_text(encoding='utf8'))
    except (OSError, ValueError):
        return {}, [dict(what='the models the effects draw (fx props)', why='THIS MAP WAS READ BEFORE THE TOOL SAVED THEM: read the map again with the game on it (Prepare), then export again. Until then those effect parts draw nothing')], {}
    c = Models(eff_dir, out, name)
    made = {}
    for tok, cw in sorted(names.items()):
        n = c.model(tok, cw)
        if n:
            made[tok] = n
    for tok, n in (extra or {}).items():          # models the game did not give, exported from the game files (offline) by the caller
        made.setdefault(tok, n)
    raw = out / 'bo3' / 'share' / 'raw' / 'fx'
    asked, missing = set(), set()
    for f in sorted(raw.rglob('*.efx')):
        text = f.read_text(encoding='utf8', errors='replace')

        def visual(m):
            def val(v):
                asked.add(v.group(1))
                if v.group(1) in made:
                    return '"%s"' % made[v.group(1)]
                missing.add(v.group(1))
                return ''          # a model that is not there would stop the effect from linking: the slot is left empty and said
            return '\tmodel\n\t{' + re.sub(r'"([^"]*)"', val, m.group(1)) + '\t};'
        new = re.sub(r'\tmodel\s*\{(.*?)\t\};', visual, text, flags=re.S)
        if new != text:
            f.write_text(new, encoding='utf8', newline='')
    c.write_gdt()
    kinds = collections.Counter(r['type'] for r in c.records.values())
    say('   fx props (models the effects draw): %d of %d put in the package with %d materials and %d pictures' % (len(made), len(asked | set(names)), len(c.materials), len(c.images)))
    for k, n in kinds.most_common():
        say('      %-38s %d' % (k, n))
    notes = []
    if missing:
        notes.append(dict(what='%d models the effects draw' % len(missing), why='they were not exported from the game: their slot in the effect is left empty (%s)' % ', '.join(sorted(missing)[:8])))
    if c.no_text:
        notes.append(dict(what='the materials of %d fx prop models' % len(c.no_text), why='no material text came with them: they keep the material names of the model file, which this package does not define (%s)' % ', '.join(sorted(c.no_text)[:8])))
    if c.translated:
        say('      %d moving materials on the scroll / portal types of their Cold War shader family (shipped with the package)' % len(c.translated))
    if c.moving:
        notes.append(dict(what='the motion of %d fx prop materials' % len(c.moving), why='their Cold War shader family is not one the tool knows: they come out still (fx_models_report.json lists them)'))
    if c.no_colour:
        notes.append(dict(what='the colour of %d fx prop materials' % len(c.no_colour), why='they bind no colour picture that was exported: they are white (%s)' % ', '.join(sorted(c.no_colour)[:8])))
    rep = dict(schema='cw-bo3-fx-models-v1', models={k: dict(bo3=v, cold_war=names.get(k)) for k, v in made.items()}, materials=c.records, by_type=dict(kinds))
    return made, notes, rep
