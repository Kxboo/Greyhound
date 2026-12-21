r"""Cold War's own surface type on every material of a package: the GDT field "surfaceType" (bullet hits, impact sounds and effects).

(2026-12-20, mp_hijacked_rm) The link stopped at its first model:
    Material 'mc/mtl_veh_t9_mil_boat_tactical_raft_hull_blk' - doesn't have surfacetype set in Asset Manager
No writer of this plug-in had ever written the field. Black Ops 3's default for it is "<error>" (deffiles\material.awi, first entry of the list), and
the linker stops on a model with bullet collision that uses such a material: 1,872 of Hijacked's 2,132 materials.

The type is fixed game data: material record + 0x20, bits 20..25, the same numbering in both games. It is in the shipped material database
(rules\cw_material_db.json.xz, "surface": one character per material, matdb.py), so no game, no zone and no offline reader is needed.
One step for every writer: run on the finished package, before the limits check (bo3_limits.py G3 is the net behind it).
A material whose Cold War name cannot be found gets "<none>" (it links; hits use the default effect) and is said.
"""
import hashlib
import json
import re
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
HEAD = re.compile(rb'^\t"([^"]+)" ([\(\[]) "([^"]+)" [\)\]]\s*$')
PREFIXES = ('mc', 'wc', 'mcs', 'splm', 'clt', 'cltp', 'vd', 'vdd', 'cs', 'ei', 'el', 'ec')
OURS = (r'_x_[mz][pm]_\w+$', r'_cv[0-9a-f]{6}$', r'_sk$', r'_cw$')          # extras.py's, colour_sets.py's, skirts.py's copies; _cw: older ports' stock-name clash
MAP_COPY = re.compile(r'_(?:mp|zm|cp|wz)_')          # where material_conflicts.py's map-own copy <name>_<map> may start (installed GDTs; tried from the end)


def add_lines(data, type_of):
    """a GDT's bytes -> (bytes, {material: type given}): every material entry without a surface type gets one line; nothing else changes"""
    rows, out, i, given = data.splitlines(True), [], 0, {}
    while i < len(rows):
        m = HEAD.match(rows[i])
        out.append(rows[i])
        i += 1
        if not m or m.group(3) != b'material.gdf' or m.group(2) != b'(':          # a derived entry ([ "parent" ]) takes its parent's
            continue
        j = i
        while j < len(rows) and rows[j].strip() != b'}':
            j += 1
        body = rows[i:j]
        field = next((k for k, x in enumerate(body) if x.strip().startswith(b'"surfaceType"')), None)
        if field is None or b'"<error>"' in body[field]:
            name = m.group(1).decode('utf8', 'replace')
            given[name] = type_of(name)
            at = next((k for k, x in enumerate(body) if x.strip().startswith(b'"template"')), 0) if field is None else field
            eol = b'\r\n' if rows[i - 1].endswith(b'\r\n') else b'\n'
            line = b'\t\t"surfaceType" "' + given[name].encode('utf8') + b'"' + eol
            body = body[:at + 1] + [line] + body[at + 1:] if field is None else body[:at] + [line] + body[at + 1:]
        out += body
        i = j
    return b''.join(out), given


class Types:
    """BO3 material name -> Cold War's surface type, or None"""

    def __init__(self, package=None):
        from . import matdb
        self.db = matdb.load(PLUGIN / 'rules' / 'cw_material_db.json.xz')
        self.short = {}
        for i, n in enumerate(self.db.names):
            p, _, s = n.lower().rpartition('/')
            self.short.setdefault(s, {}).setdefault(p, i)
        self._md5 = self._sorted = None
        self.cw = {}          # BO3 name -> Cold War name, from the package's own reports
        for f in sorted(Path(package).rglob('material_report.json')) if package else []:
            try:
                rows = json.loads(f.read_text(encoding='utf8')).get('report') or []
            except (OSError, ValueError, AttributeError):
                continue
            for r in rows:
                if isinstance(r, dict) and r.get('bo3') and r.get('name'):
                    self.cw.setdefault(r['bo3'].lower(), r['name'].lower())

    def _look(self, name):
        full = self.cw.get(name, name)
        x = re.fullmatch(r'xmaterial_([0-9a-f]+)', full.rpartition('/')[2])          # Greyhound's name for a material it has no name for: its hash
        full = x and self.db.by_hash(x.group(1)) or full
        if full in self.db:
            return self.db.surface_of(self.db.index[full])
        rows = self.short.get(full.rpartition('/')[2])
        if not rows:
            return None
        return self.db.surface_of(next((rows[p] for p in PREFIXES if p in rows), next(iter(rows.values()))))

    def __call__(self, name):
        names = [name.lower()]
        for rx in OURS:
            names += [re.sub(rx, '', n) for n in names]
        names += [n[3:] for n in names if n.startswith('cw_')]
        names = list(dict.fromkeys(names))
        for n in names:
            t = self._look(n)
            if t:
                return t
        # only when the name itself is not known: an installed map-own copy (<name>_<map>), and shortened long names
        # <start>_<md5 of the whole name, 8 hex> (offline exporter) or <start>_<md5, 6 hex>_<map> (material_conflicts.swap_name)
        bases = list(names)
        for n in names:
            for cut in reversed([m.start() for m in MAP_COPY.finditer(n)]):
                bases += [n[:cut]] + ([n[3:cut]] if n.startswith('cw_') else [])
        for rx in OURS:
            bases += [re.sub(rx, '', b) for b in bases]
        for base in dict.fromkeys(bases):
            if base not in names:
                t = self._look(base)
                if t:
                    return t
            m = re.fullmatch(r'(.+?)_([0-9a-f]{6,8})', base)          # md5 8 (offline exporter), md5 6 (swap_name), sha1 7 (convert.short)
            if m:
                if self._md5 is None:          # once: the first 6 hex of the md5 and sha1 of every long short name
                    self._md5 = {}
                    for s in self.short:
                        if len(s) > 40:
                            for d in (hashlib.md5, hashlib.sha1):
                                self._md5.setdefault(d(s.encode()).hexdigest()[:6], []).append(s)
                for s in self._md5.get(m.group(2)[:6], ()):
                    if s.startswith(m.group(1)) and (hashlib.md5(s.encode()).hexdigest().startswith(m.group(2)) or hashlib.sha1(s.encode()).hexdigest().startswith(m.group(2))):
                        return self._look(s)
        # a name cut short (a copy's suffix past 63 characters): every Cold War material it can be the start of has the same type
        for base in dict.fromkeys(b for b in bases if len(b) >= 45):
            b = re.sub(r'_[0-9a-f]{6,8}$', '', base)
            if self._sorted is None:
                self._sorted = sorted(self.short)
            import bisect
            i, got = bisect.bisect_left(self._sorted, b), set()
            while i < len(self._sorted) and self._sorted[i].startswith(b) and len(got) < 2:
                got.add(self._look(self._sorted[i]))
                i += 1
            if len(got) == 1 and None not in got:
                return got.pop()
        return None


def complete(package, say=print):
    """every material of a package's GDTs gets Cold War's surface type -> {'given': n, 'unknown': [names]}"""
    sd = Path(package) / 'bo3' / 'source_data'
    files = sorted(sd.rglob('*.gdt')) if sd.is_dir() else []
    types, unknown, given = None, [], 0

    def type_of(name):
        nonlocal types
        if types is None:
            types = Types(package)
        t = types(name)
        if t is None:
            unknown.append(name)
        return t or '<none>'
    for f in files:
        old = f.read_bytes()
        new, got = add_lines(old, type_of)
        if got:
            f.write_bytes(new)
            given += len(got)
    if given:
        say('surface types (bullet hits, impact sounds): %d materials given Cold War\'s own%s' % (
            given - len(unknown), '; !! %d not known to the material database, written as <none>: %s' % (
                len(unknown), ', '.join(sorted(unknown)[:8]) + (' ...' if len(unknown) > 8 else '')) if unknown else ''))
    return dict(given=given, unknown=unknown)
