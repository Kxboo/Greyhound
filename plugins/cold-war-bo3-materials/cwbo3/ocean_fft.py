"""Cold War's FFT ocean for Black Ops 3 (2026-12-19, mp_black_sea = Armada; mp_hijacked_rm uses the same material, preset and shaders).

WHAT COLD WAR DOES (decoded offline: research\\armada_water_20261219\\README.md; the shaders are byte-identical on both maps)
    The wave preset (worldspawn pwi = wave_mp_black_sea) is compiled into the map's gfx_map record, 60 bytes at +0x660 (DECODED 12-19, identical on
    both maps, all 0 on maps without an FFT sea):
        enabled 1 | seed 1234 | cascade sizes 2000 225 100 9 (m) | wind direction 0.5236 rad (30 deg) | wind dependency 0.985 |
        wind speed 12 m/s | 3 (wave height, m: a 12 m/s fully developed sea has Hs 3.1 m) | choppiness 4 3.25 2.25 1.75 | 0.5 (not known)
    The engine builds a starting spectrum H0 per cascade (on the CPU: no compute shader in the game does it; seeded by 1234), then every frame a
    compute shader (core_bootstrap, decoded) animates it: k = (2 pi / size) (m, n), omega = sqrt(9.80665 k (1 + (k / 370)^2)) (deep water + the
    capillary term), h(k, t) = h0(k) e^(i omega t) + conj(h0(-k)) e^(-i omega t); FFTs give Height, Displacement, Slope, Jacobian per cascade.
    The two sea materials (mc/mtl_p9_rus_water_ocean_mp_black_sea, techset c2b006b52be1c05, with boat-wake foam; the vista sea
    mc/mtl_p9_rus_vista_water_ocean_mp_black_sea, ad1d3cf7fe1e58, the same pixel shader without foam) read per pixel at the UNDISPLACED world xy:
        S = sum_i Slope_i * waterWavesCascadeFFT_NormalScale_i, J = sum_i ChoppinessFactor_i * Jacobian_i, N = normalize(-S / (1 + J), 1)
    Sun highlight: two GGX lobes (alpha 0.09 / 0.002025, weights 0.15 / 0.85), Fresnel 0.02 + 0.98 (1-c)^5; refraction 64 px over 32 units.

WHAT BLACK OPS 3 GETS (the cw_ocean_fft material type, bo3_techsets: BO3's own water_shore vertex stage + our pixel shader)
    BO3 cannot run an FFT per frame, so this module runs the same FFT ONCE, at export time, with the decoded preset: 4 cascades of Cold War's sizes,
    Cold War's dispersion and choppiness, 128 frames of one loop each (every frequency rounded to whole turns per loop: a seamless loop), packed
    in 16 x 8 atlases of 128-pixel cells (120 pixels of ocean + 4 wrapped on every side, so mip maps 0..3 never mix frames). Each texel holds that
    cascade's normal with Cold War's choppy correction (slope / (1 + choppiness x Jacobian)), as a BO3 normal map. The pixel shader blends the two
    frames around the current time, sums the 4 cascades' slopes x NormalScale and lights them with Cold War's lobes. The swell is BO3's own
    Gerstner waves (4), fitted to the same spectrum.

    NOT KNOWN (REVIEW): the starting spectrum's formula (it is made on the CPU, in code we do not read): a Phillips spectrum is used, the one a
    "wind dependency" setting belongs to (Tessendorf; NVIDIA WaveWorks: waves against the wind x (1 - dependency)), scaled so the significant
    wave height is the preset's 3 m; the random numbers differ from Cold War's (same statistics, not the same waves); the last field (0.5).
    LOST: the boat-wake foam (engine, at run time), the sea-scattering colour tables (engine), the probe / SSR reflection (a sky sheen instead).
"""
import json
import math
from pathlib import Path

import numpy as np

G = 9.80665              # m / s^2: Cold War's update shader
KM = 370.0               # rad / m: Cold War's capillary term, omega^2 = g k (1 + (k / KM)^2)
INCH = 39.3701           # Black Ops 3 units per metre
RULES = Path(__file__).resolve().parents[1] / 'rules' / 'cw_ocean_fft.json'

# wave_mp_black_sea as decoded from the gfx_map (rules/cw_ocean_fft.json repeats it; the file wins). The bake's own choices are marked.
DEFAULT_PRESET = {
    'name': 'wave_mp_black_sea (decoded from the gfx_map of mp_black_sea / mp_hijacked_rm)',
    'spectrum': 'phillips',        # OUR choice: Cold War builds its spectrum on the CPU (formula not read)
    'seed': 1234,                  # Cold War's seed; our random generator is not Cold War's
    'wind_dir_deg': 30.0,          # 0.523599 rad
    'wind_dependency': 0.985,      # waves running against the wind x (1 - 0.985)
    'wind_speed': 12.0,            # m/s
    'wave_height_m': 3.0,          # the field after the wind speed: taken as the significant wave height (REVIEW)
    'time_scale': 1.0,             # the last field is 0.5 (meaning not known): try 0.5 here if the waves run too fast
    'small_wave_m': 0.0,           # Phillips small-wave suppression length (none)
    'n': 120,                      # ocean pixels per cell (FFT size): ours (Cold War's is not known)
    'gutter': 4,
    'cols': 16,
    'rows': 8,                     # 128 frames per loop
    'cascades': [                  # Cold War's sizes and choppiness; loop and the k band each cascade keeps (to the next cut) are ours
        {'domain_m': 2000.0, 'choppiness': 4.0, 'period_s': 36.0, 'cut_k': 0.094},
        {'domain_m': 225.0, 'choppiness': 3.25, 'period_s': 12.0, 'cut_k': 0.84},
        {'domain_m': 100.0, 'choppiness': 2.25, 'period_s': 8.0, 'cut_k': 1.88},
        {'domain_m': 9.0, 'choppiness': 1.75, 'period_s': 2.4, 'cut_k': 1.0e9},
    ],
    'swell_share': 0.8,            # part of the biggest cascade's energy the 4 Gerstner waves carry
    'swell_max_wavelength': 6000.0,  # units (BO3's asset editor clamps to 1,024 when a value is edited there; Miami's 5,250 linked and showed)
}
CASCADES = 4


def preset():
    """the bake settings: rules/cw_ocean_fft.json 'preset' over DEFAULT_PRESET"""
    p = dict(DEFAULT_PRESET)
    try:
        p.update(json.loads(RULES.read_text(encoding='utf8')).get('preset') or {})
    except (OSError, ValueError):
        pass
    return p


def omega(k):
    return np.sqrt(G * k * (1.0 + (k / KM) ** 2))


def phillips(kx, ky, pr):
    """Phillips spectrum shape (Tessendorf) with the wind dependency, unscaled: exp(-1 / (k L)^2) / k^4 (k.w)^2, L = V^2 / g"""
    k = np.hypot(kx, ky)
    kk = np.where(k > 0, k, 1.0)
    L = float(pr['wind_speed']) ** 2 / G
    a = math.radians(float(pr['wind_dir_deg']))
    c = (kx * math.cos(a) + ky * math.sin(a)) / kk
    p = np.exp(-1.0 / (kk * L) ** 2) / kk ** 4 * c * c
    p = np.where(c < 0, p * (1.0 - float(pr['wind_dependency'])), p)
    l = float(pr.get('small_wave_m') or 0.0)
    if l > 0:
        p = p * np.exp(-(kk * l) ** 2)
    return np.where(k > 0, p, 0.0)


def _grid(c, pr):
    cas = pr['cascades'][c]
    n, L = int(pr['n']), float(cas['domain_m'])
    k1 = 2.0 * math.pi * np.fft.fftfreq(n, L / n)
    KX, KY = np.meshgrid(k1, k1, indexing='xy')          # [y, x]
    K = np.hypot(KX, KY)
    k_lo = 0.0 if c == 0 else float(pr['cascades'][c - 1]['cut_k'])
    band = (K >= k_lo) & (K < float(cas['cut_k'])) & (K > 0)
    return KX, KY, K, band, (2.0 * math.pi / L) ** 2


_SCALE = {}


def height_scale(pr):
    """the Phillips amplitude that gives the preset's significant wave height (Hs = 4 sqrt(variance)) over all cascades' bands"""
    key = json.dumps(pr, sort_keys=True)
    if key not in _SCALE:
        var = 0.0
        for c in range(len(pr['cascades'])):
            KX, KY, K, band, dk2 = _grid(c, pr)
            var += float(np.sum(phillips(KX, KY, pr) * band) * dk2)
        hs = float(pr['wave_height_m'])
        _SCALE[key] = (hs / 4.0) ** 2 / var if var > 0 else 0.0
    return _SCALE[key]


def bake_cascade(c, pr=None):
    """-> (atlas uint8 (rows*cell, cols*cell, 3), stats dict) for cascade c: the cascade's normal (choppy-corrected) per frame"""
    pr = pr or preset()
    cas = pr['cascades'][c]
    n, g, cols, rows = int(pr['n']), int(pr['gutter']), int(pr['cols']), int(pr['rows'])
    frames, cell = cols * rows, n + 2 * g
    T = float(cas['period_s'])
    KX, KY, K, band, dk2 = _grid(c, pr)
    rng = np.random.default_rng(int(pr['seed']) * 16 + c)
    xi = (rng.standard_normal((n, n)) + 1j * rng.standard_normal((n, n))) / math.sqrt(2.0)
    h0 = xi * np.sqrt(phillips(KX, KY, pr) * height_scale(pr) * dk2 / 2.0) * band
    h0m = np.conj(h0[(-np.arange(n)) % n][:, (-np.arange(n)) % n])          # h0(-k)
    w0 = 2.0 * math.pi / T
    wq = np.maximum(np.rint(omega(K) / w0), 1.0) * w0          # whole turns per loop: the ocean repeats every T seconds
    t = (np.arange(frames) * T / frames)[:, None, None]
    h = h0[None] * np.exp(-1j * wq[None] * t) + h0m[None] * np.exp(1j * wq[None] * t)          # waves travel toward +k (downwind)
    kk = np.where(K > 0, K, 1.0)
    scale = float(n * n)

    def field(mult):
        return np.fft.ifft2(mult[None] * h, axes=(1, 2)).real * scale
    sx, sy = field(1j * KX), field(1j * KY)
    lam = float(cas['choppiness'])
    jxx, jyy = field(KX * KX / kk), field(KY * KY / kk)
    cx, cy = sx / np.maximum(1.0 + lam * jxx, 0.25), sy / np.maximum(1.0 + lam * jyy, 0.25)          # Cold War's -S / (1 + J)
    nz = 1.0 / np.sqrt(1.0 + cx * cx + cy * cy)
    rgb = np.stack([-cx * nz, -cy * nz, nz], axis=-1) * 0.5 + 0.5
    rgb = np.clip(np.rint(rgb * 255.0), 0, 255).astype(np.uint8)
    atlas = np.zeros((rows * cell, cols * cell, 3), np.uint8)
    for f in range(frames):
        r, q = divmod(f, cols)
        atlas[r * cell:(r + 1) * cell, q * cell:(q + 1) * cell] = np.pad(rgb[f], ((g, g), (g, g), (0, 0)), mode='wrap')
    stats = dict(cascade=c, domain_m=float(cas['domain_m']), period_s=T, frames=frames, choppiness=lam, modes=int(band.sum()),
                 height_rms_m=float(np.sqrt(np.mean(field(np.ones_like(KX)) ** 2))), slope_var=float(np.mean(cx * cx + cy * cy)),
                 slope_max=float(np.max(np.hypot(cx, cy))), folded=float(np.mean((1.0 + lam * np.minimum(jxx, jyy)) < 0.25)))
    return atlas, stats


_ATLAS = {}


def atlas_image(params):
    """images.convert's 'ocean_fft' recipe: params {'cascade': c, 'preset': {...}} -> PIL image (RGB, a BO3 normal map)"""
    from PIL import Image
    c = int(params['cascade'])
    pr = dict(preset(), **(params.get('preset') or {}))
    key = (c, json.dumps(pr, sort_keys=True))
    if key not in _ATLAS:
        _ATLAS[key] = bake_cascade(c, pr)[0]
    return Image.fromarray(_ATLAS[key], 'RGB')


def swell(pr=None):
    """4 Gerstner waves for BO3's water_shore vertex stage, fitted to the biggest cascade's spectrum: [(angle deg, wavelength units,
    amplitude units, speed field, steepness)]. Speed 100 = deep-water speed on this type (its frequency is x 0.01, the Miami cw_ocean note)."""
    pr = pr or preset()
    L = float(pr['wind_speed']) ** 2 / G
    lp = 2.0 * math.pi * L * math.sqrt(2.0)          # the Phillips peak (k = 1 / (L sqrt 2)), m
    KX, KY, K, band, dk2 = _grid(0, pr)
    m0 = float(np.sum(phillips(KX, KY, pr) * band) * dk2) * height_scale(pr)          # the biggest cascade's height variance (m^2)
    a = math.sqrt(2.0 * float(pr['swell_share']) * m0 / 4.0) * INCH
    out = []
    for frac, turn in ((1.0, 0.0), (0.77, -23.0), (0.61, 17.0), (0.47, -9.0)):
        lam = min(lp * frac * INCH, float(pr['swell_max_wavelength']))
        out.append(((float(pr['wind_dir_deg']) + turn) % 360.0, lam, a, 100.0, 0.5))
    return out


def gdt_constants(cw, pr=None):
    """the cw_ocean_fft GDT fields from the Cold War material's constants (cw: name -> [floats], from the material database / Greyhound)
    -> ({field: text}, [notes])"""
    pr = pr or preset()
    rules = {}
    try:
        rules = json.loads(RULES.read_text(encoding='utf8'))
    except (OSError, ValueError):
        pass
    look = dict({'deep_srgb': [0.05, 0.13, 0.16], 'absorb_units': 80.0, 'sheen_srgb': [0.58, 0.66, 0.74], 'sheen_strength': 1.0,
                 'highlight_strength': 1.0, 'highlight_clamp': 8.0}, **(rules.get('look') or {}))

    def v(name, n, d):
        x = list(cw.get(name) or [])
        return [float(x[i]) if i < len(x) else d[i] for i in range(n)]
    ns = v('waterWavesCascadeFFT_NormalScale', 4, [1.0, 1.0, 1.0, 0.5])
    s1 = v('waterWavesCascadeFFT_SpecularConstants_1', 4, [0.3, 0.045, 0.2, 0.98])
    s2 = v('waterWavesCascadeFFT_SpecularConstants_2', 4, [0.09, 0.002025, 0.15, 0.85])
    di = v('waterWavesCascadeFFT_Distortion', 4, [0.03125, 64.0, 1.0, 196.0])
    cas = pr['cascades']
    var = [bake_cascade(c, pr)[1]['slope_var'] for c in range(len(cas))]
    f = {}

    def put(cg, vals):
        for comp, x in zip('xyzw', vals):
            f['%s_%s' % (cg, comp)] = '%.9g' % x
    put('cg18', [float(c['domain_m']) * INCH for c in cas])
    put('cg19', [float(c['period_s']) for c in cas])
    put('cg20', ns)          # Cold War's NormalScale, all 4 cascades
    put('cg21', [float(pr['cols']), float(pr['rows']), float(int(pr['n']) + 2 * int(pr['gutter'])), float(pr['gutter'])])
    put('cg22', var)
    put('cg23', [s2[2], s2[3], float(look['highlight_clamp']), float(pr.get('time_scale', 1.0))])
    put('cg24', [di[0], di[1], 1.0, di[3]])          # z 1: Cold War also scales the vertical offset by N.V
    put('cg26', list(look['deep_srgb'])[:3] + [float(look['absorb_units'])])
    put('cg27', list(look['sheen_srgb'])[:3] + [float(look['sheen_strength'])])
    put('cg28', [s2[0], 0.02, s2[1], float(look['highlight_strength'])])          # lobe A alpha, F0 (Cold War 0.02 + 0.98 (1-c)^5), lobe B alpha
    put('cg29', [0.0, 0.0, 0.0, 0.0])          # no-seabed test off (the open sea has no seabed in view), debug view 0
    put('cg30', [1.0, 0.0, 0.0, 0.0])          # world normal frame
    notes = ['FFT sea: wave preset %s: cascades %s m, wind %g m/s from %g deg, dependency %g, Hs %g m, choppiness %s; Cold War\'s own constants by name: '
             'NormalScale %s -> cg20, highlight lobes alpha %g / %g weights %g / %g -> cg28 / cg23, refraction 1/%g units, %g px -> cg24 '
             '(SpecularConstants_1 %s = its probe-reflection roughness: no probe reflection here)' % (
                 pr.get('name', ''), ' / '.join('%g' % float(c['domain_m']) for c in cas), float(pr['wind_speed']), float(pr['wind_dir_deg']),
                 float(pr['wind_dependency']), float(pr['wave_height_m']), ' / '.join('%g' % float(c['choppiness']) for c in cas),
                 ' '.join('%g' % x for x in ns), s2[0], s2[1], s2[2], s2[3], 1.0 / di[0] if di[0] else 0, di[1], ' '.join('%g' % x for x in s1))]
    return f, notes
