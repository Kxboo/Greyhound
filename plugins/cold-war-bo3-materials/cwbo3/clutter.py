r"""Cold War's PLACED clutter -> static models of the Black Ops 3 map (2026-12-08).

Cold War draws part of every map's props through its CLUTTER system, not as static models, so the game's static model list (the Map Kit's
placements) never has them. On Gas Station (the user: blending "still really poor and rough"): 17,050 placed clutter instances, 8,466 of them
in no placement of the export (770 in the play area: oil cans, paint cans, hub caps, car parts, dry grass, cacti, 162 overhead light beams;
7,700 far vista cacti). KGB (mp_sm_finance): 1,820 (wall trim, windows, envelopes, pillar sections). ICBM: none.

Read from the GAME FILES (the offline toolkit's cw_clutter.py on the map's zone, prepared on demand): exact transforms, proven on four maps
(research\groundcover_20261208\README.md: every instance covered by exactly one cell; the quaternion and scale checked against 8,591 statics).
Kept in <cache>/source/clutter_instances.json. Rows go into the static list of the export (mapexport.instances): an instance that has a
placement of the SAME model within SAME_SPOT units already is not placed twice (8,572 of Gas Station's are both). They are written on their
own layers ("<map> clutter", "<map> clutter (vista)" for *vista* models) so they can be hidden in Radiant as one; the static model limit
(playarea.plan) counts them like every other static model.

NOT reproduced: the PROCEDURAL clutter (Gas Station 22 rules, 6,085 grass blades, pebbles, gravel, trash): Cold War keeps only a count
per grid cell (cells of 1,000-15,000 units) and makes the positions on the GPU at run time; which terrain layer a rule grows on is not stored
(a fit puts most on the clay-debris and soil layers). Listed loudly in the report, never placed by guess.
"""
import json
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np

FILE = 'clutter_instances.json'
SCHEMA = 'cw-clutter-v1'
SAME_SPOT = 2.0          # units: a placement of the same model this close is the same instance (Gas Station: 8,572 of 8,591 within 0.5)


_MODEL_NAMES = None


def model_names():
    """{60-bit hash: model name} from the name tables Greyhound ships (package_index\\*.wni beside Greyhound.exe, echo000's first when
    installed) and the offline toolkit's names_all.json: every release has them, so clutter never depends on a name-db download (2026-12-10)"""
    global _MODEL_NAMES
    if _MODEL_NAMES is None:
        _MODEL_NAMES = {}
        try:
            from . import renames
            for _src, table in renames.tables(say=lambda *_a: None)[0].get('model') or []:
                for k, v in table.items():
                    _MODEL_NAMES.setdefault(k, v.split('/', 1)[1] if '/' in v else v)
        except Exception:          # noqa: BLE001 - no tables: the hashes stay unnamed and are said
            pass
    return _MODEL_NAMES


def resolve(doc):
    """names the '#<hash>' models the toolkit could not name (cw_clutter.py keeps their hash) and recounts doc['unnamed'] = the instances
    still without a name (never placed). In memory only: the cache keeps the hashes, so a later run with more names gains them"""
    if not doc or not doc.get('hashed'):
        return doc
    names = model_names()
    models = doc.get('models') or []
    for i, m in enumerate(models):
        if m.startswith('#'):
            try:
                n = names.get(int(m[1:], 16))
            except ValueError:
                n = None
            if n:
                models[i] = n
    still = {i for i, m in enumerate(models) if m.startswith('#')}
    doc['unnamed'] = int(doc.get('unnamed_hashless') or 0) + sum(1 for r in doc.get('instances') or [] if int(r[0]) in still)
    return doc


def build(cache, say=print):
    """the map's placed clutter, read from the game files by THIS export -> (doc or None, one line; '!! ...' when not read)"""
    f = Path(cache) / 'source' / FILE
    f.unlink(missing_ok=True)          # (2026-12-17) read in this export or not at all: never a list an earlier export left in the cache
    from . import gamepictures, vehicles
    probe = gamepictures.probe_folder()
    can_read = probe is not None and (probe / 'cw_clutter.py').is_file()
    if not can_read:
        return None, ('!! clutter: the offline toolkit with cw_clutter.py is not set up on this install (Map Kit: "Prepare Cold War maps for offline use"): '
                      'the props Cold War draws as clutter are NOT placed')
    zone, why = vehicles.zone_for(cache, say)
    if not zone:
        return None, '!! clutter: the map\'s zone was not found (%s): the props Cold War draws as clutter are NOT placed' % why
    tmp = f.with_name(FILE + '.tmp')
    r = subprocess.run([sys.executable, '-I', str(probe / 'cw_clutter.py'), zone, '--out', str(tmp)], cwd=str(probe), capture_output=True, text=True, errors='replace')
    if r.returncode or not tmp.is_file():
        last = ' | '.join(((r.stdout or '') + (r.stderr or '')).strip().splitlines()[-2:])[:300]
        tmp.unlink(missing_ok=True)
        return None, '!! clutter: not read from the game files (zone %s, exit %d: %s): the props Cold War draws as clutter are NOT placed' % (zone, r.returncode, last)
    doc = json.loads(tmp.read_text(encoding='utf8'))
    shutil.move(str(tmp), str(f))
    doc = resolve(doc)
    return doc, summary(doc, 'read from the game files (zone %s)' % zone)


def summary(doc, how):
    pr = doc.get('proof') or {}
    models = doc.get('models') or []
    named = [r for r in doc.get('instances') or [] if not models[int(r[0])].startswith('#')]
    line = 'clutter: %d placed instances of %d models, %s%s' % (len(named), sum(1 for m in models if not m.startswith('#')), how,
                                                               (' (%s)' % pr['note']) if pr.get('note') else '')
    hashed = [r for r in doc.get('instances') or [] if models[int(r[0])].startswith('#')]
    if hashed:          # (2026-12-13) placed under Greyhound's name for a model it has no name for, exported from the game files like any other
        hm = sorted({models[int(r[0])] for r in hashed})
        line += '; %d instances of %d models known only by their hash are placed as %s' % (len(hashed), len(hm), ', '.join(hash_name(m) for m in hm[:4]) + (' ...' if len(hm) > 4 else ''))
    lost = no_hash(doc)
    if lost:
        line += '; !! %d instances of models with no name and no hash are NOT placed' % lost
    return line


def no_hash(doc):
    """instances that can never be placed: no name and no hash. A list from an older reader keeps no hashes at all (no 'hashed' key): all its
    unnamed instances are such, and they are said (a newer reader, when this PC has it, reads the list again: build)"""
    return int((doc.get('unnamed_hashless') if doc.get('hashed') else doc.get('unnamed')) or 0)


def hash_name(m):
    """'#8d03ae6a382d15b' -> 'xmodel_8d03ae6a382d15b': the name Greyhound and the offline exporter give a model they have no name for (mp_drive:
    3 foliage cards, 873 instances along the west edge, exported from the game files by this name 2026-12-13)"""
    return 'xmodel_' + m[1:].lower() if m.startswith('#') else m


def rows(cache, names, existing):
    """the clutter instances not placed already, as static rows [name index, x, y, z, qx, qy, qz, qw, scale, 0, 1]; new model names are added
    to names. existing: the rows of every kind so far (an instance with a placement of the same model within SAME_SPOT is left to that one).
    -> (rows, ledger)"""
    f = Path(cache) / 'source' / FILE
    led = dict(instances=0, already_placed=0, added=0, models_added=0)
    if not f.is_file():
        return [], led
    try:
        doc = resolve(json.loads(f.read_text(encoding='utf8')))
    except (OSError, ValueError):
        return [], led
    # (2026-12-13, the user: "why is unnamed clutter dropped") a model known only by its hash is placed under xmodel_<hash> (hash_name): the
    # offline exporter makes it from the game files by that name. Those rows come AFTER the named ones, so the named rows keep the places
    # (and the guids, patch.clutter_step) an earlier export gave them, and a patch run on an older package adds them without doubling any.
    led['unnamed'] = no_hash(doc)
    inst = ([r for r in doc.get('instances') or [] if not doc['models'][int(r[0])].startswith('#')]
            + [r for r in doc.get('instances') or [] if doc['models'][int(r[0])].startswith('#')])
    led['hash_named'] = sum(1 for r in inst if doc['models'][int(r[0])].startswith('#'))
    led['instances'] = len(inst)
    if not inst:
        return [], led
    from scipy.spatial import cKDTree
    index = {n: i for i, n in enumerate(names)}
    have = {}
    for r in existing:
        have.setdefault(names[int(r[0])], []).append(r[1:4])
    trees = {m: cKDTree(np.array(v, dtype=np.float64)) for m, v in have.items()}
    out, new_models = [], set()
    for r in inst:
        m = hash_name(doc['models'][int(r[0])])
        t = trees.get(m)
        if t is not None and t.query(r[1:4])[0] < SAME_SPOT:
            led['already_placed'] += 1
            continue
        if m not in index:
            index[m] = len(names)
            names.append(m)
            new_models.add(m)
        out.append([index[m]] + [float(v) for v in r[1:9]] + [0, 1])
    led['added'] = len(out)
    led['models_added'] = len(new_models)
    led['procedural'] = doc.get('procedural') or []
    return out, led


def layer(name, model):
    return '000_Global/%s clutter%s' % (name, ' (vista)' if 'vista' in model.lower() else '')
