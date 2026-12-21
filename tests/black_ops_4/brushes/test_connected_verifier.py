"""Reopened MAP controls and topology, including malicious/partial outputs."""
from copy import copy
import hashlib
from pathlib import Path
from types import SimpleNamespace
import sys

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'tools/black_ops_4/brushes'))
from bo4_connected_verifier import verify_connected_section, verify_connected_coverage


# Hand-authored fixture: no renderer or builder is used to construct this MAP.
MESH = '''{
mesh
{
contents nonColliding;
toolFlags;
source/wall
lightmap_gray
2 3 16 8
(
v 0 0 0 c 1 2 3 4 t -256 64 0 0
v 1 0 .25 c 5 6 7 8 t 128 64 1 0
v 2 0 1 c 9 10 11 12 t 384 64 2 0
)
(
v 0 1 .5 c 13 14 15 16 t -256 320 0 1
v 1 1 .75 c 17 18 19 20 t 128 320 1 1
v 2 1 2 c 21 22 23 24 t 384 320 2 1
)
}
}
'''


def source():
    xyz = np.array([[0, 0, 0], [1, 0, .25], [2, 0, 1],
                    [0, 1, .5], [1, 1, .75], [2, 1, 2],
                    [10, 0, 0], [11, 0, 0], [10, 1, 0.]])
    uv = np.array([[-.25, .125], [.125, .125], [.375, .125],
                   [-.25, .625], [.125, .625], [.375, .625], [0, 0], [1, 0], [0, 1]])
    rgba = np.arange(1, 37, dtype=np.uint8).reshape(-1, 4)
    tri = np.array([[3, 1, 0], [3, 4, 1], [4, 2, 1], [4, 5, 2], [6, 7, 8]])
    patch = SimpleNamespace(vertex_ids=((0, 1, 2), (3, 4, 5)), triangle_ids=(0, 1, 2, 3), group=0)
    result = SimpleNamespace(positions=xyz, uv=uv, colors=rgba, triangles=tri,
                             groups=(0,) * 5, patches=(patch,),
                             fallback=(SimpleNamespace(triangle_id=4),))
    return result, patch


def save(tmp_path, meshes=MESH, *, name='connected.map'):
    path = tmp_path / name
    path.write_text('iwmap 4\n"000_Global" flags active\n{\n"classname" "worldspawn"\n'
                    + meshes + '}\n', encoding='utf-8')
    return path


def verify(path, result, patches):
    return verify_connected_section(path, result, patches, 'source/wall', [1024, 512])


def test_literal_curved_multicell_map_and_combined_fallback_accounting(tmp_path):
    result, patch = source()
    # Deliberately prohibit reliance on the in-memory algorithm's audit.
    result.audit = lambda: pytest.fail('Readback verifier must not call result.audit')
    path = save(tmp_path)
    report = verify(path, result, [patch])
    assert report['reopened'] and report['status'] == 'verified'
    assert report['sha256'] == hashlib.sha256(path.read_bytes()).hexdigest()
    assert report['patches'] == 1 and report['vertices'] == 6
    assert report['source_triangle_ids'] == [0, 1, 2, 3]
    summary = verify_connected_coverage(result, [report], [4])
    assert summary == dict(status='verified', source_triangles=5, connected_triangles=4,
                           fallback_triangles=1, connected_sections=1,
                           exactly_once=True, fallback_geometry_verified=False)


@pytest.mark.parametrize('before,after,reason', [
    ('v 1 0 .25', 'v 1.0000000000000002 0 .25', 'position'),
    ('t 128 64', 't 128.00000000000003 64', 'UV'),
    ('c 1 2 3 4', 'c 1 2 3 5', 'RGBA'),
    ('c 1 2 3 4', 'c 1 2 3 256', 'RGBA'),
    ('source/wall', 'source/other', 'Unexpected MAP token'),
    ('2 3 16 8', '3 2 16 8', 'dimensions'),
    ('2 3 16 8', '2 3 8 8', 'dimensions'),
    ('contents nonColliding;', 'contents solid;', 'Unexpected MAP token'),
    ('toolFlags;', 'toolFlags smoothing;', 'Unexpected MAP token'),
    ('lightmap_gray', 'lightmap_other', 'Unexpected MAP token'),
    ('v 1 0 .25', 'v nan 0 .25', 'number'),
    ('v 1 0 .25', 'v 1e999 0 .25', 'Nonfinite'),
    ('t 128 64 1 0', 't 128 64 nan 0', 'number'),
    ('c 1 2 3 4', 'c 1.0 2 3 4', 'integer'),
])
def test_corrupted_serialized_controls_and_headers_fail(tmp_path, before, after, reason):
    result, patch = source()
    with pytest.raises(ValueError, match=reason):
        verify(save(tmp_path, MESH.replace(before, after, 1)), result, [patch])


def test_source_cyclic_order_is_accepted_but_reversal_is_rejected(tmp_path):
    result, patch = source()
    result.triangles = np.roll(result.triangles, 1, axis=1)
    path = save(tmp_path)
    verify(path, result, [patch])
    result.triangles = result.triangles[:, ::-1]
    with pytest.raises(ValueError, match='directed source indices'):
        verify(path, result, [patch])


def test_wrong_cell_triangle_ids_fail_even_if_coverage_and_geometry_match(tmp_path):
    result, patch = source()
    patch.triangle_ids = (1, 0, 2, 3)
    with pytest.raises(ValueError, match='directed source indices'):
        verify(save(tmp_path), result, [patch])


def test_opposite_cell_diagonal_is_rejected_on_curved_source(tmp_path):
    result, patch = source()
    result.triangles[:2] = [(3, 4, 0), (0, 4, 1)]
    with pytest.raises(ValueError, match='directed source indices'):
        verify(save(tmp_path), result, [patch])


def test_changed_source_rows_cannot_relabel_saved_controls(tmp_path):
    result, patch = source()
    patch.vertex_ids = ((0, 2, 1), (3, 5, 4))
    with pytest.raises(ValueError, match='position'):
        verify(save(tmp_path), result, [patch])


def test_actual_row_order_and_row_boundaries_are_checked(tmp_path):
    result, patch = source()
    lines = MESH.splitlines()
    start = lines.index('v 0 0 0 c 1 2 3 4 t -256 64 0 0')
    lines[start], lines[start + 1] = lines[start + 1], lines[start]
    with pytest.raises(ValueError, match='position'):
        verify(save(tmp_path, '\n'.join(lines)), result, [patch])
    # Same controls and count, but two per first row and four per second.
    broken = MESH.replace('v 2 0 1 c 9 10 11 12 t 384 64 2 0\n)\n(\n',
                          ')\n(\nv 2 0 1 c 9 10 11 12 t 384 64 2 0\n')
    with pytest.raises(ValueError, match='Unexpected MAP token'):
        verify(save(tmp_path, broken), result, [patch])


@pytest.mark.parametrize('mutate', [
    lambda text: text + MESH,
    lambda text: text + '{\ncurve\n{\n}\n}\n',
    lambda text: text + '{\n( 0 0 0 )\n}\n',
    lambda text: text.replace('v 2 1 2 c 21 22 23 24 t 384 320 2 1\n', ''),
    lambda text: text.replace('v 2 1 2 c 21 22 23 24 t 384 320 2 1\n',
                              'v 2 1 2 c 21 22 23 24 t 384 320 2 1\n' * 2),
    lambda text: text[:-3],
])
def test_extra_geometry_missing_controls_and_truncation_fail(tmp_path, mutate):
    result, patch = source()
    with pytest.raises(ValueError):
        verify(save(tmp_path, mutate(MESH)), result, [patch])


def test_whole_file_no_extra_entities_trailing_tokens_or_wrong_worldspawn(tmp_path):
    result, patch = source()
    for tail in ['{ "classname" "worldspawn" }', 'mesh', '}', '"mesh"']:
        path = save(tmp_path)
        path.write_text(path.read_text() + tail)
        with pytest.raises(ValueError, match='trailing'):
            verify(path, result, [patch])
    for old, new in [('"worldspawn"', '"misc_model"'), ('"classname" "worldspawn"', '')]:
        path = save(tmp_path)
        path.write_text(path.read_text().replace(old, new))
        with pytest.raises(ValueError, match='worldspawn'):
            verify(path, result, [patch])


def test_comments_strings_bom_crlf_whitespace_and_exponents(tmp_path):
    result, patch = source()
    path = save(tmp_path)
    text = path.read_text().replace('contents', '/* mesh { v forged } */ contents')
    text = text.replace('"classname" "worldspawn"',
                        '"classname" "worldspawn"\n"note" "mesh { v bogus }"\n'
                        '// source surface 123, triangles 999999 fake\n'
                        '/* multiline\nmesh {}\n*/')
    text = text.replace('v 1 0 .25', 'v +1e0 0 2.5e-1')
    path.write_bytes(b'\xef\xbb\xbf' + text.replace('\n', '\r\n').encode())
    report = verify(path, result, (p for p in [patch]))
    assert report['sha256'] == hashlib.sha256(path.read_bytes()).hexdigest()
    assert report['patches'] == 1


@pytest.mark.parametrize('tail', ['/* unfinished', '"unfinished', '*/'])
def test_unterminated_comments_strings_and_comment_terminators_fail(tmp_path, tail):
    result, patch = source()
    path = save(tmp_path)
    path.write_text(path.read_text() + tail)
    with pytest.raises(ValueError):
        verify(path, result, [patch])


def test_missing_file_and_file_modified_after_first_success(tmp_path):
    result, patch = source()
    path = save(tmp_path)
    verify(path, result, [patch])
    path.write_text(path.read_text().replace('t 384 320', 't 385 320'))
    with pytest.raises(ValueError, match='UV'):
        verify(path, result, [patch])
    path.unlink()
    with pytest.raises(FileNotFoundError):
        verify(path, result, [patch])


def test_expected_meshes_missing_and_duplicate_expected_source_ids_fail(tmp_path):
    result, patch = source()
    with pytest.raises(ValueError, match='missing'):
        verify(save(tmp_path, ''), result, [patch])
    with pytest.raises(ValueError, match='multiple times'):
        verify(save(tmp_path, MESH * 2), result, [patch, patch])


@pytest.mark.parametrize('field,value', [
    ('vertex_ids', ((0, 1), (3, 4, 5))),
    ('vertex_ids', ((0, 1, 2), (3, 4, 4))),
    ('vertex_ids', ((0, 1, 2), (3, 4, 99))),
    ('triangle_ids', (0, 1, 2)),
    ('triangle_ids', (0, 1, 2, 99)),
    ('triangle_ids', (False, 1, 2, 3)),
    ('group', 7),
])
def test_invalid_expected_controls_ids_and_group_fail(tmp_path, field, value):
    result, patch = source()
    setattr(patch, field, value)
    with pytest.raises(ValueError):
        verify(save(tmp_path), result, [patch])


def test_combined_coverage_detects_missing_duplicate_and_wrong_fallback_ids(tmp_path):
    result, patch = source()
    report = verify(save(tmp_path), result, [patch])
    for reports, fallback in [([], [4]), ([report], []), ([report, report], [4]),
                              ([report], [4, 4]), ([report], [0]), ([report], [99])]:
        with pytest.raises(ValueError):
            verify_connected_coverage(result, reports, fallback)
    other, _ = source()
    with pytest.raises(ValueError, match='different live source'):
        verify_connected_coverage(other, [report], [4])
    for change in [dict(status='failed'), dict(reopened=False), dict(source_triangles=999),
                   dict(source_triangle_ids=[0, 1, 2, 4])]:
        broken = dict(report, **change)
        with pytest.raises(ValueError):
            verify_connected_coverage(result, [broken], [4])


def test_empty_section_and_fallback_only_result(tmp_path):
    result, _ = source()
    result.fallback = tuple(SimpleNamespace(triangle_id=i) for i in range(5))
    report = verify(save(tmp_path, ''), result, [])
    assert report['source_triangles'] == 0
    assert verify_connected_coverage(result, [report], range(5))['exactly_once']
    result, _ = source()
    result.triangles = np.empty((0, 3), dtype=np.int64)
    result.groups = result.fallback = ()
    report = verify(save(tmp_path, ''), result, [])
    assert verify_connected_coverage(result, [report], [])['source_triangles'] == 0


@pytest.mark.parametrize('material,size', [
    ('bad\nmesh', [1024, 512]), ('source/wall', [0, 512]),
    ('source/wall', [1024, float('nan')]), ('source/wall', [1024]),
])
def test_invalid_expected_material_and_dimensions_fail(tmp_path, material, size):
    result, patch = source()
    with pytest.raises(ValueError):
        verify_connected_section(save(tmp_path), result, [patch], material, size)


def test_invalid_source_arrays_and_nonfinite_used_controls_fail(tmp_path):
    for field, value in [('positions', np.zeros((9, 2))), ('colors', np.zeros((9, 3))),
                         ('triangles', np.zeros((5, 3), dtype=float))]:
        result, patch = source()
        setattr(result, field, value)
        with pytest.raises(ValueError, match='source snapshot'):
            verify(save(tmp_path), result, [patch])
    result, patch = source()
    result.uv[0, 0] = float('inf')
    with pytest.raises(ValueError, match='Nonfinite source'):
        verify(save(tmp_path), result, [patch])


def test_real_builder_writer_translation_and_multiple_files(tmp_path):
    from bo4_connected_surfaces import build_connected_surfaces, render_connected_patch
    result, _ = source()
    translation = np.array([1024.25, -512.5, 96.125])
    built = build_connected_surfaces(result.positions + translation, result.uv,
                                     result.triangles, colors=result.colors, max_dimension=2)
    reports = []
    assert len(built.patches) == 2
    for i, patch in enumerate(built.patches):
        text = render_connected_patch(built, patch, 'source/wall', [1024, 512])
        reports.append(verify(save(tmp_path, text, name=f'section_{i}.map'), built, [patch]))
    summary = verify_connected_coverage(built, reports, [f.triangle_id for f in built.fallback])
    assert summary['connected_sections'] == 2 and summary['source_triangles'] == 5
    # The input snapshots already include translation; it is never added twice.
    untranslated = copy(built)
    object.__setattr__(untranslated, 'positions', result.positions)
    with pytest.raises(ValueError, match='position'):
        verify(tmp_path / 'section_0.map', untranslated, [built.patches[0]])
