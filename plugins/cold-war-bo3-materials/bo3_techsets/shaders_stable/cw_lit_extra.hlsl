// cw_lit_extra: a lit surface (as lit / lit_plus / lit_detail / lit_detail_plus) with what Cold War's material adds and BO3's stock types lack
// (2026-12-09, Gas Station: how the ground meshes and rocks meet the terrain). Made by cwbo3\extras.py. The surface itself as
// cw_lit_detail_alphatest_reveal.hlsl (in game since 2026-11-25) without its cut; the colour tint weighted by the colour's alpha, as Cold War
// (gravel pixel shader 136831c216250c85) and BO3's own library (albedo *= lerp(1, colorTint, albedo.a)).
// CW_DETAIL_COLOR - Cold War's detailColorMap: colour *= detailColorMap(uv * cwDetailColorScale).rgb (read in Cold War's own gravel shader on
//   Gas Station 2026-12-09: a straight multiply at the material's const_4ba905a8 scale; the gravel's is i_t9_macro_noise_03_c at 0.0125, the
//   same macro noise the terrain's gravel layer carries, so the gravel mesh flows into the gravel terrain).
// CW_GRIME - Cold War's weather grime (granite rock pixel shader 1bda2640434cc494, research\weather_grime_20261209):
//   d = saturate(dot(N, layer direction));  a = saturate((d^harshness - threshold) / max(1e-4, 1 - threshold)) * blend weight
//   w = breakup(uv * tile).r * a;  colour = lerp(colour, grime colour(uv) * layer tint, w);  normal = lerp(N, the grime normal, w)
//   The grime's own roughness is NOT translated (Cold War's needs its normal maps' variance, which BO3's normal maps do not keep): the
//   surface keeps its gloss under the grime (said in extras.py).
// CW_VERTEX_COLOR - Cold War's world ground meshes multiply their colour by the painted vertex colour, raised to 2.2 in the vertex shader
//   (Gas Station's lot, pixel 22de992d34fdff5f, COLOR0.xyz read; 206 grey on its vertices = x0.62). BO3's lit types drop it (12-09).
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
Texture2D<float4> colorMap;
Texture2D<float3> normalMap;
Texture2D<float> glossMap;
Texture2D<float> aoMap;
Texture2D<float3> detailMap;
float2 detailScale;
float detailScaleHeight;
float3 colorTint;
float baseNormalHeight;
float2 glossRange;
#if CW_DETAIL_COLOR
Texture2D<float4> cwDetailColor;
float2 cwDetailColorScale;
#endif
#if CW_GRIME
SamplerState revealSampler;
Texture2D<float> revealMap;          // the material's weatherGrimeBreakUpMap
Texture2D<float4> cwGrimeColor;
Texture2D<float3> cwGrimeNormal;
float4 cwGrimeVector;                // xyz the layer's direction (weatherVector), w its blend weight
float4 cwGrimeTint;                  // xyz the layer's tint (weatherTint, linear)
float4 cwGrimeShape;                 // x harshness, y threshold, z weatherGrimeDetailScaleHeight
float2 cwGrimeTile;                  // weatherGrimeBreakUpMapTile
#endif
struct CwExtraInput
{
 float4 position:SV_POSITION;
 float2 texCoords:TEXCOORD0;
 float3 worldNormal:TEXCOORD1;
 float3 worldPosition:TEXCOORD2;
 float3 offPosition:TEXCOORD3;
#if CW_VERTEX_COLOR
 float3 vertexColor:TEXCOORD4;
#endif
#if GENERATE_MOTION_VECTOR
 float4 motionVector:TEXCOORD7;
#endif
};
struct CwExtraOutput
{
 float4 Albedo:SV_TARGET0;
 float4 NormalGloss:SV_TARGET1;
 float4 ReflectanceOcclusion:SV_TARGET2;
#if GENERATE_MOTION_VECTOR
 float2 Velocity:SV_TARGET3;
#endif
};
CwExtraInput vs_main(const GBufferVertexInput vertex,const uint instance:INSTANCE_SEMANTIC)
{
 CwExtraInput p;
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
#if CW_VERTEX_COLOR
 p.vertexColor=pow(abs(vertex.color.rgb),2.2);
#endif
 return p;
}
void CwExtraFrame(float3 offPosition,float3 normal,float2 uv,out float3 tangent,out float3 binormal)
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
CwExtraOutput ps_main(const CwExtraInput p,const uint isFrontFace:SV_IsFrontFace)
{
 CwExtraOutput output;
 float3 normal=normalize(p.worldNormal),tangent,binormal;
 CwExtraFrame(p.offPosition,normal,p.texCoords,tangent,binormal);
 float2 uv=p.texCoords;
 float4 albedo=colorMap.Sample(colorSampler,uv);
 albedo.rgb*=lerp(float3(1,1,1),colorTint,albedo.a);
#if CW_VERTEX_COLOR
 albedo.rgb*=p.vertexColor;
#endif
#if CW_DETAIL_COLOR
 albedo.rgb*=cwDetailColor.Sample(colorSampler,uv*cwDetailColorScale).rgb;
#endif
 albedo.a=1.0; // BO3 opaque GBuffer contract
 float3 baseTex=normalMap.Sample(normalSampler,uv);
 float3 detailTex=detailMap.Sample(normalSampler,uv*detailScale);
 float2 baseXY=lerp(float2(.5,.5),baseTex.xy,baseNormalHeight)*1.9921875-1;
 float2 detailXY=detailTex.xy*1.9921875-1;
 float2 combinedXY=baseXY+detailXY*detailScaleHeight;
 float4 normalTex;
 normalTex.xyz=normalize(float3(combinedXY,1-.6*dot(combinedXY,combinedXY)));
 normalTex.w=min(pow(baseTex.z*baseNormalHeight,2)/3,1)+min(detailTex.z*detailTex.z/3,1)*detailScaleHeight;
#if CW_GRIME
 {
  float3 worldN=normalize(tangent*normalTex.x+binormal*normalTex.y+normal*normalTex.z);
  float d=saturate(dot(worldN,cwGrimeVector.xyz));
  float a=saturate((exp2(log2(max(d,1e-6))*cwGrimeShape.x)-cwGrimeShape.y)/max(1e-4,1-cwGrimeShape.y))*cwGrimeVector.w;
  float w=revealMap.Sample(revealSampler,uv*cwGrimeTile).r*a;
  float3 grime=cwGrimeColor.Sample(colorSampler,uv).rgb*cwGrimeTint.xyz;
  albedo.rgb=lerp(albedo.rgb,grime,w);
  float2 gxy=(cwGrimeNormal.Sample(normalSampler,uv).xy*1.9921875-1)*cwGrimeShape.z+detailXY*detailScaleHeight;
  float3 gn=normalize(float3(gxy,1-.6*dot(gxy,gxy)));
  normalTex.xyz=normalize(lerp(normalTex.xyz,gn,w));
 }
#endif
 float rawGloss=glossMap.Sample(specColorSampler,uv);
 float nativeGloss=max(saturate(lerp(glossRange.x,glossRange.y,rawGloss)/17.0),0.01)*17.0;
 output.NormalGloss=GBuffer_CalculateNormalGloss(normal,tangent,binormal,isFrontFace,normalTex,nativeGloss,float2(0,1));
 output.ReflectanceOcclusion=GBuffer_CalculateReflectanceOcclusion(p.position.xy,isFrontFace,albedo,float3(.04,.04,.04),float3(1,1,1),aoMap.Sample(aoSampler,uv),false,false);
 output.Albedo=albedo;
#if GENERATE_MOTION_VECTOR
 output.Velocity=MotionVector_CalculateVelocity(p.position.xy,p.motionVector);
#endif
 return output;
}
