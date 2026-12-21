"""Greyhound model exports (XMODEL_BIN / XMODEL_EXPORT / CAST, one file per LOD) -> BO3 xmodel.gdf entries with the LOD chain.

    <out>/model_export/<set>/<model>/<model>_LOD<k>.<ext>     the exported level files, most detailed first
    xmodel entries in the same GDT as the materials            filename + mediumLod / lowLod / lowestLod / lod4File..lod7File

Greyhound writes these files when `export_xmbin` or `export_xmexport` is on; `exportalllods` gives every level. Its LOD number is
not trusted as an order (with `match_game_lod_index` it is the game's slot, where Cold War's highest slot is the most detailed):
levels are ordered by size, most triangles first, and a level that is not smaller than the one above it is left out.
Material names inside an XMODEL_EXPORT are rewritten to the names the material GDT uses; an XMODEL_BIN is copied as it is, and a
model whose BIN refers to a renamed material is reported.

LOD distances (2026-12-03): LODBiasPercent from Cold War's per-model LOD scale; *LodDist is NOT written.
    Black Ops 3's linker IGNORES highLodDist .. lod7Dist (and APE hides them): it derives each level's threshold (XModel +0x64) from the level's
    own triangles, by the same rule as Cold War, and the model is CUT beyond its coarsest level's threshold. Cold War multiplies that rule by a
    per-model LOD scale (header +0x94, 2^(n/4)); BO3 behaves as one fixed scale, Cold War's default 2^(-5/4) = 0.4204. Measured on Miami's
    linked fastfile: (Cold War far distance)^2 / (BO3 threshold x 134,362) = scale / 0.4204 at every level (622 of 2,674 models not 0.4204).
    LODBiasPercent b is honoured as XModel +0x44 = 2^(-b), a factor on every threshold (test 9:11 pm: b 4 -> 0.0625, thresholds unchanged).
    So b = -log2(scale / 0.4204) in 0.25 steps puts every level and the cut back at Cold War's distances (lod_bias). The tool's own range is
    -4 .. 20 (xmodel.awi), but the linker honours lower values: read back 2026-12-05 from zm_miami.ff linked 12-04 6 pm, -11.75 -> +0x44
    3444.31 (= 2^11.75) and -9.5 -> 724.08. The export writes -16 .. 20 (BIAS_MIN); a model beyond is clamped, flagged LOD_BIAS_CLAMPED, said.
    Cold War's second rule, which BO3 has no field for: the coarsest slot is not cut before ~324 x the bounding radius (a size floor, ~5 px on
    screen). When the last level written carries that floor (its far distance 2.5x the next one or more), or Cold War's coarser levels are not
    written at all, BO3 cuts the model nearer (measured on Miami: 383 of the 417 such models found, 56 others). BO3's cut is computed exactly:
    the linker's threshold of a level is (LOD0's mean triangle area) x N0 / N_level (2026-12-04, 784 of 791 models within 0.1%), so the last
    level's cut = the level before it x sqrt(its triangles / the last level's triangles). (2026-12-05, the user: "yes", for the next export)
    The bias is then lowered just enough to put that cut at Cold War's (LOD_FLOOR_FIXED, said and listed in lod_cut_fixed.txt). It moves EVERY
    level of that model out by the same factor (more triangles drawn far away: the cost the user accepted). CWBO3_LOD_FLOOR=off goes back to
    only flagging them (CUT_EARLY). A model whose cut cannot be computed (triangle counts unknown) stays CUT_EARLY.
    Cold War: the xmodel header holds, per LOD slot (slot 0 the coarsest), the square of the farthest distance in inches the slot is drawn at
    (+0x74 + 4 x slot). The LOD record's +0x38 float (Greyhound / GrayWolf "LodDistance") is the level's typical triangle area, not a distance.
    Where the data comes from: Greyhound writes <model>.lods.json beside the level files (with lod_scale); else the offline reader
    (cw_offline_probe/cw_lod_distances.py) reads the map's prepared zone (CWBO3_LOD_ZONE).
"""
import json
import math
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

from . import bo3find, cast

LOD_KEYS = ('filename', 'mediumLod', 'lowLod', 'lowestLod', 'lod4File', 'lod5File', 'lod6File', 'lod7File')
CUT_EARLY = 'CUT EARLY'          # the flag of a model BO3 cuts nearer than Cold War (coarser levels not written, or Cold War's size floor)
EARLY = 0.9                      # ... nearer than this share of Cold War's cut distance
FLOOR_JUMP = 2.5                 # Cold War's coarsest far distance this many times the next one = its size floor, not its triangle rule
LOD_BIAS_CLAMPED = 'LOD BIAS CLAMPED'          # the flag of a model whose LODBiasPercent is outside BIAS_MIN .. BIAS_MAX
LOD_FLOOR_FIXED = 'CUT FIXED'    # the flag of a model BO3 would cut nearer than Cold War, given the LODBiasPercent that brings its cut to Cold War's
CW_DEFAULT_SCALE = 2 ** -1.25    # Cold War's default LOD scale (0.4204): BO3's linker behaves as this one
BIAS_MIN, BIAS_MAX = -16.0, 20.0  # LODBiasPercent written: the tool says -4 .. 20 (deffiles/xmodel.awi); the linker honours lower (module text)


def floor_fix_on():
    """the size-floor fix (module text) is on unless CWBO3_LOD_FLOOR=off"""
    return os.environ.get('CWBO3_LOD_FLOOR', '').strip().lower() not in ('off', '0', 'no')
LEVEL = re.compile(r'^(?P<name>.+)_LOD(?P<n>\d+)\.(?P<ext>xmodel_bin|xmodel_export)$', re.I)
MATERIAL = re.compile(r'^(MATERIAL\s+\d+\s+")([^"]*)(".*)$')


# world / spline chunk models: <map>_world_xm3_ym3, split ones <map>_world_x0_y0_01, and the world's brush models <map>_world_bm3 (2026-12-07,
# mp_kgb: the split chunks and the brush models did not match and kept bullet collision "High"; the brush models are 2-triangle flat mode
# markings - their bullet collision from one flat quad is the likeliest cause of the linker crash, null read at +0x3c, 3 times)
WORLD_CHUNK = re.compile(r'_(world|splines)_(xm?\d+_ym?\d+(_\d+)*|bm\d+)$')
BULLET_LOD = ('High', 'Medium', 'Low', 'Lowest', 'LOD4', 'LOD5', 'LOD6', 'LOD7')   # BulletCollisionLOD value naming detail level 0..7


def find(folders):
    """{(directory, model name): {'bin': {n: path}, 'export': {n: path}}} for every model Greyhound exported under the folders"""
    out = {}
    for r in folders:
        for d, dirs, fs in os.walk(r):
            dirs[:] = [x for x in dirs if x not in ('_images', '_mat_info')]
            for f in fs:
                m = LEVEL.match(f)
                if m:
                    kind = 'bin' if m['ext'].lower() == 'xmodel_bin' else 'export'
                    out.setdefault((d, m['name']), {'bin': {}, 'export': {}})[kind][int(m['n'])] = os.path.join(d, f)
    return out


def read_export(path):
    """(faces, bones, material names, highest bone number a vertex names, most bones on one vertex) of an XMODEL_EXPORT"""
    faces = bones = top = most = 0
    mats = []
    in_verts = False
    with open(path, encoding='utf8', errors='replace') as f:
        for ln in f:
            if in_verts and ln.startswith('BONE '):
                i = int(ln.split()[1])
                if i > top:
                    top = i
            elif in_verts and ln.startswith('BONES '):
                k = int(ln.split()[1])
                if k > most:
                    most = k
            elif ln.startswith('NUMVERTS'):
                in_verts = True
            elif ln.startswith('NUMFACES'):
                faces = int(ln.split()[1])
                in_verts = False
            elif ln.startswith('NUMBONES'):
                bones = int(ln.split()[1])
            elif ln.startswith('MATERIAL '):
                m = MATERIAL.match(ln.rstrip('\r\n'))
                if m:
                    mats.append(m[2])
    return faces, bones, mats, top, most


KEEP_BONES = os.environ.get('CWBO3_KEEP_BONES') == '1'
RIGID = ['NUMBONES 1', 'BONE 0 -1 "tag_origin"', '', 'BONE 0', 'OFFSET 0.000000, 0.000000, 0.000000', 'SCALE 1.000000, 1.000000, 1.000000',
         'X 1.000000, 0.000000, 0.000000', 'Y 0.000000, 1.000000, 0.000000', 'Z 0.000000, 0.000000, 1.000000', '']


def needs_one_bone(r):
    """A level that Black Ops 3 cannot take as it is: a vertex names a bone that is not in the bone list (Cold War "siege" models carry one fake
    bone and weights to bones 47, 48 ...; seen on 51 Nuketown models, which Radiant refuses). And, for the static props this plugin makes, any
    skeleton: Cold War bone lists can have a parent after its child, which Radiant asserts on. CWBO3_KEEP_BONES=1 keeps a skeleton that is valid."""
    if r['bones'] is None:
        return False
    return r['top'] >= max(r['bones'], 1) or (r['bones'] > 1 and not KEEP_BONES)


def one_bone(lines):
    """the lines of an XMODEL_EXPORT with its skeleton replaced by one bone, tag_origin, and every vertex on that bone (the mesh stays where it is:
    vertex positions in the file are already in model space)"""
    state = 'head'
    for ln in lines:
        if state == 'head':
            if ln.startswith('NUMBONES'):
                state = 'bones'
                for x in RIGID:
                    yield x + '\n'
            else:
                yield ln
        elif state == 'bones':
            if ln.startswith('NUMVERTS'):
                state = 'verts'
                yield ln
        elif state == 'verts':
            if ln.startswith('BONES '):
                yield 'BONES 1\nBONE 0 1.000000\n'
            elif ln.startswith('BONE '):
                continue
            else:
                if ln.startswith('NUMFACES'):
                    state = 'rest'
                yield ln
        else:
            yield ln


def level_info(path):
    """the level's own info file (<level>.modelinfo.json, written by Greyhound beside it) -> (faces, bones, material names, highest bone number a
    vertex names, most bones on one vertex, bounds or None), or None when there is none"""
    f = os.path.splitext(path)[0] + '.modelinfo.json'
    if not os.path.isfile(f):
        return None
    try:
        with open(f, encoding='utf8') as g:
            j = json.load(g)
        bb = (j['mins'], j['maxs']) if j.get('mins') and j.get('maxs') else None
        return int(j['faces']), int(j['bones']), list(j['materials']), int(j['top_bone_index']), int(j['most_weights']), bb
    except (ValueError, KeyError, TypeError, OSError):
        return None          # unreadable: the text is read instead


def chain(levels):
    """The levels of one model, most detailed first: [(path, kind, faces or None)]. XMODEL_EXPORT levels are ordered by their face count;
    with only XMODEL_BIN the file size stands in for it. A level without faces, or not smaller than the one above it, is left out."""
    rows = []
    for n in sorted(set(levels['bin']) | set(levels['export'])):
        b, e = levels['bin'].get(n), levels['export'].get(n)
        info = level_info(b or e)
        if info:
            faces, bones, mats, top, most, bb = info
        else:
            faces, bones, mats, top, most = read_export(e) if e else (None, None, [], 0, 0)
            bb = None
        rows.append(dict(n=n, bin=b, export=e, faces=faces, bones=bones, mats=mats, top=top, most=most, size=os.path.getsize(b or e), bounds=bb, info=bool(info)))
    key = (lambda r: r['faces']) if all(r['faces'] is not None for r in rows) else (lambda r: r['size'])
    rows.sort(key=lambda r: (-key(r), r['n']))
    kept, left = [], []
    for r in rows:
        if r['faces'] == 0:
            left.append((r['n'], 'no faces (an impostor level)'))
        elif kept and key(r) >= key(kept[-1]):
            left.append((r['n'], 'not smaller than the level above'))
        elif len(kept) == len(LOD_KEYS):
            left.append((r['n'], 'more than 8 levels'))
        else:
            kept.append(r)
    return kept, left


def read_lods(d, name):
    """Greyhound's <model>.lods.json beside the level files -> {'slots': [...], 'source': 'Greyhound'}, or None when there is none"""
    f = os.path.join(d, name + '.lods.json')
    if not os.path.isfile(f):
        return None
    try:
        with open(f, encoding='utf8') as g:
            j = json.load(g)
        return {'slots': [s for s in j['slots'] if isinstance(s, dict)], 'source': 'Greyhound', 'lod_scale': j.get('lod_scale')}
    except (ValueError, KeyError, TypeError, OSError):
        return None


def game_name(d, name):
    """the name the game gives a model: model_identity.json beside its levels when Greyhound shortened it (a baked prefab model
    *<name>.map_<id>_16), else the levels' own name"""
    try:
        with open(os.path.join(d, 'model_identity.json'), encoding='utf8') as g:
            return json.load(g).get('original_name') or name
    except (OSError, ValueError):
        return name


def zone_lods(names, zone, work):
    """{game name: record} read from the map's prepared zone by the offline reader (cw_offline_probe/cw_lod_distances.py: the xmodel headers
    only, no game, no geometry) -> (records, why none or '')"""
    names = sorted(set(names))
    if not names:
        return {}, ''
    if not zone:
        return {}, 'the map\'s zone is not known here (CWBO3_LOD_ZONE is not set)'
    from . import gamepictures
    probe = gamepictures.probe_folder()
    if probe is None or not (probe / 'cw_lod_distances.py').is_file():
        return {}, 'the offline reader (cw_lod_distances.py) is not set up on this install'
    work = Path(work)
    work.mkdir(parents=True, exist_ok=True)
    nf, of = work / 'lod_names.json', work / 'lod_distances.json'
    nf.write_text(json.dumps(names), encoding='utf8')
    if of.is_file():
        of.unlink()
    r = subprocess.run([sys.executable, '-I', str(probe / 'cw_lod_distances.py'), zone, str(nf), str(of)], cwd=str(probe),
                       capture_output=True, text=True, errors='replace')
    if r.returncode or not of.is_file():
        last = ' | '.join(((r.stdout or '') + (r.stderr or '')).strip().splitlines()[-2:])[:300]
        return {}, 'the offline reader stopped on zone %s (%s)' % (zone, last)
    d = json.loads(of.read_text(encoding='utf8'))
    return {n: dict(rec, source='zone ' + str(rec.get('zone') or zone)) for n, rec in d['models'].items()}, ''


PLAUSIBLE = 1 << 24          # a triangle count the zone gives for a slot whose mesh record it does not decode (0x5555....): not a count


def far_ends(levels, rec):
    """Cold War's far distances for one model's chain of levels, most detailed first: levels = [(Greyhound's LOD number or None, triangles or
    None)], rec = its Cold War record (read_lods / zone_lods). -> ({'far': [far distance in inches of each level, None where the level is no
    Cold War slot], 'cut': Cold War's cut (the farthest any slot is drawn), 'bo3_cut': where BO3 cuts this chain (the last level's far
    distance: BO3 derives it from the same triangles; None when unknown), 'notes': [...]}, '') or (None, why not).
    Each level is found among the Cold War slots (1) by Greyhound's LOD number when the record has it, else by its triangle count (8 or 1%
    either way: the zone rounds some index counts); slots with the same triangles (a level repeated in the game) count as one, at the farthest
    of their distances; (2) a level still not found takes the unused slots between its found neighbours in Cold War's detail order (the
    highest slot is the most detailed): for some slots the zone gives no usable triangle count (0, or a number of billions: a mesh record it
    does not decode), while their distance (the model header's) is fine. Measured on Miami: 123 of 4,980 entries needed (2)."""
    slots = [s for s in (rec or {}).get('slots') or [] if isinstance(s, dict)]
    if not slots:
        return None, 'no Cold War LOD record'
    order = sorted(slots, key=lambda t: -int(t.get('slot') or 0))
    pos = {id(t): i for i, t in enumerate(order)}

    def tri(t):
        f = t.get('faces')
        return f if isinstance(f, int) and 0 < f < PLAUSIBLE else None

    def group(t):
        return [u for u in slots if tri(t) is not None and tri(u) == tri(t)] or [t]
    match, used, notes = [None] * len(levels), set(), []
    for k, (n, faces) in enumerate(levels):
        s = next((t for t in slots if n is not None and t.get('file_lod') == n), None)
        if faces is not None and (s is None or (tri(s) is not None and tri(s) != faces)):
            exact = [t for t in slots if tri(t) == faces]
            near = sorted(((abs(tri(t) - faces), pos[id(t)]), t) for t in slots if tri(t) is not None and abs(tri(t) - faces) <= max(8, faces // 100))
            s = exact[0] if exact else near[0][1] if near else (s if s is not None and tri(s) is None else None)
        if s is not None:
            match[k] = group(s)
            used |= {id(t) for t in match[k]}
    k = 0
    while k < len(levels):          # (2) runs of levels not found, between found neighbours
        if match[k] is not None:
            k += 1
            continue
        e = k
        while e < len(levels) and match[e] is None:
            e += 1
        lo = max(pos[id(t)] for t in match[k - 1]) if k else -1
        hi = min(pos[id(t)] for t in match[e]) if e < len(levels) else len(order)
        # a slot whose count fits between the neighbours' is believed: it is another level than this one. One that does not fit (Miami's
        # pickup: 10,504 between 2,186 and 1,384) or has none is not.
        top = min((tri(t) or PLAUSIBLE) for t in match[k - 1]) if k else PLAUSIBLE
        bottom = max((tri(t) or 0) for t in match[e]) if e < len(levels) else 0
        free = [t for t in order[lo + 1:hi] if id(t) not in used and not (tri(t) is not None and bottom < tri(t) < top)]
        if e - k == 1 and free:
            match[k] = free
        elif free and len(free) == e - k:
            for j in range(k, e):
                match[j] = [free[j - k]]
        for j in range(k, e):
            if match[j] is not None:
                notes.append('level %d (%s triangles) is slot %s by its place among the Cold War levels (the zone gives %s no usable triangle count)' % (
                    j, levels[j][1], '/'.join(str(t.get('slot')) for t in match[j]), 'it' if len(match[j]) == 1 else 'them'))
        k = e
    far = [max(float(t.get('far_distance') or 0) for t in m) if m else None for m in match]
    cut = max((float(t.get('far_distance') or 0) for t in slots), default=0.0)
    unmatched = [k for k, f in enumerate(far) if f is None]
    if unmatched:
        notes.append('level(s) %s are none of the %d Cold War levels (%s triangles)' % (
            ', '.join('%d (%s triangles)' % (k, levels[k][1]) for k in unmatched), len(slots), ', '.join(str(t.get('faces')) for t in slots)))
    return dict(far=[round(f, 1) if f else f for f in far], cut=round(cut, 1), bo3_cut=round(far[-1], 1) if far[-1] else None, notes=notes), ''


ENTRY = re.compile(r'(\t"([^"]+)" \( "xmodel\.gdf" \)\r?\n\t\{\r?\n)(.*?)(\t\}\r?\n)', re.S)
LEVEL_LINE = re.compile(r'"(filename|mediumLod|lowLod|lowestLod|lod[4-7]File)" "([^"]*)"')


def gdt_models(text):
    """the xmodel entries of a GDT's text -> [(name, [its level files, most detailed first, as the GDT writes them])]"""
    out = []
    for m in ENTRY.finditer(text):
        got = dict((k, v) for k, v in LEVEL_LINE.findall(m[3]) if v)
        out.append((m[2], [got[k] for k in LOD_KEYS if k in got]))
    return out


BIAS_LINE = re.compile(r'(\t\t"LODBiasPercent" ")([^"]*)("\r?\n)')


def set_gdt_bias(text, plan):
    """plan {xmodel name: LODBiasPercent} -> (the GDT's text with it, entries changed). Only that one line of an entry is added (before the
    entry's closing brace) or its value changed; b 0 writes nothing (an existing line is left as it is); every other byte stays (CRLF kept)."""
    nl = '\r\n' if '\r\n' in text else '\n'
    n = [0]

    def sub(m):
        b = plan.get(m[2])
        if not b:
            return m[0]
        v = bias_text(b)
        have = BIAS_LINE.search(m[3])
        if have:
            if have[2] == v:
                return m[0]
            body = m[3][:have.start(2)] + v + m[3][have.end(2):]
        else:
            body = m[3] + '\t\t"LODBiasPercent" "%s"%s' % (v, nl)
        n[0] += 1
        return m[1] + body + m[4]
    return ENTRY.sub(sub, text), n[0]


def lod_bias(scale):
    """BO3's LODBiasPercent for a Cold War per-model LOD scale (module text) -> (b in 0.25 steps, clamped to BIAS_MIN .. BIAS_MAX; the value it
    should have been when clamped, else None), or (None, None) when the scale is not known. b 0 = the default: nothing to write."""
    try:
        scale = float(scale)
    except (TypeError, ValueError):
        return None, None
    if not (scale > 0 and math.isfinite(scale)):
        return None, None
    b = round(-math.log2(scale / CW_DEFAULT_SCALE) * 4) / 4 + 0.0          # + 0.0: no -0.0
    c = min(max(b, BIAS_MIN), BIAS_MAX)
    return c, (b if c != b else None)


def bias_text(b):
    """the GDT text of a LODBiasPercent value: -1.25, 0.75, 3"""
    return ('%.2f' % b).rstrip('0').rstrip('.')


def cut_check(levels, rec):
    """the LOD bias and the CUT of one model's chain against Cold War's -> (report fields, [flags]). With its LODBiasPercent (lod_bias) BO3
    draws each level to Cold War's far distance and cuts the model beyond its last level; it is nearer than Cold War's cut when Cold War's
    coarser levels are not written, when the last level carries Cold War's size floor (module text), or when the bias had to be clamped."""
    if len(levels) < 1 or not rec:
        return {}, []
    got, why = far_ends(levels, rec)
    if got is None:
        return {'lod_check': why}, []
    b, wanted = lod_bias(rec.get('lod_scale'))
    base = wanted if wanted is not None else b          # the scale's own bias before any clamping (None: the scale is not known)
    want = base          # the bias this model should have; written clamped to BIAS_MIN .. BIAS_MAX
    out = {'cold_war_far': got['far'], 'cold_war_cut': got['cut'], 'lod_scale': rec.get('lod_scale'), 'lod_bias': b}
    if got['notes']:
        out['lod_notes'] = got['notes']
    flags = []
    last, cut = got['far'][-1], got['cut']
    if last and cut:
        fars = sorted({float(t.get('far_distance') or 0) for t in rec.get('slots') or [] if t.get('far_distance')})
        lower = [f for f in fars if f < last * 0.999]
        est = reason = None
        rough = False
        if last < EARLY * cut:
            est, reason = last, 'Cold War\'s coarser levels are not written'
        elif lower and last / lower[-1] >= FLOOR_JUMP:
            est = floor_cut(levels, got['far'])
            if est is None:          # the triangle counts are not known: the old estimate, never used for a bias
                est, rough = lower[-1] * 1.3, True
            elif est >= EARLY * cut:          # BO3's own triangle rule already reaches Cold War's cut (a last level with very few triangles)
                out['bo3_cut'] = round(est, 1)
                est = None
            reason = 'its last level carries Cold War\'s size floor (%.1fx the next level)' % (last / lower[-1])
        if est is None:
            out.setdefault('bo3_cut', round(last, 1))
        elif floor_fix_on() and not rough and est > 0:
            b0 = base or 0.0
            want = math.floor((b0 - 2 * math.log2(cut / est)) * 4) / 4 + 0.0          # down to 0.25 steps: the cut lands at Cold War's or just beyond
            nb = min(max(want, BIAS_MIN), BIAS_MAX)
            reach = est * 2 ** ((b0 - nb) / 2)
            out.update(lod_bias=nb, lod_floor_bias=round(nb - b0, 2), bo3_cut_without_fix=round(est, 1), bo3_cut=round(reach, 1))
            if reach >= EARLY * cut:
                flags.append('%s: Cold War draws it to %.0f units; %s, so BO3 would cut it near %.0f: LODBiasPercent %s draws it to %.0f '
                             '(every level of it switches %.1fx farther)' % (LOD_FLOOR_FIXED, cut, reason, est, bias_text(nb), reach, reach / est))
            else:
                flags.append('%s: Cold War draws it to %.0f units; %s: even LODBiasPercent %s (the lowest the export writes) draws it only to %.0f' % (
                    CUT_EARLY, cut, reason, bias_text(nb), reach))
        else:
            out['bo3_cut'] = round(est, 1)
            flags.append('%s: Cold War draws it to %.0f units; %s: BO3 cuts it %s %.0f' % (CUT_EARLY, cut, reason, 'likely near' if rough else 'at', est))
    nb = out['lod_bias']
    if want is not None and nb is not None and want != nb:          # the distances BO3 gets are off by the part of the factor the field cannot hold
        flags.append('%s: LODBiasPercent %s is outside %g .. %g, written as %s: every level and the cut at %.2fx Cold War\'s distance' % (
            LOD_BIAS_CLAMPED, bias_text(want), BIAS_MIN, BIAS_MAX, bias_text(nb), 2 ** ((want - nb) / 2)))
    return out, flags


def floor_cut(levels, far):
    """where BO3 cuts a chain whose last level carries Cold War's size floor (module text), at the model's scale bias: the linker's thresholds go
    as 1 / triangles, so the last level reaches the level before it x sqrt(its triangles / the last level's) -> distance, or None (not known)"""
    if len(levels) < 2 or len(far) < 2:
        return None
    n_prev, n_last, f_prev = levels[-2][1], levels[-1][1], far[-2]
    if not (n_prev and n_last and f_prev) or n_prev <= 0 or n_last <= 0:
        return None
    return f_prev * math.sqrt(n_prev / n_last)


def _lz4_block(src):
    """an LZ4 block (pure Python, when the lz4 package is not there)"""
    dst = bytearray()
    i, n = 0, len(src)
    while i < n:
        tok = src[i]
        i += 1
        lit = tok >> 4
        if lit == 15:
            while True:
                b = src[i]
                i += 1
                lit += b
                if b != 255:
                    break
        dst += src[i:i + lit]
        i += lit
        if i >= n:
            break
        off = src[i] | (src[i + 1] << 8)
        i += 2
        ml = tok & 15
        if ml == 15:
            while True:
                b = src[i]
                i += 1
                ml += b
                if b != 255:
                    break
        ml += 4
        st = len(dst) - off
        if off >= ml:
            dst += dst[st:st + ml]
        else:
            for k in range(ml):
                dst.append(dst[st + k])
    return bytes(dst)


def level_faces(path):
    """the triangle count of one level file, or None: XMODEL_BIN = '*LZ4*', u32 size, an LZ4 block whose NUMFACES block is 0xBE92 + u32 (as
    Greyhound and export2bin write it; checked 2026-12-03 on 2,405 of Miami's levels against the faces the model report gives them);
    XMODEL_EXPORT = its NUMFACES line"""
    import struct
    try:
        with open(path, 'rb') as f:
            b = f.read()
    except OSError:
        return None
    if b[:5] == b'*LZ4*':
        size = struct.unpack_from('<I', b, 5)[0]
        try:
            import lz4.block
            d = lz4.block.decompress(b[9:], uncompressed_size=size)
        except ImportError:
            d = _lz4_block(b[9:])
        except Exception:          # noqa: BLE001 - a damaged file: no count
            return None
        k = d.find(b'\x92\xbe\x00\x00')
        while k >= 0 and k % 4:
            k = d.find(b'\x92\xbe\x00\x00', k + 1)
        return struct.unpack_from('<I', d, k + 4)[0] if 0 <= k <= len(d) - 8 else None
    m = re.search(rb'^NUMFACES (\d+)', b, re.M)
    return int(m[1]) if m else None


def _scan(job):
    """(a process of its own) one model's levels -> (kept, left out, bounds or None)"""
    levels, want_bounds = job
    kept, left = chain(levels)
    bb = None
    if want_bounds:
        bb = next((r['bounds'] for r in kept if r.get('bounds')), None) if any(r.get('info') for r in kept) else \
            next((b for b in (cast.export_bounds(r['export']) for r in kept if r['export']) if b), None)
    return kept, left, bb


def _place(src, dst):
    """the file under its new name without copying its bytes when the disk allows it (a hard link: the same file twice in the folder list);
    a copy otherwise. On a slow disk the copy of 8,000 level files was minutes of the model step (Game Show, 2026-11-26)."""
    try:
        if os.path.lexists(dst):
            os.remove(dst)
        os.link(src, dst)
    except OSError:
        shutil.copyfile(src, dst)


def _write(job):
    """(a process of its own) write one model's level files -> (files, levels the converter left as text, materials renamed inside a binary)"""
    kept, renames, fix, dst, bo3, set_name, converter = job
    dst = Path(dst)
    dst.mkdir(parents=True, exist_ok=True)
    files, renamed_in_bin = [], set()
    for k, (r, rename) in enumerate(zip(kept, renames)):
        if r['bin'] and not rename and not (fix and r['export']):                      # the binary file as Greyhound wrote it
            ext = 'xmodel_bin'
            _place(r['bin'], dst / f'LOD{k}.{ext}')
        elif r['export']:                                # text: material names rewritten to the GDT's
            ext = 'xmodel_export'
            with open(r['export'], encoding='utf8', errors='replace') as f, open(dst / f'LOD{k}.{ext}', 'w', encoding='utf8', newline='\n') as g:
                for ln in (one_bone(f) if fix else f):
                    m = MATERIAL.match(ln.rstrip('\r\n')) if ln.startswith('MATERIAL ') else None
                    g.write(m[1] + rename.get(m[2], m[2]) + m[3] + '\n' if m else ln)
        else:
            # (2026-12-11, zm_raid: p9_rm_rai_foliage_cactus_star_med_01 named mtl_p7_soc_foliage_cactus_star_01, the GDT wrote it as
            # cw_mtl_p7_... -> missing material in game) a level that exists only as XMODEL_BIN gets the GDT's names INSIDE the binary, by the
            # installer's own rename (material_conflicts.rename_material, in use since 2026-11-29); a name it cannot find stays reported
            ext = 'xmodel_bin'
            try:
                from .material_conflicts import read_bin, write_bin, rename_material
                raw_b, left = read_bin(r['bin']), []
                for old_n, new_n in rename.items():
                    raw_b, cnt = rename_material(raw_b, old_n, new_n)
                    if not cnt:
                        left.append(old_n)
                if os.path.lexists(dst / f'LOD{k}.{ext}'):          # never write through an earlier run's hard link into Greyhound's own file
                    os.remove(dst / f'LOD{k}.{ext}')
                write_bin(dst / f'LOD{k}.{ext}', raw_b)
                renamed_in_bin |= set(left)
            except Exception:          # noqa: BLE001 - copied as it is, and every rename reported (as before)
                _place(r['bin'], dst / f'LOD{k}.{ext}')
                renamed_in_bin |= set(rename)
        # LOD<n>.<ext> inside the model's own folder: the folder already says the model, and its name twice made paths of 300+ characters
        # (Windows without long paths, and Black Ops 3's own converter, stop at 260). The GDT names each file, so nothing else changes.
        files.append(f'{set_name}\\\\{bo3}\\\\LOD{k}.{ext}')
    not_converted = _to_bin(dst, files, bo3, converter) if converter else 0
    return files, not_converted, sorted(renamed_in_bin)


def _short_folder(dst, bo3):
    """a folder with a SHORT path on the same disk as dst (a rename there and back, no copy): export2bin cannot write a file whose path has
    256 characters or more (seen 2026-11-27: every level left as text had a path of 256+, none under). The disk's root first, else the temp folder."""
    import tempfile
    import zlib
    tag = '%d_%08x' % (os.getpid(), zlib.crc32(bo3.encode('utf8')))
    drive = os.path.splitdrive(str(Path(dst).resolve()))[0]
    temp = Path(tempfile.gettempdir()) / 'cw2bin'
    # Windows' temp folder when it is on the same drive (the default work folder is there, so it usually is: a rename, no copy); else the
    # root of the drive the files are on (a rename needs one drive)
    order = [temp] if os.path.splitdrive(str(temp))[0].lower() == drive.lower() else [Path(drive + os.sep) / '_cw2bin']
    for base in order:
        try:
            d = base / tag
            d.mkdir(parents=True, exist_ok=True)
            return d
        except OSError:
            continue
    return None


def _to_bin(dst, files, bo3, converter):
    """Black Ops 3's own converter, when the mod tools are on this PC: the text levels of one model become XMODEL_BIN (a tenth of the size,
    and the same converter every offline set goes through). It runs in a folder with a short path under short names (L0, L1, ...) and the
    result is moved back: the converter writes nothing of the file's name into it (checked: byte-identical to a conversion in place).
    A level it does not convert stays as text. -> levels left as text"""
    dst = Path(dst)
    todo = [k for k, f in enumerate(files) if f.endswith('.xmodel_export')]
    if not todo:
        return 0
    work = _short_folder(dst, bo3)
    here = work if work is not None else dst          # no short folder could be made: in place, as before
    names = {k: (f'L{k}' if work is not None else f'LOD{k}') for k in todo}
    if work is not None:
        for k in todo:
            os.replace(dst / f'LOD{k}.xmodel_export', work / f'L{k}.xmodel_export')
    subprocess.run([str(converter), '/nt=4', '*.xmodel_export'], cwd=str(here), capture_output=True)
    not_converted = 0
    for k in todo:
        made, text = here / f'{names[k]}.XMODEL_BIN', here / f'{names[k]}.xmodel_export'
        if not (made.is_file() and made.stat().st_size):          # that level alone, once more
            subprocess.run([str(converter), text.name], cwd=str(here), capture_output=True)
        if made.is_file() and made.stat().st_size:
            if work is not None:
                os.replace(made, dst / f'LOD{k}.XMODEL_BIN')
            text.unlink()
            files[k] = files[k][:-len('export')] + 'bin'
        else:
            not_converted += 1
            if work is not None:
                os.replace(text, dst / f'LOD{k}.xmodel_export')
    if work is not None:
        shutil.rmtree(work, ignore_errors=True)
        try:
            work.parent.rmdir()          # the shared _cw2bin folder, when no other model is using it
        except OSError:
            pass
    return not_converted


def _pool(n_jobs):
    """a process pool for the model step, or None (one model after another): CWBO3_MODEL_JOBS sets the number, 1 switches it off"""
    want = os.environ.get('CWBO3_MODEL_JOBS')
    n = int(want) if want and want.isdigit() else min(12, max(1, (os.cpu_count() or 2) - 2))
    if n < 2 or n_jobs < 8:
        return None
    try:
        from concurrent.futures import ProcessPoolExecutor
        return ProcessPoolExecutor(max_workers=n)
    except (ImportError, OSError):
        return None


def _each(pool, fn, jobs, label=None, names=None):
    """fn over jobs (in the pool when there is one); the tracer shows which job it is on: "model 812 of 2076: <name>" """
    from . import trace
    names = names or []
    out = []
    if label:
        trace.begin(label, 'models.' + fn.__name__)
    try:
        if pool is None:
            for k, j in enumerate(jobs):
                trace.item(k + 1, len(jobs), names[k] if k < len(names) else '')
                out.append(fn(j))
            return out
        try:
            for k, r in enumerate(pool.map(fn, jobs, chunksize=4)):
                out.append(r)
                trace.item(k + 1, len(jobs), names[k] if k < len(names) else '')
            return out
        except Exception as e:          # noqa: BLE001 - the pool could not run (no process could be started): the same work, one after another, and said
            print('!! the model step could not work in parallel (%s: %s): doing one model after another, which is slower' % (type(e).__name__, e), flush=True)
            out = []
            for k, j in enumerate(jobs):
                trace.item(k + 1, len(jobs), names[k] if k < len(names) else '')
                out.append(fn(j))
            return out
    finally:
        if label:
            trace.end()


# (2026-11-30) BO3's linker counts the picture slots of every material of every detail level of a model and stops at 8192
# (xmodel_load_obj.cpp:2512 "texSizeCount doesn't index MAX_TEX_SIZES"): Nuketown's graffiti semi cab had 136 materials x 8 levels = 10,158.
# A model over it keeps its most detailed levels and leaves the lowest out, said in its flags and on screen.
MAX_TEX_SIZES, TEX_SIZES_KEEP = 8192, 8000


def run(folders, out, set_name, material_name, known_materials, model_name, pictures=None):
    """Copy the models' level files and return (GDT text of the xmodel entries, report rows). material_name(n) is the BO3 name the
    material GDT gives a Cold War material, known_materials the names it wrote, model_name(n) the BO3 asset name of a model."""
    converter = bo3find.export2bin()
    body, report, used = [], [], set()
    found = find(folders)
    # a model Greyhound wrote only as CAST (its default format, and what a batch capture of a loaded map gives) is turned into XMODEL_EXPORT text first
    tmp = Path(out) / '_cast_tmp'
    cast_bounds, cast_left = cast.convert(folders, str(tmp), have=list(found))
    from_cast = find([str(tmp)]) if tmp.is_dir() else {}
    found.update(from_cast)
    for f, why in cast_left:
        report.append(dict(name=os.path.basename(f), bo3=None, source=os.path.dirname(f), levels=0, levels_left_out=[], flags=[why], status='no usable level'))
    order = sorted(found.items(), key=lambda kv: kv[0][1].lower())
    pool = _pool(len(order))
    try:
        scans = _each(pool, _scan, [(levels, (d, name) not in from_cast) for (d, name), levels in order],
                      'reading the detail levels of %d models' % len(order), [name for (d, name), _l in order])
        todo = []          # (row, kept, fix, missing, bones): the models whose files are written, in order
        lods, ask, lods_why = {}, {}, {}          # {bo3 name: Cold War LOD record or None}, {bo3 name: game name} still to read from the zone, {bo3 name: why none}
        for ((d, name), levels), (kept, left, bb) in zip(order, scans):
            bo3 = model_name(name)
            row = dict(name=name, bo3=bo3, source=d, levels=len(kept), levels_left_out=left, flags=[])
            if (d, name) in from_cast:
                row['flags'].append('made from a CAST file: rigid, no bones')
                bb = cast_bounds.get(name)
            if bb:
                row['bounds'] = [[round(float(x), 3) for x in bb[0]], [round(float(x), 3) for x in bb[1]]]
            report.append(row)
            if not kept:
                row['status'] = 'no usable level'
                continue
            if bo3.lower() in used:
                row['status'] = 'duplicate_name'
                continue
            used.add(bo3.lower())
            if pictures is not None:          # the linker's texSizeCount: picture slots summed over every level (MAX_TEX_SIZES above)
                per = [sum(pictures(material_name(m)) for m in r['mats']) for r in kept]
                total, had = sum(per), len(kept)
                if total > TEX_SIZES_KEEP and had > 1:
                    while len(kept) > 1 and sum(per) > TEX_SIZES_KEEP:
                        kept = kept[:-1]
                        per = per[:-1]
                    row['levels'] = len(kept)
                    row['flags'].append("TEX SIZES: %d picture slots over its %d detail levels (the BO3 linker stops at %d; kept under %d to be safe): "
                                        "its %d lowest levels are left out (%d slots now)" % (total, had, MAX_TEX_SIZES, TEX_SIZES_KEEP, had - len(kept), sum(per)))
            fix = any(needs_one_bone(r) for r in kept)          # one level asks for it: every level of the model is written with one bone
            renames = [{m: material_name(m) for m in r['mats'] if material_name(m) != m} for r in kept]
            missing = {material_name(m) for r in kept for m in r['mats'] if material_name(m) not in known_materials}
            todo.append((row, kept, fix, missing, renames, str(Path(out) / 'model_export' / set_name / bo3)))
            if not WORLD_CHUNK.search(bo3) and not bo3.lower().startswith('splm_'):          # a Cold War xmodel: its LOD data (lods.json, else the zone below)
                lods[bo3] = read_lods(d, name)
                if lods[bo3] is None:
                    ask[bo3] = game_name(d, name)
        if ask:
            got, why = zone_lods(ask.values(), os.environ.get('CWBO3_LOD_ZONE'), Path(out) / '_lod_tmp')
            for bo3, gname in ask.items():
                lods[bo3] = got.get(gname)
                if lods[bo3] is None:
                    lods_why[bo3] = 'Greyhound wrote no lods.json beside its levels, and %s' % (
                        why or 'the model (%s) is in none of the prepared zones (CWBO3_LOD_ZONE %s)' % (gname, os.environ.get('CWBO3_LOD_ZONE')))
            shutil.rmtree(Path(out) / '_lod_tmp', ignore_errors=True)
        written = _each(pool, _write, [(kept, renames, fix, dst, row['bo3'], set_name, str(converter) if converter else None) for row, kept, fix, missing, renames, dst in todo],
                        'writing %d models (their detail levels into the set)' % len(todo), [row['bo3'] for row, *_r in todo])
    finally:
        if pool is not None:
            pool.shutdown()
    for (row, kept, fix, missing, renames, dst), (files, not_converted, renamed_in_bin) in zip(todo, written):
        bo3 = row['bo3']
        bones = max((r['bones'] or 0) for r in kept)
        fixed = fix and all(r['export'] for r in kept)
        # bullets, grenades and sight on props come from the model's own lowest detail level, the way Black Ops 3 does it (Treyarch: Custom /
        # a LOD on most props; ours were None, so bullets went through every prop). Player movement is the clip brushes'. 2026-11-29.
        # the model's OWN lowest detail level: a value naming a level the model does not have makes the linker reject it as a static model
        # ("bad static model ... using default_static_model": all 52 such models on zm_gluboko had one level and were given 'Lowest')
        entry = {'filename': files[0], 'type': 'animated' if bones > 1 and not fixed else 'rigid', 'scale': '1', 'BulletCollisionLOD': BULLET_LOD[min(len(files), 8) - 1]}
        if WORLD_CHUNK.search(bo3):
            # (2026-12-03, Miami) a world / spline chunk is one ~100k-triangle level: its bullet collision is every triangle, kept resident.
            # 1,995 chunks were 225 MB of the 1,281 MB that ran BO3 out of memory loading the map (zm_silver's models: 38 MB in all).
            # Bullets on the level's own geometry come from the map's collision (Cold War's clip map: brushes / injection), as Treyarch's.
            entry['BulletCollisionLOD'] = 'None'
        entry.update({LOD_KEYS[k]: f for k, f in enumerate(files) if k})
        if bo3 in lods:          # Cold War's per-model LOD scale as LODBiasPercent (module text: BO3's linker ignores *LodDist); early cuts flagged
            rec = lods[bo3]
            if rec is None:
                row['lod_check'] = lods_why.get(bo3, 'no Cold War LOD record')
            else:
                fields, flags = cut_check([(r['n'], r['faces']) for r in kept[:len(files)]], rec)
                row.update(fields, lod_source=rec.get('source'))
                row['flags'] += flags
                if fields.get('lod_bias'):
                    entry['LODBiasPercent'] = bias_text(fields['lod_bias'])
        body.append('\t"%s" ( "xmodel.gdf" )\n\t{\n%s\t}\n' % (bo3, ''.join(f'\t\t"{k}" "{v}"\n' for k, v in entry.items())))
        if missing:
            row['flags'].append('REVIEW: materials not in this GDT: ' + ', '.join(sorted(missing)))
        if fix:
            what = 'vertices name bones up to %d, the bone list has %d' % (max(r['top'] for r in kept), bones) if any(r['top'] >= max(r['bones'] or 1, 1) for r in kept if r['bones'] is not None) else '%d bones' % bones
            row['flags'].append(('written as a static prop with one bone (%s)' % what) if fixed else
                                ('REVIEW: needs one bone (%s) but a level has no XMODEL_EXPORT to rewrite: export XMODEL_EXPORT too' % what))
        if not_converted:
            row['flags'].append('%d levels were not converted by export2bin and stay as text' % not_converted)
        if renamed_in_bin:
            row['flags'].append('REVIEW: XMODEL_BIN refers to materials the GDT renamed (export XMODEL_EXPORT too): ' + ', '.join(sorted(renamed_in_bin)))
        if any(r['faces'] is None for r in kept):
            row['flags'].append('levels ordered by file size (no XMODEL_EXPORT to count faces)')
        row.update(status='written', faces=[r['faces'] for r in kept], files=files)
    shutil.rmtree(tmp, ignore_errors=True)
    return ''.join(body), report
