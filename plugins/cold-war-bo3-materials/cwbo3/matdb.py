"""The Cold War material database, packed small, and what a techset alone says about a material that is not in it.

    rules/cw_material_db.json.xz        schema cw-material-db-v2      (2.5 MB for 174,846 materials; v1 was 7.7 MB as .json.gz and is still read)

A row is  name -> [techset hash, surface class, {shader constant: [floats]}, material hash].  Packed, nothing is stored twice:
    names           every material name, sorted, one text
    t, c, s         per name: index of its techset, its class, its constant set
    techsets, classes, constant_names
    values          the distinct (constant name, value) pairs       63,591 for 1.1 million constants
    sets            the distinct constant sets, as lists of value indices      90,787 for 174,846 materials
    hashes          only the rows whose hash does not follow from the name (below); none in the shipped file
    surface         (2026-12-20) one character per name: chr(48 + Cold War's surface type 0..63), a space = not read. The numbering is SURFACE_TYPES (BO3's)
The material hash is not stored: it is FNV-1a 64 of the full name (with its mc/ prefix) and 0x0FFFFFFFFFFFFFFF (checked on every row when the
file is written), and for a material the game data has no name for, the name is xmaterial_<hash>.

Nothing in the file names a folder of the PC it was made on.
"""
import gzip
import json
import lzma
import re

SCHEMA = 'cw-material-db-v2'
MASK = 0x0FFFFFFFFFFFFFFF
XMAT = re.compile(r'(?:[a-z0-9]+/)?xmaterial_([0-9a-f]+)')
# surface type number -> Black Ops 3's word for it (deffiles\material.awi lists the same 40; 0 = none)
SURFACE_TYPES = ('<none> bark brick carpet cloth concrete dirt flesh foliage glass grass gravel ice metal mud paper plaster rock sand snow water wood asphalt ceramic '
                 'plastic rubber cushion fruit paintedmetal player tallgrass riotshield metalthin metalhollow metalcatwalk metalcar glasscar glassbulletproof '
                 'watershallow bodyarmor').split()
TINTS = ('colorTint', 'colorTintSoftLight', 'colorTintColorLight')


def fnv(name):
    h = 0xcbf29ce484222325
    for c in name.encode('utf8'):
        h = ((h ^ c) * 0x100000001b3) & 0xFFFFFFFFFFFFFFFF
    return h & MASK


def name_hash(name):
    """the material hash that goes with a name: the number in xmaterial_<hash>, else the name's FNV"""
    mo = XMAT.fullmatch(name.lower())
    return int(mo.group(1), 16) if mo else fnv(name)


def fnv_all(names):
    """name_hash of every name; numpy when it is there (0.1 s for 175,000 names), else plain Python (a few seconds)"""
    try:
        import numpy as np
    except ImportError:
        return [name_hash(n) for n in names]
    bs = [n.encode('utf8') for n in names]
    ln = np.fromiter((len(b) for b in bs), np.int64, len(bs))
    flat = np.frombuffer(b''.join(bs), np.uint8)
    start = np.concatenate([[0], np.cumsum(ln)[:-1]])
    buf = np.zeros((len(bs), int(ln.max()) if len(bs) else 0), np.uint8)
    buf[np.repeat(np.arange(len(bs)), ln), np.arange(len(flat)) - np.repeat(start, ln)] = flat
    h = np.full(len(bs), 0xcbf29ce484222325, np.uint64)
    prime = np.uint64(0x100000001b3)
    with np.errstate(over='ignore'):
        for j in range(buf.shape[1]):
            m = ln > j
            h[m] = (h[m] ^ buf[m, j].astype(np.uint64)) * prime
    out = (h & np.uint64(MASK)).tolist()
    for i, n in enumerate(names):
        if 'xmaterial_' in n:
            out[i] = name_hash(n)
    return out


def pack(materials, note='', surface=None):
    """{name: [techset, class, {constant: floats}, hash]} (and {name: surface type number}) -> the v2 structure"""
    names = sorted(materials)
    tab = dict(techsets={}, classes={}, constant_names={}, values={}, sets={})

    def ix(t, key):
        return tab[t].setdefault(key, len(tab[t]))
    t, c, s, odd = [], [], [], {}
    for i, n in enumerate(names):
        row = materials[n]
        consts = row[2] or {}
        vals = tuple(sorted(ix('values', (ix('constant_names', k), json.dumps([float(x) for x in consts[k]], separators=(',', ':')))) for k in consts))
        t.append(ix('techsets', row[0]))
        c.append(ix('classes', row[1]))
        s.append(ix('sets', vals))
        h = row[3] if len(row) > 3 else None
        if h and int(h, 16) != name_hash(n):
            odd[str(i)] = h
    return dict(schema=SCHEMA, note=note, count=len(names), names='\n'.join(names), t=t, c=c, s=s, techsets=list(tab['techsets']), classes=list(tab['classes']),
                constant_names=list(tab['constant_names']), values=[[k, json.loads(v)] for k, v in tab['values']], sets=[list(v) for v in tab['sets']], hashes=odd,
                surface=''.join(chr(48 + surface[n]) if n in surface else ' ' for n in names) if surface else '')


def dump(materials, path, note='', surface=None):
    blob = json.dumps(pack(materials, note, surface), separators=(',', ':')).encode('utf8')
    with open(path, 'wb') as f:
        f.write(lzma.compress(blob, preset=6))
    return len(blob)


class MaterialDB:
    """Read-only, like a dict of the rows. A row is built when it is asked for, so every call gets its own lists and dict."""

    def __init__(self, d=None):
        d = d or dict(names='', t=[], c=[], s=[], techsets=[], classes=[], constant_names=[], values=[], sets=[], hashes={})
        self.d = d
        self.names = d['names'].split('\n') if d['names'] else []
        self.index = {n: i for i, n in enumerate(self.names)}
        self._hash = self._by_techset = None
        self._profiles = {}

    def __len__(self):
        return len(self.names)

    def __contains__(self, name):
        return name in self.index

    def __iter__(self):
        return iter(self.names)

    def hash_of(self, i):
        return int(self.d['hashes'][str(i)], 16) if str(i) in self.d['hashes'] else name_hash(self.names[i])

    def surface_of(self, i):
        """Black Ops 3's word for the surface type of row i ('metal', '<none>' ...), or None when the database does not say"""
        s = self.d.get('surface') or ''
        k = ord(s[i]) - 48 if i < len(s) else -1          # a space is below 48: not read
        return SURFACE_TYPES[k] if 0 <= k < len(SURFACE_TYPES) else None

    def constants_of(self, i):
        d = self.d
        return {d['constant_names'][d['values'][v][0]]: list(d['values'][v][1]) for v in d['sets'][d['s'][i]]}

    def __getitem__(self, name):
        i, d = self.index[name], self.d
        return [d['techsets'][d['t'][i]], d['classes'][d['c'][i]], self.constants_of(i), '%x' % self.hash_of(i)]

    def get(self, name, default=None):
        return self[name] if name in self.index else default

    def hashes(self):
        """the material hash of every name, in the order of .names"""
        hs = fnv_all(self.names)
        for i, h in self.d['hashes'].items():
            hs[int(i)] = int(h, 16)
        return hs

    def by_hash(self, hexhash):
        """the name of the material with this hash (as in xmaterial_<hash>), or None"""
        if self._hash is None:
            hs = fnv_all(self.names)
            for i, h in self.d['hashes'].items():
                hs[int(i)] = int(h, 16)
            self._hash = {}
            for i, h in enumerate(hs):
                self._hash.setdefault(h, i)
        try:
            i = self._hash.get(int(hexhash, 16))
        except ValueError:
            return None
        return None if i is None else self.names[i]

    def techset_profile(self, techset):
        """What the materials of one techset have in common, for a material that is not in the database but whose techset is:
            {'materials': n, 'surface_class': the class of at least 9 in 10 of them or None, 'tint': the tint constants they carry (a tuple, when at
             least 9 in 10 carry the same ones) or None, 'constants': the constant names every one of them has}
        Across the database a material's class is its techset's majority class for 99.98 % of the materials and its tint constants for 100.00 %
        (each material left out in turn, 171,493 materials of the 4,166 techsets with two or more; 2026-11-25). None for an unknown techset."""
        if techset in self._profiles:
            return self._profiles[techset]
        d = self.d
        if self._by_techset is None:
            self._by_techset = {}
            for i, t in enumerate(d['t']):
                self._by_techset.setdefault(t, []).append(i)
            self._techset_ix = {t: k for k, t in enumerate(d['techsets'])}
        rows = self._by_techset.get(self._techset_ix.get(techset, -1))
        prof = None
        if rows:
            cls, tint, common, name_sets = {}, {}, None, {}
            for i in rows:
                cls[d['c'][i]] = cls.get(d['c'][i], 0) + 1
                si = d['s'][i]
                if si not in name_sets:
                    name_sets[si] = frozenset(d['constant_names'][d['values'][v][0]] for v in d['sets'][si])
                ns = name_sets[si]
                tk = tuple(n for n in TINTS if n in ns)
                tint[tk] = tint.get(tk, 0) + 1
                common = ns if common is None else common & ns
            top_c, top_t = max(cls.items(), key=lambda kv: kv[1]), max(tint.items(), key=lambda kv: kv[1])
            prof = dict(materials=len(rows), surface_class=d['classes'][top_c[0]] if top_c[1] * 10 >= len(rows) * 9 else None,
                        tint=top_t[0] if top_t[1] * 10 >= len(rows) * 9 else None, constants=sorted(common or ()))
        self._profiles[techset] = prof
        return prof


def load(path):
    """a v2 (.xz) or v1 (.gz) database file -> MaterialDB"""
    raw = open(path, 'rb').read()
    if raw[:6] == b'\xfd7zXZ\x00':
        d = json.loads(lzma.decompress(raw))
    elif raw[:2] == b'\x1f\x8b':
        d = json.loads(gzip.decompress(raw))
    else:
        d = json.loads(raw)
    if d.get('schema') != SCHEMA:          # v1: {'materials': {name: row}}
        d = pack(d['materials'], d.get('note', ''))
    return MaterialDB(d)
