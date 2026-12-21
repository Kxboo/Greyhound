"""Shared model library: every model ever exported is kept once, in <cache>/_library/, and reused by every map.

A model's compact mesh (most detailed LOD), its catalog entry and its distance tiers do not depend on the map, only on the game
build, so the second map that places `p9_rus_bldg_...` does not export it again. 40 to 47 percent of the models of the
two Warzone-style maps were already in another map's cache.

Files are hard-linked into each map's folder when possible (no extra disk), copied otherwise. Deleting a map's cache never
touches the library; clearing the library never breaks a map that is already prepared (the map keeps its own links).
No textures or images are ever stored, same as everywhere else in mapkit.
"""
import json
import os
import shutil
from pathlib import Path

from .common import CACHE_ROOT, read_json, write_json

LIB = CACHE_ROOT / '_library'


def _link(src, dst):
    dst = Path(dst)
    if dst.exists():
        return True
    dst.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.link(src, dst)
    except OSError:
        shutil.copy2(src, dst)
    return True


class Library:
    def __init__(self):
        self.dir = LIB
        self.cat_path = LIB / 'catalog.json'
        self.cat = read_json(self.cat_path, {}) or {}
        self.dirty = False

    # ---- meshes + catalog entries
    def has(self, key):
        if os.environ.get('CW_MAPKIT_NO_LIBRARY'):   # testing: pretend the library is empty
            return False
        e = self.cat.get(key)
        return bool(e) and 'lods' in e and (self.dir / 'meshes' / f'{key}.bin').exists()

    def fetch(self, keys, meshes_dir):
        """Link the library's meshes for `keys` into a map's meshes folder; returns {key: catalog entry} for those it had."""
        got = {}
        for k in keys:
            if self.has(k):
                _link(self.dir / 'meshes' / f'{k}.bin', Path(meshes_dir) / f'{k}.bin')
                got[k] = self.cat[k]
        return got

    def add(self, entries, meshes_dir):
        for k, e in entries.items():
            if not e or 'lods' not in e:
                continue
            src = Path(meshes_dir) / f'{k}.bin'
            if src.exists() and not self.has(k):
                _link(src, self.dir / 'meshes' / f'{k}.bin')
                self.cat[k] = e
                self.dirty = True

    # ---- distance tiers (built at pack time for heavy models)
    def fetch_tiers(self, key, lod_dir):
        t1, t2 = self.dir / 'meshes_lod' / f'{key}.t1.bin', self.dir / 'meshes_lod' / f'{key}.t2.bin'
        if t1.exists() and t2.exists():
            _link(t1, Path(lod_dir) / f'{key}.t1.bin')
            _link(t2, Path(lod_dir) / f'{key}.t2.bin')
            return True
        return False

    def add_tiers(self, key, lod_dir):
        for t in ('t1', 't2'):
            src = Path(lod_dir) / f'{key}.{t}.bin'
            if src.exists():
                _link(src, self.dir / 'meshes_lod' / f'{key}.{t}.bin')

    # ---- bookkeeping
    def save(self):
        if self.dirty:
            self.dir.mkdir(parents=True, exist_ok=True)
            write_json(self.cat_path, self.cat)
            self.dirty = False

    def seed(self):
        """Add whatever the existing map caches hold (models and tiers) that the library does not have yet.

        Each map is scanned once: its catalog's size and time are remembered in seeded.json, so later prepares skip it.
        (Re-scanning every map each time cost 80 s of a 270 s prepare, mostly file-existence checks.)
        """
        added = 0
        if not CACHE_ROOT.exists():
            return 0
        state_path = self.dir / 'seeded.json'
        state = read_json(state_path, {}) or {}
        for d in sorted(CACHE_ROOT.iterdir()):
            cp = d / 'source' / 'catalog.json'
            if not d.is_dir() or d.name.startswith('_') or not cp.exists():
                continue
            st = cp.stat()
            sig = f'{st.st_mtime_ns}:{st.st_size}'
            if state.get(d.name) == sig:
                continue
            cat = read_json(cp, {}) or {}
            meshes = d / 'viewer' / 'meshes'
            lods = d / 'viewer' / 'meshes_lod'
            for k, e in cat.items():
                if e and 'lods' in e and not self.has(k) and (meshes / f'{k}.bin').exists():
                    self.add({k: e}, meshes)
                    added += 1
                    if lods.exists() and (lods / f'{k}.t1.bin').exists():
                        self.add_tiers(k, lods)
            state[d.name] = sig
        self.save()
        if self.dir.exists():
            write_json(state_path, state)
        return added

    def info(self):
        """Model count now; the size (a scan of ~20,000 files) is computed in the background and shows up on a later call."""
        import threading
        import time
        n = len(self.cat)
        c = getattr(Library, '_info_cache', None)
        if c and time.time() - c[0] < 120 and c[1]['models'] == n:
            return c[1]
        if not getattr(Library, '_scanning', False):
            Library._scanning = True
            path = self.dir

            def scan():
                size = 0
                try:
                    if path.exists():
                        for f in path.rglob('*'):
                            if f.is_file():
                                try:
                                    size += f.stat().st_size
                                except OSError:
                                    pass
                    Library._info_cache = (time.time(), dict(models=n, bytes=size, path=str(path)))
                finally:
                    Library._scanning = False
            threading.Thread(target=scan, daemon=True).start()
        return c[1] if c else dict(models=n, bytes=None, path=str(self.dir))

    def clear(self):
        shutil.rmtree(self.dir, ignore_errors=True)
        self.cat, self.dirty = {}, False
