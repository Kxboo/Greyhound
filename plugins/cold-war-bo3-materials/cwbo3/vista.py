"""Picture-only "vista cards" -> the real building they are a picture of, placed where the card stands. For every map.

Cold War draws far-away buildings as cards: a model whose only level has no triangles and an impostor material (`..._proxy_simple` /
`..._proxy_fancy`), drawn by a shader Black Ops 3 does not have. Such a model exports as nothing ("no usable level"). The card is named after
the building it shows: <building>_vista_card (also <building>_card, <building>_vista). The real building is in the game files, often in
another map's zone (mp_sm_amsterdam 2026-11-27: p9_rus_vista_bldg_04_vista_card -> p9_rus_vista_bldg_04 from mp_express_rm / mp_zoo_rm).

The real building is put at the card's own position, rotation and scale, but only where it fits the space the game gives the card: the card's
stored world box and the building's box at that placement must share their centre (within a quarter of the building's size) and their height
(0.8 - 1.25). A card is flat, so its box is thin in one direction; the width is not compared. Measured on mp_sm_amsterdam: centres 0 - 2 units
apart (158 on a 2,000 unit church), heights 0.98. A card whose building does not exist or does not fit is reported and left out, never guessed.
"""
import json
from pathlib import Path

import numpy as np

SUFFIXES = ('_vista_card', '_card', '_vista')


def candidates(name):
    """the names of the building a card can be a picture of, most likely first"""
    out = []
    for s in SUFFIXES:
        if name.endswith(s) and len(name) > len(s):
            out.append(name[:-len(s)])
    return out


def _rot(q):
    x, y, z, w = q
    return np.array([[1 - 2 * (y * y + z * z), 2 * (x * y - z * w), 2 * (x * z + y * w)],
                     [2 * (x * y + z * w), 1 - 2 * (x * x + z * z), 2 * (y * z - x * w)],
                     [2 * (x * z - y * w), 2 * (y * z + x * w), 1 - 2 * (x * x + y * y)]])


def fits(cache, card, mins, maxs):
    """does the building (local box mins / maxs) fill the card's space at every placement of the card?
    -> (placements that fit, placements checked, worst reason or '')"""
    src = Path(cache) / 'source'
    try:
        inst = json.loads((src / 'instances.json').read_text(encoding='utf8'))
        bounds = json.loads((src / 'placement_bounds.json').read_text(encoding='utf8'))
    except (OSError, ValueError):
        return 0, 0, 'the placements\' boxes are not known (an older read of the map): the fit cannot be checked'
    lo, hi = np.array(mins, float), np.array(maxs, float)
    corners = np.array([[a, b, c] for a in (lo[0], hi[0]) for b in (lo[1], hi[1]) for c in (lo[2], hi[2])])
    size = float((hi - lo).max()) or 1.0
    ok = n = 0
    worst = ''
    for kind in ('static', 'entity', 'dynamic'):
        for r, bb in zip(inst['rows'].get(kind) or [], bounds.get(kind) or []):
            if inst['names'][int(r[0])] != card or bb is None:
                continue
            n += 1
            w = (corners * r[8]) @ _rot(r[4:8]).T + np.array(r[1:4])
            wl, wh = w.min(0), w.max(0)
            cl, ch = np.array(bb[:3]), np.array(bb[3:])
            centre = float(np.abs((wl + wh) / 2 - (cl + ch) / 2).max())
            height = float((wh[2] - wl[2]) / max(ch[2] - cl[2], 1e-6))
            if centre <= 0.25 * size * r[8] and 0.8 <= height <= 1.25:
                ok += 1
            else:
                worst = 'centre %.0f units from the card\'s, height %.2f of the card\'s' % (centre, height)
    return ok, n, worst


def real_buildings(cards, say=print):
    """{card: building name} for the cards whose building is in the game files (Map Kit's gamefiles.check, by hash, any zone)"""
    from . import world
    try:
        world._mapkit()
        from mapkit_core import gamefiles
    except Exception as e:          # noqa: BLE001
        say('!! the real buildings of %d vista cards could not be looked up (%s)' % (len(cards), e))
        return {}
    ask = sorted({c for card in cards for c in candidates(card)})
    if not ask:
        return {}
    g = gamefiles.check(ask)
    if not g.get('checked'):
        say('!! the real buildings of the vista cards were not looked up in the game files: %s' % g.get('why'))
        return {}
    have = set(g.get('in_zones') or {})
    out = {}
    for card in cards:
        real = next((c for c in candidates(card) if c in have), None)
        if real:
            out[card] = real
    return out
