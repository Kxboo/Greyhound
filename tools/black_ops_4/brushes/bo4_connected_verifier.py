"""Independent readback checks for one-material connected-only MAP sections.

``verify_connected_section(path, result, patches, material, texture_size)``
reopens a file, parses its entire worldspawn, and checks its meshes in the same
order as ``patches``. ``result`` supplies the immutable, LOCAL source snapshots
from build_connected_surfaces; positions must already include the proven world
translation. No topology builder, renderer, or result.audit() is called here.
Comments (including global-ID annotations) are ignored rather than trusted.

Each mesh vertex is checked against its expected source index, then the actual
readback dimensions/rows determine the cell diagonal and directed source IDs.
Float comparisons are exact binary64 numeric comparisons, not tolerances. UVs
are checked in serialized pixel units (source UV * texture size), avoiding a
lossy divide-back. All four color channels are exact integral bytes. Lightmap
values must be finite, but original baked lighting/shader normals are outside
this format's verification scope.

Separate section files may cover subsets of result.patches. Finish a source
surface with verify_connected_coverage(result, reports, exported_fallback_ids).
That helper verifies the exactly-once partition by LOCAL source triangle IDs;
the parent still verifies geometry in the separate legacy fallback files.

Readback costs O(file bytes + emitted controls + connected triangles), with
O(section triangle IDs + largest patch controls) auxiliary storage. The lexer
streams lines; whole files and source arrays are not copied. Source array shape
checks are constant time and attribute checks touch only referenced controls.
Coverage costs O(source triangles + reported IDs), with O(source triangles)
byte counters. These bounds exclude caller-owned snapshots/reports and the
length of the longest input line. Use compact per-source-surface results to
bound the builder's Python adjacency structures and copied source arrays.
"""
from dataclasses import dataclass
import hashlib
import math
import operator
from pathlib import Path
import re

import numpy as np


_LEXEME = re.compile(r'"(?:[^"\\\r\n]|\\[^\r\n])*"|//[^\r\n]*|/\*|\*/|[{}();]|(?:[^\s{}();"/]|/(?![/*]))+')
_NUMBER = re.compile(r'[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?\Z')
_INTEGER = re.compile(r'\d+\Z')
_MATERIAL = re.compile(r'[A-Za-z0-9_/-]+\Z')
_SECTION_SCHEMA = 'greyhound-connected-section-verification-v1'


@dataclass(frozen=True)
class _Token:
    value: str
    quoted: bool
    line: int


def _lex(stream, digest):
    """Tokenize only syntax, never strings/comments as mesh declarations."""
    block_comment = False
    for line_number, raw in enumerate(stream, 1):
        digest.update(raw)
        try:
            line = raw.decode('utf-8')
        except UnicodeDecodeError as error:
            raise ValueError(f'Invalid MAP UTF-8 at line {line_number}') from error
        if line_number == 1:
            line = line.removeprefix('\ufeff')
        offset = 0
        while offset < len(line):
            if block_comment:
                end = line.find('*/', offset)
                if end < 0:
                    break
                offset = end + 2
                block_comment = False
                continue
            if line[offset].isspace():
                offset += 1
                continue
            match = _LEXEME.match(line, offset)
            if match is None:
                raise ValueError(f'Invalid MAP token at line {line_number}')
            word = match[0]
            offset = match.end()
            if word.startswith('//'):
                break
            if word == '/*':
                block_comment = True
                continue
            if word == '*/':
                raise ValueError(f'Unexpected comment terminator at line {line_number}')
            quoted = word.startswith('"')
            yield _Token(word[1:-1] if quoted else word, quoted, line_number)
    if block_comment:
        raise ValueError('Unterminated MAP block comment')


class _Tokens:
    def __init__(self, tokens):
        self.tokens = iter(tokens)
        self.pending = None

    def peek(self):
        if self.pending is None:
            self.pending = next(self.tokens, None)
        return self.pending

    def take(self, expected=None, *, quoted=False):
        token = self.peek()
        self.pending = None
        if token is None:
            raise ValueError(f'Truncated MAP; expected {expected or "token"}')
        if token.quoted != quoted or (expected is not None and token.value != expected):
            raise ValueError(f'Unexpected MAP token {token.value!r} at line {token.line}; '
                             f'expected {expected or ("quoted string" if quoted else "token")}')
        return token

    def integer(self):
        token = self.take()
        if not _INTEGER.fullmatch(token.value):
            raise ValueError(f'Invalid MAP integer at line {token.line}')
        return int(token.value)

    def number(self):
        token = self.take()
        if not _NUMBER.fullmatch(token.value):
            raise ValueError(f'Invalid MAP number at line {token.line}')
        number = float(token.value)
        if not math.isfinite(number):
            raise ValueError(f'Nonfinite MAP number at line {token.line}')
        return number


def _source_id(value, count, label):
    try:
        index = operator.index(value)
    except TypeError as error:
        raise ValueError(f'{label} must be an integer') from error
    if isinstance(value, (bool, np.bool_)) or not 0 <= index < count:
        raise ValueError(f'{label} out of range')
    return index


def _source_arrays(result):
    # No dtype conversion: re-verifying sections must not copy an entire source
    # surface (or full map) on each call.
    xyz, uv, rgba, triangles = (np.asarray(getattr(result, key))
                                for key in ('positions', 'uv', 'colors', 'triangles'))
    if (xyz.ndim != 2 or xyz.shape[1] != 3 or uv.shape != (len(xyz), 2)
            or rgba.shape != (len(xyz), 4) or triangles.ndim != 2
            or triangles.shape[1] != 3 or triangles.dtype.kind not in 'iu'
            or any(a.dtype.kind not in 'fiu' for a in (xyz, uv, rgba))
            or len(result.groups) != len(triangles)):
        raise ValueError('Invalid source snapshot arrays/groups')
    return xyz, uv, rgba, triangles


def _same_directed_triangle(actual, expected):
    # Independent cell check; cyclic starts are equivalent, reversal is not.
    return (actual == expected or actual == expected[1:] + expected[:1]
            or actual == expected[2:] + expected[:2])


def _read_mesh(tokens, result, patch, arrays, material, size, seen):
    xyz, uv, rgba, triangles = arrays
    rows = tuple(tuple(_source_id(v, len(xyz), 'Source vertex ID') for v in row)
                 for row in patch.vertex_ids)
    if len(rows) < 2 or len(rows[0]) < 2 or any(len(row) != len(rows[0]) for row in rows):
        raise ValueError('Expected patch rows are not a rectangular lattice')
    if len({v for row in rows for v in row}) != len(rows) * len(rows[0]):
        raise ValueError('Expected patch repeats a source vertex ID')
    ids = tuple(_source_id(i, len(triangles), 'Source triangle ID') for i in patch.triangle_ids)
    if len(ids) != 2 * (len(rows) - 1) * (len(rows[0]) - 1):
        raise ValueError('Expected patch cell/source count differs')

    tokens.take('{')
    tokens.take('mesh')
    tokens.take('{')
    tokens.take('contents')
    tokens.take('nonColliding')
    tokens.take(';')
    tokens.take('toolFlags')
    tokens.take(';')
    tokens.take(material)
    tokens.take('lightmap_gray')
    height, width, sample, flags = (tokens.integer() for _ in range(4))
    if (height, width) != (len(rows), len(rows[0])) or (sample, flags) != (16, 8):
        raise ValueError('Saved mesh dimensions/settings differ from expected patch')
    # The emitted row boundaries are parsed, not inferred by collecting every
    # four v lines. Exactly width controls must occur inside each actual row.
    for row in rows:
        tokens.take('(')
        for vertex_id in row:
            tokens.take('v')
            position = tuple(tokens.number() for _ in range(3))
            tokens.take('c')
            color = tuple(tokens.integer() for _ in range(4))
            tokens.take('t')
            tex = tuple(tokens.number() for _ in range(2))
            for _ in range(2):
                tokens.number()  # New target lightmap coordinates, finite only.
            expected_position = tuple(float(v) for v in xyz[vertex_id])
            expected_color = tuple(float(v) for v in rgba[vertex_id])
            expected_uv = tuple(float(uv[vertex_id, axis]) * size[axis] for axis in range(2))
            if not all(math.isfinite(v) for v in expected_position + expected_uv + expected_color):
                raise ValueError('Nonfinite source control or texture scaling')
            if any(v < 0 or v > 255 or v != int(v) for v in expected_color):
                raise ValueError('Invalid source RGBA bytes')
            if position != expected_position:
                raise ValueError(f'Saved mesh position differs at source vertex {vertex_id}')
            if color != expected_color:
                raise ValueError(f'Saved mesh RGBA differs at source vertex {vertex_id}')
            if tex != expected_uv:
                raise ValueError(f'Saved mesh UV differs at source vertex {vertex_id}')
        tokens.take(')')
    tokens.take('}')
    tokens.take('}')

    offset = 0
    for row in range(height - 1):
        for column in range(width - 1):
            # Actual saved dimensions/row order determine these diagonals.
            a, b = rows[row][column:column + 2]
            c, d = rows[row + 1][column:column + 2]
            for actual in ((c, b, a), (c, d, b)):
                source_id = ids[offset]
                offset += 1
                source = tuple(_source_id(v, len(xyz), 'Source triangle vertex ID')
                               for v in triangles[source_id])
                if not _same_directed_triangle(actual, source):
                    raise ValueError(f'Saved cell directed source indices differ for triangle {source_id}')
                if patch.group != result.groups[source_id]:
                    raise ValueError(f'Source group differs for triangle {source_id}')
                if source_id in seen:
                    raise ValueError(f'Source triangle {source_id} emitted multiple times in section')
                seen.add(source_id)
    return ids, height * width


def verify_connected_section(path, result, patches, material, texture_size):
    """Reopen and verify a connected-only, one-worldspawn, one-material file.

    Returns JSON-safe metadata including ordered LOCAL ``source_triangle_ids``
    for the parent's local-to-global coverage mapping. ``patches`` is the ordered
    subset actually written to this file. Extra meshes/entities/brushes, missing
    meshes, malformed rows and any changed source attributes/topology fail with
    ValueError. Empty sections are allowed only with no expected patches.

    The accepted mesh grammar is intentionally that of render_connected_patch:
    nonColliding, empty toolFlags, lightmap_gray, explicit XYZ/c/RGBA/t/UV/LM.
    Formatting, comments, optional quoted worldspawn properties and preamble
    layer declarations may vary. This is not a general Radiant MAP validator.
    """
    arrays = _source_arrays(result)
    if not isinstance(material, str) or not _MATERIAL.fullmatch(material):
        raise ValueError('Invalid expected material')
    size_array = np.asarray(texture_size, dtype=float)
    if size_array.shape != (2,) or not np.isfinite(size_array).all() or np.any(size_array <= 0):
        raise ValueError('Invalid expected texture dimensions')
    size = tuple(map(float, size_array))
    patches = iter(patches)
    digest = hashlib.sha256()
    seen, covered = set(), []
    meshes = controls = 0
    with Path(path).open('rb') as stream:
        tokens = _Tokens(_lex(stream, digest))
        tokens.take('iwmap')
        tokens.take('4')
        # Renderer preambles may name editor layers before the worldspawn.
        while tokens.peek() is not None and tokens.peek().quoted:
            layer = tokens.take(quoted=True)
            tokens.take('flags')
            flag_count = 0
            while tokens.peek() is not None and tokens.peek().line == layer.line:
                flag = tokens.take()
                if flag.value in '{}();':
                    raise ValueError('Invalid MAP layer declaration')
                flag_count += 1
            if not flag_count:
                raise ValueError('MAP layer flags are missing')
        tokens.take('{')
        classname = None
        while tokens.peek() is not None and tokens.peek().value != '}':
            if tokens.peek().quoted:
                key = tokens.take(quoted=True).value
                value = tokens.take(quoted=True).value
                if key == 'classname':
                    if classname is not None or value != 'worldspawn':
                        raise ValueError('Expected exactly one worldspawn classname')
                    classname = value
            else:
                patch = next(patches, None)
                if patch is None:
                    raise ValueError('Unexpected extra mesh or geometry in connected section')
                ids, vertices = _read_mesh(tokens, result, patch, arrays, material, size, seen)
                covered.extend(ids)
                controls += vertices
                meshes += 1
        tokens.take('}')
        if classname != 'worldspawn':
            raise ValueError('Connected section has no worldspawn classname')
        if tokens.peek() is not None:
            raise ValueError('Unexpected trailing MAP content or extra entity')
        if next(patches, None) is not None:
            raise ValueError('Expected connected meshes are missing from section')
    return dict(schema=_SECTION_SCHEMA, status='verified', reopened=True,
                file=str(Path(path)), sha256=digest.hexdigest(), patches=meshes,
                source_snapshot_token=id(result),
                vertices=controls, source_triangles=len(covered), source_triangle_ids=covered,
                material=material, texture_size=list(size),
                checks=['whole_file_mesh_count', 'explicit_rows', 'directed_cell_source_ids',
                        'source_group', 'exact_positions', 'exact_pixel_uv', 'exact_rgba',
                        'finite_lightmap', 'unique_section_coverage'])


def verify_connected_coverage(result, section_reports, exported_fallback_triangle_ids):
    """Check exactly-once combined coverage for ONE local source-surface result.

    Pass reports from verify_connected_section and the IDs actually exported
    through the separately verified legacy fallback. A declared fallback list
    must equal result.fallback, without duplicates. This validates accounting,
    not the fallback meshes. Reports must come from this same live result
    (source_snapshot_token is process-local). Reverify files after recreating
    a result; a saved report alone is not a durable source-identity proof.
    Do not pass global IDs or mix different results.
    """
    count = len(result.triangles)
    expected_fallback = set()
    for item in result.fallback:
        i = _source_id(item.triangle_id, count, 'Expected fallback triangle ID')
        if i in expected_fallback:
            raise ValueError('Source fallback contains duplicate IDs')
        expected_fallback.add(i)
    # Byte counters avoid million-entry Python int dictionaries. Duplicates
    # are rejected before increment, so these counters cannot wrap at 256.
    seen = np.zeros(count, dtype=np.uint8)
    sections = connected = fallback = 0
    for report in section_reports:
        if (report.get('schema') != _SECTION_SCHEMA or report.get('status') != 'verified'
                or report.get('reopened') is not True):
            raise ValueError('Coverage requires verified reopened connected-section reports')
        if report.get('source_snapshot_token') != id(result):
            raise ValueError('Section report belongs to a different live source result')
        ids = report['source_triangle_ids']
        if report.get('source_triangles') != len(ids):
            raise ValueError('Section report source count differs')
        for value in ids:
            i = _source_id(value, count, 'Section source triangle ID')
            if i in expected_fallback:
                raise ValueError('Connected section claims a fallback source triangle')
            if seen[i]:
                raise ValueError('Source triangle emitted multiple times across sections')
            seen[i] = 1
            connected += 1
        sections += 1
    for value in exported_fallback_triangle_ids:
        i = _source_id(value, count, 'Exported fallback triangle ID')
        if i not in expected_fallback:
            raise ValueError('Exported fallback ID is not a source fallback')
        if seen[i]:
            raise ValueError('Source fallback triangle exported multiple times')
        seen[i] = 1
        fallback += 1
    if fallback != len(expected_fallback) or not np.all(seen):
        raise ValueError('Combined connected/fallback source coverage is incomplete')
    return dict(status='verified', source_triangles=count, connected_triangles=connected,
                fallback_triangles=fallback, connected_sections=sections,
                exactly_once=True, fallback_geometry_verified=False)
