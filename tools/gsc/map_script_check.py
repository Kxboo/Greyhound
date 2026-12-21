"""Finds functions a Workshop map needs that a mod's scripts don't have. Read-only.

    python map_script_check.py <map scripts folder> [--mod <mod folder or name>] [--bo3 <Black Ops III folder>] [--mode zm|mp|cp]

A mod's copy of a script replaces a map's own copy of it. Two ways that stops the game at script linking:
- MISSING: another map script calls a function only the map's copy has: Unresolved external "XXXXXXXX".
- PARAMS: the function exists in the mod's copy, but the map calls it with more arguments than it takes:
  Unresolved external "XXXXXXXX" with N parameters. Fix by adding optional arguments to the mod's (`arg = default`).
And one way that stops it on connect:
- SPLIT: the map ships both halves of a script (.gsc and .csc) and the mod zones only one. The map's other half then
  pairs with the mod's, and any clientfield only one side registers gives "Server Disconnected - Clientfield Mismatch".
  Fix by zoning both halves, or neither.

Only scripts the mod's zones actually list count as the mod's: core_mod.zone plus the zone of the map's mode (zm_mod,
mp_mod or cp_mod, guessed from the map's script paths or given with --mode), and the zpkgs they include.

<map scripts folder>: the map's compiled scripts as a fastfile extractor writes them. Every file in it that starts with
the Black Ops III compiled-script magic (80 47 53 43 0D 0A 00 1C) is read, whatever its name; a trailing "c" of
.gscc / .cscc is dropped to get the script's path.

The mod: --mod takes the mod's folder, or its name under <Black Ops III>\\mods. The Black Ops III folder comes from --bo3,
the BO3_ROOT environment variable, or Steam's own library list. With no --mod and BO3_MOD unset, the one mod in
<Black Ops III>\\mods is used; with several, they are listed to choose from.

A result is only a lead: the mod's names are read from source, so a macro-made function can show as missing.
A server (.gsc) hit in a map that already got past script linking is one of those.
(2026-12-21) No folder of any PC is written in here; the first version had the author's mod folder built in.
"""
import argparse
import os
import pathlib
import re
import struct
import sys

MAGIC = bytes.fromhex('804753430d0a001c')          # a compiled Black Ops III (T7) script
FUNCTION = re.compile(r'^\s*function\s+(?:autoexec\s+|private\s+)*([A-Za-z_]\w*)\s*\(', re.M)
COMMENTS = re.compile(r'/\*.*?\*/|//[^\n]*', re.S)
BO3_DIR = 'Call of Duty Black Ops III'


def steam_libraries():
    """Steam's library folders, from the registry and libraryfolders.vdf (Windows); [] elsewhere."""
    roots = []
    try:
        import winreg
        for hive, key in ((winreg.HKEY_CURRENT_USER, r'Software\Valve\Steam'), (winreg.HKEY_LOCAL_MACHINE, r'SOFTWARE\WOW6432Node\Valve\Steam')):
            try:
                with winreg.OpenKey(hive, key) as k:
                    for name in ('SteamPath', 'InstallPath'):
                        try:
                            roots.append(pathlib.Path(winreg.QueryValueEx(k, name)[0]))
                        except OSError:
                            pass
            except OSError:
                pass
    except ImportError:
        pass
    libs = []
    for root in roots:
        libs.append(root)
        vdf = root / 'steamapps' / 'libraryfolders.vdf'
        if vdf.is_file():
            libs += [pathlib.Path(p.replace('\\\\', '\\')) for p in re.findall(r'"path"\s+"([^"]+)"', vdf.read_text(encoding='utf-8', errors='replace'))]
    seen, out = set(), []
    for lib in libs:
        key = os.path.normcase(str(lib))
        if key not in seen:
            seen.add(key)
            out.append(lib)
    return out


def find_bo3(given=None):
    for cand in ([given] if given else []) + ([os.environ['BO3_ROOT']] if os.environ.get('BO3_ROOT') else []):
        if (pathlib.Path(cand) / 'mods').is_dir() or (pathlib.Path(cand) / 'BlackOps3.exe').is_file():
            return pathlib.Path(cand)
    if given:
        return None
    for lib in steam_libraries():
        cand = lib / 'steamapps' / 'common' / BO3_DIR
        if (cand / 'BlackOps3.exe').is_file():
            return cand
    return None


def find_mod(mod, bo3_arg):
    """-> (mod folder, None) or (None, the reason in a sentence)"""
    mod = mod or os.environ.get('BO3_MOD')
    if mod and (pathlib.Path(mod) / 'zone_source').is_dir():
        return pathlib.Path(mod), None
    bo3 = find_bo3(bo3_arg)
    if mod:
        if bo3 and (bo3 / 'mods' / mod / 'zone_source').is_dir():
            return bo3 / 'mods' / mod, None
        return None, 'no mod "%s": give the mod\'s folder (the one with zone_source in it) or its name under %s' % (
            mod, (bo3 / 'mods') if bo3 else '<Black Ops III>\\mods (Black Ops III not found: --bo3 <folder>)')
    if not bo3:
        return None, 'Black Ops III not found: give --mod <mod folder>, or --bo3 <Black Ops III folder>'
    mods = sorted(p for p in (bo3 / 'mods').glob('*') if (p / 'zone_source').is_dir()) if (bo3 / 'mods').is_dir() else []
    if len(mods) == 1:
        return mods[0], None
    if not mods:
        return None, 'no mod with a zone_source folder in %s: give --mod <mod folder>' % (bo3 / 'mods')
    return None, 'several mods in %s, choose one with --mod <name>: %s' % (bo3 / 'mods', ', '.join(p.name for p in mods))


def zoned_scripts(zone_source, zones):
    """Script paths ('scripts/zm/x.gsc') the mod's zones list, following include,<name> to <name>.zpkg."""
    found, seen = set(), set()
    pending = [zone_source / name for name in zones]
    while pending:
        path = pending.pop()
        if path in seen or not path.exists():
            continue
        seen.add(path)
        for line in path.read_text(encoding='latin1').splitlines():
            parts = [part.strip() for part in line.split('//')[0].split(',')]
            if len(parts) >= 2 and parts[0] == 'scriptparsetree':
                found.add(parts[1].replace('\\', '/').lower())
            elif len(parts) >= 2 and parts[0] == 'include':
                pending.append(zone_source / (parts[1] + '.zpkg'))
    return found


def script_hash(text):
    """The engine's name hash: FNV-1a 32 over the lowercase name, Treyarch's basis, one extra multiply."""
    value = 0x4B9ACE2F
    for byte in text.lower().encode():
        value = ((value ^ byte) * 0x1000193) & 0xFFFFFFFF
    return (value * 0x1000193) & 0xFFFFFFFF


def read_script(data):
    """Returns (exports, imports) of a compiled T7 script.

    exports: set of (namespace hash, name hash). imports: dict (namespace hash, name hash) -> most parameters any call
    passes (one import entry per distinct call shape; the u8 after the reference count is the parameter count).
    """
    exports_offset, imports_offset = struct.unpack_from('<II', data, 0x20)
    export_count, import_count = struct.unpack_from('<HH', data, 0x3A)
    exports = set()
    for index in range(export_count):
        _, _, name, namespace = struct.unpack_from('<IIII', data, exports_offset + index * 0x14)
        exports.add((namespace, name))
    imports = {}
    offset = imports_offset
    for _ in range(import_count):
        name, namespace, references, params = struct.unpack_from('<IIHB', data, offset)
        key = (namespace, name)
        imports[key] = max(imports.get(key, 0), params)
        offset += 12 + references * 4
    return exports, imports


def parameter_count(source, at):
    """the parameters of the list that opens at source[at - 1]: top-level commas only (a default like array(1, 2) is one
    parameter); None for a list with `...` (it takes any number)"""
    depth, count, text, quote = 0, 0, '', None
    for ch in source[at:]:
        if quote:          # inside a string: brackets and commas are text
            quote = None if ch == quote and not text.endswith('\\') else quote
        elif ch in '"\'':
            quote = ch
        elif ch in '([{':
            depth += 1
        elif ch in ')]}':
            if depth == 0:
                break
            depth -= 1
        elif ch == ',' and depth == 0:
            count += 1
        text += ch
    if '...' in text:
        return None
    return count + 1 if text.strip() else 0


def mod_functions(path):
    """name hash -> (name, parameter count, or None for any number) from the mod's source."""
    source = COMMENTS.sub('', path.read_text(encoding='latin1'))
    functions = {}
    for match in FUNCTION.finditer(source):
        functions[script_hash(match.group(1))] = (match.group(1), parameter_count(source, match.end()))
    if 'REGISTER_SYSTEM' in source:
        functions[script_hash('__init__sytem__')] = ('__init__sytem__', 0)          # Treyarch's spelling
    return functions


def map_scripts(root):
    """'scripts/zm/x.gsc' -> (exports, imports) for every compiled script under root; files that can't be read are said"""
    scripts = {}
    for path in sorted(p for p in root.rglob('*') if p.is_file()):
        with open(path, 'rb') as f:
            if f.read(8) != MAGIC:
                continue
        data = path.read_bytes()
        name = path.relative_to(root).as_posix()
        if name.lower().endswith(('.gscc', '.cscc')):
            name = name[:-1]
        try:
            scripts[name] = read_script(data)
        except struct.error:
            print('!! %s: a compiled script that ends too early to read, left out' % name)
    return scripts


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('map_scripts', help="the folder with the map's compiled scripts")
    ap.add_argument('--mod', help='the mod: its folder, or its name under <Black Ops III>\\mods (default: BO3_MOD, or the only mod there)')
    ap.add_argument('--bo3', help='the Black Ops III folder (default: BO3_ROOT, or found in Steam\'s libraries)')
    ap.add_argument('--mode', choices=('zm', 'mp', 'cp'), help='the map\'s mode (default: from its script paths)')
    a = ap.parse_args()
    root = pathlib.Path(a.map_scripts)
    if not root.is_dir():
        sys.exit('no folder %s' % root)
    mod, why = find_mod(a.mod, a.bo3)
    if not mod:
        sys.exit(why)
    scripts = map_scripts(root)
    if not scripts:
        sys.exit('no compiled Black Ops III script in %s (none starts with the script magic 80 47 53 43 0D 0A 00 1C)' % root)
    mode = a.mode or next((m for m in ('zm', 'mp', 'cp') if any(n.lower().startswith('scripts/%s/' % m) for n in scripts)), None)
    zones = ['core_mod.zone'] + (['%s_mod.zone' % mode] if mode else ['zm_mod.zone', 'mp_mod.zone', 'cp_mod.zone'])
    zoned = zoned_scripts(mod / 'zone_source', zones)
    present = [z for z in zones if (mod / 'zone_source' / z).is_file()]
    if not present:
        print('!! none of %s is in %s: no script counts as the mod\'s' % (', '.join(zones), mod / 'zone_source'))
    print('mod %s, zones %s%s' % (mod, ', '.join(present) or 'none found',
                                  '' if mode else ' (mode not found in the map\'s script paths: all modes counted; --mode to choose)'))
    shared = {name: mod_functions(mod / name) for name in scripts
              if name.lower() in zoned and (mod / name).exists()}
    lower = {n.lower(): n for n in scripts}          # (2026-12-21 review) .GSC / .csc in any case
    shared_lower = {n.lower() for n in shared}
    print(f'{len(scripts)} map scripts, {len(shared)} also in the mod:')
    for name in sorted(shared):
        print(f'  {name}')

    found = 0
    for name in sorted(shared):
        other = name[:-3].lower() + ('csc' if name.lower().endswith('.gsc') else 'gsc')
        if other in lower and other not in shared_lower:
            other = lower[other]
            found += 1
            print(f'SPLIT   {name} is the mod\'s but the map\'s {other} is not replaced (clientfield mismatch risk)')
    for name, ours in sorted(shared.items()):
        for namespace, function in sorted(scripts[name][0]):
            calls = {other: imports[(namespace, function)] for other, (_, imports) in scripts.items()
                     if other != name and other[-3:].lower() == name[-3:].lower() and (namespace, function) in imports}
            if not calls:
                continue
            if function not in ours:
                found += 1
                print(f'MISSING {name} ns={namespace:08x} func={function:08x} used by {", ".join(sorted(calls))}')
                continue
            label, params = ours[function]
            if params is None:          # takes any number (...)
                continue
            short = sorted(f'{other} ({count})' for other, count in calls.items() if count > params)
            if short:
                found += 1
                print(f'PARAMS  {name} {label} takes {params}, called with more by {", ".join(short)}')
    print(f'{found} function(s) to check')


if __name__ == '__main__':
    main()
