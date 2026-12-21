"""The echo000 name database: offered and installed by the export window (2026-12-10).

A user's first export stopped: the Map Kit asked Greyhound for the 'echo000' name list, which is not in the release, and Greyhound refused
(exit 99, "The echo000 BO4/CW name database is not installed"). The Map Kit now uses Greyhound's own 'bundled' tables when echo000 is missing
(common.NAME_DB) and the export window OFFERS echo000 (the user: "shouldn't it auto install and ask them to install it"): it knows about twice the
model / material / picture names, so more of the export gets real names and more material rules match.

install(): the cod-name-db checkout (github.com/echo000/cod-name-db, the 'main' branch zip, or a zip / folder already on disk) -> Greyhound's own
importer tools\\shared\\name_db\\import_echo_bo4.py -> package_index\\echo000_bo4 (written beside, swapped in only when complete). Nothing else.
"""
import os
import shutil
import sys
import tempfile
import time
import urllib.request
import zipfile
from pathlib import Path

from . import common

URL = 'https://github.com/echo000/cod-name-db/archive/refs/heads/main.zip'
SITE = 'github.com/echo000/cod-name-db'


def importer():
    return common.GREYHOUND.parent / 'tools' / 'shared' / 'name_db' / 'import_echo_bo4.py'


def use(name):
    """the name list for the rest of this run and for what it starts (the export's child process reads CW_NAME_DB)"""
    os.environ['CW_NAME_DB'] = name
    common.NAME_DB = name
    for mod in ('gh', 'export'):
        m = sys.modules.get(__package__ + '.' + mod)
        if m is not None and hasattr(m, 'NAME_DB'):
            m.NAME_DB = name


def _download(dest, say):
    req = urllib.request.Request(URL, headers={'User-Agent': 'Greyhound-cold-war-mapkit'})
    with urllib.request.urlopen(req, timeout=60) as r, open(dest, 'wb') as f:
        total = int(r.headers.get('Content-Length') or 0)
        got, shown, t0 = 0, 0, time.time()
        while True:
            chunk = r.read(1 << 20)
            if not chunk:
                break
            f.write(chunk)
            got += len(chunk)
            if got - shown >= 8 << 20:
                shown = got
                say('      %.0f MB%s' % (got / 2 ** 20, (' of %.0f MB' % (total / 2 ** 20)) if total else ''))
    say('      downloaded %.0f MB in %.0f s' % (got / 2 ** 20, time.time() - t0))


def install(say=print, source=None):
    """-> True when package_index\\echo000_bo4 is ready. source: a cod-name-db zip or folder already on disk (else it is downloaded)."""
    imp = importer()
    if not imp.is_file():
        say('!! the name database importer is missing (%s): extract the whole Greyhound folder again' % imp)
        return False
    work = Path(tempfile.mkdtemp(prefix='cw_namedb_'))
    final = common.echo000_dir()
    new = final.with_name(final.name + '.new')
    try:
        src = Path(source) if source else None
        if src is None or (src.is_file() and src.suffix.lower() == '.zip'):
            z = src
            if z is None:
                say('   downloading %s ...' % SITE)
                z = work / 'cod-name-db.zip'
                _download(z, say)
            say('   unpacking ...')
            with zipfile.ZipFile(z) as zf:
                zf.extractall(work / 'src')
            src = work / 'src'
            subs = [d for d in src.iterdir() if d.is_dir()]
            if len(subs) == 1 and not (src / 'csv').is_dir():
                src = subs[0]
        say('   building the name tables (Greyhound\'s importer) ...')
        shutil.rmtree(new, ignore_errors=True)
        # the importer needs lz4, which the bundled (embedded) Python has only in the BO3 plug-in's vendor folder, and an embedded Python ignores
        # PYTHONPATH (12-10 test: ModuleNotFoundError): Greyhound's importer is loaded HERE, with that folder on the path (the plug-in found by
        # its id: siblings.py)
        from .siblings import plugin_dir, missing_line
        mp = plugin_dir('cold-war-bo3-materials')
        p = mp / 'vendor' if mp is not None else None
        if p is not None and (p / 'lz4').is_dir():
            if str(p) not in sys.path:
                sys.path.append(str(p))
        else:
            try:
                import lz4.block  # noqa: F401
            except ImportError:
                say(missing_line('cold-war-bo3-materials', 'the name database (its vendor\\lz4: lz4 is not in this Python)'))
        import importlib.util
        spec = importlib.util.spec_from_file_location('cw_import_echo_bo4', str(imp))
        mod = importlib.util.module_from_spec(spec)
        try:
            spec.loader.exec_module(mod)
            rep = mod.convert(src, new)
            for f in rep.get('files', []):
                say('      %s: %s names' % (f.get('file'), format(f.get('entries', 0), ',')))
        except Exception as e:          # noqa: BLE001 - said below; nothing is swapped in
            say('!! the name tables were NOT built: %s: %s' % (type(e).__name__, e))
            return False
        if not all((new / f).is_file() for f in common.ECHO000_FILES):
            say('!! the name tables were NOT built completely in %s' % new)
            return False
        if final.exists():
            old = final.with_name(final.name + '.old')
            shutil.rmtree(old, ignore_errors=True)
            final.rename(old)
            new.rename(final)
            shutil.rmtree(old, ignore_errors=True)
        else:
            new.rename(final)
        ok = common.echo000_ready()
        say('   echo000 name database installed: %s' % final if ok else '!! the echo000 tables are not complete in %s' % final)
        return ok
    except Exception as e:          # noqa: BLE001 - said; the export goes on with Greyhound's bundled names
        say('!! the echo000 name database was NOT installed: %s: %s' % (type(e).__name__, e))
        return False
    finally:
        shutil.rmtree(work, ignore_errors=True)
        shutil.rmtree(new, ignore_errors=True)


def offer(say=print, ask=True):
    """the export window: echo000 installed -> use it; else ask (Y installs now) -> the name list in use"""
    if common.echo000_ready():
        use('echo000')
        return 'echo000'
    say('')
    say('NAME DATABASE: Greyhound\'s bundled names are used. The larger echo000 name database is NOT installed:')
    say('   with it about twice as many models, materials and pictures get their real names (better materials in the package).')
    say('   It is downloaded from %s and built here, once (a minute or two). Nothing else is changed.' % SITE)
    if ask and sys.stdin is not None and sys.stdin.isatty():
        try:
            a = input('   Type Y and press Enter to install it now, or just press Enter to go on with the bundled names: ')
        except (EOFError, KeyboardInterrupt):
            a = ''
        if a.strip().lower().startswith('y'):
            if install(say):
                use('echo000')
                return 'echo000'
            say('   -> going on with Greyhound\'s bundled names.')
    use('bundled')
    return 'bundled'
