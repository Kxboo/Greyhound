"""Prepare Cold War maps for offline use, from Greyhound's plugin area or a command line.

    mapkit.py offline [--cw FOLDER] [--bo3 FOLDER] [--toolkit FOLDER] [--maps all|loaded|NAME[,NAME...]] [--check-only] [--in-window]

"Offline" means: the map files are read out of your own Cold War install once (the game stores a map as a base file plus update patches;
they are put together, and an index of the game's packages is made), so that maps can be exported without the game running and the live
export can fill what the game did not give. That work is done by the offline map toolkit (the folder with export_map.py); this command
finds or asks for the folders it needs, writes them into the toolkit's own config file, checks what is missing, runs the preparation with
its progress on screen, and tells the Cold War to BO3 plug-in where the toolkit is so the two routes work together.

Where each folder comes from, in this order. Nothing is guessed silently and nothing of a particular PC is written in here:
    1. the command line (--cw, --bo3, --toolkit)
    2. what was chosen in Greyhound (Map export > Plugins > "Prepare Cold War maps for offline use"; kept in greyhound.json)
    3. what the toolkit's own setup finds (Steam libraries, its config file), shown before it is used
    4. a folder window that asks for it
Started from Greyhound's button there is no console, so the command opens one for itself (--in-window is that second start).
"""
import json
import os
import re
import subprocess
import sys
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
STEPS = 5


_CONSOLE = {}


def console():
    """cwbo3/console.py of the Cold War to BO3 plug-in beside this one (colour by kind of line, support header, crash banner), or None:
    then the window stays plain and nothing else changes"""
    if 'm' not in _CONSOLE:
        mod = None
        try:
            import importlib.util
            mp = materials_plugin()
            f = mp / 'cwbo3' / 'console.py' if mp is not None else None
            if f is not None and f.is_file():
                spec = importlib.util.spec_from_file_location('cwbo3_console_for_mapkit', str(f))
                mod = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(mod)
        except Exception:          # noqa: BLE001 - colour is never worth stopping for
            mod = None
        _CONSOLE['m'] = mod
    return _CONSOLE['m']


class Tee:
    """what is printed goes to the screen and into a file. (2026-12-09) When the screen is a real console its lines are coloured by kind
    (console.LineSink); the files always get the plain text. The steps it passes are followed (self.steps) for the crash banner."""

    def __init__(self, *streams):
        con = console()
        self.streams = []
        for x in streams:
            if x is None:
                continue
            if not self.streams and con is not None and not isinstance(x, Tee):
                try:
                    tty = bool(x.isatty())
                except (AttributeError, ValueError, OSError):
                    tty = False
                if tty:
                    x = con.LineSink(x)
            self.streams.append(x)
        self.steps = con.Steps() if con is not None else None
        self._line = ''

    def write(self, text):
        for x in self.streams:
            try:
                x.write(text)
                if not hasattr(x, 'flush_partial'):          # the console sink shows whole lines; a prompt on flush()
                    x.flush()
            except (OSError, ValueError):
                pass
        if self.steps is not None and text:
            try:
                self._line += text
                while '\n' in self._line:
                    line, self._line = self._line.split('\n', 1)
                    self.steps.feed(line)
            except Exception:          # noqa: BLE001 - following the steps must never stop the export
                self._line = ''

    def flush(self):
        for x in self.streams:
            try:
                getattr(x, 'flush_partial', x.flush)()
            except (OSError, ValueError, AttributeError):
                pass

    def isatty(self):
        return False


def step(n, text):
    print('\n[%d/%d] %s' % (n, STEPS, text), flush=True)


def greyhound_settings():
    """what was chosen in Greyhound's window (greyhound.json beside Greyhound.exe), or {}"""
    for base in (os.environ.get('GREYHOUND_DIR'), HERE.parent.parent):
        f = Path(base) / 'greyhound.json' if base else None
        if f is not None and f.is_file():
            try:
                d = json.loads(f.read_text(encoding='utf-8-sig', errors='replace'))
                return d if isinstance(d, dict) else {}
            except ValueError:
                return {}
    return {}


def is_toolkit(p):
    return bool(p) and (Path(p) / 'export_map.py').is_file() and (Path(p) / 'tools' / 'cw_paths.py').is_file()


def data_home(given, gs):
    """where the offline side keeps what it makes (about 15 GB for every map): --data, else the folder chosen in Greyhound, else
    cold_war_offline inside Greyhound's export folder (the place the user already chose for large output)"""
    for p in (given, gs.get('cwofflinedata')):
        if p:
            return Path(p)
    root = os.environ.get('GREYHOUND_EXPORT_ROOT') or gs.get('exportroot')
    if not root:
        base = os.environ.get('GREYHOUND_DIR')
        root = Path(base) / 'exported_files' if base else HERE.parent.parent / 'exported_files'
    return Path(root) / 'cold_war_offline'


def bundled_toolkit(home):
    """The toolkit that ships inside this plugin (offline_toolkit.zip), unpacked into the data folder. Unpacked again when the plugin brings
    a newer one: its files are written over the older ones; what the toolkit made (prepared maps, its config, work files) is not touched.
    -> (the toolkit folder or None, what happened)"""
    z, info = HERE / 'offline_toolkit.zip', HERE / 'offline_toolkit.json'
    if not z.is_file():
        return None, 'this copy of the Map Kit has no bundled toolkit (offline_toolkit.zip)'
    try:
        ident = json.loads(info.read_text(encoding='utf8')).get('id') if info.is_file() else None
    except ValueError:
        ident = None
    ident = ident or str(int(z.stat().st_mtime))
    stamp = home / 'bundle_id.txt'
    tk = home / 'cw_map_export'
    if is_toolkit(tk) and stamp.is_file() and stamp.read_text(encoding='utf8').strip() == ident:
        return tk, 'already unpacked'
    home.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(z) as f:
        for n in f.namelist():
            if '..' in n.split('/') or n.startswith(('/', '\\')) or ':' in n:
                return None, 'the bundled toolkit has an entry that points outside its folder (%s): not unpacked' % n
        f.extractall(home)
    stamp.write_text(ident, encoding='utf8')
    return (tk, 'unpacked') if is_toolkit(tk) else (None, 'the bundled toolkit did not unpack into a usable folder')


def materials_plugin():
    """the Cold War to BO3 plug-in's folder (found by its id: siblings.py), or None"""
    from .siblings import plugin_dir
    p = plugin_dir('cold-war-bo3-materials')
    return p if p is not None and (p / 'cw_bo3.py').is_file() else None


def paths_file():
    """(2026-12-21) where the offline setup writes down its folders (cw_toolkit, cw_probe, offline_sets, bo3): the Map Kit's OWN data folder.
    The materials plug-in reads them through local_paths() (cwbo3/siblings.py offline_paths); nothing is written into another plug-in."""
    from .common import DATA_ROOT, ROOT
    return (DATA_ROOT if DATA_ROOT != ROOT else ROOT / 'plugin_data') / 'local_paths.json'          # run by hand: plugin_data (never shipped)


def local_paths(read_only=True):
    """-> (the file it is written to, what is in it). FALLBACK for one release: Map Kits before 0.2.0 wrote it into the materials plug-in's
    tools\\local_paths.json; that file is read while ours does not exist yet (the next offline setup writes ours). The fallback can go after the
    next release."""
    f = paths_file()
    mp = materials_plugin()
    for src in (f, mp / 'tools' / 'local_paths.json' if mp is not None else None):
        if src is not None and src.is_file():
            try:
                d = json.loads(src.read_text(encoding='utf8'))
                return f, d if isinstance(d, dict) else {}
            except (OSError, ValueError):
                continue
    return f, {}


def pick_folder(title):
    """a folder window; '' when it is closed without a choice"""
    ps = ("Add-Type -AssemblyName System.Windows.Forms; $d = New-Object System.Windows.Forms.FolderBrowserDialog; $d.Description = '%s'; "
          "$d.ShowNewFolderButton = $false; if ($d.ShowDialog() -eq 'OK') { [Console]::Out.Write($d.SelectedPath) }" % title.replace("'", "''"))
    try:
        return subprocess.run(['powershell', '-NoProfile', '-STA', '-Command', ps], capture_output=True, text=True, errors='replace').stdout.strip()
    except OSError:
        return ''


def choose(what, marker, given, found, title):
    """one folder: the one given (command line or Greyhound) when it is right, else the one found, else asked for. -> (folder or None, how)"""
    for p, how in given:
        if p:
            p = str(p).strip().strip('"')
            if Path(p).name.lower() == marker.lower():
                p = str(Path(p).parent)
            if (Path(p) / marker).is_file():
                return Path(p), how
            print('      %s: there is no %s in %s (%s): not used' % (what, marker, p, how))
    if found and (Path(found) / marker).is_file():
        return Path(found), 'found by the toolkit'
    print('      %s was not found by itself. Choose the folder that contains %s in the window that opens.' % (what, marker), flush=True)
    if marker == 'BlackOpsColdWar.exe':
        print('      That is %s.' % CW_FOLDER_HELP.replace('   Steam', '\n      Steam'), flush=True)
    elif marker == 'BlackOps3.exe':
        print('      That is the folder with BlackOps3.exe in it. Usually: <Steam library>\\steamapps\\common\\Call of Duty Black Ops III', flush=True)
    p = pick_folder(title)
    if p and (Path(p) / marker).is_file():
        return Path(p), 'chosen now'
    if p:
        print('      there is no %s in %s' % (marker, p))
    return None, 'not chosen'


def hash63(name):
    v = 0xcbf29ce484222325
    for b in name.encode():
        v = ((v ^ b) * 0x100000001b3) & 0xffffffffffffffff
    return v & 0x7fffffffffffffff


def loaded_map(toolkit):
    """the code name of the map loaded in the game right now (its id is the hash of maps/<kind>/<name>.d3dbsp), or (None, why)"""
    try:
        from . import pipeline
        s = pipeline.status()
    except Exception as e:          # the game is read through the Map Kit's own reader
        return None, 'the game could not be read (%s)' % e
    if not s.get('game_running') or not s.get('map_hash'):
        return None, 'no map is loaded in Cold War right now'
    want = int(s['map_hash'], 16) & 0x7fffffffffffffff
    zones = [l.strip() for l in (Path(toolkit) / 'data' / 'cw_zones.txt').read_text(encoding='utf8').splitlines() if l.strip() and not l.startswith('#')]
    for z in zones:
        for kind in ('mp', 'zm', 'cp', 'wz'):
            if hash63('maps/%s/%s.d3dbsp' % (kind, z)) == want:
                return z, None
    return None, 'the loaded map (id %s) is not in the toolkit\'s list of map code names' % s['map_hash']


def where_probe(toolkit):
    """the folder the reader keeps its prepared maps in (the toolkit's own answer), or None"""
    r = subprocess.run([sys.executable, '-c', "import sys; sys.path.insert(0, 'tools'); import cw_paths; print(cw_paths.get('cw_probe'))"],
                       cwd=str(toolkit), capture_output=True, text=True, errors='replace')
    out = (r.stdout or '').strip().splitlines()
    return out[-1] if r.returncode == 0 and out else None


CW_FOLDER_HELP = ('the folder that has BlackOpsColdWar.exe in it. Usually: Battle.net  C:\\Program Files (x86)\\Call of Duty Black Ops Cold War   '
                  'Steam  <Steam library>\\steamapps\\common\\Call of Duty Black Ops Cold War')


def state_for_map(map_hash):
    """is the offline side (Cold War's own files) ready for the map with this id? Reads only small files, changes nothing.
    -> dict(ready, zone, toolkit, cw, cw_how, probe, why)"""
    gs = greyhound_settings()
    _f, lp = local_paths()
    home = data_home(None, gs)
    tk = next((Path(p) for p in (gs.get('cwofflinetoolkit'), os.environ.get('CWBO3_CW_TOOLKIT'), lp.get('cw_toolkit'), home / 'cw_map_export') if is_toolkit(p)), None)
    out = dict(ready=False, zone=None, toolkit=str(tk) if tk else None, cw=None, cw_how=None, probe=None, why='')
    cfg = {}
    if tk is not None:
        try:
            cfg = json.loads((tk / 'export_map.config.json').read_text(encoding='utf8'))
        except (OSError, ValueError):
            cfg = {}
    for p, how in ((gs.get('cwinstallroot'), 'chosen in Greyhound'), (cfg.get('cw_install'), 'found earlier')):
        if p and (Path(str(p).strip('"')) / 'BlackOpsColdWar.exe').is_file():
            out.update(cw=str(Path(str(p).strip('"'))), cw_how=how)
            break
    if tk is None:
        out['why'] = 'the offline tools are not unpacked yet (they come with the Map Kit)'
        return out
    want = int(str(map_hash), 16) & 0x7fffffffffffffff
    try:
        zones = [l.strip() for l in (tk / 'data' / 'cw_zones.txt').read_text(encoding='utf8').splitlines() if l.strip() and not l.startswith('#')]
    except OSError:
        zones = []
    out['zone'] = next((z for z in zones for kind in ('mp', 'zm', 'cp', 'wz') if hash63('maps/%s/%s.d3dbsp' % (kind, z)) == want), None)
    if out['zone'] is None:
        out['why'] = 'this map (id %s) is not in the offline tools\' list of map code names' % map_hash
        return out
    probe = cfg.get('cw_probe') or lp.get('cw_probe') or (str(tk.parent / 'cw_offline_probe') if (tk.parent / 'cw_offline_probe').is_dir() else None)
    out['probe'] = probe
    z = out['zone']
    if probe:
        tsv = Path(probe) / 'patched' / ('instances.tsv' if z == 'zm_silver' else z + '.tsv')
        zf = Path(probe) / ('zone_%s.patched.zone' % z)
        out['ready'] = zf.is_file() and zf.stat().st_size > 0 and Path(str(tsv) + '.list.bin').is_file() and Path(str(tsv) + '.refs.bin').is_file()
    stamp = tk.parent / 'bundle_id.txt'          # an unpacked bundle older than the one this Map Kit brings: unpacked again (new reader scripts)
    try:
        newest = json.loads((HERE / 'offline_toolkit.json').read_text(encoding='utf8')).get('id') if (HERE / 'offline_toolkit.json').is_file() else None
    except ValueError:
        newest = None
    if not out['ready']:
        out['why'] = '%s is not prepared on this PC yet' % z
    elif stamp.is_file() and newest and stamp.read_text(encoding='utf8').strip() != newest:
        out.update(ready=False, why='the Map Kit brings newer offline tools than the ones unpacked on this PC')
    elif not (lp.get('cw_toolkit') and lp.get('cw_probe')):
        out.update(ready=False, why='the offline setup has not written down where the offline side is yet')
    return out


def prepare_for_export(zone, cw=None):
    """sets the offline side up for ONE map, in this window (unpacks the tools, finds or asks for the folders, prepares the map, tells the
    plug-in) -> exit code of the setup (0 = ready)"""
    import types
    a = types.SimpleNamespace(in_window=True, here=True, toolkit=None, cw=cw, bo3=None, maps=zone, data=None, check_only=False, no_tell=False)
    keep = sys.stdout
    try:
        return run(a)
    finally:
        sys.stdout = keep          # run() sends its own lines to offline_last_run.txt too; this window's log goes on as before


def toolkit_run(toolkit, args, env=None, quiet=False):
    """one command of the toolkit, its output on screen as it comes -> (exit code, lines)"""
    p = subprocess.Popen([sys.executable, '-u', 'export_map.py'] + args, cwd=str(toolkit), env=dict(os.environ, PYTHONUNBUFFERED='1', **(env or {})),
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, errors='replace')
    lines = []
    for line in p.stdout:
        line = line.rstrip()
        lines.append(line)
        if not quiet and line.strip():
            print('      ' + line[:230], flush=True)
    p.wait()
    return p.returncode, lines


def run(a):
    if not getattr(a, 'in_window', False) and (sys.stdout is None or not sys.stdout.isatty()) and os.name == 'nt' and not getattr(a, 'here', False):
        # started without a console (Greyhound's button): open one, so the progress can be seen and the questions answered
        cmd = [sys.executable, str(HERE / 'mapkit.py'), 'offline', '--in-window'] + [x for k in ('cw', 'bo3', 'toolkit', 'maps') if getattr(a, k, None) for x in ('--' + k, str(getattr(a, k)))]
        if getattr(a, 'check_only', False):
            cmd.append('--check-only')
        # cmd takes the first and the last quote off its command line when it starts with one: the whole line gets a pair of its own
        from .common import window_line          # (2026-12-10) the window closes after 'Press any key': no prompt left holding the folder
        subprocess.Popen(window_line(subprocess.list2cmdline(cmd)), cwd=str(HERE), creationflags=getattr(subprocess, 'CREATE_NEW_CONSOLE', 0))
        print('A window opened: it shows the progress.')
        return 0
    log = Path(os.environ.get('GREYHOUND_PLUGIN_DATA') or HERE / 'plugin_data') / 'offline_last_run.txt'          # what the window showed, kept for later
    try:
        log.parent.mkdir(parents=True, exist_ok=True)
        sys.stdout = Tee(sys.stdout, open(log, 'w', encoding='utf8'))
    except OSError:
        pass
    print('Prepare Cold War maps for offline use')
    print('The map files are read out of YOUR Cold War install, once per PC (and again after a game update). Nothing is sent anywhere.')
    gs = greyhound_settings()
    lp_file, lp = local_paths()

    step(1, 'Where things are')
    # The toolkit: one this PC already uses (it has the prepared maps), else the one that ships inside this plugin, unpacked into the data folder.
    home = data_home(getattr(a, 'data', None), gs)
    forced = (a.toolkit or '').strip().lower() == 'bundled'
    tk = None if forced else next((Path(p) for p in (a.toolkit, gs.get('cwofflinetoolkit'), os.environ.get('CWBO3_CW_TOOLKIT'), lp.get('cw_toolkit'), home / 'cw_map_export') if is_toolkit(p)), None)
    if tk is not None and (tk.parent / 'bundle_id.txt').is_file():
        tk, how_tk = bundled_toolkit(tk.parent)          # an unpacked bundle: refreshed when the plugin brings a newer one
    elif tk is not None:
        how_tk = 'the one this PC already uses'
    else:
        tk, how_tk = bundled_toolkit(home)
        how_tk = 'comes with the Map Kit, ' + how_tk
    if tk is None:
        print('      NOT POSSIBLE on this install: %s. Nothing was changed.' % how_tk)
        return 2
    print('      offline tools and data: %s   (%s)' % (tk.parent, how_tk))
    # what the toolkit itself finds (it asks nothing and never changes a key that is already in its config)
    toolkit_run(tk, ['--setup'], quiet=True)
    cfg_file = Path(os.environ.get('CW_EXPORT_CONFIG') or tk / 'export_map.config.json')
    try:
        cfg = json.loads(cfg_file.read_text(encoding='utf8')) if cfg_file.is_file() else {}
    except ValueError:
        cfg = {}
    cw, how_cw = choose('Black Ops Cold War', 'BlackOpsColdWar.exe', [(a.cw, 'the command line'), (gs.get('cwinstallroot'), 'chosen in Greyhound')], cfg.get('cw_install'),
                        'Choose your Black Ops Cold War folder (the one that contains BlackOpsColdWar.exe)')
    if cw is None:
        print('      Cold War is needed: its files are what gets read. Nothing was changed.')
        return 2
    print('      Black Ops Cold War:     %s   (%s)' % (cw, how_cw))
    bo3, how_bo3 = choose('Black Ops III', 'BlackOps3.exe', [(a.bo3, 'the command line'), (gs.get('bo3root'), 'chosen in Greyhound')], cfg.get('bo3'),
                          'Choose your Black Ops III folder (the one that contains BlackOps3.exe)')
    if bo3 is None:
        print('      Black Ops III with the Mod Tools is needed (the exporter converts models with its export2bin). Nothing was changed.')
        return 2
    print('      Black Ops III:          %s   (%s)' % (bo3, how_bo3))

    step(2, 'Writing these folders into the toolkit\'s own config file')
    changed = []
    for key, val in (('cw_install', str(cw)), ('bo3', str(bo3))):
        if os.path.normcase(str(cfg.get(key) or '')) != os.path.normcase(val):
            changed.append('%s: %s -> %s' % (key, cfg.get(key) or '(not set)', val))
            cfg[key] = val
    # (2026-12-21) the plug-ins the toolkit uses, found by their id (siblings.py): the material translation (cold-war-bo3-materials) and the
    # package reader bo4_reader.dll (bo4-offline-export). Written into the toolkit's config so it never looks for them by folder name.
    from .siblings import plugin_dir, missing_line
    mp = materials_plugin()
    if mp is None:
        print('      ' + missing_line('cold-war-bo3-materials'))
    elif not cfg.get('plugin') or not (Path(cfg['plugin']) / 'cw_bo3.py').is_file():
        cfg['plugin'] = str(mp)
        changed.append('plugin: %s' % mp)
    b4 = plugin_dir('bo4-offline-export')
    dll = b4 / 'bin' / 'bo4_reader.dll' if b4 is not None else None
    if dll is None or not dll.is_file():
        if not (cfg.get('bo4_reader_dll') and Path(cfg['bo4_reader_dll']).is_file()):
            print('      ' + missing_line('bo4-offline-export') + ('' if b4 is None else ' (%s has no bin\\bo4_reader.dll)' % b4))
    elif not (cfg.get('bo4_reader_dll') and Path(cfg['bo4_reader_dll']).is_file()):
        cfg['bo4_reader_dll'] = str(dll)
        changed.append('bo4_reader_dll: %s' % dll)
    if changed:
        cfg_file.write_text(json.dumps(cfg, indent=1) + '\n', encoding='utf8')
        for c in changed:
            print('      ' + c)
    else:
        print('      nothing to change: %s already names them' % cfg_file.name)

    step(3, 'Checking that everything the offline tools need is on this PC')
    code, lines = toolkit_run(tk, ['--check'], quiet=True)
    ready = code == 0          # the toolkit's own verdict: its last line is "ready" or "N thing(s) missing: ..."
    for i, l in enumerate(lines):
        if l.strip().startswith('MISSING') or (l.strip().startswith('->') and i and 'MISSING' in lines[i - 1]):
            print('      ' + l.strip()[:220])
    verdict = next((l.strip() for l in reversed(lines) if l.strip()), '')
    print('      %s' % ('everything needed is there' if ready else 'NOT READY: ' + verdict[:300]))
    if not ready:
        print('      What is missing has to be added first (a program that is not part of the shared toolkit must be built or copied by hand).')
    if not ready:
        print('      Nothing was prepared.')
        return 2
    if getattr(a, 'check_only', False):
        print('\nCheck only: nothing was prepared.')
        return 0

    which = (a.maps or gs.get('cwofflinemaps') or 'all').strip()
    if which == 'loaded':
        z, why = loaded_map(tk)
        if z is None:
            print('\n      "The map loaded in the game" was asked for, but %s. Load a map in Cold War, or choose all maps. Nothing was prepared.' % why)
            return 2
        zones, label = [z], 'the map loaded in the game: %s' % z
    elif which == 'all':
        zones, label = ['--all'], 'every map of the toolkit\'s list (the first time this is long, and about 15 GB)'
    else:
        zones = [x.strip() for x in which.split(',') if x.strip()]
        label = ', '.join(zones)
    step(4, 'Preparing: %s' % label)
    # how much disk space this needs, and how much there is, before anything is written
    import shutil
    _c, listed = toolkit_run(tk, ['--prepare', '--list'], quiet=True)
    m = re.search(r'(\d+) zones known, (\d+) prepared', ' '.join(listed))
    known, have = (int(m.group(1)), int(m.group(2))) if m else (68, 0)
    done_names = set()
    for l in listed:
        if 'prepared on this PC:' in l:
            done_names = set(l.split('prepared on this PC:', 1)[1].split())
    todo = max(known - have, 0) if which == 'all' else sum(1 for z in zones if z not in done_names)          # a map that is prepared needs nothing more
    need = 0.6 + todo * 15.0 / max(known, 1) if which == 'all' else 0.6 + 0.4 * todo          # GB: the package index and names once, then per map
    probe = Path(where_probe(tk) or tk.parent)
    free = shutil.disk_usage(probe if probe.exists() else tk).free / 2 ** 30
    print('      Disk space: about %.1f GB needed for %d map%s on drive %s (%.0f GB free there). %d of %d maps are already prepared.' % (
        need if todo else 0.0, todo, '' if todo == 1 else 's', probe.drive or str(probe), free, have, known), flush=True)
    if todo and free < need + 2:
        print('      NOT STARTED: that does not fit with 2 GB to spare. Free some space on %s, or prepare one map at a time. Nothing was prepared.' % (probe.drive or probe))
        return 2
    print('      A map that is already prepared is skipped, so this can be stopped and started again.', flush=True)
    code, lines = toolkit_run(tk, ['--prepare'] + zones)
    if code:
        print('      The preparation stopped (exit %d): see the lines above. What was finished stays.' % code)
        return 2

    step(5, 'Writing down where the offline side is (the Cold War to BO3 plug-in reads it from the Map Kit)')
    if getattr(a, 'no_tell', False):
        print('      left as it is (--no-tell)')
    else:
        r = subprocess.run([sys.executable, '-c', "import sys, json; sys.path.insert(0, 'tools'); import cw_paths; print(json.dumps({k: cw_paths.get(k) for k in ('cw_probe', 'stage')}))"],
                           cwd=str(tk), capture_output=True, text=True, errors='replace')
        try:
            where = json.loads((r.stdout or '').strip().splitlines()[-1])
        except (ValueError, IndexError):
            where = {}
        new = dict(lp)
        new.update({k: v for k, v in (('cw_toolkit', str(tk)), ('cw_probe', where.get('cw_probe')), ('offline_sets', where.get('stage')), ('bo3', str(bo3))) if v})
        same = lambda x, y: os.path.normcase(os.path.normpath(str(x or ''))) == os.path.normcase(os.path.normpath(str(y or '')))
        new = {k: (lp[k] if k in lp and same(lp[k], v) else v) for k, v in new.items()}          # a folder written another way is the same folder
        if new != lp or not lp_file.is_file():          # (2026-12-21) the first setup after the move writes the Map Kit's own file
            lp_file.parent.mkdir(parents=True, exist_ok=True)
            lp_file.write_text(json.dumps(new, indent=1) + '\n', encoding='utf8')
            print('      written to %s (your own file, never shared): %s' % (lp_file, ', '.join(k for k in new if new.get(k) != lp.get(k)) or 'moved here'))
        else:
            print('      it already knows')
    print('\nDone. A whole-map export now fills what the running game does not give from the game\'s files, and adds the collision package when it can.')
    print('FINISHED: you can close this window.')          # (2026-12-09, the user: "if they exit the terminal is it fine")
    return 0
