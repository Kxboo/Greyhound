"""Folders: where Black Ops 4 is installed, where the Black Ops 3 mod tools are, where exports go.
Kept in settings.json in the plugin's data folder (GREYHOUND_PLUGIN_DATA); found automatically the first time."""
import json
import os
import re
import string
from pathlib import Path

from .reader import is_install

PLUGIN = Path(__file__).resolve().parent.parent
DATA = Path(os.environ['GREYHOUND_PLUGIN_DATA']) if os.environ.get('GREYHOUND_PLUGIN_DATA') else PLUGIN / 'plugin_data'
FILE = DATA / 'settings.json'


def _registry(root, key, value):
    try:
        import winreg
        with winreg.OpenKey(getattr(winreg, root), key) as k:
            return winreg.QueryValueEx(k, value)[0]
    except OSError:
        return None


def find_bo4():
    found = [os.environ.get('BO4_INSTALL'),
             _registry('HKEY_LOCAL_MACHINE', r'SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall\Call of Duty Black Ops 4', 'InstallLocation')]
    for drive in string.ascii_uppercase:
        root = Path(f'{drive}:\\')
        if not root.exists():
            continue
        for parent in ('', 'Games', '_games', 'Program Files (x86)', 'Program Files', 'Battle.net', 'Blizzard'):
            found.append(root / parent / 'Call of Duty Black Ops 4')
    return next((str(p) for p in found if p and is_install(p)), '')


def is_bo3(folder):
    return bool(folder) and (Path(folder) / 'bin' / 'export2bin.exe').is_file()


def find_bo3():
    steam = _registry('HKEY_CURRENT_USER', r'Software\Valve\Steam', 'SteamPath')
    libraries = [Path(steam)] if steam else []
    for lib in list(libraries):
        vdf = lib / 'steamapps' / 'libraryfolders.vdf'
        if vdf.is_file():
            libraries += [Path(p.replace('\\\\', '\\')) for p in re.findall(r'"path"\s+"([^"]+)"', vdf.read_text(encoding='utf-8', errors='replace'))]
    for lib in libraries:
        p = lib / 'steamapps' / 'common' / 'Call of Duty Black Ops III'
        if is_bo3(p):
            return str(p)
    return ''


def default_out():
    root = os.environ.get('GREYHOUND_EXPORT_ROOT')
    return str(Path(root) / 'bo4_offline') if root else str(DATA / 'exports')


def load():
    s = {}
    if FILE.is_file():
        try:
            s = json.loads(FILE.read_text(encoding='utf-8'))
        except ValueError:
            s = {}
    if not is_install(s.get('install')):
        s['install'] = find_bo4()
    if not is_bo3(s.get('bo3')):
        s['bo3'] = find_bo3()
    if not s.get('out'):
        s['out'] = default_out()
    return s


def save(s):
    DATA.mkdir(parents=True, exist_ok=True)
    FILE.write_text(json.dumps({k: s.get(k, '') for k in ('install', 'bo3', 'out')}, indent=1), encoding='utf-8')


def describe(s):
    return dict(s, install_ok=is_install(s.get('install')), bo3_ok=is_bo3(s.get('bo3')))
