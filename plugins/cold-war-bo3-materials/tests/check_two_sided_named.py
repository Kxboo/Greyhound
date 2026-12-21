"""2026-12-08 (Gas Station corrugated sheet uk_siding_metal_corrugated_01_2sided invisible from behind): lit_plus has a two-sided twin
(lit_nocull_plus: same slots; only the minor 'no_vertex_alpha' feature differs), and a material Cold War NAMES two-sided is written two-sided
even when the techset flag reads 'culled'."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cwbo3 import convert          # noqa: E402


def test_twin():
    assert convert.nocull_twin('lit_plus') == 'lit_nocull_plus'
    assert convert.nocull_twin('lit_nocull_plus') == 'lit_nocull_plus'


def test_name_rule():
    for n, want in (('mc/uk_siding_metal_corrugated_01_2sided', True), ('mc/mtl_blazer_01_a_double_sided_clothanim', True),
                    ('mc/uk_siding_metal_corrugated_01', False), ('mc/mtl_sided_2', False)):
        assert convert.named_two_sided({'name': n}) == want, n
    q = convert.two_sided(dict(bo3_techset='lit_plus', status='exact', slots={}, notes=[], flags=[]),
                          {'name': 'mc/uk_siding_metal_corrugated_01_2sided', 'techset': 'd71dc39f33f8e18'})
    assert q['bo3_techset'] == 'lit_nocull_plus' and q['two_sided'] == 'written', q
    q = convert.two_sided(dict(bo3_techset='lit_plus', status='exact', slots={}, notes=[], flags=[]),
                          {'name': 'mc/uk_siding_metal_corrugated_01', 'techset': '81ec03271de722e'})
    assert q['bo3_techset'] == 'lit_plus', q


if __name__ == '__main__':
    test_twin(); test_name_rule()
    print('two-sided by name + lit_plus twin: ok')
