"""Cold War's per-element draw intensity (drawIntensityGraph) -> the Black Ops 3 element's colorGraph.

Cold War multiplies what each effect element draws by its draw intensity: a scale times a curve over the particle's life (two curves: the
random range). The decoder that writes the .efx files does not carry it, so every element whose intensity is not 1 drew at the wrong
brightness in BO3 (zm_gluboko 2026-11-28: the light-ray tail of the steam fx_1a11a64b4099acb0 has 0.162961 -> about 6x too bright; 79 parts of
22 effects on zm_gluboko, 203 parts of 44 effects on zm_game_show). Black Ops 3 has no such graph; its colorGraph is the element's colour over
life (scaled by the material's own brightness), so the intensity is folded into it: each colour curve is multiplied by the matching intensity
curve, sampled at the keys of both.

Elements are matched by the decoder's naming: <section>_<type>_<n>, n counting elements of that section and type in Cold War's order.
A colour above 1 cannot be written (BO3 clamps the colour graph): the colour is scaled to fit and the rest is said in the report (NOT carried).
Elements with no colour (distortion, runners, lights, sounds, decals) are left alone; a light's own intensity is its lightIntensityGraph and is
not touched here (said in the report)."""
import re

EL = re.compile(r'(?m)^element (\d+) \{\n(.*?)(?=^element \d+ \{|\Z)', re.S)
NO_COLOUR = {'runner', 'light', 'spotLight', 'sound', 'decal', 'omniLight'}
GRAPH = re.compile(r'(?m)^\tdrawIntensityGraph ([-\d.e]+)\n\t\{\n(.*?)\n\t\};', re.S)


def _curves(block, width):
    """'{ {t v...} {t v...} }' body -> [[(t, (v...)), ...], ...]"""
    out = []
    for c in re.findall(r'\t\t\{\n(.*?)\n\t\t\}', block, re.S):
        pts = []
        for line in c.splitlines():
            xs = line.split()
            if len(xs) == 1 + width:
                pts.append((float(xs[0]), tuple(float(x) for x in xs[1:])))
        if pts:
            out.append(pts)
    return out


def _at(pts, t):
    if t <= pts[0][0]:
        return pts[0][1]
    for (t0, v0), (t1, v1) in zip(pts, pts[1:]):
        if t <= t1:
            f = 0.0 if t1 <= t0 else (t - t0) / (t1 - t0)
            return tuple(a + (b - a) * f for a, b in zip(v0, v1))
    return pts[-1][1]


def intensities(bocwfx_text):
    """{decoder element name: (type, scale, [curve, curve])} of the elements whose draw intensity is not 1"""
    out, cnt = {}, {}
    for m in EL.finditer(bocwfx_text):
        body = m.group(2)
        sec = re.search(r'(?m)^\tsection (\w+);', body)
        typ = re.search(r'(?m)^\ttype (\w+);', body)
        if not (sec and typ):
            continue
        key = (sec.group(1), typ.group(1))
        name = '%s_%s_%d' % (key[0], key[1], cnt.get(key, 0))
        cnt[key] = cnt.get(key, 0) + 1
        g = GRAPH.search(body)
        if not g:
            continue
        scale = float(g.group(1))
        curves = [[(t, v[0]) for t, v in c] for c in _curves(g.group(2), 1)]
        if abs(scale - 1) < 1e-6 and all(abs(v - 1) < 1e-6 for c in curves for _, v in c):
            continue
        out[name] = (typ.group(1), scale, curves)
    return out


def apply(efx_text, bocwfx_text):
    """-> (new efx text, report {'changed': [...], 'clamped': [...], 'skipped': [...], 'unmatched': [...]})"""
    rep = dict(changed=[], clamped=[], skipped=[], unmatched=[])
    want = intensities(bocwfx_text)
    if not want:
        return efx_text, rep
    parts = efx_text.split('\n{\n')
    head, els = parts[0], parts[1:]
    names = {}
    for i, el in enumerate(els):
        n = re.search(r'(?m)^\tname "([^"]+)";', el)
        if n:
            names[n.group(1)] = i
    for name, (typ, scale, icurves) in want.items():
        if name not in names:
            rep['unmatched'].append(name)
            continue
        if typ in NO_COLOUR:
            rep['skipped'].append('%s (%s: no colour)' % (name, typ))
            continue
        el = els[names[name]]
        m = re.search(r'(?m)^(\tcolorGraph [-\d.e]+\n\t\{\n)(.*?)(\n\t\};)', el, re.S)
        if not m:
            rep['skipped'].append('%s (no colorGraph)' % name)
            continue
        ccurves = _curves(m.group(2), 3)          # BO3 colour keys: time r g b (alpha is its own graph)
        if not ccurves or not icurves:
            rep['skipped'].append('%s (empty graph)' % name)
            continue
        new, peak = [], 0.0
        for k, cc in enumerate(ccurves):
            ic = icurves[min(k, len(icurves) - 1)]
            ts = sorted({t for t, _ in cc} | {t for t, _ in ic})
            pts = []
            for t in ts:
                r, g, b = _at(cc, t)
                s = scale * _at([(x, (v,)) for x, v in ic], t)[0]
                pts.append((t, (r * s, g * s, b * s)))
                peak = max(peak, r * s, g * s, b * s)
            new.append(pts)
        fit = 1.0
        if peak > 1.0:          # BO3 clamps colours: keep the hue, say what is lost
            fit = 1.0 / peak
            rep['clamped'].append('%s (intensity %.3g: %.2fx of it NOT carried)' % (name, scale, peak))
        body = '\n'.join('\t\t{\n%s\n\t\t}' % '\n'.join('\t\t\t%s %s' % ('%g' % t, ' '.join('%.6g' % (x * fit) for x in v))
                                                           for t, v in c) for c in new)
        els[names[name]] = el[:m.start()] + m.group(1) + body + m.group(3) + el[m.end():]
        rep['changed'].append('%s x%.4g' % (name, scale))
    return head + ''.join('\n{\n' + e for e in els), rep
