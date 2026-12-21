// cw_skirt_@TERRAIN@: Cold War's model "skirt" blend - the base of a model fades into the terrain it stands on (2026-12-08).
// Decoded from Cold War's own shaders, dumped from the running game on Gas Station (research\skirt_shaders_20261208: the road
// splm/mtl_p9_sm_gas_road_2lane_asphalt_flat_01, pixel shader 02a9f43f9023a092, BindlessTerrainConsts):
//   up     = saturate((vertex normal z - 0.34) * 10)                       only faces that look up blend
//   ground = terrain height map + the virtual texture's displacement page, read without a distance fade (the same shader:
//            z - heightOffset - heightScale x height + eye z - vtPhysDisplacement.r). That page holds the terrain layers' push, the mean
//            of 8 x 8 page texels (cw_terrain_ps: THE GROUND LIFT, research\terrain_draw_shader_20261209). Since 2026-12-09 the push is
//            added here (CW_SKIRT_LIFT 1): the composition's own push with an 8 times wider footprint stands in for that mean. Before, the
//            ground was the bare height map and a skirt blended less than Cold War's by up to the lift.
//            NOT here: the terrain DECALS' share of that page (their displacement, and that they take the layers' push away under them).
//   a      = 1 - saturate((z - ground - skirtBlendRange.x) / max(0.001, skirtBlendRange.y))
//   v      = saturate(a * 0.998 + 0.001)
//   lower  = saturate((1 - v) - skirtBlendEdge * v^ramp),  upper = saturate((1 - v) + skirtBlendEdge * (1 - v)^ramp),  ramp = saturate(skirtBlendRamp)
//   w      = saturate((skirtBreakUpMask(uv * skirtTile).r - lower) / (upper - lower)) * up
//   albedo, normal, gloss and occlusion = lerp(model, terrain, w)     (the terrain = the terrain's own surface at this XY)
// The vertex BEND (skirtMorph*, the same dump: vertex shader 3d63459b48cbe713 of mc/mtl_p9_rock_faceted_01_pebble_patch_lrg_01):
//   h    = the vertex's model z - skirtMorphOffset                      (its height above the model's base, along the model's up axis)
//   base = world - h * up axis;   d = base.z - ground(base.xy)         (how far the model's base floats above the ground)
//   only when skirtMorphRange != 0 and d < 3 * (range.x + range.y):
//   s = 1 - saturate((h - range.x) / max(0.001, range.y));   w = s * s * (3 - 2 s);   skirtMorphUp == 0: w *= 1 - saturate(-d / max(0.001, range.y))
//   world z -= w * d                                                    (the bottom lands on the ground, fading out above range.x + range.y)
// Not bent here: the shadow-map and unlit techniques (stock shaders), the motion vector.
// The terrain's surface comes from the same translated composition the terrain shader runs (cw_terrain_composition.hlsl), at this
// pixel's Cold War world position; only where w > 0.
#if TOOLSGFX && GENERATE_MOTION_VECTOR
#undef GENERATE_MOTION_VECTOR
#define GENERATE_MOTION_VECTOR 0
#endif
#include "lib/silver_cw_lib_globals.hlsl"
#include "lib/silver_cw_lib_vertdecl_vertex_tangentspace.hlsl"
#include "lib/silver_cw_lib_gpu_skin.hlsl"
#include "lib/silver_cw_lib_gbuffer.hlsl"
#include "lib/cw_terrain_@TERRAIN@_data.hlsl"
#include "lib/cw_terrain_resources.hlsl"
#include "lib/cw_terrain_composition.hlsl"

// The ground includes Cold War's lift: 1, or 0 (the bare height map; the exporter writes 0 when the terrain's lift is switched off).
#define CW_SKIRT_LIFT @LIFT@
// The largest push this terrain's layers can give (the terrain's data table names it; 16 covers every scale seen, 0.15 - 9).
#ifndef CW_TERRAIN_LIFT_MAX
#define CW_TERRAIN_LIFT_MAX 16.0
#endif

SamplerState colorSampler;
SamplerState normalSampler;
SamplerState specColorSampler;
SamplerState aoSampler;
SamplerState revealSampler;
Texture2D<float4> colorMap;
Texture2D<float4> normalMap;
Texture2D<float> glossMap;
Texture2D<float> aoMap;
Texture2D<float> revealMap;
Texture2D<float4> detailMap;
float3 colorTint;
float baseNormalHeight;
float2 glossRange;
float2 detailScale;
float detailScaleHeight;
float2 cwTerrainOrigin;
float2 skirtBlendRange;
float2 skirtBlendShape;          // x = skirtBlendEdge, y = skirtBlendRamp
float2 skirtTile;
float4 skirtMorph;          // x, y = skirtMorphRange, z = skirtMorphOffset, w = skirtMorphUp
#if CW_SKIRT_MIX
// (2026-12-08) the two-layer surface of Cold War's "mix" materials (moss mounds: techset 6739faac33427afe, pixel shader 25cd1686a858a907):
//   uv_k   = rotate(uv - 0.5, rotateUVs_k) + 0.5 (+ the placement's offsets when useUVOffsets_k), x detailScale_k
//   c_k    = colour_k(uv_k).rgb x lerp(1, tint_k, colour_k.a);  n_k = base normal x (1 - normalHeightMask_k) + detail_k x detailScaleHeight_k
//   mix    = mixMap(uv x mixScale).r;  albedo = lerp(c_1, c_2, mix) x baseColorMap(uv);  normal, gloss = lerp(layer 1, layer 2, mix)
// The offsets: Cold War's are frac(n x 0.01) of three bit-fields of its own instance data; here a fixed value from the placement's origin.
Texture2D<float4> baseColorMap;
Texture2D<float> mixMap;
Texture2D<float4> colorMapDetail2;
Texture2D<float4> detailMap2;
Texture2D<float> glossMap2;
float3 colorTint1;
float2 mixScale;
float2 detailScale2;
float detailScaleHeight2;
float2 glossRange2;
float4 mixShape;          // x, y = normalHeightMask1 / 2, z, w = rotateUVs1 / 2
float2 mixOffsets;          // useUVOffsets1 / 2
#endif

struct CwSkirtInput
{
    float4 position : SV_POSITION;
    float2 texCoords : TEXCOORD0;
    float3 worldNormal : TEXCOORD1;
    float3 worldPosition : TEXCOORD2;
    float3 offPosition : TEXCOORD3;
#if CW_SKIRT_MIX
    nointerpolation float3 uvOffsets : TEXCOORD4;
#endif
#if GENERATE_MOTION_VECTOR
    float4 motionVector : TEXCOORD7;
#endif
};

struct CwSkirtOutput
{
    float4 Albedo : SV_TARGET0;
    float4 NormalGloss : SV_TARGET1;
    float4 ReflectanceOcclusion : SV_TARGET2;
#if GENERATE_MOTION_VECTOR
    float2 Velocity : SV_TARGET3;
#endif
};

#ifdef CW_TERRAIN_CELL
float CwSkirt_Height(float2 w)
{
    uint hid = CwTileWord(75u) & 16383u;
    float2 cam = asfloat(kCwGenericBits[2].xy);
    float3 r0 = asfloat(uint3(CwTileWord(40u), CwTileWord(41u), CwTileWord(42u)));
    float3 r1 = asfloat(uint3(CwTileWord(47u), CwTileWord(48u), CwTileWord(49u)));
    float2 bs = asfloat(uint2(CwTileWord(69u), CwTileWord(70u)));
    float3 q = float3(w - cam, 1.0);
    float2 uv = saturate(float2(dot(q, r0), dot(q, r1)));
    return CwControlBilinear(hid, CwTexInfo(hid), CW_STATIC_CLAMP, uv).x * bs.y + bs.x;
}
#endif

CwSkirtInput vs_main(const GBufferVertexInput vertex, const uint instance : INSTANCE_SEMANTIC)
{
    CwSkirtInput p;
    float3 position = vertex.position;
    float3 normal = Vertex_DecodeNormal(vertex.normal);
    float3 tangent = Vertex_DecodeNormal(vertex.tangent.xyz);
#if GENERATE_MOTION_VECTOR
    p.motionVector = Transform_GenerateMotionVector(position, vertex.weights, vertex.indices, instance);
#endif
    GPUSkin_SkinVertex(position, normal, tangent, vertex.weights, vertex.indices, instance);
    float3 local = position;
    position = Transform_PositionToWorld(position, instance);
#ifdef CW_TERRAIN_CELL
    if (skirtMorph.x != 0.0 || skirtMorph.y != 0.0)
    {
        float3 upAxis = Transform_PositionToWorld(local + float3(0, 0, 1), instance) - position;
        float h = local.z - skirtMorph.z;
        float3 base = position - h * upAxis;
        float d = base.z - CwSkirt_Height(base.xy - cwTerrainOrigin);
        if (d < (skirtMorph.x + skirtMorph.y) * 3.0)
        {
            float ry = max(0.001, skirtMorph.y);
            float s = saturate(1.0 - saturate((h - skirtMorph.x) / ry));
            float w = s * s * (3.0 - 2.0 * s);
            if (skirtMorph.w == 0.0)
                w *= 1.0 - saturate(-d / ry);
            position.z -= w * d;
        }
    }
#endif
    p.position = Transform_OffsetToClip(position);
    p.worldPosition = position;
    p.offPosition = position - Transform_GetCameraWorldPosition();
    p.worldNormal = normalize(Transform_NormalToWorld(normal, instance));
    p.texCoords = vertex.texCoords;
#if CW_SKIRT_MIX
    float3 o = Transform_PositionToWorld(float3(0, 0, 0), instance);
    p.uvOffsets = frac(abs(o) * float3(0.0173, 0.0219, 0.0137) + float3(0.31, 0.57, 0.83));
#endif
    return p;
}

void CwSkirtFrame(float3 offPosition, float3 normal, float2 uv, out float3 tangent, out float3 binormal)
{
    float3 dpdx = ddx_coarse(-offPosition), dpdy = ddy_coarse(-offPosition);
    float2 duvdx = ddx_coarse(uv), duvdy = ddy_coarse(uv);
    float3 a = cross(dpdy, normal), b = cross(normal, dpdx);
    tangent = a * duvdx.x + b * duvdy.x;
    binormal = a * duvdx.y + b * duvdy.y;
    float scale = rsqrt(max(max(dot(tangent, tangent), dot(binormal, binormal)), 1e-20));
    tangent *= scale;
    binormal *= scale;
}

float3 CwSkirt_SrgbToLinear(float3 c)
{
    c = saturate(c);
    return c <= 0.04045 ? c / 12.92 : pow((c + 0.055) / 1.055, 2.4);
}

float3 CwSkirt_DecodeTerrainNormal(float2 encoded)
{
    float2 q = (encoded - 0.5) * 4.0;
    float l2 = dot(q, q);
    return float3(q * sqrt(max(0.0, 1.0 - l2 * 0.25)), 1.0 - l2 * 0.5);
}


#if CW_SKIRT_LIFT
// Cold War's lift under a pixel as its skirt shader reads it (the displacement page: the mean push of 8 x 8 page texels).
float CwSkirt_Push(float2 world, float2 dx, float2 dy)
{
    float4 bake = asfloat(kCwGenericBits[0]);
    float texel = max(abs(bake.z), abs(bake.w));
    float foot = max(max(length(dx), length(dy)), texel) * 8.0;
    cwFootprintRatio = foot / texel;
    CwComposeOutput c = CwTerrainCompose(world, world + float2(foot, 0.0), world + float2(0.0, foot), uint3(0, 0, 0), 0u);
    return max((c.vt2.y - 0.5) * 1280.0, 0.0);
}
#endif

// Cold War's skirt weight (the threshold is the same form as its reveal blend: cw_lit_detail_alphatest_reveal.hlsl CwRevealReveal)
float CwSkirt_Weight(float a, float mask, float up)
{
    float v = saturate(a * 0.998 + 0.001);
    float inverse = 1.0 - v;
    float ramp = saturate(skirtBlendShape.y);
    float lower = saturate(inverse - skirtBlendShape.x * exp2(log2(v) * ramp));
    float upper = saturate(inverse + skirtBlendShape.x * exp2(log2(max(inverse, 1e-8)) * ramp));
    return saturate((mask - lower) / max(upper - lower, 1e-8)) * up;
}

CwSkirtOutput ps_main(const CwSkirtInput p, const uint isFrontFace : SV_IsFrontFace)
{
    CwSkirtOutput output;
    float2 skirtWorld = p.worldPosition.xy - cwTerrainOrigin;
    float2 skirtDx = ddx_fine(skirtWorld);
    float2 skirtDy = ddy_fine(skirtWorld);
    float3 vertexNormal = normalize(p.worldNormal), tangent, binormal;
    CwSkirtFrame(p.offPosition, vertexNormal, p.texCoords, tangent, binormal);
    float2 uv = p.texCoords;

#if CW_SKIRT_MIX
    // the model's own surface: Cold War's two-layer mix (see the declarations)
    float4 albedo = float4(0, 0, 0, 1);
    float3 modelNormal;
    float modelGloss;
    float modelVar = 0.0;          // (2026-12-16) how BO3's micro-tile mix types lower their gloss is not read yet: as before
    float modelAO = aoMap.Sample(aoSampler, uv);
    {
        float4 nb = normalMap.Sample(normalSampler, uv);
        float2 bxy = ((nb.xy - 0.5) * baseNormalHeight + 0.5) * 1.9990234 - 1.0;
        float m = mixMap.Sample(colorSampler, uv * mixScale);
        float2 c0 = uv - 0.5;
        float s1, k1, s2, k2;
        sincos(mixShape.z, s1, k1);
        sincos(mixShape.w, s2, k2);
        float2 uv1 = float2(c0.y * s1 + k1 * c0.x, c0.y * k1 - s1 * c0.x) + 0.5;
        float2 uv2 = float2(c0.y * s2 + k2 * c0.x, c0.y * k2 - s2 * c0.x) + 0.5;
        if (mixOffsets.x != 0.0) uv1 += float2(p.uvOffsets.z + p.uvOffsets.y, p.uvOffsets.z + p.uvOffsets.x);
        if (mixOffsets.y != 0.0) uv2 += float2(p.uvOffsets.z + p.uvOffsets.y, p.uvOffsets.z + p.uvOffsets.x);
        uv1 *= detailScale;
        uv2 *= detailScale2;
        float4 t1 = colorMap.Sample(colorSampler, uv1);
        float4 t2 = colorMapDetail2.Sample(colorSampler, uv2);
        float3 c1 = t1.rgb * lerp(float3(1, 1, 1), colorTint, t1.a);
        float3 c2 = t2.rgb * lerp(float3(1, 1, 1), colorTint1, t2.a);
        float2 d1 = detailMap.Sample(normalSampler, uv1).xy * 1.9990234 - 1.0;
        float2 d2 = detailMap2.Sample(normalSampler, uv2).xy * 1.9990234 - 1.0;
        float2 xy1 = bxy * (1.0 - mixShape.x) + d1 * detailScaleHeight;
        float2 xy2 = bxy * (1.0 - mixShape.y) + d2 * detailScaleHeight2;
        float3 n1 = normalize(float3(xy1, 1.0 - 0.6 * dot(xy1, xy1)));
        float3 n2 = normalize(float3(xy2, 1.0 - 0.6 * dot(xy2, xy2)));
        float3 w1 = normalize(tangent * n1.x + binormal * n1.y + vertexNormal * n1.z);
        float3 w2 = normalize(tangent * n2.x + binormal * n2.y + vertexNormal * n2.z);
        float g1 = lerp(glossRange.x, glossRange.y, glossMap.Sample(specColorSampler, uv1));
        float g2 = lerp(glossRange2.x, glossRange2.y, glossMap2.Sample(specColorSampler, uv2));
        albedo.rgb = lerp(c1, c2, m) * baseColorMap.Sample(colorSampler, uv).rgb;
        modelNormal = normalize(lerp(w1, w2, m));
        modelGloss = max(saturate(lerp(g1, g2, m) / 17.0), 0.01) * 17.0;
    }
#else
    // the model's own surface (as lit_plus / lit_detail_plus: colour x tint, normal (+ detail normal), gloss range, occlusion)
    float4 albedo = colorMap.Sample(colorSampler, uv);
    albedo.rgb *= colorTint;
    albedo.a = 1.0;
    float4 baseTex = normalMap.Sample(normalSampler, uv);
    float4 detailTex = detailMap.Sample(normalSampler, uv * detailScale);
    float2 baseXY = lerp(float2(0.5, 0.5), baseTex.xy, baseNormalHeight) * 1.9921875 - 1.0;
    float2 detailXY = detailTex.xy * 1.9921875 - 1.0;
    float2 xy = baseXY + detailXY * detailScaleHeight;
    float3 nt = normalize(float3(xy, sqrt(max(1.0 - dot(xy, xy), 0.0))));
    float3 modelNormal = normalize(tangent * nt.x + binormal * nt.y + vertexNormal * nt.z);
    float modelGloss = max(saturate(lerp(glossRange.x, glossRange.y, glossMap.Sample(specColorSampler, uv)) / 17.0), 0.01) * 17.0;
    // (2026-12-16, the user on Drive: the dirt road "so shiny") BO3's own lit types lower the gloss by the normal map's third channel:
    // GBuffer_PackGloss(gloss, GBuffer_DecodeNormal(normal, baseNormalHeight).w) with w = min((z x baseNormalHeight)^2 / 3, 1) (gbuffer_common.hlsl,
    // gbuffer.hlsl). This shader handed 0 there: the model's surface was drawn at the top of its gloss range (17 = a mirror; Drive's road: 1.7 in lit_plus)
    float modelVar = min((baseTex.z * baseNormalHeight) * (baseTex.z * baseNormalHeight) * (1.0 / 3.0), 1.0);
    float modelAO = aoMap.Sample(aoSampler, uv);
#endif

    float3 outNormal = modelNormal;
    float outGloss = modelGloss;
    float outVar = modelVar;
    float outAO = modelAO;
    float up = saturate((vertexNormal.z - 0.34) * 10.0);
    if (up > 0.0)
    {
        float2 world = p.worldPosition.xy - cwTerrainOrigin;
        float ground = p.worldPosition.z;
#ifdef CW_TERRAIN_CELL
        ground = CwSkirt_Height(world);
#endif
        float above = p.worldPosition.z - ground - skirtBlendRange.x;
        float ry = max(0.001, skirtBlendRange.y);
        float mask = revealMap.Sample(revealSampler, uv * skirtTile);
#if CW_SKIRT_LIFT
        // The push is read only where the largest lift this terrain can give would make the skirt blend at all.
        float w = CwSkirt_Weight(1.0 - saturate((above - CW_TERRAIN_LIFT_MAX) / ry), mask, up);
        if (w > 0.0)
        {
            above -= CwSkirt_Push(world, skirtDx, skirtDy);
            w = CwSkirt_Weight(1.0 - saturate(above / ry), mask, up);
        }
#else
        float w = CwSkirt_Weight(1.0 - saturate(above / ry), mask, up);
#endif
        if (w > 0.0)
        {
            float2 dx = skirtDx;
            float2 dy = skirtDy;
            float4 bake = asfloat(kCwGenericBits[0]);
            cwFootprintRatio = max(length(dx), length(dy)) / max(abs(bake.z), abs(bake.w));
            CwComposeOutput c = CwTerrainCompose(world, world + dx, world + dy, uint3(0, 0, 0), 0u);
            w *= step(0.5, c.vt0.a);          // a hole in the terrain: nothing to blend with
            float3 tn = vertexNormal;
#ifdef CW_TERRAIN_CELL
            {
                float cc = CW_TERRAIN_CELL;
                float zx = CwSkirt_Height(world + float2(cc, 0)) - CwSkirt_Height(world - float2(cc, 0));
                float zy = CwSkirt_Height(world + float2(0, cc)) - CwSkirt_Height(world - float2(0, cc));
                tn = normalize(float3(-zx, -zy, 2.0 * cc));
            }
#endif
            float3 tt = normalize(float3(1, 0, 0) - tn * tn.x);
            float3 tb = cross(tn, tt);
            float3 d = normalize(CwSkirt_DecodeTerrainNormal(c.vt1.xy));
            float3 terrainNormal = normalize(tt * d.x + tb * d.y + tn * d.z);
            float roughness = saturate(c.vt1.z);
            float r4 = max(roughness * roughness * roughness * roughness, 1e-6);          // CW roughness -> BO3 gloss (as GBuffer_PackGloss stores it, 2026-12-09)
            float terrainGloss = saturate(log2(max(2.0 / r4 - 2.0, 1e-6)) / 17.0) * 17.0;
            albedo.rgb = lerp(albedo.rgb, CwSkirt_SrgbToLinear(c.vt0.rgb), w);
            outNormal = normalize(lerp(modelNormal, terrainNormal, w));
            outGloss = lerp(modelGloss, terrainGloss, w);
            outVar = lerp(modelVar, 0.0, w);          // the terrain's own gloss carries no normal-map term (its shader hands 0)
            outAO = lerp(modelAO, saturate(c.vt2.x), w);
        }
    }
    // Never true for a placed model; keeps every declared terrain texture bound (the linker refuses a declared texture never read).
    if (cwTerrainOrigin.x == 3.0e38)
        albedo += CwKeepAlive();
    // the blended normal is already in world space: handed over as the frame's own normal with a flat tangent-space normal
    float3 ot = normalize(tangent - outNormal * dot(tangent, outNormal));
    float3 ob = cross(outNormal, ot);
    output.NormalGloss = GBuffer_CalculateNormalGloss(outNormal, ot, ob, isFrontFace, float4(0, 0, 1, outVar), outGloss, float2(0, 1));
    output.ReflectanceOcclusion = GBuffer_CalculateReflectanceOcclusion(p.position.xy, isFrontFace, albedo, float3(0.04, 0.04, 0.04), float3(1, 1, 1), outAO, false, false);
    output.Albedo = albedo;
#if GENERATE_MOTION_VECTOR
    output.Velocity = MotionVector_CalculateVelocity(p.position.xy, p.motionVector);
#endif
    return output;
}
