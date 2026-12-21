"""One command for the live route: Greyhound exports the models of the running game straight in Black Ops 3's own model formats, then the set and
the drag-and-drop package are made from it.

    cw_bo3.py live (--names-file FILE | --name NAME ... | --glob PATTERN ... | --all) [--set NAME] [--out DIR] [--greyhound EXE]
                   [--largest-lod] [--jobs N] [--limit N] [--zip] [--dry-run]

What it runs (Greyhound's own command line; the game must be running with the map loaded, Greyhound only reads its memory):
    Greyhound.exe assets export --type model <selection> --model-format xmodel-bin --model-format xmodel-export --image-format png
                  --image-names --model-images --vertex-colors --all-lods --export-root <out>/greyhound_export --skip-existing --json
then  convert  on the folders Greyhound reports, and  package.  The models are not converted: Greyhound writes XMODEL_BIN / XMODEL_EXPORT and
they are passed through. Greyhound.exe is looked for in --greyhound, the environment variable GREYHOUND_EXE, and two folders above this plugin
(plugins/<this plugin> inside a Greyhound folder).
"""
from argparse import Namespace
import json
import os
import subprocess
import time
from pathlib import Path
from . import trace

PLUGIN = Path(__file__).resolve().parents[1]


def find_greyhound(given=None):
    for c in (given, os.environ.get('GREYHOUND_EXE'), PLUGIN.parents[1] / 'Greyhound.exe'):
        if c and Path(c).is_file():
            return Path(c)
    return None


def names_json(path, work):
    """Greyhound's --names-file is a JSON array of exact names. A plain text list (one name a line) is accepted here and rewritten as that
    (found 2026-11-26: a text list made Greyhound stop with a JSON parse error)."""
    path = Path(path).resolve()
    text = path.read_text(encoding='utf-8-sig', errors='replace')
    try:
        if isinstance(json.loads(text), list):
            return path
    except ValueError:
        pass
    names = [ln.strip() for ln in text.splitlines() if ln.strip() and not ln.lstrip().startswith(('#', '//'))]
    out = Path(work)
    out.mkdir(parents=True, exist_ok=True)
    out = out / (path.stem + '.names.json')
    out.write_text(json.dumps(names), encoding='utf8')
    return out


def command(exe, o, export_root):
    cmd = [str(exe), 'assets', 'export', '--type', 'model']
    for n in o.name or []:
        cmd += ['--name', n]
    for g in o.glob or []:
        cmd += ['--glob', g]
    if o.names_file:
        cmd += ['--names-file', str(names_json(o.names_file, export_root))]
    if o.all:
        cmd.append('--all')
    if o.limit:
        cmd += ['--limit', str(o.limit)]
    # --vertex-colors: the command line leaves them out unless asked, and every corner is then written white. Cold War multiplies the surface colour by
    # them and blends its decal layers by their alpha (first run against the running game, 2026-11-26: 7,380 corners of one column had alpha 0 offline
    # and 1 in the live export, so every dirt layer showed at full strength)
    cmd += ['--model-format', 'xmodel-bin'] + ([] if getattr(o, 'bin_only', False) else ['--model-format', 'xmodel-export']) + ['--image-format', 'png', '--image-names', '--model-images', '--vertex-colors',
            '--largest-lod' if o.largest_lod else '--all-lods', '--export-root', str(export_root), '--skip-existing', '--json']
    if not os.environ.get('CWBO3_LOCAL_IMAGES'):          # one shared pictures folder, each picture written once (see the measurement in run())
        cmd += ['--global-images', '--flat-materials']
    if o.jobs:
        cmd += ['--jobs', str(o.jobs)]
    if getattr(o, 'name_db', None):          # names taken from a Map Kit cache were resolved with this name list: the export must list models the same way
        cmd += ['--bo4-name-database', str(o.name_db)]          # (first whole-map run, 2026-11-26: 43 of 512 placed models did not match without it)
    return cmd


def text_needed(folders):
    """the models (by name) whose levels have to be rewritten as text: more than one bone, a vertex naming a bone that is not there, or a
    material name the GDT writes differently. Read from the info files Greyhound wrote beside the binary levels."""
    from . import convert, models
    trace.begin('finding the models whose levels must be written as text (reading Greyhound\'s info file of every level)', 'live.text_needed')
    try:
        return _text_needed(folders, convert, models)
    finally:
        trace.end()


def _text_needed(folders, convert, models):
    """Read on 16 threads at once: it is ~13,000 small info files, and one after another they took 2 min 44 s (mp_sm_amsterdam 2026-11-27)."""
    from concurrent.futures import ThreadPoolExecutor
    trace.item('listing the exported model folders')
    found = models.find(folders)

    def one(job):
        (d, name), levels = job
        for n, b in levels['bin'].items():
            if n in levels['export']:
                continue
            info = models.level_info(b)
            if info is None:
                return name          # no facts about this level: its text is the only way to know
            faces, bones, mats, top, most, bb = info
            row = dict(bones=bones, top=top)
            if (faces and models.needs_one_bone(row)) or any(convert.short(convert.safe(m.split('/', 1)[-1])) != m for m in mats):
                return name
        return None
    need = set()
    jobs = list(found.items())
    with ThreadPoolExecutor(max_workers=16) as ex:
        for k, r in enumerate(ex.map(one, jobs)):
            trace.item(k + 1, len(jobs), jobs[k][0][1])
            if r:
                need.add(r)
    return need


def result_json(text):
    """Greyhound's result object out of what it printed. A plug-in that Greyhound runs after the export may print lines of its own in front of it
    (found on the first run against the running game, 2026-11-26: one status line was enough to lose the whole result)."""
    for ln in text.splitlines():
        ln = ln.strip()
        if ln.startswith('{') and ln.endswith('}'):
            try:
                return json.loads(ln)
            except ValueError:
                pass
    return json.loads(text)


def complete_on_disk(a):
    """a model of Greyhound's report: is every level of detail the game has for it on disk, none of them empty?"""
    d = Path(a.get('output_directory') or '')
    try:
        bins = [f for f in d.iterdir() if f.suffix.upper() == '.XMODEL_BIN']
        want = int(a.get('source_lod_count') or 0)
        return bool(bins) and want > 0 and len(bins) >= want and all(f.stat().st_size > 0 for f in bins)
    except (OSError, ValueError, TypeError):
        return False


def watched(cmd, exe, export_root, say, what, every=30.0):
    """Greyhound, with a line every half minute while it works (it prints nothing itself until it is done): how many models are on disk so far."""
    import threading
    stop, t0 = threading.Event(), time.time()

    total = None          # how many models were asked for (the names file), so the line can say "N of M"
    try:
        if '--names-file' in cmd:
            total = len(json.loads(Path(cmd[cmd.index('--names-file') + 1]).read_text(encoding='utf8')))
    except (OSError, ValueError, IndexError):
        total = None

    def count():
        """(model files, models, newest model): every detail level of a model is a file of its own; the models are their folders"""
        try:
            files = list(Path(export_root).rglob('*.modelinfo.json'))
            newest = max(files, key=lambda f: f.stat().st_mtime).parent.name if files else ''
            return len(files), len({f.parent for f in files}), newest
        except (OSError, ValueError):
            return None

    before = count() or (0, 0, '')
    from . import trace
    trace.begin(what, 'Greyhound.exe ' + ' '.join(str(c) for c in cmd[1:3]))          # its NOW lines: model N of M and the newest one written

    def beat():
        while not stop.wait(min(every, 10.0)):
            c = count()
            if c is not None:
                files, models = max(0, c[0] - before[0]), max(0, c[1] - before[1])
                trace.item(models, total, '%s (%d detail-level files so far)' % (c[2], files))

    th = threading.Thread(target=beat, daemon=True)
    th.start()
    env = dict(os.environ, CWBO3_AUTO='off', GREYHOUND_MODEL_INFO='1')
    try:
        try:          # through the one Greyhound process of this run (the Map Kit's ghserve): no new game attach for this call
            from .world import _mapkit
            _mapkit()
            from mapkit_core import ghserve
        except Exception:          # noqa: BLE001 - without the Map Kit: a process of its own, as before
            ghserve = None
        if ghserve is not None:
            from types import SimpleNamespace
            code, out, err, how = ghserve.run(exe, [str(c) for c in cmd[1:]], timeout=6 * 3600, env=env)
            if how != 'process':
                if 'new attach' in str(how):
                    say('   (Greyhound connected to the game: %s)' % how)
            return SimpleNamespace(returncode=code, stdout=out, stderr=err)
        return subprocess.run(cmd, cwd=str(exe.parent), capture_output=True, text=True, encoding='utf8', errors='replace', env=env)
    finally:
        stop.set()
        trace.end()
        th.join(timeout=5)


@trace.step('the models: Greyhound export, then materials, pictures and models for Black Ops 3')
def run(o, convert, package, say=print):
    if not (o.name or o.glob or o.names_file or o.all):
        say('nothing selected: give --names-file, --name, --glob or --all')
        return 2
    exe = find_greyhound(o.greyhound)
    name = o.set or 'cw_live_' + time.strftime('%Y%m%d_%H%M%S')
    out = Path(o.out).resolve() if o.out else Path.cwd() / name
    export_root = out / 'greyhound_export'
    cmd = command(exe or 'Greyhound.exe', o, export_root)
    if o.dry_run or not exe:
        say('Greyhound would be run as:\n   ' + ' '.join('"%s"' % c if ' ' in c else c for c in cmd))
        say('then: convert the folders it reports -> %s  and  %s' % (out / name, out / (name + '_bo3_package')))
        if not exe:
            say('Greyhound.exe not found: pass --greyhound <path>, or set GREYHOUND_EXE')
            return 0 if o.dry_run else 2
        return 0
    out.mkdir(parents=True, exist_ok=True)
    t = time.time()
    # Each model written ONCE (the default since 2026-11-27): the binary levels of every model, then the text levels only of the few models
    # that must be rewritten (more than one bone, or material names the GDT writes differently: text_needed reads Greyhound's info files).
    # Writing both formats for every model doubled the bytes and added a third of the files on a disk-bound step (mp_sm_amsterdam: 12,734
    # text levels beside 12,733 binary ones). CWBO3_BIN_ONLY=0 writes both for every model, as before.
    two_pass = os.environ.get('CWBO3_BIN_ONLY', '1') != '0' and not o.dry_run
    if two_pass:
        o.bin_only = True
        cmd = command(exe, o, export_root)
    j, saved = None, out / 'greyhound_export.json'
    if saved.is_file() and not getattr(o, 'fresh', False):          # this folder's read of the game already finished: continue from it
        try:
            j = json.loads(saved.read_text(encoding='utf8'))
            if not any(Path(a_['output_directory']).is_dir() for a_ in j.get('assets', []) if a_.get('output_directory')):
                j = None
        except (ValueError, KeyError, OSError):
            j = None
        if j is not None:
            say('Continuing from the models already read from the game in this folder (the game is not needed for this step).')
    if j is None:
        r = watched(cmd, exe, export_root, say, 'exporting the models for Black Ops 3 (meshes, materials, pictures)')          # the set is made here, with this name; Greyhound's own automatic run stands down
        try:
            j = result_json(r.stdout)
        except ValueError:
            say('Greyhound did not export (exit %s). Is Cold War running with the map loaded?\n%s' % (r.returncode, (r.stdout + r.stderr)[-600:]))
            return 2
        saved.write_text(json.dumps(j, indent=1), encoding='utf8')
    c = j.get('counts') or {}
    # Greyhound calls a model "failed" when anything about it went wrong, also when only one of its pictures could not be written. A model whose
    # every level of detail is on disk is a whole model: it is used (its materials say themselves which picture is missing), and it is said.
    # A model the game lists twice (loaded from two zones) was exported by both copies into one folder by older Greyhound builds; one copy
    # "failed" on the other's open files although the other wrote every file (mp_sm_amsterdam 2026-11-27: all 24 "failed" were such twins).
    # Greyhound now exports one copy per name; for an older build the twin is said for what it is.
    done_names = {a.get('name') for a in j.get('assets', []) if a.get('status') in ('exported', 'skipped')}
    twins = [a for a in j.get('assets', []) if a.get('status') == 'failed' and a.get('name') in done_names]
    if twins:
        say('%d models are listed twice by the game (loaded from two zones): one copy exported each of them, the other copy is not needed (%s%s)' % (
            len(twins), ', '.join(a['name'] for a in twins[:8]), ' ...' if len(twins) > 8 else ''))
    rescued = [a for a in j.get('assets', []) if a.get('status') == 'failed' and a not in twins and a.get('type', 'model') == 'model' and complete_on_disk(a)]
    if rescued:
        say('!! %d models Greyhound reported as FAILED have every level of detail on disk; they are used, but their materials may miss a picture '
            '(the material report names any picture that is missing; Greyhound said only: %s): %s%s' % (
                len(rescued), '; '.join(sorted({str(a.get('error')) for a in rescued}))[:200], ', '.join(a['name'] for a in rescued[:8]), ' ...' if len(rescued) > 8 else ''))
    folders = sorted({a['output_directory'] for a in j.get('assets', []) if (a.get('status') in ('exported', 'skipped') or a in rescued) and a.get('output_directory')})
    say('Greyhound: %s matched, %s exported, %s already there, %s failed (%.0f s)' % (c.get('matched'), c.get('exported'), c.get('skipped'), c.get('failed'), time.time() - t))
    # (2026-12-17, cp_ger_hub) Greyhound refuses a model the game swapped for its stand-in box after leaving the map; the map export takes them from the game files
    swapped = [a['name'] for a in j.get('assets', []) if str(a.get('error') or '').startswith('REPLACED BY THE GAME')]
    if swapped:
        say('!! %d MODELS WERE SWAPPED BY THE GAME for its stand-in box while Greyhound read them: did Cold War leave the map? They are NOT used; '
            'the map export takes them from the game files instead (%s%s)' % (len(swapped), ', '.join(swapped[:6]), ' ...' if len(swapped) > 6 else ''))
    if not folders:
        say('nothing was exported: %s' % (j.get('error') or 'no model matched the selection'))
        return 2
    if two_pass:
        need = text_needed(folders)
        if need:
            nf2 = out / 'models_needing_text.json'
            nf2.write_text(json.dumps(sorted(need)), encoding='utf8')
            o2 = Namespace(**dict(vars(o), names_file=str(nf2), name=None, glob=None, all=False, limit=None, bin_only=False))
            t2 = time.time()
            r2 = watched(command(exe, o2, export_root), exe, export_root, say, 'writing the text version of the %d models that need it' % len(need))
            try:
                c2 = (result_json(r2.stdout).get('counts') or {})
                say('Greyhound, second pass (text of the %d models that are rewritten: bones or material names): %s exported, %s failed (%.0f s)'
                    % (len(need), c2.get('exported'), c2.get('failed'), time.time() - t2))
            except ValueError:
                say('!! THE SECOND PASS DID NOT RUN (exit %s): %d models that need one bone or renamed materials are written as the game has them and are marked REVIEW in the report. '
                    'Is Cold War still running with the map loaded?' % (r2.returncode, len(need)))
    roots = sorted({str(Path(f).parent / '_images') for f in folders if (Path(f).parent / '_images').is_dir()})
    # with a shared pictures folder the material texts are beside it (_mat_info), not inside the model folders
    info = sorted({str(Path(f).parent / '_mat_info') for f in folders if (Path(f).parent / '_mat_info').is_dir()})
    trace.begin('converting materials, pictures and models for Black Ops 3', 'convert.run')
    try:
        res = convert.run(list(folders) + info, out / name, name, image_roots=roots, say=say)
    finally:
        trace.end()
    trace.begin('making the part package', 'package.build')
    try:
        package.build(out / name, name, out, source='a live Greyhound export', reports=[out / name / 'material_report.json', out / 'greyhound_export.json'], zip_=o.zip)
    finally:
        trace.end()
    return 0 if not res['image_failures'] else 2
