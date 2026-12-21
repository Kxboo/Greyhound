"""Baseline solids may retain only measured BO4 render-only contents modifiers."""
import copy
import json
from pathlib import Path
import sys

import pytest

TOOLS = Path(__file__).resolve().parents[3]/'tools'
sys.path.insert(0, str(TOOLS))
import tool_bootstrap
tool_bootstrap.activate(TOOLS/'tool_bootstrap.py')
from assign_bo4_bo3_types import Types, CLIP_NAMES

REFERENCE = json.loads((TOOLS/'black_ops_3/reference/bo3_reference.json').read_text())


def make_types(modifications=None):
    # Minimal artificial declaration capture; no game assets or local paths.
    bits = {'bulletClip': 0x80, 'missileClip': 0x2000, 'aiSightClip': 0x1000}
    spare = iter((2, 4, 8, 0x40, 0x100, 0x200, 0x400))
    bits.update({n: next(spare) for n in sorted(CLIP_NAMES-bits.keys())})
    declarations = {name: (0, 0, bit, 0) for name, bit in bits.items()}
    declarations.update(detail=(0, 0, 0x08000000, 0), depthPrime=(0, 0, 0x00100000, 0),
        water=(1, 0x01400000, 0x20, 0), glass=(1, 0x00900000, 0x10, 0),
        nonSolid=(1, 0x4000, 0, 0))
    for name, value in (modifications or {}).items():
        if value is None:
            declarations.pop(name)
        else:
            declarations[name] = value
    rows = [dict(name=name, **{f'field_{offset}': hex(v) for offset, v in zip((8, 12, 16, 20), values)})
            for name, values in declarations.items()]
    return Types({'named_flag_candidates': [{'rows': rows}]}, REFERENCE)


@pytest.mark.parametrize('contents,names', [
    (1, []), (0x08000001, ['detail']), (0x00100001, ['depthPrime']),
    (0x08100001, ['depthPrime', 'detail']),
])
def test_only_proven_modifier_combinations_preserve_baseline(contents, names):
    types = make_types()
    original = copy.deepcopy(types.choose(contents, [0]))
    row = types.choose_editable(contents, [0])
    assert row['material'] == 'caulk_shadow'
    assert row['role'] == 'baseline_solids' and row['status'] == 'BASELINE_SOLID_ONLY'
    assert row['contents_raw'] == hex(contents)
    assert row['baseline_contents_bit'] == '0x1'
    assert row['baseline_render_modifiers'] == names
    assert row['baseline_modifier_mask'] == hex(contents & ~1)
    assert row['original_visual_required'] and not row['visual_required']
    assert row['source_collision_properties'] == []
    assert row['added_collision_properties'] == row['omitted_collision_properties'] == []
    assert types.choose(contents, [0]) == original  # Raw mode/cache unchanged.


@pytest.mark.parametrize('contents,surfaces', [
    (0, [0]), (0x08000000, [0]), (0x00100000, [0]), (0x08100000, [0]),
    (0x08000020, [0x01400000]),  # The actual IX water omission has no solid bit.
    (0x08000021, [0x01400000]), (0x08000011, [0x00900000]),
    (0x08100081, [0]),  # Bullet clip semantics must retain their existing assignment.
    (0x08001001, [0]), (0x10100801, [0]),  # Older IX repair also had these; not allowlisted.
    (0x48000001, [0]), (0x08200001, [0]), (0x08000001, [0x4000]),
])
def test_water_glass_clips_unknown_and_nonsolid_are_not_promoted(contents, surfaces):
    types = make_types()
    original = copy.deepcopy(types.choose(contents, surfaces))
    assert types.choose_editable(contents, surfaces) == original
    assert original['status'] != 'BASELINE_SOLID_ONLY'


@pytest.mark.parametrize('name,contents', [('detail', 0x08000001), ('depthPrime', 0x00100001)])
@pytest.mark.parametrize('change', ['missing', 'mask', 'surface', 'clear', 'other'])
def test_modifier_requires_the_complete_measured_declaration(name, contents, change):
    bit = contents & ~1
    values = dict(missing=None, mask=(0, 0, bit << 1, 0), surface=(0, 0x80, bit, 0),
                  clear=(1, 0, bit, 0), other=(0, 0, bit, 1))
    types = make_types({name: values[change]})
    assert types.choose_editable(contents, [0]) == types.choose(contents, [0])


def test_semantic_alias_cannot_hide_behind_a_render_modifier():
    types = make_types({'unprovenCollisionMeaning': (0, 0, 0x08000000, 0)})
    assert types.choose_editable(0x08000001, [0]) == types.choose(0x08000001, [0])
