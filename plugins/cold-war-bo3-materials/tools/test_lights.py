"""The experimental lights command: record offsets, angles and the falloff window against the live zm_silver capture when it is on this PC
(948 lights with their raw records), and the control labels on a made-up table. Run: python tools/test_lights.py"""
import json
import math
import os
import shutil
import struct
import sys
import tempfile
from argparse import Namespace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cwbo3 import lights as LT          # noqa: E402

FAILED = []


def check(what, ok, detail=''):
    print(('ok    ' if ok else 'FAIL  ') + what + ('' if ok else '   <- %s' % (detail,)))
    if not ok:
        FAILED.append(what)


def made_up(origin=(1, 2, 3), mask=15, controller=0, spot=False):
    r = bytearray(LT.RECORD)
    r[0x40] = 2
    r[0x45] = 1 if spot else 0
    struct.pack_into('<3f', r, 0x68, *origin)
    struct.pack_into('<3f', r, 0x74, 0, 0, 1)
    struct.pack_into('<3f', r, 0x80, -1, 0, 0)
    struct.pack_into('<3f', r, 0x8C, 0, -1, 0)
    struct.pack_into('<3f', r, 0xC8, 1000, 500, 250)
    struct.pack_into('<f', r, 0xDC, 0.7071 if spot else -1.0)
    struct.pack_into('<f', r, 0xE0, 0.2)
    struct.pack_into('<f', r, 0xE8, 200.0)
    struct.pack_into('<2f', r, 0xF8, 2, 2)
    struct.pack_into('<I', r, 0x130, 1)
    struct.pack_into('<f', r, 0x150, 90.0 if spot else 360.0)
    struct.pack_into('<I', r, 0x1FC, mask)
    struct.pack_into('<I', r, 0x268, controller)
    return bytes(r)


def frame(a):
    p, y, r = [math.radians(x) for x in a]
    sp, cp, sy, cy, sr, cr = math.sin(p), math.cos(p), math.sin(y), math.cos(y), math.sin(r), math.cos(r)
    return [cp * cy, cp * sy, -sp, -sr * sp * cy + cr * sy, -sr * sp * sy - cr * cy, -sr * cp, cr * sp * cy + sr * sy, cr * sp * sy - sr * cy, cr * cp]


def close(a, b, t=2e-4):
    return all(abs(x - y) <= t * max(1.0, abs(y)) for x, y in zip(a, b))


def review_2026_11_28():
    """cookie offset, spawnflags, the neutral volumetric boost, the LOD opt-in, the sun that is off, the fog candidate"""
    from PIL import Image
    tmp = Path(tempfile.mkdtemp(prefix='cwbo3_lights_r_'))
    try:
        pic = tmp / 'pics'
        pic.mkdir()
        Image.new('RGB', (8, 8), (200, 200, 200)).save(pic / 'gobo_test.png')
        recs = []
        for i, off in enumerate(((0.0, 0.0), (0.0, -0.5), (0.0, 0.25))):          # three bulbs of one chase: same cookie and scroll, other start
            r = bytearray(made_up((i * 10, 0, 0)))
            r[0x184:0x184 + 9] = b'gobo_test'
            struct.pack_into('<2f', r, 0x1CC, 0.001, 0.001)
            struct.pack_into('<2f', r, 0x1D4, 0.0, 0.6)
            struct.pack_into('<2f', r, 0x1DC, *off)
            struct.pack_into('<f', r, 0x1F0, 1.0)
            struct.pack_into('<2f', r, 0x200, 500.0, 1500.0)          # fade range, fade start
            recs.append(bytes(r))
        r = bytearray(made_up((40, 0, 0), spot=True))          # a volumetric spot with a boost of 4 and a shadow
        r[0x1E4] = 1
        struct.pack_into('<f', r, 0x1F0, 4.0)
        struct.pack_into('<I', r, 0x130, 4)
        recs.append(bytes(r))
        d = LT.decode(recs[1])
        check('the cookie offset decodes (+0x1DC)', close(d['cookie_offset'], [0.0, -0.5]), d['cookie_offset'])
        cap = tmp / 'cap.json'
        cap.write_text(json.dumps(dict(map='mp_test', records=[x.hex() for x in recs], exploders_found=True)), encoding='utf8')

        def go(sub, env=None):
            old = {k: os.environ.get(k) for k in (env or {})}
            os.environ.update(env or {})
            try:
                lines = []
                LT.run(Namespace(capture=str(cap), exploders=None, out=str(tmp / sub), name=None, jobs=1, cookies=str(pic)), lines.append)
            finally:
                for k, v in old.items():
                    os.environ.pop(k) if v is None else os.environ.__setitem__(k, v)
            return lines, json.loads((tmp / sub / 'lights_report.json').read_text(encoding='utf8'))['rows']
        os.environ.pop(LT.LOD_ENV, None)
        lines, rows = go('a')
        ks = [r_['keys'] for r_ in rows]
        check('the chase bulbs keep their start point: def_offset on the two that are offset, none on the one at 0',
              'def_offset' not in ks[0] and ks[1].get('def_offset') == '0 -0.5' and ks[2].get('def_offset') == '0 0.25', [k.get('def_offset') for k in ks])
        check('spawnflags = Treyarch\'s sum of the keys (omni no shadow 82, spot with shadow 68)', ks[0]['spawnflags'] == '82' and ks[3]['spawnflags'] == '68', [k['spawnflags'] for k in ks])
        check('a neutral volumetric boost (1) is left to BO3, a boost of 4 is written (2 stops) and flagged',
              'volumetricIntensityBoost' not in ks[0] and ks[3].get('volumetricIntensityBoost') == '2' and any('volumetricIntensityBoost' in f for f in rows[3]['flags']), ks[3].get('volumetricIntensityBoost'))
        check('no LOD keys unless opted in, and the log says the fade is not carried', not any('culling_cutoff' in k for k in ks) and any('distance fade' in x for x in lines), lines)
        check('the log counts the cookie offsets it carried', any('cookie offsets: 2 ' in x for x in lines), lines)
        _, rows = go('b', {LT.LOD_ENV: '1'})
        k0 = rows[0]['keys']
        check('opt-in LOD: culling_falloff > culling_cutoff > 0, from the radius and Cold War\'s fade distances',
              'culling_falloff' in k0 and float(k0['culling_falloff']) > float(k0['culling_cutoff']) > 0, k0)
        made = {}
        dd = dict(LT.decode(recs[1]), cookie_rotation=math.pi)
        kk, _f = LT.cookie_def(dd, {'gobo_test': pic / 'gobo_test.png'}, made, tmp / 'c', 'mp_test')
        check('a half-turned cookie (made in the picture) negates its scroll and offset', kk.get('def_scroll') in ('-0 -0.6', '0 -0.6') and kk.get('def_offset') in ('-0 0.5', '0 0.5'), kk)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    # the sun and the fog (sky.py)
    from cwbo3 import sky as SK
    raw = bytearray(SK.BLOCK0 + 4 * SK.STRIDE)
    o = SK.BLOCK0
    struct.pack_into('<2f', raw, o, 334.0, 66.0)
    struct.pack_into('<3f', raw, o + 0x10, 1, 1, 1)
    struct.pack_into('<2f', raw, o + 0x7C, 7.25, 9.0)
    struct.pack_into('<10f', raw, o + 0x790, 1500, -650, 15000, 25000, 0, 2000, 0.12, 106.2, 115.6, 133.9)
    for k in range(1, 4):          # the other states: never set
        struct.pack_into('<2f', raw, o + k * SK.STRIDE + 0x7C, -32, 32)
        struct.pack_into('<f', raw, o + k * SK.STRIDE + 0x794, -1.28e6)
    st = SK.states(bytes(raw))
    f = SK.fog_candidate(st[0])
    check('sky: the fog candidate is read (start 1500, base height -650, opacity 0.12) and a never-set state gives none',
          f and f['p790'] == 1500 and f['p794'] == -650 and abs(f['p7a8'] - 0.12) < 1e-6 and SK.fog_candidate(st[1]) is None, f)
    tmp = Path(tempfile.mkdtemp(prefix='cwbo3_sky_'))
    try:
        (tmp / 'cache' / 'source').mkdir(parents=True)
        (tmp / 'cache' / 'source' / 'sun_volumes.json').write_text(json.dumps([dict(RawHeaderHex=bytes(raw).hex(), SunVolumeIndex=0)]), encoding='utf8')
        lines = []
        SK.run(Namespace(cache=str(tmp / 'cache'), out=str(tmp / 'out'), name='mp_test'), lines.append)
        gdt = (tmp / 'out' / 'bo3' / 'source_data' / 'mp_test_cw_sky.gdt').read_text(encoding='utf8')
        rep = json.loads((tmp / 'out' / 'sky_report.json').read_text(encoding='utf8'))
        check('sky: a sun of intensity 0 is written enablesun 0 and said', '"enablesun" "0"' in gdt and any('sun is OFF' in x for x in lines), lines)
        check('sky: the fog candidate is in the report and in the log, NOT in the gdt', bool(rep.get('fog_candidates')) and any('CANDIDATE height-fog' in x for x in lines) and 'fogopacity' not in gdt, lines)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main():
    d = LT.decode(made_up())
    check('a record decodes: origin, range, type', d['origin'] == [1, 2, 3] and d['range'] == 200.0 and d['type'] == 2, d)
    check('nothing switches it -> world', LT.control(d, [])[0] == 'world')
    check('in a named group -> exploder', LT.control(d, ['lgt_room'])[:2] == ('exploder', ['exploder']))
    check('only in cutscene groups -> the cutscene layer, and its group still switches it', LT.control(d, ['lgtexp_cin_intro'])[0] == 'cutscene' and LT.control(d, ['lgtexp_cin_intro'])[2] == ['lgtexp_cin_intro'])
    check('a state mask that is not all four -> lighting_state', LT.control(LT.decode(made_up(mask=5)), [])[0] == 'lighting_state')
    check('a controller id -> controller', LT.control(LT.decode(made_up(controller=7)), [])[0] == 'controller')
    check('group and controller: both are said, the group names the layer', LT.control(LT.decode(made_up(controller=7)), ['lgt_a'])[1] == ['exploder', 'controller'])
    tmp = Path(tempfile.mkdtemp(prefix='cwbo3_lights_'))
    try:
        cap = tmp / 'cap.json'
        cap.write_text(json.dumps(dict(map='mp_test', records=[made_up().hex(), made_up((10, 0, 0), spot=True).hex(), made_up((20, 0, 0), mask=3).hex(), made_up((30, 0, 0)).hex()],
                                       exploders=[dict(name='lgt_room', hash='0x1', members=[dict(light=1, don=0, doff=0, fin=100, fout=200, kind=0)]),
                                                  dict(name='lgtexp_cin_intro', hash='0x2', members=[dict(light=3, don=0, doff=0, fin=0, fout=0, kind=0)])])), encoding='utf8')
        lines = []
        code = LT.run(Namespace(capture=str(cap), exploders=None, out=str(tmp / 'out'), name=None, jobs=1), lines.append)
        text = (tmp / 'out' / 'bo3' / 'map_source' / '_prefabs' / 'mp_test' / 'mp_test_cw_lights.map').read_text(encoding='utf8')
        rep = json.loads((tmp / 'out' / 'lights_report.json').read_text(encoding='utf8'))
        check('the command runs and says it is experimental first', code == 0 and lines[0].startswith('EXPERIMENTAL'), lines[:1])
        check('4 of 4 lights written: nothing is left out, the cutscene one is in its own layer and dark', text.count('"classname" "light"') == 4 and rep['by_control'].get('cutscene') == 1 and 'lights cutscene"' in text, rep['by_control'])
        check('the group light is dark until its group plays, with the timings', '"exploderDisabled" "1"' in text and 'fin=100 fout=200 off=0 name=lgt_room' in text)
        check('the state light carries its states', '"lightingstate1" "1"\n"lightingstate2" "1"\n"lightingstate3" "0"\n"lightingstate4" "0"' in text)
        check('each light says what controls it', text.count('"cw_control" "world"') == 1 and text.count('"cw_control" "exploder"') == 1 and text.count('"cw_control" "lighting_state"') == 1)
        check('light_groups.txt has the script line of the group', 'exploder::exploder( "lgt_room" );' in (tmp / 'out' / 'light_groups.txt').read_text(encoding='utf8'))
        check('what cannot be exported is said', any('NOT EXPORTABLE YET' in x and 'game script' in x for x in lines), lines)
        cap2 = tmp / 'cap2.json'
        cap2.write_text(json.dumps(dict(map='mp_test', records=[made_up().hex()])), encoding='utf8')
        lines = []
        LT.run(Namespace(capture=str(cap2), exploders=None, out=str(tmp / 'out2'), name=None, jobs=1), lines.append)
        check('no exploder table: said out loud', any(x.startswith('!! NO EXPLODER TABLE') for x in lines), lines)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    review_2026_11_28()
    ref = os.environ.get('CWBO3_LIGHTS_REFERENCE')          # a live light capture with raw records, when this PC has one
    ref = Path(ref) if ref else None
    if ref is None or not ref.is_file():
        print('skipped: no live light capture given (set CWBO3_LIGHTS_REFERENCE to a lights_decoded.json to check the record offsets against it)')
    else:
        L = json.loads(ref.read_text(encoding='utf8'))
        bad = dict(fields=0, angles=0, falloff=0, colour=0)
        for l in L:
            d = LT.decode(bytes.fromhex(l['RawRecordHex']))
            S, A = l['SourceSettings'], l['AdditionalSourceFields']
            ok = (close(d['origin'], l['Position']) and close(d['rgb'], S['CompiledLinearRGB']) and close([d['range']], [S['EffectiveRangeInches']]) and d['type'] == S['TypeRaw']
                  and d['spot'] == bool(S['SpotEnabledRaw']) and d['box'] == bool(S['BoxBoundsEnabledRaw']) and close(d['box_axes'], A['BoxAxes']) and close(d['box_offset'], A['BoxWorldOffset'])
                  and close(d['box_neg'], A['BoxNegativeInnerExtent']) and close(d['box_pos'], A['BoxPositiveInnerExtent']) and close(d['box_neg_blend'], A['BoxNegativeBlendExtent'])
                  and close(d['box_pos_blend'], A['BoxPositiveBlendExtent']) and close([d['virtual_offset']], [A['LightVirtualSourceOffset']]) and close([d['cos_outer']], [S['OuterHalfAngleCosine']])
                  and close([d['feather']], [S['SpotFeather']]) and d['cookie'] == S['CookieTexture'] and close(d['bounds_min'], S['BoundsMin']) and close(d['bounds_max'], S['BoundsMax'])
                  and d['volumetric'] == bool(S['VolumetricEnabledRaw']) and d['volumetric_samples'] == S['VolumetricSampleCount'] and d['guid'] == l['Guid'])
            bad['fields'] += not ok
            bad['angles'] += not close(frame(LT.angles(d)), frame(l['AnglesPitchYawRoll']), 2e-3)
            f = l.get('DistanceFalloff')
            c = LT.CW(d)
            bad['falloff'] += bool(f) and not (abs(c.a - f['SquaredDistanceScale']) < 1e-9 and abs(c.b - f['SquaredDistanceBias']) < 1e-6)
            bad['colour'] += not close([LT.to_srgb(x / max(d['rgb'])) for x in d['rgb']], l['BO3']['_color'], 1e-4)
        check('%d captured zm_silver lights: every field, the angles, the range window and the colour as the live capture has them' % len(L), not any(bad.values()), bad)
    print('%d failed' % len(FAILED))
    return 1 if FAILED else 0


if __name__ == '__main__':
    sys.exit(main())
