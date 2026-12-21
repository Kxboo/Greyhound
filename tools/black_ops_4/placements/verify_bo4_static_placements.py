"""Cross-check published static rows against the retained native BO4 records."""
import math
from pathlib import Path
import struct

from bo4_additional_placements import matrix, model_file_stem


def verify_static_rows(folder, evidence, summary, rows):
    folder = Path(folder).resolve()
    count = evidence['instance_count']

    def require(condition, reason):
        if not condition:
            raise ValueError('Static placement evidence: ' + reason)

    require(evidence.get('schema') == 'greyhound-bo4-model-placement-capture-v1'
            and evidence.get('readback_unchanged') is True, 'capture is not verified')
    require(summary.get('transform_references_bijective') is True
            and summary.get('reverse_reference_indices_match') is True, 'producer reference checks missing')
    require(isinstance(count, int) and 0 < count <= 500000 and len(rows) == count, 'invalid count')
    require(evidence['reference_stride'] == 56 and evidence['transform_stride'] == 64, 'unsupported layout')

    def blob(name, size=None):
        path = (folder/name).resolve()
        require(path.is_relative_to(folder), 'path escapes capture')
        length = path.stat().st_size
        require(length <= 64 << 20 and (size is None or length == size), 'invalid binary size')
        data = path.read_bytes()
        require(len(data) == length, 'binary changed while reading')
        return data

    def u64(data, offset=0):
        return struct.unpack_from('<Q', data, offset)[0]

    header = blob('gfxworld_header.bin', 6832)
    references = blob(evidence['reference_file'], count*56)
    transforms = blob(evidence['transform_file'], count*64)
    model_headers = blob('model_headers.bin')
    transform_base = int(evidence['transform_pointer'], 0)
    require(u64(header) & ((1 << 60)-1) == int(evidence['map_hash'], 0), 'map identity mismatch')
    require(struct.unpack_from('<I', header, 0x1BC)[0] == count
            and u64(header, 0x400) == int(evidence['reference_pointer'], 0)
            and u64(header, 0x408) == transform_base, 'root descriptors mismatch')
    models = {}
    for model in evidence['models']:
        address = int(model['pointer'], 0)
        offset, size = model['header_offset'], model['header_bytes']
        require(address not in models and size >= 8 and 0 <= offset <= len(model_headers)-size,
                'invalid model header range or repeated identity')
        require(u64(model_headers, offset) & ((1 << 60)-1) == int(model['hash'], 0), 'model hash mismatch')
        models[address] = model
    require({r.get('RecordSlot') for r in rows} == set(range(count)), 'record slots are not bijective')
    require({r.get('TransformSlot') for r in rows} == set(range(count)), 'transform slots are not bijective')

    max_rotation_error = 0.
    for row in rows:
        record, target = row['RecordSlot'], row['TransformSlot']
        ref_offset, offset = record*56, target*64
        require(u64(references, ref_offset+24) == transform_base+offset, 'reference selects another transform')
        back = struct.unpack_from('<I', transforms, offset+56)[0]
        require(back & 0x7fffffff == record, 'reverse reference mismatch')
        model = models.get(u64(references, ref_offset))
        require(model is not None and int(row['ModelHash'], 0) == int(model['hash'], 0), 'row model identity mismatch')
        source = model['name'] or f"xmodel_{int(model['hash'], 0):x}"
        require(row.get('SourceName') == source and row['Name'] in
                (model_file_stem(source), model_file_stem(source, legacy_spline=True)),
                'row model name mismatch')
        values = struct.unpack_from('<16f', transforms, offset)
        require(all(math.isfinite(v) for v in values[:14]), 'nonfinite source transform')
        norm = sum(v*v for v in values[:4])
        require(abs(norm-1) <= .001 and 0 < values[7] <= 1000, 'invalid source rotation or scale')
        for name, expected, axes in (
                ('Position', values[4:7], 'XYZ'), ('RotationQuaternion', values[:4], 'XYZW'),
                ('ModelScale', [values[7]]*3, 'XYZ'), ('BoundsMin', values[8:11], 'XYZ'),
                ('BoundsMax', values[11:14], 'XYZ')):
            require([row[name][axis] for axis in axes] == list(expected), name+' differs from captured bytes')
        # Compare rotations, allowing equivalent Euler representations at poles.
        x, y, z = (math.radians(row['RotationDegrees'][axis])/2 for axis in 'XYZ')
        cx, cy, cz, sx, sy, sz = math.cos(x), math.cos(y), math.cos(z), math.sin(x), math.sin(y), math.sin(z)
        actual = matrix([sx*cy*cz-cx*sy*sz, cx*sy*cz+sx*cy*sz,
                         cx*cy*sz-sx*sy*cz, cx*cy*cz+sx*sy*sz])
        expected = matrix([v/math.sqrt(norm) for v in values[:4]])
        errors = [abs(a-b) for ra, rb in zip(actual, expected) for a, b in zip(ra, rb)]
        # Native Euler conversion snaps pitch to 90 degrees when |sin(pitch)|
        # exceeds 1-1e-14. Its resulting matrix error is bounded by ~1.42e-7.
        # Keep the original quaternion exact and allow that documented pole rule.
        require(all(math.isfinite(e) and e <= 2e-7 for e in errors), 'Euler rotation differs from source quaternion')
        max_rotation_error = max(max_rotation_error, max(errors))
        spline = struct.unpack_from('<H', references, ref_offset+0x2E)[0]
        require(row['SplineInstanceIndex'] == (None if spline == 0xffff else spline)
                and row['RequiresSplineDeformation'] is (spline != 0xffff), 'spline identity mismatch')
    return dict(records=count, binary_transforms_verified=True, record_transform_bijection_verified=True,
                maximum_rotation_matrix_error=max_rotation_error, rotation_matrix_tolerance=2e-7)
