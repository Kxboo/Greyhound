// BO3 output adapter, reconstructed against specialty_lit_emissive_fx PS
// 22BAIMPWMCR6KQVDMBPJDDU7UL. Material math is kept in cw_fxp_material.hlsli.
#ifndef FIGGLE_CW_FXP_BO3_OUTPUT
#define FIGGLE_CW_FXP_BO3_OUTPUT
#include "lib/globals.hlsl"

float3 CwBo3Fog(float3 color, float3 position, CoreFogConstants f)
{
    float rayLength = length(position);
    float3 direction = normalize(position);
    if (f.atmosphereExtinctionIntensity > 0.0)
    {
        float2 optical = (rayLength * f.atmospherefogdistancedensityscale +
                           f.atmospherefogdistanceoffset) * f.atmospherefogdensityatcamera;
        if (abs(position.z) > 0.01)
        {
            float2 height = position.z * f.atmospherefogheightdensityscale;
            optical *= (1.0 - exp2(height * -1.44269502)) / height;
        }
        float3 transmission = exp2(optical.x * f.atmosphereTotalDensity);
        if (f.blendAmount > 0.0)
            transmission = lerp(transmission, exp2(optical.y * f.atmosphereTotalDensity), f.blendAmount);
        transmission = saturate(transmission * f.atmosphereExtinctionIntensity +
                                1.0 - f.atmosphereExtinctionIntensity);
        float sunCos = dot(f.wldSunFogDir, -direction);
        float phaseBase = 1.0 - f.atmosphereMieSchlickK * sunCos;
        float phase = (1.0 - f.atmosphereMieSchlickK * f.atmosphereMieSchlickK) /
                      (12.566371 * phaseBase * phaseBase);
        float haze = saturate((rayLength - f.atmospherehazebasedist) * f.atmospherehazefadedist) * phase;
        float rayleigh = 1.0 + f.atmospheresunstrength *
                         ((saturate(sunCos) * saturate(sunCos) + 1.0) * 0.0596831031 - 1.0);
        float3 scatter = (haze * f.atmosphereMieDensity + rayleigh * f.atmosphereRayleighDensity) *
                          f.atmosphereInScatterIntensity;
        return color * transmission + scatter * (1.0 - transmission);
    }
    else
    {
    float worldHeight = position.z * f.heightFalloff;
    float endpoint = worldHeight + f.K0;
    float integral = abs(worldHeight) < 0.0001 ? saturate(f.K0b) :
        ((endpoint < 0.0 ? exp2(min(endpoint, 64.0) * 1.44269502) : endpoint + 1.0) - f.K0b) / worldHeight;
    float worldTransmission = min(1.0, exp2(integral * f.expMul * rayLength + f.expAdd));
    float sunBlend = saturate(dot(f.wldSunFogDir, direction) * f.sunFogAngles.y + f.sunFogAngles.x);
    float4 fog = lerp(f.sunFogColor, f.fogColor, sunBlend);
    return lerp(color, fog.rgb, (1.0 - worldTransmission) * fog.a);
    }
}

// Float-bit packing matches the inspected BO3 OIT writer, including the
// finite-alpha guard and unmasked atomic count (the auxiliary library differs).
uint2 CwBo3PackOit(float3 premultiplied, float alpha, float depth)
{
    uint exponent = (asuint(abs(max(premultiplied.r, max(premultiplied.g, premultiplied.b)))) & 0x7f800000u) + 0x00800000u;
    uint3 bits = asuint(premultiplied + asfloat(exponent));
    uint packedColor = (((bits.r >> 15) & 255u) + (((bits.g >> 15) & 255u) << 8) +
                        (((bits.b >> 15) & 255u) << 16)) + (exponent << 1);
    uint packedAlpha = (uint)(saturate(alpha) * 2046.0) & 2046u;
    return uint2(packedColor, ((asuint(depth) << 2) & ~2047u) | packedAlpha);
}

#if USE_OIT
RWTexture2D<uint> gOit_Pixels : register(u6);
RWTexture2DArray<uint2> gOit_Nodes : register(u7);
#endif

float4 CwBo3Output(float4 material, float4 position, float3 offsetPosition)
{
    #if TOOLSGFX
        float3 toolFogged = CwBo3Fog(material.rgb, offsetPosition, gScene.fog);
        material.rgb = toolFogged * gScene.invExposure;
        float3 fullHdrColor = all((asuint(toolFogged) & 0x7f800000u) != 0x7f800000u) ? material.rgb : 0.0;
    #else
        material.rgb = CwBo3Fog(material.rgb, offsetPosition, fogConstants) * relHDRExposure.y;
    #endif
    material.rgb = material.rgb >= 0.00006103515625 ? material.rgb : 0.0;
    material.rgb = min(material.rgb, float3(65024.0, 65024.0, 64512.0));
    #if TOOLSGFX
        if (gScene.fullHDR != 0) material.rgb = fullHdrColor;
    #endif
    #if USE_OIT
        float3 premultiplied = max(material.rgb, 0.0) * material.a;
        if ((asuint(material.a) & 0x7f800000u) == 0x7f800000u ||
            all(float4(premultiplied, material.a) == 0.0)) return 0.0;
        uint count;
        InterlockedAdd(gOit_Pixels[(uint2)position.xy], 1u, count);
        if (count < GetOITMaxEntries())
        {
            gOit_Nodes[uint3((uint2)position.xy, count)] = CwBo3PackOit(premultiplied, material.a, position.z);
            return 0.0;
        }
        // OIT overflow expects premultiplied RGB in the target fallback state.
        return float4(material.rgb * material.a, material.a);
    #else
        // The regular technique's stock blend state multiplies RGB by alpha.
        return material;
    #endif
}
#endif
