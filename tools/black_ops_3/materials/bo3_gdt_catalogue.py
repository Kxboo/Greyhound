"""Read-only, lazy BO3 catalogue. No registration, writes, or name-based reuse.

Use one context per batch. SQLite is a read transaction; source GDTs are read
once per context (their hashes/stats are recorded, not a filesystem snapshot).
Callers must reject records with issues or multiple candidates for reuse and
must independently compare image content. No database MD5 is a content proof.
"""
from __future__ import annotations

from copy import deepcopy
from bisect import bisect_right
from decimal import Decimal, InvalidOperation
import hashlib
import json
import math
from pathlib import Path
import re
import sqlite3


def _issue(code, **details):
    return dict(code=code, **details)


def _indexed_value_equal(field, indexed, current, spec):
    """Compare index serialization without changing returned source values.

    Only filesystem fields fold separator runs. Numeric formatting is compared
    component-wise only when the schema identifies a numeric scalar/vector.
    Names, enums and other strings retain exact spelling and whitespace.
    """
    if indexed is None or current is None:
        return indexed is current
    left, right = str(indexed), str(current)
    if left == right:
        return True
    if field in ('baseImage', 'filename'):
        return re.sub(r'[\\/]+', '/', left) == re.sub(r'[\\/]+', '/', right)
    kind = spec.get('type', '').lower()
    if kind not in ('float', 'int', 'integer', 'color', 'vec2', 'vec3', 'vec4', 'vector2', 'vector3', 'vector4'):
        return False
    width = 4 if kind == 'color' else int(kind[-1]) if kind[-1:].isdigit() else 1
    try:
        a, b = [[Decimal(v) for v in value.split()] for value in (left, right)]
        return len(a) == len(b) == width and all(v.is_finite() for v in (*a, *b)) and a == b
    except InvalidOperation:
        return False


def _unquote(token, *, path_field=False):
    """Windows path notation treats only escaped quotes/backslashes as escapes.

    A drive/dot-relative backslash prefix identifies Windows notation. For
    baseImage, a backslash-only path also uses that convention. This resolves
    the inherently ambiguous legacy ``\\n``/JSON newline spelling in favour of
    path separators. Forward-slash paths and other strings retain JSON escapes.
    """
    if re.fullmatch(r'"(?:\\.|[^"\\])*"', token, flags=re.S) is None:
        raise ValueError('Malformed quoted GDT string')
    body = token[1:-1]
    windows_path = re.match(r'^(?:[A-Za-z]:\\|\.\.?\\)', body) or (
        path_field and '\\' in body and '/' not in body)
    if windows_path:
        return re.sub(r'\\(["\\])', r'\1', body)
    try:
        return json.loads(token)
    except json.JSONDecodeError:
        # Older GDT tools also emit literal, unescaped Windows separators.
        return re.sub(r'\\(["\\])', r'\1', token[1:-1])


_TOKEN = re.compile(r'"(?:\\.|[^"\\])*"|//[^\n]*|/\*.*?\*/|[{}()\[\]]|\S+', re.S)


def _parse(text):
    newlines = [m.start() for m in re.finditer('\n', text)]
    tokens = [(m[0], bisect_right(newlines, m.start()) + 1)
              for m in _TOKEN.finditer(text)
              if not m[0].startswith(('//', '/*'))]
    if not tokens or tokens[0][0] != '{' or tokens[-1][0] != '}':
        raise ValueError('GDT must have an enclosing brace pair')
    tokens = tokens[1:-1]
    blocks, i = [], 0
    while i < len(tokens):
        tok, line = tokens[i]
        if not tok.startswith('"') or i + 4 >= len(tokens) or tokens[i + 1][0] not in ('(', '['):
            raise ValueError('Unexpected GDT token at line %d' % line)
        opener = tokens[i + 1][0]
        ref, close, brace = [t[0] for t in tokens[i + 2:i + 5]]
        if not ref.startswith('"') or close != (')' if opener == '(' else ']') or brace != '{':
            raise ValueError('Malformed GDT declaration at line %d' % line)
        row = dict(name=_unquote(tok), asset_type=_unquote(ref).removesuffix('.gdf') if opener == '(' else None,
                   parent=_unquote(ref) if opener == '[' else None, own_fields={}, line=line, issues=[])
        i += 5
        while i < len(tokens) and tokens[i][0] != '}':
            if i + 1 >= len(tokens) or not all(t[0].startswith('"') for t in tokens[i:i + 2]):
                raise ValueError('Unsupported GDT field at line %d' % tokens[i][1])
            key = _unquote(tokens[i][0])
            value = _unquote(tokens[i + 1][0], path_field=key == 'baseImage')
            if key in row['own_fields']:
                row['issues'].append(_issue('duplicate_field', field=key))
            row['own_fields'][key] = value
            i += 2
        if i == len(tokens):
            raise ValueError('Unclosed GDT block')
        blocks.append(row)
        i += 1
    return blocks


def parse_gdt(path):
    """Parse one UTF-8 GDT independently of its index/schema (or raise ValueError).

    Returns a list of name, asset_type/type (None for inherited declarations),
    parent, own_fields, line and issues records. Duplicate fields are issues;
    duplicate asset declarations are retained. Does not resolve inheritance.
    JSON escapes are accepted; Windows path notation preserves control-like
    separators (see _unquote). Prefer forward-slash paths for JSON writers.
    """
    path = Path(path)
    if path.stat().st_size > Bo3Catalogue.MAX_FILE_BYTES:
        raise ValueError('GDT exceeds file size limit')
    rows = _parse(path.read_text(encoding='utf-8-sig'))
    return [dict(r, type=r['asset_type']) for r in rows]


class Bo3Catalogue:
    """Exact (asset_type, full name) lookup, preserving all indexed candidates.

    Public ``issues`` reports missing/unreadable DB (lookup then returns []).
    ``field_schema`` values contain type/default/enums and provenance. A schema
    marked partial cannot establish equivalence. Return values are defensive
    copies. Close or use a context manager to release the read transaction.
    """
    MAX_MATCHES = 256
    MAX_FILE_BYTES = 32 * 1024 * 1024
    MAX_DEPTH = 64
    MAX_FILE_CACHE = 128
    MAX_LOOKUP_CACHE = 1024

    def __init__(self, bo3_root):
        self.root = Path(bo3_root).resolve()
        self.issues = []
        self._db = None
        self._schemas, self._schema_issues, self._files, self._lookups = {}, {}, {}, {}
        self._image_rules = None
        self._image_rules_issues = None
        self._image_rules_provenance = {}
        self._closed = False
        path = self.root / 'gdtdb' / 'gdt.db'
        if not path.is_file():
            self.issues.append(_issue('database_missing', path=str(path), mode='schema_only'))
            return
        try:
            db = sqlite3.connect(path.as_uri() + '?mode=ro', uri=True, timeout=5)
            self._db = db
            db.row_factory = sqlite3.Row
            db.execute('PRAGMA query_only=ON')
            # Ignore unrelated tables wider than this SQLite build's column
            # limit. This pragma changes the parser, never sqlite_schema.
            db.execute('PRAGMA writable_schema=ON')
            db.execute('BEGIN')
            db.execute('SELECT PK_id FROM _entity LIMIT 1').fetchone()
            db.set_authorizer(lambda action, *args: sqlite3.SQLITE_OK if action in
                              (sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_FUNCTION,
                               sqlite3.SQLITE_TRANSACTION) else sqlite3.SQLITE_DENY)
        except sqlite3.Error as exc:
            self.close()
            self._closed = False
            self.issues.append(_issue('database_unavailable', error=str(exc), mode='schema_only'))

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()

    def close(self):
        if self._db is not None:
            self._db.rollback()
            self._db.close()
            self._db = None
        self._closed = True

    def _check(self):
        if self._closed:
            raise RuntimeError('Catalogue is closed')

    def _load_image_rules(self):
        """Recognize a small literal AWI grammar; never evaluate AWI code."""
        if self._image_rules_issues is not None:
            return
        path = self.root / 'deffiles/image.awi'
        self._image_rules_issues = []
        try:
            if path.stat().st_size > 256 * 1024:
                raise ValueError('image.awi exceeds bounded rule reader size')
            data = path.read_bytes()
            provenance = dict(path=str(path), sha256=hashlib.sha256(data).hexdigest(),
                              parser='literal semantic OR branches; no AWI execution')
            self._image_rules_provenance = provenance
            text = data.decode('utf-8-sig')
            text = re.sub(r'"(?:\\.|[^"\\])*"|//[^\n]*|/\*.*?\*/',
                          lambda m: m[0] if m[0].startswith('"') else ' ', text, flags=re.S)
            if (len(re.findall(r'\bstring\s+semanticStr\s*=\s*Asset\.GetEntryValue\(\s*"semantic"\s*\)\s*;', text)) != 1
                    or len(re.findall(r'\bsemanticStr\s*=(?!=)', text)) != 1):
                raise ValueError('Unrecognized semantic source')
            tables = {}
            for name in ('compMethodSRGB', 'compMethodDefault', 'compMethodUncompressed', 'compMethodHDR', 'compMethodCustom', 'semantics'):
                declarations = re.findall(r'\bstring\s+' + name + r'\s*=\s*("(?:\\.|[^"\\])*")\s*;', text)
                if len(declarations) != 1:
                    raise ValueError('Missing/nonliteral/duplicate ' + name)
                if len(re.findall(r'\b' + name + r'\s*=(?!=)', text)) != 1:
                    raise ValueError('Additional enum assignments to ' + name)
                values = []
                for option in _unquote(declarations[0]).split('|'):
                    option = option.strip()
                    labelled = re.fullmatch(r'[^{}]+\{([^{}]+)\}', option)
                    value = labelled[1] if labelled else option
                    if not value or (not labelled and ('{' in value or '}' in value)) or value in values:
                        raise ValueError('Unrecognized enum option in ' + name)
                    values.append(value)
                tables[name] = values
            blocks = list(re.finditer(r'\bstring\s+compressionMethodStr\s*=\s*(compMethod\w+)\s*;(.*?)'
                                     r'Asset\.AddEntry_Combo\(\s*"compressionMethod"\s*,\s*compressionMethodStr\s*\)', text, re.S))
            if len(blocks) != 1 or blocks[0][1] not in tables:
                raise ValueError('Unrecognized compression control layout')
            block = blocks[0]
            if re.match(r'\s*(?:\.SetTitle\(\s*"[^"\\]*"\s*\))?\s*;', text[block.end():]) is None:
                raise ValueError('Unrecognized compression control modifiers')
            branches, end = {}, 0
            branch_pattern = r'(else\s+)?if\s*(\([^;]*?\))\s*compressionMethodStr\s*=\s*(compMethod\w+)\s*;'
            for n, match in enumerate(re.finditer(branch_pattern, block[2], re.S)):
                if block[2][end:match.start()].strip() or bool(match[1]) != bool(n):
                    raise ValueError('Unrecognized compression branch structure')
                condition = match[2].replace('(', '').replace(')', '')
                if match[3] not in tables:
                    raise ValueError('Unknown compression choice table')
                for term in condition.split('||'):
                    semantic = re.fullmatch(r'\s*semanticStr\s*==\s*"([^"\\]+)"\s*', term)
                    if not semantic or semantic[1] in branches:
                        raise ValueError('Unrecognized/duplicate semantic condition')
                    branches[semantic[1]] = match[3]
                end = match.end()
            if not branches or block[2][end:].strip():
                raise ValueError('Unrecognized trailing compression logic')
            # Additional assignments/controls could invalidate the recognized
            # branch, so refuse them instead of silently interpreting a subset.
            if len(re.findall(r'\bcompressionMethodStr\s*=', text)) != 1 + len(list(re.finditer(branch_pattern, block[2], re.S))):
                raise ValueError('Additional compression assignments')
            if len(re.findall(r'AddEntry_Combo\(\s*"compressionMethod"', text)) != 1:
                raise ValueError('Additional compression controls')
            self._image_rules = dict(tables=tables, branches=branches, fallback=block[1],
                                     provenance=provenance)
        except (OSError, UnicodeError, ValueError) as exc:
            self._image_rules_issues = [_issue('image_compression_rules_unavailable', path=str(path),
                                             provenance=self._image_rules_provenance, error=str(exc))]

    def field_schema(self, asset_type, fields=None):
        """Return defaults/enums, contextualizing image compression by semantic.

        ``fields`` should contain proposed or resolved effective fields. A
        selected AWI combo's first literal choice supplies its conditional
        default. The static DB default remains recorded as indexed_default.
        """
        self._check()
        if not isinstance(asset_type, str) or not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*', asset_type):
            raise ValueError('Invalid BO3 asset type')
        if asset_type not in self._schemas:
            schema, issues = {}, []
            if self._db is not None:
                try:
                    rows = self._db.execute('SELECT * FROM _meta WHERE _name IN (?, ?)',
                                            (asset_type, asset_type + '.gdf')).fetchmany(10001)
                    if len(rows) > 10000:
                        issues.append(_issue('schema_limit'))
                    for row in rows[:10000]:
                        r = dict(row)
                        entry = dict(type=r['_type'], default=r['_default'],
                                     enums=[v.strip() for v in (r['_enums'] or '').split('|') if v.strip()],
                                     min=r.get('_min'), max=r.get('_max'), provenance='database._meta')
                        key = r['_key']
                        if entry['default'] is None:
                            issues.append(_issue('schema_default_missing', field=key))
                        if key in schema and schema[key] != entry:
                            issues.append(_issue('schema_conflict', field=key))
                        else:
                            schema[key] = entry
                except sqlite3.Error as exc:
                    issues.append(_issue('schema_unavailable', error=str(exc)))
            # AWI is executable UI logic, not a complete declarative schema.
            # Literal entries are useful in schema-only mode, but never claim
            # dynamic enums/defaults/includes have been evaluated.
            awi = self.root / 'deffiles' / (asset_type + '.awi')
            if awi.is_file() and not schema:
                text = awi.read_text(encoding='utf-8-sig', errors='replace')
                for m in re.finditer(r'AddEntry_(\w+)\(\s*"([^"\n]+)"\s*,\s*("(?:\\.|[^"\\])*"|true|false|[-+\d.]+)', text):
                    kind, key, value = m.groups()
                    if kind == 'Combo':
                        continue  # its argument is a choice list, not a default
                    value = _unquote(value) if value.startswith('"') else {'true': '1', 'false': '0'}.get(value, value)
                    schema[key] = dict(type={'CheckBox': 'bool', 'Float': 'float', 'Int': 'int'}.get(kind, 'string'),
                                       default=value, enums=[], provenance=str(awi))
                issues.append(_issue('partial_schema', path=str(awi), reason='AWI dynamic logic not evaluated'))
            if not schema:
                issues.append(_issue('schema_missing', asset_type=asset_type))
            if self._db is not None:
                try:
                    table = '"' + asset_type.replace('"', '""') + '"'
                    columns = self._db.execute('SELECT * FROM ' + table + ' LIMIT 0').description
                    missing = [col[0] for col in columns if col[0] != 'PK_id' and not col[0].startswith('_') and col[0] not in schema]
                    if missing:
                        issues.append(_issue('partial_schema', fields=missing, reason='typed columns lack _meta defaults'))
                except sqlite3.Error as exc:
                    issues.append(_issue('schema_table_unavailable', error=str(exc)))
            if asset_type == 'image':
                self._load_image_rules()
                issues.extend(deepcopy(self._image_rules_issues))
            self._schemas[asset_type], self._schema_issues[asset_type] = schema, issues
        schema = deepcopy(self._schemas[asset_type])
        if asset_type == 'image' and self._image_rules is None and 'compressionMethod' in schema:
            schema['compressionMethod']['issues'] = deepcopy(self._image_rules_issues)
            schema['compressionMethod']['awi_provenance'] = deepcopy(self._image_rules_provenance)
        if asset_type == 'image' and self._image_rules is not None and 'compressionMethod' in schema:
            rules = self._image_rules
            semantic = (fields or {}).get('semantic', schema.get('semantic', {}).get('default'))
            spec = schema['compressionMethod']
            spec['indexed_default'] = spec['default']
            spec['indexed_enums'] = spec['enums']
            spec['issues'] = []
            if semantic not in rules['tables']['semantics']:
                spec['issues'].append(_issue('image_compression_context_unknown', semantic=semantic))
            else:
                table = rules['branches'].get(semantic, rules['fallback'])
                spec.update(enums=list(rules['tables'][table]), default=rules['tables'][table][0],
                            provenance=dict(**rules['provenance'], semantic=semantic, table=table,
                                            default_rule='first literal combo choice'))
        return schema

    def validate_fields(self, asset_type, fields):
        schema = self.field_schema(asset_type, fields)
        issues = deepcopy(self._schema_issues[asset_type])
        for spec in schema.values():
            issues.extend(deepcopy(spec.get('issues', [])))
        for key, value in fields.items():
            if key not in schema:
                issues.append(_issue('unknown_field', field=key))
                continue
            spec, value = schema[key], str(value)
            kind = spec['type'].lower()
            if spec['enums'] and value not in spec['enums']:
                issues.append(_issue('invalid_enum', field=key, value=value))
            if kind in ('bool', 'boolean') and value not in ('0', '1'):
                issues.append(_issue('invalid_bool', field=key, value=value))
            if kind in ('float', 'int', 'integer', 'color', 'vec2', 'vec3', 'vec4', 'vector2', 'vector3', 'vector4'):
                try:
                    values = [float(v) for v in value.split()]
                    width = 4 if kind == 'color' else int(kind[-1]) if kind[-1:].isdigit() else 1
                    if len(values) != width or not all(math.isfinite(v) for v in values):
                        raise ValueError()
                    if kind in ('int', 'integer') and not values[0].is_integer():
                        raise ValueError()
                    if width == 1:
                        for bound, op in [('min', lambda a, b: a < b), ('max', lambda a, b: a > b)]:
                            if spec.get(bound) not in (None, '') and op(values[0], float(spec[bound])):
                                issues.append(_issue('out_of_range', field=key, bound=bound))
                except (ValueError, TypeError):
                    issues.append(_issue('invalid_value', field=key, value=value, expected=kind))
        return issues

    def _source(self, raw_path):
        path = Path(raw_path.replace('\\', '/'))
        path = (self.root / path).resolve() if not path.is_absolute() else path.resolve()
        if not path.is_relative_to(self.root):
            return [], dict(path=str(path)), [_issue('source_outside_root')]
        if path not in self._files:
            info, issues, blocks = dict(path=str(path)), [], []
            try:
                before = path.stat()
                if before.st_size > self.MAX_FILE_BYTES:
                    raise ValueError('GDT exceeds file size limit')
                data = path.read_bytes()
                after = path.stat()
                info.update(sha256=hashlib.sha256(data).hexdigest(), size=len(data), mtime_ns=after.st_mtime_ns)
                if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
                    issues.append(_issue('source_changed_during_read'))
                blocks = _parse(data.decode('utf-8-sig'))
            except (OSError, UnicodeError, ValueError) as exc:
                issues.append(_issue('source_unavailable', error=str(exc)))
            self._files[path] = blocks, info, issues
            if len(self._files) > self.MAX_FILE_CACHE:
                del self._files[next(iter(self._files))]
        return self._files[path]

    def lookup(self, asset_type, name):
        self._check()
        return deepcopy(self._lookup(asset_type, name, ()))

    def _lookup(self, asset_type, name, trail):
        key = (asset_type, name)
        if key in self._lookups:
            return self._lookups[key]
        if key in trail or len(trail) >= self.MAX_DEPTH:
            return [dict(issues=[_issue('parent_cycle' if key in trail else 'parent_depth_limit')], effective_fields={})]
        if self._db is None:
            return []
        rows = self._db.execute('''SELECT e.*, f.name asset_type, g.name gdt_path
            FROM _entity e JOIN _gdf f ON f.PK_id=e.FK_gdf JOIN _gdt g ON g.PK_id=e.FK_gdt
            WHERE e.name=? COLLATE BINARY AND f.name=? COLLATE BINARY LIMIT ?''', (name, asset_type, self.MAX_MATCHES + 1)).fetchall()
        schema = self.field_schema(asset_type)
        defaults = {k: v['default'] for k, v in schema.items() if v['default'] is not None}
        results = []
        for row in rows[:self.MAX_MATCHES]:
            e = dict(row)
            blocks, source, source_issues = self._source(e['gdt_path'])
            matches = [b for b in blocks if b['name'] == name and b['asset_type'] in (None, asset_type)]
            base_issues = deepcopy(source_issues)
            if not matches:
                matches = [dict(own_fields={}, parent=None, line=None, issues=[])]
                base_issues.append(_issue('stale_index_missing_definition'))
            for b in matches:
                issues = deepcopy(base_issues + b['issues'])
                effective = dict(defaults)
                chain = []
                authored = set(b['own_fields'])
                if b['parent']:
                    parents = self._lookup(asset_type, b['parent'], (*trail, key))
                    if len(parents) != 1:
                        issues.append(_issue('ambiguous_parent' if parents else 'missing_parent', name=b['parent'], count=len(parents)))
                    else:
                        p = parents[0]
                        issues.extend(deepcopy(p['issues']))
                        effective.update(p['effective_fields'])
                        authored.update(p.get('provenance', {}).get('authored_field_names', []))
                        chain = [*p.get('provenance', {}).get('parent_chain', []),
                                 dict(name=b['parent'], id=p.get('id'), gdt_path=p.get('gdt_path'))]
                        if e.get('FK_parent_id') != p.get('id'):
                            issues.append(_issue('stale_index_parent'))
                elif e.get('FK_parent_id'):
                    issues.append(_issue('stale_index_parent'))
                effective.update(b['own_fields'])
                contextual_schema = self.field_schema(asset_type, effective)
                if asset_type == 'image' and 'compressionMethod' not in authored and 'compressionMethod' in contextual_schema:
                    effective['compressionMethod'] = contextual_schema['compressionMethod']['default']
                issues.extend(self.validate_fields(asset_type, effective))
                # Compare authored values to the indexed typed payload, never
                # infer authored fields from derived bits or populated defaults.
                try:
                    table = '"' + asset_type.replace('"', '""') + '"'
                    typed = self._db.execute('SELECT * FROM ' + table + ' WHERE PK_id=?', (e['PK_id'],)).fetchone()
                    if typed is None:
                        issues.append(_issue('typed_row_missing'))
                    else:
                        typed = dict(typed)
                        for k, v in effective.items():
                            # A missing authored choice may be serialized using
                            # _meta's static fallback instead of the AWI combo's
                            # contextual default. This is not stale source text.
                            if (asset_type == 'image' and k == 'compressionMethod' and k not in authored
                                    and self._image_rules is not None and typed.get(k) == schema.get(k, {}).get('indexed_default')):
                                continue
                            if k in typed and not _indexed_value_equal(k, typed[k], v, schema.get(k, {})):
                                issues.append(_issue('stale_index_value', field=k, indexed=typed[k], current=v))
                except sqlite3.Error as exc:
                    issues.append(_issue('typed_row_unavailable', error=str(exc)))
                record = dict(asset_type=asset_type, name=name, id=e['PK_id'], gdt_path=e['gdt_path'],
                              parent=b['parent'], effective_fields=effective, own_fields=dict(b['own_fields']),
                              provenance=dict(source=deepcopy(source), line=b['line'], indexed_line=e.get('_gdt_linenum'),
                                              parent_chain=chain, defaults='database._meta', database_mode='ro/query_only/read_transaction'),
                              issues=issues, ambiguous=False)
                if asset_type == 'image':
                    record['provenance']['compression_schema'] = deepcopy(contextual_schema.get('compressionMethod'))
                    image = effective.get('baseImage', '')
                    image_path = Path(str(image).replace('\\', '/'))
                    # BO3's legacy ../ references originate in bin; ordinary
                    # root-relative paths and absolute staged paths keep theirs.
                    image_base = self.root / 'bin' if image_path.parts[:1] == ('..',) else self.root
                    record['source_file'] = str((image_base / image_path).resolve()) if image else None
                record['provenance']['authored_field_names'] = sorted(authored)
                results.append(record)
        if len(results) > 1 or len(rows) > self.MAX_MATCHES:
            for record in results:
                record['ambiguous'] = True
                record['issues'].append(_issue('duplicate_definitions', count=len(results)))
                if len(rows) > self.MAX_MATCHES:
                    record['issues'].append(_issue('lookup_limit', limit=self.MAX_MATCHES))
        # Cycle-dependent partial results must not poison later root lookups.
        if not trail:
            self._lookups[key] = results
            if len(self._lookups) > self.MAX_LOOKUP_CACHE:
                del self._lookups[next(iter(self._lookups))]
        return results
