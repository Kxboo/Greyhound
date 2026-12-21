"""Where Black Ops III is on this PC (for its own model converter, bin/export2bin.exe). The same search the package installer does, in Python.

    CWBO3_BO3 or CW_BO3 (a Black Ops III folder)  ->  Windows' list of installed programs (Steam app 311210)  ->  every Steam library folder
None when it is not found: the plugin then leaves model text as it is.
"""
import os
import re
from pathlib import Path

_found = False


def _steam_roots():
    try:
        import winreg
    except ImportError:
        return
    for hive, key in ((winreg.HKEY_CURRENT_USER, r'Software\Valve\Steam'), (winreg.HKEY_LOCAL_MACHINE, r'SOFTWARE\WOW6432Node\Valve\Steam'), (winreg.HKEY_LOCAL_MACHINE, r'SOFTWARE\Valve\Steam')):
        try:
            with winreg.OpenKey(hive, key) as k:
                for name in ('SteamPath', 'InstallPath'):
                    try:
                        yield Path(winreg.QueryValueEx(k, name)[0])
                    except OSError:
                        pass
        except OSError:
            pass


def _candidates():
    for v in (os.environ.get('CWBO3_BO3'), os.environ.get('CW_BO3')):
        if v:
            yield Path(v)
    try:
        import winreg
        for key in (r'SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\Steam App 311210', r'SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall\Steam App 311210'):
            try:
                with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, key) as k:
                    yield Path(winreg.QueryValueEx(k, 'InstallLocation')[0])
            except OSError:
                pass
    except ImportError:
        pass
    libs = []
    for r in _steam_roots():
        libs.append(r)
        for vdf in (r / 'steamapps' / 'libraryfolders.vdf', r / 'config' / 'libraryfolders.vdf'):
            if vdf.is_file():
                text = vdf.read_text(encoding='utf8', errors='replace')
                libs += [Path(m.replace('\\\\', '\\')) for m in re.findall(r'"path"\s+"([^"]+)"', text)]
    for lib in libs:
        name = 'Call of Duty Black Ops III'
        acf = lib / 'steamapps' / 'appmanifest_311210.acf'
        if acf.is_file():
            m = re.search(r'"installdir"\s+"([^"]+)"', acf.read_text(encoding='utf8', errors='replace'))
            if m:
                name = m.group(1)
        yield lib / 'steamapps' / 'common' / name


def game_folder():
    """the Black Ops III folder, or None"""
    global _found
    if _found is False:
        _found = next((c for c in _candidates() if (c / 'BlackOps3.exe').is_file() or (c / 'bin' / 'export2bin.exe').is_file()), None)
    return _found


def export2bin():
    """Black Ops 3's own model converter, or None (no mod tools found, or CWBO3_NO_EXPORT2BIN=1)"""
    if os.environ.get('CWBO3_NO_EXPORT2BIN') == '1':
        return None
    g = game_folder()
    exe = g / 'bin' / 'export2bin.exe' if g else None
    return exe if exe and exe.is_file() else None
