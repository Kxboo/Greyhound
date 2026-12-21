r"""Pictures the running game did not give, taken from Cold War's own files instead.

Greyhound can only export a picture the game has streamed in. One it has not loaded yet comes back as "image_data_unavailable" (it writes
<material>_images_failed.txt) and the material used to lose that picture: mp_sm_amsterdam 2026-11-27, 145 pictures over models, world and
splines (gloss, occlusion, reveal masks...). The offline reader decodes the same picture from the game's packages by its name
(cw_offline_probe\cw_pictures.py), in the same raw form Greyhound writes (checked on 4 pictures: largest difference 1 of 255), so the
converter treats it exactly like an exported one.

Needs the offline side to be set up (the reader folder: CWBO3_CW_PROBE or "cw_probe" in tools/local_paths.json; the map's zones prepared).
CWBO3_NO_GAME_FILES=1 turns it off (the pure live reference). Every picture it could not get is said, never only kept in a file.
"""
import json
import os
import subprocess
import sys
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]


def probe_folder():
    from .siblings import offline_paths          # what the Map Kit's offline setup wrote down
    v = os.environ.get('CWBO3_CW_PROBE') or offline_paths().get('cw_probe')
    return Path(v) if v and (Path(v) / 'cw_pictures.py').is_file() else None


def materials(names, out, say=print):
    """materials the running game did not give at all (no text): written from the game files in Greyhound's layout (<out>/<material>/<material>.txt
    and its pictures; cw_offline_probe/cw_world_materials.py) -> (folder for convert.run or None, one line about it)"""
    names = sorted({n.split('/', 1)[-1] for n in names if n})
    if not names:
        return None, ''
    if os.environ.get('CWBO3_NO_GAME_FILES') == '1':
        return None, '!! %d materials the game did not give are left out (CWBO3_NO_GAME_FILES=1): %s' % (len(names), ', '.join(names[:6]))
    probe = probe_folder()
    if probe is None or not (probe / 'cw_world_materials.py').is_file():
        return None, '!! %d materials the game did not give could NOT be taken from the game files: the offline reader is not set up on this install' % len(names)
    # (2026-12-10, a user's export: "mc/rope ... in no prepared zone") the same standard as pictures: a material held only by a zone this PC
    # has not prepared (Cold War's rope material: mp_apocalypse / cp_nam_prisoner) gets that zone prepared now. The index keys are 'mc/<name>'
    from . import zones as _zones
    _zones.prepare_holders('material', ['mc/' + x for x in names], 'materials from the game files', say)
    out = Path(out)
    w = out / '_names'
    w.mkdir(parents=True, exist_ok=True)
    (w / 'world.json').write_text(json.dumps(dict(map='', materials=names)), encoding='utf8')
    from . import trace
    trace.begin('taking %d materials the game did not give from the game files' % len(names), 'gamepictures.materials (cw_world_materials.py)')
    try:
        r = subprocess.run([sys.executable, '-I', str(probe / 'cw_world_materials.py'), str(w), str(out / 'materials')], cwd=str(probe),
                           capture_output=True, text=True, errors='replace')
    finally:
        trace.end()
    try:
        d = json.loads((out / 'materials' / 'world_materials.json').read_text(encoding='utf8'))
    except (OSError, ValueError):
        tail = ' | '.join(((r.stdout or '') + (r.stderr or '')).strip().splitlines()[-2:])[:300]
        return None, '!! the materials could not be taken from the game files: the reader stopped (%s)' % tail
    gone = [x['what'][len('material '):] for x in d.get('not_exportable_yet') or [] if x.get('what', '').startswith('material ')]
    line = '%d of %d materials the game did not give were taken from the game files%s' % (
        d.get('written', 0), len(names), '; !! %d are in no prepared zone either (their surfaces show the default material): %s' % (len(gone), ', '.join(gone[:6]) + (' ...' if len(gone) > 6 else '')) if gone else '')
    return (out / 'materials') if d.get('written') else None, line


def fetch(names, out, say=print):
    """names: pictures no exported file was found for. -> ({name: png path}, {name: why not}, one line about it)"""
    names = sorted({n for n in names if n and not n.startswith('$')})
    if not names:
        return {}, {}, ''
    if os.environ.get('CWBO3_NO_GAME_FILES') == '1':
        return {}, {n: 'not taken from the game files (CWBO3_NO_GAME_FILES=1)' for n in names}, ''
    probe = probe_folder()
    if probe is None:
        why = ('the offline reader is not set up on this install (or is older than this step): "Prepare Cold War maps for offline use", or '
               'the export window\'s game-files setup, makes it')
        return {}, {n: why for n in names}, '!! %d pictures the game did not give could NOT be taken from the game files: %s' % (len(names), why)
    # (2026-12-08, the standard "anything that requires a prepare") a picture held only by a zone this PC has not prepared (a fresh PC has the
    # map's own zone and the shared zones): the shipped index names that zone and it is prepared now (zones.prepare_holders)
    from . import zones as _zones
    _zones.prepare_holders('image', names, 'pictures from the game files', say)
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    nf = out / '_names.json'
    nf.write_text(json.dumps(names), encoding='utf8')
    from . import trace
    trace.begin('taking %d pictures the game did not give from the game files' % len(names), 'gamepictures.fetch (cw_pictures.py)')
    try:
        r = subprocess.run([sys.executable, '-I', str(probe / 'cw_pictures.py'), str(out), str(nf)], cwd=str(probe), capture_output=True, text=True, errors='replace')
    finally:
        trace.end()
    last = next((ln for ln in reversed((r.stdout or '').splitlines()) if ln.startswith('{')), '')
    try:
        d = json.loads(last)
    except ValueError:
        tail = ' | '.join(((r.stdout or '') + (r.stderr or '')).strip().splitlines()[-2:])[:300]
        return {}, {n: 'the offline reader stopped: ' + tail for n in names}, '!! the pictures could not be taken from the game files: the reader stopped (%s)' % tail
    written = d.get('written') or {}
    # When the installed files hold only the small mip the game keeps inside its zone (Cold War streams the real one when it is needed), that
    # stand-in is used when it is at least HALF the real size: measured on mp_sm_amsterdam 2026-11-27, all 76 such pictures were exactly half
    # (the real ones are small decals, 64 x 64 screws, welds, plate digits), so half size beats an empty slot. A smaller one is not used, and said.
    import re as _re

    def too_small(v):
        m = _re.search(r'mip 0 of (\d+)', v)
        return 'no larger mip is on this PC' in v and (m is None or int(m.group(1)) > 1)
    tiny = {n for n, v in written.items() if too_small(v)}
    half = sum(1 for n, v in written.items() if 'no larger mip is on this PC' in v and n not in tiny)
    got = {n: str(out / (n + '.png')) for n in written if n not in tiny and (out / (n + '.png')).is_file()}
    smaller = sum(1 for n, v in written.items() if n in got and 'full size' not in v)
    why = {n: 'not in the game files on this PC either (%s)' % w for n, w in (d.get('failed') or {}).items()}
    why.update({n: 'only the game\'s tiny stand-in (%s) is on this PC: the real picture is streamed by the game when needed, not installed; not used' % written[n].split(',')[0]
                for n in tiny})
    line = '%d of %d pictures the game did not give were taken from the game files (%s s)%s%s' % (
        len(got), len(names), d.get('seconds'), '; %d of them at HALF size (the real one is streamed by the game, not installed; walk past it in game before exporting to get it full size)' % smaller if smaller else '',
        '; !! %d NOT usable (%d only a stand-in smaller than half size on this PC): %s' % (
            len(why), len(tiny), ', '.join(sorted(why)[:6]) + (' ...' if len(why) > 6 else '')) if why else '')
    if smaller:          # the list, so it can be looked at (the work folder goes away at the end)
        say('   at half size: ' + ', '.join(sorted(n for n in got if 'full size' not in written[n])))
    return got, why, line
