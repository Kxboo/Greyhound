"""Placed models that are baked prefabs: the short name a placement has -> the model the game really holds.

cod2map bakes every Radiant prefab into ONE model named  *<prefab name>.map_<id>_16  (id: 26 base32 characters, not derivable from the
name). A map's placements give only the prefab name (tkd_canalhouse_commercial_03_vista), which is no asset of the game: asked for by that
name, Greyhound finds nothing and the model looked "not loaded" / "in no zone" (map 18a56b21 = mp_sm_amsterdam, 2026-11-27: four canal
houses and rooftop_wires, 21 placements; Greyhound's own gallery showed them as *tkd_canalhouse_..._vista.map_zulxy..._16). Every map
with prefabs has such placements, so every export resolves them here, the same way each time:

    1. the names of the models the running game lists (Greyhound `assets list --type model`), when the game runs
    2. the names database of the offline toolkit (names_all.json: every model name of the game by hash), with or without the game

A short name with no baked model in either stays as it is (and is reported as missing by the caller).
"""
import json
import re
from pathlib import Path

BAKED = re.compile(r'^\*(.+?)\.map_[a-z0-9]+_\d+$', re.I)
_DB = {}


def short_of(name):
    """*x.map_<id>_16 -> x ; anything else -> None"""
    m = BAKED.match(name or '')
    return m.group(1) if m else None


def _names_db():
    """{short: [baked names]} from the offline toolkit's names database (read once; {} when the toolkit is not set up)"""
    if 'db' in _DB:
        return _DB['db']
    out = {}
    try:
        from . import offline
        _, lp = offline.local_paths()
        tk = lp.get('cw_toolkit')
        probe = offline.where_probe(tk) if tk and offline.is_toolkit(tk) else None
        f = Path(probe) / 'names_all.json' if probe else None
        if f is not None and f.is_file():
            for n in (json.loads(f.read_text(encoding='utf8')).get('xmodels') or {}).values():
                s = short_of(n)
                if s:
                    out.setdefault(s.lower(), []).append(n)
    except Exception:          # noqa: BLE001 - without the database only the running game's list is used
        out = {}
    _DB['db'] = out
    return out


def resolve(names, listed=()):
    """names a map places -> {short name: [baked model names]} for the ones that are baked prefabs (not themselves a listed model).
    listed: the model names the running game has (Greyhound's list); the names database is used for the rest."""
    listed = list(listed or ())
    have = {n.lower() for n in listed}
    live = {}
    for n in listed:
        s = short_of(n)
        if s:
            live.setdefault(s.lower(), []).append(n)
    out, db = {}, None
    for n in names:
        if not n or n.startswith('*') or n.lower() in have:
            continue
        got = live.get(n.lower())
        if not got:
            db = _names_db() if db is None else db
            got = db.get(n.lower())
        if got:
            out[n] = sorted(set(got))
    return out
