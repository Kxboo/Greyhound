"""Placements step: Greyhound `placements`, then keep only the compact data the viewer needs.

Kept in <cache>/source/ : instances.json (model name table + one short row per placement), spline_models.json,
fx / light / probe positions and the vehicle-assembly entity list. The 100 MB raw JSON and everything else Greyhound
writes next to it is deleted when this step finishes.
"""
import glob
import json
import os
import shutil
from pathlib import Path

from . import gh
from .common import read_json, write_json

KINDS = (('static_models', 'static'), ('non_static_models', 'entity'), ('dynamic_models', 'dynamic'))


def latest_run(root):
    runs = sorted(Path(root).glob('black_ops_cw/placements/run_*'), key=lambda p: p.stat().st_mtime)
    return runs[-1] if runs else None


def usable_name(r):
    n = r.get('Name')
    if not n or n.startswith('splm_'):
        return None
    return n if (r.get('NameResolved') or str(n).startswith('xmodel_')) else None


def run(ctx):
    c = ctx.cache
    work = c.work / 'gh_place'
    ctx.progress(0, 1, 'Reading placements from the game...')
    code, out, err = gh.placements(work, non_static=True)
    rd = latest_run(work)
    if rd is None or not (rd / 'static_models.json').exists():
        raise RuntimeError(f'Greyhound placements produced no output (exit {code}). Is the map fully loaded?')
    # exit 4 is Greyhound's PARTIAL export (some district or entity list not confirmed complete): the usual result on big maps, kept.
    # Any other failure, or a read with far fewer placements than the cache had, never replaces a cache that was complete.
    old_inst = c.source / 'instances.json'
    if code not in (0, 4) and old_inst.is_file():
        raise RuntimeError(f'Greyhound placements FAILED (exit {code}): nothing of the cache was replaced (it keeps the last good read). '
                           'Was another Greyhound reading the game at the same time? Read the map again.')
    if code == 4:
        ctx.log('Greyhound called this read PARTIAL (exit 4): %s' % ' '.join((out or '').split())[-300:])
    if old_inst.is_file():
        try:
            n_new = len(json.loads((rd / 'static_models.json').read_text(encoding='utf8')))
            n_old = len((read_json(old_inst, {}) or {}).get('rows', {}).get('static') or [])
        except (OSError, ValueError):
            n_new = n_old = 0
        if n_old and n_new < 0.9 * n_old:
            raise RuntimeError(f'Greyhound read only {n_new} static placements where the cache has {n_old}: nothing was replaced '
                               '(it keeps the last good read). Is the map fully loaded? Read the map again.')
    c.source.mkdir(parents=True, exist_ok=True)
    table, index = [], {}

    def ni(n):
        i = index.get(n)
        if i is None:
            i = index[n] = len(table)
            table.append(n)
        return i

    rows, unresolved = {}, 0
    bounds = {}          # per kind, aligned with rows: the placement's world box as the game stores it [minx, miny, minz, maxx, maxy, maxz] or None
    for fname, kind in KINDS:
        f = rd / (fname + '.json')
        if not f.exists():
            rows[kind] = []
            bounds[kind] = []
            continue
        data = json.loads(f.read_text(encoding='utf8'))
        kr, kb = [], []
        for r in data:
            p, q, s = r.get('Position'), r.get('RotationQuaternion'), r.get('ModelScale') or {'X': 1}
            n = usable_name(r)
            if not p or not q or not n:
                unresolved += 1 if (p and q and not n and not str(r.get('Name', '')).startswith('splm_')) else 0
                continue
            cell = r.get('StreamingCell')   # the game's own stand-in link: an anchor row (a big stand-in model) owns every row of its cell
            kr.append([ni(n), p['X'], p['Y'], p['Z'], q['X'], q['Y'], q['Z'], q['W'], s['X'], -1 if cell is None else int(cell), 1 if r.get('StreamingCellAnchor') else 0])
            lo, hi = r.get('BoundsMin'), r.get('BoundsMax')
            kb.append([round(lo['X'], 2), round(lo['Y'], 2), round(lo['Z'], 2), round(hi['X'], 2), round(hi['Y'], 2), round(hi['Z'], 2)] if lo and hi else None)
        rows[kind] = kr
        bounds[kind] = kb
        del data
    write_json(c.source / 'instances.json', dict(names=table, rows=rows))
    # the world box of every placement, aligned with instances.json rows: lets the export check that a stand-in model it puts in place of
    # another (a vista card's real building) fills the same space
    write_json(c.source / 'placement_bounds.json', bounds)
    # small files the later steps use; reflection_probe_bounds.json = the probes' influence volumes (real box, blend, extra boxes, face shapes,
    # subtract pieces): without it the BO3 probes can only be one box from Cold War's outer edge (2026-11-28)
    for f in ('spline_models.json', 'fx_placements.json', 'light_placements.json', 'reflection_probes.json', 'reflection_probe_bounds.json', 'placement_report.json', 'sun_volumes.json'):
        if (rd / f).exists():
            new, old = rd / f, c.source / f
            try:          # an empty list never replaces a list the cache had (a read that lost the game part-way)
                if old.is_file() and old.stat().st_size > 16 and new.stat().st_size <= 16 and json.loads(new.read_text(encoding='utf8')) in ([], {}):
                    ctx.log('%s came back EMPTY from this read: the one of the last good read is kept' % f)
                    continue
            except (OSError, ValueError):
                pass
            shutil.copy2(new, old)
    ent = c.source / 'entities'
    ent.mkdir(exist_ok=True)
    for sub in ('entitylist', 'triggers'):
        for f in glob.glob(str(rd / 'entities' / sub / 'class_*.json')):
            d = ent / sub
            d.mkdir(exist_ok=True)
            shutil.copy2(f, d / os.path.basename(f))
    counts = {k: len(v) for k, v in rows.items()}
    try:          # the light records as the game stores them and the light groups scripts switch (for the experimental lights export)
        from . import lighting
        counts.update(lighting.capture(ctx, c.source))
    except Exception as e:          # noqa: BLE001 - never stops the placements; said in the step's counts and the log
        counts['lights_note'] = 'the light records were not captured (%s: %s)' % (type(e).__name__, e)
        ctx.log('lighting capture failed: %s: %s' % (type(e).__name__, e))
    try:          # the volume decals of the map as the game stores them (voldecals.py; the BO3 export writes them as misc_volume_decal)
        from . import voldecals
        counts.update(voldecals.capture(ctx, c.source))
    except Exception as e:          # noqa: BLE001 - never stops the placements; said in the step's counts and the log
        counts['volume_decals_note'] = 'THE VOLUME DECALS WERE NOT CAPTURED (%s: %s)' % (type(e).__name__, e)
        ctx.log('volume decal capture FAILED: %s: %s' % (type(e).__name__, e))
    counts['unique_models'] = len(table)
    counts['unresolved_names_skipped'] = unresolved
    shutil.rmtree(work, ignore_errors=True)
    return counts
