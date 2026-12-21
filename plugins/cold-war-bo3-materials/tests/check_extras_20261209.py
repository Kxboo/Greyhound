"""2026-12-09: Cold War's detail colour (detailColorMap at const_4ba905a8) and weather grime on the plug-in's cw_lit_extra types (extras.py).
Run: python tests/check_extras_20261209.py"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from cwbo3 import extras, gamepictures, mapexport, package, patch  # noqa: E402

ok = bad = 0


def check(name, cond, detail=''):
    global ok, bad
    if cond:
        ok += 1
        print('ok  ', name)
    else:
        bad += 1
        print('BAD ', name, detail)


T = ROOT / 'bo3_techsets'
sh = (T / 'shaders_stable' / 'cw_lit_extra.hlsl').read_text(encoding='utf8')
check('shader: detail colour multiplies the colour at its own scale', 'albedo.rgb*=cwDetailColor.Sample(colorSampler,uv*cwDetailColorScale).rgb;' in sh)
check('shader: grime = breakup x saturate((d^harshness - threshold) / (1 - threshold)) x weight',
      'saturate((exp2(log2(max(d,1e-6))*cwGrimeShape.x)-cwGrimeShape.y)/max(1e-4,1-cwGrimeShape.y))*cwGrimeVector.w' in sh and 'revealMap.Sample(revealSampler,uv*cwGrimeTile).r*a' in sh)
check('shader: tint weighted by the colour alpha (Cold War and BO3)', 'albedo.rgb*=lerp(float3(1,1,1),colorTint,albedo.a);' in sh)
for t in ('cw_lit_extra_dc', 'cw_lit_extra_grime', 'cw_lit_extra_grime_dc'):
    f = T / 'techsetdefs_stable' / 'geometry_custom' / (t + '.techsetdef')
    txt = f.read_text(encoding='utf8') if f.is_file() else ''
    check('%s shipped, LF, on cw_lit_extra.hlsl' % t, txt and '\r' not in txt and 'source = "cw_lit_extra.hlsl"' in txt)
types = package.custom_types()
check('the package knows the three types', all(t in types for t in ('cw_lit_extra_dc', 'cw_lit_extra_grime', 'cw_lit_extra_grime_dc')))
check('patch step "extras" after "skirts"', 'extras' in patch.STEPS and patch.STEPS.index('extras') == patch.STEPS.index('skirts') + 1)
src = Path(mapexport.__file__).read_bytes().decode('utf8')
check('map export runs extras.apply after the skirts', src.find('extras.apply(final, name, cache') > src.find('skirts.apply(final, name, cache') > 0)
check('extras names its toolkit readers', "'cw_weather_grime.py'" in Path(extras.__file__).read_text(encoding='utf8') and "'cw_material_images.py'" in Path(extras.__file__).read_text(encoding='utf8'))
probe = gamepictures.probe_folder()
# a fresh install has no toolkit set up yet: the readers then come from the shipped offline_toolkit.zip (cw_offline_probe/...)
import zipfile  # noqa: E402
TKZIP = ROOT.parent / 'cold-war-mapkit' / 'offline_toolkit.zip'


def reader(name):
    if probe is not None:
        f = probe / name
        return f.read_text(encoding='utf8') if f.is_file() else None
    if TKZIP.is_file():
        with zipfile.ZipFile(TKZIP) as z:
            try:
                return z.read('cw_offline_probe/' + name).decode('utf8')
            except KeyError:
                return None
    return None


check('the offline toolkit has the two readers (%s)' % (probe or TKZIP.name), reader('cw_weather_grime.py') is not None and reader('cw_material_images.py') is not None)
e = extras._image_entry('texture_assets/x.png', 'normal')
check('normal pictures are normal maps, colour pictures sRGB', e['semantic'] == 'normalMap' and extras._image_entry('a', 'color')['colorSRGB'] == '1' and extras._image_entry('a', 'reveal')['semantic'] == 'revealMap')
src_x = Path(extras.__file__).read_text(encoding='utf8')
check('a weight read as a layer is caught and swapped (said)', 'the index / blend pictures came the other way round' in src_x)
tk = reader('cw_weather_grime.py') or ''
check('toolkit reader: +0xF8 blend, +0x100 index (Gas Station: 255 / 1)', "out['blend_picture'], out['index_picture'] = image_at(T + 0xF8), image_at(T + 0x100)" in tk)
import struct as _st


def _corner(rgb):
    return b'\x03\x8f\x05\x00' + b'\xec\x89' + bytes(6) + b'\xd8\x6d\x00\x00' + bytes(rgb) + b'\xff' + b'\xd4\x1a\x01\x00' + bytes(8)


blob = (b'\x2f\x56\x00\x01' + _corner((206, 206, 206)) * 3 + b'\x2f\x56\x00\x00' + _corner((255, 255, 255)) * 3
        + b'\x00\xa7' + _st.pack('<H', 0) + b'plain_mat\x00\x00\x00Lambert' + b'\x00\xa7' + _st.pack('<H', 1) + b'lot_mat\x00Lambert')
mats = {_st.unpack('<H', m.group(1))[0]: m.group(2).decode() for m in extras._MAT.finditer(blob)}
faces = [(m.group(2)[0], [c[:3] for c in m.groups()[2:]]) for m in extras._FACE.finditer(blob)]
check('model-file reader: materials by index, faces with their corner colours',
      mats == {0: 'plain_mat', 1: 'lot_mat'} and faces == [(1, [bytes((206,) * 3)] * 3), (0, [b'\xff\xff\xff'] * 3)], (mats, faces))
for t_ in ('cw_lit_extra_vc', 'cw_lit_extra_dc_vc', 'cw_lit_extra_grime_vc', 'cw_lit_extra_grime_dc_vc'):
    f_ = T / 'techsetdefs_stable' / 'geometry_custom' / (t_ + '.techsetdef')
    s_ = f_.read_text(encoding='utf8') if f_.is_file() else ''
    check('%s: vertex colour on, LF' % t_, '"CW_VERTEX_COLOR"' in s_ and '\r' not in s_ and (('cwDetailColor' in s_) == ('_dc' in t_))
          and (('cwGrimeColor' in s_) == ('grime' in t_)))
check('shader: vertex colour raised to 2.2 (as Cold War\'s vertex shader) and multiplied',
      'p.vertexColor=pow(abs(vertex.color.rgb),2.2);' in sh and 'albedo.rgb*=p.vertexColor;' in sh)
check('vertex colour only on world ground meshes (wc/), switch CWBO3_VERTEX_COLOUR', "startswith('wc/')" in src_x and 'CWBO3_VERTEX_COLOUR' in src_x)
check('only lit bases are reproduced', extras.BASES == ('lit', 'lit_plus', 'lit_detail', 'lit_detail_plus'))
print('%d ok, %d bad' % (ok, bad))
sys.exit(1 if bad else 0)
