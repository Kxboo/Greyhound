r"""(2026-12-13) The model files of a package, read ONCE: which material records each XMODEL_BIN holds.

Why: the package steps (skirts.py, extras.py twice) each read EVERY model file of the package to find the few that use their materials
(mp_drive: 6,782 files; one pass on the USB disk 7 min 9 s = 75 s listing + 354 s reading; decoding is ~0 s). Now the package is read once
and a step opens only the files whose material records name what it looks for.

What is read: a model file of our converter is an uncompressed LZ4 block (material_conflicts.lz4_encode_literal) whose material block sits at
the end; for those only the end is read, and only when the whole block is in it (its header 0xA1B2 + count is found and the records 0 .. count-1
follow it). A compressed file (Greyhound's) is read whole and decoded (cheap). The names kept are every `00 A7 <u16> <printable>... 00` in the
data, aligned or not: MORE than the steps' own checks match (rename_material: aligned records; extras._MAT: + "Lambert"), never fewer, so a
step that re-checks the full file of each file this index names decides exactly as before (tests/check_pkgindex_20261213.py proves it on
real packages).

Never stale: every query lists the folder again (a directory walk, no file read) and re-reads only files that are new or whose size or
modification time changed; files that are gone are dropped. A step that writes a model file may also call note() to skip that re-read.
"""
import os
import re
import struct
import time
from pathlib import Path

from . import material_conflicts as MC

NAME = re.compile(rb'\x00\xa7..([\x20-\x7e]{1,255})\x00', re.S)
TAIL = 64 * 1024          # bytes read from the end of an uncompressed file first (a model's material block is a few KB)
_INDEX = {}               # {normcase(model_export folder): Index}


def names_in(raw):
    """every material record name in decoded XMODEL_BIN data (a superset of what the steps match, module text)"""
    return frozenset(m.group(1).decode('ascii') for m in NAME.finditer(raw))


def _literal_start(head, size_on_disk):
    """the offset of the data when the file is one uncompressed LZ4 literal run (our converter's files), else None"""
    if len(head) < 10 or head[:5] != b'*LZ4*':
        return None
    want = struct.unpack_from('<I', head, 5)[0]
    tok, i = head[9], 10
    lit = tok >> 4
    if tok & 15 or (lit == 15 and len(head) < 16):
        return None
    if lit == 15:
        while i < len(head):
            b = head[i]
            i += 1
            lit += b
            if b != 255:
                break
        else:
            return None
    return i if lit == want and i + lit == size_on_disk else None


def _block_complete(tail):
    """True when the tail holds a whole material block: the last header 0xA1B2 + count n (4-aligned in the tail's data) with records
    00 A7 <index> for every index 0 .. n-1 after it, the first one right behind the header"""
    h = len(tail)
    while True:
        h = tail.rfind(b'\xb2\xa1', 0, h)
        if h < 0 or h + 8 > len(tail):
            return False
        n = struct.unpack_from('<H', tail, h + 2)[0]
        if tail[h + 4:h + 8] == b'\x00\xa7\x00\x00' and n:          # record 0 right behind the header
            seen = set()
            j = h + 4
            while True:
                j = tail.find(b'\x00\xa7', j)
                if j < 0 or j + 4 > len(tail):
                    break
                k = struct.unpack_from('<H', tail, j + 2)[0]
                if k < n:
                    seen.add(k)
                j += 2
            if len(seen) == n:
                return True
        if h <= 0:
            return False


def read_names(path, size=None):
    """the material record names of one model file -> (names, how) how: 'tail' | 'whole'"""
    size = os.path.getsize(path) if size is None else size
    with open(path, 'rb') as f:
        head = f.read(32)
        start = _literal_start(head, size)
        if start is not None and size - start > TAIL:
            # the tail of the data, at the same 4-byte phase as the data itself (the block's alignment is relative to the data start)
            off = size - TAIL
            off -= (off - start) % 4
            f.seek(off)
            tail = f.read()
            if _block_complete(tail):
                return names_in(tail), 'tail'
        f.seek(0)
        d = f.read()
    if d[:5] != b'*LZ4*':
        raise ValueError('not an XMODEL_BIN: %s' % path)
    return names_in(MC.lz4_decode(d[9:], struct.unpack_from('<I', d, 5)[0])), 'whole'


def _walk(root):
    """every *.xmodel_bin under root (any case, like Path.rglob on Windows) -> {path str: (size, mtime_ns)}"""
    out = {}
    stack = [str(root)]
    while stack:
        d = stack.pop()
        try:
            it = os.scandir(d)
        except OSError:
            continue
        with it:
            for e in it:
                if e.is_dir(follow_symlinks=False):
                    stack.append(e.path)
                elif e.name.lower().endswith('.xmodel_bin'):
                    try:
                        st = e.stat()
                    except OSError:
                        continue
                    out[e.path] = (st.st_size, st.st_mtime_ns)
    return out


class Index:
    def __init__(self, root):
        self.root = Path(root)
        self.files = {}          # path str -> (size, mtime_ns, names)
        self.stats = dict(reads=0, tail=0, whole=0, walks=0, seconds=0.0)

    def refresh(self):
        """list the folder again; read only new or changed files; drop gone ones"""
        t = time.time()
        now = _walk(self.root)
        self.stats['walks'] += 1
        for p in [p for p in self.files if p not in now]:
            del self.files[p]
        for p, (size, mt) in now.items():
            old = self.files.get(p)
            if old and old[0] == size and old[1] == mt:
                continue
            try:
                names, how = read_names(p, size)
            except (OSError, ValueError):
                names, how = frozenset(), 'unreadable'
            self.files[p] = (size, mt, names)
            self.stats['reads'] += 1
            self.stats[how] = self.stats.get(how, 0) + 1
        self.stats['seconds'] += time.time() - t
        return self

    def note(self, path, raw):
        """a step wrote this model file (raw = its decoded data): its names now, without reading it back"""
        p = str(path)
        try:
            st = os.stat(p)
        except OSError:
            return
        self.files[p] = (st.st_size, st.st_mtime_ns, names_in(raw))

    def files_with(self, names, lower=False):
        """the model files (sorted like sorted(Path.rglob(...))) whose records name any of `names` (exact; lower=True: case-insensitive)"""
        self.refresh()
        want = {n.lower() for n in names} if lower else set(names)
        if lower:
            hit = [p for p, (_s, _m, ns) in self.files.items() if any(n.lower() in want for n in ns)]
        else:
            hit = [p for p, (_s, _m, ns) in self.files.items() if not want.isdisjoint(ns)]
        return sorted(Path(p) for p in hit)


def get(model_export):
    """the index of a package's model_export folder (one per folder in this process); every query refreshes it (module text)"""
    key = os.path.normcase(os.path.abspath(str(model_export)))
    idx = _INDEX.get(key)
    if idx is None:
        idx = _INDEX[key] = Index(model_export)
    return idx
