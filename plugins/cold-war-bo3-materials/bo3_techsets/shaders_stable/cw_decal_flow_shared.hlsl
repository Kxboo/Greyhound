// cw_decal_flow: Cold War's FLOWING wet decal (water running down a surface; first case mp_raid xmaterial_59fd16e67f24255, Cold War techset
// 43ee2a6cb105cf4, 2026-12-13). Cold War's decal changes only the surface's NORMAL and GLOSS: ripple normals moving along its flow map; the
// colour and reflectance under it stay (marble stays marble, black metal stays black). No stock BO3 decal does that and moves
// (lit_decal_scroll_reveal_plus repaints the colour with the same coverage: gbuffer_decal_scroll writes o0, o1, o2 by one alpha).
// Flow: BO3's own water flow, line for line (lit_water_sim.hlsl, decompiled at github olie304/BO3-Shader-Research): the UV split into
// flowParams.x cells, each cell's direction read from the flow map at its corner, dir = (1 - 2 flow.r, 2 flow.g - 1); normals sampled at
// uv * normalTileScale + dir * time * flowParams.y (a pure slide inside a cell, no stretching), the 4 corner samples blended by smoothstep;
// normal xy = sample * normalAdjust.x + normalAdjust.y (BO3 water's normalAdjustAndGloss.xy, Cold War's normalAdjustAndPerceptualRoughness.xy).
// Constants carry Cold War's names and values: cwFlowParams = flowParams, cwNormalTile = normalTileScale, cwNormalAdjust = normalAdjust.xy,
// cwWetTint = colorTint (the wet darkening of the surface under it: albedo x lerp(1, tint, coverage); colour stays its own).
// Reveal: Cold War's soft reveal threshold, as cw_decal_reveal_shared.hlsl. Gloss: Cold War's roughness range + the normal map's variance.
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
Texture2D<float4> normalMap;
Texture2D<float4> revealMap;
Texture2D<float4> flowMap;
SamplerState colorSampler;
SamplerState normalSampler;
SamplerState revealSampler;
float baseNormalHeight;
float2 revealScale;
float alphaRevealSoftEdge;
float alphaRevealRamp;
float2 cwRoughnessRange;
float2 cwRevealOffset;
float cwRevealRotation;
float cwInvertReveal;
float4 cwFlowParams;
float2 cwNormalTile;
float2 cwNormalAdjust;
float cwWetTint;
struct CwDecalFlowInput
{
    float4 position:SV_POSITION;
    float color:COLOR1;
    float2 texCoords:TEXCOORD0;
    float3 worldNormal:TEXCOORD1;
    float3 offPosition:TEXCOORD4;
};
struct CwDecalFlowOutput
{
    float4 albedo:SV_TARGET0;
    float4 normalGloss:SV_TARGET1;
    float4 reflectanceOcclusion:SV_TARGET2;
};
CwDecalFlowInput vs_main(GBufferVertexInput v,uint instance:INSTANCE_SEMANTIC)
{
    CwDecalFlowInput p;
    float3 position=v.position;
    float3 normal=Vertex_DecodeNormal(v.normal);
    float3 tangent=Vertex_DecodeNormal(v.tangent.xyz);
    GPUSkin_SkinVertex(position,normal,tangent,v.weights,v.indices,instance);
    position=Transform_PositionToWorld(position,instance);
    p.position=Transform_OffsetToClip(position);
    p.offPosition=position-Transform_GetCameraWorldPosition();
    p.worldNormal=Transform_NormalToWorld(normal,instance);
    p.texCoords=v.texCoords;p.color=v.color.a;
    return p;
}
float CwFlow_RevealAlpha(float2 uv,float vertexAlpha)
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
float2 CwFlow_EncodeNormal(float3 n,uint direction)
{
    // Exact float constants and direction basis from stock BO3 cached DXBC (as cw_decal_reveal_shared.hlsl).
    float basis=asfloat(0x3f13cd3a);
    float3 z=float3((direction&2)!=0 ? -basis:basis,(direction&1)!=0 ? -basis:basis,(((direction&2)>>1)!=(direction&1)) ? -basis:basis);
    float3 x=z*float3(asfloat(0x3f3504f3),-asfloat(0x3fb504f3),asfloat(0x3f3504f3));
    float3 y=float3(z.x*-asfloat(0x3f9cc471),0,z.z*asfloat(0x3f9cc471));
    return float2(dot(n,x),dot(n,y))*rsqrt(abs(dot(n,z))+1)*asfloat(0x3f169697)+0.5;
}
bool CwFlow_Finite(float3 value)
{
    float l=dot(value,value);
    return l>0.0 && isfinite(l);
}
float3 CwFlow_WorldNormal(float3 t,float3 bt,float3 tangentNormal,float3 inputWorldNormal)
{
    float3 result=float3(0,0,1);
    [branch]
    if(CwFlow_Finite(inputWorldNormal))
    {
        float3 worldNormal=normalize(inputWorldNormal);
        result=worldNormal;
        [branch]
        if(CwFlow_Finite(t) && CwFlow_Finite(bt))
        {
            float invMax=rsqrt(max(dot(t,t),dot(bt,bt)));
            t*=invMax;bt*=invMax;
            [branch]
            if(CwFlow_Finite(t) && CwFlow_Finite(bt))
            {
                float3 combined=tangentNormal.x*normalize(t)+tangentNormal.y*normalize(bt)+tangentNormal.z*worldNormal;
                [branch]
                if(CwFlow_Finite(combined))
                    result=normalize(combined);
            }
        }
    }
    return result;
}
float CwFlow_Gloss(float variance)
{
    float v=variance+1.0;
    float filtered=sqrt(sqrt(1e-8+(v*v*v-v)/(6.0*v*v-2.0)));
    float lo=max(cwRoughnessRange.x,.001);
    float hi=max(cwRoughnessRange.y,lo+.001);
    float roughness=saturate(lerp(lo,hi,filtered));
    float r4=max(roughness*roughness*roughness*roughness,1e-6);          // Cold War roughness -> BO3 gloss (as GBuffer_PackGloss stores it)
    return saturate(log2(max(2.0/r4-2.0,1e-6))/17.0);
}
float2 CwFlow_Sample(float2 corner,float cells,float2 nuv,float slide,float2 gx,float2 gy)
{
    float2 f=flowMap.SampleLevel(colorSampler,corner/cells,0).rg;
    float2 dir=float2(1.0-2.0*f.r,2.0*f.g-1.0);          // BO3 water's flow direction
    return normalMap.SampleGrad(normalSampler,nuv+dir*slide,gx,gy).rg;
}
float2 CwFlow_Normal(float2 uv)
{
    float cells=max(cwFlowParams.x,1.0);
    float2 g=uv*cells;
    float2 base=floor(g);
    float2 fr=g-base;
    float2 w=fr*fr*(3.0-2.0*fr);
    float2 nuv=uv*cwNormalTile;
    float2 gx=ddx_coarse(nuv),gy=ddy_coarse(nuv);
    float slide=GetTime()*cwFlowParams.y;
    float2 s00=CwFlow_Sample(base,cells,nuv,slide,gx,gy);
    float2 s10=CwFlow_Sample(base+float2(1,0),cells,nuv,slide,gx,gy);
    float2 s01=CwFlow_Sample(base+float2(0,1),cells,nuv,slide,gx,gy);
    float2 s11=CwFlow_Sample(base+float2(1,1),cells,nuv,slide,gx,gy);
    float2 s=lerp(lerp(s00,s10,w.x),lerp(s01,s11,w.x),w.y);
    return s*cwNormalAdjust.x+cwNormalAdjust.y;
}
CwDecalFlowOutput ps_gbuffer(CwDecalFlowInput p,uint front:SV_IsFrontFace)
{
    CwDecalFlowOutput o;
    float alpha=CwFlow_RevealAlpha(p.texCoords,p.color);
    // albedo: premultiplied blend, rgb 0 and alpha = coverage x (1 - tint) -> the colour under it times lerp(1, tint, coverage)
    o.albedo=float4(0,0,0,alpha*saturate(1.0-cwWetTint));
    float2 xy=CwFlow_Normal(p.texCoords);
    float variance=0.0;
    float3 tangentNormal=float3(xy,sqrt(saturate(1.0-dot(xy,xy))));
    float3 dx=ddx_coarse(-p.offPosition),dy=ddy_coarse(-p.offPosition);
    float2 ux=ddx_coarse(p.texCoords),uy=ddy_coarse(p.texCoords);
    float3 crossY=cross(dy,p.worldNormal),crossX=cross(p.worldNormal,dx);
    float3 tt=crossY*ux.x+crossX*uy.x,bt=crossY*ux.y+crossX*uy.y;
    float3 n=CwFlow_WorldNormal(tt,bt,tangentNormal,p.worldNormal)*(front!=0?1:-1);
    float4 previous=resolvedNormal.Load(int3(uint2(p.position.xy),0));
    float3 packed=0;
    if(previous.z>0)
    {
        float2 encoded=CwFlow_EncodeNormal(n,(uint)(previous.w*3.0+.5));
        float gloss=CwFlow_Gloss(variance);
        float base=previous.z>=.5?asfloat(0x3f000000):asfloat(0x3ac0300c);
        packed=float3(encoded,gloss*asfloat(0x3efebfb0)+base);
    }
    o.normalGloss=float4(packed*alpha,alpha);
    o.reflectanceOcclusion=float4(0,0,0,0);          // reflectance and occlusion under it stay
    return o;
}
float4 ps_unlit(CwDecalFlowInput p):SV_TARGET
{
    float a=CwFlow_RevealAlpha(p.texCoords,p.color);
    return float4(0,0,0,a*saturate(1.0-cwWetTint));
}
