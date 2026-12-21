"""BO4 static models -> Black Ops 3 mod-tools source: XMODEL_EXPORT / XMODEL_BIN, PNG images and one GDT with the
xmodel, material and image entries (each material with its BO3 materialType), laid out like the BO3 folder:

    <out>/model_export/<set>/<model>/<model>_LOD0.XMODEL_BIN
    <out>/texture_assets/<set>/<image>.png
    <out>/source_data/<set>.gdt
    <out>/map_source/_prefabs/<set>/<set>_gallery.map      (optional: every exported model on a floor grid)
    <out>/export_report.json                                (per material: type, why, constants written)

Every "RULE" comment below is one translation rule; README.md lists them with the reason for each.
"""
import collections
import hashlib
import io
import json
import math
import re
import shutil
import struct
import subprocess
import uuid
from pathlib import Path

import numpy as np
from PIL import Image

from .rules import authored, signature

PROPERTY_SEMANTIC = {'colorMap': 'diffuseMap', 'normalMap': 'normalMap', 'detailMap': 'normalMap', 'cosinePowerMap': 'glossMap', 'occMap': 'occlusionMap',
                     'specColorMap': 'specularMap', 'alphaRevealMap': 'revealMap', 'alphaMap': 'revealMap', 'tintMask': 'revealMap'}
SEMANTIC_TAG = {'diffuseMap': 'col', 'normalMap': 'nml', 'glossMap': 'gls', 'occlusionMap': 'occ', 'specularMap': 'spc', 'specularMask': 'spm', 'revealMap': 'rvl'}
# which stock techset names a BO4 family may take when matched by inputs: (any of these words, none of these)
FAMILY_WORDS = {'?bo4:decal': (('decal',), ('emissive', 'scroll', 'water', 'flow', 'camo')),
                '?bo4:opaque': (('lit',), ('decal', 'transparent', 'alphatest', 'emissive', 'scroll', 'water', 'camo', 'glass', 'hair', 'skin', 'eye')),
                '?bo4:alphatest': (('alphatest', 'vegetation', 'backlit'), ('decal', 'emissive', 'scroll', 'water', 'camo', 'hair')),
                '?bo4:forward': (('transparent', 'glass'), ('decal', 'scroll', 'water', 'camo', 'hair')),
                '?bo4:emissive': (('emissive',), ('decal', 'water', 'camo')),
                '?bo4:water': (('water',), ('camo',))}
# sRGB DXGI formats are written as their UNORM twins (same bytes; Pillow reads only those)
UNORM_TWIN = {72: 71, 75: 74, 78: 77, 99: 98, 29: 28}


def to_srgb(x):
    return 12.92 * x if x <= 0.0031308 else 1.055 * x ** (1 / 2.4) - 0.055


def short(name, limit=63):
    return name if len(name) <= limit else name[:limit - 9] + '_' + hashlib.md5(name.encode()).hexdigest()[:8]


def dds_bytes(t, data):
    head = bytearray(128)
    head[0:4] = b'DDS '
    struct.pack_into('<7I', head, 4, 124, 0x1007, t.height, t.width, t.size[0], 0, 1)
    struct.pack_into('<II4s', head, 76, 32, 4, b'DX10')
    struct.pack_into('<I', head, 108, 0x1000)
    return bytes(head) + struct.pack('<5I', UNORM_TWIN.get(t.dxgiFormat, t.dxgiFormat), 3, 0, 1, 0) + data


def model_rows(reader, names):
    """The selector's list: every static model of the loaded map, with whether it can be exported and why not."""
    rows = []
    for key, m in reader.models.items():
        lod0 = m['lods'][0] if m['lods'] else []
        why = ''
        if not lod0 or not sum(s['triangles'] for s in lod0):
            why = 'no mesh'
        elif m['bones'] > 1:
            why = 'rigged (static export only)'
        elif not all(reader.materials.get(s['material'], {}).get('family') for s in lod0):
            why = 'a material did not read'
        known = names.get(key.split('_')[-1])
        rows.append({'key': key, 'name': known or 'xmodel_' + key.split('_')[-1], 'named': bool(known), 'triangles': sum(s['triangles'] for s in lod0),
                     'materials': len({s['material'] for s in lod0}), 'placements': m['placements'],
                     'size': round(max((b - a for a, b in zip(m['mins'], m['maxs'])), default=0), 1), 'skip': why})
    rows.sort(key=lambda r: (bool(r['skip']), not r['named'], r['name']))
    return rows


class Exporter:
    def __init__(self, reader, rules, names, out_root, set_name='', prefix='', bo3_root=None, progress=None, cancelled=None):
        self.reader, self.rules, self.names = reader, rules, names
        self.out = Path(out_root)
        self.prefix = prefix or ''        # asset-name prefix: none by default (assets keep their BO4 names)
        self.set = set_name or (self.prefix + reader.map if self.prefix else 'bo4_' + reader.map)   # folder / GDT / prefab name, not an asset name
        self.bo3 = Path(bo3_root) if bo3_root else None
        self.progress = progress or (lambda stage, done, total, text='': None)
        self.cancelled = cancelled or (lambda: False)
        self.gdt = collections.OrderedDict()
        self.report, self.images, self.image_fail = [], {}, []
        self.no_colour, self.spec_moved = [], []
        self.tex_dir = self.out / 'texture_assets' / self.set
        L = rules.learned
        votes = collections.defaultdict(collections.Counter)
        for per_type in L.get('constant_keys_by_type', {}).values():
            for c, v in per_type.items():
                votes[c][v['key']] += v['agree']
        self.constant_key_any = {c: {'key': k.most_common(1)[0][0]} for c, k in votes.items()}

    # ---- images
    def image_asset(self, image, prop, slot='', mtype='', declared_semantic=None):
        R, L = self.rules, self.rules.learned
        if image.startswith('$'):
            return image
        # RULE image-per-usage: BO3 rejects one image asset bound under two usages, so an image used as, say, a detail
        # normal and a colour layer becomes two assets. The usage is the one BO3's stock techsets declare for the shader
        # input of that name.
        semantic = R.input_semantics.get(slot) or PROPERTY_SEMANTIC.get(prop) or (L['image_template_by_property'].get(prop) or {}).get('semantic') or 'diffuseMap'
        # RULE spec-usage: BO3's *_fullspec types read specColorMap as a colour (specularMap); every other type as a mask.
        if prop == 'specColorMap' and semantic in ('specularMask', 'specularMap'):
            semantic = 'specularMap' if 'fullspec' in mtype else 'specularMask'
        # the type's own declaration for this input wins over all of the above
        if declared_semantic and declared_semantic not in ('One Channel', 'Custom'):
            semantic = declared_semantic
        key = (image, semantic)
        if key in self.images:
            return self.images[key]
        base = image.split('|')[0].replace(':invert', '')
        known = self.names.get(base.split(':')[-1])
        tag = hashlib.md5(image.encode()).hexdigest()[:6] if ('|' in image or ':invert' in image or 'solid:' in image) else ''
        name = short(self.prefix + (known or 'i_' + base.split(':')[-1]) + ('_' + tag if tag else ''))
        if any(k[0] == image for k in self.images):
            name = short(name + '_' + SEMANTIC_TAG.get(semantic, semantic[:4].lower()))
        got = self.reader.image(image)
        if not got:
            self.image_fail.append(image)
            self.images[key] = ''
            return ''
        t, data = got
        try:
            im = Image.open(io.BytesIO(dds_bytes(t, data)))
            im.load()
            if semantic == 'normalMap':
                # RULE normal-z: a BO4 normal map holds x, y in red, green and a gloss-variance value in blue. BO3's image
                # converter takes blue as the normal's z and computes the variance itself, so blue is rebuilt from x, y.
                a = np.asarray(im.convert('RGB'), dtype=np.float32)
                x, y = a[..., 0] / 127.5 - 1, a[..., 1] / 127.5 - 1
                a[..., 2] = (np.sqrt(np.clip(1 - x * x - y * y, 0, 1)) * 0.5 + 0.5) * 255
                im = Image.fromarray(np.clip(a + 0.5, 0, 255).astype(np.uint8), 'RGB')
            elif semantic != 'diffuseMap' and im.mode == 'RGBA' and im.getextrema()[3][0] == 255:
                im = im.convert('RGB')
            self.tex_dir.mkdir(parents=True, exist_ok=True)
            im.save(self.tex_dir / (name + '.png'))
        except Exception as error:
            self.image_fail.append(f'{image}: DXGI {t.dxgiFormat} {error}')
            self.images[key] = ''
            return ''
        settings = next((s for s in L['image_settings_by_semantic'].get(semantic, []) if s['coreSemantic']), {'coreSemantic': '', 'compressionMethod': 'compressed'})
        compression = settings['compressionMethod']
        if semantic == 'diffuseMap':
            # RULE colour-alpha: a colour map whose alpha channel carries anything keeps it (cut-outs, decal coverage)
            has_alpha = im.mode == 'RGBA' and im.getextrema()[3][0] < 255
            compression, core = ('compressed high color' if has_alpha else 'compressed no alpha'), 'sRGB3chAlpha'
        else:
            core = settings['coreSemantic']
        self.gdt[name] = ('image', {'baseImage': f'texture_assets\\\\{self.set}\\\\{name}.png', 'compressionMethod': compression, 'coreSemantic': core,
                                    'imageType': 'Texture', 'semantic': semantic, 'streamable': '1', 'type': 'image'})
        self.images[key] = name
        return name

    # ---- materials
    def material_asset(self, key):
        R, L = self.rules, self.rules.learned
        TECH, STOCK, STOCK_USE = R.tech, R.stock, R.stock_builtins
        # (BO4 material names are not recoverable from the offline read: named by map and BO4 material index)
        name = short(self.prefix + 'mtl_' + self.reader.map + '_' + key.split('_')[-1])
        if name in self.gdt:
            return name
        r = self.reader.materials[key]
        sig = signature(r)
        learned = L['types_by_signature'].get(sig)
        want = set(authored(r))
        words = FAMILY_WORDS.get(r.get('family'), (('lit',), ()))

        def candidates(need):
            return [(n, i) for n, i in TECH.items() if n in STOCK and n in STOCK_USE and need <= set(i)
                    and any(w in n for w in words[0]) and not any(w in n for w in words[1])]
        if learned:
            # RULE type-by-signature: the type a finished port uses for the same BO4 family and authored inputs
            mtype = max(learned, key=learned.get)   # the type most of the port's materials with this signature use
            basis = f'signature seen {sum(learned.values())}x in {L["learned_from"]}: ' + ', '.join(f'{k} {v}' for k, v in list(learned.items())[:3])
        else:
            # RULE type-by-inputs: BO4 kept BO3's shader-input names, so for a signature no port has shown, the stock BO3
            # techset of the same family whose inputs cover every authored slot with the fewest unused ones is the match
            # (BO4 "decal | alphaMaskMap aoMap normalMap" is exactly BO3's lit_decal_normal_ao).
            # RULE types-need-stock: only a techset that a shipped BO3 material uses is a candidate.
            fits = [(len(set(i) - want - {'thermalHeatmap'}), len(n), n) for n, i in candidates(want)]
            if fits:
                mtype = min(fits)[2]
                basis = f'INPUT MATCH: signature not seen in a port; stock techset with the same inputs ({len(fits)} candidates)'
            else:
                family = L['types_by_family'].get(r.get('family'), {'lit': 0})
                mtype = max(family, key=family.get)
                basis = 'FALLBACK: signature not seen and no stock techset has these inputs; most common type of the family'
        # RULE spec-input: BO4 binds a specular mask to every material; left at a non-black default ($white_specular = fully
        # metallic) or authored, it shapes the surface together with specColorTint. A type without a specColorMap input
        # drops it and the metal renders as a dark dielectric. Such a material moves to the stock type of the same line
        # that has the input (lit_micro_tile_blend_plus -> lit_micro_tile_blend_advanced).
        spec_image = r.get('slots', {}).get('specColorMap', {}).get('image', '')
        spec_name = spec_image if spec_image.startswith('$') else R.default_by_hash.get(spec_image.split('|')[0])
        spec_matters = bool(spec_image) and spec_name not in ('$black_specular', '$black', '$black_color') and 'specColorTint' in r.get('constants', {})
        if spec_matters and 'specColorMap' not in TECH.get(mtype, {'specColorMap': 1}):
            stem = re.sub(r'_(plus|advanced|fullspec)$', '', mtype)
            need = want | {'specColorMap'}
            fits = [(not n.startswith(stem), len(set(i) - need - {'thermalHeatmap'}), len(n), n) for n, i in candidates(need)]
            if fits:
                basis += f'; SPEC INPUT: {mtype} has no specColorMap input, BO4 spec mask is {spec_name or "authored"}'
                mtype = min(fits)[3]
                self.spec_moved.append(name)
        # RULE minimal-entry: only what BO4 authored is written; nothing is copied from another material
        entry = {'template': 'material.template', 'materialCategory': 'Geometry', 'materialType': mtype, 'usage': '<not in editor>'}
        # RULE techset-catalogue: the type's own inputs give, per shader input, the GDT field, the default image and the usage
        textures = TECH.get(mtype) or {k: {'property': v[0], 'default': v[1], 'semantic': None} for k, v in R.bindings.get(mtype, {}).items()}
        # RULE stock-defaults: every texture field of the type is written; an unused one takes the code image BO3's own
        # shipped materials of this type use most in that field (a techset's declared default can have the wrong usage:
        # BO3's linker rejects "$white" in a multipleMask input and "$black_reveal" in a thicknessMap input).
        stock_fields = STOCK_USE.get(mtype, {})
        for b in textures.values():
            if not b.get('property'):
                continue
            used = stock_fields.get(b['property'], {})
            entry[b['property']] = max(used, key=used.get) if used else b.get('default', '')
        unplaced, taken = [], {}
        for slot, s in sorted(r.get('slots', {}).items(), key=lambda kv: kv[0] not in textures):
            # RULE slot-property: the type's own techset names the GDT property of a slot; where the type has no slot of
            # that name, the property a port used for it (learned), unless an authored slot already holds that property
            prop = textures.get(slot, {}).get('property') or L['property_by_type_slot'].get(mtype + ' | ' + slot)
            is_authored = slot in authored(r)
            if not prop or (prop in taken and taken[prop] != s['image']):
                if is_authored and taken.get(prop) != s['image']:
                    unplaced.append(slot)
                continue
            if not is_authored and not s['image'].startswith('bo4img:solid:'):
                # RULE carry-defaults: a slot BO4 leaves at one of its engine defaults keeps THAT default by name when BO3
                # has a code image of the same name and BO3's own materials of the type use it in that very field
                default_name = s['image'] if s['image'].startswith('$') else R.default_by_hash.get(s['image'].split('|')[0])
                fits_field = not stock_fields or default_name in stock_fields.get(prop, {})
                if default_name in R.code_images and fits_field:
                    entry[prop] = default_name
                    taken[prop] = s['image']
                continue
            asset = self.image_asset(s['image'], prop, slot, mtype, textures.get(slot, {}).get('semantic'))
            if asset:
                entry[prop] = asset
                taken[prop] = s['image']
        # RULE no-colour: a BO4 material with no colour input at all draws black there (transparent black on the forward,
        # i.e. glass, family). BO3's type default is opaque white, so the black is written explicitly.
        # (not on decals: a decal without a colour input is a normal-only decal, which must not paint black)
        colour_prop = textures.get('colorMap', {}).get('property')
        if colour_prop and 'colorMap' not in r.get('slots', {}) and colour_prop not in taken and r.get('family') != '?bo4:decal':
            entry[colour_prop] = '$blacktransparent_color' if r.get('family') == '?bo4:forward' else '$black_color'
            self.no_colour.append(name)
        # RULE tint: BO4 holds the tint linear, a GDT takes sRGB
        tint = r.get('constants', {}).get('colorTint')
        if tint:
            entry['colorTint'] = ' '.join(f'{to_srgb(max(0.0, x)):.6f}' for x in tint[:3]) + ' 1'
        # RULE constants: a BO4 constant goes to the GDT key that held the same number in a port (learned per type)
        applied = {}
        for cname, values in r.get('constants', {}).items():
            for ci, value in enumerate(values):
                rule = L.get('constant_keys_by_type', {}).get(mtype, {}).get(f'{cname}[{ci}]') or self.constant_key_any.get(f'{cname}[{ci}]')
                if rule:
                    entry[rule['key']] = f'{value:g}'
                    applied[f'{cname}[{ci}]'] = rule['key']
        # RULE same-name constants: BO4 kept BO3's constant names. A constant whose name is a GDT material field is
        # written to that field: colours converted linear -> sRGB, floats as they are.
        for cname, values in r.get('constants', {}).items():
            field = R.gdt_fields.get(cname.lower())
            if not field or field[0] in entry or any(k.startswith(cname + '[') for k in applied):
                continue
            entry[field[0]] = (' '.join(f'{to_srgb(max(0.0, x)):.6f}' for x in values[:3]) + ' 1') if field[1] == 'Color' else f'{values[0]:g}'
            applied[cname] = field[0]
        self.gdt[name] = ('material', entry)
        self.report.append({'material': name, 'bo4': key, 'family': r.get('family'), 'signature': sig, 'materialType': mtype, 'basis': basis,
                            'slots_without_a_property_in_this_type': unplaced, 'constants': r.get('constants', {}), 'constants_written': applied})
        return name

    # ---- geometry
    def model_asset(self, key):
        import ctypes as C
        m = self.reader.model(key)
        known = self.names.get(key.split('_')[-1])
        name = short(self.prefix + (known or 'xmodel_' + key.split('_')[-1]))
        lod = m.lods[0]
        verts, faces, mats = [], [], []
        for s in range(lod.surfaceCount):
            sf = lod.surfaces[s]
            material = self.material_asset((sf.material or b'').decode())
            if material not in mats:
                mats.append(material)
            pos = struct.unpack(f'<{sf.vertexCount * 3}f', C.string_at(sf.positions, sf.vertexCount * 12))
            # vertex record, 16 bytes: RGBA8 colour, half2 UV, normal and tangent as unsigned 10:10:10
            info = C.string_at(sf.vertexInfo, sf.vertexCount * 16)
            idx = struct.unpack(f'<{sf.triCount * 3}H', C.string_at(sf.indices, sf.triCount * 6))
            first = len(verts)
            for v in range(sf.vertexCount):
                r_, g_, b_, a_, u, w, n, _t = struct.unpack_from('<4B2eII', info, v * 16)
                nx, ny, nz = ((n >> sh & 0x3ff) / 1023 * 2 - 1 for sh in (0, 10, 20))
                length = math.sqrt(nx * nx + ny * ny + nz * nz) or 1.0
                verts.append((pos[v * 3], pos[v * 3 + 1], pos[v * 3 + 2], nx / length, ny / length, nz / length, r_ / 255, g_ / 255, b_ / 255, a_ / 255, u, w))
            mat_index = mats.index(material)
            for f in range(sf.triCount):
                faces.append((s, mat_index, first + idx[f * 3 + 2], first + idx[f * 3], first + idx[f * 3 + 1]))
        out = ['// Black Ops 4 offline export (Greyhound plugin bo4-offline-export)', 'MODEL', 'VERSION 6', '', 'NUMBONES 1', 'BONE 0 -1 "tag_origin"', '', 'BONE 0',
               'OFFSET 0.000000, 0.000000, 0.000000', 'SCALE 1.000000, 1.000000, 1.000000', 'X 1.000000, 0.000000, 0.000000', 'Y 0.000000, 1.000000, 0.000000',
               'Z 0.000000, 0.000000, 1.000000', '', f'NUMVERTS {len(verts)}']
        for i, v in enumerate(verts):
            out += [f'VERT {i}', f'OFFSET {v[0]:f}, {v[1]:f}, {v[2]:f}', 'BONES 1', 'BONE 0 1.000000', '']
        out.append(f'NUMFACES {len(faces)}')
        for obj, mat, a, b, c in faces:
            out.append(f'TRI {obj} {mat} 0 0')
            for i in (a, b, c):
                v = verts[i]
                out += [f'VERT {i}', f'NORMAL {v[3]:f} {v[4]:f} {v[5]:f}', f'COLOR {v[6]:f} {v[7]:f} {v[8]:f} {v[9]:f}', f'UV 1 {v[10]:f} {v[11]:f}']
        out += ['', f'NUMOBJECTS {lod.surfaceCount}'] + [f'OBJECT {s} "surf_{s}"' for s in range(lod.surfaceCount)] + ['', f'NUMMATERIALS {len(mats)}']
        for i, mat in enumerate(mats):
            out += [f'MATERIAL {i} "{mat}" "Lambert" "color"', 'COLOR 0.000000 0.000000 0.000000 1.000000', 'TRANSPARENCY 0.000000 0.000000 0.000000 1.000000',
                    'AMBIENTCOLOR 0.000000 0.000000 0.000000 1.000000', 'INCANDESCENCE 0.000000 0.000000 0.000000 1.000000', 'COEFFS 0.800000 0.000000',
                    'GLOW 0.000000 0', 'REFRACTIVE 6 1.000000', 'SPECULARCOLOR -1.000000 -1.000000 -1.000000 1.000000',
                    'REFLECTIVECOLOR -1.000000 -1.000000 -1.000000 1.000000', 'REFLECTIVE -1 -1.000000', 'BLINN -1.000000 -1.000000', 'PHONG -1.000000', '']
        folder = self.out / 'model_export' / self.set / name
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f'{name}_LOD0.XMODEL_EXPORT').write_text('\n'.join(out) + '\n', newline='\n')
        return {'model': name, 'bo4': key, 'mins': list(m.mins), 'maxs': list(m.maxs), 'triangles': len(faces), 'materials': mats, 'folder': str(folder),
                'placements_in_map': self.reader.models[key]['placements']}

    def _to_bin(self, p):
        tool = self.bo3 / 'bin' / 'export2bin.exe'
        folder = Path(p['folder'])
        r = subprocess.run([str(tool), '/nt=4', '*.XMODEL_EXPORT'], cwd=str(folder), capture_output=True, text=True, creationflags=0x08000000)
        p['bin'] = (folder / f'{p["model"]}_LOD0.XMODEL_BIN').is_file()
        if p['bin']:
            (folder / f'{p["model"]}_LOD0.XMODEL_EXPORT').unlink(missing_ok=True)   # the BIN replaces the (much larger) text file
        else:
            p['export2bin'] = (r.stdout + r.stderr)[-200:]
            p['path_too_long'] = len(str(folder / f'{p["model"]}_LOD0.XMODEL_EXPORT')) > 250

    # ---- everything
    def export(self, keys, gallery=True):
        placed = []
        for i, key in enumerate(keys):
            if self.cancelled():
                break
            self.progress('models', i, len(keys), key)
            placed.append(self.model_asset(key))
        self.progress('models', len(placed), len(keys))
        can_convert = bool(self.bo3 and (self.bo3 / 'bin' / 'export2bin.exe').is_file())
        if can_convert and placed:
            # one at a time (export2bin already uses four threads per model)
            for done, p in enumerate(placed):
                if self.cancelled():
                    break
                self._to_bin(p)
                self.progress('convert', done + 1, len(placed))
        for p in placed:
            ext = 'XMODEL_BIN' if p.get('bin') else 'XMODEL_EXPORT'
            self.gdt[p['model']] = ('xmodel', {'filename': f'{self.set}\\\\{p["model"]}\\\\{p["model"]}_LOD0.{ext}', 'type': 'rigid', 'scale': '1', 'BulletCollisionLOD': 'None'})
        lines = ['{']
        for name, (kind, props) in self.gdt.items():
            lines += [f'\t"{name}" ( "{kind}.gdf" )', '\t{'] + [f'\t\t"{k}" "{v}"' for k, v in props.items()] + ['\t}']
        lines.append('}')
        gdt_path = self.out / 'source_data' / f'{self.set}.gdt'
        gdt_path.parent.mkdir(parents=True, exist_ok=True)
        gdt_path.write_text('\n'.join(lines) + '\n', newline='\r\n')
        map_path = None
        if gallery and placed:
            # every model standing on z = 0 in rows on a floor grid, sorted by size
            placed.sort(key=lambda p: max(p['maxs'][0] - p['mins'][0], p['maxs'][1] - p['mins'][1]))
            ents = ['iwmap 4', '"000_Global" flags  active', '// entity 0', '{', '"classname" "worldspawn"', '}']
            x = y = row_depth = 0.0
            per_row = max(1, int(math.ceil(math.sqrt(len(placed)))))
            for i, p in enumerate(placed):
                w, d = p['maxs'][0] - p['mins'][0], p['maxs'][1] - p['mins'][1]
                if i and i % per_row == 0:
                    x, y, row_depth = 0.0, y + row_depth + 96, 0.0
                origin = (x - p['mins'][0], y - p['mins'][1], -p['mins'][2])
                guid = str(uuid.uuid5(uuid.NAMESPACE_URL, p['model'])).upper()
                ents += [f'// entity {i + 1}', '{', f'guid "{{{guid}}}"', '"classname" "misc_model"', '"angles" "0 0 0"', f'"model" "{p["model"]}"',
                         f'"origin" "{origin[0]:.3f} {origin[1]:.3f} {origin[2]:.3f}"', '"static" "1"', '}']
                x += w + 64
                row_depth = max(row_depth, d)
            map_path = self.out / 'map_source' / '_prefabs' / self.set / f'{self.set}_gallery.map'
            map_path.parent.mkdir(parents=True, exist_ok=True)
            map_path.write_text('\n'.join(ents) + '\n', newline='\r\n')
        types = collections.Counter(r['materialType'] for r in self.report)
        basis = collections.Counter('learned' if r['basis'].startswith('signature') else 'input match' if r['basis'].startswith('INPUT') else 'fallback' for r in self.report)
        summary = {'map': self.reader.map, 'set': self.set, 'prefix': self.prefix, 'folder': str(self.out), 'gdt': str(gdt_path), 'prefab': str(map_path) if map_path else '',
                   'models': len(placed), 'models_asked': len(keys), 'converted_to_bin': sum(1 for p in placed if p.get('bin')), 'xmodel_bin': can_convert,
                   'materials': len(self.report), 'material_basis': dict(basis), 'images': sum(1 for v in self.images.values() if v),
                   'images_failed': len(self.image_fail), 'no_colour_materials': len(self.no_colour), 'moved_for_specular': len(self.spec_moved),
                   'types': types.most_common(), 'cancelled': self.cancelled(),
                   # export2bin cannot open a path over Windows' 260 characters: those models stay XMODEL_EXPORT
                   'paths_too_long': sum(1 for p in placed if p.get('path_too_long'))}
        full = dict(summary, model_list=placed, material_list=self.report, image_failures=self.image_fail,
                    not_converted=[p['model'] for p in placed if can_convert and not p.get('bin')])
        (self.out / 'export_report.json').write_text(json.dumps(full, indent=1), encoding='utf-8')
        self.progress('done', len(placed), len(keys))
        return summary


def bo3_tools_busy():
    """Names of running BO3 tools that hold files open (Radiant, the linker, the map compiler, gdtdb)."""
    try:
        out = subprocess.run(['tasklist', '/fo', 'csv', '/nh'], capture_output=True, text=True, creationflags=0x08000000).stdout
    except OSError:
        return []
    names = {line.split('","')[0].strip('"').lower() for line in out.splitlines() if line}
    return sorted(n for n in names if re.match(r'^(radiant.*|linker_modtools|cod2map64|gdtdb)\.exe$', n))


def install_to_bo3(out_root, bo3_root, set_name):
    """Copies one export into the BO3 folder (same relative paths) and refreshes the asset database. Refuses while a
    BO3 tool is running, and never replaces a file that belongs to another set."""
    out_root, bo3_root = Path(out_root), Path(bo3_root)
    busy = bo3_tools_busy()
    if busy:
        return {'ok': False, 'message': 'Close ' + ', '.join(busy) + ' first: it holds the asset database open.'}
    if not (bo3_root / 'gdtdb' / 'gdtdb.exe').is_file():
        return {'ok': False, 'message': f'No Black Ops 3 mod tools in {bo3_root} (gdtdb\\gdtdb.exe is missing).'}
    copied = 0
    for rel in (Path('model_export') / set_name, Path('texture_assets') / set_name, Path('map_source') / '_prefabs' / set_name):
        src, dst = out_root / rel, bo3_root / rel
        if not src.is_dir():
            continue
        if dst.is_dir():
            shutil.rmtree(dst)   # this set's own folder from an earlier export
        shutil.copytree(src, dst)
        copied += sum(1 for p in dst.rglob('*') if p.is_file())
    gdt = out_root / 'source_data' / f'{set_name}.gdt'
    if gdt.is_file():
        shutil.copy2(gdt, bo3_root / 'source_data' / gdt.name)
        copied += 1
    env = dict(__import__('os').environ, TA_GAME_PATH=str(bo3_root) + '\\', TA_TOOLS_PATH=str(bo3_root) + '\\')
    r = subprocess.run([str(bo3_root / 'gdtdb' / 'gdtdb.exe'), '/update'], cwd=str(bo3_root), env=env, capture_output=True, text=True, creationflags=0x08000000)
    text = (r.stdout + r.stderr).strip().splitlines()
    problems = [line for line in text if 'ERROR' in line][:20]
    return {'ok': True, 'files': copied, 'gdtdb': text[-1] if text else '', 'problems': problems,
            'message': f'{copied} files copied into {bo3_root}.' + (f' gdtdb reported {len(problems)} problem(s), e.g. an asset name another GDT already uses.' if problems else '')}
