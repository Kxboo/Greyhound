r"""Vehicles of a Cold War map (2026-11-30): every vehicleassembly entity built into the models it is made of, placed like any other model.

The game builds a vehicle when the map loads (an assembly asset + a preset: colour, decals), so a vehicle is no placed model of its own and
the map export used to leave every one out (Nuketown: 6 sedans, the semi, the bus, the M151). The offline toolkit reads how the game builds
them from the map's zone (cw_offline_probe/cw_vehicles.py: the preset's body, its wheels, seats, interior and decals at the bones they hang on)
and this step turns that into placement rows of the Map Kit's own form, kept in the map's cache (source/vehicle_placements.json). The export
then places them as a fourth kind ('vehicle'), and a model the running game did not give is fetched from the game files like any other.
Every vehicle that cannot be built is said, with why.
"""
import json
import os
import subprocess
import sys
from pathlib import Path

from . import gamepictures

FILE = 'vehicle_placements.json'


MODES = ('mp', 'zm', 'wz', 'cp', 'core', 'frontend')


def _hash(n):
    v = 0xcbf29ce484222325
    for c in n.lower().encode():
        v = ((v ^ c) * 0x100000001b3) & 0xffffffffffffffff
    return v & ((1 << 60) - 1)


def zone_for(cache, say=print):
    """the zone of the map: a map id is the hash of maps/<mode>/<zone>.d3dbsp (checked on mp_nuketown6), matched against the zones the
    offline toolkit has prepared -> (zone or None, why not)"""
    try:
        mid = json.loads((Path(cache) / 'manifest.json').read_text(encoding='utf8')).get('map_id') or Path(cache).name
    except (OSError, ValueError):
        mid = Path(cache).name
    try:
        want = int(str(mid).split('_')[-1], 16) & ((1 << 60) - 1)
    except ValueError:
        return None, 'the map id of the cache (%s) is not a hash' % mid
    probe = gamepictures.probe_folder()
    if probe is None:
        return None, 'the offline toolkit is not set up on this install'
    from . import zones
    for z in sorted(probe.glob('zone_*.patched.zone')):
        name = z.name[len('zone_'):-len('.patched.zone')]
        if any(_hash('maps/%s/%s.d3dbsp' % (m, name)) == want for m in MODES) and zones.is_prepared(name):          # the walk too, not only the file
            zones.ensure_shared(name, say)
            return name, ''
    # (2026-12-08, the standard: "anything that requires a prepare") not prepared here yet: found among the zones the toolkit knows and
    # prepared now (zones.map_zone), instead of every offline step stopping with "prepare it first"
    z, why = zones.map_zone(cache, say)
    if z:
        zones.ensure_shared(z, say)
    return z, why


def entities_file(cache):
    f = Path(cache) / 'source' / 'entities' / 'entitylist' / 'class_vehicleassembly.json'
    return f if f.is_file() else None


def build(cache, zone, say=print):
    """-> (placements dict or None, one line to say). Reads the zone offline; the game is not needed."""
    out = Path(cache) / 'source' / FILE
    if out.is_file():
        out.unlink()          # built in THIS run or not at all: nothing from an earlier export is ever used (a new user has none)
    listed = Path(cache) / 'source' / 'entities' / 'entitylist'
    if not listed.is_dir():
        return None, '!! VEHICLES NOT KNOWN: the map\'s entities were not captured (no entity list in the cache), so whether it has vehicles cannot be told'
    ents = entities_file(cache)
    if ents is None:
        return None, 'vehicles: none (the map\'s entity list has no vehicleassembly)'
    n = sum(1 for e in json.loads(ents.read_text(encoding='utf8')) if ((e.get('Properties') or e).get('classname') == 'vehicleassembly'))
    if not n:
        return None, 'vehicles: none (the map\'s entity list has no vehicleassembly)'
    probe = gamepictures.probe_folder()
    zwhy = ''
    if not zone:
        zone, zwhy = zone_for(cache)
    why = ('the offline toolkit (with cw_vehicles.py) is not set up on this install, and a vehicle is built from the map\'s zone'
           if probe is None or not (probe / 'cw_vehicles.py').is_file() else
           'the map\'s zone was not found: ' + zwhy if not zone else None)
    if why:
        return None, '!! %d VEHICLES ARE LEFT OUT: %s' % (n, why)
    tmp = out.with_suffix('.tmp.json')
    r = subprocess.run([sys.executable, '-I', str(probe / 'cw_vehicles.py'), zone, str(ents), str(tmp)], cwd=str(probe), capture_output=True, text=True, errors='replace')
    if r.returncode or not tmp.is_file():
        last = ' | '.join(((r.stdout or '') + (r.stderr or '')).strip().splitlines()[-2:])[:300]
        return None, '!! %d VEHICLES ARE LEFT OUT: the toolkit could not build them from zone %s (%s)' % (n, zone, last)
    d = json.loads(tmp.read_text(encoding='utf8'))
    os.replace(tmp, out)
    spots = static_spots(cache)
    already = [v for v in d['vehicles'] if already_static(v, spots)]
    own = [v for v in d['vehicles'] if not already_static(v, spots)]
    built = [v for v in own if v['parts']]
    for v in own:
        for why in v['left_out']:
            say('   !! vehicle %s (%s) at %s: %s' % (v['assembly'], v['preset'] or 'no preset', v['origin'], why))
    parts = sum(len(v['parts']) for v in built)
    line = ('vehicles: %d of %d are ordinary static models in the game\'s own list (role static / vista: placed with the other models); '
            '%d of the %d the game spawns built from its assemblies (%d models: bodies in their preset colours, wheels, seats, interiors, decals)'
            % (len(already), n, len(built), len(own), parts))
    if len(built) < len(own):
        line = '!! ' + line + ' - the others are LEFT OUT, said above'
    return d, line


def static_spots(cache):
    """(2026-12-06) where the game's own static list places models: a 'static' / 'vista' vehicle is one of them already"""
    try:
        d = json.loads((Path(cache) / 'source' / 'instances.json').read_text(encoding='utf8'))
        import numpy as np
        return np.array([r[1:4] for r in (d.get('rows') or {}).get('static', [])], float).reshape(-1, 3)
    except Exception:          # noqa: BLE001 - no list: nothing counts as already placed
        return None


def already_static(v, spots):
    """a vehicle whose role is static / vista and whose spot the static list already fills (Nuketown: 4 sedans + the semi trailer; Express:
    all 65). Placing its assembly too put two identical meshes in one place (z-fighting)."""
    if (v.get('role') or '') not in ('static', 'vista') or spots is None or not len(spots):
        return False
    import numpy as np
    return bool((np.abs(spots - np.array(v['origin'], float)).max(1) < 2.0).any())


def rows(cache, names):
    """the vehicle parts as placement rows [name index, x, y, z, qx, qy, qz, qw, scale]; new model names are added to names"""
    f = Path(cache) / 'source' / FILE
    if not f.is_file():
        return []
    d = json.loads(f.read_text(encoding='utf8'))
    index = {n: i for i, n in enumerate(names)}
    out = []
    spots = static_spots(cache)
    for v in d.get('vehicles') or []:
        if already_static(v, spots):          # (2026-12-06) placed by the static list already: never twice
            continue
        for p in v.get('parts') or []:
            if p['model'] not in index:
                index[p['model']] = len(names)
                names.append(p['model'])
            out.append([index[p['model']]] + list(p['origin']) + list(p['quat']) + [1.0])
    return out
