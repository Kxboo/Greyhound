"""Models a map export did not get from the running game, taken from a set that was exported earlier.

A whole-map export places every model of the map. A model the game did not give (not loaded, not found by its name, the game closed) used to
leave its placements out of the map. Here those models are looked for in sets already on disk: the offline exporter's sets, or any set or
package this plugin made. What a model needs is taken as it is: its model files, the definitions of the model, of its materials and of their
pictures, and the picture files. Files keep the paths they have in their set, so a PC that already has that set installed copies nothing twice,
and a definition the package already has is not written a second time (one name, one definition).

Where the sets are is never written in a script:
    cw_bo3.py map ... --fill-from FOLDER [--fill-from FOLDER ...]       a set, a package, or a folder of sets
    CWBO3_OFFLINE_SETS  (or "offline_sets" in tools/local_paths.json)   the same, as a standing choice on this PC

A set says which materials a model uses in its report (gallery_report.json: models[].materials) or in the model text beside the model file
(XMODEL_EXPORT). A set that says neither cannot be used to fill; the model is then listed as not found, with that reason.
"""
import json
import os
import re
import subprocess
import shutil
import sys
from pathlib import Path
from . import trace

PLUGIN = Path(__file__).resolve().parents[1]

ENTRY = re.compile(r'^\t"([^"\n]+)" \( "(\w+)\.gdf" \)\n\t\{\n(.*?)^\t\}[ \t]*$', re.S | re.M)
KV = re.compile(r'^\t\t"([^"\n]+)" "([^"\n]*)"', re.M)
MODEL_FILE = re.compile(r'(?i)\.xmodel_(bin|export)$')


def _rel(value):
    """a path as a GDT writes it (doubled backslashes) -> path parts"""
    return [p for p in re.split(r'[\\/]+', value) if p]


M60 = (1 << 60) - 1
HASH_NAME = re.compile(r'(?:xmodel|hash)_([0-9a-f]+)', re.I)


def name_hash(name):
    """Cold War's number of a model name (the number an unnamed placement carries): 64-bit FNV-1a of the lower-case name, 60 bits kept"""
    v = 0xcbf29ce484222325
    for c in name.lower().replace(chr(92), '/').encode():
        v = ((v ^ c) * 0x100000001b3) & 0xffffffffffffffff
    return v & M60


class Source:
    """One exported set: a folder laid out like the game folder (source_data, model_export, texture_assets), or a package with that under bo3."""

    def __init__(self, root):
        root = Path(root)
        self.root = root
        self.base = root / 'bo3' if (root / 'bo3' / 'source_data').is_dir() else root
        self.name = root.name[:-len('_bo3_package')] if root.name.endswith('_bo3_package') else root.name
        self._entries = None
        self._materials = None
        self._renames = {}
        self._folders = None

    def usable(self):
        return (self.base / 'source_data').is_dir() and any((self.base / 'source_data').rglob('*.gdt'))

    def model_folders(self):
        """lower-case model names this set has files for: a quick look that reads no definition file"""
        if self._folders is None:
            self._folders = set()
            me = self.base / 'model_export'
            if me.is_dir():
                for d in me.iterdir():
                    if d.is_dir():
                        self._folders.update(x.name.lower() for x in d.iterdir() if x.is_dir())
        return self._folders

    def find(self, wanted):
        """{wanted lower-case name: the name this set has it under}: the same name, or the one the set gave it because Black Ops 3 itself
        has a model of that name (the offline exporter then writes <name>_cw and records the pair in its report)"""
        self._report()
        folders = self.model_folders()
        out = {}
        by_hash = None
        for low in wanted:
            a = low if low in folders else self._renames.get(low)
            if a not in folders:          # a placement that knows its model only by number (xmodel_<hex>): the set has it under its real name
                m = HASH_NAME.fullmatch(low)
                if m:
                    if by_hash is None:
                        by_hash = {}
                        for f in folders:
                            by_hash.setdefault(name_hash(f), f)
                            if f.endswith('_cw'):
                                by_hash.setdefault(name_hash(f[:-3]), f)
                    a = by_hash.get(int(m.group(1), 16) & M60)
            if a in folders:
                out[low] = a
        return out

    def entries(self):
        """(type, lower-case name) -> (name, type, the entry's text, its keys)"""
        if self._entries is None:
            self._entries = {}
            for g in sorted((self.base / 'source_data').rglob('*.gdt')):
                text = g.read_text(encoding='utf8', errors='replace')          # line ends come in as \n
                for m in ENTRY.finditer(text):
                    self._entries.setdefault((m.group(2).lower(), m.group(1).lower()), (m.group(1), m.group(2), m.group(0), dict(KV.findall(m.group(3)))))
        return self._entries

    def _report(self):
        """the set's own report, read once: which materials each model uses, and which models it renamed"""
        if self._materials is None:
            self._materials = {}
            for f in (self.base / 'gallery_report.json', self.root / 'report' / 'gallery_report.json', self.root / 'gallery_report.json'):
                if f.is_file():
                    try:
                        d = json.loads(f.read_text(encoding='utf8'))
                        for row in d.get('models') or []:
                            if isinstance(row.get('materials'), list):
                                self._materials[str(row.get('model', '')).lower()] = [str(x) for x in row['materials']]
                        for r in d.get('renamed_to_avoid_existing_assets') or []:
                            if isinstance(r, (list, tuple)) and len(r) == 3 and r[0] == 'xmodel':
                                self._renames[str(r[1]).lower()] = str(r[2]).lower()
                    except (ValueError, OSError):
                        pass
                    break

    def materials_of(self, model, files):
        """the material names a model uses, or None when the set does not say"""
        self._report()
        if model.lower() in self._materials:
            return self._materials[model.lower()]
        names = []
        for f in files:          # the model text beside the model file names its materials
            t = f.with_suffix('.XMODEL_EXPORT')
            if t.is_file():
                for n in re.findall(r'^MATERIAL \d+ "([^"]+)"', t.read_text(encoding='utf8', errors='replace'), re.M):
                    if n not in names:
                        names.append(n)
        return names or None


def sources(paths):
    """the sets under the given folders: each folder is a set, a package, or a folder of them; earlier backups of a set are not looked at"""
    out, seen = [], set()
    for p in paths:
        p = Path(p)
        if not p.is_dir():
            continue
        cands = [p] if Source(p).usable() else sorted(x for x in p.iterdir() if x.is_dir())
        for c in cands:
            if '.before_' in c.name or c.name.startswith(('_', '.')) or str(c.resolve()).lower() in seen:
                continue
            s = Source(c)
            if s.usable():
                seen.add(str(c.resolve()).lower())
                out.append(s)
    return out


def defined(bo3):
    """(type, lower-case name) of everything the GDTs under this game-folder tree define"""
    out = set()
    sd = Path(bo3) / 'source_data'
    for g in sorted(sd.rglob('*.gdt')) if sd.is_dir() else []:
        for m in re.finditer(r'^\t"([^"\n]+)" \( "(\w+)\.gdf" \)', g.read_text(encoding='utf8', errors='replace'), re.M):
            out.add((m.group(2).lower(), m.group(1).lower()))
    return out


@trace.step('looking for models the game did not give in sets exported earlier')
def take(wanted, paths, bo3, gdt_name, place, say=print):
    """wanted: model names the map places and the package does not have. paths: where sets may be. bo3: the package's game-folder tree.
    place(src, dst): puts one file. -> ({model name: its Black Ops 3 name}, {model name: why not}, [notes], [definition texts written])"""
    got, why, notes, texts = {}, {}, [], []
    left = {n.lower(): n for n in wanted}
    if not left:
        return got, why, notes, texts
    srcs = sources(paths)
    if not srcs:
        return got, {n: 'no earlier exported set was given to look in (--fill-from, or "offline_sets" in tools/local_paths.json)' for n in wanted}, notes, texts
    have = defined(bo3)
    ranked = sorted(((s.find(left), s) for s in srcs), key=lambda x: -len(x[0]))          # the set that has most of them first
    chunks, files_n, per_set = [], 0, {}
    for hits, s in ranked:
        hits = {k: v for k, v in hits.items() if k in left}
        if not hits:
            continue
        ents = s.entries()
        for low in sorted(hits):
            e = ents.get(('xmodel', hits[low]))
            if e is None:
                continue
            name = left[low]
            model_files = [s.base / 'model_export' / Path(*_rel(v)) for v in e[3].values() if MODEL_FILE.search(v)]
            missing = [f.name for f in model_files if not f.is_file()]
            if not model_files or missing:
                why[name] = 'the set %s names model files it does not have (%s)' % (s.name, ', '.join(missing[:2]) or 'none named')
                continue
            mats = s.materials_of(e[0], model_files)
            if mats is None:
                why[name] = 'the set %s does not say which materials the model uses (no report, no model text)' % s.name
                continue
            add, put = [e], [(f, Path('model_export') / f.relative_to(s.base / 'model_export')) for f in model_files]
            for mn in mats:
                me = ents.get(('material', mn.lower()))
                if me is None:
                    if ('material', mn.lower()) not in have:
                        notes.append('%s: material %s is not defined in the set %s (a material of the game itself, or one that set took from the install)' % (name, mn, s.name))
                    continue
                add.append(me)
                for v in me[3].values():
                    ie = ents.get(('image', v.lower()))
                    if ie is None:
                        continue
                    add.append(ie)
                    base = ie[3].get('baseImage') or ''
                    if base:
                        f = s.base / Path(*_rel(base))
                        if f.is_file():
                            put.append((f, Path(*_rel(base))))
                        else:
                            notes.append('%s: picture file %s of material %s is not in the set %s' % (name, Path(*_rel(base)).name, mn, s.name))
            for a in add:          # one name, one definition: what the package (or an earlier model here) defines is not written again
                key = (a[1].lower(), a[0].lower())
                if key not in have:
                    have.add(key)
                    chunks.append(a[2])
            for f, rel in put:
                dst = Path(bo3) / rel
                if not dst.exists():
                    place(f, dst)
                    files_n += 1
            got[name] = e[0]
            why.pop(name, None)
            per_set[s.name] = per_set.get(s.name, 0) + 1
            del left[low]
    for low, name in left.items():
        why.setdefault(name, 'not in any earlier exported set that was looked in (%s)' % ', '.join(s.name for s in srcs[:6]))
    if chunks:
        text = '{\n' + '\n'.join(chunks) + '\n}\n'
        out = Path(bo3) / 'source_data' / (gdt_name + '.gdt')
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(text.replace('\r\n', '\n').replace('\n', '\r\n').encode('utf8'))
        texts.append(text)
    if got:
        say('   %d models the game did not give were taken from earlier exported sets (%s): %d definitions, %d files' % (
            len(got), ', '.join('%s: %d' % kv for kv in sorted(per_set.items())), len(chunks), files_n))
    return got, why, notes, texts


def toolkit_folder():
    """the offline map toolkit (the folder with export_map.py; its tools/export_models.py exports models by name without the game):
    CWBO3_CW_TOOLKIT, or "cw_toolkit" in tools/local_paths.json. None when it is not set up on this install."""
    from .siblings import offline_paths          # what the Map Kit's offline setup wrote down ({} with CWBO3_NO_LOCAL_PATHS: a fresh install)
    v = os.environ.get('CWBO3_CW_TOOLKIT') or offline_paths().get('cw_toolkit')
    return Path(v) if v and (Path(v) / 'tools' / 'export_models.py').is_file() else None


@trace.step('exporting models the game did not give, from the game files (offline route)')
def export_offline(names, set_name, work, say=print):
    """The two routes together: models the running game did not give and no earlier set has are exported now, from the game's files, by
    the offline toolkit (no game needed), into a set of their own. -> (the set's folder or None, {name: why not}, one line about it)"""
    tk = toolkit_folder()
    if tk is None:
        return None, {}, ('the offline exporter was not tried: the offline map toolkit is not set up on this install '
                          '(Map export page > Prepare Cold War maps for offline use, in the Map Kit; or CWBO3_CW_TOOLKIT names its folder)')
    # (2026-12-08, the standard "anything that requires a prepare") a model held only by a zone this PC has not prepared: the shipped index
    # names that zone and it is prepared now (zones.prepare_holders), so a fresh PC finds what this PC finds
    from . import zones as _zones
    _zones.prepare_holders('xmodel', list(names), 'models from the game files', say)
    work = Path(work)
    work.mkdir(parents=True, exist_ok=True)
    nf = work / (set_name + '_names.json')
    nf.write_text(json.dumps(list(names)), encoding='utf8')
    say('%d models the game did not give are exported from the game files now (offline, no game needed; this takes minutes)...' % len(names))
    # (2026-12-05, Express offline vs live) Cold War's own names are kept, as the live route keeps them: the offline exporter's own rule renames
    # every model, material and picture whose name a GDT of the BO3 install already has (<name>_cw; it scans the install for that), while a
    # live model of the same name is written under its own name and the PACKAGE INSTALLER decides about the clash when it installs
    # (installer/already_defined.txt). Express: 10 models, their materials and pictures came out as *_cw offline and as the plain name live.
    # An empty list of the install's names turns the exporter's renaming off. CWBO3_OFFLINE_RENAME=1 keeps the exporter's own rule.
    env = dict(os.environ)
    if os.environ.get('CWBO3_OFFLINE_RENAME') != '1' and not os.environ.get('CW_EXISTING_ASSETS'):
        keep = work / 'keep_cold_war_names.json'
        keep.write_text(json.dumps(dict(names=[], images={})), encoding='utf8')
        env['CW_EXISTING_ASSETS'] = str(keep)
    r = subprocess.run([sys.executable, str(tk / 'tools' / 'export_models.py'), set_name, str(nf)], cwd=str(tk), capture_output=True, text=True, errors='replace', env=env)
    last = next((ln for ln in reversed((r.stdout or '').splitlines()) if ln.startswith('{')), '')
    try:
        d = json.loads(last)
    except ValueError:
        tail = ((r.stdout or '') + (r.stderr or '')).strip().splitlines()[-2:]
        return None, {}, 'the offline exporter stopped: ' + ' | '.join(tail)[:300]
    reason = ', '.join('%s: %s' % kv for kv in (d.get('not_usable') or {}).items()) or 'not found in the game files it read'
    why = {n: 'the offline exporter could not make it either (%s)' % reason for n in d.get('not_written') or []}
    folder = Path(d['set_folder']) if d.get('set_folder') and d.get('written') else None
    return folder, why, 'offline exporter: %d of %d written in %s s%s' % (len(d.get('written') or []), d.get('asked', len(names)), d.get('seconds'),
                                                                          ' (%d under the name <name>_cw, because Black Ops 3 has a model of the same name)' % len(d['renamed']) if d.get('renamed') else '')


def dedupe(bo3, first=()):
    """One name, one definition inside a package. The parts of a map export are made one by one, and a material or picture two of them use
    was defined by both; the asset database then reports a duplicate for each. Here the first definition stays (GDTs in the order given by
    `first`, then by name) and later ones are left out, with the picture files only they named. Files are written anew, never changed in
    place: the package's files are hard links to the parts' files. -> (definitions left out, picture files left out, [(kind, name, kept in, left out of)])"""
    bo3 = Path(bo3)
    sd = bo3 / 'source_data'
    gdts = sorted(sd.rglob('*.gdt')) if sd.is_dir() else []
    rank = {n.lower(): i for i, n in enumerate(first)}
    gdts.sort(key=lambda g: (rank.get(g.stem.lower(), len(rank)), g.as_posix().lower()))
    seen, dropped, dropped_files, kept_files, rows = {}, 0, set(), set(), []
    for g in gdts:
        text = g.read_bytes().decode('utf8', errors='replace').replace('\r\n', '\n')
        out, pos, cut = [], 0, 0
        for m in ENTRY.finditer(text):
            key = (m.group(2).lower(), m.group(1).lower())
            base = dict(KV.findall(m.group(3))).get('baseImage') if key[0] == 'image' else None
            if key in seen:
                rows.append((key[0], m.group(1), seen[key], g.name))
                out.append(text[pos:m.start()])
                pos = m.end() + 1 if text[m.end():m.end() + 1] == '\n' else m.end()
                cut += 1
                if base:
                    dropped_files.add('/'.join(_rel(base)).lower())
            else:
                seen[key] = g.name
                if base:
                    kept_files.add('/'.join(_rel(base)).lower())
        if cut:
            out.append(text[pos:])
            g.unlink()          # a hard link: taken away and written as a new file, the part's own GDT stays as it was
            g.write_bytes(''.join(out).replace('\n', '\r\n').encode('utf8'))
            dropped += cut
    gone = 0
    for rel in sorted(dropped_files - kept_files):
        f = bo3 / Path(*rel.split('/'))
        if f.is_file():
            f.unlink()
            gone += 1
    return dropped, gone, rows          # rows: (kind, name, the GDT whose definition stays, the GDT whose copy was left out)


# ---- (2026-12-02, mp_miami) models the tables know only by their hash (xmodel_<hash>): the offline exporter finds no mesh for some of them, but the
# RUNNING game lists them by name (veh_t9_civ_van_delivery_police_decals = xmodel_2f4c77bb286b3f8, on 5 police vans; it was left out). Their
# names are found by hashing the running game's model names; they are exported from the game and brought in whole.
def live_names_for_hashes(hashed, say=print):
    """{'xmodel_<hash>': real name} for the hashed names the running game has loaded under a name; {} when the game is not reachable"""
    want = {str(n).lower()[len('xmodel_'):]: n for n in hashed if str(n).lower().startswith('xmodel_')}
    if not want:
        return {}
    try:
        from . import world
        _c, gh = world._mapkit()
        code, out, _err = gh.run(['assets', 'list', '--type', 'model', '--bo4-name-database', gh.NAME_DB, '--json'], timeout=900)
        names = [a.get('name') or '' for a in gh.json_result(out).get('assets', [])]
    except Exception as e:          # noqa: BLE001 - said; the models stay missing as before
        say('   !! the running game could not be asked for the names of %d hashed models: %s' % (len(want), e))
        return {}
    out_ = {}
    for n in names:
        h = 0xcbf29ce484222325
        for b in n.lower().encode():
            h = ((h ^ b) * 0x100000001b3) & 0xffffffffffffffff
        k = '%x' % (h & M60)
        if k in want:
            out_[want[k]] = n
    return out_


def take_whole_set(set_dir, bo3, gdt_name, say=print):
    """every definition of a set made for these models only (and its files) into the package; what the package defines already stays as it is.
    -> (model names defined by the set, definition texts written)"""
    set_dir, bo3 = Path(set_dir), Path(bo3)
    have, chunks, models = defined(bo3), [], []
    for g in sorted((set_dir / 'source_data').rglob('*.gdt')):
        t = g.read_text(encoding='utf8', errors='replace')
        for m in re.finditer(r'^\t"([^"\n]+)" \( "(\w+)\.gdf" \)\r?\n\t\{\r?\n.*?^\t\}\r?\n', t, re.M | re.S):
            k = (m.group(2).lower(), m.group(1).lower())
            if m.group(2).lower() == 'xmodel':
                models.append(m.group(1))
            if k in have:
                continue
            have.add(k)
            chunks.append(m.group(0))
    for sub in ('model_export', 'texture_assets'):
        for f in (set_dir / sub).rglob('*') if (set_dir / sub).is_dir() else []:
            if f.is_file():
                d = bo3 / f.relative_to(set_dir)
                if not d.exists():
                    d.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(f, d)
    texts = []
    if chunks:
        text = '{\n' + ''.join(chunks) + '}\n'
        (bo3 / 'source_data').mkdir(parents=True, exist_ok=True)
        (bo3 / 'source_data' / (gdt_name + '.gdt')).write_bytes(text.replace('\r\n', '\n').replace('\n', '\r\n').encode('utf8'))
        texts.append(text)
    return models, texts


def fetch_hashed_live(hashed, bo3, gdt_name, work, say=print):
    """the hashed models the offline route could not make: named by the running game, exported from it, brought into the package.
    -> {'xmodel_<hash>': Black Ops 3 model name}, [definition texts]"""
    real = live_names_for_hashes(hashed, say)
    if not real:
        return {}, []
    from argparse import Namespace
    from . import convert, live, package, world
    work = Path(work)
    work.mkdir(parents=True, exist_ok=True)
    nf = work / 'names.json'
    nf.write_text(json.dumps(sorted(set(real.values()))), encoding='utf8')
    say('   %d models known only by their hash are loaded in the running game under a name (%s): exported from the game now' % (
        len(real), ', '.join('%s = %s' % kv for kv in sorted(real.items())[:6])))
    c, gh = world._mapkit()
    live.run(Namespace(name=None, glob=None, names_file=str(nf), all=False, limit=None, set=gdt_name, out=str(work), greyhound=str(c.GREYHOUND), largest_lod=False,
                       jobs=2, zip=False, dry_run=False, name_db=gh.NAME_DB, fresh=True), convert, package, say)
    models, texts = take_whole_set(work / gdt_name, bo3, gdt_name, say)
    low = {m.lower(): m for m in models}
    got = {h: low[r.lower()] for h, r in real.items() if r.lower() in low}
    for h, r in real.items():
        if h not in got:
            say('   !! %s (%s): the running game did not give it' % (h, r))
    return got, texts
