r"""Materials this map borrows from other GDTs: are they what this map's own export says? And, when asked, use this map's own instead.

    python material_conflicts.py --bo3 FOLDER --package PACKAGE_FOLDER [--apply serious|all|NAME,NAME...] [--yes] [--update-db] [--report FILE]
    python material_conflicts.py --bo3 FOLDER --package PACKAGE_FOLDER --undo

Why (2026-11-29). Black Ops III has one name space per asset type. When a name this package defines is already defined by another GDT in the
folders the asset database reads (bin\converter_gdt_dirs_0.txt: _custom, source_data, model_export, texture_assets, art_assets ...), the
installer leaves this package's copy out (installer\already_defined.txt) and the OTHER definition is used - whatever it is. On zm_gluboko the
stair railings borrowed mtl_p9_rus_stair_case_metal_02 from an older port (_custom\...\zm_silver.gdt): lit_transparent_plus, so the rails were
invisible, while this map's own export (made from the Cold War material) says lit_advanced, opaque. 197 Gluboko and 349 game_show materials
were served with another type than their own export says.

What it does
  1. For every material this package left out, compare the definition in use with this package's own:
       SERIOUS  the kind of surface differs: opaque / cut-out (alphatest) / see-through (transparent, glass) / decal / two-sided (nocull) /
                glowing (emissive) / shadow-only / sky / water - or the type in use is not a stock BO3 type - or (2026-12-07) the one in use
                is ANOTHER PORT's (not BO3's own GDTs) and differs in anything: this map's own export is always the right one for it
       DIFFERS  same kind of surface, but another type variant (lit_plus vs lit_advanced ...) or other colour / normal pictures (since 12-07
                no longer given: another port's version is SERIOUS, BO3's own is BO3_OWN)
       BO3_OWN  Treyarch's own definition (texture_assets, art_assets, model_export	7..., _midgetblaster): kept, never swapped
       SAME     same type and same pictures (by file contents): shared, nothing to do
  2. --apply: for the chosen materials this map gets its OWN copy under a map-only name (<name>_<map>), with its own pictures where the
     borrowed ones differ, and this map's model files are pointed at it. The other GDTs are NEVER changed (other maps keep what they use).
     Every changed model file is backed up first (installer\material_swaps\), installer\material_swaps.json records it all; --undo puts it back.
Standard library only (it runs with the Python Greyhound ships).
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import time
from pathlib import Path

ENTRY = re.compile(r'\t"([^"]+)" \( "(\w+)\.gdf" \)\s*\{(.*?)\n\t\}\r?\n', re.S)
FAMILY_WORDS = (('transparent', 'see-through'), ('glass', 'see-through'), ('alphatest', 'cut-out'), ('decal', 'decal'), ('nocull', 'two-sided'),
                ('emissive', 'glowing'), ('shadowcaster', 'shadow-only'), ('sky', 'sky'), ('water', 'water'), ('effect', 'effect'))
PICTURE_SLOTS = ('colorMap', 'normalMap', 'alphaRevealMap', 'colorMap01', 'specColorMap')


NAME_MAX = 63          # (2026-12-08, mp_diesel link) the linker keeps 63 characters of a material name a model names: "Material
# mtl_p8_zm_zod_toilet_first_class_bathroom_paper_holder_mp_diese was not found in gdtDB" (the swap had named it ..._mp_diesel, 64 characters);
# a 73-character swap fell back silently to the borrowed original, whose name is exactly the first 63


def swap_name(name, suffix):
    """the map-only name of a swapped material / picture: name + suffix, at most NAME_MAX characters (cut and tagged with a hash of the
    name when longer, so two long names never meet)"""
    new = name + suffix
    if len(new) <= NAME_MAX:
        return new
    return name[:NAME_MAX - len(suffix) - 7] + '_' + hashlib.md5(name.lower().encode()).hexdigest()[:6] + suffix


VOLUME_DECAL = re.compile(r'"classname" "misc_volume_decal"[^}]*?"modeloverridematerial" "([^"]+)"', re.S)


def volume_decal_materials(pkg):
    """(2026-12-08) {material name lower} this package places as VOLUME DECALS (misc_volume_decal in its prefabs). The linker builds those
    with the vd/ prefix, which only decal types have: mp_diesel's volume decals borrowed t7_dlc1_decal_grunge_dirt_leak_01 from
    _midgetblaster as a plain 'lit' material -> "techsetdef 'vd/lit' doesn't support material type 'vd/'", every vd/lit shader "error X1507:
    failed to open source file" (BO3 ships no shader source), "One or more shaders failed to compile", the link stopped."""
    out = set()
    root = pkg / 'bo3' / 'map_source'
    for f in (root.rglob('*.map') if root.is_dir() else []):
        try:
            t = f.read_text(encoding='utf-8', errors='replace')
        except OSError:
            continue
        if 'misc_volume_decal' in t:
            out.update(n.lower() for n in VOLUME_DECAL.findall(t))
    return out


def is_stock(rel):
    """a definition from Black Ops III's own GDTs (Treyarch's: tools, code, t7 props, the extracted _midgetblaster set): kept, never swapped -
    nodraw, shadowcaster and the t7 decals are right as BO3 has them"""
    r = rel.replace('\\', '/').lower()
    return (r.startswith(('texture_assets/', 'art_assets/', 'source_data/_midgetblaster/'))
            or (r.startswith('model_export/') and not r.startswith('model_export/cold_war/')))


def model_never_stock(rel):
    """(2026-12-11) a MODEL defined in the extracted _midgetblaster set is not kept over this map's own: those are ports of BO3's models
    (the Moscow trash bag: animated, set rigid, its LOD5 as its file), and Cold War's model of the same name is the one the map was made with"""
    return rel.replace('\\', '/').lower().startswith('source_data/_midgetblaster/')


# ---------------------------------------------------------------- model files (XMODEL_BIN: '*LZ4*' + u32 size + one LZ4 block)
def lz4_decode(src, size):
    dst = bytearray()
    i, n = 0, len(src)
    while i < n:
        tok = src[i]; i += 1
        lit = tok >> 4
        if lit == 15:
            while True:
                b = src[i]; i += 1; lit += b
                if b != 255:
                    break
        dst += src[i:i + lit]; i += lit
        if i >= n:
            break
        off = src[i] | (src[i + 1] << 8); i += 2
        ml = tok & 15
        if ml == 15:
            while True:
                b = src[i]; i += 1; ml += b
                if b != 255:
                    break
        ml += 4
        s = len(dst) - off
        if off >= ml:
            dst += dst[s:s + ml]
        else:          # overlapping copy: repeat the last `off` bytes
            chunk = bytes(dst[s:])
            dst += (chunk * (ml // off + 1))[:ml]
    return bytes(dst[:size])


def lz4_encode_literal(raw):
    """a valid LZ4 block holding everything as literals (no compression): one last sequence"""
    n = len(raw)
    out = bytearray([0xF0 if n >= 15 else n << 4])
    if n >= 15:
        r = n - 15
        while r >= 255:
            out.append(255); r -= 255
        out.append(r)
    return bytes(out) + raw


_LZ4 = None


def _fast_lz4():
    """(2026-12-16, Market's UV pass: 31% of each model file's read was this file's Python LZ4 loop) python-lz4's C decoder when it is
    there: installed, or the copy that ships in the plug-in's vendor folder (the same one renames.lz4block uses). None in a package's
    installer copy of this file (no vendor folder beside it): the Python decoder below, as before."""
    global _LZ4
    if _LZ4 is None:
        _LZ4 = False
        try:
            import lz4.block as b
            _LZ4 = b
        except ImportError:
            # (2026-12-19, Berlin's install: 1,582 model files through the Python loop below, 13.5 min) the plug-in's vendor folder, or the
            # copy every package's installer brings (installer\vendor, package.lz4_vendor_files); the installer's Python runs isolated (-I),
            # so the folder is put on the path here. Another Python version: no match, the Python decoder as before.
            here = Path(__file__).resolve()
            for v in (here.parents[1] / 'vendor', here.parent / 'vendor'):
                if not (v / 'lz4' / 'block').is_dir():
                    continue
                import sys
                if str(v) not in sys.path:
                    sys.path.insert(0, str(v))
                try:
                    import lz4.block as b
                    _LZ4 = b
                    break
                except ImportError:
                    continue
    return _LZ4 or None


def read_bin(p):
    d = Path(p).read_bytes()
    if d[:5] != b'*LZ4*':
        raise ValueError('not an XMODEL_BIN: %s' % p)
    size = struct.unpack_from('<I', d, 5)[0]
    fast = _fast_lz4()
    if fast is not None:
        try:          # a block the C decoder takes gives the same bytes; anything else goes the old way (same result or error as before)
            out = fast.decompress(d[9:], uncompressed_size=size)
            if len(out) == size:
                return bytes(out)
        except Exception:          # noqa: BLE001
            pass
    return lz4_decode(d[9:], size)


def write_bin(p, raw):
    """'*LZ4*' + size + one LZ4 block. (2026-12-16) packed with python-lz4 (C) when the plug-in has it, as Greyhound and export2bin pack
    theirs (before: all literals, 3-4x the size on disk); without it (a package's installer copy of this file), all literals as before.
    The unpacked bytes are the same either way."""
    fast = _fast_lz4()
    block = None
    if fast is not None:
        try:
            block = fast.compress(raw, store_size=False)
        except Exception:          # noqa: BLE001 - the literal block below
            block = None
    _write_new(p, b'*LZ4*' + struct.pack('<I', len(raw)) + (block if block is not None else lz4_encode_literal(raw)))


def _write_new(p, data):
    """(2026-12-19) the bytes into a NEW file that then takes the name: a backup made as a hard link (_keep) keeps the old bytes"""
    p = Path(p)
    tmp = p.with_name(p.name + '.cwnew')
    tmp.write_bytes(data)
    os.replace(tmp, p)


def _keep(src, dst):
    """(2026-12-19) the backup of a model file before its first change: a hard link when both are on one drive (nothing copied; the change
    is written to a new file by write_bin, so the link keeps the old contents), else a copy as before. Only for files written by write_bin."""
    try:
        os.link(src, dst)
    except OSError:
        shutil.copy2(src, dst)


def _padded(name):
    b = name.encode('ascii') + b'\x00'
    return b + b'\x00' * (-len(b) % 4)


def rename_material(raw, old, new):
    """a material record's name old -> new; returns (raw, count). Each record: u16 tag 0xA700 ('00 a7'), u16 index, then the name (NUL-padded to 4)
    and its type / picture strings (the block starts with tag 0xA1B2 + count). 2026-11-29: the first version looked for 0xA1B2 before the name, which
    only the FIRST material of a model has - on the snake doorway 1 of 26 names was renamed."""
    ob, nb = _padded(old), _padded(new)
    out, i, cnt = bytearray(), 0, 0
    while True:
        j = raw.find(ob, i)
        if j < 0:
            break
        if j % 4 == 0 and j >= 4 and raw[j - 4:j - 2] == b'\x00\xa7':
            out += raw[i:j] + nb; cnt += 1
        else:
            out += raw[i:j + len(ob)]
        i = j + len(ob)
    out += raw[i:]
    return bytes(out), cnt


# ---------------------------------------------------------------- GDTs
def entries(path):
    try:
        t = Path(path).read_text(encoding='utf-8-sig', errors='replace')
    except OSError:
        return {}
    return {(m.group(2).lower(), m.group(1).lower()): (m.group(1), m.group(3), m.group(0)) for m in ENTRY.finditer(t)}


def gdt_folders(bo3):
    lst = bo3 / 'bin' / 'converter_gdt_dirs_0.txt'
    return [x.strip() for x in lst.read_text(encoding='utf-8-sig', errors='replace').splitlines() if x.strip()] if lst.is_file() else ['source_data']


def field(body, k):
    m = re.search(r'"%s" "([^"]*)"' % re.escape(k), body)
    return m.group(1) if m else ''


def family(t):
    t = (t or '').lower()
    return frozenset(label for w, label in FAMILY_WORDS if w in t)


_MD5 = {}


def md5(p):
    """(2026-12-19) once per file and version: the same borrowed picture was hashed again for every material using it"""
    try:
        st = os.stat(p)
        k = (os.path.normcase(str(p)), st.st_size, st.st_mtime_ns)
        if k not in _MD5:
            _MD5[k] = hashlib.md5(Path(p).read_bytes()).hexdigest()
        return _MD5[k]
    except OSError:
        return None


def left_out(pkg):
    """(kind, name) of every asset the installer left out (already_defined.txt). A line is '<kind> <name>', or for a material the installer
    compared '<kind> <name> DIFFERS from the one in use (<file>): <what>' - only its first two words are the asset. (2026-12-06, zm_nuke_b
    road missing textures) reading two-word lines only skipped every material with that note: 438 on zm_nuke_b, exactly the ones known to
    differ (the road asphalt borrowed another port's splined DECAL). 'renamed ...' lines are not left out (ours is kept under the map's name)."""
    out = set()
    for f in (pkg / 'installer' / 'already_defined.txt', pkg / 'already_defined.txt'):
        if f.is_file():
            for x in f.read_text(encoding='utf-8-sig', errors='replace').splitlines():
                t = x.strip().split()
                if len(t) == 2 or (len(t) > 2 and t[2] == 'DIFFERS'):
                    out.add((t[0].lower(), t[1].lower()))
            return out
    return out


def stock_types(bo3):
    """materialType names this BO3 folder has a techset definition for (stock + installed custom ones)"""
    out = set()
    for d in (bo3 / 'deffiles' / 'materials', bo3 / 'share' / 'raw' / 'techsetdefs_stable'):
        if d.is_dir():
            for f in d.rglob('*'):
                if f.suffix.lower() in ('.techsetdef', '.mtl', '.template'):
                    out.add(f.stem.lower())
    return out


INDEX_VERSION = 1
_INDEX = {}          # bo3 folder -> (order, files): one walk per run, shared by plan() and learn_slots()


def _index_path(bo3):
    base = Path(os.environ.get('LOCALAPPDATA') or Path.home()) / 'cw_bo3_package'
    return base / ('gdt_index_%s.json.gz' % hashlib.md5(os.path.normcase(str(bo3)).encode()).hexdigest()[:12])


def _scan(path, stock):
    """what this check needs from one GDT: its entry names, its pictures' semantics and (Treyarch's own) material slots"""
    n, imgs, mats = [], [], []
    for (kind, name), (_, body, _) in entries(path).items():
        n.append([kind, name])
        if kind == 'image':
            imgs.append([name, field(body, 'semantic')])
        elif kind == 'material' and stock:
            mats.append([field(body, 'materialType'), re.findall(r'"(\w*Map\w*)" "([^"]+)"', body)])
    return dict(n=n, i=imgs, ms=mats)


def _gdts_in(top):
    """(2026-12-19) (path, stat) of every .gdt below top, in os.walk's order (a folder's files, then its folders in listing order; links to
    folders not followed). DirEntry.stat() on Windows comes with the folder listing: os.walk + os.stat took 58.7 s for 20,314 GDTs."""
    try:
        with os.scandir(top) as it:
            ents = list(it)
    except OSError:
        return
    dirs = []
    for e in ents:
        try:
            if e.is_dir():
                if not e.is_symlink():
                    dirs.append(e.path)
                continue
            if e.name.lower().endswith('.gdt'):
                yield e.path, e.stat()
        except OSError:
            continue
    for d in dirs:
        yield from _gdts_in(d)


def gdt_index(bo3, say=None):
    """(2026-11-29) every GDT gdtdb reads, in its order -> (paths, {normcase path: scan}). The scans are kept between runs
    (%LOCALAPPDATA%/cw_bo3_package/gdt_index_*.json.gz) and a GDT is read again only when its size or date changed: the full read of
    ~20,000 GDTs (~1 GB) on every install took minutes, twice (plan and learn_slots)."""
    import gzip
    key = os.path.normcase(str(bo3))
    if key in _INDEX:
        return _INDEX[key]
    f = _index_path(bo3)
    old = {}
    try:
        d = json.loads(gzip.decompress(f.read_bytes()).decode('utf8'))
        old = d.get('files') or {} if d.get('v') == INDEX_VERSION else {}
    except (OSError, ValueError, EOFError):
        old = {}
    order, files, read, t0 = [], {}, 0, time.time()
    for d in gdt_folders(bo3):
        for p, st in _gdts_in(str(bo3 / d)):
                k = os.path.normcase(p)
                e = old.get(k)
                if not e or e.get('s') != st.st_size or e.get('m') != st.st_mtime_ns:
                    e = _scan(p, is_stock(os.path.relpath(p, str(bo3))))
                    e['s'], e['m'] = st.st_size, st.st_mtime_ns
                    read += 1
                files[k] = e
                order.append(p)
    if read:
        try:
            f.parent.mkdir(parents=True, exist_ok=True)
            tmp = f.with_suffix('.tmp')
            tmp.write_bytes(gzip.compress(json.dumps(dict(v=INDEX_VERSION, files=files)).encode('utf8'), 5))
            os.replace(tmp, f)
        except OSError as e:
            if say:
                say('!! the GDT index could not be kept (%s): the next install reads every GDT again' % e)
    if say:
        say('   %d GDTs: %d read (new or changed), %d known from the last run (%.0f s)' % (len(order), read, len(order) - read, time.time() - t0))
    _INDEX[key] = (order, files)
    return _INDEX[key]


class Served(object):
    """the definition gdtdb uses for each name (the first GDT in its order), parsed only for the names asked for"""

    def __init__(self, order, files, skip):
        self.where, self._parsed = {}, {}
        for p in order:
            k = os.path.normcase(p)
            if k in skip:
                continue
            for kind, name in files[k]['n']:
                self.where.setdefault((kind, name), p)

    def __contains__(self, k):
        return k in self.where

    def __getitem__(self, k):
        p = self.where[k]
        if p not in self._parsed:
            self._parsed[p] = entries(p)
        return self._parsed[p][k], Path(p)

    def get(self, k, default=None):
        return self[k] if k in self.where else default


def plan(bo3, pkg):
    mine_gdts = {}          # installed GDT path (normcase) -> package GDT path
    ours = {}
    for g in (pkg / 'bo3').rglob('*.gdt'):
        inst = bo3 / g.relative_to(pkg / 'bo3')
        mine_gdts[os.path.normcase(str(inst))] = g
        for k, v in entries(g).items():
            ours.setdefault(k, (v, inst))
    lo = left_out(pkg)
    order, files = gdt_index(bo3, print)
    served = Served(order, files, set(mine_gdts))
    types = stock_types(bo3)

    def picture_file(name, from_ours):
        src = ours if from_ours else served
        e = src.get(('image', name.lower()))
        if not e:
            return None
        rel = field(e[0][1], 'baseImage')
        return (pkg / 'bo3' / rel) if from_ours else (bo3 / rel)

    vd = volume_decal_materials(pkg)
    rows = []
    for kind, name in sorted(lo):
        if kind != 'material' or (kind, name) not in ours or (kind, name) not in served:
            continue
        (oname, obody, _), _inst = ours[(kind, name)]
        (_, sbody, _), sfile = served[(kind, name)]
        ot, st = field(obody, 'materialType'), field(sbody, 'materialType')
        why = []
        if family(ot) != family(st):
            why.append('kind of surface: this export %s, in use %s' % ('/'.join(sorted(family(ot))) or 'opaque', '/'.join(sorted(family(st))) or 'opaque'))
        if types and st.lower() not in types:
            why.append('the type in use (%s) is not a BO3 type this folder defines' % st)
        rel = str(sfile.relative_to(bo3)) if str(sfile).lower().startswith(str(bo3).lower()) else str(sfile)
        sev = 'SERIOUS' if why else None
        if is_stock(rel):
            sev = 'BO3_OWN' if (why or ot != st) else None
        if ot != st and not why:
            why.append('type variant: %s vs %s' % (ot, st))
        for slot in PICTURE_SLOTS:
            a, b = field(obody, slot), field(sbody, slot)
            if a.startswith('$') or b.startswith('$') or not a or not b:
                if a != b and (a or b):
                    why.append('%s: %s vs %s' % (slot, a or '-', b or '-'))
                continue
            fa, fb = picture_file(a, True), picture_file(b, False)
            if fa is None or fb is None or md5(fa) != md5(fb):
                why.append('%s picture differs (%s vs %s)' % (slot, a, b))
        # (2026-12-07, mp_kgb link crash) the definition in use is broken when a picture it names has no file on disk: _midgetblaster's
        # t7_decal_trim_seam_clean_nml names i_t7_decal_trim_seam_clean_nml_m, whose .png is missing and whose usage is colour, not reveal -
        # the material got no techset and the linker crashed. Broken is SERIOUS wherever it comes from, Treyarch's folders included.
        broken = []
        for slot, val in re.findall(r'"(\w*[Mm]ap\w*)" "([^"$][^"]*)"', sbody):
            p = picture_file(val, False)
            if p is None or not Path(p).is_file():
                broken.append('%s %s' % (slot, val))
        if broken:
            sev = 'SERIOUS'
            why.append('the definition in use is BROKEN: picture with no file on disk (%s)' % ', '.join(broken[:3]))
        elif why and is_stock(rel):
            # (2026-12-07) Treyarch's definition is kept even when only its pictures differ (is_stock: never swapped); before, a picture-only
            # difference fell through to DIFFERS and [A] could swap a t7 / _midgetblaster material (zm_mauer: 300 such rows)
            sev = 'BO3_OWN'
        elif why and sev is None:
            # (2026-12-07, zm_mauer: 1,022 of 1,415 DIFFERS came from _custom\<your name>\models\t9 - zm_silver's experiment GDTs, made with older rules;
            # the puddle t8_decal_grunge_water_puddle_tiling_01_128 drew as $white_diffuse from there, white on the floor, and [S] did not offer it)
            # another port's definition that differs is never right for this map: its own export is. SERIOUS, so [S] gives this map its copy.
            sev = 'SERIOUS'
            why.append('defined by another port (%s), not by BO3: that version differs from this map\'s own export' % rel)
        if name in vd and 'decal' not in family(st) and 'decal' in family(ot):
            # (2026-12-08, mp_diesel) placed as a VOLUME DECAL by this map: only a decal type can be built with the vd/ prefix; any other stops
            # the link ("One or more shaders failed to compile"). SERIOUS wherever the definition comes from, Treyarch's folders included.
            sev = 'SERIOUS'
            why.append('this map places it as a VOLUME DECAL and the definition in use (%s) is not a decal type: the link cannot build it' % st)
        rows.append(dict(material=oname, severity=sev or ('DIFFERS' if why else 'SAME'), this_export=ot, in_use=st, in_use_from=rel, why=why))
    return rows, ours, served, picture_file


def learn_slots(bo3):
    """from Treyarch's own materials in this BO3 folder: {(materialType, field): (Counter of picture semantics, Counter of built-ins)}"""
    import collections
    order, files = gdt_index(bo3)
    imgs, mats = {}, []
    for p in order:
        e = files[os.path.normcase(p)]
        for name, sem in e['i']:
            imgs.setdefault(name, sem)
        mats.extend(e['ms'])
    out = collections.defaultdict(lambda: (collections.Counter(), collections.Counter()))
    for t, pairs in mats:
        for k, v in pairs:
            sems, builtins = out[(t, k)]
            if v.startswith('$'):
                builtins[v] += 1
            elif imgs.get(v.lower()):
                sems[imgs[v.lower()]] += 1
    return out, imgs


def slot_check(bo3, pkg, fix, say):
    """this package's installed materials: built-in pictures and picture semantics compared with what Treyarch's materials of the same type bind in
    the same field. A built-in never seen there -> the one Treyarch uses most (with --fix-slots); a picture whose semantic Treyarch never uses there ->
    listed (2026-11-29: zm_game_show's van windows had the normal-map built-in $identitynormalmap in glass_nocolor_mix's gloss slot colorMap02)"""
    learned, imgs = learn_slots(bo3)
    # the KIND of each built-in: the picture semantics of the slots Treyarch binds it in. Only a built-in whose kind can never fit the slot is wrong
    # ($identitynormalmap - a normal map - in a gloss slot); one Treyarch merely did not happen to use there ($color vs $black_color) is a choice of
    # the export and is left alone.
    kinds = {}
    for (t, k), (sems, builtins) in learned.items():
        for b in builtins:
            kinds.setdefault(b, set()).update(sems)
    ours = {}
    for g in (pkg / 'bo3').rglob('*.gdt'):
        for k, v in entries(g).items():
            if k[0] == 'image':
                ours[k[1]] = field(v[1], 'semantic')
    bad_builtin, bad_sem, changed = [], [], 0
    for g in (pkg / 'bo3').rglob('*.gdt'):
        inst = bo3 / g.relative_to(pkg / 'bo3')
        if not inst.is_file():
            continue
        s = inst.read_text(encoding='utf-8-sig', errors='replace')
        new = s
        for m in ENTRY.finditer(s):
            if m.group(2) != 'material':
                continue
            body = m.group(3)
            t = field(body, 'materialType')
            nb = body
            for k, v in re.findall(r'"(\w*Map\w*)" "([^"]+)"', body):
                sems, builtins = learned.get((t, k), (None, None)) if (t, k) in learned else (None, None)
                if not sems and not builtins:
                    continue
                if v.startswith('$'):
                    if builtins and v not in builtins and sems and kinds.get(v) and not (kinds[v] & set(sems)):
                        best = builtins.most_common(1)[0][0]
                        bad_builtin.append((m.group(1), t, k, v, best))
                        if fix:
                            nb = nb.replace('"%s" "%s"' % (k, v), '"%s" "%s"' % (k, best))
                else:
                    sem = ours.get(v.lower()) or imgs.get(v.lower())
                    if sem and sems and sem not in sems and sum(sems.values()) >= 3:
                        bad_sem.append((m.group(1), t, k, v, sem, sems.most_common(1)[0][0]))
            if nb != body:
                new = new.replace(m.group(0), m.group(0).replace(body, nb), 1)
                changed += 1
        if fix and new != s:
            kit = pkg / 'installer' if (pkg / 'installer').is_dir() else pkg
            keep = kit / 'material_swaps' / 'gdt_before_slot_fix' / inst.name
            keep.parent.mkdir(parents=True, exist_ok=True)
            if not keep.exists():
                shutil.copy2(inst, keep)
            inst.write_text(new, encoding='utf8', newline='')
    say('')
    say('Pictures in the right slots (compared with what Treyarch\'s own materials of the same type use in the same field):')
    say('   built-in pictures of the wrong kind: %d%s' % (len(bad_builtin), ' - replaced' if fix and bad_builtin else ''))
    for x in bad_builtin[:15]:
        say('      %-48s %-30s %-16s %s -> %s' % x)
    say('   pictures whose semantic Treyarch never uses in that slot: %d (listed, not changed)' % len(bad_sem))
    for x in bad_sem[:15]:
        say('      %-48s %-30s %-16s %s is %s (usual: %s)' % x)
    return dict(builtins=[list(x) for x in bad_builtin], semantics=[list(x) for x in bad_sem])


def model_files(pkg):
    return sorted((pkg / 'bo3' / 'model_export').rglob('*.xmodel_bin')) if (pkg / 'bo3' / 'model_export').is_dir() else []


_READ = {}          # installed model file -> its bytes as users() read them (only files that name a material asked for)


def _read_once(p):
    raw = _READ.pop(str(p), None)
    return raw if raw is not None else read_bin(p)


def users(pkg, bo3, names, say):
    """{material name lower: [installed model files using it]} - reads every model file of the package once"""
    want = {n.lower(): _padded(n) for n in names}
    out = {n: [] for n in want}
    files = model_files(pkg)
    t0 = time.time()
    for i, f in enumerate(files):
        inst = bo3 / f.relative_to(pkg / 'bo3')
        if not inst.is_file():
            continue
        try:
            raw = read_bin(inst)
        except Exception:
            continue
        hit = False
        for n, b in want.items():
            if b in raw:
                out[n].append(inst)
                hit = True
        if hit:
            _READ[str(inst)] = raw          # (2026-12-19) unpacked once: the change below starts from these bytes
        if i and i % 500 == 0:
            say('      read %d of %d model files (%.0f s)' % (i, len(files), time.time() - t0))
    return out


def map_name(pkg):
    for f in (pkg / 'installer' / 'map.json', pkg / 'map.json'):
        if f.is_file():
            try:
                d = json.loads(f.read_text(encoding='utf-8-sig'))
                n = (d.get('maps') or [d])[0].get('name')
                if n:
                    return n
            except (ValueError, IndexError, AttributeError):
                pass
    return pkg.name.replace('_bo3_package', '')


def apply(bo3, pkg, rows, ours, served, picture_file, chosen, say):
    kit = pkg / 'installer' if (pkg / 'installer').is_dir() else pkg
    rec_file = kit / 'material_swaps.json'
    if rec_file.is_file():
        shorten_names(bo3, pkg, say)          # (2026-12-08) earlier swaps named past 63 characters: mended first
    rec = json.loads(rec_file.read_text(encoding='utf8')) if rec_file.is_file() else dict(swaps=[], images=[], models={}, gdts={})
    rec.setdefault('prefabs', {})
    done = {s['material'].lower() for s in rec['swaps']}
    suffix = '_' + map_name(pkg)
    todo = [r for r in rows if r['material'].lower() in chosen and r['material'].lower() not in done]
    if not todo:
        say('Nothing to swap.')
        return 0
    new_of = {r['material'].lower(): swap_name(r['material'], suffix) for r in todo}
    say('Finding the model files that use %d materials...' % len(todo))
    use = users(pkg, bo3, [r['material'] for r in todo], say)
    # (2026-12-04 zm_nuke) a picture the installer already gave this map's own name (already_defined.txt "renamed image X -> X_<map>") is
    # defined once in the installed GDT: the copy points at it, never defines it a second time (gdtDB refuses duplicate assets)
    installed_images = set()
    for gp in {str(inst) for (_v, inst) in ours.values()}:
        try:
            installed_images.update(n.lower() for n in re.findall(r'^\t"([^"]+)" \( "image\.gdf" \)', Path(gp).read_text(encoding='utf-8-sig', errors='replace'), re.M))
        except OSError:
            pass
    add = {}          # installed GDT -> [entry text]
    for r in todo:
        name = r['material']
        (_, body, text), inst = ours[('material', name.lower())]
        new = new_of[name.lower()]
        text = text.replace('\t"%s" (' % name, '\t"%s" (' % new, 1)
        for slot, val in re.findall(r'"(\w*[Mm]ap\w*)" "([^"$][^"]*)"', body):
            k = ('image', val.lower())
            if k not in served or k not in ours:
                continue          # this package defines it itself (or nobody does): nothing borrowed
            fa, fb = picture_file(val, True), picture_file(val, False)
            if fa is not None and fb is not None and md5(fa) == md5(fb):
                continue          # the borrowed picture is the same file contents: share it
            nimg = swap_name(val, suffix)
            if nimg.lower() in installed_images:
                pass          # the installer's own copy under this map's name: used as it is
            elif not any(i['image'].lower() == val.lower() for i in rec['images']):
                (_, _, itext), iinst = ours[k]
                add.setdefault(str(iinst), []).append(itext.replace('\t"%s" (' % val, '\t"%s" (' % nimg, 1))
                rec['images'].append(dict(image=val, as_=nimg, gdt=str(iinst)))
            text = text.replace('"%s" "%s"' % (slot, val), '"%s" "%s"' % (slot, nimg))
        add.setdefault(str(inst), []).append(text)
        rec['swaps'].append(dict(material=name, as_=new, gdt=str(inst), was_in_use=r['in_use'], this_export=r['this_export'], why=r['why'],
                                 models=[str(p.relative_to(bo3)) for p in use.get(name.lower(), [])]))
    # GDTs (a copy of each before the first change)
    for g, texts in add.items():
        gp = Path(g)
        keep = kit / 'material_swaps' / 'gdt_before' / (gp.relative_to(bo3) if str(gp).lower().startswith(str(bo3).lower()) else gp.name)
        keep.parent.mkdir(parents=True, exist_ok=True)
        if not keep.exists():
            shutil.copy2(gp, keep)
            rec['gdts'][str(gp)] = str(keep)
        with open(gp, encoding='utf-8-sig', errors='replace', newline='') as fh:          # (2026-12-08) line endings kept (read_text made CRLF LF)
            s = fh.read()
        nl = '\r\n' if '\r\n' in s else '\n'
        i = s.rstrip().rfind('}')
        gp.write_text(s[:i] + ''.join((t if t.endswith('\n') else t + '\n').replace('\r\n', '\n').replace('\n', nl) for t in texts) + s[i:], encoding='utf8', newline='')
    # model files
    changed = 0
    by_model = {}
    for r in todo:
        for p in use.get(r['material'].lower(), []):
            by_model.setdefault(p, []).append(r['material'])
    left = []
    for p, names in by_model.items():
        raw = _read_once(p)
        n_total = 0
        for name in names:
            raw, n = rename_material(raw, name, new_of[name.lower()])
            n_total += n
        left += [(p, name) for name in names if _padded(name) in raw]
        if not n_total:
            continue
        keep = kit / 'material_swaps' / 'models_before' / p.relative_to(bo3 / 'model_export')
        keep.parent.mkdir(parents=True, exist_ok=True)
        if not keep.exists():
            _keep(p, keep)
            rec['models'][str(p)] = str(keep)
        write_bin(p, raw)
        check = read_bin(p)
        assert check == raw, 'model file did not read back: %s' % p
        changed += 1
    # (2026-12-08) volume decals name their material in the installed prefabs, not in a model file: pointed at the map-only name there
    vd = volume_decal_materials(pkg)
    vd_todo = {r['material']: new_of[r['material'].lower()] for r in todo if r['material'].lower() in vd}
    vd_files = 0
    if vd_todo:
        for f in sorted((pkg / 'bo3' / 'map_source').rglob('*.map')):
            p = bo3 / f.relative_to(pkg / 'bo3')
            if not p.is_file():
                continue
            raw = p.read_bytes()
            nb = raw
            for old, new in vd_todo.items():
                nb = re.sub(rb'("modeloverridematerial" ")' + re.escape(old.encode()) + rb'"', lambda m_, n_=new: m_.group(1) + n_.encode() + b'"', nb, flags=re.I)
            if nb == raw:
                continue
            keep = kit / 'material_swaps' / 'prefabs_before' / p.relative_to(bo3 / 'map_source')
            keep.parent.mkdir(parents=True, exist_ok=True)
            if not keep.exists():
                shutil.copy2(p, keep)
                rec['prefabs'][str(p)] = str(keep)
            p.write_bytes(nb)
            vd_files += 1
        for s in rec['swaps']:
            if s['material'] in vd_todo:
                s['prefabs'] = True
        say('Volume decals pointed at the map-only copies: %s in %d prefab file(s) (NEEDS A MAP COMPILE: volume decals are compiled into the map)' % (
            ', '.join('%s -> %s' % kv for kv in vd_todo.items()), vd_files))
    rec.setdefault('after', {}).update({k: md5(k) for k in list(rec['gdts']) + list(rec['models']) + list(rec['prefabs']) if Path(k).is_file()})          # undo can tell an edit made since
    rec_file.write_text(json.dumps(rec, indent=1), encoding='utf8')
    say('Swapped %d materials: own copies written, %d model files now use them (backups and record: %s).' % (len(todo), changed, rec_file))
    if left:
        say('!! %d material names were NOT renamed in their model files (e.g. %s in %s): those parts still use the borrowed version.' % (len(left), left[0][1], left[0][0]))
        return 4
    return 0


def shorten_names(bo3, pkg, say):
    """(2026-12-08, mp_diesel) swaps made before NAME_MAX could name a copy past 63 characters, which the linker cuts and then cannot find
    (or finds the borrowed original under). Each such material / picture copy is renamed to swap_name() in the GDT that defines it, in the
    material entries that name the picture, in its model files and in the record. The backups of the first swap stay valid (undo puts the
    files back as they were before any swap). -> number of names mended"""
    kit = pkg / 'installer' if (pkg / 'installer').is_dir() else pkg
    rec_file = kit / 'material_swaps.json'
    if not rec_file.is_file():
        return 0
    rec = json.loads(rec_file.read_text(encoding='utf8'))
    mats = [s for s in rec['swaps'] if len(s['as_']) > NAME_MAX]
    imgs = [i for i in rec['images'] if len(i['as_']) > NAME_MAX]
    if not mats and not imgs:
        return 0
    ren = {}          # gdt path -> [(old entry name, new)]
    for s in mats:
        new = swap_name(s['material'], s['as_'][len(s['material']):])
        ren.setdefault(s['gdt'], []).append((s['as_'], new))
        for m in s.get('models') or []:
            p = bo3 / m
            if p.is_file():
                raw, n = rename_material(read_bin(p), s['as_'], new)
                if n:
                    write_bin(p, raw)
                    assert read_bin(p) == raw
        say('   name cut to %d characters: %s -> %s' % (NAME_MAX, s['as_'], new))
        s['as_'] = new
    img_new = {}
    for i in imgs:
        new = swap_name(i['image'], i['as_'][len(i['image']):])
        ren.setdefault(i['gdt'], []).append((i['as_'], new))
        img_new[i['as_']] = new
        say('   picture name cut to %d characters: %s -> %s' % (NAME_MAX, i['as_'], new))
        i['as_'] = new
    for g in set(ren) | ({s['gdt'] for s in rec['swaps']} if img_new else set()):
        gp = Path(g)
        if not gp.is_file():
            continue
        with open(gp, encoding='utf-8-sig', errors='replace', newline='') as fh:          # line endings kept
            t = fh.read()
        for old, new in ren.get(g, []):
            t = t.replace('\t"%s" (' % old, '\t"%s" (' % new)
        for old, new in img_new.items():
            t = t.replace('" "%s"' % old, '" "%s"' % new)
        gp.write_text(t, encoding='utf8', newline='')
    rec.setdefault('after', {}).update({k: md5(k) for k in list(rec['gdts']) + list(rec['models']) + list((rec.get('prefabs') or {})) if Path(k).is_file()})
    rec_file.write_text(json.dumps(rec, indent=1), encoding='utf8')
    say('Mended %d material and %d picture names that were longer than %d characters (Black Ops III cuts them and cannot find them).' % (len(mats), len(imgs), NAME_MAX))
    return len(mats) + len(imgs)


def resync(bo3, pkg, say):
    """point every model file of the recorded swaps at the map-only names again (repairs files a swap changed only partly)"""
    kit = pkg / 'installer' if (pkg / 'installer').is_dir() else pkg
    rec_file = kit / 'material_swaps.json'
    if not rec_file.is_file():
        say('No swaps recorded for this package.')
        return 0
    shorten_names(bo3, pkg, say)
    rec = json.loads(rec_file.read_text(encoding='utf8'))
    by_model = {}
    for s in rec['swaps']:
        for m in s['models']:
            by_model.setdefault(bo3 / m, []).append((s['material'], s['as_']))
    fixed = names = 0
    for p, pairs in by_model.items():
        if not p.is_file():
            continue
        raw = read_bin(p)
        n_total = 0
        for old, new in pairs:
            raw, n = rename_material(raw, old, new)
            n_total += n
        if n_total:
            keep = kit / 'material_swaps' / 'models_before' / p.relative_to(bo3 / 'model_export')
            if not keep.exists():
                keep.parent.mkdir(parents=True, exist_ok=True)
                _keep(p, keep)
                rec['models'][str(p)] = str(keep)
            write_bin(p, raw)
            assert read_bin(p) == raw
            fixed += 1
            names += n_total
    left = sum(1 for p, pairs in by_model.items() if p.is_file() for old, _ in pairs if _padded(old) in read_bin(p))
    rec_file.write_text(json.dumps(rec, indent=1), encoding='utf8')
    say('Re-synced: %d model files, %d more names pointed at the map-only copies; old names still in those files: %d' % (fixed, names, left))
    return 0 if not left else 4


def undo(bo3, pkg, say):
    """put back every GDT and model file a swap changed. (2026-11-30) The backups go with the record, so a second try (S, undo, A, undo...)
    makes fresh ones; a file changed since the swap (an edit in the asset editor) is kept aside first and said."""
    kit = pkg / 'installer' if (pkg / 'installer').is_dir() else pkg
    rec_file = kit / 'material_swaps.json'
    if not rec_file.is_file():
        say('No swaps recorded for this package: nothing to undo.')
        return 0
    rec = json.loads(rec_file.read_text(encoding='utf8'))
    stamp = time.strftime('%Y%m%d_%H%M%S')
    gone = kit / ('material_swaps.undone_%s' % stamp)
    n = 1
    while gone.exists() or gone.with_name(gone.name + '.json').exists():
        n += 1
        gone = kit / ('material_swaps.undone_%s_%d' % (stamp, n))
    after, edited, missing = rec.get('after') or {}, [], []
    for dst, src in list(rec['gdts'].items()) + list(rec['models'].items()) + list((rec.get('prefabs') or {}).items()) + list((rec.get('other') or {}).items()):
        if not Path(src).is_file():
            missing.append(dst)
            continue
        if Path(dst).is_file() and dst in after and md5(dst) != after[dst]:
            keep = gone / 'edited_since_the_swap' / Path(dst).name
            keep.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(dst, keep)
            edited.append(dst)
        shutil.copy2(src, dst)
    if (kit / 'material_swaps').is_dir():
        shutil.move(str(kit / 'material_swaps'), str(gone / 'backups'))
    rec_file.rename(gone.with_name(gone.name + '.json'))
    say('Undone: %d swapped materials. Put back %d GDTs and %d model files as they were before the swaps.' % (len(rec['swaps']), len(rec['gdts']), len(rec['models'])))
    if edited:
        say('!! %d of those files were changed after the swap (an edit?): the changed versions are kept in %s' % (len(edited), gone / 'edited_since_the_swap'))
    if missing:
        say('!! %d files could not be put back: their backup is missing (%s)' % (len(missing), missing[0]))
        return 4
    return 0


# ---------------------------------------------------------------- the current package wins (2026-12-10)
PICTURE_EXT = ('.tif', '.tga', '.png', '.dds', '.jpg', '.exr', '.psd')
FILE_EXT = PICTURE_EXT + ('.xmodel_bin', '.xmodel_export', '.xanim_bin', '.xanim_export')
FIELD = re.compile(r'^\t\t"([^"]+)" "([^"]*)"', re.M)


def _kit(pkg):
    return pkg / 'installer' if (pkg / 'installer').is_dir() else pkg


def _lp(p):
    """a path Windows reads past 260 characters (the \\\\?\\ form), elsewhere the path itself"""
    s = os.path.abspath(str(p))
    return '\\\\?\\' + s if os.name == 'nt' and not s.startswith('\\\\') else s


def _isfile(p):
    return p is not None and os.path.isfile(_lp(p))


def _md5(p):
    try:
        with open(_lp(p), 'rb') as f:
            return hashlib.md5(f.read()).hexdigest()
    except OSError:
        return None


def _file_of(bo3, pkg, val, ours):
    """the file a GDT field names: relative to the Black Ops III folder (ours: the package's copy when the installed one is not there)"""
    v = val.replace('/', '\\')
    if re.match(r'^[A-Za-z]:\\', v):
        return Path(v)
    p = bo3 / v
    if ours and not _isfile(p):
        p = pkg / 'bo3' / v
    return p


def differences(our_body, their_body, bo3, pkg):
    """what the definition another GDT holds says differently from ours -> ['field theirs -> ours', ...] (empty = the same). A field naming a
    file (picture, model) compares the files' contents, not their paths; one whose file is not on this PC counts as different (broken)."""
    a, b = dict(FIELD.findall(our_body)), dict(FIELD.findall(their_body))
    out = []
    for k in sorted(set(a) | set(b)):
        va, vb = a.get(k, ''), b.get(k, '')
        if va.lower().endswith(FILE_EXT) or vb.lower().endswith(FILE_EXT):
            fb = _file_of(bo3, pkg, vb, False) if vb else None
            if vb and not _isfile(fb):
                out.append('%s %s: NO SUCH FILE on this PC' % (k, vb))
                continue
            if va.replace('/', '\\').lower() == vb.replace('/', '\\').lower():
                continue          # the same file on disk
            if not va or not vb or _md5(_file_of(bo3, pkg, va, True)) != _md5(fb):
                out.append('%s %s -> %s' % (k, vb or '-', va or '-'))
        elif va != vb:
            out.append('%s %s -> %s' % (k, vb or '-', va or '-'))
    return out


def _read_keep(p):
    with open(_lp(p), encoding='utf-8-sig', errors='replace', newline='') as fh:          # line endings kept
        return fh.read()


def _write_keep(p, text):
    with open(_lp(p), 'w', encoding='utf8', newline='') as fh:
        fh.write(text)


def _swaps_still_valid(bo3, pkg, rec, say):
    """an earlier swap record whose files this install copied again (they are the package's own again): the record is moved aside, so the
    swaps it lists are not taken as done"""
    after = rec.get('after') or {}
    gone = [k for k, v in after.items() if Path(k).is_file() and _md5(k) != v]
    return not gone


def package_wins(bo3, pkg, say, report=None):
    """(2026-12-10, "the current package wins") run by install.bat right after it copied the files, before the asset database is updated.
    Black Ops III uses the FIRST definition of a name across all GDTs. Every name this package defines that another GDT also defines:
      - the other GDT is a leftover of THIS SAME map (a cold_war\\<map>\\ folder no longer in the package): it is moved out (kept in
        installer\\package_wins\\leftovers_<time>\\), never renamed around;
      - the same definition (same fields, same file contents): shared, nothing to do;
      - Black Ops III's own (Treyarch's GDTs) that works: kept, listed (never swapped, as before);
      - otherwise (another port's, or one whose picture / model file is not on this PC): this map gets its OWN copy under <name>_<map>
        (pictures, materials, models), our materials / model files / prefabs / effects / lens flares are pointed at it. The other GDTs are
        never changed. Backups and the record go where fix_materials.bat keeps its own (installer\\material_swaps\\, material_swaps.json):
        `material_conflicts.py --undo` (fix_materials.bat, U) puts every file back.
    -> report dict (also written to installer\\package_wins.json)"""
    kit = _kit(pkg)
    mapn = map_name(pkg)
    suffix = '_' + mapn
    stamp = time.strftime('%Y%m%d_%H%M%S')
    rep = dict(map=mapn, leftovers_removed=[], renamed=[], kept_bo3_own=[], not_renamable=[], same=0, models_changed=0, prefabs_changed=0,
               effects_changed=0, lensflares_changed=0, problems=[])
    rec_file = kit / 'material_swaps.json'
    if rec_file.is_file():
        try:
            old = json.loads(rec_file.read_text(encoding='utf8'))
        except ValueError:
            old = {}
        if not _swaps_still_valid(bo3, pkg, old, say):
            away = kit / ('material_swaps.superseded_%s' % stamp)
            away.mkdir(parents=True, exist_ok=True)
            if (kit / 'material_swaps').is_dir():
                shutil.move(str(kit / 'material_swaps'), str(away / 'backups'))
            rec_file.rename(away / 'material_swaps.json')
            say('   the earlier material swaps of this package were for files this install copied again: their record is kept in %s' % away.name)
    mine, ours = {}, {}
    for g in sorted((pkg / 'bo3').rglob('*.gdt')):
        inst = bo3 / g.relative_to(pkg / 'bo3')
        if not _isfile(inst):
            rep['problems'].append('our GDT is not in Black Ops III: %s' % inst.relative_to(bo3))
            continue
        mine[os.path.normcase(str(inst))] = inst
        for k, v in entries(inst).items():
            ours.setdefault(k, (v[0], v[1], v[2], inst))
    order, files = gdt_index(bo3, say)
    tag = '\\cold_war\\%s\\' % mapn.lower()
    # 1. leftovers of this same map: moved out
    left = set()
    for p in order:
        k = os.path.normcase(p)
        if k in mine:
            continue
        rel = os.path.relpath(p, str(bo3))
        if tag in ('\\' + rel.replace('/', '\\').lower()) and any(tuple(x) in ours for x in files[k]['n']):
            left.add(p)
    for p in sorted(left):
        rel = os.path.relpath(p, str(bo3))
        to = kit / 'package_wins' / ('leftovers_' + stamp) / rel
        to.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(_lp(p), _lp(to))
        rep['leftovers_removed'].append(rel)
        say('   leftover of an earlier install of %s moved out (kept in installer\\package_wins\\leftovers_%s): %s' % (mapn, stamp, rel))
    served = Served(order, files, set(mine) | {os.path.normcase(p) for p in left})
    # 2. what differs, in order: pictures, then materials (they name pictures), then models (their files name materials)
    renamed = {'image': {}, 'material': {}, 'xmodel': {}}
    for kind in ('image', 'material', 'xmodel', None):
        keys = sorted(k for k in ours if (k[0] == kind if kind else k[0] not in renamed))
        for key in keys:
            if key not in served:
                continue
            try:
                (_, tbody, _), tfile = served[key]
            except KeyError:
                continue
            real, obody, _otext, inst = ours[key]
            ob = obody
            for old_, new_ in list(renamed['image'].items()) + list(renamed['material'].items()):
                ob = ob.replace('" "%s"' % old_, '" "%s"' % new_)
            diff = differences(ob, tbody, bo3, pkg)
            if not diff:
                rep['same'] += 1
                continue
            rel = os.path.relpath(str(tfile), str(bo3)) if str(tfile).lower().startswith(str(bo3).lower()) else str(tfile)
            broken = any('NO SUCH FILE' in d for d in diff)
            # (2026-12-11, Moscow: 31 trash bags "warping in and out of itself") Cold War reuses BO3 MODEL names; the _midgetblaster pack's
            # p7_fxanim_gp_trash_bag_small_01_white_s3_mod_mp is an animated bag set rigid, its file its LOD5. A MODEL another set defines
            # differently gets this map's own copy even from _midgetblaster; its materials / pictures stay kept as before.
            if is_stock(rel) and not broken and not (key[0] == 'xmodel' and model_never_stock(rel)):
                rep['kept_bo3_own'].append(dict(kind=key[0], name=real, other=rel, why=diff[:4]))
                continue
            if key[0] not in renamed:
                rep['not_renamable'].append(dict(kind=key[0], name=real, other=rel, why=diff[:4]))
                continue
            new = swap_name(real, suffix)
            if (key[0], new.lower()) in served or ((key[0], new.lower()) in ours and new.lower() != real.lower()):
                rep['problems'].append('%s %s: the map-own name %s is already defined elsewhere: NOT renamed, the other definition is used' % (key[0], real, new))
                continue
            renamed[key[0]][real] = new
            rep['renamed'].append(dict(kind=key[0], name=real, as_=new, other=rel, broken=broken, why=diff[:6]))
        if kind == 'material' and renamed['material']:
            _repoint_models(bo3, pkg, kit, renamed['material'], rep, say)
    if not any(renamed.values()):
        rep_path = Path(report) if report else kit / 'package_wins.json'
        rep_path.write_text(json.dumps(rep, indent=1), encoding='utf8')
        return rep
    rec = json.loads(rec_file.read_text(encoding='utf8')) if rec_file.is_file() else dict(swaps=[], images=[], models={}, gdts={})
    for k in ('prefabs', 'other'):
        rec.setdefault(k, {})
    # 3. our GDTs: the entries renamed, the names in them pointed at the map-own ones
    for inst in mine.values():
        t0 = _read_keep(inst)
        t = t0
        for kind_, ren in renamed.items():
            for old_, new_ in ren.items():
                t = t.replace('\t"%s" (' % old_, '\t"%s" (' % new_)
                if kind_ != 'xmodel':
                    t = t.replace('" "%s"' % old_, '" "%s"' % new_)
        if t != t0:
            _backup(inst, bo3, kit / 'material_swaps' / 'gdt_before', rec['gdts'])
            _write_keep(inst, t)
    # 4. the package's installed text files that name them: prefabs (models, volume decals), effects (materials), lens flares (pictures)
    def text_files(sub, pattern):
        root = pkg / 'bo3' / sub
        for f in (sorted(root.rglob(pattern)) if root.is_dir() else []):
            p = bo3 / f.relative_to(pkg / 'bo3')
            if _isfile(p):
                yield p
    for p in text_files('map_source', '*.map'):
        t0 = _read_keep(p)
        t = t0
        for old_, new_ in renamed['xmodel'].items():
            t = t.replace('"model" "%s"' % old_, '"model" "%s"' % new_)
        for old_, new_ in renamed['material'].items():
            t = t.replace('"modeloverridematerial" "%s"' % old_, '"modeloverridematerial" "%s"' % new_)
        if t != t0:
            _backup(p, bo3, kit / 'material_swaps' / 'prefabs_before', rec['prefabs'])
            _write_keep(p, t)
            rep['prefabs_changed'] += 1
    for sub, pattern, ren, key in (('share/raw/fx', '*.efx', renamed['material'], 'effects_changed'),
                                   ('share/raw/lensflares', '*.klf', renamed['image'], 'lensflares_changed')):
        if not ren:
            continue
        for p in text_files(sub, pattern):
            t0 = _read_keep(p)
            t = t0
            for old_, new_ in ren.items():
                t = t.replace('"%s"' % old_, '"%s"' % new_)
            if t != t0:
                _backup(p, bo3, kit / 'material_swaps' / 'other_before', rec['other'])
                _write_keep(p, t)
                rep[key] += 1
    for r in rep['renamed']:
        e = dict(by='package_wins', kind=r['kind'], gdt='', why=r['why'])
        if r['kind'] == 'material':
            rec['swaps'].append(dict(e, material=r['name'], as_=r['as_'], was_in_use=r['other'], this_export='', models=r.get('models', [])))
        elif r['kind'] == 'image':
            rec['images'].append(dict(e, image=r['name'], as_=r['as_']))
        else:
            rec.setdefault('models_renamed', []).append(dict(e, model=r['name'], as_=r['as_']))
    rec.setdefault('after', {}).update({k: md5(k) for k in list(rec['gdts']) + list(rec['models']) + list(rec['prefabs']) + list(rec['other']) if Path(k).is_file()})
    rec_file.write_text(json.dumps(rec, indent=1), encoding='utf8')
    (Path(report) if report else kit / 'package_wins.json').write_text(json.dumps(rep, indent=1), encoding='utf8')
    return rep


def _backup(p, bo3, root, book, link=False):
    """a copy of an installed file before its first change, recorded for --undo (link=True: a hard link, only for files write_bin changes)"""
    try:
        rel = Path(p).relative_to(bo3)
    except ValueError:
        rel = Path(Path(p).name)
    keep = root / rel
    if str(p) in book and Path(book[str(p)]).is_file():
        return
    keep.parent.mkdir(parents=True, exist_ok=True)
    if link:
        _keep(_lp(p), _lp(keep))
    else:
        shutil.copy2(_lp(p), _lp(keep))
    book[str(p)] = str(keep)


def _repoint_models(bo3, pkg, kit, ren, rep, say):
    """our installed model files name the map-own materials (backups first, recorded in material_swaps.json by the caller's record)"""
    rec_file = kit / 'material_swaps.json'
    rec = json.loads(rec_file.read_text(encoding='utf8')) if rec_file.is_file() else dict(swaps=[], images=[], models={}, gdts={})
    use = users(pkg, bo3, list(ren), say)
    by_model = {}
    for name, ps in use.items():
        for p in ps:
            by_model.setdefault(p, []).append(name)
    real = {n.lower(): n for n in ren}
    for p, names in by_model.items():
        raw = _read_once(p)
        n_total = 0
        for n in names:
            raw, c = rename_material(raw, real[n], ren[real[n]])
            n_total += c
        if not n_total:
            continue
        _backup(p, bo3, kit / 'material_swaps' / 'models_before', rec['models'], link=True)
        write_bin(p, raw)
        if read_bin(p) != raw:
            rep['problems'].append('model file did not read back after the change: %s' % p)
        rep['models_changed'] += 1
    for r in rep['renamed']:
        if r['kind'] == 'material':
            r['models'] = [str(Path(p).relative_to(bo3)) for p in use.get(r['name'].lower(), [])]
            if not r['models']:
                r['note'] = 'no model file of this package names it (prefab or effect material)'
    rec_file.write_text(json.dumps(rec, indent=1), encoding='utf8')


def check_pictures(bo3, pkg, say, report=None):
    """(2026-12-10) the end of install.bat: every picture file each of our installed GDTs names (any field ending .tif .tga .png .dds .jpg .exr
    .psd) must be in Black Ops III - copied from the package when it is not, listed (material / picture + field + file) when the package does
    not have it either. And the definitions our models USE where another GDT won a name (already_defined.txt): one whose picture file is not on
    this PC is replaced by this map's own copy (<name>_<map>, as package_wins). -> report dict (installer\\picture_check.json)"""
    kit = _kit(pkg)
    mapn = map_name(pkg)
    rep = dict(checked=0, copied=[], missing=[], gdts_missing=[], winner_broken_fixed=[], winner_broken_left=[], changed=False)
    mine = {}
    for g in sorted((pkg / 'bo3').rglob('*.gdt')):
        inst = bo3 / g.relative_to(pkg / 'bo3')
        if not _isfile(inst):
            rep['gdts_missing'].append(str(g.relative_to(pkg / 'bo3')))
            continue
        mine[os.path.normcase(str(inst))] = inst
        for (_kind, _name), (real, body, _) in entries(inst).items():
            for k, v in FIELD.findall(body):
                if not v.lower().endswith(PICTURE_EXT):
                    continue
                rep['checked'] += 1
                vv = v.replace('/', '\\')
                if re.match(r'^[A-Za-z]:\\', vv):
                    if not _isfile(Path(vv)):
                        rep['missing'].append(dict(asset=real, field=k, picture=v, why='an absolute path of another PC'))
                    continue
                if _isfile(bo3 / vv):
                    continue
                s = pkg / 'bo3' / vv
                if _isfile(s):
                    (bo3 / vv).parent.mkdir(parents=True, exist_ok=True)
                    os.makedirs(os.path.dirname(_lp(bo3 / vv)), exist_ok=True)
                    shutil.copy2(_lp(s), _lp(bo3 / vv))
                    rep['copied'].append(vv)
                else:
                    rep['missing'].append(dict(asset=real, field=k, picture=v, why='not in Black Ops III and not in the package'))
    # the definitions another GDT won (already_defined.txt): their pictures must be on this PC
    lo = left_out(pkg)
    if lo:
        order, files = gdt_index(bo3)
        served = Served(order, files, set(mine))
        ours_pkg = {}
        for g in sorted((pkg / 'bo3').rglob('*.gdt')):
            for k, v in entries(g).items():
                ours_pkg.setdefault(k, (v, bo3 / g.relative_to(pkg / 'bo3')))
        broken_imgs, broken_mats = {}, []
        for kind, name in sorted(lo):
            if (kind, name) not in served or (kind, name) not in ours_pkg:
                continue
            (_, tbody, _), tfile = served[(kind, name)]
            gone = []
            for k, v in FIELD.findall(tbody):
                if v.lower().endswith(PICTURE_EXT) and not _isfile(_file_of(bo3, pkg, v, False)):
                    gone.append('%s %s' % (k, v))
                elif kind == 'material' and re.match(r'\w*[Mm]ap\w*$', k) and v and not v.startswith('$'):
                    w = served.get(('image', v.lower()))
                    if w is None and ('image', v.lower()) not in ours_pkg:
                        gone.append('%s %s (no definition)' % (k, v))
                    elif w is not None:
                        bi = field(w[0][1], 'baseImage')
                        if bi and not _isfile(_file_of(bo3, pkg, bi, False)):
                            gone.append('%s %s (%s)' % (k, v, bi))
            if not gone:
                continue
            if kind == 'image':
                broken_imgs[ours_pkg[(kind, name)][0][0]] = (ours_pkg[(kind, name)], gone, str(tfile))
            elif kind == 'material':
                broken_mats.append((name, gone, str(tfile)))
            else:
                rep['winner_broken_left'].append(dict(kind=kind, name=name, other=str(tfile), missing=gone[:3], why='only pictures and materials can be given a map-own copy'))
        suffix = '_' + mapn
        if broken_imgs:          # our own picture definition back, under the map-own name; our materials point at it
            add, ren = {}, {}
            for real, ((v, inst), gone, other) in broken_imgs.items():
                new = swap_name(real, suffix)
                if ('image', new.lower()) in served:
                    rep['winner_broken_left'].append(dict(kind='image', name=real, other=other, missing=gone[:3], why='%s is defined elsewhere' % new))
                    continue
                ren[real] = new
                add.setdefault(inst, []).append(v[2].replace('\t"%s" (' % real, '\t"%s" (' % new, 1))
                rep['winner_broken_fixed'].append(dict(kind='image', name=real, as_=new, other=other, missing=gone[:3]))
            for inst in mine.values():
                t0 = _read_keep(inst)
                t = t0
                for old_, new_ in ren.items():
                    t = t.replace('" "%s"' % old_, '" "%s"' % new_)
                if inst in add:
                    nl = '\r\n' if '\r\n' in t else '\n'
                    i = t.rstrip().rfind('}')
                    t = t[:i] + ''.join((x if x.endswith('\n') else x + '\n').replace('\r\n', '\n').replace('\n', nl) for x in add[inst]) + t[i:]
                if t != t0:
                    _write_keep(inst, t)
                    rep['changed'] = True
        if broken_mats:          # fix_materials' own swap (apply): a map-own copy, the model files pointed at it
            rows, ours, served2, picture_file = plan(bo3, pkg)
            chosen = {n for n, _g, _o in broken_mats}
            code = apply(bo3, pkg, rows, ours, served2, picture_file, chosen, say)
            got = {r['material'].lower() for r in rows if r['material'].lower() in chosen}
            for n, gone, other in broken_mats:
                (rep['winner_broken_fixed'] if n in got and code == 0 else rep['winner_broken_left']).append(
                    dict(kind='material', name=n, as_=swap_name(n, suffix), other=other, missing=gone[:3]))
            rep['changed'] = rep['changed'] or bool(got)
    rep['changed'] = rep['changed'] or bool(rep['copied'])
    (Path(report) if report else kit / 'picture_check.json').write_text(json.dumps(rep, indent=1), encoding='utf8')
    return rep


def update_db(bo3, say):
    exe = bo3 / 'gdtdb' / 'gdtdb.exe'
    if not exe.is_file():
        say('gdtdb.exe not found: update the asset database yourself (Launcher, or gdtdb /update).')
        return
    env = dict(os.environ, TA_GAME_PATH=str(bo3) + '\\', TA_TOOLS_PATH=str(bo3) + '\\', TA_LOCAL_ASSET_CACHE=str(bo3) + '\\share\\assetconvert\\')
    r = subprocess.run([str(exe), '/update'], cwd=str(bo3), env=env, capture_output=True, text=True, errors='replace')
    lines = [x for x in (r.stdout or '').splitlines() if x.strip()]
    say('Asset database: ' + (lines[-1].strip() if lines else 'exit %d' % r.returncode))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--bo3', help='the Black Ops III folder (default: the one this package was installed into)')
    ap.add_argument('--package', required=True)
    ap.add_argument('--apply', help='serious | all | material names separated by commas')
    ap.add_argument('--ask', action='store_true', help='list, then ask which to swap')
    ap.add_argument('--undo', action='store_true')
    ap.add_argument('--resync', action='store_true', help='point the model files of the recorded swaps at the map-only names again')
    ap.add_argument('--fix-slots', action='store_true', help='replace built-in pictures of the wrong kind (see slot_check) without asking')
    ap.add_argument('--update-db', action='store_true')
    ap.add_argument('--package-wins', action='store_true', help='(install.bat) every name another GDT defines differently: this map\'s own copy, leftovers of this map out')
    ap.add_argument('--check-pictures', action='store_true', help='(install.bat) every picture our GDTs name is in Black Ops III: copied from the package or listed')
    ap.add_argument('--report', help='write the comparison as JSON here (default: installer\\material_conflicts.json)')
    o = ap.parse_args(argv)
    pkg = Path(o.package).resolve()
    if not o.bo3:
        for f in (pkg / 'installer' / 'installed_into.txt', pkg / 'installed_into.txt'):
            if f.is_file():
                o.bo3 = f.read_text(encoding='utf-8-sig', errors='replace').strip()
                break
    if not o.bo3 or not (Path(o.bo3) / 'BlackOps3.exe').is_file():
        print('This package is not installed into a Black Ops III folder yet (no installer/installed_into.txt): run install.bat first, or give --bo3.')
        return 2
    bo3 = Path(o.bo3)
    say = lambda s: print(s, flush=True)
    if o.undo or o.resync:
        code = undo(bo3, pkg, say) if o.undo else resync(bo3, pkg, say)
        if o.update_db:
            update_db(bo3, say)
        return code
    if o.package_wins or o.check_pictures:          # (2026-12-10) install.bat: before the database update / at its end
        rep = package_wins(bo3, pkg, say, o.report) if o.package_wins else check_pictures(bo3, pkg, say, o.report)
        if o.package_wins:
            say('   names this map now keeps as its own copies (<name>_%s): %d; leftovers of this map moved out: %d; the same as elsewhere: %d; '
                'BO3\'s own definitions kept: %d' % (map_name(pkg), len(rep['renamed']), len(rep['leftovers_removed']), rep['same'], len(rep['kept_bo3_own'])))
            for r in rep['renamed'][:12]:
                say('      %-8s %s -> %s  (%s: %s)' % (r['kind'], r['name'], r['as_'], r['other'], '; '.join(r['why'][:2])))
            if len(rep['renamed']) > 12:
                say('      ... and %d more (installer\\package_wins.json)' % (len(rep['renamed']) - 12))
            for r in rep['not_renamable'][:8]:
                say('   !! %s %s is defined differently by %s and cannot be given a map-own copy (only pictures, materials and models can): that one is used' % (r['kind'], r['name'], r['other']))
        else:
            say('   pictures named by this map\'s GDTs: %d checked, %d copied from the package, %d MISSING' % (rep['checked'], len(rep['copied']), len(rep['missing'])))
            for x in rep['missing'][:25]:
                say('   !! MISSING PICTURE: %s  %s  %s  (%s)' % (x['asset'], x['field'], x['picture'], x['why']))
            for x in rep['winner_broken_fixed']:
                say('   the definition in use of %s %s names a picture not on this PC (%s): this map now uses its own copy %s' % (x['kind'], x['name'], ', '.join(x['missing']), x['as_']))
            for x in rep['winner_broken_left']:
                say('   !! %s %s: the definition in use (%s) names a picture not on this PC (%s) and was NOT replaced: %s' % (x['kind'], x['name'], x['other'], ', '.join(x['missing']), x.get('why', '')))
        for p in rep.get('problems') or []:
            say('   !! ' + p)
        if o.update_db and rep.get('changed'):
            update_db(bo3, say)
        return 4 if rep.get('problems') else 0
    rows, ours, served, picture_file = plan(bo3, pkg)
    kit = pkg / 'installer' if (pkg / 'installer').is_dir() else pkg
    Path(o.report or kit / 'material_conflicts.json').write_text(json.dumps(rows, indent=1), encoding='utf8')
    ser = [r for r in rows if r['severity'] == 'SERIOUS']
    dif = [r for r in rows if r['severity'] == 'DIFFERS']
    say('')
    say('Materials of this map that another GDT already defined: %d. The definition in use compared with this export:' % len(rows))
    say('   SERIOUS (another kind of surface, e.g. see-through instead of solid, or another port\'s different version): %d' % len(ser))
    say('   DIFFERS (same kind, other type variant or other pictures): %d' % len(dif))
    own = [r for r in rows if r['severity'] == 'BO3_OWN']
    say("   BO3's own (Treyarch's GDTs - kept as BO3 has them, never swapped): %d" % len(own))
    say('   SAME: %d' % (len(rows) - len(ser) - len(dif) - len(own)))
    for r in ser[:40]:
        say('   ! %-52s this export %-30s in use %-30s (%s)' % (r['material'], r['this_export'], r['in_use'], r['in_use_from']))
    if len(ser) > 40:
        say('   ... and %d more (full list: %s)' % (len(ser) - 40, o.report or kit / 'material_conflicts.json'))
    fix_slots = o.fix_slots
    if o.ask and not fix_slots:
        probe = slot_check(bo3, pkg, False, say)
        if probe['builtins']:
            try:
                fix_slots = input('   Replace the %d built-in pictures of the wrong kind with the ones Treyarch uses there? [Y/N] then Enter: ' % len(probe['builtins'])).strip().lower().startswith('y')
            except EOFError:
                fix_slots = False
    if fix_slots:
        slot_check(bo3, pkg, True, say)
    elif not o.ask:
        slot_check(bo3, pkg, False, say)
    choice = o.apply
    if o.ask and (ser or dif):
        say('')
        say('Use THIS map\'s own versions? Other maps keep theirs (this map gets copies under its own names; its model files are pointed at them).')
        try:
            kit_ = pkg / 'installer' if (pkg / 'installer').is_dir() else pkg
            prev = json.loads((kit_ / 'material_swaps.json').read_text(encoding='utf8')).get('swaps') if (kit_ / 'material_swaps.json').is_file() else []
            if prev:
                say('   Already swapped for this map: %d materials (material_swaps.json lists them). [U] undoes them; S or A adds to them.' % len(prev))
            undo_opt = '[U] undo the earlier changes (%d)   ' % len(prev) if prev else ''
            if dif:
                a = input('   [S] change the SERIOUS ones (%d)   [A] change all that differ (%d)   %s[N] change none - then Enter: ' % (
                    len(ser), len(ser) + len(dif), undo_opt)).strip().lower()
            else:
                # (2026-12-07, the user on mp_diesel: "all that differ and serious is the same number, that's sus") since the 12-07 rules a
                # difference is either SERIOUS (another port's version) or BO3_OWN (Treyarch's, never swapped), so DIFFERS is usually empty
                # and [A] was the same list as [S]: only S is offered then, and said why
                say('   (every difference here is SERIOUS: another port\'s version, which this map should not use. Treyarch\'s own are kept and not counted.)')
                a = input('   [S] change the SERIOUS ones (%d)   %s[N] change none - then Enter: ' % (len(ser), undo_opt)).strip().lower()
            if a[:1] == 'u' and prev:
                code = undo(bo3, pkg, say)
                if o.update_db:
                    update_db(bo3, say)
                return code
        except EOFError:
            a = 'n'
        choice = {'s': 'serious', 'a': 'all'}.get(a[:1])
    if not choice:
        if ser or dif:
            say('Nothing swapped. Any time later: run fix_materials.bat in the package (S, A, or U to undo; each try can be undone).')
        return 0
    if choice == 'serious':
        chosen = {r['material'].lower() for r in ser}
    elif choice == 'all':
        chosen = {r['material'].lower() for r in ser + dif}
    else:
        chosen = {x.strip().lower() for x in choice.split(',') if x.strip()}
        unknown = chosen - {r['material'].lower() for r in rows if r['severity'] != 'BO3_OWN'}
        if unknown:
            say('Not borrowed by this map (nothing to swap): ' + ', '.join(sorted(unknown)))
            chosen -= unknown
    code = apply(bo3, pkg, rows, ours, served, picture_file, chosen, say)
    if o.update_db:
        update_db(bo3, say)
    return code


if __name__ == '__main__':
    sys.exit(main())
