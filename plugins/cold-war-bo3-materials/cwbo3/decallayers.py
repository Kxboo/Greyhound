r"""The decal layer of each decal material, from Cold War's own files: written as BO3's layerSortDecal.

Cold War keeps a decal layer 1..22 in the material record (patched zone record + 0x19; 0 on every material that is not a decal: shared_mats\patched_surface.json
2026-11-25, 80,080 decal rows all 1..22, 268,808 of 269,642 other rows 0). BO3 has the same 22 layers, by name, in the GDT field layerSortDecal
(deffiles\material.awi, decalSortEntries, top to bottom): layer n = entry n - 1 of DECAL_SORT. Greyhound's material text does not carry the layer, so the
offline reader reads it (cw_offline_probe\cw_decal_layers.py), once per convert.run, for the decal materials only.
NOT yet confirmed in game: that Cold War draws layer 1 on top. The vault world's surface list is sorted by sort group (all decals group 6) but not by
layer within the decals (scratchpad decals_live\order.py, 2026-11-28); BO3's own list puts Debris on top, so the layer is written in BO3's order.

Needs the offline side (CWBO3_CW_PROBE or "cw_probe" in tools/local_paths.json, like gamepictures.py). CWBO3_NO_GAME_FILES=1 turns it off.
It never stops the export: a layer that cannot be read is not written (BO3 then uses its default) and is counted in the line it says.
"""
import json
import os
import subprocess
import sys
from pathlib import Path

from .gamepictures import probe_folder

# deffiles\material.awi decalSortEntries, in its order (checked 2026-11-28: 22 entries, "Debris (top)" first, "Asphalt (bottom)" last)
DECAL_SORT = ('Debris (top)', 'Damage - New', 'Paper', 'Water', 'Snow', 'Ice', 'Foliage', 'Grass', 'Mud', 'Sand', 'Gravel', 'Dirt', 'Signage - New', 'Carpet',
              'Grunge', 'Damage - Old', 'Signage - Old', 'Plaster', 'Concrete', 'Brick', 'Rock', 'Asphalt (bottom)')


def sort_name(layer):
    """BO3's layerSortDecal value of a Cold War decal layer, or None when the layer is not 1..22"""
    return DECAL_SORT[layer - 1] if isinstance(layer, int) and 1 <= layer <= len(DECAL_SORT) else None


def fetch(names, work):
    """names: Cold War material names (with their folder prefix). -> ({name: layer 1..22}, {name: why not}, one line about it)"""
    names = sorted({n for n in names if n})
    if not names:
        return {}, {}, ''
    if os.environ.get('CWBO3_NO_GAME_FILES') == '1':
        why = 'not read from the game files (CWBO3_NO_GAME_FILES=1)'
        return {}, {n: why for n in names}, '!! decal layer (layerSortDecal) NOT written on %d decal materials: %s' % (len(names), why)
    probe = probe_folder()
    if probe is None or not (probe / 'cw_decal_layers.py').is_file():
        why = 'the offline reader is not set up on this install (or is older than this step)'
        return {}, {n: why for n in names}, '!! decal layer (layerSortDecal) NOT written on %d decal materials: %s' % (len(names), why)
    # (2026-12-08, the standard "anything that requires a prepare") a decal material held only by a zone this PC has not prepared: prepared now
    from . import zones as _zones
    _zones.prepare_holders('material', names, 'decal layers from the game files', print)
    work = Path(work)
    work.mkdir(parents=True, exist_ok=True)
    nf = work / '_decal_names.json'
    nf.write_text(json.dumps(names), encoding='utf8')
    from . import trace
    trace.begin('reading the decal layer of %d decal materials from the game files' % len(names), 'decallayers.fetch (cw_decal_layers.py)')
    try:
        r = subprocess.run([sys.executable, '-I', str(probe / 'cw_decal_layers.py'), str(nf)], cwd=str(probe), capture_output=True, text=True, errors='replace')
    except OSError as e:
        r = None
        tail = '%s: %s' % (type(e).__name__, e)
    finally:
        trace.end()
    last = next((ln for ln in reversed((r.stdout or '').splitlines()) if ln.startswith('{')), '') if r is not None else ''
    try:
        d = json.loads(last)
    except ValueError:
        if r is not None:
            tail = ' | '.join(((r.stdout or '') + (r.stderr or '')).strip().splitlines()[-2:])[:300]
        why = 'the offline reader stopped (%s)' % tail
        return {}, {n: why for n in names}, '!! decal layer (layerSortDecal) NOT written on %d decal materials: %s' % (len(names), why)
    got, why = {}, dict(d.get('failed') or {})
    for n, v in (d.get('layers') or {}).items():
        if sort_name(v):
            got[n] = v
        else:          # 0 (the record says: not a decal) or out of range: nothing to write
            why[n] = 'the material record holds layer %s (not 1..22)' % v
    line = 'decal layer (layerSortDecal) from the game files: %d of %d decal materials (%s s)%s' % (
        len(got), len(names), d.get('seconds'), '; !! %d NOT written (BO3 default layer): %s' % (len(why), ', '.join(sorted(why)[:6]) + (' ...' if len(why) > 6 else '')) if why else '')
    return got, why, line
