// cw_ocean: Cold War's sea for Black Ops 3, lit pass pixel shader. Two material types use this file:
//   cw_ocean      (2026-12-04, Miami's near sea; research\ocean_miami\cw_ocean_shader; seen in game, "almost perfect" + the 7:40 am
//                 anti-flicker version): normals from the three scrolling normal-map layers of BO3's water_shore.
//   cw_ocean_fft  (2026-12-19, Armada mp_black_sea / Hijacked mp_hijacked_rm; cw_ocean_fft_ps.hlsl defines CW_OCEAN_FFT 1 and includes this
//                 file; NOT SEEN IN GAME YET): normals from Cold War's FFT ocean, baked by the plug-in (cwbo3\ocean_fft.py) with the map's
//                 decoded wave preset into four atlases (Cold War's 4 cascades) of 128 looping frames; Cold War's two highlight lobes.
//
// Vertex stage: BO3's own water_shore (nonflat) vertex shader, unchanged (Gerstner waves, scrolling normal UVs). This pixel shader reads
// exactly its outputs (the stock water_shore pixel shader's input signature, register for register).
//
// Translated from Cold War's lit passes (Miami research/ocean_miami/disasm/7365e9ec77af0bd6.txt; the FFT sea
// research/armada_water_20261219/shaders/fft_ps.txt): the refraction of the scene below (cg24: 1 / fade depth, strength in 1080p pixels),
// the water depth from the opaque depth buffer (world units) and the no-seabed test (cg29.xy).
// THE LOOK (every number is a GDT field):
//   colour = lerp(scene below, deepColor, 1 - exp(-path / absorbDist)) + sheenColor * sheenStrength * Fresnel(N, V, F0)
//            + a clamped sun / moon highlight; then BO3's own fog (transcribed from stock water_shore) and exposure.
//   cg26 xyz deepColor (sRGB 0..1), w absorbDist (units)
//   cg27 xyz sheenColor (sRGB 0..1), w sheenStrength
//   cg28 cw_ocean: x highlight roughness (0.08), y F0 (0.02), z -, w highlight strength
//        cw_ocean_fft: x lobe A alpha (Cold War 0.09), y F0 (0.02), z lobe B alpha (0.002025), w highlight strength
//   cg29 x no-seabed world z, y its path (0 = test off), z -, w DEBUG VIEW
//   cg30 x normal frame (1 world, 0 vertex)
//   cw_ocean_fft only (4 cascades: big .. small = x y z w): cg18 cascade sizes (units) | cg19 loop seconds | cg20 cascade normal strength
//   (Cold War NormalScale) | cg21 atlas columns, rows, cell pixels, gutter pixels | cg22 cascade slope variance (the bake) |
//   cg23 x lobe A weight (0.15), y lobe B weight (0.85), z highlight clamp (x the light), w time scale (1)
// Debug views (cg29_w, link-only): 0 normal | 1 refracted scene | 2 water without sheen / highlight | 3 no fog | 4 water path
// (grey, 256 = white) | 5 Fresnel | 6 sheen only | 7 fog amount | 8 highlight only | 9 normal (colour) | 10 no-seabed mask |
// 11 (fft) the cascades' fade (r g b = cascade 0 1 2 kept; 12 = cascade 3) | 99 four views in 512-unit bands along world x: normal, Fresnel,
// refracted scene, water path.
#include "lib/silver_cw_lib_globals.hlsl"

#ifndef CW_OCEAN_FFT
#define CW_OCEAN_FFT 0
#endif

// Registers: material resources keep clear of the ones BO3 reserves for its own code / lighting resources in every lit pixel shader
// (s0 s2 s4 s13; t4..t20, t23, t31, t35, t36, t42..t45: seen in all stock water_shore / lit_water_sim shaders); the floatZ and the
// resolved scene sit where the stock water shaders have them (t29, t30).
SamplerState normalSampler : register(s1);
SamplerState colorSampler : register(s3);
SamplerState bilinearClamp : register(s5);
SamplerState bilinearTile : register(s6);

Texture2D<float4> normalMap : register(t21);      // normalMap  (cw_ocean: Cold War normalMap | fft: cascade 0 atlas)
Texture2D<float4> normalMapHi : register(t22);    // detailMap  (cw_ocean: Cold War normalMapHi, used twice | fft: cascade 1 atlas)
Texture2D<float4> noiseMap : register(t24);       // colorMap03 (cw_ocean: Cold War noiseMap, the refraction distortion | fft: bound, not used)
Texture2D<float4> controlMap : register(t25);     // colorMap08 (water_shore_base: bound, not used)
Texture2D<float4> colorMap : register(t0);        // colorMap   (water_shore_base Shore Map: bound, not used)
Texture2D<float4> maskMap : register(t26);        // colorMap05 (cw_ocean: water_shore_base foam mask, bound, not used)
#if CW_OCEAN_FFT
// (2026-12-20, Hijacked's first link) cascades 2 and 3 in slots of their own: the stock noiseMap / maskMap slots take mask pictures only, the
// linker refused the normal maps there ("has a mismatched usage") and then the whole material ("there is no techset"). Radiant does not check it.
Texture2D<float4> cwOceanFFTMap2 : register(t27);  // colorMap10 (cascade 2 atlas)
Texture2D<float4> cwOceanFFTMap3 : register(t28);  // colorMap11 (cascade 3 atlas)
#endif
#if !TOOLSGFX
Texture2D<float4> ifloatZScene : register(t29);   // CodeTexture( "floatZSampler" )
Texture2D<float4> iResolveScene : register(t30);  // CodeTexture( "resolvedPostSun" )
#endif

float4 normalScaleLoHi;
float4 cwOceanRefraction;   // x 1 / refraction fade depth, y strength in 1080p pixels, z (fft) 1 = the vertical part x N.V as Cold War, w -
#if !CW_OCEAN_FFT
float4 cwOceanNoise;        // x 1 / noise tile in world units (1/60), y z scroll per second (0, -0.15), w -
#endif
float4 cwOceanAbsorb;       // xyz deepColor (sRGB 0..1), w absorbDist (world units of water to reach it)
float4 cwOceanScatter;      // xyz sheenColor (sRGB 0..1), w sheenStrength
float4 cwOceanSpecular;     // see the top (cg28)
float4 cwOceanDeep;         // x world z: what is seen below it through the sea is not a seabed (the vista sea plane, far terrain),
                            // y the water path used there (deep: in-scatter colour only); y <= 0 switches the test off,
                            // z -, w DEBUG VIEW (see the top)
float4 cwOceanFrame;        // x 1 = world tangent frame (default in the GDT), 0 = the vertex tangent frame; y z w -
#if CW_OCEAN_FFT
float4 cwOceanFFTDomain;    // cg18 the 4 cascade sizes in world units (Cold War 2000 / 225 / 100 / 9 m)
float4 cwOceanFFTLoop;      // cg19 seconds of one loop per cascade
float4 cwOceanFFTScale;     // cg20 normal strength per cascade (Cold War's waterWavesCascadeFFT_NormalScale 1 1 1 0.5)
float4 cwOceanFFTAtlas;     // cg21 x columns (16), y rows (8), z cell pixels (128), w gutter pixels (4)
float4 cwOceanFFTVariance;  // cg22 slope variance of each cascade (the bake): becomes roughness where that cascade is too small to draw
float4 cwOceanLobes;        // cg23 x lobe A weight (0.15), y lobe B weight (0.85), z highlight clamp (x the light), w time scale (1)
#endif

struct CwOceanInput
{
    float4 position : SV_POSITION;
    float3 color : COLOR0;
    float colorAlpha : COLOR1;
    float2 uv : TEXCOORD0;
    float2 shoreUV : TEXCOORD6;
    float3 normal : TEXCOORD1;
    float waveFoam : TEXCOORD9;
    float3 tangent : TEXCOORD2;
    float3 bitangent : TEXCOORD3;
    float3 offPosition : OFFPOSITION0;
    float4 foamUV01 : TEXCOORD7;
    float4 foamUV23 : TEXCOORD8;
    float2 normalUVLo : TEXCOORD10;
    float4 normalUVHi : TEXCOORD11;
};

// BO3's float depth (floatZ and SV_Position.z) -> view depth, as the stock water shaders decode it
float CwOcean_ViewDepth(float d)
{
    float t = d >= 0.984375 ? d * 64.0 - 63.0 : d * 1.015873;
    return 1.0 / max(t, 1e-8);
}

float3 CwOcean_CameraPosition()
{
#if TOOLSGFX
    return gScene.wldCameraPosition;
#else
    return eyeOffset.xyz;
#endif
}

#if CW_OCEAN_FFT
// One cascade of the baked FFT ocean -> its slope (dh/dx, dh/dy) at this world point, Cold War's choppy correction already in the bake.
// The atlas: frame f of the loop sits in cell (f mod columns, f / columns); each cell is the cascade's ocean tile (cell - 2 gutter pixels)
// with `gutter` pixels of the same tile wrapped around it, so mip maps 0..3 (cells and gutters both multiples of 8) never mix two frames.
// Past mip 3 the cascade fades out (an ocean's mean slope is 0) and its slope variance goes into the roughness instead (Cold War's
// wavesCascadeFFT_Variance does the same job). The two frames around the current time are blended.
float2 CwOcean_FFTSlope(Texture2D<float4> atlas, float2 worldXY, float domain, float loopSeconds, float strength, float variance,
                        inout float lostVariance, out float kept)
{
    float cols = max(cwOceanFFTAtlas.x, 1.0);
    float frames = max(cwOceanFFTAtlas.x * cwOceanFFTAtlas.y, 1.0);
    float cell = cwOceanFFTAtlas.z;
    float gutter = cwOceanFFTAtlas.w;
    float content = cell - 2.0 * gutter;
    float2 atlasSize = float2(cwOceanFFTAtlas.x, cwOceanFFTAtlas.y) * cell;
    float2 uv = worldXY / max(domain, 1.0);
    float2 du = ddx(uv) * content;
    float2 dv = ddy(uv) * content;
    float lod = 0.5 * log2(max(max(dot(du, du), dot(dv, dv)), 1e-10));
    kept = saturate(4.0 - lod);
    lostVariance += (1.0 - kept) * variance * strength * strength;
    float t = GetTime() * cwOceanLobes.w / max(loopSeconds, 0.01) * frames;
    float f0 = floor(t);
    float blend = t - f0;
    f0 -= frames * floor(f0 / frames);
    float f1 = f0 + 1.0 >= frames ? 0.0 : f0 + 1.0;
    float2 inCell = gutter + frac(uv) * content;
    float2 c0 = float2(f0 - cols * floor(f0 / cols), floor(f0 / cols)) * cell;
    float2 c1 = float2(f1 - cols * floor(f1 / cols), floor(f1 / cols)) * cell;
    float level = clamp(lod, 0.0, 3.0);
    float2 a = atlas.SampleLevel(normalSampler, (c0 + inCell) / atlasSize, level).xy;
    float2 b = atlas.SampleLevel(normalSampler, (c1 + inCell) / atlasSize, level).xy;
    float2 nxy = lerp(a, b, blend) * 2.0 - 1.0;
    float nz = sqrt(saturate(1.0 - dot(nxy, nxy)));
    return -nxy / max(nz, 0.2) * strength * kept;          // the normal (-sx, -sy, 1) / |..| back to the slope
}

// GGX distribution
float CwOcean_GGX(float NdotH, float a2)
{
    float den = NdotH * NdotH * (a2 - 1.0) + 1.0;
    return a2 / (M_PI * den * den);
}
#endif

#if !TOOLSGFX
// BO3 fog: the stock water_shore lit pixel shader's last block (water_shore.hlsl ps, cb2 rows 3..16 = LightingGlobals.fogConstants)
float3 CwOcean_Fog(float3 color, float3 offPosition, out float fogAmount)
{
    fogAmount = 0.0;
    float dist2 = dot(offPosition, offPosition);
    float dist = sqrt(dist2);
    float3 viewDir = offPosition * rsqrt(max(dist2, 1e-12));
    CoreFogConstants f = fogConstants;
    float3 result = color;
    if (f.atmosphereExtinctionIntensity > 0.0)
    {
        float3 ext = float3(1.0, 1.0, 1.0);
        if (f.blendAmount > 0.0)
        {
            float2 dd = (dist * f.atmospherefogdistancedensityscale + f.atmospherefogdistanceoffset) * f.atmospherefogdensityatcamera;
            float2 h = offPosition.z * f.atmospherefogheightdensityscale;
            float2 hh = dd * ((1.0 - exp2(h * -1.442695)) / h);
            dd = abs(offPosition.z) > 0.01 ? hh : dd;
            float3 e0 = exp2(dd.x * f.atmosphereTotalDensity);
            float3 e1 = exp2(dd.y * f.atmosphereTotalDensity);
            ext = lerp(e0, e1, f.blendAmount);
        }
        else
        {
            float d0 = (dist * f.atmospherefogdistancedensityscale.x + f.atmospherefogdistanceoffset.x) * f.atmospherefogdensityatcamera.x;
            float h = offPosition.z * f.atmospherefogheightdensityscale.x;
            float hh = (1.0 - exp2(h * -1.442695)) / h * d0;
            d0 = abs(offPosition.z) > 0.01 ? hh : d0;
            ext = exp2(d0 * f.atmosphereTotalDensity);
        }
        ext = saturate(ext * f.atmosphereExtinctionIntensity + 1.0 - f.atmosphereExtinctionIntensity);
        float cosT = dot(f.wldSunFogDir, -viewDir);
        float g = f.atmosphereMieSchlickK;
        float k = 1.0 - g * cosT;
        float mie = (1.0 - g * g) / (k * k * 12.566371);
        float haze = saturate((dist - f.atmospherehazebasedist) * f.atmospherehazefadedist) * mie;
        float c = saturate(cosT);
        float ray = f.atmospheresunstrength * ((c * c + 1.0) * 0.059683 - 1.0) + 1.0;
        float3 inscatter = (ray * f.atmosphereRayleighDensity + haze * f.atmosphereMieDensity) * f.atmosphereInScatterIntensity;
        result = color * ext + inscatter * (1.0 - ext);
        fogAmount = 1.0 - dot(ext, float3(0.333333, 0.333333, 0.333334));
    }
    else
    {
    float hz = offPosition.z * f.heightFalloff;
    float x = f.heightFalloff * offPosition.z + f.K0;
    bool flat = abs(hz) < 0.0001;
    float e = exp2(min(x, 64.0) * 1.442695);
    float y = (x < 0.0 ? e : x + 1.0) - f.K0b;
    float density = flat ? saturate(f.K0b) : y / hz;
    float amount = 1.0 - min(exp2(density * f.expMul * dist + f.expAdd), 1.0);
    float s = saturate(f.sunFogAngles.y * dot(f.wldSunFogDir, viewDir) + f.sunFogAngles.x);
    float4 fogCol = lerp(f.sunFogColor, f.fogColor, s);
    result = lerp(color, fogCol.rgb, amount * fogCol.a);
    fogAmount = amount * fogCol.a;
    }
    return result;
}
#endif

float4 ps_main(CwOceanInput p, bool frontFace : SV_IsFrontFace) : SV_TARGET0
{
    float3 worldPos = p.offPosition + CwOcean_CameraPosition();
    float3 n0 = normalize(p.normal);
    float3 T = normalize(p.tangent);
    float3 Bt = normalize(p.bitangent);
    if (cwOceanFrame.x > 0.5)
    {
        n0 = float3(0.0, 0.0, 1.0);
        T = float3(1.0, 0.0, 0.0);
        Bt = float3(0.0, 1.0, 0.0);
    }
#if CW_OCEAN_FFT
    // Cold War's FFT normal: N = normalize(-S / (1 + J), 1), S = the 4 cascades' slopes x NormalScale (the choppy 1 / (1 + J) is in the bake)
    float lostVariance = 0.0;
    float4 kept;
    float2 S = CwOcean_FFTSlope(normalMap, worldPos.xy, cwOceanFFTDomain.x, cwOceanFFTLoop.x, cwOceanFFTScale.x, cwOceanFFTVariance.x, lostVariance, kept.x)
             + CwOcean_FFTSlope(normalMapHi, worldPos.xy, cwOceanFFTDomain.y, cwOceanFFTLoop.y, cwOceanFFTScale.y, cwOceanFFTVariance.y, lostVariance, kept.y)
             + CwOcean_FFTSlope(cwOceanFFTMap2, worldPos.xy, cwOceanFFTDomain.z, cwOceanFFTLoop.z, cwOceanFFTScale.z, cwOceanFFTVariance.z, lostVariance, kept.z)
             + CwOcean_FFTSlope(cwOceanFFTMap3, worldPos.xy, cwOceanFFTDomain.w, cwOceanFFTLoop.w, cwOceanFFTScale.w, cwOceanFFTVariance.w, lostVariance, kept.w);
    float3 N = normalize(n0 - S.x * T - S.y * Bt);
#else
    // normal: Cold War's / BO3's three-layer composition (normalScaleLoHi), world frame by default (cwOceanFrame.x = 1)
    float2 lo = normalMap.Sample(normalSampler, p.normalUVLo).xy;
    float2 hi0 = normalMapHi.Sample(normalSampler, p.normalUVHi.xy).xy;
    float2 hi1 = normalMapHi.Sample(normalSampler, p.normalUVHi.zw).xy;
    float2 d = lo * normalScaleLoHi.x + normalScaleLoHi.y + (hi0 + hi1) * normalScaleLoHi.z + 2.0 * normalScaleLoHi.w;
    float3 N = normalize(n0 + d.x * T + d.y * Bt);
    float lostVariance = 0.0;
#endif
    // (12-04 7:45 am, user: "a flickering issue on the material") anti-aliasing of the ripples: how much the normal changes across this pixel
    // (screen-space derivatives, Kaplanyan 2016 / Tokuyoshi). It widens the highlight and calms the Fresnel sheen where the ripples are
    // smaller than a pixel (distance, grazing views), so single pixels no longer flash on and off as the waves move. Close up it is ~0.
    // (fft) plus the slope variance of the cascades too small to draw there.
    float3 dNx = ddx(N);
    float3 dNy = ddy(N);
    float normalVariance = min(0.5 * (dot(dNx, dNx) + dot(dNy, dNy)) + lostVariance, 0.18);

    float dist2 = dot(p.offPosition, p.offPosition);
    float3 V = -p.offPosition * rsqrt(max(dist2, 1e-12));
    float NdotV = lerp(saturate(dot(N, V)), saturate(dot(n0, V)), saturate(normalVariance * 5.0));
    float f0 = cwOceanSpecular.y;
    float fresnel = f0 + (1.0 - f0) * pow(1.0 - NdotV, 5.0);

    // the look's colours, given in sRGB in the GDT, used like the resolved scene (exposed, before tone mapping)
    float3 deepColor = SRGBToLinear(saturate(cwOceanAbsorb.rgb));
    float absorbDist = max(cwOceanAbsorb.w, 0.01);
    float3 sheenColor = SRGBToLinear(saturate(cwOceanScatter.rgb));
    float3 sheen = sheenColor * cwOceanScatter.w * fresnel;

    // refraction (cg24): the scene below, bent by the waves
#if CW_OCEAN_FFT
    float2 bend = N.xy * float2(1.0, cwOceanRefraction.z > 0.5 ? saturate(dot(N, V)) : 1.0);          // Cold War: the vertical part x N.V
#else
    float2 noise = noiseMap.Sample(normalSampler, worldPos.xy * cwOceanNoise.x + GetTime() * cwOceanNoise.yz).xy;          // Cold War Var1
    float2 bend = N.xy + noise * 2.0 - 1.0;
#endif
#if TOOLSGFX
    float3 scene = deepColor;
    float path = 1.0e5;
    float deepWeight = 1.0;
#else
    // depths in world units: floatZSampler (the opaque scene, without this transparent sea) decoded as the stock water shaders do,
    // minus SV_Position.w = this pixel's view depth
    float pixelZ = p.position.w;
    int2 pixel = int2(p.position.xy);
    int2 maxPixel = int2(renderTargetSize.xy) - 1;
    float sceneZ = CwOcean_ViewDepth(ifloatZScene.Load(int3(pixel, 0)).x);
    float thickness = max(sceneZ - pixelZ, 0.0);
    float fade = saturate(thickness * cwOceanRefraction.x);
    // (7:45 am) the offset is not rounded to whole pixels: the scene below is read between pixels (bilinear, 4 loads)
    float2 offsetPx = bend * cwOceanRefraction.y * (renderTargetSize.xy / float2(1920.0, 1080.0)) * fade;
    int2 refracted = clamp(int2(p.position.xy + offsetPx), int2(0, 0), maxPixel);
    float refractedZ = CwOcean_ViewDepth(ifloatZScene.Load(int3(refracted, 0)).x);
    bool behind = refractedZ > pixelZ;
    float behindZ = behind ? refractedZ : sceneZ;
    float path = max(behindZ - pixelZ, 0.0);
    // no seabed: what is seen lies below cwOceanDeep.x in world z (the vista sea plane, far terrain, the sky) -> deep water.
    // (7:45 am) a soft 4-unit ramp (x + 2 .. x - 2) instead of an on / off test
    float behindWorldZ = CwOcean_CameraPosition().z + p.offPosition.z * (behindZ / max(pixelZ, 1e-3));
    float deepWeight = cwOceanDeep.y > 0.0 ? saturate((cwOceanDeep.x + 2.0 - behindWorldZ) * 0.25) : 0.0;
#if CW_OCEAN_FFT
    // (2026-12-20, Hijacked in game: the whole sea pale grey-blue with streaks) the open sea has no seabed: behind the water is only the sky,
    // which writes no opaque depth, so the scene read through the water was the bottom of the sky picture at a "path" of almost nothing.
    // An opaque thing can only be BEHIND a water pixel (one in front hides the pixel), so no depth behind it = nothing below = deep water.
    bool nothingBehind = sceneZ <= pixelZ + 1.0;
    deepWeight = nothingBehind ? 1.0 : deepWeight;
#endif
    float2 sp = (behind ? p.position.xy + offsetPx : p.position.xy) - 0.5;
    int2 s0 = int2(floor(sp));
    float2 sf = sp - floor(sp);
    float3 c00 = iResolveScene.Load(int3(clamp(s0, int2(0, 0), maxPixel), 0)).rgb;
    float3 c10 = iResolveScene.Load(int3(clamp(s0 + int2(1, 0), int2(0, 0), maxPixel), 0)).rgb;
    float3 c01 = iResolveScene.Load(int3(clamp(s0 + int2(0, 1), int2(0, 0), maxPixel), 0)).rgb;
    float3 c11 = iResolveScene.Load(int3(clamp(s0 + int2(1, 1), int2(0, 0), maxPixel), 0)).rgb;
    float3 scene = lerp(lerp(c00, c10, sf.x), lerp(c01, c11, sf.x), sf.y);
#endif
    bool noSeabed = deepWeight > 0.5;          // debug view 10 only

    // THE LOOK: the scene below fades into the deep colour over the water path, plus a Fresnel sheen
#if CW_OCEAN_FFT && !TOOLSGFX
    float deepFar = nothingBehind ? 1.0 : 1.0 - exp(-max(cwOceanDeep.y, 0.0) / absorbDist);
#else
    float deepFar = 1.0 - exp(-max(cwOceanDeep.y, 0.0) / absorbDist);
#endif
    float deep = lerp(1.0 - exp(-path / absorbDist), deepFar, deepWeight);
    float3 water = lerp(scene, deepColor, deep);
    float3 color = water + sheen;

    // the sun / moon highlight (GGX), clamped, in the scene's light units
#if TOOLSGFX
    float3 L = normalize(gScene.sun.wldDir);
    float3 sunColor = gScene.sun.color;
    float toScene = 1.0;
#else
    float3 L = normalize(sunConstants.wldDir);
    float3 sunColor = sunConstants.color;
    float toScene = relHDRExposure.x;          // exposed (scene) units -> light units, as the stock water shaders convert the scene
#endif
    float NdotL = saturate(dot(N, L));
    float3 H = normalize(L + V);
    float NdotH = saturate(dot(N, H));
    float fh = f0 + (1.0 - f0) * pow(1.0 - saturate(dot(H, V)), 5.0);
#if CW_OCEAN_FFT
    // Cold War's two lobes (SpecularConstants_2): a soft one (alpha 0.09, weight 0.15) and the sharp sun glint (alpha 0.002025, 0.85),
    // each widened by what the ripples vary across this pixel so the glint sparkles without single-pixel flicker
    float aA = cwOceanSpecular.x * cwOceanSpecular.x + normalVariance;
    float aB = cwOceanSpecular.z * cwOceanSpecular.z + normalVariance;
    float D = cwOceanLobes.x * CwOcean_GGX(NdotH, saturate(aA)) + cwOceanLobes.y * CwOcean_GGX(NdotH, saturate(aB));
    float spec = min(D * fh * NdotL * 0.25 / (max(NdotV, 0.1) * max(NdotL, 0.1)), max(cwOceanLobes.z, 0.0));
#else
    float a = max(cwOceanSpecular.x * cwOceanSpecular.x, 1e-4);
    float a2 = saturate(a * a + normalVariance);          // (7:45 am) widened by the ripples' variance across the pixel: no sparkle
    float D = a2 / (M_PI * (NdotH * NdotH * (a2 - 1.0) + 1.0) * (NdotH * NdotH * (a2 - 1.0) + 1.0));
    float spec = min(D * fh * NdotL * 0.25 / (max(NdotV, 0.1) * max(NdotL, 0.1)), 2.0);
#endif
    float3 highlight = sunColor * (spec * cwOceanSpecular.w);

    // keep every declared texture bound (never true for a real material: cwOceanRefraction.y is a pixel count, never 3e38)
    if (cwOceanRefraction.y == 3.0e38)
        color += controlMap.Sample(bilinearTile, p.uv).rgb + colorMap.Sample(colorSampler, p.shoreUV).rgb
               + maskMap.Sample(bilinearClamp, p.foamUV01.xy).rgb + noiseMap.Sample(normalSampler, p.uv).rgb + float3(bend, 0.0);

#if TOOLSGFX
    return float4(color + highlight, 1.0);
#else
    float3 lit = color * toScene + highlight;          // light units (what the stock fog and exposure expect)
    float fogAmount;
    float3 fogged = CwOcean_Fog(lit, p.offPosition, fogAmount);
    int view = (int)round(cwOceanDeep.w);
    if (view == 99)
    {
        int band = (int)(frac(worldPos.x / 2048.0) * 4.0);          // floor(x / 512) mod 4, for negative x too
        if (band == 0) return float4(N * 0.5 + 0.5, 1.0);
        if (band == 1) return float4(fresnel.xxx, 1.0);
        if (band == 3) return float4(saturate(path / 256.0).xxx, 1.0);
        view = 1;
    }
    if (view == 1) fogged = scene * toScene;
    else if (view == 2) fogged = water * toScene;
    else if (view == 3) fogged = lit;
    else if (view == 4) return float4(saturate(path / 256.0).xxx, 1.0);
    else if (view == 5) return float4(fresnel.xxx, 1.0);
    else if (view == 6) fogged = sheen * toScene;
    else if (view == 7) return float4(fogAmount.xxx, 1.0);
    else if (view == 8) fogged = highlight;
    else if (view == 9) return float4(N * 0.5 + 0.5, 1.0);
    else if (view == 10) return float4((noSeabed ? 1.0 : 0.0).xxx, 1.0);
#if CW_OCEAN_FFT
    else if (view == 11) return float4(kept.xyz, 1.0);
    else if (view == 12) return float4(kept.www, 1.0);
#endif
    float3 outColor = fogged * relHDRExposure.y;
    outColor = outColor >= 0.000061 ? outColor : 0.0;
    return float4(min(outColor, float3(65024.0, 65024.0, 64512.0)), 1.0);
#endif
}
