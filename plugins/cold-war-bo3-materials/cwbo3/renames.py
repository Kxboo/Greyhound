"""cw_bo3.py patch --steps names: hashed asset names of a finished package (xmaterial_<hash>, ximage_<hash>, xmodel_<hash>) -> their real names.

Why (2026-12-05, Express offline vs live): the live route lists world and decal materials with Greyhound's bundled name table, which names fewer
Cold War assets than the echo000 table the models part uses (fixed in world.py / voldecals.py for new exports), and Greyhound has no name at all
for some models and pictures the offline reader names. Express: 358 world materials, their pictures and 17 models came out hashed live.

The rule: a name is only replaced by a real name whose OWN hash, computed here (FNV-1a 64 of the lower-case name, 60 bits), equals the hash in the
hashed name. Candidates come from Greyhound's name tables (package_index/echo000_bo4 and the bundled package_index/fnv1a_*.wni) and the offline
toolkit's name list (cw_offline_probe/names_all.json) when this PC has it. What has no candidate with the right hash STAYS HASHED and is listed.

How the Black Ops 3 name is made from the real name: the plugin's own rules (convert.bo3_material_name, convert.short for pictures,
'i_cwrv_' + material[:60] for reveal bakes, '<model>_siege' for siege copies). A new name that is already an asset of another kind or of the same
kind with other values inside the package, or that any GDT of the Black Ops 3 install defines outside this map's own folders, gets the map's
suffix (<name>_<map>), as the installer does for a clash. A new name the package already defines with the SAME values (the same Cold War material
reached twice, once hashed) is merged: the hashed copy goes, every reference points at the one that stays.

Everything that names an asset is changed together: the GDTs (asset names, references, picture and model paths), the prefabs (.map: "model",
"modeloverridematerial" ...), the model files (XMODEL_BIN material blocks, XMODEL_EXPORT text), the picture and model folder names on disk.
The same mapping is applied to the INSTALLED copy when asked (its files from installer/installed_files.txt under installer/installed_into.txt;
the installer's records are updated so uninstall still takes every file). Every file changed is copied to the backup first; renamed files are
recorded in the ledger (names_patch.json) so the patch can be undone.
"""
import json
import os
import re
import shutil
import struct
from pathlib import Path

M60 = (1 << 60) - 1


def lz4block():
    """python-lz4's block module: installed, or the copy that ships in the plugin's vendor folder (Greyhound's bundled Python has none)"""
    try:
        import lz4.block
    except ImportError:
        import sys
        v = str(Path(__file__).resolve().parents[1] / 'vendor')
        if v not in sys.path:
            sys.path.insert(0, v)
        import lz4.block
    return lz4.block
TOKEN = re.compile(r'x(material|image|model)_([0-9a-fA-F]{6,16})(?![0-9a-fA-F])')
KINDS = {'material': 'material.gdf', 'image': 'image.gdf', 'model': 'xmodel.gdf'}
ASSET = re.compile(r'^(\t")([^"\n]+)(" \( ")(\w+)(\.gdf" \))', re.M)
ENTRY = re.compile(r'^\t"([^"\n]+)" \( "(\w+)\.gdf" \)\r?\n\t\{\r?\n(.*?)^\t\}[ \t]*\r?$', re.S | re.M)
KV = re.compile(r'^\t\t"([^"\n]+)" "([^"\n]*)"', re.M)


def fnv60(text):
    h = 0xcbf29ce484222325
    for c in text.lower().encode('utf8'):
        h = ((h ^ c) * 0x100000001b3) & 0xFFFFFFFFFFFFFFFF
    return h & M60


# ------------------------------------------------------------------ name tables
def _wni(path):
    """a Greyhound / Wraith name index: 'WNI ' u16, u32 entries, u32 packed, u32 unpacked, LZ4 block of (u64 hash, C string)"""
    b = Path(path).read_bytes()
    if len(b) < 18 or struct.unpack_from('<I', b, 0)[0] != 0x20494E57:
        return {}
    n, packed, unpacked = struct.unpack_from('<III', b, 6)
    d = lz4block().decompress(b[18:18 + packed], uncompressed_size=unpacked)
    out, o = {}, 0
    for _ in range(n):
        k = struct.unpack_from('<Q', d, o)[0] & M60
        e = d.index(b'\0', o + 8)
        out[k] = d[o + 8:e].decode('utf8', 'replace')
        o = e + 1
    return out


def tables(greyhound=None, probe=None, say=print):
    """{kind: [(source, {hash: name})]} from the name tables this PC has, and the list of what was not found"""
    from . import live
    from .gamepictures import probe_folder
    exe = live.find_greyhound(greyhound)
    if exe is None:
        try:
            from . import world
            common, _gh = world._mapkit()
            exe = common.GREYHOUND if common.GREYHOUND.exists() else None
        except Exception:          # noqa: BLE001
            exe = None
    out, missing = {k: [] for k in KINDS}, []
    pi = Path(exe).parent / 'package_index' if exe else None
    for k in KINDS:
        for src, rel in (('Greyhound echo000', 'echo000_bo4/fnv1a_x%ss.wni' % k), ('Greyhound bundled', 'fnv1a_x%ss.wni' % k)):
            f = pi / rel if pi else None
            if f is not None and f.is_file():
                out[k].append((src, _wni(f)))
            else:
                missing.append('%s %s' % (src, rel))
    probe = Path(probe) if probe else probe_folder()
    f = probe / 'names_all.json' if probe else None
    if f is not None and f.is_file():
        d = json.loads(f.read_text(encoding='utf8'))
        for k in KINDS:
            out[k].append(('offline toolkit names_all.json', {int(h, 16) & M60: n for h, n in (d.get('x%ss' % k) or {}).items()}))
    else:
        missing.append('the offline toolkit\'s names_all.json (cw_probe)')
    return out, missing


def resolve(kind, h, tabs):
    """(real name, source) whose computed hash is h, or (None, why)"""
    seen = []
    for src, tab in tabs.get(kind) or []:
        n = tab.get(h)
        if not n:
            continue
        if fnv60(n) == h:
            return n, src
        seen.append('%s names it %s but that name hashes to %x' % (src, n, fnv60(n)))
    return None, '; '.join(seen) or 'no name table on this PC has a name with this hash'


# ------------------------------------------------------------------ the package
def gdt_assets(root):
    """{lower name: [(gdf, gdt path, {key: value}, the name as written)]} of every GDT under root/source_data"""
    out = {}
    sd = Path(root) / 'source_data'
    for g in sorted(sd.rglob('*.gdt')) if sd.is_dir() else []:
        t = g.read_text(encoding='utf8', errors='replace')
        for m in ENTRY.finditer(t):
            out.setdefault(m.group(1).lower(), []).append((m.group(2), g, dict(KV.findall(m.group(3))), m.group(1)))
    return out


def install_names(bo3, own, say=print):
    """{lower name: set of gdf} defined by any GDT of the Black Ops 3 folder outside this map's own cold_war\\<map> folders"""
    out, n = {}, 0
    # an asset is either defined from a .gdf ("name" ( "material.gdf" )) or DERIVED from another asset ("name" [ "parent" ]): Treyarch's own
    # texture_assets\t7_*.gdt are full of derived materials (2026-12-05: 4 Express names clashed with them because only the first form was read)
    head = re.compile(r'^[ \t]*"([^"\n]+)" (?:\( "(\w+)\.gdf" \)|\[ "[^"\n]*" \])', re.M)
    for dp, dns, fns in os.walk(bo3):
        low = dp.replace('/', '\\').lower()
        if '\\cold_war\\%s' % own.lower() in low + '\\':
            continue
        dns[:] = [d for d in dns if d.lower() not in ('.git', 'zone', 'zone_source', 'usermaps', 'mods', 'sound_assets', 'xanim_export')]
        for f in fns:
            if f.lower().endswith('.gdt'):
                n += 1
                try:
                    t = open(os.path.join(dp, f), encoding='utf8', errors='replace').read()
                except OSError:
                    continue
                for m in head.finditer(t):
                    out.setdefault(m.group(1).lower(), set()).add(m.group(2) or 'derived')
    say('names: %d GDT files of the Black Ops 3 folder read for name clashes (%d asset names)' % (n, len(out)))
    return out


def plan(bo3_pkg, name, tabs, taken=None, say=print):
    """-> (mapping {old asset name: new asset name}, ledger rows). bo3_pkg = the package's bo3 folder; taken = names the install defines elsewhere"""
    from .convert import bo3_material_name, short
    assets = gdt_assets(bo3_pkg)
    taken = taken or {}
    rows, mapping = [], {}
    hashed = sorted({a for a in assets if TOKEN.search(a)})
    # pictures first (a material is compared with its namesake once its pictures are mapped), then models, then materials, then the reveal
    # bakes (named after their material)
    order = sorted(hashed, key=lambda a: (3 if a.startswith('i_cwrv_') else {'image': 0, 'xmodel': 1, 'material': 2}.get(assets[a][0][0], 4), a))
    real_of = {}

    def real(kind, hx):
        key = (kind, hx.lower())
        if key not in real_of:
            real_of[key] = resolve(kind, int(hx, 16) & M60, tabs)
        return real_of[key]
    for a in order:
        gdf = assets[a][0][0]
        old = assets[a][0][3]
        new, why, src = None, None, None
        m = TOKEN.search(old)
        kind = m.group(1)
        if gdf == 'material' and kind == 'material' and m.group(0) == old.lower():
            r, src = real('material', m.group(2))
            new = bo3_material_name(r) if r else None
        elif gdf == 'image' and old.lower().startswith('i_cwrv_xmaterial_'):
            mat = mapping.get('xmaterial_' + m.group(2).lower())
            r, src = (mat, 'the material it is baked for') if mat else (None, 'its material keeps its hashed name')
            new = 'i_cwrv_' + mat[:60] if mat else None
        elif gdf == 'image' and kind == 'image':
            r, src = real('image', m.group(2))
            new = short(old[:m.start()] + _safe(r) + old[m.end():]) if r else None
        elif gdf == 'xmodel' and kind == 'model':
            r, src = real('model', m.group(2))
            new = (old[:m.start()] + r + old[m.end():]) if r and not r.startswith('*') else None
            if r and r.startswith('*'):
                src = 'a baked prefab name (%s): kept hashed' % r
        else:
            r, src = None, 'a %s name with a %s hash in it: not a form this patch renames' % (gdf, kind)
        if not new:
            rows.append(dict(kind=gdf, old=old, new=None, why='STAYS HASHED: %s' % src))
            continue
        why = 'hash %s = fnv1a(%s) (%s)' % (m.group(2).lower(), r, src)
        # clashes: inside the package, then the Black Ops 3 install
        here = assets.get(new.lower())
        if here:
            same_kind = [x for x in here if x[0] == gdf]
            if same_kind and _same(assets[a], same_kind, mapping, bo3_pkg):
                mapping[old] = new
                rows.append(dict(kind=gdf, old=old, new=new, why=why + '; MERGED: the package already defines %s with the same values (%s): the hashed copy goes'
                                 % (new, same_kind[0][1].name), merged=True))
                continue
            new2 = short('%s_%s' % (new, name))
            rows.append(dict(kind=gdf, old=old, new=new2, why=why + '; %s is already defined in the package with other values (%s): kept as %s'
                             % (new, here[0][1].name, new2)))
            mapping[old] = new2
            continue
        if new.lower() in taken:
            new2 = short('%s_%s' % (new, name))
            rows.append(dict(kind=gdf, old=old, new=new2, why=why + '; %s is defined elsewhere in Black Ops 3 (%s): kept as %s, as the installer does'
                             % (new, ', '.join(sorted(taken[new.lower()])), new2)))
            mapping[old] = new2
            continue
        if any(new.lower() == v.lower() for v in mapping.values()):
            rows.append(dict(kind=gdf, old=old, new=None, why='STAYS HASHED: %s; another hashed name of this package already becomes %s' % (why, new)))
            continue
        mapping[old] = new
        rows.append(dict(kind=gdf, old=old, new=new, why=why))
    return mapping, rows


def _safe(n):
    return ''.join(c if c.isalnum() or c in '_-' else '_' for c in n.replace('/', '_'))


def _same(a_rows, b_rows, mapping, root=None):
    """two definitions of one asset are the same once the hashed names in them are mapped; two pictures are the same when their other keys are
    and their files hold the same pixels (the same picture written by two parts of the map, in two folders)"""
    def norm(kv, path=True):
        return {k: _map_value(v, mapping) for k, v in kv.items() if path or k != 'baseImage'}
    for a in a_rows:
        for b in b_rows:
            if norm(a[2]) == norm(b[2]):
                return True
            if a[0] == 'image' and root is not None and norm(a[2], False) == norm(b[2], False) and _same_pixels(Path(root) / a[2].get('baseImage', ''),
                                                                                                                   Path(root) / b[2].get('baseImage', '')):
                return True
    return False


def _same_pixels(f, g):
    try:
        if not (f.is_file() and g.is_file()):
            return False
        if f.read_bytes() == g.read_bytes():
            return True
        from PIL import Image
        import numpy as np
        with Image.open(f) as x, Image.open(g) as y:
            return x.size == y.size and x.mode == y.mode and np.array_equal(np.asarray(x), np.asarray(y))
    except Exception:          # noqa: BLE001 - not readable: not the same
        return False


# ------------------------------------------------------------------ applying a mapping
def _map_value(v, mapping, low=None):
    """a GDT / prefab value: a whole name, or a path whose file or folder parts are names (with or without an extension)"""
    low = low or {k.lower(): n for k, n in mapping.items()}
    if v.lower() in low:
        return low[v.lower()]
    if '\\' in v or '/' in v:
        parts = re.split(r'([\\/]+)', v)
        changed = False
        for i, p in enumerate(parts):
            stem, dot, ext = p.partition('.') if not p.lower().startswith('lod') else (p, '', '')
            if stem.lower() in low:
                parts[i] = low[stem.lower()] + dot + ext
                changed = True
        if changed:
            return ''.join(parts)
    return v


def map_text(text, mapping, merged=()):
    """GDT / prefab text with every name and path changed; the definitions of merged names are taken out. -> (text, changes)"""
    low = {k.lower(): n for k, n in mapping.items()}
    drop = {k.lower() for k in merged}
    n = [0]
    if drop:
        def cut(m):
            if m.group(1).lower() in drop:
                n[0] += 1
                return ''
            return m.group(0)
        text = re.sub(r'^\t"([^"\n]+)" \( "\w+\.gdf" \)\r?\n\t\{\r?\n.*?^\t\}[ \t]*\r?\n', cut, text, flags=re.S | re.M)

    def quoted(m):
        v = m.group(2)
        w = _map_value(v, mapping, low)
        if w != v:
            n[0] += 1
        return m.group(1) + w + m.group(3)
    text = re.sub(r'(")([^"\r\n]+)(")', quoted, text)
    return text, n[0]


# XMODEL_BIN blocks (Greyhound's XMBExport.cpp, the same ids export2bin writes): id -> (header bytes, payload: s = 4-aligned C string)
XMB = {0xC355: (4, 's'), 0x46C8: (4, ''), 0x24D1: (2, 'h'), 0x76BA: (2, 'h'), 0xF099: (4, 'ii s'), 0xDD9A: (2, 'h'), 0x9383: (4, 'fff'),
       0x1C56: (4, 'fff'), 0xDCFD: (2, 'hhh'), 0xCCDC: (2, 'hhh'), 0xFCBF: (2, 'hhh'), 0x950D: (2, 'H'), 0x2AEC: (4, 'I'), 0x8F03: (2, 'H'),
       0xB097: (4, 'I'), 0xEA46: (2, 'h'), 0xF1AB: (2, 'hf'), 0x562F: (2, 'BB'), 0x89EC: (2, 'hhh'), 0x6DD8: (4, 'BBBB'), 0x1AD4: (2, 'Hff'),
       0xBE92: (4, 'I'), 0x87D4: (2, 'h s'), 0x62AF: (2, 'h'), 0xA700: (2, 'h s s s'), 0xA1B2: (2, 'h'), 0x6DAB: (4, 'ffff'), 0x37FF: (4, 'ffff'),
       0x4265: (4, 'ffff'), 0xC835: (4, 'ff'), 0xFE0C: (4, 'ff'), 0x7E24: (4, 'ff'), 0x317C: (4, 'ffff'), 0xE593: (4, 'ffff'), 0x7D76: (4, 'ff'),
       0x83C7: (4, 'ff'), 0x5CD2: (4, 'f'), 0x1FC2: (4, 'I')}          # 0x1FC2: the count of the cosmetic bones that follow (siege models)


def _xmb_walk(d, stop=()):
    """[(block id, start, end, [strings])] of a decompressed XMODEL_BIN (up to the first block whose id is in stop), or None at a block this
    table does not know"""
    o, out = 0, []
    while o < len(d):
        h = struct.unpack_from('<H', d, o)[0]
        spec = XMB.get(h)
        if spec is None:
            return None
        start, (hb, fmt) = o, spec
        o += hb
        strs = []
        for t in fmt.split():
            if t == 's':
                e = d.index(b'\0', o)
                strs.append(d[o:e].decode('latin-1'))
                o += (e + 1 - o + 3) & ~3
            else:
                o += struct.calcsize('<' + t)
        out.append((h, start, o, strs))
        if h in stop:
            break
    return out


MAT_TAIL = 8 + 3 * 20 + 3 * 12 + 2 * 20 + 2 * 12 + 8          # after each MATERIAL block: COLOR, 3 vec4, 3 vec2, 2 vec4, 2 vec2, 1 float


def _materials(d):
    """the MATERIAL blocks of a decompressed XMODEL_BIN without walking every vertex: NUMMATERIALS (0xA1B2, 4-aligned like every block)
    followed by MATERIAL 0, each MATERIAL followed by its fixed default blocks (COLOR 0x6DD8 first). -> [(start, end, [3 strings])] or None"""
    tag_num, tag_mat, tag_col = struct.pack('<H', 0xA1B2), struct.pack('<H', 0xA700), struct.pack('<I', 0x6DD8)
    first = tag_mat + struct.pack('<h', 0)
    k = d.find(tag_num)
    while k >= 0:
        if k % 4 == 0 and d[k + 4:k + 8] == first:
            count = struct.unpack_from('<h', d, k + 2)[0]
            o, out = k + 4, []
            for i in range(count):
                if d[o:o + 2] != tag_mat or struct.unpack_from('<h', d, o + 2)[0] != i:
                    out = None
                    break
                p, strs = o + 4, []
                for _ in range(3):
                    e = d.index(bytes(1), p)
                    strs.append(d[p:e].decode('latin-1'))
                    p += (e + 1 - p + 3) & ~3
                if d[p:p + 4] != tag_col:
                    out = None
                    break
                out.append((o, p, strs))
                o = p + MAT_TAIL
            if out is not None:
                return out
        k = d.find(tag_num, k + 1)
    return None


def map_xmodel_bin(data, mapping):
    """an XMODEL_BIN ('*LZ4*' + u32 size + LZ4 block): the material names of its MATERIAL blocks (0xA700: i16 index, three 4-aligned strings:
    name, type, 'color:<picture>') mapped. -> new bytes, or None when nothing changed. Raises ValueError for a file this cannot read."""
    if data[:5] != b'*LZ4*':
        return None
    lz = lz4block()
    size = struct.unpack_from('<I', data, 5)[0]
    d = lz.decompress(data[9:], uncompressed_size=size)
    low = {k.lower(): n for k, n in mapping.items()}
    dl = d.lower()
    if b'xmaterial_' not in dl and b'ximage_' not in dl and not any(k.encode('latin-1', 'replace') in dl for k in low if not k.startswith(('xmaterial_', 'ximage_'))):
        return None
    mats = _materials(d)
    if mats is None:
        raise ValueError('its material blocks were not found where they belong')

    def pack(s):
        b = s.encode('latin-1') + bytes(1)
        return b + bytes(((len(b) + 3) & ~3) - len(b))
    out, last, changed = [], 0, False
    for a, b, strs in mats:
        s1, s2, s3 = strs
        n1 = low.get(s1.lower(), s1)
        n3 = 'color:' + low[s3[6:].lower()] if s3.lower().startswith('color:') and s3[6:].lower() in low else s3
        if n1 != s1 or n3 != s3:
            out += [d[last:a], d[a:a + 4], pack(n1), pack(s2), pack(n3)]
            last = b
            changed = True
    if not changed:
        return None
    out.append(d[last:])
    nd = b''.join(out)
    return b'*LZ4*' + struct.pack('<I', len(nd)) + lz.compress(nd, mode='default', store_size=False)


def xmb_materials(data):
    """the material names of an XMODEL_BIN (for the ledger)"""
    d = lz4block().decompress(data[9:], uncompressed_size=struct.unpack_from('<I', data, 5)[0])
    return [strs[0] for a, b, strs in _materials(d) or []]


def map_xmodel_export(text, mapping):
    low = {k.lower(): n for k, n in mapping.items()}
    n = [0]

    def mat(m):
        w = low.get(m.group(2).lower())
        if w:
            n[0] += 1
            return m.group(1) + w + m.group(3)
        return m.group(0)
    return re.sub(r'^(MATERIAL \d+ ")([^"]+)(")', mat, text, flags=re.M), n[0]
