"""Unique models -> the viewer's meshes (the most detailed LOD, game LOD0). Textures are never exported.

Models are exported through Greyhound in small batches (CAST, all LODs, --no-model-images), converted to one compact
mesh each plus a catalog entry (LOD triangle counts, bounds), and the CAST folder is deleted right away, so the cache
only ever holds the compact meshes unless the user asks to keep the source models.
"""
import json
import re
import shutil
import struct
from multiprocessing import Pool
from pathlib import Path

import numpy as np

from . import gh
from .castlib import read_cast

INCH = 1 / 2.54   # CAST from Greyhound is in centimetres; the game (and the viewer) use inches


def lod_info(path):
    roots = read_cast(path.read_bytes())
    tris = verts = surfaces = 0
    P, I, base, mats = [], [], 0, []
    for r in roots:
        for n in r.walk():
            if n.kind == 'Material' and 'n' in n.props:
                try:
                    mats.append(n.str('n'))
                except Exception:
                    pass
            if n.kind == 'Mesh':
                vp = n.arr('vp')
                f = n.arr('f').astype(np.uint32).reshape(-1, 3)
                tris += len(f)
                verts += len(vp)
                surfaces += 1
                P.append(vp * INCH)
                I.append(f + base)
                base += len(vp)
    pos = np.concatenate(P).astype('<f4') if P else np.zeros((0, 3), '<f4')
    idx = np.concatenate(I).astype('<u4') if I else np.zeros((0, 3), '<u4')
    return dict(tris=tris, verts=verts, surfaces=surfaces, mats=sorted(set(mats))), pos, idx


# LOD numbering: Greyhound's default export names the SIMPLEST mesh _LOD0 and the most detailed the highest number
# (--reverse-lod-numbering flips that). In 99.9% of the 7 maps checked the last file has the most triangles, and the game's own
# stored spline bounds match the box of that last file exactly. So `files[-1]` below is the game's LOD0: the MOST detailed mesh.
def convert_dir(args):
    """(model folder, output mesh folder) -> (name, catalog entry | None). Writes <out>/<name>.bin (the most detailed LOD, the highest-numbered file)."""
    d, out = Path(args[0]), Path(args[1])
    try:
        files = sorted(d.glob(d.name + '_LOD*.cast'), key=lambda p: int(re.search(r'_LOD(\d+)', p.name).group(1)))
        if not files and (d / (d.name + '.cast')).exists():   # baked splines have a single mesh and no LOD suffix
            files = [d / (d.name + '.cast')]
        if not files:
            return d.name, None
        lods, low, b0, b1 = [], None, None, None
        for i, f in enumerate(files):
            info, pos, idx = lod_info(f)
            m = re.search(r'_LOD(\d+)', f.name)
            info['lod'] = int(m.group(1)) if m else 0
            lods.append(info)
            if i == 0:
                b0, b1 = (pos.min(0), pos.max(0)) if len(pos) else (np.zeros(3), np.zeros(3))
            low = (pos, idx)
        pos, idx = low
        with open(out / (d.name + '.bin'), 'wb') as fp:
            fp.write(struct.pack('<4sII', b'PWG1', len(pos), idx.size))
            fp.write(pos.tobytes())
            fp.write(idx.tobytes())
        return d.name, dict(lods=lods, bmin=[float(x) for x in b0], bmax=[float(x) for x in b1])
    except Exception as e:  # keep the batch going; the model is reported as unexported
        return d.name, dict(error=str(e))


def folder_key(name):
    """Greyhound writes 'splm/p9_x' to a folder called 'splm_p9_x'."""
    return name.replace('/', '_')


NATIVE_JOBS = 16   # threads inside one Greyhound process when this build has --jobs (otherwise several processes are used)


def _export_batch(args):
    """One worker: export a batch through its own Greyhound process, convert it, delete the CAST. Returns (names, entries, failed).

    No --model-batch-root: Greyhound's batch layout ignores --no-model-images and writes every texture as PNG, which
    this tool must never do. The normal export path honours the flag and writes only the CAST meshes.
    """
    cache_work, chunk, wid, meshes, keep_root = args
    exp = Path(cache_work) / f'gh_models_w{wid}'
    nf = Path(cache_work) / f'_batch_names_w{wid}.json'
    nf.write_text(json.dumps(chunk))
    code, out, err = gh.export_models(nf, None, exp, jobs=NATIVE_JOBS)
    xm = exp / 'black_ops_cw' / 'xmodels'
    entries, failed, not_loaded = {}, [], []
    attached = 'attaching to a supported game' in (err or '') or code in (0, 3, 4)   # Greyhound reached the game; a model it did not write is simply not resident
    from .prefabnames import short_of
    for n in chunk:
        # a baked prefab is asked for by its full name (*x.map_<id>_16); Greyhound writes it to a folder of the short name x, the name the
        # placements use: the catalog keeps it under that name (prefabnames.py)
        key = folder_key(short_of(n) or n)
        d = xm / key
        if not d.is_dir():
            (not_loaded if attached else failed).append(short_of(n) or n)
            continue
        _, v = convert_dir((d, meshes))
        if v and 'lods' in v:
            entries[key] = v
        else:
            failed.append(short_of(n) or n)
        if keep_root:
            keep_root.mkdir(parents=True, exist_ok=True)
            shutil.move(str(d), str(keep_root / d.name))
    shutil.rmtree(exp, ignore_errors=True)
    return chunk, entries, failed, not_loaded


def export_and_convert(ctx, names, batch=60, workers=3, keep_source=False, label='models'):
    """Export + convert `names` (skipping ones already in the catalog). Returns (catalog, failed_names).

    Greyhound spends about 6 s attaching to the game per call and exports one model at a time, so several Greyhound
    processes run side by side (read-only on the game), each converting its own batch as soon as it is exported.
    """
    from concurrent.futures import ThreadPoolExecutor, as_completed
    if gh.native_jobs():   # one attach and N threads per process: big batches, two processes so conversion of one overlaps the export of the next
        batch, workers = max(batch, 300), 1
    cache = ctx.cache
    meshes = cache.viewer / 'meshes'
    meshes.mkdir(parents=True, exist_ok=True)
    cat_path = cache.source / 'catalog.json'
    cat = json.loads(cat_path.read_text()) if cat_path.exists() else {}
    todo = [n for n in names if not (folder_key(n) in cat and cat[folder_key(n)] and 'lods' in cat[folder_key(n)] and (meshes / (folder_key(n) + '.bin')).exists())]
    from .library import Library   # models shared between maps are exported once
    lib = Library()
    seeded = lib.seed() if any(not lib.has(folder_key(n)) for n in todo) else 0   # only scan the other maps when something is missing
    got = lib.fetch([folder_key(n) for n in todo], meshes)
    if got:
        cat.update(got)
        cat_path.parent.mkdir(parents=True, exist_ok=True)
        cat_path.write_text(json.dumps(cat))
        todo = [n for n in todo if folder_key(n) not in got]
    ctx.lib_hits = getattr(ctx, 'lib_hits', 0) + len(got)
    ctx.log(f'model library: {len(got)} of {len(got) + len(todo)} models already known' + (f' (library seeded with {seeded} from existing maps)' if seeded else '') + f'; {len(todo)} to export')
    if todo:          # placed names that are baked prefabs: asked for by the model the game really holds (*x.map_<id>_16), on every map
        from . import prefabnames
        listed = []
        try:
            # the whole list, filtered here: Greyhound's --glob matches no name that starts with '*' (checked on mp_sm_amsterdam)
            code_l, out_l, _ = gh.run(['assets', 'list', '--type', 'model', '--bo4-name-database', gh.NAME_DB, '--json'], timeout=900)
            listed = [a.get('name') for a in gh.json_result(out_l).get('assets', []) if '.map_' in (a.get('name') or '')]
        except Exception as e:          # noqa: BLE001 - the names database still resolves them
            ctx.log(f'baked prefab models: the game\'s list could not be read ({type(e).__name__}: {e}); the names database is used')
        baked = prefabnames.resolve(todo, listed)
        if baked:
            todo = [x for n in todo for x in (baked.get(n) or [n])]
            ctx.log(f'{len(baked)} placed names are baked prefabs (Radiant prefabs the game keeps as one model *<name>.map_<id>_16): asked for by that model: '
                    + ', '.join(f'{s} = {v[0]}' for s, v in list(baked.items())[:12]))
    failed, not_loaded = [], []
    total = len(todo)
    ctx.progress(0, total, f'Preparing {total} {label} (one-time, no textures)...')
    keep_root = cache.source / 'models_cast' if keep_source else None
    cache.work.mkdir(parents=True, exist_ok=True)
    chunks = [todo[i:i + batch] for i in range(0, total, batch)]
    done = 0
    paused = False
    with ThreadPoolExecutor(max_workers=workers) as ex:
        def work(args):   # a batch that has not started when Pause is pressed is skipped
            return None if ctx.pause_requested() else _export_batch(args)
        futs = [ex.submit(work, (str(cache.work), ch, i, meshes, keep_root)) for i, ch in enumerate(chunks)]
        for f in as_completed(futs):
            if f.cancelled():
                continue
            res = f.result()
            if res is None:
                paused = True
                continue
            chunk, entries, bad, nl = res
            not_loaded += nl
            cat.update(entries)
            lib.add(entries, meshes)
            failed += bad
            done += len(chunk)
            cat_path.parent.mkdir(parents=True, exist_ok=True)
            cat_path.write_text(json.dumps(cat))
            ctx.progress(done, total, f'Preparing {label} {done}/{total} (one-time, no textures)...')
            if ctx.pause_requested():   # everything finished so far is already saved in the catalog; drop the batches not started yet
                if not paused:
                    ctx.log(f'pause requested: {done} of {total} models saved so far, the rest will continue on resume')
                paused = True
    lib.save()
    if paused:
        from .pipeline import Paused
        raise Paused()
    ctx.models_not_loaded = sorted(set(not_loaded))   # in the placements but not in the game's memory: looked for in the game's files below
    if ctx.models_not_loaded:
        from . import gamefiles          # is it in the game at all? the same answer on every run (the game's files), game running or not
        g = gamefiles.check(ctx.models_not_loaded)
        nig = g.get('not_in_game') or []
        loadable = [n for n in ctx.models_not_loaded if n not in nig]
        ctx.models_not_in_game = sorted(set(getattr(ctx, 'models_not_in_game', []) or []) | set(nig))
        try:          # kept with the map: the viewer and the Black Ops 3 export say "not in the game" for these, not "missing"
            f = cache.source / 'models_not_in_game.json'
            old = json.loads(f.read_text(encoding='utf8')) if f.is_file() else {}
            keep = sorted(set(old.get('models') or []) | set(nig)) if g.get('checked') else sorted(old.get('models') or [])
            f.write_text(json.dumps(dict(models=keep, zones_checked=g.get('zones'), checked=bool(g.get('checked')), why=g.get('why', '')), indent=1), encoding='utf8')
        except (OSError, ValueError):
            pass
        if not g.get('checked'):
            ctx.log(f'!! {len(ctx.models_not_loaded)} models are not loaded in the game right now; whether they are in the game files at all was NOT checked ({g.get("why")}): ' + ', '.join(ctx.models_not_loaded[:60]))
        else:
            if nig:
                ctx.log(f'{len(nig)} models the map places are in NO zone of the game installed here ({g["zones"]} zones looked at): Cold War ships no model for them, so the game draws nothing there either. '
                        'They are not missing and no retry can bring them: ' + ', '.join(nig[:60]))
            if loadable:
                ctx.log(f'!! {len(loadable)} models are in the game files but were not loaded in the game right now; the Black Ops 3 export takes them from the files (offline route), '
                        'or prepare again after going near them in the game: ' + ', '.join(f'{n} ({", ".join(g["in_zones"].get(n, [])[:3])})' for n in loadable[:60]))
    return cat, sorted(set(failed))
