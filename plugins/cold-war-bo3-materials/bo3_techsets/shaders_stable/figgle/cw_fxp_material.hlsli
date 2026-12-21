// Reconstructed from captured CW PS 038dd9cc...311c, material 5f8c93a6f14fb14.
// Material-space evaluation only: the caller supplies sampled, linear RGB,
// post-VS alpha, N dot V, depth and scene exposure. No engine fog or blending.
// This pass reads base alpha, not base RGB/colorTint. Emission has its own tint.
#ifndef FIGGLE_CW_FXP_MATERIAL
#define FIGGLE_CW_FXP_MATERIAL

struct CwFxpControls
{
    float3 emissiveTint;
    float hdrScale;
    float alphaCooling;
    float coolingFactor;
    float falloffPower;
    uint invertFalloff;
    float2 flickerRange;
    float flickerPower;
    float zFeatherDistance;
    uint relativeHDR;
};

float CwFxpFloatZ(float depth)
{
    return max(depth >= 63.0 / 64.0 ? depth * 64.0 - 63.0
                                    : depth * (64.0 / 63.0), 1e-8);
}

// Scroll/rotate mode only. Offset precedes scale and scroll is scaled too.
// CW rotation is start + rate*time, not start*(1 + rate*time).
float2 CwFxpScrollUV(float2 uv, float time, float2 rotation, float2 scale,
                   float2 scroll, float2 offset, float2 zoom, float zoomRate)
{
    float2 centered = (uv - 0.5 + offset) * scale;
    float angle = (rotation.x + time * rotation.y) * 0.01745329238474369;
    float sine, cosine;
    sincos(angle, sine, cosine);
    float2 rotated = float2(dot(float2(cosine, sine), centered),
                            dot(float2(-sine, cosine), centered));
    float zoomNow = lerp(zoom.x, zoom.y, 0.5 - 0.5 * cos(time * zoomRate));
    return (rotated + scale * scroll * time) / zoomNow + 0.5;
}

float4 CwFxpEvaluate(CwFxpControls c, float baseAlpha, float4 emissionSample,
                     float maskRed, float flickerRed, float vertexAlpha,
                     float normalDotView, float2 angularFade,
                     float sceneDepth, float fragmentDepth, float relativeExposure)
{
    float3 tinted = emissionSample.rgb * c.emissiveTint;
    float facing = saturate(normalDotView);
    if (c.invertFalloff != 0) facing = 1.0 - facing;
    float falloff = c.falloffPower == 0.0 ? 1.0 : pow(facing, c.falloffPower);
    float gain = c.hdrScale * emissionSample.a * falloff;
    float3 emission = gain * tinted;
    float3 cooled = gain * pow(saturate(tinted), c.alphaCooling);
    float flicker = lerp(c.flickerRange.x, c.flickerRange.y,
                        pow(abs(flickerRed), c.flickerPower));
    float3 flickered = emission * flicker;
    float alpha = maskRed * (baseAlpha * vertexAlpha +
                  saturate(dot(flickered / c.hdrScale, float3(0.299, 0.587, 0.114))));
    alpha *= saturate(normalDotView * normalDotView * angularFade.x + angularFade.y);
    float featherReciprocal = c.zFeatherDistance == 0.0 ? 60000.0 : rcp(c.zFeatherDistance);
    alpha *= saturate((rcp(CwFxpFloatZ(sceneDepth)) -
                       rcp(CwFxpFloatZ(fragmentDepth))) * featherReciprocal);
    float3 color = cooled + ((1.0 - c.coolingFactor) * alpha) * (flickered - cooled);
    if (c.relativeHDR != 0) color *= max(relativeExposure, 0.0001);
    return float4(color, alpha);
}
#endif
