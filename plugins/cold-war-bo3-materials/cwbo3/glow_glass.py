r"""GLASS LIT FROM INSIDE ITS FIXTURE (2026-12-08, mp_diesel p8_usa_light_fluorescent_hanging, the user: "why are these not glowing in black ops 3
but they are in cold war? i notice the same on other maps fix it").

What Cold War does (read from its own files, nothing guessed):
  - the lamp glass (mc/mtl_p8_usa_light_fluorescent_hanging_glass01, techset f5d4a01bccde743) has NO glow of its own: no emissive picture, no
    emissive constant; its passes read colorMap, normalMap, thicknessMap and the backlight colour (offline reader cw_matconst.pass_shaders);
  - every such fixture carries its own small light INSIDE it: Gas Station's three hanging fluorescents each have a type-4 (rectangle) spot
    60 x 16 units, range 31, 2.9 units above the glass, shining straight at it (lights_capture.json; the room light is a second, separate spot
    below the glass). The glass glows because that light comes THROUGH it (backlight). KGB's wall sconces are the same build (Fix status MAT25).
  - BO3 keeps both pieces (lit_backlit glass with its backlight colour, the light in the same place, same direction: both games shine along
    -Up) and still draws the glass dark: BO3's backlit glass does not show these tiny inside lights the way Cold War does.

The rule: a backlit material (BO3 type *backlit*) on a fixture-sized model (longest side <= MAX_FIXTURE; merged world pieces hold every
light of their block and are not looked at) with a Cold War light INSIDE the model's own box becomes BO3's lit_emissive with the
light that reaches it: emission = backlight colour (linear) x the sum of rgb x falloff of every inside light, averaged over the glass's own
triangles (the light model of lights.CW: Cold War's own falloff, cone, rectangle shape and range window). Per material, the median over its
placements. (2026-12-13) Decided PER PLACEMENT: a material whose placements all have a light inside glows itself (as before); one where
only some do glows only there (a glowing copy + model copies for those placements, apply_split); one with none stays backlit. Its picture pattern is not carried (the glow is
uniform): which way Cold War reads its thickness picture is not known. CWBO3_GLOW_GLASS=off turns the rule off.
"""
import json
import math
import os
import re
import struct
from pathlib import Path

import numpy as np

TYPES = {'lit_backlit': 'lit_emissive', 'lit_backlit_plus': 'lit_emissive_plus', 'lit_detail_backlit_plus': 'lit_emissive_plus',
         'lit_detail_backlit': 'lit_emissive', 'lit_backlit_bloat': 'lit_emissive_bloat', 'lit_detail_backlit_bloat': 'lit_emissive_bloat'}
FLAG = 'glass lit from inside its fixture: drawn glowing (Cold War lights it through its backlight from a light inside the fixture; BO3 does not)'
MIN_SHARE = 0.5          # the share of a material's placements that must have a light inside for the material to glow
INSIDE_PAD = 0.5          # a light this close outside the model's box still counts as inside
MAX_FIXTURE = 400.0          # a model larger than this on its longest side is not a fixture (merged world / spline pieces hold every light of their block)


def _u16(d, o):
    return struct.unpack_from('<H', d, o)[0]


def material_triangles(path):
    """{material index: [(i, j, k)]}, [material names], positions (n, 3) of one XMODEL_BIN level. Layout (as export2bin writes it, checked
    2026-12-08 on p8_usa_light_fluorescent_hanging): NUMFACES 0xBE92 + u32; per face 0x562F u8 object, u8 material (or 0x6711 u16 object,
    u16 material); per corner 0x8F03 u16 vertex / 0xB097 u32 vertex, then normal 0x89EC (8 bytes), colour 0x6DD8 (8), uv 0x1AD4 (4 + 8 n);
    materials 0xA700 u16 index + name."""
    from . import siege
    d, _ = siege._load_bin(path)
    P = siege.bin_positions(d)
    k = d.find(b'\x92\xbe\x00\x00')
    while k >= 0 and k % 4:
        k = d.find(b'\x92\xbe\x00\x00', k + 1)
    if k < 0:
        raise ValueError('no face count')
    nf = struct.unpack_from('<I', d, k + 4)[0]
    j, out = k + 8, {}
    for _ in range(nf):
        t = d[j:j + 2]
        if t == b'\x2f\x56':
            mat = d[j + 3]
            j += 4
        elif t == b'\x11\x67':
            mat = _u16(d, j + 6)
            j += 8
        else:
            raise ValueError('face tag %s at %d' % (t.hex(), j))
        vs = []
        for _c in range(3):
            t = d[j:j + 2]
            if t == b'\x03\x8f':
                vs.append(_u16(d, j + 2))
                j += 4
            elif t == b'\x97\xb0':
                vs.append(struct.unpack_from('<I', d, j + 4)[0])
                j += 8
            else:
                raise ValueError('corner tag %s at %d' % (t.hex(), j))
            while True:
                t = d[j:j + 2]
                if t in (b'\xec\x89', b'\xd8\x6d'):
                    j += 8
                elif t == b'\xd4\x1a':
                    j += 4 + 8 * _u16(d, j + 2)
                else:
                    break
        out.setdefault(mat, []).append(vs)
    names = {}
    for m in re.finditer(rb'\x00\xa7(..)([A-Za-z0-9_/\-\.]{2,128})\x00', d, re.S):
        names[struct.unpack('<H', m.group(1))[0]] = m.group(2).decode('latin1')
    return out, [names.get(i, '') for i in range(max(names) + 1 if names else 0)], P


def _samples(tris, P, per_unit=0.25, cap=4000, seed=7):
    """area-weighted points on the triangles: (points, weights)"""
    T = P[np.array(tris, np.int64)]
    a = 0.5 * np.linalg.norm(np.cross(T[:, 1] - T[:, 0], T[:, 2] - T[:, 0]), axis=1)
    if a.sum() <= 0:
        return None, None
    rng = np.random.default_rng(seed)
    n = int(min(cap, max(64, a.sum() * per_unit)))
    pick = rng.choice(len(T), size=n, p=a / a.sum())
    u, v = rng.random(n), rng.random(n)
    f = u + v > 1
    u[f], v[f] = 1 - u[f], 1 - v[f]
    X = T[pick, 0] + u[:, None] * (T[pick, 1] - T[pick, 0]) + v[:, None] * (T[pick, 2] - T[pick, 0])
    return X, np.full(n, a.sum() / n)


def cw_lights(capture):
    """[lights.CW] of the map's capture (records that do not decode are counted)"""
    from . import lights as L
    _name, recs, _ex = L.read_capture(capture)
    out, bad = [], 0
    for r in recs:
        try:
            d = L.decode(r)
            out.append(L.CW(d))
        except Exception:          # noqa: BLE001 - one unreadable record
            bad += 1
    return out, bad


def plan(bo3_dirs, capture, say=print, known=None):
    """-> {BO3 material name (lower): dict(material, type, new_type, emission rgb, placements, lit, ...)} for the backlit materials of these bo3
    folders whose fixtures carry a Cold War light inside. known: {material (lower): its backlit type} of the materials an EARLIER run made glow
    (report/glow_glass_report.json): counted as backlit again, so a patch run on an older package decides them per placement too"""
    known = {k.lower(): v for k, v in (known or {}).items()}
    from . import terrain_contact as TC
    lights, bad = cw_lights(capture)
    if bad:
        say('   !! glass lit from inside: %d light records of the capture could not be read: their glow is not counted' % bad)
    pos = np.array([c.pos for c in lights]) if lights else np.zeros((0, 3))
    # the backlit materials the package defines
    mats = {}
    for b in bo3_dirs:
        sd = Path(b) / 'source_data'
        for g in (sd.rglob('*.gdt') if sd.is_dir() else []):
            t = g.read_text(encoding='utf8', errors='replace')
            if 'backlit' not in t and not (known and any(('"%s"' % k) in t.lower() for k in known)):
                continue
            for m in re.finditer(r'\n\t"([^"]+)" \( "material.gdf" \)\s*\{(.*?)\n\t\}', t, re.S):
                ty = re.search(r'"materialType" "([^"]*)"', m.group(2))
                was = known.get(m.group(1).lower())
                if ty and was in TYPES and ty.group(1) == TYPES[was]:          # made glow by an earlier run: decided again from its backlit type
                    ty = re.match(r'(.*)', was)
                if ty and ty.group(1) in TYPES:
                    bl = re.search(r'"backlightScatterColor" "([^"]*)"', m.group(2))
                    try:
                        c = [float(x) for x in bl.group(1).split()[:3]] if bl else [0, 0, 0]
                    except ValueError:
                        c = [0, 0, 0]
                    mats[m.group(1).lower()] = dict(material=m.group(1), type=ty.group(1), new_type=TYPES[ty.group(1)], backlight=c, gdt=str(g))
    if not mats:
        return {}
    files = TC.model_files(bo3_dirs, None)
    per_model, glass = {}, {}
    for name, f in files.items():
        try:
            tris, names, P = material_triangles(f)
        except Exception:          # noqa: BLE001 - a model file this reader does not take: its glass is not looked at
            continue
        if float((P.max(0) - P.min(0)).max()) > MAX_FIXTURE:
            continue
        got = {}
        for i, n in enumerate(names):
            key = n.lower()
            if key in mats and i in tris:
                X, w = _samples(tris[i], P)
                if X is not None:
                    got[key] = (X, w)
        if got:
            glass[name] = got
            per_model[name] = (P.min(0), P.max(0))
    rows = {k: dict(v, placements=0, lit=0, emission=[], spots=[]) for k, v in mats.items()}
    for name, o, R, s in TC.placements(bo3_dirs):
        if name not in glass:
            continue
        lo, hi = per_model[name]
        corners = np.array([[x, y, z] for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])]) * s @ R.T + o
        bmin, bmax = corners.min(0) - INSIDE_PAD, corners.max(0) + INSIDE_PAD
        inside = np.flatnonzero(((pos > bmin) & (pos < bmax)).all(1)) if len(pos) else []
        # inside the model's own (turned) box, not only the world box around it
        Rinv = R.T / s
        inside = [i for i in inside if (((pos[i] - o) @ Rinv.T >= lo - INSIDE_PAD) & ((pos[i] - o) @ Rinv.T <= hi + INSIDE_PAD)).all()]
        for key, (X, w) in glass[name].items():
            r = rows[key]
            r['placements'] += 1
            spot = dict(model=name, origin=[float(x) for x in o], lit=False)
            r['spots'].append(spot)
            if not inside:
                continue
            W = X * s @ R.T + o
            E = np.zeros(3)
            for i in inside:
                c = lights[i]
                Pl = (W - c.pos) @ c.frame.T
                a = c.att(Pl) * c.inbox(Pl)
                E += c.rgb * float((a * w).sum() / w.sum())
            if E.max() <= 0:
                continue
            r['lit'] += 1
            r['emission'].append(E)
            spot['lit'] = True
    out = {}
    for key, r in rows.items():
        if not r['placements']:
            continue
        r['share'] = r['lit'] / r['placements']
        if r['lit']:
            E = np.median(np.array(r['emission']), axis=0)
            bl = np.array([_lin(x) for x in r['backlight']])
            r['glow'] = [float(x) for x in E * bl]
        out[key] = r
    return out


def _lin(v):
    v = min(max(float(v), 0.0), 1.0)
    return v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4


def _srgb(v):
    from . import planner
    return planner.linear_to_srgb(v)


def edit_gdt(text, changes, say=print):
    """the GDT text with each changed material turned into its glowing type. changes: {material name (lower): row}. -> (text, names changed)"""
    done = []

    def one(m):
        head, name, body = m.group(1), m.group(2), m.group(3)
        r = changes.get(name.lower())
        if r is None:
            return m.group(0)
        g = np.array(r['glow'])
        peak = float(g.max())
        tint = ' '.join('%.6f' % _srgb(x / peak) for x in g) + ' 1'
        nl = '\r\n' if '\r\n' in body else '\n'
        sets = {'materialType': r['new_type'], 'colorMap00': '', 'colorTint1': tint, 'scaleRGB': '%.6g' % peak, 'emissiveIncompetence': '0'}
        for k, v in sets.items():
            pat = re.compile(r'("%s" ")([^"]*)(")' % re.escape(k))
            if pat.search(body):
                body = pat.sub(lambda q: q.group(1) + v + q.group(3), body, count=1)
            else:
                body = body + nl + '\t\t"%s" "%s"' % (k, v)
        done.append(name)
        return head + body
    new = re.sub(r'(\r?\n\t"([^"]+)" \( "material\.gdf" \)\s*\{)(.*?)(?=\r?\n\t\})', one, text, flags=re.S)
    return new, done


def brightest_authored(bo3_dirs):
    """the highest scaleRGB of the map's own glowing materials (Cold War's authored emissive brightness, carried as is), or None"""
    peak = None
    for b in bo3_dirs:
        sd = Path(b) / 'source_data'
        for g in (sd.rglob('*.gdt') if sd.is_dir() else []):
            t = g.read_text(encoding='utf8', errors='replace')
            for m in re.finditer(r'"materialType" "lit_emissive[^"]*"(.*?)\n\t\}', t, re.S):
                v = re.search(r'"scaleRGB" "([^"]*)"', m.group(1))
                try:
                    peak = max(peak or 0.0, float(v.group(1))) if v else peak
                except ValueError:
                    pass
    return peak


def choose(rows, say=print, cap=None):
    """the rows that glow: a light inside most placements and some glow -> {name: row}; the rest said.
    cap: no glass glows brighter than the map's brightest authored glow (brightest_authored): a light right inside a small bulb gives a glass
    value far above anything Cold War authors (ICBM wall light 741,754 against its brightest 524,288; Gas Station tin-hat bulb 1,035,433 against
    23,170) and BO3 would bloom it white; capped, the colour is kept and the cap is said"""
    picked = {}
    for key, r in sorted(rows.items()):
        if not r['lit']:
            continue
        if cap and max(r['glow']) > cap:
            f = cap / max(r['glow'])
            say('   glass lit from inside: %s would glow %.6g, above the brightest glow Cold War authors on this map (%.6g): capped there' % (r['material'], max(r['glow']), cap))
            r['glow_uncapped'] = r['glow']
            r['glow'] = [x * f for x in r['glow']]
        # (2026-12-13, the user: "as long as we properly expand on it") decided PER PLACEMENT: a material whose placements all have a light inside
        # glows as before (the material itself, byte-identical output); one where only some have a light glows only THERE (split: a glowing copy
        # for those placements, apply_split); the others keep the plain material. Before, a majority vote (MIN_SHARE) lit them all: mp_drive's
        # sidehall ceiling light glowed in 16 places, 5 of them with no light inside.
        r['split'] = r['lit'] < r['placements']
        picked[key] = r
    return picked


def apply(final, name, cache, work, say=print, backup=None):
    """the patch step: the package's own GDTs edited. -> (report, not_yet)"""
    final = Path(final)
    bo3 = final / 'bo3'
    rep, nyt = dict(schema='cw-bo3-glow-glass-v1', map=name, materials=[]), []
    if os.environ.get('CWBO3_GLOW_GLASS', '').lower() in ('off', '0', 'no'):
        say('   glass lit from inside: NOT checked (CWBO3_GLOW_GLASS=off): lamp glass lit by a light inside its fixture stays dark in BO3')
        return dict(rep, off=True), [dict(what='lamp glass lit from inside', why='NOT checked (CWBO3_GLOW_GLASS=off)')]
    cap = Path(cache) / 'source' / 'lights_capture.json'
    if not cap.is_file():
        why = 'the map cache has no lights_capture.json'
        say('!! glass lit from inside: NOT checked: ' + why)
        return dict(rep, error=why), [dict(what='lamp glass lit from inside', why='NOT checked: ' + why)]
    known = {}
    try:          # (2026-12-13) what an earlier run made glow, so a run again decides it per placement too
        for x in json.loads((final / 'report' / 'glow_glass_report.json').read_text(encoding='utf8')).get('materials') or []:
            if x.get('was') in TYPES:
                known[x['material'].lower()] = x['was']
    except (OSError, ValueError):
        pass
    rows = plan([bo3], cap, say, known=known)
    picked = choose(rows, say, cap=brightest_authored([bo3]))
    split = {k: r for k, r in picked.items() if r.get('split')}
    for k, r in split.items():
        if k in known:          # an earlier run lit it everywhere: back to its backlit type (only its copy glows now)
            raw = Path(r['gdt']).read_bytes()
            t = raw.decode('utf8', errors='replace')
            pat = re.compile(r'(\r?\n\t"%s" \( "material\.gdf" \)\s*\{.*?"materialType" ")([^"]*)(")' % re.escape(r['material']), re.S)
            t2 = pat.sub(lambda q: q.group(1) + r['type'] + q.group(3), t, count=1)
            if t2 != t:
                if backup:
                    bk = Path(backup) / Path(r['gdt']).relative_to(final)
                    if not bk.exists():
                        bk.parent.mkdir(parents=True, exist_ok=True)
                        bk.write_bytes(raw)
                Path(r['gdt']).write_bytes(t2.encode('utf8'))
                say('   glass lit from inside: %s back to %s (an earlier run lit all %d placements; %d have a light inside)' % (
                    r['material'], r['type'], r['placements'], r['lit']))
    if split:
        rep['split'] = apply_split(bo3, name, split, say, backup)
    picked = {k: r for k, r in picked.items() if not r.get('split')}
    by_gdt = {}
    for k, r in picked.items():
        by_gdt.setdefault(r['gdt'], {})[k] = r
    for g, ch in by_gdt.items():
        raw = Path(g).read_bytes()
        t = raw.decode('utf8', errors='replace')
        new, done = edit_gdt(t, ch, say)
        if done:
            if backup:
                bk = Path(backup) / Path(g).relative_to(final)
                if not bk.exists():
                    bk.parent.mkdir(parents=True, exist_ok=True)
                    bk.write_bytes(raw)
            Path(g).write_bytes(new.encode('utf8'))
    for k, r in sorted(picked.items()):
        rep['materials'].append(dict(material=r['material'], was=r['type'], now=r['new_type'], glow=r['glow'], placements=r['placements'], lit=r['lit']))
        say('   glass lit from inside: %s glows (%s -> %s, scaleRGB %.4g): %d of its %d placements have a Cold War light inside' % (
            r['material'], r['type'], r['new_type'], max(r['glow']), r['lit'], r['placements']))
    say('glass lit from inside: %d backlit materials glow like Cold War (a light inside their fixture), %d glow only where a light is inside '
        '(copies), %d backlit materials have no light inside' % (len(picked), len(split), sum(1 for r in rows.values() if not r['lit'])))
    rp = final / 'report' / 'glow_glass_report.json'
    rp.parent.mkdir(parents=True, exist_ok=True)
    rp.write_text(json.dumps(rep, indent=1), encoding='utf8')
    return rep, nyt


SPLIT_GDT = '%s_glow_glass.gdt'
SAME_SPOT = 0.25          # units: a prefab misc_model this close to a measured placement (same model) is that placement


def _glow_body(text_body, r):
    """an entry body turned glowing (as edit_gdt does for a whole material)"""
    g = np.array(r['glow'])
    peak = float(g.max())
    tint = ' '.join('%.6f' % _srgb(x / peak) for x in g) + ' 1'
    nl = '\r\n' if '\r\n' in text_body else '\n'
    for k, v in {'materialType': r['new_type'], 'colorMap00': '', 'colorTint1': tint, 'scaleRGB': '%.6g' % peak, 'emissiveIncompetence': '0'}.items():
        pat = re.compile(r'("%s" ")([^"]*)(")' % re.escape(k))
        text_body = pat.sub(lambda q: q.group(1) + v + q.group(3), text_body, count=1) if pat.search(text_body) else text_body + nl + '\t\t"%s" "%s"' % (k, v)
    return text_body


def apply_split(bo3, name, split, say=print, backup=None):
    """(2026-12-13) the materials whose placements are lit only in part: a glowing COPY of the material, model copies naming it for the models of
    the lit placements, and only those placements repointed (the per-placement colour copies' way: colour_sets). -> report rows"""
    from . import colour_sets as CS, material_conflicts as MC
    bo3 = Path(bo3)
    sd = bo3 / 'source_data' / 'cold_war' / name
    entries = CS.gdt_entries(bo3 / 'source_data', deep=True)
    nl = '\r\n'
    lines, out, written = ['{'], [], set()
    # the prefab blocks, per file
    root = bo3 / 'map_source'
    blocks = []
    from . import terrain_contact as TC
    for f in (root.rglob('*.map') if root.is_dir() else []):
        if any(part.lower() in TC.SKIP_DIRS for part in f.relative_to(root).parts[:-1]) or 'gallery' in f.name.lower():
            continue
        t = f.read_bytes().decode('utf8', errors='replace')
        if 'misc_model' in t:
            blocks.append([f, t, CS._entity_blocks(t), []])
    for key, r in sorted(split.items()):
        mat = r['material']
        ent = entries.get(('material', mat.lower()))
        if ent is None:
            say('   !! glass lit from inside: %s NOT split: no GDT entry' % mat)
            continue
        new_mat = CS.copy_name(mat, 'glow ' + json.dumps([round(x, 4) for x in r['glow']]))
        body = ''.join('\t\t"%s" "%s"\n' % kv for kv in ent[1].items())
        body = _glow_body(body.rstrip('\n'), r)
        lines += ['\t"%s" ( "material.gdf" )' % new_mat, '\t{'] + body.split('\n') + ['\t}']
        row = dict(material=mat, copy=new_mat, placements=r['placements'], lit=r['lit'], glow=r['glow'], models={}, repointed=0, not_found=0)
        for model in sorted({sp['model'] for sp in r['spots'] if sp['lit']}):
            xe = entries.get(('xmodel', model.lower()))
            if xe is None:
                say('   !! glass lit from inside: model %s NOT copied: no xmodel entry' % model)
                continue
            new_model = CS.copy_name(model, 'glow %s %s' % (mat, new_mat))
            kv, why, named = dict(xe[1]), None, 0
            for fld in CS.XFIELDS:
                if fld not in kv:
                    continue
                src = bo3 / 'model_export' / kv[fld].replace('\\\\', '\\')
                rel = Path('cold_war') / name / 'colour_sets' / new_model / src.name
                if not src.is_file():
                    why = 'its level file %s is missing' % src.name
                    break
                raw, n = MC.rename_material(MC.read_bin(src), mat, new_mat)
                # (2026-12-16, Amsterdam: 5 lamp models stayed unlit) Cold War's lower levels often drop the lamp glass (p9_ams_lamp_ext_wall_metal_01's
                # LOD7 has no bulb, p7_light_sconce_vintage_01's LOD1 no light): such a level is copied as it is; the model is refused only when NO
                # level names the material
                named += 1 if n else 0
                dst = bo3 / 'model_export' / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                MC.write_bin(dst, raw)
                kv[fld] = str(rel).replace('\\', '\\\\')
            if why is None and not named:
                why = 'none of its levels names %s' % mat
            if why:
                say('   !! glass lit from inside: model %s NOT copied: %s (its lit lamps stay unlit)' % (model, why))
                continue
            lines += ['\t"%s" ( "xmodel.gdf" )' % new_model, '\t{'] + ['\t\t"%s" "%s"' % kv_ for kv_ in kv.items()] + ['\t}']
            written.add(new_model)
            row['models'][model] = new_model
            for sp in r['spots']:          # only the lit placements of this model
                if not sp['lit'] or sp['model'] != model:
                    continue
                hit = None
                for fb in blocks:
                    for st, en, bd in fb[2]:
                        if '"classname" "misc_model"' not in bd or st in [x[0] for x in fb[3]]:
                            continue
                        mm = re.search(r'^"model" "([^"]+)"', bd, re.M)
                        mo = re.search(r'^"origin" "([^"]+)"', bd, re.M)
                        if not mm or not mo or mm.group(1).lower() != model.lower():
                            continue
                        try:
                            o = [float(x) for x in mo.group(1).split()]
                        except ValueError:
                            continue
                        if max(abs(o[i] - sp['origin'][i]) for i in range(3)) <= SAME_SPOT:
                            hit = (fb, st, en, re.sub(r'^"model" "[^"]+"', '"model" "%s"' % new_model, bd, count=1, flags=re.M))
                            break
                    if hit:
                        break
                if hit:
                    hit[0][3].append(hit[1:])
                    row['repointed'] += 1
                else:
                    row['not_found'] += 1
        out.append(row)
        say('   glass lit from inside: %s glows ONLY where a light is inside: %d of %d placements have one, %d switched to the glowing copy (copy %s, '
            '%d model copies)%s' % (mat, r['lit'], r['placements'], row['repointed'], new_mat, len(row['models']),
                                    ('; !! %d lit placements not switched (not found in the prefabs, or their model was not copied)' % (r['lit'] - row['repointed']))
                                    if row['repointed'] < r['lit'] else ''))
    if len(lines) > 1:
        sd.mkdir(parents=True, exist_ok=True)
        g = sd / (SPLIT_GDT % name)
        if g.is_file() and backup:
            bk = Path(backup) / g.relative_to(bo3.parent)
            bk.parent.mkdir(parents=True, exist_ok=True)
            if not bk.exists():
                bk.write_bytes(g.read_bytes())
        g.write_bytes((nl.join(lines + ['}']) + nl).encode('utf8'))
    for f, t, _b, edits in blocks:
        if not edits:
            continue
        if backup:
            bk = Path(backup) / f.relative_to(bo3.parent)
            bk.parent.mkdir(parents=True, exist_ok=True)
            if not bk.exists():
                bk.write_bytes(f.read_bytes())
        parts, last = [], 0
        for st, en, nb in sorted(edits):
            parts += [t[last:st], nb]
            last = en
        parts.append(t[last:])
        f.write_bytes(''.join(parts).encode('utf8'))
    return out
