// Resource interface for cw_terrain_composition.hlsli, shared by the BO3 pixel
// shader and the validation compute shader so both run the same code.
// The bake binds every texture bindlessly; here layer textures are atlas tiles
// (frac() + wrap border reproduces the bake's linear-wrap bindless samplers)
// and control textures are exact RGBA8 byte images read with Load.
// Requires cw_terrain_data.hlsli (tables) to be included first.

#ifdef CW_HARNESS
#define CW_REG(t) : register(t)
#else
#define CW_REG(t)
#endif

Texture2D<float4> cwColour0 CW_REG(t0);
Texture2D<float4> cwColour1 CW_REG(t1);
Texture2D<float4> cwNormal0 CW_REG(t2);
Texture2D<float4> cwNormal1 CW_REG(t3);
Texture2D<float4> cwScalar0 CW_REG(t4);
Texture2D<float4> cwScalar1 CW_REG(t5);
Texture2D<float4> cwScalar2 CW_REG(t6);
Texture2D<float4> cwScalar3 CW_REG(t7);
Texture2D<float4> cwScalar4 CW_REG(t8);
Texture2D<float4> cwControl0 CW_REG(t9);
Texture2D<float4> cwControl1 CW_REG(t10);
Texture2D<float4> cwControl2 CW_REG(t11);
Texture2D<float4> cwControl3 CW_REG(t12);
Texture2D<float4> cwControl4 CW_REG(t13);
Texture2D<float4> cwControl5 CW_REG(t14);
Texture2D<float4> cwControl6 CW_REG(t15);
Texture2D<float4> cwDistortion CW_REG(t16);
// Touches every texture. The BO3 linker errors when a techset declares a
// texture its compiled shader never reads, and the per-site masks can prune a
// whole atlas for a map; callers guard this behind a never-true runtime test.
float4 CwKeepAlive()
{
    int3 o = int3(0, 0, 0);
    return cwColour0.Load(o) + cwColour1.Load(o) + cwNormal0.Load(o) + cwNormal1.Load(o)
        + cwScalar0.Load(o) + cwScalar1.Load(o) + cwScalar2.Load(o) + cwScalar3.Load(o) + cwScalar4.Load(o)
        + cwControl0.Load(o) + cwControl1.Load(o) + cwControl2.Load(o) + cwControl3.Load(o)
        + cwControl4.Load(o) + cwControl5.Load(o) + cwControl6.Load(o) + cwDistortion.Load(o);
}
SamplerState cwAtlasSampler CW_REG(s0);
SamplerState cwWrapSampler CW_REG(s1);

#define CW_STATIC_WRAP 0x10000u     // run_composition static s2: linear wrap
#define CW_STATIC_CLAMP0 0x10001u   // static s0: linear clamp, MaxLOD 0
#define CW_STATIC_CLAMP 0x10002u    // static s12 space5: linear clamp
#define CW_TEX_DISTORTION 0x10000u
#define CW_TEX_WEATHER_BLEND 0x10001u
#define CW_TEX_WEATHER_INDEX 0x10002u

// Reads past a 316-byte tile or 128-byte layer record return 0, as the
// bounds-checked structured buffer does on the GPU.
uint CwTileWord(uint i) { return i < 79u ? kCwTile[min(i >> 2, 19u)][i & 3] : 0u; }
uint CwLayerWord(uint i) { return i < CW_LAYER_COUNT * 32u ? kCwLayers[min(i >> 2, CW_LAYER_COUNT * 8u - 1u)][i & 3] : 0u; }

uint4 CwTileLoad(uint index, uint offset)
{
    uint w = index * 79u + (offset >> 2);
    return uint4(CwTileWord(w), CwTileWord(w + 1u), CwTileWord(w + 2u), CwTileWord(w + 3u));
}

uint4 CwLayerLoad(uint index, uint offset)
{
    if (index >= CW_LAYER_COUNT) return (uint4)0;
    uint w = index * 32u + (offset >> 2);
    return uint4(CwLayerWord(w), CwLayerWord(w + 1u), CwLayerWord(w + 2u), CwLayerWord(w + 3u));
}

// The bake binds zero-filled weather buffers.
float4 CwWeatherLoadF(uint index, uint offset) { return (float4)0; }
uint4 CwWeatherLoadU(uint index, uint offset) { return (uint4)0; }

#ifdef CW_BAKE_CB
// (2026-12-11) cw_terrain_bake.exe: every tile in one run; each tile's generic constant 0 (start x / y, step x / y) comes from this buffer
cbuffer CwBakeTile : register(b13) { uint4 cwTileGeneric0; uint4 cwTileBase; }
uint4 CwGenericBits(uint reg) { return reg == 0u ? cwTileGeneric0 : kCwGenericBits[reg]; }
#else
uint4 CwGenericBits(uint reg) { return kCwGenericBits[reg]; }
#endif
uint4 CwSceneBits(uint reg) { return reg == 158u ? kCwScene158Bits : (reg == 159u ? kCwScene159Bits : (uint4)0); }
float4 CwGeneric(uint reg) { return asfloat(CwGenericBits(reg)); }
float4 CwScene(uint reg) { return asfloat(reg == 158u ? kCwScene158Bits : (reg == 159u ? kCwScene159Bits : (uint4)0)); }

uint4 CwTexInfo(uint tex) { return tex < CW_TEXTURE_COUNT ? kCwTexInfo[min(tex, CW_TEXTURE_COUNT - 1u)] : (uint4)0; }

uint4 CwDims(uint tex, uint mip)
{
    uint4 d = tex < CW_TEXTURE_COUNT ? kCwTexDims[min(tex, CW_TEXTURE_COUNT - 1u)] : (uint4)0;
    return uint4(max(d.x >> mip, 1u), max(d.y >> mip, 1u), 0u, d.z);
}

float4 CwControlTexel(uint slot, int2 xy)
{
    int3 p = int3(xy, 0);
    [branch] switch (slot)
    {
        case 0u: return cwControl0.Load(p);
        case 1u: return cwControl1.Load(p);
        case 2u: return cwControl2.Load(p);
        case 3u: return cwControl3.Load(p);
        case 4u: return cwControl4.Load(p);
        case 5u: return cwControl5.Load(p);
        default: return cwControl6.Load(p);
    }
}

// The control image's bytes, reassembled into the captured format's value.
uint4 CwControlRaw(uint4 info, int2 xy)
{
    uint4 b = (uint4)round(CwControlTexel(info.y, xy) * 255.0);
    if (info.z == 42u) return uint4(b.x | (b.y << 8) | (b.z << 16) | (b.w << 24), 0u, 0u, 0u);
    if (info.z == 62u) return uint4(b.x, 0u, 0u, 0u);
    if (info.z == 56u) return uint4(b.x | (b.y << 8), 0u, 0u, 0u);
    return b;
}

float4 CwControlFloat(uint4 info, int2 xy)
{
    if (info.z == 56u) return float4((float)CwControlRaw(info, xy).x / 65535.0, 0, 0, 1);
    return CwControlTexel(info.y, xy);
}

int2 CwAddress(int2 p, uint2 size, bool wrap)
{
    if (wrap) return int2((uint2(p % int2(size) + int2(size))) % size);
    return clamp(p, int2(0, 0), int2(size) - 1);
}

uint4 CwLoadU(uint tex, uint mip, int2 xy)
{
    uint4 info = CwTexInfo(tex);
    uint4 d = CwDims(tex, mip);
    if (info.x != 4u || mip != 0u || any(xy < 0) || any(xy >= int2(d.xy))) return (uint4)0;
    return CwControlRaw(info, xy);
}

// Gather order (D3D): x=(u0,v1) y=(u1,v1) z=(u1,v0) w=(u0,v0), around floor(uv*size-0.5).
void CwGatherCoords(uint tex, uint samp, float2 uv, out int2 c[4])
{
    uint2 size = CwDims(tex, 0u).xy;
    int2 base = (int2)floor(uv * float2(size) - 0.5);
    bool wrap = samp == CW_STATIC_WRAP || samp < 0x10000u;
    c[0] = CwAddress(base + int2(0, 1), size, wrap);
    c[1] = CwAddress(base + int2(1, 1), size, wrap);
    c[2] = CwAddress(base + int2(1, 0), size, wrap);
    c[3] = CwAddress(base + int2(0, 0), size, wrap);
}

// mask: which atlases (bits 0-8) or control images (bit 9) this call site can
// reach for this map, a compile-time constant (CW_SITE_MASK_n) that prunes the rest.
#define CW_MASK_CONTROL 0x200u

uint4 CwGatherU(uint tex, uint samp, float2 uv, uint channel, uint mask)
{
    uint4 info = CwTexInfo(tex);
    if (!(mask & CW_MASK_CONTROL) || info.x != 4u) return (uint4)0;
    int2 c[4];
    CwGatherCoords(tex, samp, uv, c);
    return uint4(CwControlRaw(info, c[0])[channel], CwControlRaw(info, c[1])[channel],
                 CwControlRaw(info, c[2])[channel], CwControlRaw(info, c[3])[channel]);
}

float4 CwGatherF(uint tex, uint samp, float2 uv, uint channel, uint mask)
{
    uint4 info = CwTexInfo(tex);
    if (!(mask & CW_MASK_CONTROL) || tex >= 0x10000u || info.x != 4u) return (float4)0;
    int2 c[4];
    CwGatherCoords(tex, samp, uv, c);
    return float4(CwControlFloat(info, c[0])[channel], CwControlFloat(info, c[1])[channel],
                  CwControlFloat(info, c[2])[channel], CwControlFloat(info, c[3])[channel]);
}

// Bilinear on exact control texels (control images carry no mips; the bake's
// control textures have one level).
float4 CwControlBilinear(uint tex, uint4 info, uint samp, float2 uv)
{
    uint2 size = CwDims(tex, 0u).xy;
    float2 p = uv * float2(size) - 0.5;
    int2 base = (int2)floor(p);
    float2 f = p - floor(p);
    bool wrap = samp == CW_STATIC_WRAP || samp < 0x10000u;
    float4 a = CwControlFloat(info, CwAddress(base, size, wrap));
    float4 b = CwControlFloat(info, CwAddress(base + int2(1, 0), size, wrap));
    float4 c = CwControlFloat(info, CwAddress(base + int2(0, 1), size, wrap));
    float4 d = CwControlFloat(info, CwAddress(base + int2(1, 1), size, wrap));
    return lerp(lerp(a, b, f.x), lerp(c, d, f.x), f.y);
}

// A layer texture sits at its native size at texel (info.z, info.w) of its atlas.
float2 CwAtlasSize(uint4 info) { return kCwAtlasSize[min(info.x * 8u + info.y, 31u)]; }

float2 CwAtlasUV(uint4 info, float2 dims, float2 uv)
{
    return (float2(info.zw) + frac(uv) * dims) / CwAtlasSize(info);
}

// This pixel's world footprint over the bake's texel step (kCwGenericBits[0].zw).
// The bake's layer textures carry one mip, so it samples mip 0 at its own step and
// the baked result is mipped only when viewed. Per pixel that is: mip 0 while a
// pixel covers no more ground than one bake texel, then the LOD rises with the
// footprint, never past the hardware LOD. The harness runs at the bake step (1.0).
static float cwFootprintRatio = 1.0;

float4 CwAtlasGrad(uint4 info, float2 dims, float2 uv, float2 gx, float2 gy, uint mask)
{
    float2 a = CwAtlasUV(info, dims, uv);
    float2 tx = gx * dims, ty = gy * dims;
    float lodHw = 0.5 * log2(max(max(dot(tx, tx), dot(ty, ty)), 1e-20));
    float lodBake = max(0.0, min(lodHw, log2(max(cwFootprintRatio, 1e-6))));
    float lodScale = lodHw > lodBake ? exp2(lodBake - lodHw) : 1.0;
    float2 scale = dims / CwAtlasSize(info) * lodScale;
    gx *= scale;
    gy *= scale;
    uint atlas = info.x * 8u + info.y;
    float4 s = (float4)0;
    if ((mask & 1u) && atlas == 8u) s = cwColour0.SampleGrad(cwAtlasSampler, a, gx, gy);
    else if ((mask & 2u) && atlas == 9u) s = cwColour1.SampleGrad(cwAtlasSampler, a, gx, gy);
    else if ((mask & 4u) && atlas == 16u) s = cwNormal0.SampleGrad(cwAtlasSampler, a, gx, gy);
    else if ((mask & 8u) && atlas == 17u) s = cwNormal1.SampleGrad(cwAtlasSampler, a, gx, gy);
    else if ((mask & 16u) && atlas == 24u) s = cwScalar0.SampleGrad(cwAtlasSampler, a, gx, gy);
    else if ((mask & 32u) && atlas == 25u) s = cwScalar1.SampleGrad(cwAtlasSampler, a, gx, gy);
    else if ((mask & 64u) && atlas == 26u) s = cwScalar2.SampleGrad(cwAtlasSampler, a, gx, gy);
    else if ((mask & 128u) && atlas == 27u) s = cwScalar3.SampleGrad(cwAtlasSampler, a, gx, gy);
    else if ((mask & 256u) && atlas == 28u) s = cwScalar4.SampleGrad(cwAtlasSampler, a, gx, gy);
    // BC4 sources read as (r, 0, 0, 1) through a float4 view.
    return info.x == 3u ? float4(s.r, 0, 0, 1) : s;
}

float4 CwAtlasLevel(uint4 info, float2 dims, float2 uv, float lod, uint mask)
{
    float2 a = CwAtlasUV(info, dims, uv);
    uint atlas = info.x * 8u + info.y;
    float4 s = (float4)0;
    if ((mask & 1u) && atlas == 8u) s = cwColour0.SampleLevel(cwAtlasSampler, a, lod);
    else if ((mask & 2u) && atlas == 9u) s = cwColour1.SampleLevel(cwAtlasSampler, a, lod);
    else if ((mask & 4u) && atlas == 16u) s = cwNormal0.SampleLevel(cwAtlasSampler, a, lod);
    else if ((mask & 8u) && atlas == 17u) s = cwNormal1.SampleLevel(cwAtlasSampler, a, lod);
    else if ((mask & 16u) && atlas == 24u) s = cwScalar0.SampleLevel(cwAtlasSampler, a, lod);
    else if ((mask & 32u) && atlas == 25u) s = cwScalar1.SampleLevel(cwAtlasSampler, a, lod);
    else if ((mask & 64u) && atlas == 26u) s = cwScalar2.SampleLevel(cwAtlasSampler, a, lod);
    else if ((mask & 128u) && atlas == 27u) s = cwScalar3.SampleLevel(cwAtlasSampler, a, lod);
    else if ((mask & 256u) && atlas == 28u) s = cwScalar4.SampleLevel(cwAtlasSampler, a, lod);
    return info.x == 3u ? float4(s.r, 0, 0, 1) : s;
}

float4 CwSampleGrad(uint tex, uint samp, float2 uv, float2 gx, float2 gy, uint mask)
{
    uint4 info = CwTexInfo(tex);
    if (mask == 0u || tex >= 0x10000u || info.x == 0u) return (float4)0;
    if (info.x == 4u) return (mask & CW_MASK_CONTROL) ? CwControlBilinear(tex, info, samp, uv) : (float4)0;
    return CwAtlasGrad(info, float2(CwDims(tex, 0u).xy), uv, gx, gy, mask);
}

float4 CwSampleLevel(uint tex, uint samp, float2 uv, float lod, uint mask)
{
    if (tex == CW_TEX_DISTORTION) return cwDistortion.SampleLevel(cwWrapSampler, uv, lod);
    uint4 info = CwTexInfo(tex);
    if (mask == 0u || tex >= 0x10000u || info.x == 0u) return (float4)0;
    if (info.x == 4u) return (mask & CW_MASK_CONTROL) ? CwControlBilinear(tex, info, samp, uv) : (float4)0;
    return CwAtlasLevel(info, float2(CwDims(tex, 0u).xy), uv, lod, mask);
}
