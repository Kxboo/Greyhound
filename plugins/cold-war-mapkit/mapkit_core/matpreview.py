"""Material previews for the viewer ("Show materials" on a clicked model).

One model's mesh with its texture coordinates and its small colour pictures, read from the RUNNING GAME by Greyhound's own preview reader
(the one behind the model preview in Greyhound's window): nothing is exported and no full-size picture is written. The result is one small
file per model, <map cache>/material_preview/<model>.ghprev, so a model that was read once shows again at once, also without the game.
Clearing them is one call (clear), and they go with the map when the map's cache is cleared.

    get(map_id, name)   -> {ok, file, cached, ...} or {ok: False, reason}
    info(map_id)        -> {files, bytes}
    clear(map_id)       -> {files, bytes} that were removed
"""
import hashlib
import re
import shutil
import time

from . import gh
from .cache import MapCache
from .common import NAME_DB

FOLDER = 'material_preview'
MAX_TEXTURE = 512          # longest side of a preview picture: enough to recognise a material, a fraction of the full picture


def folder(map_id):
    return MapCache(map_id).dir / FOLDER


def file_of(map_id, name):
    safe = re.sub(r'[^A-Za-z0-9_.-]+', '_', name)[:100]
    if safe != name:          # two names must never share a file
        safe += '_' + hashlib.sha1(name.encode('utf8', 'replace')).hexdigest()[:8]
    return folder(map_id) / (safe + '.ghprev')


def info(map_id):
    d = folder(map_id)
    files = [f for f in d.glob('*.ghprev')] if d.is_dir() else []
    return dict(files=len(files), bytes=sum(f.stat().st_size for f in files), folder=str(d))


def clear(map_id):
    before = info(map_id)
    d = folder(map_id)
    if d.is_dir():
        shutil.rmtree(d, ignore_errors=True)
    return dict(removed_files=before['files'], removed_bytes=before['bytes'], **{k: v for k, v in info(map_id).items()})


def get(map_id, name, max_texture=MAX_TEXTURE, game_status=None, busy=None):
    """The preview file of one model. game_status(): the server's "which map is the game on" (asked only when the file is not there yet);
    busy(): a reason when an export or a prepare is using the game right now, else None."""
    if not map_id.replace('_', '').isalnum() or not MapCache(map_id).exists():
        return dict(ok=False, reason='unknown map')
    name = (name or '').strip()
    if not name or len(name) > 300 or any(c in name for c in '"\r\n'):
        return dict(ok=False, reason='no model name')
    f = file_of(map_id, name)
    if f.is_file() and f.stat().st_size > 24:
        return dict(ok=True, file=str(f), cached=True, bytes=f.stat().st_size, kept=info(map_id))
    why = busy() if busy else None
    if why:
        return dict(ok=False, reason=why)
    s = game_status() if game_status else {}
    if not s.get('game_running'):
        return dict(ok=False, reason='Cold War is not running with a map loaded. The materials of a model are read from the running game the first time '
                                     '(this model was not read before, so there is nothing kept to show).')
    if s.get('map_id') != map_id:
        return dict(ok=False, reason='The game is on another map (%s). Load the map this viewer shows, then try again.' % (s.get('label') or s.get('map_id')))
    f.parent.mkdir(parents=True, exist_ok=True)
    max_texture = max(16, min(2048, int(max_texture or MAX_TEXTURE)))
    t = time.time()
    try:
        code, out, err = gh.run(['assets', 'preview', '--type', 'model', '--name', name, '--out', str(f), '--max-texture', str(max_texture),
                                 '--bo4-name-database', NAME_DB, '--json'], timeout=240)
    except gh.GreyhoundError as e:
        return dict(ok=False, reason=str(e))
    except Exception as e:          # noqa: BLE001 - a time-out or a start failure is told to the user as it is
        return dict(ok=False, reason='Greyhound did not answer (%s: %s)' % (type(e).__name__, e))
    j = gh.json_result(out)
    if code != 0 or not f.is_file():
        said = j.get('error') or (err or out or '').strip()[-300:] or 'no reason given (exit %s)' % code
        if 'unknown' in said.lower() and '--out' in said:
            said = 'this Greyhound is older than the Map Kit and cannot write material previews: update Greyhound.exe'
        return dict(ok=False, reason='Greyhound could not read this model from the game: %s' % said)
    p = j.get('preview') or {}
    return dict(ok=True, file=str(f), cached=False, bytes=f.stat().st_size, seconds=round(time.time() - t, 1), read_ms=j.get('duration_ms'),
                missing_textures=p.get('missingTextures'), kept=info(map_id))
