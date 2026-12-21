r"""Greyhound's update button (2026-12-13; moved out of the Map Kit into its own plug-in 2026-12-21; Diagnostics > Check for updates). Checks ONLY when the user clicks.

The user: "i also want greyhound to have a update button ... so users don't have to leave Greyhound ... and they retain their settings".

    check()      -> JSON for the card: this build, the newest release on GitHub (update.json: "repo"), newer or not
    update()     -> (its own window) download the newest release zip, verify its SHA-256 (the .sha256 asset), unpack it beside this
                    Greyhound, write a plan and hand over to tools\update_swap.ps1 (copied to TEMP: this folder is renamed, and the
                    bundled Python inside it must have exited); the helper closes Greyhound, puts the new build in THIS folder's place
                    (same path: shortcuts keep working), moves the user's own files over, REMOVES the old build (2026-12-14, the
                    user: "the older version should no longer exist after an update"; the user's copies of files the new build also
                    ships go to kept_from_old_version\ first) and starts the new one
    rollback()   -> (its own window) the same swap with a previous version - only when one is still beside this Greyhound (updates
                    before 2026-12-14 kept it; the card no longer offers it)

What is the user's (carried over): every file or folder in this Greyhound that its RELEASE-MANIFEST.json does NOT list - settings
(greyhound.json, plugins\*\settings.json, tools\local_paths.json), plugin_data (export list), caches, exports, the Oodle DLL each user adds,
anything else they put there. The release zip never contains those (package_test_release.py leaves them out), so nothing is overwritten.
A Greyhound without RELEASE-MANIFEST.json (a developer's build folder) is never swapped.
Always the FULL release zip (the user: no small update zips). Refused while an export runs.
"""
import datetime
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
import zipfile
from pathlib import Path

KIT = Path(__file__).resolve().parent             # plugins\greyhound-updater (found by this file, never by a folder name)
ROOT = KIT.parents[1]                              # the Greyhound folder (plugins\..)
CONF = KIT / 'update.json'
SWAP = KIT / 'tools' / 'update_swap.ps1'
UA = 'Greyhound-updater'                           # nothing about the user or the PC goes out
PREVIOUS = ' (previous version)'
STAGE = '.update-new'


def root():
    return Path(os.environ.get('CWBO3_UPDATE_ROOT') or os.environ.get('GREYHOUND_DIR') or ROOT)          # tests: a copy of Greyhound


def config():
    try:
        return json.loads(CONF.read_text(encoding='utf8'))
    except (OSError, ValueError):
        return {}


def local():
    """this build: RELEASE-MANIFEST.json (package label, made, files) or None"""
    try:
        return json.loads((root() / 'RELEASE-MANIFEST.json').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None


def _get(url, timeout=30):
    req = urllib.request.Request(url, headers={'User-Agent': UA, 'Accept': 'application/vnd.github+json'})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def latest():
    """the newest release: dict(label, tag, published, notes, zip_url, zip_size, sha_url) or raises RuntimeError with a sentence"""
    feed = os.environ.get('CWBO3_UPDATE_FEED')          # tests: a local file shaped like GitHub's answer
    repo = config().get('repo')
    try:
        if feed:
            rel = json.loads(Path(feed).read_text(encoding='utf8'))
        elif repo:
            rel = json.loads(_get('https://api.github.com/repos/%s/releases/latest' % repo))
        else:
            raise RuntimeError('no update source is set (plugins\\greyhound-updater\\update.json)')
    except RuntimeError:
        raise
    except Exception as e:          # noqa: BLE001 - said to the user
        if getattr(e, 'code', None) == 404:
            raise RuntimeError('no release is published yet on %s' % repo)
        raise RuntimeError('GitHub could not be reached (%s)' % e)
    assets = rel.get('assets') or []
    z = next((a for a in assets if a.get('name', '').lower().endswith('.zip') and a.get('name', '').lower().startswith('greyhound')), None)
    if z is None:
        raise RuntimeError('the newest release (%s) has no Greyhound zip attached' % rel.get('tag_name'))
    s = next((a for a in assets if a.get('name', '').lower() == z['name'].lower() + '.sha256'), None)
    return dict(label=z['name'][:-4], tag=rel.get('tag_name') or '', published=rel.get('published_at') or '', notes=rel.get('body') or '',
                zip_url=z.get('browser_download_url'), zip_size=int(z.get('size') or 0), sha_url=s.get('browser_download_url') if s else None)


def _utc(text, local_time=False):
    try:
        d = datetime.datetime.fromisoformat(text.replace('Z', '+00:00'))
    except (ValueError, AttributeError):
        return None
    if d.tzinfo is None:
        d = d.astimezone() if local_time else d.replace(tzinfo=datetime.timezone.utc)          # 'made' is the builder's local time
    return d.astimezone(datetime.timezone.utc)


def page():
    """the What's new page of update.json ("page"), or '' - only an https address is ever opened"""
    p = str(config().get('page') or '')
    return p if p.startswith('https://') else ''


def check():
    """-> dict for the card (always ok=True with a sentence when something is missing)"""
    me = local()
    out = dict(ok=True, current=(me or {}).get('package') or '', made=(me or {}).get('made') or '', can_update=me is not None,
               newer=False, latest='', size_mb=0.0, notes='', message='', folder=str(root()), page=page())
    try:
        r = latest()
    except RuntimeError as e:
        out['message'] = str(e)
        return out
    out.update(latest=r['label'], size_mb=round(r['zip_size'] / 2 ** 20, 1), notes='\n'.join(r['notes'].splitlines()[:12]), published=r['published'])
    if me is None:
        out['newer'] = True
        out['message'] = 'This Greyhound was not unzipped from a release (no RELEASE-MANIFEST.json): download %s from GitHub by hand.' % r['label']
        return out
    if r['label'] == me.get('package'):
        out['message'] = 'Greyhound is up to date.'
        return out
    a, b = _utc(r['published']), _utc(me.get('made') or '', local_time=True)
    out['newer'] = a is None or b is None or a > b
    out['message'] = ('%s is available (%.0f MB).' % (r['label'], out['size_mb'])) if out['newer'] else \
        'The newest release (%s) is older than this build: nothing to do.' % r['label']
    return out


def carry_list(manifest, folder):
    """the user's files: every path in folder that the release manifest does not list, as few entries as possible (a whole folder when
    nothing of the release is inside it). Never the update's own staging folders."""
    shipped = set((manifest or {}).get('files') or {}) | {'RELEASE-MANIFEST.json'}
    dirs = set()
    for f in shipped:
        parts = f.split('/')
        for i in range(1, len(parts)):
            dirs.add('/'.join(parts[:i]))
    out = []

    def walk(d, rel):
        for p in sorted(d.iterdir(), key=lambda x: x.name.lower()):
            r = (rel + '/' + p.name) if rel else p.name
            if p.is_dir() and not p.is_symlink():
                if r in dirs:
                    walk(p, r)
                elif any(x.is_file() for x in p.rglob('*')):          # an empty folder carries nothing
                    out.append(r)
            elif r not in shipped:
                out.append(r)
    walk(Path(folder), '')
    return out


def _download(url, dst, size, say):
    req = urllib.request.Request(url, headers={'User-Agent': UA})
    done, last = 0, -1
    with urllib.request.urlopen(req, timeout=60) as r, open(dst, 'wb') as f:
        while True:
            b = r.read(1 << 20)
            if not b:
                break
            f.write(b)
            done += len(b)
            pct = int(100 * done / size) if size else -1
            if pct // 5 != last // 5:
                say('   downloading ... %d%% (%.0f of %.0f MB)' % (pct, done / 2 ** 20, size / 2 ** 20))
                last = pct
    return done


def _fetch(url, dst, size, say):
    if url.startswith('file:') or os.path.isfile(url):          # tests
        src = Path(url[5:].lstrip('/')) if url.startswith('file:') else Path(url)
        shutil.copyfile(src, dst)
        return dst.stat().st_size
    return _download(url, dst, size, say)


def _sha256(p):
    h = hashlib.sha256()
    with open(p, 'rb') as f:
        for b in iter(lambda: f.read(1 << 20), b''):
            h.update(b)
    return h.hexdigest()


def _launch(plan, say, wait=False):
    tmp = Path(tempfile.gettempdir()) / 'greyhound_update'
    tmp.mkdir(parents=True, exist_ok=True)
    pf = tmp / 'plan.json'
    pf.write_text(json.dumps(plan, indent=1), encoding='utf8')
    ps = tmp / 'update_swap.ps1'
    shutil.copyfile(SWAP, ps)
    cmd = ['powershell.exe', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', str(ps), '-Plan', str(pf)]
    if wait:          # tests
        return subprocess.run(cmd, capture_output=True, text=True, errors='replace')
    subprocess.Popen(cmd, creationflags=getattr(subprocess, 'CREATE_NEW_CONSOLE', 0x10), close_fds=True, cwd=str(tmp))
    say('The update window takes over: Greyhound closes, the new build takes its place, your settings and exports move over, and the new '
        'Greyhound starts. Nothing to do here.')
    return None


def _image(pid):
    """the program name of a running process (lower case), or '' when no process has this PID"""
    try:
        r = subprocess.run(['tasklist', '/FI', 'PID eq %d' % int(pid), '/FO', 'CSV', '/NH'], capture_output=True, text=True, timeout=15,
                           creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    except (OSError, subprocess.SubprocessError, ValueError):
        return ''
    line = (r.stdout or '').strip().splitlines()
    return line[0].split('","')[0].strip('"').lower() if line and line[0].startswith('"') else ''


def export_running():
    """True when any plug-in has an export running: a plug-in that runs one keeps export_running.json (with its "python_pid") in its data
    folder. Read only; a record whose Python is gone does not count. (Same answer the Map Kit's own check gave, without knowing the Map Kit.)"""
    folders = []
    dr = os.environ.get('GREYHOUND_PLUGIN_DATA_ROOT')
    if dr and Path(dr).is_dir():
        folders += [p for p in Path(dr).iterdir() if p.is_dir()]
    pl = root() / 'plugins'
    if pl.is_dir():
        folders += [p / 'plugin_data' for p in pl.iterdir() if (p / 'plugin_data').is_dir()]
    seen = set()
    for f in folders:
        rec = f / 'export_running.json'
        if str(rec).lower() in seen or not rec.is_file():
            continue
        seen.add(str(rec).lower())
        try:
            pid = int(json.loads(rec.read_text(encoding='utf8')).get('python_pid') or 0)
        except (OSError, ValueError, TypeError):
            continue
        if pid and _image(pid).startswith('python'):
            return True
    return False


def update(say=print, wait=False):
    """the Update button's window -> 0 when the hand-over started"""
    me = local()
    if me is None:
        say('!! NOT UPDATED: this Greyhound was not unzipped from a release (no RELEASE-MANIFEST.json); it is never replaced by the updater.')
        return 2
    if export_running():
        say('!! NOT UPDATED: an export is running. Let it finish (or stop it on the export card), then press Update again.')
        return 3
    try:
        r = latest()
    except RuntimeError as e:
        say('!! NOT UPDATED: %s' % e)
        return 4
    if r['label'] == me.get('package'):
        say('Greyhound is up to date (%s).' % r['label'])
        return 0
    if not r['sha_url']:
        say('!! NOT UPDATED: the release %s has no %s.sha256 attached, so the download could not be checked.' % (r['tag'], r['label']))
        return 5
    here = root()
    tmp = Path(tempfile.gettempdir()) / 'greyhound_update'
    tmp.mkdir(parents=True, exist_ok=True)
    say('Updating %s -> %s (%.0f MB, the full release)' % (me.get('package'), r['label'], r['zip_size'] / 2 ** 20))
    z = tmp / (r['label'] + '.zip')
    shf = tmp / (r['label'] + '.zip.sha256')
    _fetch(r['sha_url'], shf, 0, say)
    want = shf.read_text(encoding='utf8', errors='replace').split()[0].lower() if shf.stat().st_size else ''
    if not (z.is_file() and _sha256(z) == want):
        _fetch(r['zip_url'], z, r['zip_size'], say)
    got = _sha256(z)
    if got != want:
        say('!! NOT UPDATED: the download does not match its published SHA-256 (%s vs %s). Nothing was changed.' % (got[:12], want[:12]))
        return 6
    say('   the download matches its SHA-256 (%s...)' % want[:12])
    stage = here.parent / (here.name + STAGE)
    if stage.exists():
        shutil.rmtree(stage)          # a stage an earlier update left behind (the updater's own folder)
    say('   unpacking beside this Greyhound: %s' % stage)
    with zipfile.ZipFile(z) as zf:
        zf.extractall(stage)
    inner = stage / 'Greyhound'
    if not (inner / 'Greyhound.exe').is_file() or not (inner / 'RELEASE-MANIFEST.json').is_file():
        say('!! NOT UPDATED: the zip has no Greyhound\\Greyhound.exe with its RELEASE-MANIFEST.json. Nothing was changed.')
        return 7
    carry = carry_list(me, here)
    say('   your own files and folders that move over (%d): %s' % (len(carry), ', '.join(carry[:12]) + (' ...' if len(carry) > 12 else '')))
    plan = dict(mode='update', old=str(here), incoming=str(inner), stage=str(stage), park=str(here.parent / (here.name + PREVIOUS)),
                carry=carry, start=not wait, label_from=me.get('package'), label_to=r['label'], pid=os.getpid())
    res = _launch(plan, say, wait)
    if res is not None:          # tests: the helper ran here
        say(res.stdout + res.stderr)
        return res.returncode
    return 0


def rollback(say=print, wait=False):
    """the Roll back button's window: the previous version back in this folder's place, the user's files moved back"""
    here = root()
    prev = here.parent / (here.name + PREVIOUS)
    try:
        pm = json.loads((prev / 'RELEASE-MANIFEST.json').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        say('!! NOT ROLLED BACK: there is no previous version beside this Greyhound (%s).' % prev)
        return 2
    me = local()
    carry = carry_list(me, here)
    plan = dict(mode='rollback', old=str(here), incoming=str(prev), stage='', park=str(here.parent / (here.name + ' (rolled back)')),
                park_final=str(prev), carry=carry, start=not wait, label_from=(me or {}).get('package'), label_to=pm.get('package'), pid=os.getpid())
    say('Rolling back %s -> %s' % ((me or {}).get('package'), pm.get('package')))
    res = _launch(plan, say, wait)
    if res is not None:
        say(res.stdout + res.stderr)
        return res.returncode
    return 0


def last_result():
    """what the last update / roll back did (for the card), or None"""
    try:
        return json.loads((root() / 'plugins' / 'greyhound-updater' / 'plugin_data' / 'update_result.json').read_text(encoding='utf-8-sig'))
    except (OSError, ValueError):
        return None
