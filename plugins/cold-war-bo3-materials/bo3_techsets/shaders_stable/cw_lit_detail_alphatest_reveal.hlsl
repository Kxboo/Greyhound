// cw_lit_detail_alphatest_reveal: lit surface with a detail normal map, cut out by a reveal map and the vertex alpha (Cold War blend layers:
// grass over paving, cliff edges). colour x tint (tint mask); gloss map and AO with BASE_SPEC (the _plus techset).
// (2026-12-07, mp_kgb bulletin board: its papers were BLACK in game and Radiant) the vertex RGB no longer multiplies the colour: Cold War stores
// 0 0 0 0 on those papers and draws them white, so its shader does not tint by it (BO3's own lit types do not either: 196 other KGB materials
// carry RGB 0 on some faces and draw normally). The vertex ALPHA still reveals (CwRevealReveal).
// Made 2026-11-25 from zm_red_native_detail_reveal.hlsl: the zm_red-only clamp of the colour by the detail texture and unused constants removed.
#if TOOLSGFX && GENERATE_MOTION_VECTOR
#undef GENERATE_MOTION_VECTOR
#define GENERATE_MOTION_VECTOR 0
#endif
#include "lib/silver_cw_lib_globals.hlsl"
#include "lib/silver_cw_lib_vertdecl_vertex_tangentspace.hlsl"
#include "lib/silver_cw_lib_gpu_skin.hlsl"
#include "lib/silver_cw_lib_gbuffer.hlsl"
SamplerState colorSampler;
SamplerState normalSampler;
SamplerState specColorSampler;
SamplerState aoSampler;
SamplerState revealSampler;
SamplerState heightSampler;
Texture2D<float4> colorMap;
Texture2D<float3> normalMap;
Texture2D<float> glossMap;
Texture2D<float> aoMap;
Texture2D<float> revealMap;
Texture2D<float3> detailMap;
Texture2D<float> tintMask;
float2 detailScale;
float detailScaleHeight;
float3 colorTint;
float baseNormalHeight;
float2 glossRange;
float2 revealScale;
float alphaRevealSoftEdge;
float alphaRevealRamp;
float cwInvertReveal;
struct CwRevealInput
{
 float4 position:SV_POSITION;
 float4 color:COLOR0;
 float2 texCoords:TEXCOORD0;
 float3 worldNormal:TEXCOORD1;
 float3 worldPosition:TEXCOORD2;
 float3 offPosition:TEXCOORD3;
#if GENERATE_MOTION_VECTOR
 float4 motionVector:TEXCOORD7;
#endif
};
struct CwRevealOutput
{
 float4 Albedo:SV_TARGET0;
 float4 NormalGloss:SV_TARGET1;
 float4 ReflectanceOcclusion:SV_TARGET2;
#if GENERATE_MOTION_VECTOR
 float2 Velocity:SV_TARGET3;
#endif

};
CwRevealInput vs_main(const GBufferVertexInput vertex,const uint instance:INSTANCE_SEMANTIC)
{
 CwRevealInput p;
 float3 position=vertex.position;
 float3 normal=Vertex_DecodeNormal(vertex.normal);
 float3 tangent=Vertex_DecodeNormal(vertex.tangent.xyz);
#if GENERATE_MOTION_VECTOR
 p.motionVector=Transform_GenerateMotionVector(position,vertex.weights,vertex.indices,instance);
#endif
 GPUSkin_SkinVertex(position,normal,tangent,vertex.weights,vertex.indices,instance);
 position=Transform_PositionToWorld(position,instance);
 p.position=Transform_OffsetToClip(position);
 p.worldPosition=position;
 p.offPosition=position-Transform_GetCameraWorldPosition();
 p.worldNormal=normalize(Transform_NormalToWorld(normal,instance));
 p.texCoords=vertex.texCoords;
 // vertex colour: 2.2 transfer on RGB, alpha unchanged (as the shader this was adapted from)
 p.color=float4(pow(abs(vertex.color.rgb),2.2),vertex.color.a);
 return p;
}
void CwRevealFrame(float3 offPosition,float3 normal,float2 uv,out float3 tangent,out float3 binormal)
{
 float3 dpdx=ddx_coarse(-offPosition),dpdy=ddy_coarse(-offPosition);
 float2 duvdx=ddx_coarse(uv),duvdy=ddy_coarse(uv);
 float3 a=cross(dpdy,normal),b=cross(normal,dpdx);
 tangent=a*duvdx.x+b*duvdy.x;
 binormal=a*duvdx.y+b*duvdy.y;
 float scale=rsqrt(max(max(dot(tangent,tangent),dot(binormal,binormal)),1e-20));
 tangent*=scale;
 binormal*=scale;
}
float CwRevealReveal(float2 uv,float vertexAlpha)
{
 float mask=revealMap.Sample(revealSampler,uv*revealScale).r;
 if(cwInvertReveal!=0)mask=1-mask;
 float v=saturate(vertexAlpha*0.998+0.001);
 float inverse=1-v;
 float ramp=saturate(alphaRevealRamp);
 float lower=saturate(inverse-alphaRevealSoftEdge*exp2(log2(v)*ramp));
 float upper=saturate(inverse+alphaRevealSoftEdge*exp2(log2(inverse)*ramp));
 float alpha=saturate((mask-lower)/max(upper-lower,1e-8));
 return alpha;
}
CwRevealOutput ps_main(const CwRevealInput p,const uint isFrontFace:SV_IsFrontFace)
{
 CwRevealOutput output;
 float3 normal=normalize(p.worldNormal),tangent,binormal;
 CwRevealFrame(p.offPosition,normal,p.texCoords,tangent,binormal);
 float3 hit=float3(p.texCoords,0);
 clip(CwRevealReveal(hit.xy,p.color.a)-0.5);
 float4 albedo=colorMap.Sample(colorSampler,hit.xy);
 albedo.rgb*=lerp(1.0,colorTint,tintMask.Sample(colorSampler,hit.xy));
 albedo.a=1.0; // BO3 opaque GBuffer contract
 float4 normalTex=GBuffer_DecodeNormal(normalMap.Sample(normalSampler,hit.xy),baseNormalHeight);
 float3 baseTex=normalMap.Sample(normalSampler,hit.xy);
 float3 detailTex=detailMap.Sample(normalSampler,hit.xy*detailScale);
 float2 baseXY=lerp(float2(.5,.5),baseTex.xy,baseNormalHeight)*1.9921875-1;
 float2 detailXY=detailTex.xy*1.9921875-1;
 float2 combinedXY=baseXY+detailXY*detailScaleHeight;
 normalTex.xyz=normalize(float3(combinedXY,1-.6*dot(combinedXY,combinedXY)));
 normalTex.w=min(pow(baseTex.z*baseNormalHeight,2)/3,1)+min(detailTex.z*detailTex.z/3,1)*detailScaleHeight;
#if BASE_SPEC
 float rawGloss=glossMap.Sample(specColorSampler,hit.xy);
#else
 float rawGloss=1;
#endif
 float nativeGloss=max(saturate(lerp(glossRange.x,glossRange.y,rawGloss)/17.0),0.01)*17.0;
 output.NormalGloss=GBuffer_CalculateNormalGloss(normal,tangent,binormal,isFrontFace,normalTex,nativeGloss,float2(0,1));
 output.ReflectanceOcclusion=GBuffer_CalculateReflectanceOcclusion(p.position.xy,isFrontFace,albedo,float3(.04,.04,.04),float3(1,1,1),
#if BASE_SPEC
 aoMap.Sample(aoSampler,hit.xy),
#else
 1.0,
#endif
 false,false);
 output.Albedo=albedo;
#if GENERATE_MOTION_VECTOR
 output.Velocity=MotionVector_CalculateVelocity(p.position.xy,p.motionVector);
#endif
 return output;
}
