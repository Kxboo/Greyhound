r"""Vehicle lights of a Cold War map (2026-12-03): the looping effects Cold War's destructible props play while they are whole.

Police light bars (red / blue flashing lens flares), hazard blinkers, head and tail lights are not placed effects and not lights in Cold
War: the map's script_models name a destructible ("destructibledef"), and the destructible's pieces play an effect on a tag of the model
(or of a model attached to it) for as long as the piece is whole. The map export placed the models but never these effects, so the BO3
port showed the light bars and lamp glass but nothing flashing.

This step reads the destructibles from the map's zone (cwbo3/destructfx_zone.py on the offline toolkit; the game is not needed), keeps the
result in the map's cache (source/destructible_fx.json) and the effects part writes one "fx" entity per effect into the map's effect prefab,
on a layer of its own: "<map> fx vehicle lights". The effect files are the ones the effects part already exports from the map's zone.
In Black Ops 3 these effects play always: shooting the glass does not switch them off (the models are static there). Said in the report.
"""
import json
import subprocess
import sys
import uuid
from pathlib import Path

FILE = 'destructible_fx.json'
LAYER = 'vehicle lights'
CONTROL = 'destructible'


def build(cache, zone=None, say=print):
    """-> (document or None, one line to say). Runs the reader on the map's zone; the game is not needed."""
    from . import gamepictures, vehicles
    cache = Path(cache)
    out = cache / 'source' / FILE
    if out.is_file():
        out.unlink()          # built in THIS run or not at all
    ents = cache / 'source' / 'entities' / 'entitylist'
    if not ents.is_dir():
        return None, '!! VEHICLE LIGHTS NOT KNOWN: the map\'s entities were not captured (no entity list in the cache)'
    probe = gamepictures.probe_folder()
    zwhy = ''
    if not zone:
        zone, zwhy = vehicles.zone_for(cache)
    why = ('the offline toolkit (with cw_vehicles.py) is not set up on this install' if probe is None or not (probe / 'cw_vehicles.py').is_file() else
           'the map\'s zone was not found: ' + zwhy if not zone else None)
    if why:
        return None, '!! VEHICLE LIGHTS (police light bars, blinkers, head lights) LEFT OUT: %s' % why
    tmp = out.with_suffix('.tmp.json')
    r = subprocess.run([sys.executable, '-I', str(Path(__file__).with_name('destructfx_zone.py')), str(probe), zone, str(ents),
                        str(cache / 'source' / 'instances.json'), str(tmp)], cwd=str(probe), capture_output=True, text=True, errors='replace')
    if r.returncode or not tmp.is_file():
        last = ' | '.join(((r.stdout or '') + (r.stderr or '')).strip().splitlines()[-2:])[:300]
        return None, '!! VEHICLE LIGHTS LEFT OUT: the destructibles could not be read from zone %s (%s)' % (zone, last)
    tmp.replace(out)
    d = json.loads(out.read_text(encoding='utf8'))
    for x in d.get('left_out') or []:
        say('   !! vehicle light %s of %s at %s: %s' % (x.get('effect', '-'), x['destructible'], x['origin'], x['why']))
    lit = sum(1 for v in d['destructibles'].values() if v['effects'])
    line = 'vehicle lights: %d effects on %d destructible props (%d of %d destructibles play one), read from zone %s' % (
        len(d['placements']), len({(p['destructible'], tuple(p['entity_origin'])) for p in d['placements']}), lit, len(d['destructibles']), zone)
    if d.get('left_out'):
        line = '!! ' + line + ' - %d LEFT OUT, said above' % len(d['left_out'])
    return d, line


def key(effect):
    """the effects part's key of an effect: its 60-bit name hash in hex, no leading zeros"""
    return '%x' % (int(effect, 16) & ((1 << 60) - 1))


def placements(cache):
    f = Path(cache) / 'source' / FILE
    if not f.is_file():
        return None
    return json.loads(f.read_text(encoding='utf8')).get('placements') or []


def entities(rows, name, folder, names, first=1):
    """'fx' entities of the effect prefab for the rows. names: the effect's 60-bit name hash in hex (lower case, no leading zeros, the
    effects part's key) -> the fxdef to write; None = every row as <folder>/fx_<hash>. -> (lines, number written, [effects without a file])"""
    lines, n, missing = [], 0, []
    for k, r in enumerate(rows):
        h = r['effect'].lower()
        fx = names.get(key(h)) if names is not None else '%s/fx_%s' % (folder, h)
        if not fx:
            missing.append('fx_' + h)
            continue
        lines += ['// entity %d' % (first + n), '{',
                  'guid "{%s}"' % str(uuid.uuid5(uuid.NAMESPACE_URL, '%s/fx/destructible/%s/%s/%d' % (name, r['destructible'], '_'.join('%.0f' % v for v in r['entity_origin']), r['tag']))).upper(),
                  'layer "000_Global/%s fx %s"' % (name, LAYER), '"classname" "fx"', '"fxdef" "%s"' % fx,
                  '"origin" "%s"' % ' '.join('%.6g' % v for v in r['origin']), '"angles" "%s"' % ' '.join('%.6g' % v for v in r['angles']),
                  '"delay" "0"', '"timescale" "1"', '"primaryLightFraction" "1"'] + ['"fxstate%d" "1"' % s for s in range(1, 5)] + [
                  '"cw_control" "%s"' % CONTROL, '"cw_destructible" "%s"' % r['destructible'],
                  '"cw_tag" "%s"' % (r.get('tag_name') or r['tag']), '"cw_model" "%s"' % r['model'], '}']
        n += 1
    return lines, n, missing


def apply_to_prefab(prefab, rows, name, say=print, fx_root=None):
    """put the rows into an existing effect prefab (a package's or an installed one): earlier vehicle-light entities are taken out first,
    so running it again changes nothing. The effect folder is the one the prefab's own effects use. fx_root (share/raw/fx of the package or
    of the game): an effect whose file is not there is NOT placed, and said. -> number written"""
    p = Path(prefab)
    raw = p.read_bytes()
    nl = '\r\n' if b'\r\n' in raw else '\n'
    text = raw.decode('utf8')
    lines = text.splitlines()
    folder = next((ln.split('"')[3].rsplit('/', 1)[0] for ln in lines if ln.startswith('"fxdef" ')), 'cold_war/' + name)
    # entities: '// entity N' ... '}' blocks after the layer list; drop ours
    head, bodies, cur = [], [], None
    for ln in lines:
        if ln.startswith('// entity '):
            cur = [ln]
            bodies.append(cur)
        elif cur is None:
            head.append(ln)
        else:
            cur.append(ln)
    keep = [b for b in bodies if '"cw_control" "%s"' % CONTROL not in b]
    dropped = len(bodies) - len(keep)
    layer = '"000_Global/%s fx %s" flags  expanded' % (name, LAYER)
    if layer not in head:
        head.append(layer)
    names = None
    if fx_root is not None:          # only effects whose file exists are placed (Radiant and the linker stop on a missing one)
        names = {key(r['effect']): '%s/fx_%s' % (folder, r['effect'].lower()) for r in rows
                 if (Path(fx_root) / folder / ('fx_%s.efx' % r['effect'].lower())).is_file()}
    new, n, missing = entities(rows, name, folder, names, first=len(keep))
    if missing:
        say('   !! vehicle lights: %d effects NOT placed, their effect files are not in %s: %s' % (len(missing), fx_root, ', '.join(sorted(set(missing)))))
    out = []
    for i, b in enumerate(keep):
        out += ['// entity %d' % i] + b[1:]
    out += new
    p.write_bytes((nl.join(head + out) + nl).encode('utf8'))
    say('vehicle lights: %d effect entities written into %s (layer "%s fx %s")%s' % (n, p, name, LAYER, '; %d earlier ones replaced' % dropped if dropped else ''))
    return n
