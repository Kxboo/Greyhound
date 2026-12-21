r"""cw_bo3.py doctor: what this plug-in needs and whether this PC has it (2026-12-21). Greyhound's plug-in card runs it (Check): the rows go into
<plugin data>\doctor.json (schema greyhound-plugin-doctor-v1) and onto the screen; the exit code is 0 also when rows fail (the rows say it).
Only small checks: nothing is exported, installed or written except doctor.json."""
import sys

from .siblings import ROOT, finish, file_rows, module_rows, row, sibling_rows

REZIP = 'Unpack the Greyhound release zip again: this plug-in folder is incomplete'
BINFIX = ('Release zip: extract the whole zip again. GitHub clone: run tools\\fetch_plugin_bins.ps1 (or build it: %s)')


def _try(name, fn, fix, optional=False):
    try:
        return fn()
    except Exception as e:          # noqa: BLE001 - a check that cannot run is a row, never a traceback
        return row(name, False, 'the check could not run (%s: %s)' % (type(e).__name__, e), fix, optional)


def _lz4():
    v = ROOT / 'vendor'
    if str(v) not in sys.path:
        sys.path.append(str(v))
    import lz4.block  # noqa: F401
    return row('lz4 (vendor\\lz4)', True, 'imports (%s)' % lz4.block.__file__)


def _bo3():
    from . import templates
    b = templates.bo3_folder()
    return row('Black Ops III folder', b is not None, str(b) if b else 'not found (with the Mod Tools: rex\\templates)',
               'Choose your Black Ops III folder in Greyhound (Settings, "Black Ops III folder"); the Mod Tools must be installed')


def _offline():
    from . import zones
    p, t = zones.probe(), zones.toolkit()
    ok = p is not None and t is not None
    return row('offline side (Cold War\'s own files)', ok, ('reader %s, toolkit %s' % (p, t)) if ok else
               'the offline map toolkit is not set up on this install (only for the steps that read the game files)',
               'Map export page > "Prepare Cold War maps for offline use" (it needs the Cold War Map Kit plug-in)', optional=True)


def _greyhound():
    from . import live
    g = live.find_greyhound()
    return row('Greyhound.exe', g is not None, str(g) if g else 'not found (GREYHOUND_EXE is not set)',
               'Run this plug-in through Greyhound (Greyhound.exe plugin run cold-war-bo3-materials ...)', optional=True)


def main():
    rows = module_rows()
    rows.append(_try('lz4 (vendor\\lz4)', _lz4, REZIP))
    rows += sibling_rows()
    rows += file_rows([('rules/cw_bo3_rules.json.gz', 'the material rules'), ('rules/cw_material_db.json.xz', 'the material database'),
                       ('rules/cw_asset_zones.json.xz', 'which zone holds which asset'), ('rules/bo3_stock_material_names.json', 'Black Ops III\'s own materials'),
                       ('rules/cw_sound_alias_zones.json.xz', 'the sound tables'), ('rules/cw_group_names.json', 'checked light group names'),
                       ('vendor/cw_opus/cw_opus.dll', 'the sound decoder'), ('bo3_techsets', 'the custom material types'),
                       ('collision_injector/backend.py', 'the collision injector')], REZIP)
    # terrain lift is off by default: both programs are optional. Build: Visual Studio C++ tools (cl.exe), harness_src\\build.ps1
    for rel, what, how in (('cwbo3/terrain_shader/bin/cw_terrain_bake.exe', 'the terrain lift baker (terrain lift is off by default)',
                           'cwbo3\\terrain_shader\\harness_src\\build.ps1, needs Visual Studio C++ tools'),
                          ('cwbo3/terrain_shader/bin/cw_terrain_harness.exe', 'the terrain lift test harness',
                           'not buildable: no source in this repo, only from the zip')):
        r = file_rows([(rel, what)], BINFIX % how)[0]
        r['optional'] = True
        rows.append(r)
    rows.append(_try('Black Ops III folder', _bo3, 'Choose your Black Ops III folder in Greyhound (Settings, "Black Ops III folder")'))
    rows.append(_try('offline side (Cold War\'s own files)', _offline, 'Map export page > "Prepare Cold War maps for offline use"', optional=True))
    rows.append(_try('Greyhound.exe', _greyhound, 'Run this plug-in through Greyhound', optional=True))
    return finish(rows)
