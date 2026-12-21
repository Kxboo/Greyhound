"""The experimental reflection probes (experimental.probes): made-up records and influence volumes, and, when this PC has one, a Greyhound
placements read with reflection_probes.json + reflection_probe_bounds.json (set CWBO3_PROBES_REFERENCE to that folder, e.g. a zm_silver run).
Run: python tools/test_probes.py"""
import json
import math
import os
import re
import shutil
import struct
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cwbo3 import experimental as E          # noqa: E402

FAILED = []


def check(what, ok, detail=''):
    print(('ok    ' if ok else 'FAIL  ') + what + ('' if ok else '   <- %s' % (detail,)))
    if not ok:
        FAILED.append(what)


def close(a, b, t=1e-3):
    return len(a) == len(b) and all(abs(x - y) <= t for x, y in zip(a, b))


def vec(text):
    return [float(x) for x in text.split()]


YAW90 = ((0.0, 1.0, 0.0), (-1.0, 0.0, 0.0), (0.0, 0.0, 1.0))          # forward, left, up of yaw 90
IDENT = ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0))


def record(origin, axes, minus, plus, first, count, guid, planes=(), res=2.0):
    r = bytearray(E.PROBE)
    struct.pack_into('<f', r, 0, 1.0)
    struct.pack_into('<2H', r, 0x58, first, count)
    struct.pack_into('<3f', r, 0x5C, *origin)
    for k, a in enumerate(axes):
        struct.pack_into('<3f', r, 0x68 + 12 * k, *a)
    struct.pack_into('<3f', r, 0x8C, *minus)
    struct.pack_into('<3f', r, 0x98, *plus)
    struct.pack_into('<f', r, 0xB4, res)
    struct.pack_into('<4f', r, 0xD0, 16, 1, 0.5, 2)
    struct.pack_into('<I', r, 0xE4, len(planes))
    for k, p in enumerate(planes):
        struct.pack_into('<4f', r, 0xE8 + 16 * k, *p)
    struct.pack_into('<I', r, 0x148, guid)
    return bytes(r)


def volume(origin, axes, minus, plus, bmin, bmax, faces=(), blends=(), subtract=0):
    v = bytearray(E.SUBVOLUME)
    struct.pack_into('<3f', v, 0, *origin)
    for k, a in enumerate(axes):
        struct.pack_into('<3f', v, 0xC + 12 * k, *a)
    for o, x in ((0x30, minus), (0x3C, plus), (0x48, bmin), (0x54, bmax)):
        struct.pack_into('<3f', v, o, *x)
    struct.pack_into('<I', v, 0x60, len(faces))
    for k, f in enumerate(faces):
        struct.pack_into('<4f', v, 0x64 + 16 * k, *f)
        struct.pack_into('<f', v, 0x1E4 + 4 * k, blends[k])
    mid = [((plus[k] + bmax[k]) - (minus[k] + bmin[k])) / 2 for k in range(3)]
    struct.pack_into('<3f', v, 0x244, *[origin[j] + sum(mid[k] * axes[k][j] for k in range(3)) for j in range(3)])
    v[0x258] = subtract
    return bytes(v)


def entities(text):
    out = []
    for body in re.findall(r'\{\n(.*?)\n\}', text, re.S):
        kv = dict(re.findall(r'^"([^"]+)" "([^"]*)"$', body, re.M))
        if kv.get('classname') == 'reflection_probe':
            out.append(kv)
    return out


def made_up():
    """a turned probe with its box + a child face shape that is a subtract piece, an unturned single-box probe, the global probe, an empty
    placeholder and the first probe again in a second lighting-state set"""
    cube = [(1, 0, 0, -10), (-1, 0, 0, -10), (0, 1, 0, -20), (0, -1, 0, -20), (0, 0, 1, -5), (0, 0, -1, -5)]          # |x| <= 10, |y| <= 20, |z| <= 5
    vols = [volume((100, 200, 50), YAW90, (10, 20, 30), (40, 50, 60), (3, 4, 5), (6, 7, 8)),
            volume((150, 260, 50), YAW90, (13, 23, 8), (13, 23, 8), (1, 1, 1), (2, 2, 2), cube, [3, 3, 3, 3, 3, 3], subtract=1),
            volume((-500, 0, 0), IDENT, (64, 64, 64), (32, 32, 32), (3, 3, 3), (3, 3, 3))]
    planes = [(-1, 0, 0, 39.75), (1, 0, 0, 9.75), (0, -1, 0, 49.75), (0, 1, 0, 19.75), (0, 0, -1, 59.75), (0, 0, 1, 29.75)]
    recs = [record((0, 0, 0), IDENT, (9000, 9000, 4000), (9000, 9000, 4000), 0, 0, 0, res=0.0),
            record((100, 200, 50), YAW90, (13, 24, 35), (63, 83, 68), 0, 2, 0x1111, planes),
            record((-500, 0, 0), IDENT, (67, 67, 67), (35, 35, 35), 2, 1, 0x2222, res=3.5)]
    rows = [dict(SunVolumeIndex=0, ProbeDescriptorSlot=0, Guid=struct.unpack_from('<I', r, 0x148)[0], RawRecordHex=r.hex()) for r in recs]
    rows.append(dict(SunVolumeIndex=0, ProbeDescriptorSlot=1, Guid=0, RawRecordHex=(struct.pack('<4f', 10000, 1, 1, 1) + bytes(E.PROBE - 16)).hex()))
    rows.append(dict(rows[1], ProbeDescriptorSlot=1))
    bounds = [dict(SunVolumeIndex=0, ProbeDescriptorSlot=0, BoundIndex=k, RawRecordHex=v.hex()) for k, v in enumerate(vols)]
    return rows, bounds, planes


def run(tmp, rows, bounds):
    (tmp / 'cache' / 'source').mkdir(parents=True, exist_ok=True)
    (tmp / 'cache' / 'source' / 'reflection_probes.json').write_text(json.dumps(rows), encoding='utf8')
    b = tmp / 'cache' / 'source' / 'reflection_probe_bounds.json'
    if bounds is None:
        b.unlink(missing_ok=True)
    else:
        b.write_text(json.dumps(bounds), encoding='utf8')
    lines = []
    prefab, doc = E.probes(tmp / 'cache', 'mp_test', tmp / 'out', lines.append)
    return prefab, doc, lines


def main():
    tmp = Path(tempfile.mkdtemp(prefix='cwbo3_probes_'))
    margin = E.PROBE_BOX_MARGIN
    try:
        rows, bounds, planes = made_up()
        # (2026-12-08) every box face is pushed out by E.PROBE_BOX_MARGIN: first the shapes exactly as Cold War has them (margin 0), then the push
        E.PROBE_BOX_MARGIN = 0.5
        _, _, lines_m = run(tmp, rows, bounds)
        ents_m = {e.get('cw_probe_index'): e for e in entities((tmp / 'out' / 'bo3' / 'map_source' / '_prefabs' / 'mp_test' / 'mp_test_cw_probes.map').read_text(encoding='utf8'))}
        E.PROBE_BOX_MARGIN = 0.0
        prefab, doc, lines = run(tmp, rows, bounds)
        ents0 = {e.get('cw_probe_index'): e for e in entities(prefab.read_text(encoding='utf8'))}
        ok = set(ents0) == set(ents_m)
        for k in ents0:
            sub = ents0[k].get('subtract') == '1'
            up = 0.0 if sub else 0.5
            ok &= close(vec(ents_m[k]['size_min']), vec(ents0[k]['size_min']))
            ok &= close(vec(ents_m[k]['size_max']), [x + (up if i == 2 else 0.0) for i, x in enumerate(vec(ents0[k]['size_max']))])
            for f in (x for x in ents0[k] if x.startswith('facePlane')):
                a, b = vec(ents0[k][f]), vec(ents_m[k][f])
                top = a[2] / math.sqrt(sum(x * x for x in a[:3])) < -0.7
                ok &= close(a[:3], b[:3]) and close([b[3]], [a[3] - (up * math.sqrt(sum(x * x for x in a[:3])) if top else 0.0)])
        check('margin 0.5: only the TOP face of a box (and a top face plane) goes up 0.5, a subtract piece stays, said in the log',
              ok and ents_m['1']['size_max'] != ents0['1']['size_max'] and any('top raised by 0.5' in x for x in lines_m) and any('exactly as Cold War has them' in x for x in lines),
              (ents0.get('1'), ents_m.get('1')))
        ents = entities(prefab.read_text(encoding='utf8'))
        check('2 probes of 5 rows written, as 3 entities (one child box)', doc['written'] == 2 and len(ents) == 3, (doc['written'], len(ents)))
        kinds = sorted(s['kind'] for s in doc['skipped'])
        check('left out: the global probe, the empty placeholder, the same probe of the second set', kinds == ['empty placeholder', 'global probe', 'same probe in another set'], kinds)
        par = next(e for e in ents if e.get('cw_probe_index') == '1')
        ch = next(e for e in ents if e.get('cw_probe_index') == '1.1')
        one = next(e for e in ents if e.get('cw_probe_index') == '2')
        check('the box is the inner box and the blend is its own (not the outer edge, not 3 3 3)',
              close(vec(par['size_min']), [10, 20, 30]) and close(vec(par['size_max']), [40, 50, 60]) and par['blend_mins'] == '3 4 5' and par['blend_maxs'] == '6 7 8', par)
        check('size + blend = the record\'s outer edge for a one-box probe', close([a + b for a, b in zip(vec(one['size_min']), vec(one['blend_mins']))], [67, 67, 67]), one)
        check('the turned probe keeps its turn (yaw 90)', close(vec(par['angles']), [0, 90, 0]), par.get('angles'))
        check('the child box targets its parent', ch.get('target') == par.get('targetname') == 'cw_probe_1' and 'targetname' not in one, (ch.get('target'), par.get('targetname')))
        check('the child is a face shape with its faces and blends as Cold War has them, and a subtract piece',
              ch['box'] == '0' and ch['facePlane0'] == '1 0 0 -10' and ch['facePlane5'] == '0 0 -1 -5' and ch['faceBlend3'] == '3' and ch['subtract'] == '1' and 'facePlane6' not in ch, ch)
        check('the child sits at its own volume origin with its own size', ch['origin'] == '150 260 50' and close(vec(ch['size_min']), [13, 23, 8]), ch)
        check('a face shape\'s faces close a box inside Cold War\'s inner box', close(E._face_box([tuple(vec(ch['facePlane%d' % k])) for k in range(6)])[1], [10, 20, 5]))
        ok = True
        o, ax = (100, 200, 50), YAW90
        for k, (n, d) in enumerate((p[:3], p[3]) for p in planes):
            w = vec(par['targetPlane%d' % k])
            pl = [-d * x for x in n]          # the point of the local plane n.p + d = 0 nearest the probe
            pw = [o[j] + sum(pl[i] * ax[i][j] for i in range(3)) for j in range(3)]
            ok &= abs(sum(a * b for a, b in zip(w[:3], pw)) - w[3]) < 1e-3 and sum(a * b for a, b in zip(w[:3], o)) > w[3]
        check('the 6 reflection planes are world planes n.p = d through the Cold War planes, facing the probe', ok and 'targetPlane6' not in par, par)
        check('a resolution BO3 has is written, one it has not is said', par['resolution'] == '2x' and 'resolution' not in one and any('resolution' in x for x in lines))
        check('every entity has the BO3 probe keys', all(e.get('classname') == 'reflection_probe' and 'origin' in e and 'box' in e for e in ents))
        check('the log says what was not written and what is not exported', any('NOT WRITTEN: 1 x the same probe' in x for x in lines) and any('NOT EXPORTABLE YET' in x and 'override' in x for x in lines), lines)
        check('the log says where to place the prefab', any('0 0 0' in x for x in lines))

        prefab, doc, lines = run(tmp, rows, None)
        ents = entities(prefab.read_text(encoding='utf8'))
        par = next(e for e in ents if e.get('cw_probe_index') == '1')
        check('no influence volumes: one box per probe from the outer edge less the BO3 blend', len(ents) == 2 and close(vec(par['size_min']), [10, 21, 32]) and par['blend_mins'] == '3 3 3', par)
        check('no influence volumes: said out loud', doc['one_box_from_outer_edge'] == 2 and any('NOT EXPORTABLE YET' in x and 'outer edge' in x for x in lines), lines)

        many = [dict(SunVolumeIndex=0, ProbeDescriptorSlot=0, Guid=k + 1, RawRecordHex=record((k * 100, 0, 0), IDENT, (10, 10, 10), (10, 10, 10), 0, 0, k + 1).hex()) for k in range(E.PROBES_PER_SUN_VOLUME + 5)]
        prefab, doc, lines = run(tmp, many, [])
        check('more probes than Radiant takes: the smallest are left out and that is said', doc['written'] == E.PROBES_PER_SUN_VOLUME and len(doc['left_out_inside_a_bigger_one']) == 5 and any('small reflection probes' in x for x in lines), doc['written'])
    finally:
        E.PROBE_BOX_MARGIN = margin
        shutil.rmtree(tmp, ignore_errors=True)

    ref = os.environ.get('CWBO3_PROBES_REFERENCE')          # a Greyhound placements read with reflection_probes.json + reflection_probe_bounds.json
    ref = Path(ref) if ref else None
    if ref is None or not (ref / 'reflection_probe_bounds.json').is_file():
        print('skipped: no live probe read given (set CWBO3_PROBES_REFERENCE to a placements run folder with reflection_probe_bounds.json)')
    else:
        P = json.loads((ref / 'reflection_probes.json').read_text(encoding='utf8'))
        B = json.loads((ref / 'reflection_probe_bounds.json').read_text(encoding='utf8'))
        vs = {(b['SunVolumeIndex'], b['ProbeDescriptorSlot'], b['BoundIndex']): E.subvolume(bytes.fromhex(b['RawRecordHex'])) for b in B}
        check('%d influence volumes of the read decode (axes, extents, stored centre)' % len(vs), all(vs.values()), sum(v is None for v in vs.values()))
        bad = dict(greyhound=0, outer=0, faces=0)
        for b in B:          # the same numbers as Greyhound's own decode of the same bytes
            v = vs[(b['SunVolumeIndex'], b['ProbeDescriptorSlot'], b['BoundIndex'])]
            if v and 'InnerExtentMin' in b and not (close(v['minus'], b['InnerExtentMin']) and close(v['plus'], b['InnerExtentMax']) and close(v['blend_min'], b['BlendMin']) and close(v['blend_max'], b['BlendMax'])
                          and len(v['faces']) == b['PlaneCount'] and v['subtract'] == bool(b['SubtractRaw'])):
                bad['greyhound'] += 1
            if v and v['faces']:
                fb = E._face_box(v['faces'])
                bad['faces'] += fb is not None and not (all(x <= y + 0.01 for x, y in zip(fb[0], v['minus'])) and all(x <= y + 0.01 for x, y in zip(fb[1], v['plus'])))
        n1 = 0
        for p in P:          # a one-box probe: its record's outer edge = inner box + blend of its volume
            r = bytes.fromhex(p['RawRecordHex'])
            first, count = struct.unpack_from('<2H', r, 0x58)
            v = vs.get((p['SunVolumeIndex'], p['ProbeDescriptorSlot'], first))
            if p.get('StructuralValidation') and count == 1 and v and not v['faces']:
                n1 += 1
                bad['outer'] += not (close([a + b for a, b in zip(v['minus'], v['blend_min'])], struct.unpack_from('<3f', r, 0x8C), 1e-2)
                                     and close([a + b for a, b in zip(v['plus'], v['blend_max'])], struct.unpack_from('<3f', r, 0x98), 1e-2))
        check('the live read: Greyhound\'s decode = ours; %d one-box probes: record outer edge = inner box + blend; every face shape lies in its inner box' % n1, not any(bad.values()), bad)
    print('%d failed' % len(FAILED))
    return 1 if FAILED else 0


if __name__ == '__main__':
    sys.exit(main())
