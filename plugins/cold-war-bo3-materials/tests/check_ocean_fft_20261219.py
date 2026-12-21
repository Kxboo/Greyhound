"""(2026-12-19, the user in Cold War on Armada: "DECODE THIS AND TRANSLATE the water!") Cold War's FFT ocean (mc/mtl_p9_rus_water_ocean_mp_black_sea,
techset c2b006b52be1c05: Armada mp_black_sea + Hijacked mp_hijacked_rm) -> our cw_ocean_fft type, only with CWBO3_OCEAN_FFT=test (not seen in game).
Checks, offline:
  - the bake (cwbo3/ocean_fft.py): same seed -> same atlas, 2048 x 1024 RGB, the 128-frame loop closes (frame 127 -> 0 changes like 0 -> 1),
    the gutters are the wrapped tile, slopes in a sane range, nothing folded;
  - the plan: switch off -> the old type + a loud REVIEW; switch on -> cw_ocean_fft, 3 baked atlases (normalMap semantic), Cold War's
    constants by name (lobes 0.09 / 0.002025 at 0.15 / 0.85, refraction 1/32), refraction 0 unless CWBO3_WATER_REFRACTION=1, 4 swell waves,
    no missing picture, the boat-foam pictures LOST and said;
  - the shipped files: techsetdef + both shaders + their library are placed by package.place_techsets; the sea step takes the type;
  - the shader compiles with fxc (game + tools builds), samples its 3 atlases twice each, and keeps the stock water_shore input signature
    (only where fxc / the stock disassembly are on this PC; skipped and said otherwise);
  - the card has the switch."""
import glob, math, os, re, struct, subprocess, sys, tempfile
from pathlib import Path
HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
sys.path.append(str(Path(__file__).resolve().parent))          # the tests folder (python -I leaves it out)
from _card_text import card_text  # noqa: E402  (2026-12-21) the Map Kit's own export card
import numpy as np
from cwbo3 import convert, images, ocean_fft, package, sea
bad = 0


def check(ok, what):
    global bad
    print(('ok   ' if ok else 'BAD  ') + what)
    bad += 0 if ok else 1


# ---- the bake ----
pr = ocean_fft.preset()
a0, s0 = ocean_fft.bake_cascade(1, pr)
a1, _ = ocean_fft.bake_cascade(1, pr)
check(a0.shape == (1024, 2048, 3) and a0.dtype == np.uint8, 'atlas 2048 x 1024 RGB (power of two)')
check(np.array_equal(a0, a1), 'same seed -> the same atlas (exports repeat)')
cell, g = 128, 4
f = lambda i: a0[(i // 16) * cell + g:(i // 16) * cell + cell - g, (i % 16) * cell + g:(i % 16) * cell + cell - g].astype(float)
d_loop, d_next = np.abs(f(127) - f(0)).mean(), np.abs(f(1) - f(0)).mean()
check(d_next > 0 and abs(d_loop - d_next) < 0.5 * d_next, 'the loop closes: frame 127 -> 0 changes like 0 -> 1 (%.3f / %.3f)' % (d_loop, d_next))
c = a0[0:cell, 0:cell].astype(int)
check(np.array_equal(c[0:g, g:cell - g], c[cell - 2 * g:cell - g, g:cell - g]) and np.array_equal(c[g:cell - g, 0:g], c[g:cell - g, cell - 2 * g:cell - g]),
      'the gutter is the tile wrapped (top / left)')
check(0.001 < s0['slope_var'] < 0.05 and s0['slope_max'] < 4.0 and s0['folded'] < 0.01, 'slopes sane: variance %.4f, max %.2f, folded %.4f' % (s0['slope_var'], s0['slope_max'], s0['folded']))
# (same day) the wave preset decoded from the gfx_map (+0x660) of mp_black_sea / mp_hijacked_rm: the rules file must say what those 60 bytes say
raw = bytes.fromhex('01000000d20400000000fa44000061430000c84200001041920a063ff6287c3f00004041000040400000804000005040000010400000e03f0000003f')
dec = struct.unpack('<II13f', raw)
check(dec[0] == 1 and dec[1] == pr['seed'] == 1234 and [float(c['domain_m']) for c in pr['cascades']] == list(dec[2:6])
      and abs(math.radians(pr['wind_dir_deg']) - dec[6]) < 1e-5 and abs(pr['wind_dependency'] - dec[7]) < 1e-6 and pr['wind_speed'] == dec[8]
      and pr['wave_height_m'] == dec[9] and [float(c['choppiness']) for c in pr['cascades']] == list(dec[10:14]),
      'the bake uses the decoded preset: cascades %s m, wind %g m/s from %g deg, choppiness %s' % (list(dec[2:6]), dec[8], math.degrees(dec[6]), list(dec[10:14])))
w = ocean_fft.swell(pr)
check(len(w) == 4 and all(300 <= x[1] <= 6000 and 0 < x[2] < 60 for x in w) and len({round(x[1]) for x in w}) == 4, '4 different swell waves, wavelengths 300..6000, heights 0..60 units')
im = images.convert('ocean_fft', {'cascade': 2, 'bake': 'x'}, 'cw_ocean_fft_c2', None)
check(im is not None and im.size == (2048, 1024) and im.mode == 'RGB', 'images.convert ocean_fft recipe -> a picture with no source file')

# ---- the plan ----
row, _ = convert.db_row('mc/mtl_p9_rus_water_ocean_mp_black_sea')
check(row is not None and str(row[0]).lstrip('0') == 'c2b006b52be1c05', 'the material database has the sea on the FFT techset')
foam = {'unk_semantic_0x3511C497': 'i_foam_trail_fade_ramp_r', 'unk_semantic_0xC209D477': 'i_foam_r'}


def plan(**env):
    for k in ('CWBO3_OCEAN_FFT', 'CWBO3_WATER_REFRACTION'):
        os.environ.pop(k, None)
    os.environ.update(env)
    m = convert.enrich(convert.finish_material('mc/mtl_p9_rus_water_ocean_mp_black_sea', 'c2b006b52be1c05', dict(foam),
                                               {k: dict(value=list(v), origin='greyhound_txt') for k, v in row[2].items()}))
    return convert.plan(m)


q = plan(CWBO3_OCEAN_FFT='off')
check(q['bo3_techset'] != 'cw_ocean_fft' and any('CWBO3_OCEAN_FFT=off' in x for x in q['flags']), 'switched off: the old type, and a REVIEW says it was switched off (%s)' % q['bo3_techset'])
check(any('NOT translated' in x for x in convert.loud_lines([dict(name='sea', flags=q['flags'])], {})), 'switched off: the export log says so')
check(plan(CWBO3_OCEAN_FFT='test')['bo3_techset'] == 'cw_ocean_fft', 'an older saved "test" still means on')
qs = plan()          # (2026-12-20) the default: Treyarch's swell water with Cold War's waves and highlight lobes
check(qs['bo3_techset'] == 'water_shore_nonflat' and qs['rule_family'] == 'ocean_fft_stock', 'default: Treyarch\'s water_shore_nonflat (%s)' % qs['bo3_techset'])
fs, ms = convert.material_fields(qs, lambda n: None, {}, {})
check(not ms and fs['normalMap'] == 'i_t8_water_ocean_mp_offshore_far_n' and fs['colorMap03'] == 'i_t8_water_ocean_mp_offshore_d', 'default: Treyarch\'s open-ocean pictures, nothing to build')
check(fs['cg14_x'] == '0.09' and fs['cg14_z'] == '0.15' and fs['waterVertexGerstnerWaves'] == '0' and float(fs['waterVertexGerstnerWaveWavelength0']) > 1000, 'default: Cold War\'s highlight lobes; the map\'s swell written, switched OFF (stripes in BO3, 12-20)')
check(any('swell waves OFF' in x for x in convert.loud_lines([dict(name='sea', flags=qs['flags'])], {})), 'waves off: the export log says so')
os.environ['CWBO3_OCEAN_WAVES'] = 'on'
check(convert.material_fields(plan(), lambda n: None, {}, {})[0]['waterVertexGerstnerWaves'] == '1', 'CWBO3_OCEAN_WAVES=on: the swell back on')
os.environ.pop('CWBO3_OCEAN_WAVES', None)
check(abs(float(fs['cg10_x']) - 8192) < 1 and fs['cg11_y'] == '50' and fs['gNormalScale00'] == '0.02', 'default: Cold War\'s water_shore normal layers (mp_miami)')
q = plan(CWBO3_OCEAN_FFT='test')
k = q['constants']
check(q['bo3_techset'] == 'cw_ocean_fft' and q['custom_techset'] == 'cw_ocean_fft' and q['bo3_category'] == 'Geometry Custom', 'CWBO3_OCEAN_FFT=test: cw_ocean_fft (Geometry Custom)')
check([q['slots'][x]['recipe'] for x in ('normalMap', 'detailMap', 'colorMap10', 'colorMap11')] == ['ocean_fft'] * 4 and
      [q['slots'][x]['params']['cascade'] for x in ('normalMap', 'detailMap', 'colorMap10', 'colorMap11')] == [0, 1, 2, 3], 'Cold War\'s 4 cascades in normalMap / detailMap / colorMap10 / colorMap11 (not 03 / 05: mask slots, the linker drops the sea)')
check(abs(float(k['cg18_x']) - 2000 * 39.3701) < 1 and abs(float(k['cg18_w']) - 9 * 39.3701) < 0.1 and k['cg20_w'] == '0.5', 'cascade sizes in units, NormalScale.w 0.5 on the smallest')
check(k['cg28_x'] == '0.09' and k['cg28_z'] == '0.002025' and k['cg23_x'] == '0.15' and k['cg23_y'] == '0.85', 'Cold War\'s two highlight lobes carried by name')
check(k['cg24_x'] == '0.03125' and k['cg24_y'] == '0', 'refraction: 1/32 fade, bend 0 by default (the user\'s water refraction default)')
check(k['cg21_x'] == '16' and k['cg21_y'] == '8' and k['cg21_z'] == '128' and k['cg21_w'] == '4' and [float(k['cg19_' + c]) for c in 'xyzw'] == [36, 12, 8, 2.4] and k['cg23_w'] == '1',
      'atlas layout and loops = the bake, time scale 1')
check(all(('waterVertexGerstnerWaveWavelength%d' % i) in k for i in range(4)) and k['waterVertexGerstnerWaves'] == '0', '4 swell waves written, off by default')
check(all(float(k[x]) > 0 for x in ('cg10_x', 'cg11_x', 'cg12_x', 'cg14_x', 'cg15_w')), 'no 1 / 0 in the water_shore formulas')
check(any(x.startswith('LOST (not a picture slot): the boat-wake foam') for x in q['flags']) and any(x.startswith('TEST (not seen in game)') for x in q['flags']), 'LOST foam and TEST said')
check(any('cw_ocean_fft' in x and 'TEST' in x for x in convert.loud_lines([dict(name='sea', flags=q['flags'])], {})), 'on: the export log says the sea is translated (TEST)')
check(not any('unk_semantic' in x for x in q['flags']), 'the foam pictures are not reported as unknown semantics')
jobs, sem_of = {}, {}
fields, missing = convert.material_fields(q, lambda n: None, jobs, sem_of)
check(not missing and len(jobs) == 4 and all(v[0] == 'ocean_fft' and v[3] == 'normalMap' for v in jobs.values()), '4 picture jobs (normalMap), nothing missing')
check(fields['materialType'] == 'cw_ocean_fft' and fields['colorMap'] == '$white_diffuse', 'GDT: type and the colour map default')
check(fields['colorMap03'] == '$white_multimask' and fields['colorMap05'] == '$white_reveal', 'the stock mask slots get built-in mask pictures (12-20: a normal map or $white there and the linker drops the sea)')
defs = Path(convert.__file__).resolve().parents[1] / 'bo3_techsets' / 'techsetdefs_stable' / 'geometry_custom' / 'cw_ocean_fft.techsetdef'
decl = dict(re.findall(r'image = Image\( <(\w+),[^>]*> \)\s*semantic = "(\w+)"', defs.read_text(encoding='utf8')))
check(decl.get('colorMap10') == decl.get('colorMap11') == 'normalMap', 'the type declares colorMap10 / colorMap11 as normal maps')
q2 = plan(CWBO3_WATER_REFRACTION='1', CWBO3_OCEAN_FFT='test')
check(q2['constants']['cg24_y'] == '64', 'CWBO3_WATER_REFRACTION=1: Cold War\'s 64 px bend')
os.environ.pop('CWBO3_OCEAN_FFT', None)
os.environ.pop('CWBO3_WATER_REFRACTION', None)
os.environ['CWBO3_OCEAN_FFT'] = 'test'
vr, _ = convert.db_row('mc/mtl_p9_rus_vista_water_ocean_mp_black_sea')
qv = convert.plan(convert.enrich(convert.finish_material('mc/mtl_p9_rus_vista_water_ocean_mp_black_sea', 'ad1d3cf7fe1e58', {},
                                                         {k: dict(value=list(v), origin='greyhound_txt') for k, v in vr[2].items()})))
check(qv['bo3_techset'] == 'cw_ocean_fft' and qv['constants']['cg28_z'] == '0.002025', 'the vista sea (ad1d3cf7fe1e58, no foam) -> cw_ocean_fft too')
os.environ.pop('CWBO3_OCEAN_FFT', None)
q3 = convert.ocean_fft(dict(bo3_techset='lit', flags=[]), dict(name='x', techset='abc', settings={}))
check(q3['bo3_techset'] == 'lit' and not q3['flags'], 'other materials untouched')

# ---- shipped files, sea step ----
with tempfile.TemporaryDirectory() as t:
    used = package.place_techsets(t, ['"materialType" "cw_ocean_fft"'])
    got = sorted(p.relative_to(t).as_posix() for p in Path(t).rglob('*') if p.is_file())
    need = ['share/raw/techsetdefs_stable/geometry_custom/cw_ocean_fft.techsetdef', 'share/raw/shaders_stable/cw_ocean/cw_ocean_fft_ps.hlsl',
            'share/raw/shaders_stable/cw_ocean/cw_ocean_ps.hlsl', 'share/raw/shaders_stable/lib/silver_cw_lib_globals.hlsl',
            'share/raw/techsetdefs_stable_toolsgfx/geometry_custom/cw_ocean_fft.techsetdef', 'share/raw/shaders_stable_toolsgfx/cw_ocean/cw_ocean_ps.hlsl']
    check(used == ['cw_ocean_fft'] and all(x in got for x in need), 'the package brings the type, both shaders and the library (%d files)' % len(got))
check('cw_ocean_fft'.startswith(sea.SEA_TYPES), 'the sea step (world UVs for the swell) takes cw_ocean_fft')
# (same day) sea.corners skipped a false face-section match inside the vertex data (Hijacked's 102,787-vertex sea LOD0 kept Cold War's UVs)
import struct
fake = b'\x00' * 6 + b'\x2f\x56\x00\x00' + b'\x83\x93\x00\x00' + b'\x00' * 6 + b'\x2f\x56\x00\x00' + b'\x97\xb0\x00\x00' + struct.pack('<I', 70000) + b'\xd4\x1a\x01\x00' + struct.pack('<2f', 0.5, 0.25)
cs = sea.corners(fake)
check(len(cs) == 1 and cs[0][0] == 70000 and struct.unpack_from('<2f', fake, cs[0][1]) == (0.5, 0.25), 'sea.corners: a false match before the faces is skipped (u32 vertex index read)')

# ---- the shader ----
fxc = sorted(glob.glob(r'C:\Program Files (x86)\Windows Kits\10\bin\*\x64\fxc.exe'))
sh = HERE / 'bo3_techsets' / 'shaders_stable'
if not fxc:
    print('skip fxc: not on this PC')
else:
    for src, tools in (('cw_ocean_fft_ps', '0'), ('cw_ocean_fft_ps', '1'), ('cw_ocean_ps', '0'), ('cw_ocean_ps', '1')):
        with tempfile.TemporaryDirectory() as t:
            asm = Path(t) / 'a.asm'
            r = subprocess.run([fxc[-1], '/nologo', '/T', 'ps_5_0', '/E', 'ps_main', '/O3', '/I', str(sh), '/D', 'TOOLSGFX=' + tools, '/Fc', str(asm),
                                str(sh / 'cw_ocean' / (src + '.hlsl'))], capture_output=True, text=True)
            text = asm.read_text(encoding='latin1') if asm.is_file() else ''
            warn = [x for x in (r.stdout + r.stderr).splitlines() if 'warning' in x.lower()]
            check(r.returncode == 0 and not warn, '%s TOOLSGFX=%s compiles, no warnings%s' % (src, tools, '' if not warn else ': ' + warn[0][-160:]))
            if src == 'cw_ocean_fft_ps' and tools == '0':
                samp = re.findall(r'sample_l\S*\s+\S+,\s*\S+,\s*(t\d+)', text)
                check(sorted(samp) == ['t21', 't21', 't22', 't22', 't27', 't27', 't28', 't28'], 'the 4 atlases are each sampled twice (two frames): %s' % sorted(samp))
                stock = Path(os.environ.get('CWBO3_STOCK_WATER_SHORE_ASM') or '.')          # a disassembly of BO3's stock water_shore pixel shader
                if stock.is_file():
                    def sig(x):
                        m = re.search(r'// Input signature:\s*//\s*// Name.*?\n// -+.*?\n(.*?)//\s*\n', x, re.S)
                        return [tuple(l[2:].split()[:4][i] for i in (0, 1, 3)) for l in (m.group(1).splitlines() if m else []) if len(l[2:].split()) >= 4]
                    check(sig(text) == sig(stock.read_text(encoding='latin1')), 'input signature = the stock water_shore pixel shader\'s')
                else:
                    print('skip signature: no stock disassembly (set CWBO3_STOCK_WATER_SHORE_ASM to one)')

# ---- the card ----
app = card_text()
check(bool(app) and '"CWBO3_OCEAN_FFT", "Cold War FFT sea", [["", "Treyarch ocean + Cold War waves (default)"], ["test", "Our FFT shader (test)"], ["off", "Off"]]' in app,
      'card choice: Treyarch ocean (default) / our FFT shader (test) / off')
print('%d bad' % bad)
sys.exit(1 if bad else 0)
