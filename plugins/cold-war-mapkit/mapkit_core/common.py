"""Shared paths, settings and small helpers for cw_mapkit (the cold-war-mapkit Greyhound plugin).

cw_mapkit runs as a Greyhound plugin (plugins\\cold-war-mapkit). Every path is relative to the plugin folder or comes
from the environment Greyhound sets (GREYHOUND_EXE, GREYHOUND_PLUGIN_DATA) or the CW_* overrides. It drives the
Greyhound CLI, reads the running game the same way Greyhound does (read-only),
and keeps everything it needs for one map in one cache folder that the user can keep or delete.
"""
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]   # the plugin folder (plugins\cold-war-mapkit)
VENDOR = ROOT / 'vendor'
# The folder that contains plugins\: Greyhound's install folder, or the repo root of a source checkout.
HOST_ROOT = ROOT.parent.parent if ROOT.parent.name.lower() == 'plugins' else None
PLUGIN_ID = 'cold-war-mapkit'


def _data_root():
    """Writable data (cache, exports, logs): Greyhound's per-plugin data folder when the host runs us, else the plugin folder.
    (2026-12-21) GREYHOUND_PLUGIN_DATA belongs to the plug-in Greyhound started: when another plug-in imports this code (the materials plug-in
    reads the game through mapkit_core) it is THAT plug-in's folder, so then ours is <GREYHOUND_PLUGIN_DATA_ROOT>\\cold-war-mapkit."""
    d = os.environ.get('GREYHOUND_PLUGIN_DATA')
    if d and os.environ.get('GREYHOUND_PLUGIN_ID', PLUGIN_ID) == PLUGIN_ID:
        return Path(d)
    root = os.environ.get('GREYHOUND_PLUGIN_DATA_ROOT') or (str(Path(d).parent) if d else '')
    return Path(root) / PLUGIN_ID if root else ROOT


DATA_ROOT = _data_root()
SETTINGS_FILE = DATA_ROOT / 'settings.json'


def load_settings():
    try:
        d = json.loads(SETTINGS_FILE.read_text(encoding='utf8'))
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def save_settings(d):
    SETTINGS_FILE.parent.mkdir(parents=True, exist_ok=True)
    SETTINGS_FILE.write_text(json.dumps(d, indent=1), encoding='utf8')


# Where Map Kit keeps what it makes (cache\ and exports\ live inside this one folder). In order:
#   1. the folder the user picked in the launcher (settings.json "folder"),
#   2. a "map_kit" folder inside the export folder chosen in Greyhound (GREYHOUND_EXPORT_ROOT), so it follows that setting,
#   3. the plugin's own data folder.
# CW_MAPKIT_CACHE still overrides the cache folder alone (development).
EXPORT_FOLDER_HOME = Path(os.environ['GREYHOUND_EXPORT_ROOT']) / 'map_kit' if os.environ.get('GREYHOUND_EXPORT_ROOT') else None
_custom = (load_settings().get('folder') or '').strip()
if _custom:
    HOME, HOME_SOURCE = Path(_custom), 'custom'
elif EXPORT_FOLDER_HOME is not None:
    HOME, HOME_SOURCE = EXPORT_FOLDER_HOME, 'export'
else:
    HOME, HOME_SOURCE = DATA_ROOT, 'plugin'
CACHE_ROOT = Path(os.environ.get('CW_MAPKIT_CACHE') or HOME / 'cache')
EXPORT_ROOT = HOME / 'exports'   # Greyhound model exports from the viewer (outside the cache on purpose)


def _find_greyhound():
    """GREYHOUND_EXE, else <install>\\Greyhound.exe next to plugins\\, else a source checkout's Release build."""
    if os.environ.get('GREYHOUND_EXE'):
        return Path(os.environ['GREYHOUND_EXE'])
    if HOST_ROOT is not None and (HOST_ROOT / 'Greyhound.exe').exists():
        return HOST_ROOT / 'Greyhound.exe'
    for a in ROOT.parents:
        exe = a / 'src' / 'WraithXCOD' / 'x64' / 'Release' / 'Greyhound.exe'
        if exe.exists():
            return exe
    return None


_GH = _find_greyhound()
GREYHOUND_FOUND = _GH is not None
# When nothing is found this is a path that does not exist; gh.py / export.py report GREYHOUND_MISSING then.
GREYHOUND = _GH or Path(HOST_ROOT or ROOT) / 'Greyhound.exe'
GREYHOUND_MISSING = ('Greyhound.exe not found: set GREYHOUND_EXE, run this plugin through Greyhound '
                     '(Greyhound.exe plugin run cold-war-mapkit ...), or keep it in <Greyhound folder>\\plugins\\cold-war-mapkit')


def _find_brush_tools():
    if os.environ.get('CW_BRUSH_TOOLS'):
        return Path(os.environ['CW_BRUSH_TOOLS'])
    cands = []
    if HOST_ROOT is not None:
        cands.append(HOST_ROOT / 'tools' / 'cold_war' / 'brushes')   # install folder, or repo root of a source checkout
    cands.append(GREYHOUND.parent / 'tools' / 'cold_war' / 'brushes')
    for c in cands:
        if c.is_dir():
            return c
    return cands[0]


BRUSH_TOOLS = _find_brush_tools()
CAPTURE_TOOLS = Path(os.environ.get('CW_CAPTURE_TOOLS') or VENDOR)   # cw_terrain_surfaces.py (read-only game reader)
PY = os.environ.get('CW_MAPKIT_PYTHON') or sys.executable
SCHEMA = 1
# (2026-12-10, a user's first export: "NOT STARTED: the placed models of this map could not be listed") the name list Greyhound resolves hashed
# asset names with. 'echo000' (package_index\echo000_bo4, built from github.com/echo000/cod-name-db by tools\shared\name_db\import_echo_bo4.py)
# knows about twice the names of Greyhound's own 'bundled' tables, but is NOT in the release: Greyhound refuses it when it is missing (exit 99).
# So: echo000 when it is installed (Greyhound's own test, BO4NameDatabase::Ready), else bundled. namedb.py offers to install it.
def window_line(cmd_text, pause=True):
    """(2026-12-10, a user: "Folder In Use" moving the Greyhound folder) the command line of a console window we open: it CLOSES itself after
    'Press any key' (cmd /c). 'cmd /k' left a prompt sitting in the Greyhound / package folder after the work, and that kept the folder in use.
    cmd_text: the command, quoted as subprocess.list2cmdline does; pause=False for scripts that pause themselves (install.bat)"""
    return 'cmd /c "' + cmd_text + (' & echo. & pause' if pause else '') + '"'


ECHO000_FILES = ('fnv1a_xanims.wni', 'fnv1a_ximages.wni', 'fnv1a_xmaterials.wni', 'fnv1a_xmodels.wni', 'fnv1a_xsounds.wni', 'source.json')


def echo000_dir():
    return GREYHOUND.parent / 'package_index' / 'echo000_bo4'


def echo000_ready():
    d = echo000_dir()
    return all((d / f).is_file() for f in ECHO000_FILES)


NAME_DB = os.environ.get('CW_NAME_DB') or ('echo000' if echo000_ready() else 'bundled')

M64 = (1 << 64) - 1
M63 = (1 << 63) - 1
M60 = (1 << 60) - 1


def fnv64(s):
    h = 0xcbf29ce484222325
    for b in s.lower().encode():
        h = ((h ^ b) * 0x100000001b3) & M64
    return h


def hash_variants(name):
    """Cold War stores asset name hashes as 64, 63 or 60 bit values depending on the pool."""
    h = fnv64(name)
    return {h & M64, h & M63, h & M60}


def process():
    """Open the running game read-only (same reader Greyhound's research tools use)."""
    if str(CAPTURE_TOOLS) not in sys.path:
        sys.path.insert(0, str(CAPTURE_TOOLS))
    from cw_terrain_surfaces import Process
    return Process()


def read_json(path, default=None):
    try:
        return json.loads(Path(path).read_text(encoding='utf8'))
    except Exception:
        return default


def write_json(path, obj, indent=None):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(obj, indent=indent)
    tmp = path.with_suffix(path.suffix + f'.{os.getpid()}.tmp')
    tmp.write_text(text, encoding='utf8')
    for attempt in range(20):   # Windows refuses the swap while a browser or the server has the file open: retry briefly
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            time.sleep(0.05 * (attempt + 1))
    try:
        path.write_text(text, encoding='utf8')   # last resort: write in place
    finally:
        tmp.unlink(missing_ok=True)


def dir_size(path):
    total = 0
    path = Path(path)
    if not path.exists():
        return 0
    stack = [str(path)]
    while stack:
        cur = stack.pop()
        try:
            with os.scandir(cur) as it:
                for e in it:
                    if e.is_dir(follow_symlinks=False):
                        stack.append(e.path)
                    else:
                        try:
                            total += e.stat(follow_symlinks=False).st_size
                        except OSError:
                            pass
        except OSError:
            pass
    return total


def human(n):
    n = float(n or 0)
    for unit in ('B', 'KB', 'MB', 'GB'):
        if n < 1024 or unit == 'GB':
            return f'{n:.0f} {unit}' if unit in ('B', 'KB') else f'{n:.1f} {unit}'
        n /= 1024


def now():
    return time.time()
