r"""mapkit.py doctor: what the Map Kit needs and whether this PC has it (2026-12-21). Greyhound's plug-in card runs it (Check): the rows go into
<plugin data>\doctor.json (schema greyhound-plugin-doctor-v1) and onto the screen; the exit code is 0 also when rows fail (the rows say it).
Small checks only: the game is not read, nothing is unpacked, no window is opened (the offline setup's own check, --check, is run when the
offline tools are already unpacked)."""
import subprocess
import sys

from .siblings import ROOT, finish, file_rows, module_rows, plugin_dir, row, sibling_rows

REZIP = 'Unpack the Greyhound release zip again: the Map Kit folder is incomplete'
BINFIX = ('Release zip: extract the whole zip again. GitHub clone: run tools\\fetch_plugin_bins.ps1 (or build it: %s)')
FX_BUILD = 'not from source: fx_src\\cw_fx_export.cs is an older version (no beams, no script effects); the decoder and its two DLLs come from the zip / fetch script'
PREPARE = 'Map export page > "Prepare Cold War maps for offline use" (mapkit.py offline)'


def _try(name, fn, fix, optional=False):
    try:
        return fn()
    except Exception as e:          # noqa: BLE001 - a check that cannot run is a row, never a traceback
        return row(name, False, 'the check could not run (%s: %s)' % (type(e).__name__, e), fix, optional)


def _viewer():
    c = [ROOT / 'bin' / 'cw_view.exe', ROOT / 'cw_view' / 'target' / 'release' / 'cw_view.exe']
    p = next((x for x in c if x.is_file()), None)
    return row('bin/cw_view.exe', p is not None, 'the native viewer' + ('' if p else ': missing (%s)' % c[0]),
               BINFIX % 'cd plugins\\cold-war-mapkit\\cw_view; cargo build --release', optional=True)


def _greyhound():
    from . import common
    return row('Greyhound.exe', common.GREYHOUND_FOUND, str(common.GREYHOUND) if common.GREYHOUND_FOUND else common.GREYHOUND_MISSING,
               'Run the Map Kit through Greyhound (it sets GREYHOUND_EXE), or keep it in <Greyhound folder>\\plugins')


def _names():
    from . import common
    ok = common.echo000_ready()
    return row('name database echo000', ok, 'installed' if ok else 'not installed: Greyhound\'s own (smaller) name tables are used',
               'Map export page: install the echo000 name database when the export window offers it', optional=True)


def _bo3():
    from . import bo3map
    b = bo3map.bo3_folder()
    return row('Black Ops III folder', b is not None, str(b) if b else 'not found',
               'Choose your Black Ops III folder in Greyhound (Settings, "Black Ops III folder")')


def _bo4_reader():
    b4 = plugin_dir('bo4-offline-export')
    dll = b4 / 'bin' / 'bo4_reader.dll' if b4 is not None else None
    ok = dll is not None and dll.is_file()
    return row('bo4_reader.dll', ok, 'the game package reader of the offline export: ' + (str(dll) if ok else 'missing (%s)' % (dll or 'no bo4-offline-export plug-in')),
               BINFIX % 'not buildable: binary only' + ' (the bo4-offline-export plug-in must also be in the plugins folder)', optional=True)


def _offline():
    from . import offline
    _f, lp = offline.local_paths()
    tk = lp.get('cw_toolkit')
    if not (tk and offline.is_toolkit(tk)):
        return row('offline side (Cold War\'s own files)', False, 'not set up on this PC (only for the offline export and the game-file steps)', PREPARE, True)
    try:
        r = subprocess.run([sys.executable, '-u', 'export_map.py', '--check'], cwd=str(tk), capture_output=True, text=True, errors='replace', timeout=180,
                           stdin=subprocess.DEVNULL)
        lines = [l.strip() for l in (r.stdout or '').splitlines() if l.strip()]
        verdict, code = (lines[-1] if lines else 'no answer'), r.returncode
    except (OSError, subprocess.TimeoutExpired) as e:
        verdict, code = '%s: %s' % (type(e).__name__, e), 1
    return row('offline side (Cold War\'s own files)', code == 0, 'toolkit %s: %s' % (tk, verdict[:300]), PREPARE + ': it says what is missing', True)


def main():
    rows = module_rows([('meshoptimizer', "the viewer's distance tiers")])
    rows += sibling_rows()
    rows += file_rows([('offline_toolkit.zip', 'the offline map toolkit'), ('offline_toolkit.json', 'its version'),
                       ('vendor/cw_terrain_surfaces.py', 'the reader of the running game')], REZIP)
    rows += file_rows([('bin/fx/cw_fx_export.exe', 'the effect decoder')], BINFIX % FX_BUILD)
    rows += file_rows([('bin/fx/HydraX.Library.dll', 'the effect decoder\'s library'), ('bin/fx/PhilLibX.dll', 'the effect decoder\'s library')],
                      BINFIX % 'not buildable here: third-party DLL, only from the release zip')
    rows.append(_try('bin/cw_view.exe', _viewer, REZIP, optional=True))
    rows.append(_try('Greyhound.exe', _greyhound, 'Run the Map Kit through Greyhound'))
    rows.append(_try('name database echo000', _names, '', optional=True))
    rows.append(_try('Black Ops III folder', _bo3, 'Choose your Black Ops III folder in Greyhound (Settings, "Black Ops III folder")'))
    rows.append(_try('bo4_reader.dll', _bo4_reader, '', optional=True))
    rows.append(_try('offline side (Cold War\'s own files)', _offline, PREPARE, optional=True))
    return finish(rows)
