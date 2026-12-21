"""Prepare / load pipeline: identify the loaded map, reuse its cache if there is one, otherwise build it.

Order: pools -> placements -> vehicles -> models -> splines -> terrain -> brushes -> world -> pack.
Every step is recorded in the cache manifest, so an interrupted prepare resumes where it stopped, and the heavy
steps (models) skip anything already converted. Scratch data lives in <cache>/_work and is always removed.
"""
import json
import struct
import threading
import time
import traceback

from . import brushes, gh, models, pack, placements, poses, ropes, splines, terrain, vehicles, world
from .cache import MapCache, list_maps
from .common import CACHE_ROOT, process, read_json, write_json

# (2026-12-06) poses: vehicles posed by their map entry (br. / bt. bone keys: open doors, dropped tailgates) get posed copies
# (2026-12-06) ropes: each rope as a tube along its hanging curve, end points from the map's zone
ORDER = ['pools', 'placements', 'vehicles', 'models', 'poses', 'ropes', 'splines', 'terrain', 'brushes', 'world', 'pack']
CRITICAL = {'pools', 'placements'}
TITLES = dict(pools='Reading the game pools', placements='Reading placements', vehicles='Decoding vehicle assemblies',
              models='Exporting unique models (no textures)', poses='Posing vehicles (doors, tailgates)', ropes='Ropes and wires',splines='Baking splines', terrain='Terrain surface',
              brushes='Brushes and collision', world='World mesh and materials', pack='Packing the viewer data')


class Paused(BaseException):
    """The user pressed Pause: stop cleanly, keep everything, continue later."""


class Ctx:
    def __init__(self, cache, opts):
        self.cache, self.opts = cache, opts
        self.pools = self.proc = self.terrain = None
        self.terrain_grids = []          # (2026-12-06) every height grid of the map; terrain stays grid 0 for older readers
        self.phase = 'exporting'
        self.step = ''
        self._lock = threading.Lock()
        self.logfile = cache.dir / 'logs' / 'export.log'
        self.logfile.parent.mkdir(parents=True, exist_ok=True)

    def pause_requested(self):
        return (self.cache.dir / 'pause.flag').exists()

    def log(self, text):
        """Append one timestamped entry to <cache>/logs/export.log (kept with the cache, deleted with it)."""
        line = time.strftime('%H:%M:%S ') + (f'[{self.step}] ' if self.step else '') + str(text).rstrip() + '\n'
        with self._lock:
            with open(self.logfile, 'a', encoding='utf8', errors='replace') as f:
                f.write(line)

    def progress(self, done, total, msg):
        write_json(self.cache.viewer / 'prepare_status.json',
                   dict(updated=time.time(), phase=self.phase, done=done, total=total, step=self.step, message=msg))
        if msg != getattr(self, '_last_msg', None) and (not total or done == 0 or done == total or done % 200 == 0 or 'batch' in msg.lower()):
            self.log(msg)
        self._last_msg = msg
        if self.opts.get('echo'):
            print(f'[{self.step}] {msg}', flush=True)


def label_for(map_hash):
    labels = read_json(CACHE_ROOT / 'labels.json', {}) or {}
    return labels.get(map_hash) or f'map {map_hash[:8]}'


def set_label(map_hash, label):
    labels = read_json(CACHE_ROOT / 'labels.json', {}) or {}
    labels[map_hash] = label
    write_json(CACHE_ROOT / 'labels.json', labels)
    c = MapCache('cw_' + map_hash)
    if c.exists():
        m = c.manifest()
        m['label'] = label
        c.save(m)


def identify():
    """Attach to the game and read the terrain header: the 64-bit map hash is the map's identity (about a second)."""
    proc = process()   # also puts the capture tools on sys.path
    from cw_terrain_surfaces import decode
    meta, slots, heights = decode(proc)
    return proc, (meta, slots, heights), meta['map_hash']


def peek_hash():
    """The map hash only: reads 8 bytes of the terrain header (milliseconds, no memory). identify() decodes the whole terrain."""
    proc = process()
    from cw_terrain_surfaces import clip_root_rva          # 2026-12-04: finds the pointer again after a Cold War update moved it
    ptr = proc.u64(proc.base + clip_root_rva(proc))
    if not ptr:
        raise RuntimeError('no map is loaded yet (or a Cold War update moved the pointer to it and the scan did not find it: see the message above)')
    h = f'{struct.unpack("<Q", proc.read(ptr, 8))[0]:016x}'
    if h == '0' * 16:
        raise RuntimeError('no map is loaded yet')
    return proc, h


def status():
    """What is loaded in the game and what is cached for it, without changing anything. Cheap: header only."""
    out = dict(game_running=False, map_hash=None, map_id=None, label=None, cached=False, complete=False, caches=list_maps())
    try:
        proc, h = peek_hash()
        out.update(game_running=True, map_hash=h, map_id='cw_' + h, label=label_for(h))
        c = MapCache('cw_' + h)
        out.update(cached=c.exists(), complete=c.complete() if c.exists() else False)
    except (Exception, SystemExit) as e:
        # (2026-12-10, the user: "why is my Your exports empty??") the game reader says "BlackOpsColdWar.exe is not running" with SystemExit,
        # which 'except Exception' let through: the whole export-status stopped and the card listed no exports while Cold War was closed
        out['error'] = str(e)
    return out


def ensure_stubs(c):
    """Files the viewer fetches must exist even if an optional step failed or does not apply to this map."""
    v = c.viewer
    v.mkdir(parents=True, exist_ok=True)
    empty_mesh = struct.pack('<4sII', b'PWG1', 0, 0)
    for f in ('splines.bin', 'terrain.bin', 'world_mesh.bin', 'brush_reference.bin', 'brush_volumes.bin', 'brush_triggers.bin'):
        if not (v / f).exists():
            (v / f).write_bytes(empty_mesh)
    for f in ('world_points.bin', 'collision_models.bin', 'collision_instances.bin', 'inst.bin'):
        if not (v / f).exists():
            (v / f).write_bytes(b'')
    for f, d in (('assemblies.json', []), ('brush_models.json', []), ('collision_models.json', []), ('collision_names.json', {}),
                 ('entities.json', []), ('lod_index.json', []), ('markers.json', dict(fx=[], lights=[], probes=[], vehicles=[], scenes=[])),
                 ('unexported.json', []), ('world_material_settings.json', []),
                 ('brushes.json', dict(reference=dict(brushes=0, drawn=0, tris=0), volumes=dict(brushes=0, drawn=0, tris=0), triggers=dict(brushes=0, drawn=0, tris=0))),
                 ('world_groups.json', dict(surfaces=[], materials=[], techsets=[])),
                 ('scene.json', dict(models=[], total=0, splines=0, spline_tris=0, missing={}, play=[-2000, -2000, 2000, 2000], limit=65536))):
        if not (v / f).exists():
            write_json(v / f, d)


def model_names(c):
    inst = read_json(c.source / 'instances.json', {}) or {}
    names = set(inst.get('names', []))
    raw = read_json(c.source / 'assemblies_raw.json', {}) or {}
    for a in raw.values():
        for p in a['parts']:
            if p.get('model_a'):
                names.add(p['model_a'])
    return sorted(names)


def run_step(ctx, name):
    c = ctx.cache
    ctx.step = name
    ctx.progress(0, 1, TITLES[name] + '...')
    ctx.log('=== step start: ' + TITLES[name])
    t0 = time.time()
    c.set_step(name, 'running')
    try:
        if name == 'pools':
            ctx.pools = gh.list_pools(c.work / 'gh_pools')
            info = dict(pools=len(ctx.pools))
        elif name == 'placements':
            info = placements.run(ctx)
        elif name == 'vehicles':
            info = vehicles.run(ctx)
        elif name == 'models':
            names = model_names(c)
            cat, failed = models.export_and_convert(ctx, names, keep_source=ctx.opts.get('keep_source', False))
            info = dict(models_requested=len(names), models_converted=len([n for n in names if n in cat]), models_failed=len(failed),
                        models_from_library=getattr(ctx, 'lib_hits', 0), failed_names=failed[:50],
                        models_not_loaded=len([n for n in getattr(ctx, 'models_not_loaded', []) or [] if n not in (getattr(ctx, 'models_not_in_game', []) or [])]),
                        not_loaded_names=[n for n in getattr(ctx, 'models_not_loaded', []) or [] if n not in (getattr(ctx, 'models_not_in_game', []) or [])][:200],
                        models_not_in_game=len(getattr(ctx, 'models_not_in_game', []) or []), not_in_game_names=(getattr(ctx, 'models_not_in_game', []) or [])[:200])
        elif name == 'poses':
            info = poses.run(ctx)
        elif name == 'ropes':
            info = ropes.run(ctx)
        elif name == 'splines':
            info = splines.run(ctx)
        elif name == 'terrain':
            info = terrain.run(ctx)
        elif name == 'brushes':
            info = brushes.run(ctx)
        elif name == 'world':
            info = world.run(ctx)
        elif name == 'pack':
            info = pack.run(ctx)
        else:
            raise RuntimeError('unknown step ' + name)
        if name == 'models' and info.get('models_failed', 0) > max(5, 0.02 * info.get('models_requested', 0)):
            raise RuntimeError(f"{info['models_failed']} of {info['models_requested']} models did not export (the game may have been busy, loading or crashed). "
                               'Press Resume with the game on this map to retry only those.')
        if name == 'models':
            req, nl = info.get('models_requested', 0) - info.get('models_from_library', 0), info.get('models_not_loaded', 0)
            if nl > max(25, 0.25 * req):   # most of the models are missing: the game is not on this map (menu, loading, other map)
                raise RuntimeError(f"{nl} of {req} models are not loaded in the game, so it is probably not on this map (or still loading). "
                                   'Load the map, wait until you can move, then press Resume.')
        m = c.manifest()
        m.setdefault('counts', {}).update({k: v for k, v in info.items() if isinstance(v, (int, float, list)) and k not in ('failed_names', 'not_loaded_names', 'not_in_game_names')})
        c.save(m)
        c.set_step(name, 'done', seconds=round(time.time() - t0, 1), info=info)
        ctx.log(f'=== step done in {time.time() - t0:.1f}s: ' + json.dumps({k: v for k, v in info.items() if k not in ('failed_names', 'not_loaded_names', 'not_in_game_names')}, default=str)[:900])
        if info.get('failed_names'):
            ctx.log('models that did not export: ' + ', '.join(info['failed_names']))
        return True
    except Paused:
        c.set_step(name, 'paused', seconds=round(time.time() - t0, 1))
        ctx.log('=== step paused after %.1fs; progress is saved' % (time.time() - t0))
        raise
    except Exception as e:
        c.set_step(name, 'failed', seconds=round(time.time() - t0, 1), error=str(e), trace=traceback.format_exc()[-1500:])
        ctx.log(f'=== step FAILED after {time.time() - t0:.1f}s: {e}\n' + traceback.format_exc())
        return False


def prepare(opts=None):
    """Returns a result dict. action is 'loaded_cache' (nothing exported) or 'prepared'."""
    opts = dict(opts or {})
    proc, h = peek_hash()   # the map's identity: always available
    terr, terr_err, terr_grids = None, None, []
    try:   # the terrain grid is optional: some maps have a different header layout and have no height grid we can read
        from cw_terrain_surfaces import decode
        terr = decode(proc)
        terr_grids = [terr]
        try:   # (2026-12-06) EVERY height grid: Nuketown's town is its own 32-unit grid, the 64-unit desert has a hole under it
            from cw_terrain_surfaces import grid_count
            for k in range(1, grid_count(proc)):
                try:
                    terr_grids.append(decode(proc, k))
                except Exception as e:          # noqa: BLE001 - said in the log by the terrain step
                    terr_grids.append(('failed', k, f'{type(e).__name__}: {e}'))
        except Exception as e:          # noqa: BLE001
            terr_grids.append(('failed', 'count', f'{type(e).__name__}: {e}'))
    except Exception as e:
        terr_err = f'{type(e).__name__}: {e}'
    map_id = 'cw_' + h
    c = MapCache(map_id)
    if c.exists() and c.complete() and not opts.get('force') and not opts.get('steps'):
        return dict(action='loaded_cache', map_id=map_id, label=c.manifest().get('label'), bytes=c.size(), cache=str(c.dir))
    if opts.get('force') and not opts.get('steps'):
        c.clear()
    c.dir.mkdir(parents=True, exist_ok=True)
    c.viewer.mkdir(parents=True, exist_ok=True)
    m = c.manifest()
    m['label'] = label_for(h)
    m['map_hash'] = h
    m['options'] = {k: v for k, v in opts.items() if k in ('keep_source',)}
    c.save(m)
    ctx = Ctx(c, opts)
    ctx.proc, ctx.terrain, ctx.terrain_grids = proc, terr, terr_grids
    if terr is None:
        ctx.log('terrain grid not readable on this map (' + str(terr_err) + '); the terrain step will be skipped. Everything else is exported normally.')
    gh.LOGGER = ctx.log
    ctx.log(f'prepare started for {map_id} ({m["label"]}); options {m["options"]}; steps {opts.get("steps") or "all"}')
    wanted = opts.get('steps') or ORDER
    forced = set(opts.get('steps') or [])
    ok_all = True
    paused = False
    (c.dir / 'pause.flag').unlink(missing_ok=True)
    try:
        for name in ORDER:
            if name not in wanted:
                continue
            if ctx.pause_requested():
                raise Paused()
            if c.step_done(name) and name not in forced:
                continue
            if name not in CRITICAL and name != 'pools' and ctx.pools is None:
                ctx.pools = gh.list_pools(c.work / 'gh_pools')   # resumed run: pool addresses are needed again
            ok = run_step(ctx, name)
            ok_all = ok_all and ok
            if not ok and name in CRITICAL:
                break
    except Paused:
        paused = True
    finally:
        gh.LOGGER = None
        if paused:
            (c.dir / 'pause.flag').unlink(missing_ok=True)
            ctx.phase = 'paused'
            ctx.progress(1, 1, 'Paused. Everything finished so far is saved; press Resume to continue.')
            ctx.log('prepare paused by the user')
        else:
            c.clean_work()
            ensure_stubs(c)
            ctx.phase = 'ready'
            failed = [k for k, v in c.manifest()['steps'].items() if v.get('status') == 'failed']
            ctx.step = ''
            ctx.progress(1, 1, 'Map ready.' if not failed else 'Map prepared with problems in: ' + ', '.join(failed))
            mm = c.manifest()
            mm['size_bytes'] = c.size()
            c.save(mm)
            write_report(c, ctx)
    if paused:
        return dict(action='paused', map_id=map_id, label=c.manifest().get('label'), bytes=c.size(), cache=str(c.dir))
    return dict(action='prepared', map_id=map_id, label=c.manifest().get('label'), bytes=c.size(), ok=ok_all, cache=str(c.dir),
                failed=[k for k, v in c.manifest()['steps'].items() if v.get('status') == 'failed'])


def verify(map_id):
    c = MapCache(map_id)
    problems = []
    if not c.exists():
        return dict(ok=False, problems=['no cache for ' + map_id])
    v = c.viewer
    for f in ('scene.json', 'inst.bin', 'terrain.bin', 'world_mesh.bin', 'world_groups.json', 'entities.json', 'markers.json'):
        if not (v / f).exists():
            problems.append('missing ' + f)
    scene = read_json(v / 'scene.json', {}) or {}
    n = 0
    if (v / 'inst.bin').exists():
        size = (v / 'inst.bin').stat().st_size
        if size != scene.get('total', 0) * 32:
            problems.append(f'inst.bin holds {size // 32} instances but scene.json says {scene.get("total")}')
    for m in scene.get('models', []):
        if not (v / 'meshes' / (m['name'] + '.bin')).exists():
            n += 1
    if n:
        problems.append(f'{n} models in the scene have no mesh file')
    imgs = [p for ext in ('png', 'dds', 'tga', 'jpg', 'tiff') for p in c.dir.rglob('*.' + ext) if '_work' not in p.parts]
    if imgs:
        problems.append(f'{len(imgs)} image files found in the cache (there should be none), e.g. {imgs[0]}')
    for k, s in c.manifest()['steps'].items():
        if s.get('status') != 'done':
            problems.append(f'step {k} is {s.get("status")}' + (': ' + s.get('error', '') if s.get('error') else ''))
    return dict(ok=not problems, problems=problems, counts=c.manifest().get('counts', {}), bytes=c.size())


def write_report(c, ctx=None):
    """logs/report.txt: one readable page with every step's status, time, counts and problems."""
    m = c.manifest()
    lines = [f"Export report for {m.get('label')} ({c.map_id})", f"size on disk: {m.get('size_bytes', 0) / 1e6:.0f} MB",
             f"finished: {time.strftime('%Y-%m-%d %H:%M:%S')}", '', f"{'step':<12}{'status':<9}{'seconds':>8}  details"]
    total = 0.0
    for k in ORDER:
        s = m['steps'].get(k)
        if not s:
            continue
        total += s.get('seconds') or 0
        info = s.get('info') or {}
        detail = s.get('error') or ', '.join(f'{a}={b}' for a, b in info.items() if a != 'failed_names' and not isinstance(b, (dict, list)))
        lines.append(f"{k:<12}{s['status']:<9}{(s.get('seconds') or 0):>8}  {detail[:160]}")
    lines += ['', f'total step time: {total:.0f}s', 'images exported: none (verified by `mapkit verify`)',
              f'full log: {c.dir / "logs" / "export.log"}']
    (c.dir / 'logs').mkdir(exist_ok=True)
    (c.dir / 'logs' / 'report.txt').write_text('\n'.join(lines), encoding='utf8')


def read_log(map_id, which='export', tail=300):
    f = MapCache(map_id).dir / 'logs' / ('report.txt' if which == 'report' else 'export.log')
    if not f.exists():
        return ''
    text = f.read_text(encoding='utf8', errors='replace')
    return '\n'.join(text.splitlines()[-tail:])
