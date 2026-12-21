"""Is a model in the game's files at all? Asked for the models a map places that the running game did not have loaded.

The offline map toolkit keeps, for every zone it prepared on this PC, an index of the models each zone holds (by 60-bit name hash,
patched\\<zone>.tsv.index.npz). A model that is in none of them is not shipped with the game installed here: Cold War itself draws nothing
where the map places it (map 18a56b21 / mp_sm_amsterdam, 2026-11-27: four distant "_vista" canal houses and rooftop_wires, 21 placements;
even their non-vista names are in no zone). Such a model is not "missing" and no retry, live or offline, can bring it; it is said so plainly.
A model that IS in a zone but was not loaded can be read from the files (the export's offline route) or by going near it in the game.

The answer is reproducible: the same game files give the same answer on every run, with or without the game running.
"""
import json
import subprocess
import sys
from pathlib import Path

from . import offline

M60 = 0x0FFFFFFFFFFFFFFF

_CHECK = r'''
import json, os, sys
probe = sys.argv[1]
sys.path.insert(0, probe)
os.chdir(probe)
import numpy as np
import cw_pzones
want = json.loads(sys.stdin.read())
zones = cw_pzones.all_zones()
where = {h: [] for h in want}
for n, z, t in zones:
    m = cw_pzones.zone_index(n, z, t)['models']
    for h in want:
        i = int(np.searchsorted(m, np.uint64(int(h))))
        if i < len(m) and int(m[i]) == int(h):
            where[h].append(n)
print(json.dumps(dict(zones=[z[0] for z in zones], where=where)))
'''


def fnv60(name):
    h = 0xcbf29ce484222325
    for c in name.encode('utf8'):
        h = ((h ^ c) * 0x100000001b3) & 0xFFFFFFFFFFFFFFFF
    return h & M60


def _hash_of(name):
    """the 60-bit hash of a model name, or of an xmodel_<hex> name as it stands"""
    if name.lower().startswith('xmodel_'):
        try:
            return int(name[7:], 16) & M60
        except ValueError:
            pass
    return fnv60(name.lower())


def check(names, timeout=900):
    """-> dict(checked=bool, zones=N, not_in_game=[names], in_zones={name: [zones]}, why=str when not checked)"""
    names = sorted(set(names))
    if not names:
        return dict(checked=True, zones=0, not_in_game=[], in_zones={})
    _, lp = offline.local_paths()
    tk = lp.get('cw_toolkit')
    if not tk or not offline.is_toolkit(tk):
        return dict(checked=False, why='the offline map toolkit is not set up on this install (mapkit.py offline sets it up), so the game files were not looked at')
    probe = offline.where_probe(tk)
    if not probe or not Path(probe).is_dir():
        return dict(checked=False, why='the offline toolkit did not say where its prepared zones are')
    # a placed name that is a baked prefab is in the zones under the hash of its full name *x.map_<id>_16 (prefabnames.py): both are looked for
    # (2026-11-27: the short names alone made four Amsterdam buildings look "not in the game"; they are)
    from . import prefabnames
    baked = prefabnames.resolve(names)
    want = {}
    for n in names:
        for cand in [n] + baked.get(n, []):
            want[str(_hash_of(cand))] = n
    try:
        r = subprocess.run([sys.executable, '-c', _CHECK, probe], input=json.dumps(list(want)), capture_output=True, text=True, errors='replace', timeout=timeout)
        d = json.loads((r.stdout or '').strip().splitlines()[-1])
    except (OSError, ValueError, IndexError, subprocess.TimeoutExpired) as e:
        tail = ' | '.join(((locals().get('r') and (r.stderr or '')) or str(e)).strip().splitlines()[-2:])
        return dict(checked=False, why='the look in the game files failed: %s' % tail[:300])
    if not d.get('zones'):
        return dict(checked=False, why='no zone is prepared on this PC (export_map.py --prepare)')
    where = {}
    for h, z in d['where'].items():          # a name and its baked prefab name: found if either is in a zone
        where.setdefault(want[h], [])
        where[want[h]] += [x for x in z if x not in where[want[h]]]
    return dict(checked=True, zones=len(d['zones']), not_in_game=sorted(n for n, z in where.items() if not z), in_zones={n: z for n, z in where.items() if z})
