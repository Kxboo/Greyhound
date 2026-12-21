"""(2026-12-16, the user on Drive: "why does those dirt road or tire marks look so shiny right now?") the skirt shader handed BO3's gloss packing
a 0 where BO3's own lit types hand the normal map's third channel (gbuffer_common.hlsl: GBuffer_PackGloss(gloss, GBuffer_DecodeNormal(n, h).w),
gbuffer.hlsl: w = min((z h)^2 / 3, 1)): Drive's dirt road went from gloss 1.7 (lit_plus) to 17 of 17 (a mirror). The template now computes that
term from the normal map and hands it over, faded out where the terrain's own surface takes over."""
import math
import sys
from pathlib import Path
PLUG = Path(__file__).resolve().parents[1]
t = (PLUG / 'bo3_techsets' / 'templates' / 'cw_skirt.hlsl').read_text(encoding='utf8')
bad = 0


def ok(cond, what):
    global bad
    print(('ok   ' if cond else 'BAD  ') + what)
    bad += 0 if cond else 1


ok('float modelVar = min((baseTex.z * baseNormalHeight) * (baseTex.z * baseNormalHeight) * (1.0 / 3.0), 1.0);' in t, "the normal map's term, as BO3 decodes it")
ok('float4(0, 0, 1, outVar), outGloss, float2(0, 1));' in t and 'float4(0, 0, 1, 0), outGloss' not in t, 'handed to the gloss packing (no longer 0)')
ok('outVar = lerp(modelVar, 0.0, w);' in t, 'faded out where the terrain takes over (the terrain shader hands 0)')
ok('float modelVar = 0.0;' in t, 'the mix types keep what they had (not read yet), said in the template')


def pack(g, n):          # BO3's GBuffer_PackGloss, back in 0..17
    p = max(math.log2(2 ** (-17 * min(max(g / 17.0, 0), 1)) + n) * -1 / 17.0, 0) * 0.49755621 + 0.00146627566
    return (p - 0.00146627566) / 0.49755621 * 17
z = 0.953          # Drive's road normal map, mean third channel
ok(abs(pack(17, min(z * z / 3, 1)) - 1.68) < 0.05 and abs(pack(17, 0) - 17) < 1e-6, 'Drive road: %.2f with the term, %.0f without' % (pack(17, min(z * z / 3, 1)), pack(17, 0)))
print('%d bad' % bad)
sys.exit(1 if bad else 0)
