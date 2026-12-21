import json
"""Per-map cache: one folder per map under cache/, a manifest, load / keep / clear.

    cache/<map_id>/manifest.json   what was prepared, when, how big
    cache/<map_id>/viewer/         everything the viewer reads (meshes, scene, terrain, brushes, world ...)
    cache/<map_id>/source/         small decoded source data kept for later steps (placement JSON for splines etc.)
    cache/<map_id>/_work/          scratch for a running prepare; always deleted when it finishes

Nothing here holds images or textures. `clear` removes the whole map folder.
"""
import shutil
import time
from pathlib import Path

from .common import CACHE_ROOT, SCHEMA, dir_size, read_json, write_json

STEPS = ['identify', 'pools', 'placements', 'models', 'splines', 'terrain', 'brushes', 'world', 'entities', 'vehicles', 'pack']


class MapCache:
    def __init__(self, map_id):
        self.map_id = map_id
        self.dir = CACHE_ROOT / map_id
        self.viewer = self.dir / 'viewer'
        self.source = self.dir / 'source'
        self.work = self.dir / '_work'
        self.manifest_path = self.dir / 'manifest.json'

    # -- manifest ---------------------------------------------------------
    def manifest(self):
        m = read_json(self.manifest_path)
        if not m:
            m = dict(schema=SCHEMA, map_id=self.map_id, label=self.map_id, created=time.time(), steps={})
        return m

    def save(self, m):
        m['updated'] = time.time()
        write_json(self.manifest_path, m, indent=1)

    def set_step(self, name, status, **info):
        m = self.manifest()
        s = m['steps'].setdefault(name, {})
        s.update(status=status, at=time.time(), **info)
        self.save(m)

    def step_done(self, name):
        return self.manifest()['steps'].get(name, {}).get('status') == 'done'

    def exists(self):
        return self.manifest_path.exists()

    def complete(self, required=('placements', 'models', 'splines', 'terrain', 'brushes', 'world', 'pack')):
        m = self.manifest()
        return all(m['steps'].get(s, {}).get('status') == 'done' for s in required)

    VIEW = ('placements', 'models', 'pack')                      # enough to open the viewer and walk the placed models
    LAYERS = dict(splines='splines', terrain='terrain', brushes='brushes and collision', world='world surfaces')

    def viewable(self):
        """Placements, models and the packed viewer data are cached: the viewer opens. The other layers are optional (the viewer shows them empty)."""
        return self.complete(required=self.VIEW)

    def missing_layers(self):
        """the optional layers that are not cached for this map yet, by their plain names"""
        m = self.manifest()
        return [name for step, name in self.LAYERS.items() if m['steps'].get(step, {}).get('status') != 'done']

    def size(self):
        return dir_size(self.dir)

    def clear(self):
        """Delete this map's whole cache folder."""
        if self.dir.parent.resolve() != CACHE_ROOT.resolve():
            raise RuntimeError('refusing to delete outside the cache root')
        shutil.rmtree(self.dir, ignore_errors=True)
        return not self.dir.exists()

    def clean_work(self):
        shutil.rmtree(self.work, ignore_errors=True)


def warnings_of(manifest):
    """What a prepare left out, in words for the page: a step that was skipped, models that were not loaded or failed. [] when nothing."""
    out = []
    names = dict(terrain='Terrain', world='World surfaces', splines='Splines', brushes='Collision', models='Models', vehicles='Vehicles', placements='Placements')
    for step, v in (manifest.get('steps') or {}).items():
        info = v.get('info') or {}
        if info.get('skipped'):
            if step == 'terrain' and 'not readable' in str(info['skipped']).lower():
                continue          # a map without a terrain grid (its ground is part of the world): nothing is missing, so no red warning
            out.append('%s NOT cached: %s' % (names.get(step, step), info['skipped']))
        if info.get('models_not_loaded'):
            out.append('%d models were not loaded in the game and are placeholders: %s' % (info['models_not_loaded'], ', '.join((info.get('not_loaded_names') or [])[:6]) or 'see the log'))
        if info.get('models_not_in_game'):
            out.append('%d models the map places are not in the game files at all (Cold War draws nothing there either; not missing): %s' % (
                info['models_not_in_game'], ', '.join((info.get('not_in_game_names') or [])[:6])))
        if info.get('models_failed'):
            out.append('%d models failed to convert: %s' % (info['models_failed'], ', '.join((info.get('failed_names') or [])[:6]) or 'see the log'))
        if info.get('spline_failed'):
            out.append('%d spline pieces could not be baked' % info['spline_failed'])
        if info.get('unexported_placements'):
            out.append('%d placements have no model in the cache' % info['unexported_placements'])
    return out


def hidden_for_export(map_dir):
    """how much the user hid in the viewer (left out of a Black Ops 3 export): {models, placements}, or None"""
    f = map_dir / 'viewer' / 'export_exclude.json'
    try:
        d = json.loads(f.read_text(encoding='utf8')) if f.is_file() else None
    except ValueError:
        d = None
    return dict(models=len(d.get('models') or []), placements=len(d.get('placements') or [])) if d else None


def list_maps():
    out = []
    if not CACHE_ROOT.exists():
        return out
    for d in sorted(CACHE_ROOT.iterdir()):
        if d.is_dir() and (d / 'manifest.json').exists():
            c = MapCache(d.name)
            m = c.manifest()
            out.append(dict(map_id=d.name, label=m.get('label', d.name), created=m.get('created'), updated=m.get('updated'),
                            bytes=(m.get('size_bytes') if m.get('size_bytes') and not any(v.get('status') == 'running' for v in m['steps'].values()) else dir_size(d)), steps={k: v.get('status') for k, v in m['steps'].items()},
                            complete=c.complete(), viewable=c.viewable(), missing_layers=c.missing_layers(), warnings=warnings_of(m), hidden_for_export=hidden_for_export(d), counts=m.get('counts', {})))
    return out


def clear_all():
    n = 0
    for m in list_maps():
        if MapCache(m['map_id']).clear():
            n += 1
    return n
