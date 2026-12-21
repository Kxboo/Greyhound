"""Decal shapes for Black Ops 3's reveal decals (2026-12-01, Nuketown bus / trailer graffiti drawn as whole rectangles).

Cold War cuts a decal with its colour picture's alpha AND a reveal picture (often a small tiling noise such as i_t9_micro_noise_rough_01_r, repeated
revealScale times). Black Ops 3's reveal decal types (lit_decal_reveal, lit_decal_diffuse_reveal ...) take the cut-out from alphaRevealMap ONLY: every one
of Treyarch's 65 lit_decal_diffuse_reveal materials puts the decal's own shape there at scale 1. So the shape (colour alpha) was ignored and each decal
covered its whole card. Here, per decal whose colour picture carries a shape in its alpha and whose reveal is shared or tiled, one reveal picture is
baked: the reveal tiled as Cold War tiles it x the colour alpha, at scale 1 (i_cwrv_<material>). Decals whose colour has no alpha, a fully opaque alpha,
or a built-in colour keep their reveal (their shape IS the reveal). Everything left out is counted and said.

    revealbake.run(package_folder, map_name, say)       on a finished package (bo3/source_data/cold_war/<map>/*.gdt + its texture_assets)
"""
import collections
import re
from pathlib import Path

import numpy as np
from PIL import Image
from . import trace as _trace

_BLOCK = r'\t"([^"]+)" \( "%s\.gdf" \)\r?\n\t\{(.*?)\n\t\}'


def _blocks(text, gdf):
    for m in re.finditer(_BLOCK % gdf, text, re.S):
        yield m.group(1), dict(re.findall(r'"([^"]+)" "([^"]*)"', m.group(2)))


def _path(bo3, base):
    return Path(bo3) / base.replace('\\\\', '/').replace('\\', '/')


# (2026-12-01, Nuketown p9_nt6_wood_debris_03 burn, street pole dirt: hard-edged) a reveal decal whose reveal is the built-in all-white picture has
# no shape there: its coverage is vertex alpha only, which Cold War fades smoothly. BO3's reveal types run vertex alpha through the reveal threshold
# (soft edge 0.01: a hard line); its plain decal types multiply by it. Such a material is written as the plain twin of its type.
PLAIN_TWIN = {'lit_decal_reveal': 'lit_decal', 'lit_decal_reveal_plus': 'lit_decal_plus', 'lit_decal_diffuse_reveal': 'lit_decal_diffuse',
              'lit_decal_diffuse_spec_gloss_reveal': 'lit_decal_diffuse_spec_gloss', 'lit_detail_decal_reveal': 'lit_detail_decal'}
WHITE_REVEALS = ('$white_reveal',)
REVEAL_FIELDS = ('alphaRevealMap', 'alphaRevealSoftEdge', 'alphaRevealRamp', 'revealScaleX', 'revealScaleY')


def white_reveal_to_plain(gdir, say=print):
    """every GDT in gdir: reveal decals with an all-white reveal -> their plain twin (reveal fields dropped). -> [(gdt, material, from, to)]"""
    done, black = [], []
    for g in sorted(Path(gdir).glob('*.gdt')):
        t = g.read_text(encoding='utf8'); t0 = t
        for m in list(re.finditer(_BLOCK % 'material', t, re.S))[::-1]:
            kv = dict(re.findall(r'"([^"]+)" "([^"]*)"', m.group(2)))
            mt, rv = kv.get('materialType', ''), kv.get('alphaRevealMap', '')
            if rv == '$black_reveal' and 'reveal' in mt:
                black.append(m.group(1))
            if rv not in WHITE_REVEALS or mt not in PLAIN_TWIN:
                continue
            body = m.group(2).replace('"materialType" "%s"' % mt, '"materialType" "%s"' % PLAIN_TWIN[mt])
            body = ''.join(ln for ln in body.splitlines(True) if not any(ln.strip().startswith('"%s"' % f) for f in REVEAL_FIELDS))
            t = t[:m.start(2)] + body + t[m.end(2):]
            done.append((g.name, m.group(1), mt, PLAIN_TWIN[mt]))
        if t != t0:
            g.write_text(t, encoding='utf8', newline='')
    say('decals with an all-white reveal written as their plain type (coverage = vertex alpha, as Cold War fades them): %d%s' % (
        len(done), (' (%s)' % ', '.join(d[1] for d in done[:6])) if done else ''))
    if black:
        say('!! %d reveal decals use the built-in all-BLACK reveal: Black Ops 3 never shows them; left as they are (%s)' % (len(black), ', '.join(black[:6])))
    return done


# (2026-12-09, the user on Gas Station, the same spot in both games: Cold War's tan dirt layer on the lot fades softly into the gravel, BO3 cuts
# it in a hard rocky line) BO3's stock reveal decals threshold the reveal far harder than Cold War with the same soft edge / ramp. These types
# run Cold War's own threshold (bo3_techsets\shaders_stable\cw_decal_reveal_shared.hlsl, taken over from the zm_silver prototype, measured
# from Cold War's DXIL); same fields, plus cg00 / cg01 from the Cold War material (roughness range, reveal offset, rotation, invert).
CW_REVEAL_TYPES = {'lit_decal_reveal': 'cw_decal_reveal', 'lit_decal_reveal_plus': 'cw_decal_reveal_plus',
                   'lit_detail_decal_reveal': 'cw_decal_reveal_detail', 'lit_detail_decal_reveal_plus': 'cw_decal_reveal_detail_plus'}


def _cw_names(package):
    """BO3 material name (lower) -> Cold War material name, from the package's material reports"""
    import json
    out = {}
    for f in (Path(package) / 'report').rglob('material_report.json'):
        try:
            rows = json.loads(f.read_text(encoding='utf8')).get('report') or []
        except (OSError, ValueError):
            continue
        for r in rows:
            if r.get('bo3') and r.get('name'):
                out.setdefault(r['bo3'].lower(), r['name'])
    return out


def cw_reveal_types(gdir, package, say=print):
    """every GDT in gdir: BO3 stock reveal decals (a real reveal picture) -> the cw_decal_reveal type of the same kind. -> {from type: count}"""
    import os
    if os.environ.get('CWBO3_CW_REVEAL_DECALS', 'on').lower() in ('off', '0', 'no'):
        say('reveal decals: Cold War\'s soft reveal NOT used (CWBO3_CW_REVEAL_DECALS=off): BO3\'s stock reveal decals cut harder')
        return {}
    from . import convert
    names = _cw_names(package)
    fmt = lambda v: ('%.6f' % float(v)).rstrip('0').rstrip('.') or '0'          # noqa: E731
    done, no_cw = collections.Counter(), []
    for g in sorted(Path(gdir).glob('*.gdt')):
        t = g.read_bytes().decode('utf8'); t0 = t          # bytes: the file's own line endings are kept
        for m in list(re.finditer(_BLOCK % 'material', t, re.S))[::-1]:
            kv = dict(re.findall(r'"([^"]+)" "([^"]*)"', m.group(2)))
            mt, rv = kv.get('materialType', ''), kv.get('alphaRevealMap', '')
            if mt not in CW_REVEAL_TYPES or not rv or rv.startswith('$'):
                continue
            low = m.group(1).lower()
            bare = low[:-len(Path(gdir).name) - 1] if low.endswith('_' + Path(gdir).name.lower()) else low          # a map-only copy: <name>_<map>
            row = None
            for cand in (names.get(low), names.get(bare), bare, 'mc/' + bare, 'wc/' + bare, 'vd/' + bare):
                row, _ = convert.db_row(cand or '')
                if row:
                    break
            c = row[2] if row else {}
            if not row:
                no_cw.append(m.group(1))
            rr = c.get('perceptualRoughnessRange') or [0.6, 0.9]
            off = c.get('revealOffset') or [0.0, 0.0]
            add = {'cg00_x': fmt(rr[0]), 'cg00_y': fmt(rr[1] if len(rr) > 1 else rr[0]), 'cg00_z': fmt(off[0]), 'cg00_w': fmt(off[1] if len(off) > 1 else 0),
                   # (2026-12-09, the user on Gas Station: "Road sign words not showing AGAIN", xmodel_d1b5579324734ea) cg01_y (cwInvertReveal)
                   # stays 0: the package's reveal picture is ALREADY inverted where Cold War's invertRevealMap is set (planner.plan_material
                   # gives the reveal slot params invert=True, images.py reveal_r writes 255 - r). Inverting again in the shader made the
                   # sign's whole panel cream and its letters the holes (and turned every inverted reveal decal inside out).
                   'cg01_x': fmt((c.get('revealRotation') or [0.0])[0]), 'cg01_y': '0'}
            nl = '\r\n' if '\r\n' in m.group(2) else '\n'
            body = m.group(2).replace('"materialType" "%s"' % mt, '"materialType" "%s"' % CW_REVEAL_TYPES[mt])
            body = ''.join(ln for ln in body.splitlines(True) if not any(ln.strip().startswith('"%s"' % k) for k in add))
            body = body.rstrip('\r\n') + nl + nl.join('\t\t"%s" "%s"' % kv2 for kv2 in add.items()) + ('\r' if nl == '\r\n' else '')          # the block's "\n\t}" follows
            t = t[:m.start(2)] + body + t[m.end(2):]
            done[mt] += 1
        if t != t0:
            g.write_bytes(t.encode('utf8'))
    say('reveal decals with Cold War\'s soft reveal (cw_decal_reveal types): %d%s' % (
        sum(done.values()), (' (%s)' % ', '.join('%d %s' % (v, k) for k, v in done.most_common())) if done else ''))
    if no_cw:
        say('   !! %d of them have no Cold War material record: typical roughness 0.6 .. 0.9 used (%s)' % (len(no_cw), ', '.join(no_cw[:6])))
    return dict(done)


@_trace.step('baking decal shapes into reveal pictures')          # (2026-12-10) timed in the log: a user's step 16 took 4 min with no part timed
def run(package, name, say=print):
    bo3 = Path(package) / 'bo3'
    gdir = bo3 / 'source_data' / 'cold_war' / name
    if gdir.is_dir():
        white_reveal_to_plain(gdir, say)
    if not gdir.is_dir():
        say('!! decal reveal shapes NOT baked: %s has no GDT folder' % gdir)
        return None
    imgs, mats = {}, []
    texts = {g: g.read_text(encoding='utf8') for g in sorted(gdir.glob('*.gdt'))}
    for g, t in texts.items():
        imgs.update(dict(_blocks(t, 'image')))
        mats += [(g, n, kv) for n, kv in _blocks(t, 'material') if 'decal' in kv.get('materialType', '') and 'reveal' in kv.get('materialType', '')]
    use = collections.Counter(kv.get('alphaRevealMap') for _, _, kv in mats)
    why = collections.Counter()
    per_gdt = collections.defaultdict(list)
    for g, n, kv in mats:
        r, c = kv.get('alphaRevealMap', ''), kv.get('colorMap', '')
        sx, sy = kv.get('revealScaleX') or '1', kv.get('revealScaleY') or '1'
        if not r or r.startswith('$') or (use[r] < 2 and sx == '1' and sy == '1'):
            why['own reveal picture at scale 1 (already a shape)'] += 1
            continue
        if not c or c.startswith('$'):
            why['built-in colour: the reveal is the shape'] += 1
            continue
        ci, ri = imgs.get(c, {}).get('baseImage'), imgs.get(r, {}).get('baseImage')
        cp, rp = (_path(bo3, ci) if ci else None), (_path(bo3, ri) if ri else None)
        if not cp or not rp or not cp.is_file() or not rp.is_file():
            why['picture not in the package'] += 1
            continue
        im = Image.open(cp)
        if im.mode != 'RGBA':
            why['colour has no alpha: the reveal is the shape'] += 1
            continue
        a = np.asarray(im)[..., 3].astype(np.float32) / 255
        if a.min() > 0.99:
            why['colour alpha fully opaque: the reveal is the shape'] += 1
            continue
        rv = np.asarray(Image.open(rp).convert('L')).astype(np.float32) / 255
        h, w = a.shape
        ys = ((np.arange(h) + 0.5) / h * float(sy) * rv.shape[0]).astype(int) % rv.shape[0]
        xs = ((np.arange(w) + 0.5) / w * float(sx) * rv.shape[1]).astype(int) % rv.shape[1]
        new = 'i_cwrv_' + n[:60]
        rel = str(Path(ri.replace('\\\\', '/').replace('\\', '/')).parent.as_posix()) + '/' + new + '.png'
        Image.fromarray((rv[ys][:, xs] * a * 255 + 0.5).clip(0, 255).astype(np.uint8), 'L').save(bo3 / rel)
        per_gdt[g].append((n, new, rel, dict(imgs[r])))
    done = 0
    for g, rows in per_gdt.items():
        t = texts[g]
        for n, new, rel, ikv in rows:
            m = re.search(r'(\t"%s" \( "material\.gdf" \)\r?\n\t\{)(.*?)(\n\t\})' % re.escape(n), t, re.S)
            if not m or '"%s" ( "image.gdf" )' % new in t:
                continue
            body = re.sub(r'("alphaRevealMap" )"[^"]*"', r'\1"%s"' % new, m.group(2))
            for k in ('revealScaleX', 'revealScaleY'):
                body = re.sub(r'("%s" )"[^"]*"' % k, r'\1"1"', body)
            t = t[:m.start(2)] + body + t[m.end(2):]
            ikv['baseImage'] = rel
            t = t.rstrip()
            t = t[:-1].rstrip('\r\n') + '\n\t"%s" ( "image.gdf" )\n\t{\n%s\t}\n}\n' % (new, ''.join('\t\t"%s" "%s"\n' % kv for kv in ikv.items()))
            done += 1
        g.write_text(t, encoding='utf8', newline='')
    say('decal shapes: %d reveal decals baked as shape x reveal (Black Ops 3 cuts reveal decals by alphaRevealMap only); left as they are: %s' % (
        done, ', '.join('%d %s' % (v, k) for k, v in why.most_common()) or 'none'))
    if why.get('picture not in the package'):
        say('!! %d reveal decals could not be baked: a picture is not in the package (they may still draw their whole card)' % why['picture not in the package'])
    soft = cw_reveal_types(gdir, package, say)
    return dict(baked=done, left=dict(why), cw_reveal=soft)
