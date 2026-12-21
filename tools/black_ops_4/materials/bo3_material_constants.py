"""Plan candidate BO4 constants for an existing BO3 material, without writing it.

plan_constants(material, target_fields, bo3_root) returns JSON-compatible data.
``target_fields`` is the effective GDT (including defaults), not a shader choice.
Differences from those values are proposed corrections; conflicting *source*
representations are rejected. The caller owns authored-field overrides/staging.

Only the checked-in target catalogue is executable. Its complete include closure
and expression locations are checked against the installation on every call.
No shader expressions are evaluated, inferred from names, or downloaded. This
proves a target parameter/field relationship, never BO4/BO3 shader equivalence.
"""
from __future__ import annotations

import copy
import hashlib
import json
import math
from pathlib import Path
import re


RULES_PATH = Path(__file__).with_name('bo3_constant_rules.json')
ENCODING = 'native_linear_float_no_srgb_conversion'
CONFIDENCE = 'native_named_constant_bindings'
MAX_FILE_BYTES = 2 * 1024 * 1024


def _read(path):
    with path.open('rb') as stream:
        data = stream.read(MAX_FILE_BYTES + 1)
    if len(data) > MAX_FILE_BYTES:
        raise ValueError('Evidence exceeds bounded intake: ' + str(path))
    return data


def _signature(path):
    info = path.stat()
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def _catalogue():
    data = _read(RULES_PATH)
    doc = json.loads(data.decode('utf-8-sig'))
    if (doc.get('schema') != 'greyhound-bo4-bo3-constant-rules' or
            doc.get('version') != 1 or doc.get('status') != 'candidate'):
        raise ValueError('Unsupported constant rule catalogue')
    return doc, {'path': str(RULES_PATH.resolve()),
                 'sha256': hashlib.sha256(data).hexdigest(), 'line': 1,
                 'role': 'candidate_target_rule_catalogue'}


def _safe_path(root, relative):
    if (not isinstance(relative, str) or ':' in relative or '\\' in relative or
            relative.startswith('/') or '..' in relative.split('/')):
        raise ValueError('Unsafe target evidence path')
    path = (root / relative).resolve()
    if not path.is_relative_to(root):
        raise ValueError('Target evidence escapes the installation')
    return path


def _validate_target(doc, target, root, read_verified=None):
    """Hash the whole approved closure, including files that could override rules."""
    root = Path(root).resolve()
    records, texts = {}, {}
    if target['root'] not in target['files']:
        raise ValueError('Target root missing from evidence closure')
    for relative in target['files']:
        path = _safe_path(root, relative)
        if read_verified is None:
            before = _signature(path)
            data = _read(path)
            sha = hashlib.sha256(data).hexdigest()
            if before != _signature(path):
                raise ValueError('Target changed while reading: ' + str(path))
        else:
            data, sha = read_verified(path)
        if sha != doc['files'][relative]['sha256']:
            raise ValueError('Target evidence changed; re-trace before use: ' + str(path))
        texts[relative] = data.decode('utf-8-sig').splitlines()
        records[relative] = {'path': str(path), 'sha256': sha, 'line': 1,
                             'role': 'validated_target_dependency'}

    def evidence(ref):
        lines = texts[ref['file']]
        line = ref['line']
        if type(line) is not int or not 1 <= line <= len(lines):
            raise ValueError('Invalid evidence line')
        if lines[line - 1].strip() != ref['expression']:
            raise ValueError('Target expression differs from traced rule')
        return dict(records[ref['file']], line=line, expression=ref['expression'],
                    role='target_parameter_expression')

    # This is validation of explicit rules, not discovery or a generic evaluator.
    source_names = set()
    for rule_id in target['rules']:
        rule = doc['rules'][rule_id]
        name = rule['source_name']
        if name in source_names or rule['target_parameter'] != name:
            raise ValueError('Ambiguous source constant rules')
        source_names.add(name)
        if rule['conversion'] not in ('identity', 'linear_to_srgb'):
            raise ValueError('Unapproved target expression conversion')
        if not rule['outputs']:
            raise ValueError('Empty target rule')
        for output in rule['outputs']:
            field = output['target_field']
            ref = output['evidence']
            evidence(ref)
            declaration = texts[ref['file']][ref['declaration_line'] - 1].strip()
            schema = doc['fields'][field]
            evidence(schema['evidence'])
            if rule['conversion'] == 'linear_to_srgb':
                expected = 'value = "srgb_to_linear( <' + field + '> )"'
                if (declaration != 'Color( "' + name + '" )' or
                        ref['expression'] != expected or schema['width'] != 4 or
                        output['component'] is not None or len(rule['outputs']) != 1 or
                        rule['source_types'] != ['float3', 'float4']):
                    raise ValueError('Unapproved color expression')
                policy = rule.get('alpha_policy', {})
                if (policy.get('existing') != 'preserve' or
                        policy.get('absent') != 'explicit_default' or
                        policy.get('value') != 1 or schema['default'][3] != 1):
                    raise ValueError('Unapproved float3 alpha policy')
            else:
                component = output['component']
                if type(component) is not int or not 0 <= component < 4:
                    raise ValueError('Invalid source component')
                match = re.fullmatch(r'float([1-4])\( "' + re.escape(name) + r'" \)', declaration)
                expected = 'xyzw'[component] + ' = <' + field + '>'
                if (not match or component >= int(match[1]) or
                        ref['expression'] != expected or schema['width'] != 1):
                    raise ValueError('Unapproved scalar component expression')
                allowed = ['float' + match[1]] + (['float'] if match[1] == '1' else [])
                if rule['source_types'] != allowed:
                    raise ValueError('Declared source width differs from target rule')
    return evidence, list(records.values())


def _values(constant, rule):
    if not isinstance(constant, dict) or constant.get('type') not in rule['source_types']:
        raise ValueError('Source type is not an approved actual width')
    kind = constant['type']
    width = 1 if kind == 'float' else int(kind[-1])
    values = constant.get('values')
    if not isinstance(values, (list, tuple)) or len(values) != width:
        raise ValueError('Source values must have the declared width; CSV padding is not data')
    if any(type(v) not in (int, float) for v in values):
        raise ValueError('Source values must be captured numbers')
    values = [float(v) for v in values]
    if not all(math.isfinite(v) for v in values):
        raise ValueError('Nonfinite source constant')
    raw = constant.get('raw_values')
    if raw is not None:
        if not isinstance(raw, (list, tuple)) or not width <= len(raw) <= 4:
            raise ValueError('Raw source width is inconsistent')
        actual = [float(v) for v in raw[:width]]
        if any(not math.isfinite(v) or not math.isclose(v, n, rel_tol=1e-7, abs_tol=1e-9)
               for v, n in zip(actual, values)):
            raise ValueError('Raw and decoded source values conflict')
    return values


def _target_values(value, width):
    if not isinstance(value, str):
        raise ValueError('Effective target constant must be a formatted GDT string')
    values = [float(v) for v in value.split()]
    if len(values) != width or not all(math.isfinite(v) for v in values):
        raise ValueError('Effective target constant has invalid width or nonfinite values')
    return values


def _format(values):
    return ' '.join(format(v, '.9g') if v else '0' for v in values)


def _equal(left, right):
    return len(left) == len(right) and all(
        math.isclose(a, b, rel_tol=1e-7, abs_tol=1e-9) for a, b in zip(left, right))


def _convert(values, rule, output, target_fields, schema):
    field = output['target_field']
    existing = (_target_values(target_fields[field], schema['width'])
                if field in target_fields else None)
    alpha_origin = None
    if rule['conversion'] == 'linear_to_srgb':
        # HDR/out-of-range colors need their own traced rule; never silently clamp.
        if any(v < 0 or v > 1 for v in values):
            raise ValueError('Color outside [0,1] requires a separately traced HDR rule')
        rgb = [12.92*v if v <= 0.0031308 else 1.055*v**(1/2.4)-0.055
               for v in values[:3]]
        if len(values) == 4:
            alpha, alpha_origin = values[3], 'captured_float4'
        elif existing is not None:
            alpha, alpha_origin = existing[3], 'preserved_effective_target_alpha'
        else:
            alpha, alpha_origin = rule['alpha_policy']['value'], 'explicit_target_default_alpha_1'
        if not 0 <= alpha <= 1:
            raise ValueError('Invalid target alpha')
        converted = rgb + [alpha]
    else:
        converted = [values[output['component']]]
        lo, hi = schema['range']
        if not lo <= converted[0] <= hi:
            raise ValueError('Source constant is outside the traced BO3 field range')
    return converted, existing, alpha_origin


def _plan_constants(material, target_fields, bo3_root, context=None):
    """Return a pure candidate plan; ``issues`` contains only blocking failures.

    Lists of unmapped/missing names are strings for the port audit UI. Additional
    detail lives in ``missing_source_controls`` and ``limitations``. Missing
    packed controls are satisfied by captured equivalent scalar representations.
    A conflict rejects every transfer from the affected source vector, so packed
    controls cannot be partially applied. Invalid rules/evidence block all updates.
    """
    result = {'status': 'candidate', 'rendering_verified': False, 'updates': {},
              'transfers': [], 'unmapped_source_constants': [],
              'missing_source_constants': [], 'missing_source_controls': [],
              'issues': [], 'evidence': [], 'limitations': [
                  'Target parameter traces do not establish source/target shader parity.',
                  'Only listed named constants are considered; anonymous controls, UVs, '
                  'texture interpretation and conditional/equation-driven controls are unverified.',
                  'Differences from effective target values are correction proposals; '
                  'the caller owns authored-field preservation and staging.']}

    def issue(code, message, **context):
        result['issues'].append(dict(code=code, message=message, **context))

    if not isinstance(material, dict) or not isinstance(target_fields, dict):
        issue('invalid_input', 'Material and effective target fields must be dictionaries')
        return result
    constants = material.get('constants', {})
    if (not isinstance(constants, dict) or len(constants) > 256 or
            any(not isinstance(k, str) for k in constants)):
        issue('invalid_source_constants', 'Expected at most 256 named constants')
        return result
    result['unmapped_source_constants'] = sorted(constants)
    try:
        doc, catalogue_evidence = context.catalogue() if context else _catalogue()
        target = doc['targets'].get(target_fields.get('materialType'))
        result['evidence'].append(copy.deepcopy(catalogue_evidence))
        if target is None:
            result['limitations'].append('No traced rules for this exact BO3 materialType')
            return result
        if ('materialCategory' in target_fields and
                target_fields['materialCategory'] != target['category']):
            issue('target_category_conflict', 'GDT category differs from the traced target')
            return result
        expression_evidence, dependencies = (context.validate(doc, target) if context
                                             else _validate_target(doc, target, bo3_root))
        result['evidence'].extend(dependencies)
        rules = [doc['rules'][key] for key in target['rules']]
    except (OSError, ValueError, KeyError, TypeError, IndexError) as error:
        issue('target_evidence_unavailable', str(error))
        return result

    present_fields = {o['target_field'] for r in rules if r['source_name'] in constants
                      for o in r['outputs']}
    for rule in rules:
        if rule['source_name'] in constants:
            continue
        missing = [o['target_field'] for o in rule['outputs']
                   if o['target_field'] not in present_fields]
        if missing:
            result['missing_source_constants'].append(rule['source_name'])
            result['missing_source_controls'].append({
                'source_name': rule['source_name'], 'target_fields': missing,
                'reason': 'not_captured; no BO3 defaults inferred as source values'})
    result['missing_source_constants'].sort()
    if not constants:
        return result
    if material.get('constants_encoding') != ENCODING:
        issue('unknown_constants_encoding', 'Require native_linear_float_no_srgb_conversion')
    if material.get('settings_confidence') != CONFIDENCE:
        issue('unproven_settings', 'Require native_named_constant_bindings')
    if result['issues']:
        return result

    proposals, blocked = [], set()
    for rule in rules:
        name = rule['source_name']
        if name not in constants:
            continue
        try:
            values = _values(constants[name], rule)
            if name.startswith('glossRange') and values[0] > values[1]:
                raise ValueError('Inverted gloss range')
            pending = []
            for output in rule['outputs']:
                field = output['target_field']
                schema = doc['fields'][field]
                converted, existing, alpha_origin = _convert(
                    values, rule, output, target_fields, schema)
                evidence = [expression_evidence(output['evidence']),
                            expression_evidence(schema['evidence'])]
                evidence[1]['role'] = 'target_field_dimension_and_default'
                row = {'source_name': name, 'source': copy.deepcopy(constants[name]),
                       'target_field': field, 'target_value': _format(converted),
                       'conversion': rule['conversion'], 'evidence': evidence,
                       'target_parameter': rule['target_parameter'],
                       'source_component': output['component'],
                       'alpha_origin': alpha_origin, 'status': 'candidate',
                       '_values': converted, '_existing': existing}
                pending.append(row)
            proposals.extend(pending)
        except (ValueError, TypeError, OverflowError, IndexError) as error:
            blocked.add(name)
            issue('invalid_constant', str(error), source_name=name)

    by_field = {}
    for proposal in proposals:
        by_field.setdefault(proposal['target_field'], []).append(proposal)
    for field, rows in by_field.items():
        if any(not _equal(rows[0]['_values'], r['_values']) for r in rows[1:]):
            names = sorted({r['source_name'] for r in rows})
            blocked.update(names)
            issue('conflicting_source_constants', 'Source representations disagree',
                  target_field=field, source_names=names)
    mapped = set()
    for row in proposals:
        if row['source_name'] in blocked:
            continue
        values, existing = row.pop('_values'), row.pop('_existing')
        if existing is None or not _equal(values, existing):
            result['updates'][row['target_field']] = row['target_value']
        result['transfers'].append(row)
        mapped.add(row['source_name'])
    result['unmapped_source_constants'] = sorted(set(constants) - mapped)
    return result


def plan_constants(material, target_fields, bo3_root):
    """Deterministic single-call API; no persistent validation cache or writes.

    Returns updates, transfers, unmapped_source_constants, missing_source_constants,
    issues and evidence. Only blocking conditions enter issues; missing captures
    and parity/UV limitations have separate fields. See the module contract.
    """
    return _plan_constants(material, target_fields, bo3_root)


class ConstantPlanner:
    """Reusable bounded batch validator, callable with the same three arguments.

    Shared files are read/hashed once per signature and rules once per target.
    Signatures (device, inode, size, nanosecond mtime/ctime) are checked before reuse
    and again before returning. Changes invalidate validation; changed bytes must
    still match the approved catalogue. Discard this object at the batch boundary.
    This detects ordinary edits, not hostile edits that forge all stat metadata.
    The instance is deliberately not a process-global cache and is not thread safe.
    """

    def __init__(self, bo3_root):
        self.root = Path(bo3_root).resolve()
        self._document = None
        self._catalogue_signature = None
        self._files = {}
        self._targets = {}
        self._used_snapshot = None

    def catalogue(self):
        signature = _signature(RULES_PATH)
        if self._document is None or signature != self._catalogue_signature:
            self._document = _catalogue()
            if _signature(RULES_PATH) != signature:
                self._document = None
                raise ValueError('Rule catalogue changed while reading')
            self._catalogue_signature = signature
            self._files.clear()
            self._targets.clear()
        return self._document

    def _read_verified(self, path):
        signature = _signature(path)
        cached = self._files.get(path)
        if cached is None or cached[0] != signature:
            data = _read(path)
            sha = hashlib.sha256(data).hexdigest()
            if _signature(path) != signature:
                self._files.pop(path, None)
                raise ValueError('Target changed while reading: ' + str(path))
            cached = self._files[path] = (signature, data, sha)
        return cached[1:]

    def _snapshot(self, target):
        # Resolve again so a replaced symlink/junction cannot hide behind a cache.
        paths = [_safe_path(self.root, rel) for rel in target['files']]
        return tuple((str(path), _signature(path)) for path in paths)

    def validate(self, doc, target):
        before = self._snapshot(target)
        cached = self._targets.get(target['root'])
        if cached is None or cached[0] != before:
            result = _validate_target(doc, target, self.root, self._read_verified)
            if self._snapshot(target) != before:
                self._targets.pop(target['root'], None)
                raise ValueError('Target closure changed during validation')
            cached = self._targets[target['root']] = (before, result)
        self._used_snapshot = (target, before)
        # Callers can retain/mutate their report without poisoning later rows.
        expression, dependencies = cached[1]
        return expression, copy.deepcopy(dependencies)

    def __call__(self, material, target_fields, bo3_root=None):
        if bo3_root is not None and Path(bo3_root).resolve() != self.root:
            raise ValueError('Batch planner belongs to a different BO3 installation')
        self._used_snapshot = None
        result = _plan_constants(material, target_fields, self.root, self)
        try:
            if self._used_snapshot is not None:
                target, before = self._used_snapshot
                if self._snapshot(target) != before:
                    raise ValueError('Target closure changed during constant planning')
            if (self._catalogue_signature is not None and
                    _signature(RULES_PATH) != self._catalogue_signature):
                raise ValueError('Rule catalogue changed during constant planning')
        except (OSError, ValueError) as error:
            result['updates'].clear()
            result['transfers'].clear()
            constants = material.get('constants', {}) if isinstance(material, dict) else {}
            result['unmapped_source_constants'] = sorted(constants) if isinstance(constants, dict) else []
            result['issues'].append({'code': 'evidence_changed_during_plan', 'message': str(error)})
        return result


def make_batch_planner(bo3_root):
    """Convenience factory for the parent port audit's constants_planner argument."""
    return ConstantPlanner(bo3_root)
