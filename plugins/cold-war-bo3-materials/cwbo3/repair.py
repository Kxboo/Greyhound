"""cw_bo3.py patch --steps dupes,names,pictures,stubs [--from FOLDER ...] [--installed]: repairs of a finished map package found by comparing the
live and the offline route (2026-12-05, Express: research express_offline_vs_live/REPORT.md).

    dupes     one Cold War model the Map Kit lists under two letter cases (xmodel_2D2A... / xmodel_2d2a...) was made twice: once by the models part,
              once by the fill under its real name. The fill's copy goes; its placements use the models part's model.
    names     hashed names -> real names (renames.py: only a real name whose own hash, computed, equals the hash in the name).
    pictures  pictures the live game gave at a low mip (it had not streamed them): the same picture (same name = same conversion) from a package or
              set the offline route made (--from) when it is bigger.
    stubs     models the live game gave as a stub (a few vertices where the game files hold the real model): the model from --from.

--installed: the same changes in the installed copy too (installer/installed_into.txt, installer/installed_files.txt); the installer's records
are updated so uninstall.bat still takes every file; gdtdb /update is run when Black Ops 3's tools are closed. The map the installer made from the
template (map_source/<zm|mp>/<map>.map, the user's working map) is never touched.

Every file changed, renamed or taken out is first copied to the backup folder (taken-out files are MOVED there, nothing is deleted); the backup's
ops.json lists every change and `cw_bo3.py patch <package> --cache <cache> --undo <backup folder>` puts everything back.
Each step checks what it did (ledger in = out) before anything is written, and stops without writing when the counts do not match.
"""
import json
import os
import re
import shutil
import struct
import subprocess
import time
from pathlib import Path

from . import renames as R


class Stop(Exception):
    """a ledger that does not add up: nothing of the step is written"""


# ------------------------------------------------------------------ the copies a step changes
class Copy:
    """the package's bo3 folder, or the installed Black Ops 3 folder (its files: the installer's record)"""

    def __init__(self, root, name, label, records=None):
        self.root, self.name, self.label = Path(root), name, label
        self.records = Path(records) if records else None
        if self.records is not None:
            raw = self.records.read_bytes()
            self.bom = raw.startswith(b'\xef\xbb\xbf')
            text = raw.decode('utf-8-sig')
            self.nl = '\r\n' if '\r\n' in text else '\n'
            self.listed = [ln for ln in text.splitlines() if ln.strip()]
        else:
            self.listed = None

    def files(self, sub, exts):
        """relative paths (with / ) of this copy's files under sub with one of the extensions"""
        exts = tuple(e.lower() for e in exts)
        if self.listed is None:
            base = self.root / sub
            return sorted(f.relative_to(self.root).as_posix() for f in base.rglob('*') if f.is_file() and f.name.lower().endswith(exts)) if base.is_dir() else []
        sub_l = sub.replace('\\', '/').lower().rstrip('/') + '/'
        return sorted(p for p in (ln.replace('\\', '/') for ln in self.listed) if p.lower().startswith(sub_l) and p.lower().endswith(exts) and (self.root / p).is_file())

    def path(self, rel):
        return self.root / rel

    def own(self):
        """the map's own folders in this copy"""
        n = self.name
        return dict(gdt='source_data/cold_war/%s' % n, prefab='map_source/_prefabs/cold_war/%s' % n, models='model_export/cold_war/%s' % n,
                    pictures='texture_assets/cold_war/%s' % n)


class Ops:
    """the changes of one step in one copy, made only by commit() (after the step's ledger checks)"""

    def __init__(self, copy):
        self.copy = copy
        self.write = {}          # rel -> new bytes (an existing file)
        self.add = {}            # rel -> source file (a new file)
        self.move = []           # (rel old, rel new)
        self.take = []           # rel: taken out (moved into the backup)

    def empty(self):
        return not (self.write or self.add or self.move or self.take)


def _norm(rel):
    """a GDT path (written with doubled backslashes) or a record line -> a relative path with single forward slashes"""
    return re.sub(r'[\\/]+', '/', rel)


def commit(ops, backup, step, say):
    """does the changes; every file it changes, renames or takes out is in backup/<copy>/ first; ops.json in the backup lists them"""
    c = ops.copy
    bk = Path(backup) / c.label
    log = []
    for rel, data in sorted(ops.write.items()):
        p = c.path(rel)
        dst = bk / 'files' / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        if not dst.exists():
            shutil.copy2(p, dst)
        p.write_bytes(data)
        log.append(dict(op='write', rel=rel))
    for rel in sorted(ops.take):
        p = c.path(rel)
        dst = bk / 'taken_out' / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(p), str(dst))
        log.append(dict(op='take', rel=rel))
    for old, new in ops.move:
        po, pn = c.path(old), c.path(new)
        pn.parent.mkdir(parents=True, exist_ok=True)
        os.replace(po, pn)
        log.append(dict(op='move', rel=old, to=new))
        try:          # an emptied model folder goes too
            po.parent.rmdir()
        except OSError:
            pass
    for rel, src in sorted(ops.add.items()):
        p = c.path(rel)
        if p.exists():
            raise Stop('%s: %s exists already' % (c.label, rel))
        p.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, p)
        log.append(dict(op='add', rel=rel))
    if c.listed is not None and (ops.move or ops.take or ops.add):
        bk.mkdir(parents=True, exist_ok=True)
        rb = bk / 'records' / c.records.name
        if not rb.exists():
            rb.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(c.records, rb)
        moved = {_norm(o).lower(): _norm(n) for o, n in ops.move}
        gone = {_norm(t).lower() for t in ops.take}
        out = []
        for ln in c.listed:
            k = _norm(ln).lower()
            if k in gone:
                continue
            out.append(moved[k].replace('/', '\\') if k in moved else ln)
        out += [_norm(r).replace('/', '\\') for r in sorted(ops.add)]
        c.listed = out
        data = c.nl.join(out) + c.nl
        c.records.write_bytes((b'\xef\xbb\xbf' if c.bom else b'') + data.encode('utf8'))
        log.append(dict(op='records', rel=str(c.records)))
    f = Path(backup) / 'ops.json'
    doc = json.loads(f.read_text(encoding='utf8')) if f.is_file() else dict(made=time.strftime('%Y-%m-%d %H:%M:%S'), copies={}, steps=[])
    doc['copies'][c.label] = str(c.root)
    doc['steps'].append(dict(step=step, copy=c.label, at=time.strftime('%H:%M:%S'), ops=log))
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(doc, indent=1), encoding='utf8')
    say('   %s, %s: %d files rewritten, %d renamed, %d taken out (moved to the backup), %d added' % (step, c.label, len(ops.write), len(ops.move), len(ops.take), len(ops.add)))


def undo(backup, say=print):
    """puts back what the steps recorded in backup/ops.json, newest first"""
    doc = json.loads((Path(backup) / 'ops.json').read_text(encoding='utf8'))
    for st in reversed(doc['steps']):
        root = Path(doc['copies'][st['copy']])
        bk = Path(backup) / st['copy']
        for op in reversed(st['ops']):
            if op['op'] == 'add':
                p = root / op['rel']
                if p.exists():
                    p.unlink()
            elif op['op'] == 'move':
                pn, po = root / op['to'], root / op['rel']
                if pn.exists():
                    po.parent.mkdir(parents=True, exist_ok=True)
                    os.replace(pn, po)
            elif op['op'] == 'take':
                src = bk / 'taken_out' / op['rel']
                if src.exists():
                    (root / op['rel']).parent.mkdir(parents=True, exist_ok=True)
                    shutil.move(str(src), str(root / op['rel']))
            elif op['op'] == 'write':
                src = bk / 'files' / op['rel']
                if src.exists():
                    shutil.copy2(src, root / op['rel'])
            elif op['op'] == 'records':
                src = bk / 'records' / Path(op['rel']).name
                if src.exists():
                    shutil.copy2(src, op['rel'])
        say('undone: %s in %s (%d changes)' % (st['step'], st['copy'], len(st['ops'])))


# ------------------------------------------------------------------ text helpers (line ends and encoding kept)
def _read(p):
    b = Path(p).read_bytes()
    bom = b.startswith(b'\xef\xbb\xbf')
    return b.decode('utf-8-sig', errors='surrogateescape'), bom


def _bytes(text, bom):
    return (b'\xef\xbb\xbf' if bom else b'') + text.encode('utf8', errors='surrogateescape')


def _texts(copy):
    """the map's GDTs and prefabs in this copy (never the map made from the template)"""
    o = copy.own()
    return copy.files(o['gdt'], ('.gdt',)) + copy.files(o['prefab'], ('.map',))


# ------------------------------------------------------------------ names
def names_plan(final, name, tabs, taken, say):
    mapping, rows = R.plan(Path(final) / 'bo3', name, tabs, taken, say)
    merged = {r['old'] for r in rows if r.get('merged')}
    return mapping, merged, rows


def names_ops(copy, mapping, merged, say):
    """-> (Ops, ledger) for one copy. Stops when a hashed name that is renamed is still named anywhere after the change, or when a new name
    would be defined twice."""
    ops = Ops(copy)
    led = dict(texts=0, text_changes=0, model_files=0, model_files_changed=0, pictures_renamed=0, pictures_taken_out=0, model_folders_renamed=0,
               not_found=[])
    low = {k.lower(): v for k, v in mapping.items()}
    merged_l = {m.lower() for m in merged}
    o = copy.own()
    defined = {}
    image_paths = {}          # old picture name -> its file (rel) in this copy, from the GDTs
    model_dirs = {}
    for rel in copy.files(o['gdt'], ('.gdt',)):
        text, _bom = _read(copy.path(rel))
        for m in R.ENTRY.finditer(text):
            kv = dict(R.KV.findall(m.group(3)))
            if m.group(2) == 'image' and m.group(1).lower() in low and kv.get('baseImage'):
                image_paths[m.group(1).lower()] = _norm(kv['baseImage'])
            if m.group(2) == 'xmodel' and m.group(1).lower() in low and kv.get('filename'):
                model_dirs[m.group(1).lower()] = 'model_export/' + _norm(kv['filename']).replace('//', '/').rsplit('/', 1)[0]
    for rel in _texts(copy):
        text, bom = _read(copy.path(rel))
        new, n = R.map_text(text, mapping, merged if rel.lower().endswith('.gdt') else ())
        led['texts'] += 1
        if n:
            ops.write[rel] = _bytes(new, bom)
            led['text_changes'] += n
        if rel.lower().endswith('.gdt'):
            for m in re.finditer(r'^\t"([^"\n]+)" \( "(\w+)\.gdf" \)', new, re.M):
                defined.setdefault((m.group(2), m.group(1).lower()), []).append(rel)
    for rel in copy.files(o['models'], ('.xmodel_bin',)):
        led['model_files'] += 1
        data = copy.path(rel).read_bytes()
        try:
            nb = R.map_xmodel_bin(data, mapping)
        except (ValueError, RuntimeError) as e:
            raise Stop('%s: model file %s could not be read (%s)' % (copy.label, rel, e))
        if nb is not None:
            ops.write[rel] = nb
            led['model_files_changed'] += 1
    # files on disk: pictures by their GDT path, model folders by theirs
    for old, rel in image_paths.items():
        p = copy.path(rel)
        if not p.is_file():
            led['not_found'].append('picture %s (%s)' % (old, rel))
            continue
        if old in merged_l:
            ops.take.append(rel)
            led['pictures_taken_out'] += 1
            continue
        new_rel = rel.rsplit('/', 1)[0] + '/' + low[old] + '.' + rel.rsplit('.', 1)[-1]
        if copy.path(new_rel).exists():
            raise Stop('%s: picture %s would be renamed to %s, which exists' % (copy.label, rel, new_rel))
        ops.move.append((rel, new_rel))
        led['pictures_renamed'] += 1
    for old, d in model_dirs.items():
        base = copy.path(d)
        if not base.is_dir():
            led['not_found'].append('model folder %s (%s)' % (old, d))
            continue
        nd = d.rsplit('/', 1)[0] + '/' + low[old]
        if copy.path(nd).exists():
            raise Stop('%s: model folder %s would be renamed to %s, which exists' % (copy.label, d, nd))
        for f in sorted(base.iterdir()):
            if f.is_file():
                fn = re.sub(re.escape(old), low[old], f.name, flags=re.I)
                ops.move.append(('%s/%s' % (d, f.name), '%s/%s' % (nd, fn)))
        led['model_folders_renamed'] += 1
    # ledger: no renamed hashed name is still named in a text, every new name is defined once
    left = []
    for rel in _texts(copy):
        text = ops.write[rel].decode('utf-8-sig', errors='surrogateescape') if rel in ops.write else _read(copy.path(rel))[0]
        for m in re.finditer(r'"([^"\r\n]+)"', text):
            v = m.group(1)
            if v.lower() in low:
                left.append('%s: "%s"' % (rel, v))
    twice = [(k, v) for k, v in defined.items() if len(v) > 1 and k[1] in {x.lower() for x in mapping.values()}]
    if left:
        raise Stop('%s: %d renamed names are still named after the change (first: %s)' % (copy.label, len(left), left[0]))
    if twice:
        raise Stop('%s: %d new names would be defined twice (first: %s in %s)' % (copy.label, len(twice), twice[0][0][1], twice[0][1]))
    return ops, led


# ------------------------------------------------------------------ dupes (one model under two letter cases)
def dupes_plan(final, name, say):
    """-> [(asset that goes, asset its placements use)]: a model of the fill whose name's hash is the hash of a model the models part made"""
    rep = json.loads((Path(final) / 'report' / 'map_report.json').read_text(encoding='utf8'))
    filled = [n for n in (rep.get('models_exported_offline_for_this_map') or []) + (rep.get('models_from_earlier_exported_sets') or [])]
    assets = R.gdt_assets(Path(final) / 'bo3')
    models = {k: v for k, v in assets.items() if any(x[0] == 'xmodel' for x in v)}
    pairs = []
    for f in filled:
        m = re.fullmatch(r'(?i)xmodel_([0-9a-f]{6,16})', f)
        if not m:
            continue
        h = int(m.group(1), 16)
        live = 'xmodel_%x' % h
        if live not in models or f == live:
            continue
        for k in models:          # the fill wrote it under its real name: the asset whose own name has this hash
            if k != live and R.fnv60(k) == h:
                pairs.append((models[k][0][3], models[live][0][3]))
    return pairs


def dupes_ops(copy, pairs, say):
    ops = Ops(copy)
    led = dict(placements=0, definitions_out=0, files_out=0)
    if not pairs:
        return ops, led
    o = copy.own()
    gone = {a.lower(): b for a, b in pairs}
    # what the copies that go use: their model files' materials, those materials' pictures; kept when anything else still names them
    texts = {rel: _read(copy.path(rel)) for rel in _texts(copy)}
    entries = {}
    for rel, (t, _b) in texts.items():
        if rel.lower().endswith('.gdt'):
            for m in R.ENTRY.finditer(t):
                entries[m.group(1).lower()] = (rel, m.group(2), dict(R.KV.findall(m.group(3))))
    drop, dirs = set(), []
    for a in gone:
        ent = entries.get(a)
        if not ent:
            continue
        drop.add(a)
        d = 'model_export/' + _norm(ent[2].get('filename', '')).rsplit('/', 1)[0]
        dirs.append(d)
        mats = set()
        for f in sorted(copy.path(d).glob('*')) if copy.path(d).is_dir() else []:
            if f.suffix.lower() == '.xmodel_bin':
                mats |= {x.lower() for x in R.xmb_materials(f.read_bytes())}
        used_elsewhere = set()
        for rel in copy.files(o['models'], ('.xmodel_bin',)):
            if not rel.lower().startswith(d.lower() + '/'):
                try:
                    used_elsewhere |= {x.lower() for x in R.xmb_materials(copy.path(rel).read_bytes())}
                except Exception:          # noqa: BLE001
                    pass
        for mt in mats - used_elsewhere:
            if mt in entries and entries[mt][1] == 'material':
                drop.add(mt)
                for k, v in entries[mt][2].items():
                    vl = v.lower()
                    if vl in entries and entries[vl][1] == 'image':
                        still = any(vl == vv.lower() for kk, (r2, g2, kv2) in entries.items() if kk not in drop and g2 == 'material' for vv in kv2.values())
                        if not still:
                            drop.add(vl)
    for rel, (t, bom) in texts.items():
        new = t
        if rel.lower().endswith('.map'):
            for a, b in gone.items():
                new, n = re.subn(r'("model" ")%s(")' % re.escape(a), lambda m, b=b: m.group(1) + b + m.group(2), new, flags=re.I)
                led['placements'] += n
        else:
            new, n = R.map_text(new, {}, drop)
            led['definitions_out'] += n
        if new != t:
            ops.write[rel] = _bytes(new, bom)
    for a in drop:
        rel, gdf, kv = entries[a]
        if gdf == 'image' and kv.get('baseImage') and copy.path(_norm(kv['baseImage'])).is_file():
            ops.take.append(_norm(kv['baseImage']))
            led['files_out'] += 1
    for d in dirs:
        for f in sorted(copy.path(d).glob('*')) if copy.path(d).is_dir() else []:
            ops.take.append('%s/%s' % (d, f.name))
            led['files_out'] += 1
    return ops, led


# ------------------------------------------------------------------ pictures (bigger ones from the offline route)
def _png_size(p):
    with open(p, 'rb') as f:
        h = f.read(24)
    return struct.unpack('>II', h[16:24]) if h[:8] == b'\x89PNG\r\n\x1a\n' else None


def pictures_ops(copy, sources, say, ref=None):
    """a picture of this copy that a source (an offline package or set) has under the same name at a bigger size: its file is replaced.
    ref: the package copy, whose pictures decide (the installed copy takes the same files)"""
    ops = Ops(copy)
    led = dict(checked=0, replaced=0, rows=[])
    have = {}
    for s in sources:
        for f in Path(s).rglob('*.png'):
            have.setdefault(f.name.lower(), f)
    for rel in copy.files(copy.own()['pictures'], ('.png',)):
        led['checked'] += 1
        src = have.get(Path(rel).name.lower())
        if src is None:
            continue
        a, b = _png_size(copy.path(rel)), _png_size(src)
        if a and b and b[0] >= a[0] and b[1] >= a[1] and b != a and b[0] * a[1] == b[1] * a[0]:          # bigger, same shape
            ops.write[rel] = src.read_bytes()
            led['replaced'] += 1
            led['rows'].append('%s: %dx%d -> %dx%d (%s)' % (rel, a[0], a[1], b[0], b[1], src))
    return ops, led


# ------------------------------------------------------------------ stubs (a model the live game gave as a stub)
def _verts(p):
    try:
        b = Path(p).read_bytes()
        d = R.lz4block().decompress(b[9:], uncompressed_size=struct.unpack_from('<I', b, 5)[0])
        for h, x, y, s in R._xmb_walk(d, stop=(0x950D, 0x2AEC)) or []:
            if h in (0x950D, 0x2AEC):
                return struct.unpack_from('<H' if h == 0x950D else '<I', d, x + (2 if h == 0x950D else 4))[0]
    except Exception:          # noqa: BLE001
        return None
    return None


def stubs_find(final, name, sources, say, factor=20, small=64):
    """models of the package whose most detailed level has under `small` vertices while a source has the same model with `factor` x more"""
    pkg = Path(final) / 'bo3' / 'model_export' / 'cold_war' / name
    src = {}
    for s in sources:
        for f in Path(s).rglob('*'):
            if f.is_file() and re.search(r'(?i)lod0\.xmodel_bin$', f.name):
                src.setdefault(f.parent.name.lower(), f)
    out = []
    for d in sorted(pkg.glob('models/*')):
        f = d / 'LOD0.xmodel_bin'
        if not f.is_file() or d.name.lower() not in src:
            continue
        v, w = _verts(f), _verts(src[d.name.lower()])
        if v is not None and w and v < small and w >= factor * max(v, 1):
            out.append((d.name, v, w, src[d.name.lower()].parent))
    return out


def run(o, final, name, steps, backup, say=print):
    """the repair steps of cw_bo3.py patch (see the module text). -> lines for the summary"""
    final = Path(final)
    said = []
    copies = [Copy(final / 'bo3', name, 'package')]
    if getattr(o, 'installed', False):
        inst = final / 'installer'
        into = inst / 'installed_into.txt'
        rec = inst / 'installed_files.txt'
        if not (into.is_file() and rec.is_file()):
            say('!! --installed: this package has no installer records (installed_into.txt / installed_files.txt): it is not installed; only the package is changed')
        else:
            bo3 = Path(into.read_text(encoding='utf-8-sig').strip())
            busy = _bo3_busy()
            if busy:
                raise Stop('Black Ops 3 tools are running (%s): close them first, the installed copy is not changed while they are open' % ', '.join(busy))
            copies.append(Copy(bo3, name, 'installed', rec))
    sources = [Path(x) for x in (getattr(o, 'from_', None) or [])]
    if 'dupes' in steps:
        pairs = dupes_plan(final, name, say)
        say('dupes: %s' % (', '.join('%s goes, its placements use %s' % p for p in pairs) or 'none'))
        for c in copies:
            ops, led = dupes_ops(c, pairs, say)
            if not ops.empty():
                commit(ops, backup, 'dupes', say)
            said.append('dupes (%s): %d placements moved to the kept model, %d definitions and %d files taken out' % (c.label, led['placements'], led['definitions_out'], led['files_out']))
    if 'names' in steps:
        tabs, missing = R.tables(getattr(o, 'greyhound', None))
        for m in missing:
            say('!! names: name table not found: %s (fewer names can be resolved)' % m)
        bo3_install = copies[1].root if len(copies) > 1 else _bo3_of(final)
        taken = R.install_names(bo3_install, name, say) if bo3_install else {}
        if not bo3_install:
            say('!! names: no Black Ops 3 folder known (the package is not installed and none was given): new names are not checked against it')
        mapping, merged, rows = names_plan(final, name, tabs, taken, say)
        stays = [r for r in rows if not r['new']]
        (final / 'report').mkdir(exist_ok=True)
        (final / 'report' / 'names_patch.json').write_text(json.dumps(dict(made=time.strftime('%Y-%m-%d %H:%M:%S'), renamed=len(mapping) - len(merged),
                                                                             merged=len(merged), stay_hashed=len(stays), rows=rows), indent=1), encoding='utf8')
        say('names: %d renamed, %d merged with the same definition the package already had, %d STAY HASHED (no name with the right hash); every row in '
            'report/names_patch.json' % (len(mapping) - len(merged), len(merged), len(stays)))
        plans = [names_ops(c, mapping, merged, say) for c in copies]          # every copy checked before any is written
        for (ops, led), c in zip(plans, copies):
            for nf in led['not_found'][:10]:
                say('   !! %s: not found in this copy: %s' % (c.label, nf))
            commit(ops, backup, 'names', say)
            said.append('names (%s): %d texts (%d names changed), %d of %d model files, %d pictures renamed, %d taken out, %d model folders renamed%s' % (
                c.label, len(ops.write) - led['model_files_changed'], led['text_changes'], led['model_files_changed'], led['model_files'], led['pictures_renamed'],
                led['pictures_taken_out'], led['model_folders_renamed'], '; %d NOT FOUND' % len(led['not_found']) if led['not_found'] else ''))
    if 'pictures' in steps:
        if not sources:
            said.append('pictures: NOT done (give --from: a package or set the offline route made)')
        for c in copies if sources else []:
            ops, led = pictures_ops(c, sources, say)
            for r in led['rows']:
                say('   pictures (%s): %s' % (c.label, r))
            if not ops.empty():
                commit(ops, backup, 'pictures', say)
            said.append('pictures (%s): %d of %d replaced by a bigger one' % (c.label, led['replaced'], led['checked']))
    if 'stubs' in steps:
        found = stubs_find(final, name, sources, say) if sources else []
        if not sources:
            said.append('stubs: NOT done (give --from)')
        for d, v, w, srcdir in found:
            say('stubs: %s has %d vertices in the package, %d in %s' % (d, v, w, srcdir))
        if found:
            said += stubs_apply(final, name, found, copies, backup, say)
        elif sources:
            said.append('stubs: none found')
    if len(copies) > 1 and _changed(backup, 'installed'):
        ok = gdtdb_update(copies[1].root, say)
        said.append('installed copy changed: %s; Radiant: reload the map (or restart Radiant) to see the new names' % (
            'gdtdb updated' if ok else 'gdtdb NOT updated (run the launcher or gdtdb /update)'))
    return said


def _changed(backup, label):
    f = Path(backup) / 'ops.json'
    if not f.is_file():
        return False
    return any(st['copy'] == label and st['ops'] for st in json.loads(f.read_text(encoding='utf8')).get('steps') or [])


def stubs_apply(final, name, found, copies, backup, say):
    """the stub's level files are replaced by the source's levels; its xmodel entry becomes the source's entry with this package's paths (and the
    package's own LODBiasPercent); the materials and pictures the source's levels name that the copy does not define are added from the source
    (in <map>_models_repaired.gdt, pictures beside the models' pictures). The 8192 picture-slot rule (models.py MAX_TEX_SIZES) is applied."""
    from .models import TEX_SIZES_KEEP
    out = []
    for c in copies:
        ops = Ops(c)
        lines_all, files_all = [], []
        for d, v, w, srcdir in found:
            mdir = 'model_export/cold_war/%s/models/%s' % (name, d)
            src = _source(Path(srcdir))
            if src is None or d.lower() not in src['ent'] or src['ent'][d.lower()][1] != 'xmodel':
                out.append('stubs (%s): %s NOT replaced: the source has no GDT entry for it' % (c.label, d))
                continue
            text0, kv0 = src['ent'][d.lower()][0], src['ent'][d.lower()][2]
            levels = {}
            for k, val in kv0.items():          # filename / mediumLod / lowLod / lowestLod / lod<n>File: the source's level files, in order
                mm = re.search(r'(?i)lod(\d+)\.xmodel_(bin|export)$', _norm(val))
                if mm:
                    f = src['root'] / 'model_export' / _norm(val).replace('//', '/')
                    if not f.is_file():
                        f = next(iter(Path(srcdir).glob('*' + Path(_norm(val)).name)), f)
                    levels[int(mm.group(1))] = (k, f)
            if not levels or not all(f.is_file() for _k, f in levels.values()):
                out.append('stubs (%s): %s NOT replaced: level files of the source missing' % (c.label, d))
                continue
            have = R.gdt_assets(c.root)
            mats_per = {n: [x.lower() for x in R.xmb_materials(f.read_bytes())] for n, (_k, f) in levels.items()}

            def slots(m):
                kv = have[m][0][2] if m in have else src['ent'][m][2] if m in src['ent'] else {}
                return sum(1 for vv in kv.values() if (vv.lower() in have and have[vv.lower()][0][0] == 'image') or
                           (vv.lower() in src['ent'] and src['ent'][vv.lower()][1] == 'image'))
            per = [sum(slots(m) for m in mats_per[n]) for n in sorted(levels)]
            keep = sorted(levels)
            while len(keep) > 1 and sum(per[:len(keep)]) > TEX_SIZES_KEEP:
                keep = keep[:-1]
            cut = [n for n in sorted(levels) if n not in keep]
            # the entry: the source's, with this package's paths; the package's LODBiasPercent kept. An installed copy whose installer left the
            # entry out (another installed map defines the model: installer/already_defined.txt) uses that map's model: nothing to replace there
            gdt_rel = next((r for r in c.files(c.own()['gdt'], ('.gdt',))
                            if re.search(r'^\t"%s" \( "xmodel\.gdf" \)' % re.escape(d), _read(c.path(r))[0], re.M | re.I)), None)
            if gdt_rel is None:
                out.append('stubs (%s): %s NOT replaced: its xmodel entry is not in this copy (the installer left it out: another map defines it, and '
                           'that definition is in use)' % (c.label, d))
                continue
            # the level files
            for f in sorted(c.path(mdir).glob('*')):
                ops.take.append('%s/%s' % (mdir, f.name))
            for n in keep:
                ops.add['%s/LOD%d.xmodel_bin' % (mdir, n)] = levels[n][1]
            text, bom = (_read(c.path(gdt_rel)) if gdt_rel not in ops.write else (ops.write[gdt_rel].decode('utf-8-sig'), False))
            nl = '\r\n' if '\r\n' in text else '\n'
            mine = re.search(r'^\t"%s" \( "xmodel\.gdf" \)\r?\n\t\{\r?\n(.*?)^\t\}[ \t]*\r?$' % re.escape(d), text, re.S | re.M | re.I)
            bias = re.search(r'^\t\t"LODBiasPercent" "([^"\n]*)"', mine.group(1), re.M) if mine else None
            body = []
            for k, val in kv0.items():
                mm = re.search(r'(?i)lod(\d+)\.xmodel_(bin|export)$', _norm(val))
                if mm:
                    if int(mm.group(1)) in keep:
                        body.append((k, 'cold_war\\\\%s\\\\models\\\\%s\\\\LOD%s.xmodel_bin' % (name, d, mm.group(1))))
                elif k != 'LODBiasPercent':
                    body.append((k, val))
            if bias:
                body.append(('LODBiasPercent', bias.group(1)))
            entry = '\t"%s" ( "xmodel.gdf" )%s\t{%s%s\t}' % (d, nl, nl, ''.join('\t\t"%s" "%s"%s' % (k, val, nl) for k, val in body))
            new = text[:mine.start()] + entry + text[mine.end():]
            ops.write[gdt_rel] = _bytes(new, bom)
            # what the kept levels name and the copy does not define
            need = sorted({m for n in keep for m in mats_per[n]} - set(have))
            pics = set()
            for m in need:
                if m not in src['ent']:
                    continue
                lines_all.append(src['ent'][m][0])
                for vv in src['ent'][m][2].values():
                    e = src['ent'].get(vv.lower())
                    if e and e[1] == 'image' and vv.lower() not in have and vv.lower() not in pics:
                        pics.add(vv.lower())
                        bi = _norm(e[2].get('baseImage', ''))
                        rel = 'texture_assets/cold_war/%s/models/%s' % (name, Path(bi).name)
                        lines_all.append(e[0].replace(e[2]['baseImage'], rel))
                        f = src['root'] / bi
                        if f.is_file() and not c.path(rel).exists():
                            files_all.append((rel, f))
            out.append('stubs (%s): %s: %d levels from the source (%d vertices instead of %d)%s, %d materials and %d pictures it needs added' % (
                c.label, d, len(keep), w, v, ' - %d lowest levels left out for the 8192 picture-slot rule' % len(cut) if cut else '', len(need), len(pics)))
        if lines_all:
            extra_rel = '%s/%s_models_repaired.gdt' % (c.own()['gdt'], name)
            if c.path(extra_rel).exists():
                raise Stop('%s: %s exists already (run the step once)' % (c.label, extra_rel))
            tmp = Path(backup) / '_new' / c.label / Path(extra_rel).name
            tmp.parent.mkdir(parents=True, exist_ok=True)
            tmp.write_bytes(('{\r\n' + '\r\n'.join(x.replace('\r\n', '\n').replace('\n', '\r\n') for x in lines_all) + '\r\n}\r\n').encode('utf8'))
            ops.add[extra_rel] = tmp
            for rel, f in files_all:
                ops.add[rel] = f
        if not ops.empty():
            commit(ops, backup, 'stubs', say)
    return out


def _source(srcdir):
    """the GDT entries (text, gdf, keys) and the bo3 root of the set or package a source model folder is in"""
    for up in [srcdir] + list(srcdir.parents)[:6]:
        gdts = list(up.glob('source_data/**/*.gdt')) + list(up.glob('bo3/source_data/**/*.gdt'))
        if gdts:
            ent = {}
            for g in gdts:
                for m in R.ENTRY.finditer(g.read_text(encoding='utf8', errors='replace')):
                    ent.setdefault(m.group(1).lower(), (m.group(0), m.group(2), dict(R.KV.findall(m.group(3)))))
            return dict(root=up / 'bo3' if (up / 'bo3').is_dir() else up, ent=ent)
    return None


def _bo3_busy():
    try:
        t = subprocess.run(['tasklist', '/FO', 'CSV', '/NH'], capture_output=True, text=True, timeout=60).stdout.lower()
    except (OSError, subprocess.SubprocessError):
        return []
    return [e for e in ('blackops3.exe', 'radiant_modtools.exe', 'linker_modtools.exe', 'cod2map64.exe', 'assetpropertyeditor_modtools.exe', 'gdtdb.exe',
                        'modtools_launcher.exe') if '"%s"' % e in t]


def _bo3_of(final):
    f = Path(final) / 'installer' / 'installed_into.txt'
    if f.is_file():
        p = Path(f.read_text(encoding='utf-8-sig').strip())
        return p if p.is_dir() else None
    from . import bo3find
    g = bo3find.find() if hasattr(bo3find, 'find') else None
    return Path(g) if g else None


def gdtdb_update(bo3, say):
    exe = Path(bo3) / 'gdtdb' / 'gdtdb.exe'
    if not exe.is_file():
        say('!! gdtdb.exe not found: run the launcher or gdtdb /update yourself')
        return False
    busy = _bo3_busy()
    if busy:
        say('!! gdtdb NOT updated: %s running; run gdtdb /update (or the launcher) once they are closed' % ', '.join(busy))
        return False
    t = time.time()
    say('updating the asset database (gdtdb /update, several minutes)...')
    r = subprocess.run([str(exe), '/update'], cwd=str(bo3), capture_output=True, text=True, errors='replace')
    tail = (r.stdout or '').strip().splitlines()[-3:]
    say('gdtdb /update: exit %d after %.0f s%s' % (r.returncode, time.time() - t, (': ' + ' | '.join(tail)) if tail else ''))
    return r.returncode == 0
