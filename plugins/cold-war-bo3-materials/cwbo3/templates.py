r"""Black Ops III's map templates (the Launcher's "Create new map" list): which ones this PC has, what each brings, and the default per kind.

A template is  rex\templates\<name>\  with  map_source\<kind>\template.map  (kind zm or mp) and  usermaps\template\ . The game ships
"ZM Mod Level" and "MP Mod Level"; template packs add others (on the PC this was written on: "ZM Basic Level" and "ZM Advanced Level" from a
pack), so another PC may only have the game's two. Read only.

Used by the export card ("Map template" row, through the Map Kit's export-status) and by the export (map.json "template", which install.bat
makes the map from). What is said about a template is read from its own files, never assumed:
  entities       how many things its starting map holds (Mod Level: a small room, 33; a pack's example level can hold hundreds)
  extra_files    files it brings outside usermaps\ and map_source\ (sound aliases, music ...), which install.bat copies under the map's name
  lighting       the lighting states its zombies script sets (set_lighting_state(<n>) in its own zm_usermap.gsc, else Black Ops III's shared one):
                 the first one is where the map starts, the others are switched to later. Radiant counts states from 1 (index 0 = State 1).
"""
import os
import re
from pathlib import Path

DEFAULT = {'zm': 'ZM Mod Level', 'mp': 'MP Mod Level'}
KINDS = ('zm', 'mp')
_STATE = re.compile(r'set_lighting_state\s*\(\s*(\d+)\s*\)')


def greyhound_bo3():
    """(2026-12-10) the Black Ops III folder chosen in Greyhound (greyhound.json "bo3root" beside Greyhound.exe), the one the Prepare window and
    the install buttons use. A user's card said "Your Black Ops III folder was not found yet" while Greyhound had it (D:\\SteamLibrary\\...): this
    lookup never asked Greyhound."""
    import json
    for base in (os.environ.get('GREYHOUND_DIR'), Path(__file__).resolve().parents[3]):
        f = Path(base) / 'greyhound.json' if base else None
        if f is not None and f.is_file():
            try:
                v = (json.loads(f.read_text(encoding='utf-8-sig', errors='replace')).get('bo3root') or '').strip()
            except (OSError, ValueError):
                v = ''
            if v and (Path(v) / 'rex' / 'templates').is_dir():
                return Path(v)
    return None


def bo3_folder(given=None):
    """the Black Ops III folder: given, else the one chosen in Greyhound, else the one the package installer used last on this PC, else the usual
    search (bo3find), else None"""
    if given:          # a folder named by the caller is the only one looked at
        p = Path(given)
        return p if (p / 'rex' / 'templates').is_dir() else None
    g = greyhound_bo3()
    if g is not None:
        return g
    f = Path(os.environ.get('LOCALAPPDATA', '')) / 'cw_bo3_package' / 'bo3_folder.txt'
    try:
        c = Path(f.read_text(encoding='utf-8-sig', errors='replace').strip())
        if str(c).strip() and (c / 'rex' / 'templates').is_dir():
            return c
    except OSError:
        pass
    try:
        from . import bo3find
        g = bo3find.game_folder()
    except Exception:          # noqa: BLE001 - no registry etc.: not found
        g = None
    return g if g and (g / 'rex' / 'templates').is_dir() else None


def _states(text):
    return [int(x) for x in _STATE.findall(text or '')]


def _lighting(tpl, kind, bo3):
    """(first state index, [later state indexes], where it was read) or None"""
    if kind != 'zm':
        return None
    own = tpl / 'usermaps' / 'template' / 'scripts' / 'zm' / 'zm_usermap.gsc'
    src = own if own.is_file() else bo3 / 'share' / 'raw' / 'scripts' / 'zm' / 'zm_usermap.gsc'
    try:
        s = _states(src.read_text(encoding='utf-8', errors='replace'))
    except OSError:
        return None
    if not s:
        return None
    later = sorted(set(s[1:]) - {s[0]})
    return s[0], later, 'its own zm_usermap.gsc' if own.is_file() else "Black Ops III's shared zm_usermap.gsc"


def info(tpl, kind, bo3):
    """what a template brings (see the module text)"""
    mapfile = tpl / 'map_source' / kind / 'template.map'
    try:
        ents = len(re.findall(r'(?m)^// entity \d+\s*$', mapfile.read_text(encoding='utf-8', errors='replace')))
    except OSError:
        ents = None
    extra = [f for f in tpl.rglob('*') if f.is_file() and f.relative_to(tpl).parts[0].lower() not in ('usermaps', 'map_source') and f.suffix.lower() != '.bak']
    light = _lighting(tpl, kind, bo3)
    out = dict(name=tpl.name, kind=kind, default=DEFAULT.get(kind) == tpl.name, entities=ents, extra_files=len(extra))
    if light:
        out['lighting'] = dict(start_state=light[0] + 1, later_states=[x + 1 for x in light[1]], read_from=light[2])
    return out


def listing(bo3=None):
    """-> dict(bo3=str or None, templates=[info, ...] (the defaults first), why=str when the folder was not found)"""
    g = bo3_folder(bo3)
    if g is None:
        return dict(bo3=None, templates=[], why='the Black Ops III folder was not found on this PC: install.bat makes the map from the game\'s own Mod Level template')
    out = []
    for tpl in sorted((g / 'rex' / 'templates').iterdir(), key=lambda p: p.name.lower()):
        if not tpl.is_dir():
            continue
        for kind in KINDS:
            if (tpl / 'map_source' / kind / 'template.map').is_file():
                out.append(info(tpl, kind, g))
    out.sort(key=lambda t: (t['kind'], not t['default'], t['name'].lower()))
    return dict(bo3=str(g), templates=out)


def choose(kind, wanted, bo3=None):
    """the template a map of this kind is made from: (name, line to say). The default unless a template of the SAME kind was asked for and is
    there (or the Black Ops III folder is not known here: then the asked one is kept and install.bat checks it on the PC it runs on)."""
    default = DEFAULT.get(kind, '')
    wanted = (wanted or '').strip()
    if not wanted or wanted.lower() == default.lower():
        return default, 'map template: %s (the game\'s own, the default for %s_ maps)' % (default, kind)
    g = bo3_folder(bo3)
    if g is None:
        return wanted, 'map template: %s (asked for; the Black Ops III folder is not known here, so install.bat checks it, and uses %s if it is missing)' % (wanted, default)
    tpl = g / 'rex' / 'templates' / wanted
    if not (tpl / 'map_source' / kind / 'template.map').is_file():
        other = [k for k in KINDS if (tpl / 'map_source' / k / 'template.map').is_file()]
        why = ('it is a %s template, and this map is %s_' % ('/'.join(other), kind)) if other else 'it is not in %s' % (g / 'rex' / 'templates')
        return default, '!! map template: %s asked for, but %s: %s is used instead' % (wanted, why, default)
    return wanted, 'map template: %s (chosen on the card)' % wanted


def describe(t):
    """one line for the card / the log about a template's info dict"""
    bits = ["the game's own" if t.get('default') else 'from a template pack on this PC: whoever installs the package needs it too, or gets ' + DEFAULT.get(t['kind'], 'Mod Level')]
    if t.get('entities') is not None:
        bits.append('its starting map holds %d entities%s' % (t['entities'], ' (a whole example level: the Cold War map is placed into it)' if t['entities'] > 100 else ''))
    if t.get('extra_files'):
        bits.append('brings %d more file(s) (sounds, music ...)' % t['extra_files'])
    lt = t.get('lighting')
    if lt:
        # (2026-12-10, the user read "starts in lighting State 2" as the map's state) this is the TEMPLATE's own script; the install makes the
        # map start in State 1 (package.Set-StartLightingState), and a later switch to a state with no Cold War sun goes to State 1 too
        if lt['start_state'] == 1 and not lt['later_states']:
            bits.append('the map starts in lighting State 1 (Cold War\'s sun and sky)')
        else:
            bits.append('the map starts in lighting State 1 (Cold War\'s sun and sky): the install changes the template\'s own script, which starts in State %d%s'
                        % (lt['start_state'], ' and switches to State %s later (that switch goes to State 1 too, unless Cold War has a sun for it)'
                           % ', '.join(str(x) for x in lt['later_states']) if lt['later_states'] else ''))
    return '; '.join(bits)
