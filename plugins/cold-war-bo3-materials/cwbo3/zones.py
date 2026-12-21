r"""Prepared Cold War zones, ON DEMAND (2026-12-08, the user: "that should be a standard for anything that requires a prepare etc").

Every step that reads a zone offline goes through here, so it works on a FRESH PC: the zone it needs is prepared through the offline
toolkit (export_map.py --prepare, once per PC) instead of the step stopping with "prepare it first"; what cannot be prepared is said, with
the reason, where the user looks. Rule (memory prepare-on-demand-standard): prepare what is needed (the map's zone, its shared zones, and
the zone a shipped index names for data the map borrows), read the game files first and the running game only after, be loud.

    map_zone(cache, say)              the map's zone name, prepared (None + why when that cannot be done)
    ensure_prepared(zones, what, say) prepares the zones that are not -> the ones still not prepared
    is_prepared(zone)                 the zone file and its walk are on this PC
"""
import json
import os
import subprocess
import sys
from pathlib import Path

MODES = ('mp', 'zm', 'wz', 'cp', 'core', 'frontend')


def _hash60(n):
    v = 0xcbf29ce484222325
    for c in n.lower().encode():
        v = ((v ^ c) * 0x100000001b3) & 0xffffffffffffffff
    return v & ((1 << 60) - 1)


def probe():
    from . import gamepictures
    return gamepictures.probe_folder()


def toolkit():
    from . import fill
    return fill.toolkit_folder()


def is_prepared(zone):
    """the toolkit's own test (tools/prepare.py ready): the patched zone and its walk files"""
    p = probe()
    if p is None or not zone:
        return False
    tsv = p / 'patched' / ('instances.tsv' if zone == 'zm_silver' else zone + '.tsv')
    zf = p / ('zone_%s.patched.zone' % zone)
    return zf.is_file() and zf.stat().st_size > 0 and Path(str(tsv) + '.list.bin').is_file() and Path(str(tsv) + '.refs.bin').is_file()


def known_zones():
    """the zone names the toolkit knows (its data/cw_zones.txt) and the ones prepared here"""
    names = []
    tk = toolkit()
    f = tk / 'data' / 'cw_zones.txt' if tk else None
    if f is not None and f.is_file():
        names = [ln.strip() for ln in f.read_text(encoding='utf8').splitlines() if ln.strip() and not ln.startswith('#')]
    p = probe()
    if p is not None:
        names += [z.name[len('zone_'):-len('.patched.zone')] for z in sorted(p.glob('zone_*.patched.zone'))]
    seen, out = set(), []
    for n in names:
        if n not in seen:
            seen.add(n)
            out.append(n)
    return out


def ensure_prepared(zones, what, say=print):
    """prepares the zones that are not yet (through the toolkit, once per PC) -> [zones still not prepared] (each said, with the reason)"""
    zones = [z for z in dict.fromkeys(zones) if z and not is_prepared(z)]
    if not zones:
        return []
    if os.environ.get('CWBO3_NO_PREPARE') == '1':
        say('!! %s: zone(s) %s are not prepared and preparing is switched off (CWBO3_NO_PREPARE=1): LEFT OUT' % (what, ', '.join(zones)))
        return zones
    tk = toolkit()
    if tk is None or probe() is None:
        say('!! %s: zone(s) %s are not prepared and the offline toolkit is not set up on this install: LEFT OUT '
            '(Map Kit: "Prepare Cold War maps for offline use" sets it up)' % (what, ', '.join(zones)))
        return zones
    say('%s: preparing %s from your Cold War install (once per PC; a few minutes and about 0.5 GB each) ...' % (what, ', '.join(zones)))
    r = subprocess.run([sys.executable, '-u', 'export_map.py', '--prepare'] + zones, cwd=str(tk), capture_output=True, text=True, errors='replace')
    still = [z for z in zones if not is_prepared(z)]
    if r.returncode or still:
        say('!! %s: preparing %s did not finish (exit %s: %s): LEFT OUT' % (
            what, ', '.join(still or zones), r.returncode, ' | '.join(((r.stdout or '') + (r.stderr or '')).strip().splitlines()[-2:])[:300]))
    else:
        say('%s: %s prepared' % (what, ', '.join(zones)))
    return still


def map_zone(cache, say=print, prepare=True):
    """the zone of the map: its id is the hash of maps/<mode>/<zone>.d3dbsp (checked on mp_nuketown6), matched against the zones the
    toolkit KNOWS (not only the prepared ones); prepared now when it is not -> (zone or None, why not)"""
    try:
        mid = json.loads((Path(cache) / 'manifest.json').read_text(encoding='utf8')).get('map_id') or Path(cache).name
    except (OSError, ValueError):
        mid = Path(cache).name
    try:
        want = int(str(mid).split('_')[-1], 16) & ((1 << 60) - 1)
    except ValueError:
        return None, 'the map id of the cache (%s) is not a hash' % mid
    if probe() is None:
        return None, 'the offline toolkit is not set up on this install (Map Kit: "Prepare Cold War maps for offline use" sets it up)'
    name = next((z for z in known_zones() if any(_hash60('maps/%s/%s.d3dbsp' % (m, z)) == want for m in MODES)), None)
    if name is None:
        return None, 'map %s is none of the %d zones the toolkit knows (data/cw_zones.txt): update the toolkit' % (mid, len(known_zones()))
    if is_prepared(name):
        return name, ''
    if not prepare:
        return None, 'the map\'s zone %s is not prepared on this PC' % name
    still = ensure_prepared([name], 'the map\'s zone', say)
    return (None, 'the map\'s zone %s could not be prepared' % name) if still else (name, '')


SHARED = {'mp': ['mp_common', 'core_common'], 'zm': ['zm_common', 'core_common'], 'cp': ['cp_common', 'core_common'], 'wz': ['wz_common', 'core_common']}
_SHARED_DONE = set()


def ensure_shared(zone, say=print):
    """the shared zones a map's assets also come from (mp_common + core_common for an mp_ map ...): prepared once per run when they are not
    (pictures, models, sounds and materials of a map are found in them too) -> [still not prepared]"""
    want = [z for z in SHARED.get((zone or '').split('_')[0], ['core_common']) if z != zone]
    key = tuple(want)
    if key in _SHARED_DONE:
        return []
    _SHARED_DONE.add(key)
    return ensure_prepared(want, 'the shared zones of %s' % zone, say)


_ASSET_ZONES = None
MAX_HOLDER_ZONES = int(os.environ.get('CWBO3_MAX_PREPARE', '6') or 6)          # one call never prepares more than this many zones (each ~0.5 GB)


def name_hash(name):
    """the 60-bit hash Cold War keeps an asset under: ximage_<hex> / xmodel_<hex> / xmaterial_<hex> are the hash, else FNV-1a 64 of the name"""
    import re
    m = re.fullmatch(r'(?:x[a-z]+_|#)([0-9a-fA-F]+)', str(name))
    return int(m.group(1), 16) & ((1 << 60) - 1) if m else _hash60(name)


def asset_zones():
    """{kind: {hash (15 hex): [map zones holding it]}} from rules/cw_asset_zones.json.xz (tools/build_asset_zone_index.py)"""
    global _ASSET_ZONES
    if _ASSET_ZONES is None:
        import lzma
        f = Path(__file__).resolve().parents[1] / 'rules' / 'cw_asset_zones.json.xz'
        try:
            doc = json.load(lzma.open(f, 'rt', encoding='utf8'))
            zs = doc['zones']
            _ASSET_ZONES = {k: {h: [zs[i] for i in ix] for h, ix in v.items()} for k, v in doc['kinds'].items()}
        except (OSError, ValueError, KeyError):
            _ASSET_ZONES = {}
    return _ASSET_ZONES


def prepare_holders(kind, names, what, say=print):
    """(the standard: data a map borrows from another zone) for assets of one kind ('image', 'xmodel', 'material', 'sound_asset') given by
    name or hash: the shipped index names the zones that hold each; when none of a name's zones is prepared, the fewest zones that hold
    them all are prepared (at most MAX_HOLDER_ZONES per call, said) -> {name: why it still cannot be found} for the ones left"""
    idx = asset_zones().get(kind) or {}
    holders, left = {}, {}
    for n in names:
        zs = idx.get('%015x' % name_hash(n)) or []
        if not zs:
            left[n] = 'in no map zone of the shipped index (rules/cw_asset_zones.json.xz): the shared zones, or not in the game'
        elif not any(is_prepared(z) for z in zs):
            holders[n] = zs
    if not holders:
        return left
    todo, pick = dict(holders), []
    while todo and len(pick) < MAX_HOLDER_ZONES:          # greedy: the zone that holds the most of what is still missing
        count = {}
        for zs in todo.values():
            for z in zs:
                count[z] = count.get(z, 0) + 1
        best = max(sorted(count), key=lambda z: count[z])
        pick.append(best)
        todo = {n: zs for n, zs in todo.items() if best not in zs}
    if todo:
        say('!! %s: %d more %s(s) need zones beyond the %d prepared in one go (CWBO3_MAX_PREPARE): %s' % (
            what, len(todo), kind, MAX_HOLDER_ZONES, ', '.join(list(todo)[:6])))
        for n in todo:
            left[n] = 'its zones (%s) were not prepared: more than %d zones in one go' % (', '.join(holders[n][:3]), MAX_HOLDER_ZONES)
    still = set(ensure_prepared(pick, '%s (%d %s(s) the map borrows from other zones)' % (what, len(holders) - len(todo), kind), say))
    # (2026-12-10, a user's PC: the rope material's zone cp_nam_prisoner "invalid media file length" - the Cold War install has no campaign;
    # the same material is in mp_apocalypse too) a zone that could not be prepared: the OTHER zones that hold the same asset are tried, once
    tried = set(pick)
    for _round in range(2):
        again = {}
        for n, zs in holders.items():
            if any(is_prepared(z) for z in zs):
                continue
            nxt = next((z for z in zs if z not in tried), None)
            if nxt:
                again.setdefault(nxt, []).append(n)
        if not again:
            break
        more = sorted(again, key=lambda z: -len(again[z]))[:MAX_HOLDER_ZONES]
        tried.update(more)
        say('%s: %d asset(s) whose zone could not be prepared are also in %s: trying %s' % (what, sum(len(again[z]) for z in more), ', '.join(more), 'it' if len(more) == 1 else 'them'))
        still |= set(ensure_prepared(more, '%s (other zones that hold the same %s)' % (what, kind), say))
    for n, zs in holders.items():
        if n not in left and not any(is_prepared(z) for z in zs):
            left[n] = 'its zone(s) %s could not be prepared' % ', '.join(z for z in zs if z in still)
    return left
