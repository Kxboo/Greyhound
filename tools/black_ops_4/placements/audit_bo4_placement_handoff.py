"""Read-only comparison of native static placements with a saved map handoff."""
from __future__ import annotations

import sys as _tool_sys
from pathlib import Path as _ToolPath
TOOLS_ROOT = next(p for p in _ToolPath(__file__).resolve().parents if (p / 'tool_bootstrap.py').is_file())
_tool_sys.path.insert(0, str(TOOLS_ROOT))
import tool_bootstrap as _tool_bootstrap
_tool_bootstrap.activate(__file__)

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
from publish_bo4_editable_workflow import load, model_values, save, sort_rows


def identity(row):
    # Compare exact decoded transforms, independent of handoff asset renaming.
    rotation = row.get('RotationQuaternion')
    if rotation is not None:
        angles = tuple(rotation[k] for k in 'XYZW')
    else:
        angles = tuple(row['RotationDegrees'][k] for k in 'XYZ')
    return (int(row['ModelHash'], 0), tuple(row['Position'][k] for k in 'XYZ'), angles,
            tuple(row['ModelScale'][k] for k in 'XYZ'), row.get('SplineInstanceIndex'))


def audit(source, reference):
    source, reference = Path(source), Path(reference)
    rows, saved = load(source), load(reference)
    groups = sort_rows(rows)
    expected = Counter(identity(r) for r in rows)
    actual = Counter(identity(r) for r in saved)
    missing, additional = expected-actual, actual-expected
    max_error = 0.
    for row in groups['static_models']:
        output = model_values(row)
        values = [row['Position'][k] for k in 'XYZ']
        values += [row['RotationDegrees'][k] for k in 'YZX'] + [row['ModelScale']['X']]
        decoded = [float(x) for key in ('origin', 'angles', 'modelscale') for x in output[key].split()]
        max_error = max(max_error, max(abs(a-b) for a, b in zip(values, decoded)))
    counts = {k:len(v) for k,v in groups.items()}
    result = dict(schema='greyhound-bo4-saved-placement-comparison-v1',
        source=str(source), reference=str(reference),
        source_sha256=hashlib.sha256(source.read_bytes()).hexdigest(),
        reference_sha256=hashlib.sha256(reference.read_bytes()).hexdigest(),
        status='matched' if not missing and not counts['review_models'] else 'needs_review',
        source_instances=len(rows), reference_instances=len(saved), counts=counts,
        source_classes=dict(Counter(r.get('PlacementSource','unknown') for r in rows)),
        reference_classes=dict(Counter(r.get('PlacementSource','unknown') for r in saved)),
        missing_source_instances_in_reference=sum(missing.values()),
        additional_reference_instances=sum(additional.values()),
        exact_transform_multiset_subset=not bool(missing),
        maximum_fixed_decimal_error=max_error,
        source_accounting_verified=sum(counts.values())==len(rows),
        scope='Saved native gfxworld transforms compared by model hash, quaternion, position, scale and spline index; duplicate instances retained.',
        limits=['Additional instanced/dynamic sources require their own capture verification.',
                'Does not validate model meshes, source naming, shader parity, Radiant or BO3 compilation.'])
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', required=True, type=Path)
    parser.add_argument('--reference', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    if args.output.resolve() in (args.source.resolve(), args.reference.resolve()):
        parser.error('Report must not replace a source file')
    result = audit(args.source,args.reference)
    save(args.output,result)
    print(json.dumps({k:result[k] for k in ('status','source_instances','counts','additional_reference_instances','maximum_fixed_decimal_error')}))
    return 0 if result['status']=='matched' else 1


if __name__ == '__main__':
    raise SystemExit(main())
