"""Thin wrapper around the Greyhound CLI. Only one Greyhound process runs at a time.

Greyhound is the same exe the GUI uses; this module just calls its documented command line:
    superterrain --list-pools        pool table (addresses, sizes) of the running game
    placements                        model / entity / fx / light / probe placements
    assets export --type model ...    models (CAST, no images)
    assets export --type material --material-metadata-only
    assets export --type rawfile ...  pool captures (splines, brushes + collision)
"""
import csv
import json
import subprocess
import threading
import time
from pathlib import Path

from . import ghserve
from .common import GREYHOUND, GREYHOUND_FOUND, GREYHOUND_MISSING, NAME_DB

_LOCK = threading.Lock()
LOGGER = None   # set by the pipeline: callable(text) that appends to the map's export log


class GreyhoundError(RuntimeError):
    pass


def available():
    return GREYHOUND.exists()


def run(args, timeout=3600, stdout_json=False, serial=True):
    """Run Greyhound with args; returns (exit_code, stdout_text, stderr_text)."""
    if not available():
        raise GreyhoundError(f'Greyhound.exe not found at {GREYHOUND} (set GREYHOUND_EXE)' if GREYHOUND_FOUND else GREYHOUND_MISSING)
    t0 = time.time()
    # one Greyhound process for every call of this run (ghserve.py): the game attach and the asset list are made once, not per call.
    # Calls queue for it (one command at a time); a Greyhound without the serve mode runs each call as its own process, as before.
    if serial:
        with _LOCK:
            code, out, err, how = ghserve.run(GREYHOUND, args, timeout)
    else:
        code, out, err, how = ghserve.run(GREYHOUND, args, timeout)
    if LOGGER:
        text = 'greyhound ' + ' '.join(map(str, args)) + f'\n    exit {code} in {time.time() - t0:.1f}s ({how})'
        if code:
            text += '\n    stdout: ' + out.strip()[-300:]
        if err.strip():
            text += '\n    stderr: ' + err.strip()[-300:]
        LOGGER(text)
    return code, out, err


def json_result(stdout):
    i = stdout.find('{')
    if i < 0:
        return {}
    try:
        return json.loads(stdout[i:])
    except Exception:
        return {}


def list_pools(work):
    """Run `superterrain --list-pools` into work/ and return {index: row} from the csv it writes."""
    work = Path(work)
    work.mkdir(parents=True, exist_ok=True)
    code, out, err = run(['superterrain', '--list-pools', '--name-db', NAME_DB, '--export-root', work], timeout=300)
    files = sorted(work.glob('_research_sessions/*/asset_pools.csv'))
    if not files:
        # (2026-12-10, a user's log) Greyhound's own words first: reading superterrain_cli.log in the Greyhound folder failed with
        # "Permission denied" there, and that error hid the real one ("The echo000 BO4/CW name database is not installed")
        said = ((err or '').strip() + '\n' + (out or '').strip()).strip()
        log = GREYHOUND.parent / 'superterrain_cli.log'
        tail = ''
        if not said:
            try:
                tail = log.read_text(errors='replace')[-400:] if log.exists() else ''
            except OSError as e:
                tail = '(%s could not be read: %s)' % (log.name, e)
        raise GreyhoundError('could not list the game pools (Greyhound exit %s; is Cold War running with a map loaded?): %s'
                             % (code, (said or tail or 'no output')[-600:]))
    return {int(r['index'], 16): r for r in csv.DictReader(open(files[-1]))}


_JOBS = None


def native_jobs():
    """Does this Greyhound build have `assets export --jobs N` (models exported on N threads inside one process)?"""
    global _JOBS
    if _JOBS is None:
        try:
            p = subprocess.run([str(GREYHOUND), 'assets', '--help'], capture_output=True, text=True, timeout=30, errors='replace', cwd=str(GREYHOUND.parent))
            _JOBS = '--jobs' in (p.stdout + p.stderr)
        except Exception:
            _JOBS = False
    return _JOBS


def export_models(names_file, batch_root, export_root, images=False, jobs=1):
    """CAST, all LODs. Never pass --model-batch-root: that layout exports every texture even with --no-model-images.

    jobs > 1 uses Greyhound's own thread pool (one process, one game attach) when this build supports it.
    """
    assert batch_root is None, 'batch layout writes images'
    args = ['assets', 'export', '--type', 'model', '--names-file', names_file, '--bo4-name-database', NAME_DB,
            '--model-format', 'cast', '--all-lods', '--vertex-colors', '--export-root', export_root, '--json']          # (2026-12-01) vertex colours: decals fade by vertex alpha
    if not images:
        args.insert(args.index('--json'), '--no-model-images')
    if jobs > 1 and native_jobs():
        args[args.index('--json'):args.index('--json')] = ['--jobs', str(jobs)]
    return run(args, timeout=7200, serial=False)


def export_materials(names_file, export_root):
    return run(['assets', 'export', '--type', 'material', '--names-file', names_file, '--material-metadata-only',
                '--bo4-name-database', NAME_DB, '--export-root', export_root, '--json'], timeout=1800)


def rawfile_capture(pool_name, flags, export_root):
    return run(['assets', 'export', '--type', 'rawfile', '--name', pool_name, *flags, '--bo4-name-database', NAME_DB,
                '--export-root', export_root, '--json'], timeout=1800)


def placements(export_root, non_static=True):
    code, out, err = run(['placements', '--name-db', NAME_DB, '--non-static' if non_static else '--static-only',
                          '--export-root', export_root], timeout=3600)
    return code, out, err
