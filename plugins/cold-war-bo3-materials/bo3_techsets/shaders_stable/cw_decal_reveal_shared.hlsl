// cw_decal_reveal: Cold War's REVEAL decals (ground blend layers: dirt, sand, tire tracks over lots and roads) as a BO3 G-buffer decal with
// Cold War's own soft reveal threshold (2026-12-09, the user on Gas Station: "harsh transition between terrain", the tan dirt layer of the lot
// cut in a hard rocky line where Cold War fades it). Taken over from the zm_silver prototype's silver_cw_color_reveal (measured from Cold
// War's DXIL, families 1d661e3db75239f / ac6b9068605ac9d; the same threshold form as Cold War's skirt shader, research\skirt_shaders_20261208):
//   v = saturate(vertex alpha * 0.998 + 0.001),  inverse = 1 - v,  ramp = saturate(alphaRevealRamp)
//   lower = saturate(inverse - alphaRevealSoftEdge * v^ramp),  upper = saturate(inverse + alphaRevealSoftEdge * inverse^ramp)
//   alpha = saturate((reveal - lower) / (upper - lower))        BO3's stock reveal decals cut far harder with the same two numbers.
//   colour = colorMap.rgb * lerp(1, colorTint, tintMask) * pow(vertex RGB, 2.2),  normal (+ detail normal) and gloss blended by the same
//   alpha (premultiplied). The vertex colour: confirmed in Cold War's own shaders of Gas Station's lot dirt (wc/t9_tkd_dirt_rocky_01_blend,
//   pixel 55c56231acd03555, vertex 6e8b6bd1c02db4b3) and tire tracks (pixel 3cc887ed52df4e46), 2026-12-09: the threshold above exactly,
//   and the colour times the vertex RGB raised to 2.2 in the vertex shader (the yellow road paint and orange decals get their colour there).
// Gloss: CW_DECAL_PLUS (a gloss picture): the BO3 gloss range over it, as the plug-in's other types; else Cold War's roughness range with no
// picture (raw 0.01^4) and the normal map's variance, as the prototype measured. Occlusion: the AO picture with CW_DECAL_PLUS, else 1.
#include "lib/silver_cw_lib_globals.hlsl"
#include "lib/silver_cw_lib_vertdecl_vertex_tangentspace.hlsl"
#include "lib/silver_cw_lib_gpu_skin.hlsl"
#include "lib/silver_cw_lib_gbuffer.hlsl"
#if TOOLSGFX
Texture2D<float4> gResolvedNormalTexture:register(t55);
#define resolvedNormal gResolvedNormalTexture
#else
Texture2D<float4> resolvedNormal:register(t0);
#endif
Texture2D<float4> colorMap;
Texture2D<float4> tintMask;
Texture2D<float4> normalMap;
Texture2D<float4> revealMap;
#if CW_DECAL_DETAIL
Texture2D<float4> detailMap;
SamplerState detailSampler;
float2 detailScale;
float detailScaleHeight;
#endif
#if CW_DECAL_PLUS
Texture2D<float> glossMap;
Texture2D<float> aoMap;
SamplerState specColorSampler;
SamplerState aoSampler;
float2 glossRange;
#endif
SamplerState colorSampler;
SamplerState normalSampler;
SamplerState revealSampler;
float3 colorTint;
float baseNormalHeight;
float2 revealScale;
float alphaRevealSoftEdge;
float alphaRevealRamp;
float2 cwRoughnessRange;
float2 cwRevealOffset;
float cwRevealRotation;
float cwInvertReveal;
struct CwDecalRevealInput
{
    float4 position:SV_POSITION;
    float color:COLOR1;
    float3 vertexColor:COLOR2;
    float2 texCoords:TEXCOORD0;
    float3 worldNormal:TEXCOORD1;
    float3 offPosition:TEXCOORD4;
};
struct CwDecalRevealOutput
{
    float4 albedo:SV_TARGET0;
    float4 normalGloss:SV_TARGET1;
    float4 reflectanceOcclusion:SV_TARGET2;
};
CwDecalRevealInput vs_main(GBufferVertexInput v,uint instance:INSTANCE_SEMANTIC)
{
    CwDecalRevealInput p;
    float3 position=v.position;
    float3 normal=Vertex_DecodeNormal(v.normal);
    float3 tangent=Vertex_DecodeNormal(v.tangent.xyz);
    GPUSkin_SkinVertex(position,normal,tangent,v.weights,v.indices,instance);
    position=Transform_PositionToWorld(position,instance);
    p.position=Transform_OffsetToClip(position);
    p.offPosition=position-Transform_GetCameraWorldPosition();
    p.worldNormal=Transform_NormalToWorld(normal,instance);
    p.texCoords=v.texCoords;p.color=v.color.a;
    p.vertexColor=pow(abs(v.color.rgb),2.2);
    return p;
}
float CwDecal_RevealAlpha(float2 uv,float vertexAlpha)
{
    float2 revealUV=uv+cwRevealOffset;
    revealUV=revealUV*revealScale-0.5;
    float s=sin(cwRevealRotation),c=cos(cwRevealRotation);
    revealUV=float2(c*revealUV.x+s*revealUV.y,c*revealUV.y-s*revealUV.x)+0.5;
    float mask=revealMap.Sample(revealSampler,revealUV).r;
    if(cwInvertReveal!=0)mask=1-mask;
    float v=saturate(vertexAlpha*0.998+0.001);
    float inverse=saturate(1-v);
    float ramp=saturate(alphaRevealRamp);
    float lower=saturate(inverse-alphaRevealSoftEdge*exp(log(v)*ramp));
    float upper=saturate(inverse+alphaRevealSoftEdge*exp(log(max(inverse,1e-8))*ramp));
    return saturate((mask-lower)/max(upper-lower,1e-8));
}
float2 CwDecal_EncodeNormal(float3 n,uint direction)
{
    // Exact float constants and direction basis from stock BO3 cached DXBC (as the prototype).
    float basis=asfloat(0x3f13cd3a);
    float3 z=float3((direction&2)!=0 ? -basis:basis,(direction&1)!=0 ? -basis:basis,(((direction&2)>>1)!=(direction&1)) ? -basis:basis);
    float3 x=z*float3(asfloat(0x3f3504f3),-asfloat(0x3fb504f3),asfloat(0x3f3504f3));
    float3 y=float3(z.x*-asfloat(0x3f9cc471),0,z.z*asfloat(0x3f9cc471));
    return float2(dot(n,x),dot(n,y))*rsqrt(abs(dot(n,z))+1)*asfloat(0x3f169697)+0.5;
}
bool CwDecal_HasFiniteDirection(float3 value)
{
    float lengthSquared=dot(value,value);
    return lengthSquared>0.0 && isfinite(lengthSquared);
}
float3 CwDecal_SafeRevealNormal(float3 t,float3 bt,float3 tangentNormal,float3 inputWorldNormal)
{
    float3 result=float3(0,0,1);
    [branch]
    if(CwDecal_HasFiniteDirection(inputWorldNormal))
    {
        float3 worldNormal=normalize(inputWorldNormal);
        result=worldNormal;
        [branch]
        if(CwDecal_HasFiniteDirection(t) && CwDecal_HasFiniteDirection(bt))
        {
            float invMax=rsqrt(max(dot(t,t),dot(bt,bt)));
            t*=invMax;bt*=invMax;
            [branch]
            if(CwDecal_HasFiniteDirection(t) && CwDecal_HasFiniteDirection(bt))
            {
                float3 combined=tangentNormal.x*normalize(t)+tangentNormal.y*normalize(bt)+tangentNormal.z*worldNormal;
                [branch]
                if(CwDecal_HasFiniteDirection(combined))
                    result=normalize(combined);
            }
        }
    }
    return result;
}
float CwDecal_Gloss(float2 uv,float variance)
{
#if CW_DECAL_PLUS
    return saturate(lerp(glossRange.x,glossRange.y,glossMap.Sample(specColorSampler,uv))/17.0);
#else
    float v=variance+1.0;
    float filtered=sqrt(sqrt(1e-8+(v*v*v-v)/(6.0*v*v-2.0)));
    float lo=max(cwRoughnessRange.x,.001);
    float hi=max(cwRoughnessRange.y,lo+.001);
    float roughness=saturate(lerp(lo,hi,filtered));
    float r4=max(roughness*roughness*roughness*roughness,1e-6);          // CW roughness -> BO3 gloss (as GBuffer_PackGloss stores it, 2026-12-09)
    return saturate(log2(max(2.0/r4-2.0,1e-6))/17.0);
#endif
}
float3 CwDecal_Albedo(float2 uv)
{
    float3 color=colorMap.Sample(colorSampler,uv).rgb;
    return color*lerp(1.0,colorTint,tintMask.Sample(colorSampler,uv).r);
}
CwDecalRevealOutput ps_gbuffer(CwDecalRevealInput p,uint front:SV_IsFrontFace)
{
    CwDecalRevealOutput o;
    float alpha=CwDecal_RevealAlpha(p.texCoords,p.color);
    o.albedo=float4(CwDecal_Albedo(p.texCoords)*p.vertexColor*alpha,alpha);
    float3 raw=normalMap.Sample(normalSampler,p.texCoords).rgb;
    raw=(raw-float3(.5,.5,0))*baseNormalHeight+float3(.5,.5,0);
    float2 xy=raw.xy*1.9921875-1.0;
    float variance=saturate(raw.z*raw.z/3.0);
#if CW_DECAL_DETAIL
    float3 detail=detailMap.Sample(detailSampler,p.texCoords*detailScale).rgb;
    xy+=(detail.xy*1.9921875-1.0)*detailScaleHeight;
    variance=max(variance,saturate(detail.z*detail.z/3.0)*detailScaleHeight);
    float3 tangentNormal=normalize(float3(xy,1.0-.60000002384*dot(xy,xy)));
#else
    float3 tangentNormal=float3(xy,sqrt(saturate(1.0-dot(xy,xy))));
#endif
    float3 dx=ddx_coarse(-p.offPosition),dy=ddy_coarse(-p.offPosition);
    float2 ux=ddx_coarse(p.texCoords),uy=ddy_coarse(p.texCoords);
    float3 crossY=cross(dy,p.worldNormal),crossX=cross(p.worldNormal,dx);
    float3 t=crossY*ux.x+crossX*uy.x,bt=crossY*ux.y+crossX*uy.y;
    float3 n=CwDecal_SafeRevealNormal(t,bt,tangentNormal,p.worldNormal)*(front!=0?1:-1);
    float4 previous=resolvedNormal.Load(int3(uint2(p.position.xy),0));
    float3 packed=0;
    if(previous.z>0)
    {
        float2 encoded=CwDecal_EncodeNormal(n,(uint)(previous.w*3.0+.5));
        float gloss=CwDecal_Gloss(p.texCoords,variance);
        float base=previous.z>=.5?asfloat(0x3f000000):asfloat(0x3ac0300c);
        packed=float3(encoded,gloss*asfloat(0x3efebfb0)+base);
    }
    o.normalGloss=float4(packed*alpha,alpha);
#if CW_DECAL_PLUS
    float occlusion=aoMap.Sample(aoSampler,p.texCoords);
#else
    float occlusion=1.0;
#endif
    // default dielectric .04; BO3 premultiplied decal MRTs (as the prototype)
    o.reflectanceOcclusion=float4(float3(.04,.5,occlusion)*alpha,alpha);
    return o;
}
float4 ps_unlit(CwDecalRevealInput p):SV_TARGET
{
    float a=CwDecal_RevealAlpha(p.texCoords,p.color);
    return float4(CwDecal_Albedo(p.texCoords)*p.vertexColor,a);
}
