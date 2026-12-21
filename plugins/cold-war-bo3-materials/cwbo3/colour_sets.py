r"""Cold War's per-placement MATERIAL COLOURS -> model + material copies in Black Ops 3 (2026-12-09).

The user: the oil drums p9_ship_barrel_drum_metal_steel_01 are ORANGE in Cold War, black / white in BO3 (Gas Station, around -620 1250);
"the same issue on ICBM and even Nuketown with the blue mailbox". Cold War's Radiant lets a placed model override its materials' constants
("mco(<material>)::colorTint" ...); the map compile bakes them per placement, the material keeps its default (the drum: layer 2 paint tint
0.032 = near black). Decoded from the game files (research\user_list_20261209\README.md; toolkit cw_const_sets.py): a static model's record
word +0x20 is the first slot of its override set in a list of 28-byte slots {material id, constant hash, value float4} at gfx_map +0x418.
Gas Station: the orange drums = slot 15, colorTint1 (0.617 0.208 0.031) linear.

Black Ops 3 has no per-placement material constants: each distinct (model, overrides) becomes a MODEL COPY <model>_cv<hash> whose files name
MATERIAL COPIES <material>_cv<hash> carrying the overridden fields; the placements are repointed to the model copy. Names are content hashes,
so the same colour of the same material is one copy whatever map or placement asks for it.
Carried: colour constants whose BO3 field has the same name in the material's GDT entry (colorTint, colorTint1..3, specColorTint, specColorTint1..3;
written as BO3 writes them, sRGB of Cold War's linear value). Everything else is SAID (loud) and left at the material's default.

    build(cache, say) -> (doc or None, line)                          the overrides of the map, read once into <cache>/source/const_sets.json
    apply_root(root, name, doc, mapping, say, backup) -> report       one BO3-layout folder (the package's bo3\ or the installed game)
"""
import hashlib
import json
import re
import shutil
import struct
import subprocess
import sys
from pathlib import Path

from . import material_conflicts as MC

FILE = 'const_sets.json'
SCHEMA = 'cw-const-sets-v2'          # v2 (2026-12-13): + 'surfaces', the WORLD surfaces with an override set
TINTS = ('colorTint', 'colorTint1', 'colorTint2', 'colorTint3', 'specColorTint', 'specColorTint1', 'specColorTint2', 'specColorTint3')
SAME_SPOT = 0.25          # units: a prefab misc_model this close to the Cold War placement (same model) is that placement
NAME_MAX = 63             # the linker cuts asset names at 63 characters (memory: Linker: names 63)
XFIELDS = ('filename', 'mediumLod', 'lowLod', 'lowestLod') + tuple('lod%dFile' % i for i in range(4, 10))
ENTRY = re.compile(r'^\t"([^"\n]+)" \( "(xmodel|material)\.gdf" \)\r?\n\t\{\r?\n(.*?)^\t\}\r?\n', re.M | re.S)
KV = re.compile(r'^\t\t"([^"]+)" "([^"]*)"\r?$', re.M)
GDT = '%s_colour_sets.gdt'


def build(cache, say=print):
    """the map's per-placement overrides, read from the game files by THIS export -> (doc or None, one line; '!! ...' when not read)"""
    f = Path(cache) / 'source' / FILE
    f.unlink(missing_ok=True)          # (2026-12-17) read in this export or not at all: never a list an earlier export left in the cache
    from . import gamepictures, vehicles
    probe = gamepictures.probe_folder()
    if probe is None or not (probe / 'cw_const_sets.py').is_file():
        return None, ('!! colour sets: the offline toolkit with cw_const_sets.py is not set up on this install: placements Cold War colours per '
                      'placement (oil drums, mailboxes ...) keep their material\'s default colour')
    zone, why = vehicles.zone_for(cache, say)
    if not zone:
        return None, '!! colour sets: the map\'s zone was not found (%s): per-placement colours NOT carried' % why
    tmp = f.with_name(FILE + '.tmp')
    r = subprocess.run([sys.executable, '-I', str(probe / 'cw_const_sets.py'), zone, '--out', str(tmp), '--plugin', str(Path(__file__).resolve().parents[1])],
                       cwd=str(probe), capture_output=True, text=True, errors='replace')
    if r.returncode or not tmp.is_file():
        last = ' | '.join(((r.stdout or '') + (r.stderr or '')).strip().splitlines()[-2:])[:300]
        tmp.unlink(missing_ok=True)
        return None, '!! colour sets: not read from the game files (zone %s, exit %d: %s): per-placement colours NOT carried' % (zone, r.returncode, last)
    doc = json.loads(tmp.read_text(encoding='utf8'))
    shutil.move(str(tmp), str(f))
    return doc, summary(doc, 'read from the game files (zone %s)' % zone)


def summary(doc, how):
    line = 'colour sets: %d placements with per-placement material overrides, %d sets, %s' % (len(doc.get('placements') or []), len(doc.get('sets') or {}), how)
    for n in doc.get('notes') or []:
        line += '; ' + n
    return line


def srgb_text(v):
    from . import planner
    return ' '.join('%.6f' % planner.linear_to_srgb(x) for x in list(v)[:3]) + ' 1'


def copy_name(base, key):
    h = hashlib.sha1(key.encode('utf8')).hexdigest()[:6]
    suffix = '_cv' + h
    return base[:NAME_MAX - len(suffix)] + suffix


def gdt_entries(folder, deep=False):
    """{(kind, name lower): (name, kv dict, gdt path)} of every GDT in folder (first definition wins, as BO3); deep: every GDT under it"""
    out = {}
    for g in sorted(Path(folder).rglob('*.gdt') if deep else Path(folder).glob('*.gdt')):
        t = g.read_text(encoding='utf8', errors='replace')
        for m in ENTRY.finditer(t):
            out.setdefault((m.group(2), m.group(1).lower()), (m.group(1), dict(KV.findall(m.group(3))), g))
    return out


def model_mapping(final):
    """{Cold War model name (lower): BO3 model name} and {Cold War material name (lower): BO3 material name} from the package's reports"""
    models, mats = {}, {}
    for f in sorted((Path(final) / 'report').rglob('material_report.json')):
        try:
            d = json.loads(f.read_text(encoding='utf8'))
        except (OSError, ValueError):
            continue
        for r in d.get('model_report') or []:
            if r.get('name') and r.get('bo3'):
                models.setdefault(r['name'].lower(), r['bo3'])
        for r in d.get('report') or []:
            if r.get('name') and r.get('bo3'):
                mats.setdefault(r['name'].lower(), r['bo3'])
                mats.setdefault(r['name'].split('/')[-1].lower(), r['bo3'])
    return dict(models=models, materials=mats)


# the plug-in's own types whose shaders multiply the colour by colorTint (cw_decal_reveal_shared.hlsl CwDecal_Albedo, cw_lit_extra.hlsl): the type
# table (planner.BO3_T) holds BO3's stock types only (2026-12-13, mp_drive: 882 world triangles on a cw_decal_reveal_plus material kept white)
OWN_TINT_TYPES = ('cw_decal_reveal', 'cw_lit_extra')


def type_fields(t):
    """the GDT fields a BO3 material type takes (its constants; a white tint is not written into the entry, the type still has the field)"""
    from . import planner
    out = {f for c in (planner.BO3_T.get(t or '') or {}).get('constants') or [] for f in c.get('gdt_fields') or []}
    if (t or '').startswith(OWN_TINT_TYPES):
        out.add('colorTint')
    return out


def _entity_blocks(text):
    """[(start, end, body)] of the '// entity N' blocks"""
    out = []
    for m in re.finditer(r'(?m)^// entity \d+\r?\n\{\r?\n(.*?)^\}\r?$', text, re.S):
        out.append((m.start(1), m.end(1), m.group(1)))
    return out


def plan(doc, mapping, entries, prefab_text, say=print):
    """-> (variants {model copy: dict(model, materials {old: (new, fields)})}, repoint [(block start, end, new body)], report)"""
    sets = doc.get('sets') or {}
    rep = dict(placements=len(doc.get('placements') or []), matched=0, not_in_prefab=0, carried=0, not_carried={}, variants=0)
    by_model = {}
    for st, en, body in _entity_blocks(prefab_text):
        if '"classname" "misc_model"' not in body:
            continue
        mm = re.search(r'^"model" "([^"]+)"', body, re.M)
        mo = re.search(r'^"origin" "([^"]+)"', body, re.M)
        if mm and mo:
            try:
                o = [float(x) for x in mo.group(1).split()]
            except ValueError:
                continue
            by_model.setdefault(mm.group(1).lower(), []).append((o, st, en, body))
    variants, repoint, used = {}, [], set()
    for p in doc.get('placements') or []:
        cw = p['model']
        bo3m = mapping['models'].get(cw.lower(), cw)
        cands = by_model.get(bo3m.lower()) or []
        best = None
        for o, st, en, body in cands:
            d = max(abs(o[i] - p['origin'][i]) for i in range(3))
            if d <= SAME_SPOT and st not in used and (best is None or d < best[0]):
                best = (d, st, en, body)
        if best is None:
            rep['not_in_prefab'] += 1
            continue
        rep['matched'] += 1
        mats = {}
        for e in sets.get(str(p['slot'])) or []:
            cwm = e.get('material')
            why = None
            if not cwm:
                why = 'material id %s has no name' % e['material_id']
            elif e['constant'] not in TINTS:
                why = 'constant %s is not a colour the copies carry' % e['constant']
            bm = mapping['materials'].get((cwm or '').lower()) or mapping['materials'].get((cwm or '').split('/')[-1].lower())
            if why is None and not bm:
                why = '%s is not a material of this package' % cwm
            ent = entries.get(('material', (bm or '').lower()))
            if why is None and ent is None:
                why = '%s has no GDT entry' % bm
            if why is None and e['constant'] not in ent[1] and e['constant'] not in type_fields(ent[1].get('materialType')):
                why = '%s (%s) has no field %s' % (bm, ent[1].get('materialType'), e['constant'])
            if why:
                k = '%s %s: %s' % (cwm, e['constant'], why)
                rep['not_carried'][k] = rep['not_carried'].get(k, 0) + 1
                continue
            mats.setdefault(ent[0], {})[e['constant']] = srgb_text(e['value'])
        if not mats:
            continue
        key = json.dumps(dict(model=bo3m, m={k: sorted(v.items()) for k, v in sorted(mats.items())}), sort_keys=True)
        new_model = copy_name(bo3m, key)
        if new_model not in variants:
            variants[new_model] = dict(model=bo3m, materials={old: (copy_name(old, json.dumps(sorted(f.items()))), f) for old, f in mats.items()})
        used.add(best[1])
        body = best[3]
        nb = re.sub(r'^"model" "[^"]+"', '"model" "%s"' % new_model, body, count=1, flags=re.M)
        repoint.append((best[1], best[2], nb))
        rep['carried'] += 1
    rep['variants'] = len(variants)
    return variants, repoint, rep


def _backup(path, root, backup):
    if backup:
        b = Path(backup) / Path(path).relative_to(root)
        if not b.exists():
            b.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, b)


# ---- WORLD SURFACES (2026-12-13, the user on mp_drive: the projector's conduit "should be grey/black but looks white"). Cold War overrides material
# constants per world surface too, not only per placed model: gfx_map surface u32 +0x50 = the first slot of its set (proven on mp_drive: 123 of 123
# surfaces' sets name the surface's own material; the conduit = surface 425, wc/t9_metal_corrugated_wide_01_macro, slot 56, colorTint 0.118 0.119
# 0.13 on a white flaking-paint picture). The toolkit writes each such surface with its triangle centres; here its faces are found in the world
# pieces by centre + material, and moved to a material copy <material>_cv<hash> (the same copies, by the same name, as the placed models' ones):
# a record is appended to the piece's material list (tag A1B2 + count before the first '00 A7' record; each record = name padded to 4 + 192 bytes)
# and the faces' material byte points at it.
WORLD_GRID = 0.05          # units: triangle centres are compared on this grid (the model text keeps 4 decimals)
WORLD_MATERIAL_LIMIT = 250 # materials of one piece (world.MATERIAL_LIMIT: the face record holds the material number in 8 bits)


def _ckey(c):
    return tuple(int(round(float(x) / WORLD_GRID)) for x in c[:3])


def _material_block(raw):
    """-> (header offset, [(record offset, index, name)], record size after the name) of an XMODEL_BIN's material list, or None"""
    i = raw.find(b'\xb2\xa1')
    while i >= 0:
        if i % 2 == 0 and raw[i + 4:i + 6] == b'\x00\xa7' and struct.unpack_from('<H', raw, i + 6)[0] == 0:
            n = struct.unpack_from('<H', raw, i + 2)[0]
            recs, j, tail = [], i + 4, None
            for k in range(n):
                if raw[j:j + 2] != b'\x00\xa7' or struct.unpack_from('<H', raw, j + 2)[0] != k:
                    break
                e = raw.index(b'\x00', j + 4)
                nm = raw[j + 4:e].decode('latin1')
                pad = (len(nm) + 1 + 3) // 4 * 4
                nxt = raw.find(b'\x00\xa7' + struct.pack('<H', k + 1), j + 4 + pad)
                size = (len(raw) if k == n - 1 else nxt) - (j + 4 + pad)
                if tail is None:
                    tail = size
                if size != tail:
                    return None
                recs.append((j, k, nm))
                j = j + 4 + pad + size
            if len(recs) == n:
                return i, recs, tail
        i = raw.find(b'\xb2\xa1', i + 1)
    return None


def _face_materials(raw):
    """-> (offsets of every face's material byte (F,), corner vertex indices (F, 3)) of an XMODEL_BIN, or None"""
    import numpy as np
    j = raw.find(b'\x92\xbe\x00\x00')
    while j >= 0 and not (raw[j + 8:j + 10] == b'\x2f\x56' or raw[j + 4:j + 8] == b'\0\0\0\0'):
        j = raw.find(b'\x92\xbe\x00\x00', j + 1)
    if j < 0:
        return None
    nf = struct.unpack_from('<I', raw, j + 4)[0]
    j += 8
    FACE = np.dtype([('tag', '<u2'), ('obj', 'u1'), ('mat', 'u1'),
                     ('c', [('vt', '<u2'), ('vi', '<u2'), ('nt', '<u2'), ('n', '<i2', 3), ('ct', '<u2'), ('cp', '<u2'), ('rgba', 'u1', 4),
                            ('ut', '<u2'), ('un', '<u2'), ('uv', '<f4', 2)], 3)])
    if j + FACE.itemsize * nf <= len(raw):          # the common layout (16-bit vertices, one UV set): read at once
        a = np.frombuffer(raw, FACE, nf, j)
        c = a['c']
        if ((a['tag'] == 0x562F).all() and (c['vt'] == 0x8F03).all() and (c['nt'] == 0x89EC).all() and (c['ct'] == 0x6DD8).all()
                and (c['ut'] == 0x1AD4).all() and (c['un'] == 1).all()):
            return j + 3 + FACE.itemsize * np.arange(nf, dtype=np.int64), c['vi'].astype(np.int64)
    offs, vidx = np.zeros(nf, np.int64), np.zeros((nf, 3), np.int64)
    for t in range(nf):
        if raw[j:j + 2] != b'\x2f\x56':
            return None
        offs[t] = j + 3
        j += 4
        for k in range(3):
            if raw[j:j + 2] == b'\x03\x8f':
                vidx[t, k] = struct.unpack_from('<H', raw, j + 2)[0]; j += 4
            elif raw[j:j + 2] == b'\x97\xb0':
                vidx[t, k] = struct.unpack_from('<I', raw, j + 4)[0]; j += 8
            else:
                return None
            if raw[j:j + 2] != b'\xec\x89':
                return None
            j += 8
            if raw[j:j + 2] != b'\xd8\x6d':
                return None
            j += 8
            if raw[j:j + 2] != b'\xd4\x1a':
                return None
            j += 4 + 8 * struct.unpack_from('<H', raw, j + 2)[0]
    return offs, vidx


COPY_NAME = re.compile(r'_cv[0-9a-f]{6}$', re.I)          # copy_name()'s suffix


def _object_block(raw, before):
    """-> (header offset, number of objects, end offset) of an XMODEL_BIN's object list: tag 0x62AF + u16 count, then per object 0x87D4 + u16 index
    + name NUL-padded to 4 ("surf_<n>"), ending where the material list starts (`before`); None when not of that layout"""
    i = raw.rfind(b'\xaf\x62', 0, before)
    while i >= 0:
        n = struct.unpack_from('<H', raw, i + 2)[0]
        j, k = i + 4, 0
        while k < n and raw[j:j + 2] == b'\xd4\x87' and struct.unpack_from('<H', raw, j + 2)[0] == k:
            e = raw.find(b'\x00', j + 4)
            if e < 0:
                break
            j, k = j + 4 + (e - (j + 4) + 1 + 3) // 4 * 4, k + 1
        if k == n and j == before:
            return i, n, j
        i = raw.rfind(b'\xaf\x62', 0, i)
    return None


def copy_objects(raw):
    """(2026-12-15, the user on mp_drive: "fix that issue") the exporter writes one OBJECT per material (object n = material n, named surf_<n>);
    world_apply moved faces to a copy material but left them in the original material's object (the trailer piece x0_ym1_11: 13,694 faces of
    material 28 in object 8, 1,250 of material 27 in object 11). -> (raw, objects added, faces moved, why not): every face of a copy material in
    the copy's own object, as the exporter would have written it. Refused (raw unchanged + why) when faces of OTHER materials sit in another
    material's object too (not the exporter's layout: nothing is guessed)."""
    import numpy as np
    blk, fm = _material_block(raw), _face_materials(raw)
    if blk is None or fm is None:
        return raw, 0, 0, 'material list or faces not of the known layout'
    hdr, recs, _tail = blk
    ob = _object_block(raw, hdr)
    if ob is None:
        return raw, 0, 0, 'object list not of the known layout'
    ohdr, nobj, oend = ob
    offs, _v = fm
    a = np.frombuffer(raw, np.uint8)
    objs, mats = a[offs - 1].astype(np.int64), a[offs].astype(np.int64)
    nmat = len(recs)
    wrong = objs != mats
    if not wrong.any() and nobj >= nmat:
        return raw, 0, 0, None
    names = {k: n for _o, k, n in recs}
    is_copy = np.array([bool(COPY_NAME.search(names.get(m, ''))) for m in range(256)])
    other = wrong & ~is_copy[mats]
    if other.any():
        return raw, 0, 0, '%d faces of materials that are not colour copies sit in another object' % int(other.sum())
    out = bytearray(raw)
    for t in offs[wrong]:
        out[int(t) - 1] = out[int(t)]
    added = max(0, nmat - nobj)
    if added:
        struct.pack_into('<H', out, ohdr + 2, nmat)
        out[oend:oend] = b''.join(b'\xd4\x87' + struct.pack('<H', k) + MC._padded('surf_%d' % k) for k in range(nobj, nmat))
    return bytes(out), added, int(wrong.sum()), None


def _root_name(n, name):
    """a piece's material name -> the plain name it was made from: the install's '_<map>' and the extras step's '_x' (extras.SUFFIX '_x_<map>') cut"""
    n = n.lower()
    for suf in ('_' + name.lower(), '_x'):
        if n.endswith(suf):
            n = n[:-len(suf)]
    return n


def world_plan(doc, mapping, name):
    """-> ({(plain material lower, centre key): {constant: sRGB text}}, report) of the overridden world surfaces (colour constants only)"""
    sets = doc.get('sets') or {}
    index, rep = {}, dict(surfaces=len(doc.get('surfaces') or []), carried=0, not_carried={}, carried_triangles=0)
    for srf in doc.get('surfaces') or []:
        fields, base = {}, None
        for e in sets.get(str(srf['slot'])) or []:
            cwm = e.get('material')
            why = None
            if not cwm:
                why = 'material id %s has no name' % e['material_id']
            elif e['constant'] not in TINTS:
                why = 'constant %s is not a colour the copies carry' % e['constant']
            if why:
                k = 'world %s %s: %s' % (cwm, e['constant'], why)
                rep['not_carried'][k] = rep['not_carried'].get(k, 0) + 1
                continue
            bm = mapping['materials'].get(cwm.lower()) or mapping['materials'].get(cwm.split('/')[-1].lower()) or cwm.split('/')[-1]
            base = _root_name(bm, name)
            fields[e['constant']] = srgb_text(e['value'])
        if not fields or base is None:
            continue
        for c in srf.get('centroids') or []:
            index[(base, _ckey(c))] = fields
        rep['carried'] += 1
        rep['carried_triangles'] += len(srf.get('centroids') or [])
    return index, rep


def world_apply(root, name, doc, mapping, entries, say=print, backup=None):
    """the overridden world surfaces' faces moved to material copies in the world pieces of one BO3-layout folder -> ({copy: (material, fields)}, report).
    A copy is made of the material the faces USE (the install's <material>_<map>, the extras step's <material>_x_<map> ...), so its type stays."""
    import numpy as np
    from . import siege
    index, rep = world_plan(doc, mapping, name)
    rep.update(pieces_changed=0, faces_moved=0, faces_wanted=rep['carried_triangles'], refused=[], objects_added=0, object_faces=0,
               objects_refused=[])
    if not index:
        return {}, rep
    root = Path(root)
    used = {}
    bases = sorted({b for b, _k in index})
    every = []          # (2026-12-13) a material another map's GDT defines (first definition wins, as BO3): its entry from every GDT, read once

    def entry_of(n):
        e = entries.get(('material', n.lower()))
        if e is None:
            if not every:
                every.append(gdt_entries(root / 'source_data', deep=True))
            e = every[0].get(('material', n.lower()))
        return e
    for (kind, low), (nm, kv, _g) in sorted(entries.items()):
        if kind != 'xmodel' or not low.startswith((name + '_world').lower()):
            continue
        for f in XFIELDS:
            if f not in kv:
                continue
            src = root / 'model_export' / kv[f].replace('\\\\', '\\')
            if not src.is_file():
                continue
            raw = MC.read_bin(src)
            low_raw = raw.lower()
            if not any(b.encode('latin1') in low_raw for b in bases):          # none of the overridden materials in this piece
                continue
            blk, fm = _material_block(raw), None
            if blk is None or (fm := _face_materials(raw)) is None:
                rep['refused'].append('%s: material list or faces not of the known layout' % src.name)
                continue
            hdr, recs, tail = blk
            names = {k: nm2 for _o, k, nm2 in recs}
            offs, vidx = fm
            mats = np.frombuffer(raw, np.uint8)[offs].astype(np.int64)
            pos = siege.bin_positions(raw)
            cen = pos[vidx].mean(1)
            moves = {}
            for t in range(len(offs)):
                actual = names.get(int(mats[t]), '')
                fields = index.get((_root_name(actual, name), _ckey(cen[t])))
                if not fields:
                    continue
                ent = entry_of(actual)
                miss = [c for c in fields if ent is None or (c not in ent[1] and c not in type_fields(ent[1].get('materialType')))]
                if miss:
                    k = 'world %s %s: %s' % (actual, ','.join(miss), 'no GDT entry' if ent is None else 'its type %s has no such field' % ent[1].get('materialType'))
                    rep['not_carried'][k] = rep['not_carried'].get(k, 0) + 1
                    continue
                new = copy_name(ent[0], json.dumps(sorted(fields.items())))
                used[new] = (ent[0], fields, dict(ent[1]))
                moves.setdefault(new, []).append(t)
            if not moves:
                # (2026-12-15) a piece an earlier run gave copies: their faces may still sit in the original material's object -> own objects now
                if any(COPY_NAME.search(n2) for _o, _k, n2 in recs):
                    fixed, added, nf, why = copy_objects(raw)
                    if why:
                        rep['objects_refused'].append('%s: %s' % (src, why))
                    elif nf:
                        _backup(src, root, backup)
                        MC.write_bin(src, fixed)
                        if MC.read_bin(src) != fixed:
                            raise RuntimeError('colour sets: %s did not read back as written' % src)
                        rep['pieces_changed'] += 1
                        rep['objects_added'] += added
                        rep['object_faces'] += nf
                continue
            if len(recs) + len(moves) > WORLD_MATERIAL_LIMIT:
                rep['refused'].append('%s: %d materials + %d copies passes %d' % (src.name, len(recs), len(moves), WORLD_MATERIAL_LIMIT))
                continue
            out = bytearray(raw)
            by_name = {nm2.lower(): (o, k, nm2) for o, k, nm2 in recs}
            for new, ts in sorted(moves.items()):
                if new.lower() not in by_name:
                    o, k, nm2 = by_name[used[new][0].lower()]
                    pad = (len(nm2) + 1 + 3) // 4 * 4
                    idx = struct.unpack_from('<H', out, hdr + 2)[0]
                    out += b'\x00\xa7' + struct.pack('<H', idx) + MC._padded(new) + bytes(raw[o + 4 + pad:o + 4 + pad + tail])
                    struct.pack_into('<H', out, hdr + 2, idx + 1)
                    by_name[new.lower()] = (None, idx, new)
                idx = by_name[new.lower()][1]
                for t in ts:
                    out[int(offs[t])] = idx
                rep['faces_moved'] += len(ts)
            out, added, nf, why = copy_objects(bytes(out))          # (2026-12-15) the copies' faces in objects of their own, as the exporter writes
            if why:
                rep['objects_refused'].append('%s: %s' % (src, why))
            rep['objects_added'] += added
            rep['object_faces'] += nf
            _backup(src, root, backup)
            MC.write_bin(src, out)
            if MC.read_bin(src) != out:
                raise RuntimeError('colour sets: %s did not read back as written' % src)
            rep['pieces_changed'] += 1
    return used, rep


def apply_root(root, name, doc, mapping, say=print, backup=None):
    """the copies in one BO3-layout folder (source_data, model_export, map_source): the package's bo3\\ or the installed game.
    backup: a folder; every file changed here is copied there first (same relative path). Files are read and written as bytes (line endings kept)."""
    root = Path(root)
    sd = root / 'source_data' / 'cold_war' / name
    prefab = root / 'map_source' / '_prefabs' / 'cold_war' / name / ('%s_cold_war.map' % name)
    # (2026-12-10) DURING AN EXPORT this step runs before the package is sorted (layout.py): the prefab is still _prefabs/<map>/ and the GDTs
    # in their parts' folders. It looked only at the sorted places, so every export since 12-09 said "no prefab or GDT folder" and carried
    # NO per-placement colours (Nuketown: 1,042 placements). Both layouts now; the copies' GDT goes to cold_war/<map>/ (where sorting puts GDTs).
    sorted_layout = prefab.is_file() and sd.is_dir()
    if not prefab.is_file():
        prefab = root / 'map_source' / '_prefabs' / name / ('%s_cold_war.map' % name)
    if not prefab.is_file() or not (root / 'source_data').is_dir():
        say('!! colour sets: %s has no prefab or GDT folder of %s: nothing changed there' % (root, name))
        return dict(error='no prefab / GDT folder')
    entries = gdt_entries(sd) if sorted_layout else gdt_entries(root / 'source_data', deep=True)
    sd.mkdir(parents=True, exist_ok=True)
    raw = prefab.read_bytes()
    text = raw.decode('utf8', errors='replace')
    variants, repoint, rep = plan(doc, mapping, entries, text, say)
    wcopies, wrep = world_apply(root, name, doc, mapping, entries, say, backup) if doc.get('surfaces') else ({}, None)
    if wrep is not None:
        rep['world'] = wrep
        say('colour sets: world surfaces with Cold War colours: %d of %d carried, %d of %d triangles moved to %d material copies in %d pieces' % (
            wrep['carried'], wrep['surfaces'], wrep['faces_moved'], wrep['faces_wanted'], len(wcopies), wrep['pieces_changed']))
        if wrep.get('object_faces'):
            say('colour sets: %d triangles of colour copies moved into objects of their own (%d objects added), as the exporter writes them' % (
                wrep['object_faces'], wrep['objects_added']))
        for r_ in wrep['refused']:
            say('   !! colour sets: world piece NOT changed: %s' % r_)
        for r_ in wrep.get('objects_refused') or []:
            say('   !! colour sets: colour copies NOT given objects of their own (left as they are): %s' % r_)
        for k, n in sorted(wrep['not_carried'].items()):
            say('   !! colour sets: not carried (%d world surfaces): %s' % (n, k))
        if wrep['faces_moved'] < wrep['faces_wanted']:
            say('   !! colour sets: %d triangles of overridden world surfaces were not found in the world pieces (keep the default colour)' % (
                wrep['faces_wanted'] - wrep['faces_moved']))
    elif 'surfaces' not in doc:
        say('   !! colour sets: the override list was read by an older toolkit (no world surfaces): world colours NOT carried; '
            'delete the map cache\'s source\\%s to read it again' % FILE)
    if not variants and not wcopies:
        say('colour sets: nothing to copy in %s (%s)' % (root, json.dumps({k: rep[k] for k in ('placements', 'matched', 'carried')})))
        return rep
    out_dir = root / 'model_export' / 'cold_war' / name / 'colour_sets'
    nl = '\r\n'
    gdt_lines, written, missing = ['{'], set(), []
    for new, (old, fields, kv) in sorted(wcopies.items()):          # the world surfaces' copies (the entry they were made from: maybe another map's)
        mk = dict(kv)
        mk.update(fields)
        gdt_lines += ['\t"%s" ( "material.gdf" )' % new, '\t{'] + ['\t\t"%s" "%s"' % (k, x) for k, x in mk.items()] + ['\t}']
        written.add(new)
    for new_model, v in sorted(variants.items()):
        ent = entries.get(('xmodel', v['model'].lower()))
        if ent is None:
            missing.append('%s (no xmodel entry)' % v['model'])
            continue
        kv = dict(ent[1])
        ok = True
        for f in XFIELDS:
            if f not in kv:
                continue
            src = root / 'model_export' / kv[f].replace('\\\\', '\\')
            dst_rel = Path('cold_war') / name / 'colour_sets' / new_model / src.name
            dst = root / 'model_export' / dst_rel
            if not src.is_file():
                missing.append('%s (%s)' % (v['model'], src))
                ok = False
                break
            b = MC.read_bin(src)
            cnt = 0
            for old, (new, _f) in v['materials'].items():
                b, n = MC.rename_material(b, old, new)
                cnt += n
            if cnt == 0:
                say('   !! colour sets: %s names none of %s' % (src.name, ', '.join(v['materials'])))
            dst.parent.mkdir(parents=True, exist_ok=True)
            MC.write_bin(dst, b)
            if MC.read_bin(dst) != b:
                raise RuntimeError('colour sets: %s did not read back as written' % dst)
            kv[f] = str(dst_rel).replace('\\', '\\\\')
        if not ok:
            continue
        gdt_lines += ['\t"%s" ( "xmodel.gdf" )' % new_model, '\t{'] + ['\t\t"%s" "%s"' % (k, x) for k, x in kv.items()] + ['\t}']
        written.add(new_model)
        for old, (new, fields) in sorted(v['materials'].items()):
            if new in written:
                continue
            mk = dict(entries[('material', old.lower())][1])
            mk.update(fields)
            gdt_lines += ['\t"%s" ( "material.gdf" )' % new, '\t{'] + ['\t\t"%s" "%s"' % (k, x) for k, x in mk.items()] + ['\t}']
            written.add(new)
    gdt = sd / (GDT % name)
    if gdt.is_file():          # copies an earlier run made stay (their placements point at them already)
        _backup(gdt, root, backup)
        for m in ENTRY.finditer(gdt.read_text(encoding='utf8', errors='replace')):
            if m.group(1) not in written:
                gdt_lines += m.group(0).replace('\r\n', '\n').rstrip('\n').split('\n')
    gdt_lines.append('}')
    gdt.write_bytes((nl.join(gdt_lines) + nl).encode('utf8'))
    # the placements: repointed (only those whose model copy was written)
    keep = [(s, e, b) for s, e, b in repoint if re.search(r'^"model" "([^"]+)"', b, re.M).group(1) in written]
    if keep:
        _backup(prefab, root, backup)
        parts, last = [], 0
        for s, e, b in sorted(keep):
            parts += [text[last:s], b]
            last = e
        parts.append(text[last:])
        prefab.write_bytes(''.join(parts).encode('utf8'))
    rep.update(models_written=sum(1 for n in written if n in variants), placements_repointed=len(keep), gdt=str(gdt), missing=missing)
    say('colour sets: %d placements keep Cold War\'s own colours: %d model copies, %d material copies (%s)' % (
        len(keep), rep['models_written'], len(written) - rep['models_written'], gdt.name))
    for m in missing:
        say('   !! colour sets: NOT copied: %s' % m)
    for k, n in sorted(rep['not_carried'].items()):
        say('   !! colour sets: not carried (%d placements): %s' % (n, k))
    if rep['not_in_prefab']:
        say('   !! colour sets: %d overridden placements are not in the prefab (other layer / not exported): their colour is not carried' % rep['not_in_prefab'])
    return rep


def apply(final, name, cache, work=None, say=print, backup=None):
    """the export / patch step on a package: the overrides from the game files, copies in the package's bo3 folder -> (report, not_yet rows)"""
    final = Path(final)
    not_yet = []
    doc, line = build(cache, say) if cache else (None, '!! colour sets: no Map Kit cache given: per-placement colours NOT carried')
    say(line)
    if doc is None:
        return dict(error=line), [dict(what='per-placement material colours (oil drums, mailboxes ...)', why=line.lstrip('! '))]
    rep = apply_root(final / 'bo3', name, doc, model_mapping(final), say, backup=(Path(backup) / 'bo3') if backup else None)
    for k, n in sorted((rep.get('not_carried') or {}).items()):
        not_yet.append(dict(what='per-placement colour %s (%d placements)' % (k.split(':')[0], n), why='NOT CARRIED: ' + k.split(':', 1)[-1].strip()))
    if rep.get('not_in_prefab'):
        not_yet.append(dict(what='per-placement colours of %d placements' % rep['not_in_prefab'], why='their placement is not in the map prefab'))
    try:
        (final / 'report').mkdir(parents=True, exist_ok=True)
        (final / 'report' / 'colour_sets_report.json').write_text(json.dumps(rep, indent=1), encoding='utf8')
    except OSError:
        pass
    return rep, not_yet
