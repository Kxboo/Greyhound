// CW portal-centre / heat-wave FXP material pass translated to BO3.
// Source: captured CW pixel shaders
//   3f10bf868b54...  (CW techsets 522df18c / 538c9a2f: colorMap alpha)
//   e53ece1810df...  (CW techset 5563d1a1: alphaMap red x alphaScalar)
// read live from Cold War (read-only) on 2026-10-15; equations follow the DXIL instruction order.
// Requires the stock specialty/lit_emissive_fx vertex interface (same PS signature as
// figgle/cw_fxp_bo3_ps.hlsl). CW's edge UV (VS output TEXCOORD10) is UV0 through the edge UV set
// with parallax; it is evaluated here per pixel from the same inputs.
// CW renderTargetSize/gameTime/relHDRExposure map to the BO3 PerSceneConsts fields of the same names.
// CW's final BT.709->BT.2020 colour matrix is not applied (BO3 renders in BT.709); fog, exposure
// (relHDRExposure.y), clamping and OIT come from the shared BO3 output adapter.

// Bundled include: figgle/cw_fxp_bo3_output.hlsli
// BO3 output adapter, reconstructed against specialty_lit_emissive_fx PS
// 22BAIMPWMCR6KQVDMBPJDDU7UL. Material math is kept in cw_fxp_material.hlsli.
#ifndef FIGGLE_CW_FXP_BO3_OUTPUT
#define FIGGLE_CW_FXP_BO3_OUTPUT

// Bundled include: lib/globals.hlsl
#ifndef __LIB_GLOBALS__
#define __LIB_GLOBALS__

// Maybe actually do this sometime
// TO-DO:
// Move most normal operations to vertdecl_vertex_tangentspace.hlsl
// Put all operations related to bi-tangents/bi-normals in vertdecl_vertex_binormal.hlsl

// Credits to Scobulala for this
#if TOOLSGFX
#define INSTANCE_SEMANTIC INSTANCEID
#else
#define INSTANCE_SEMANTIC TEXCOORD15
#endif

// Bundled include: code/hlslcodeinstancing.h
#ifndef __CODE_INSTANCING__
#define __CODE_INSTANCING__

#if TOOLSGFX

struct CodeObjectConsts 
{
	row_major float4x4 worldMatrix;
	float4 customFloat4s[7];
	int4 customInt4s;
	uint hasBones;
	uint hasSiegeAnim;
	float siegeAnimOffset;
	float sortDepth;
};

StructuredBuffer<CodeObjectConsts> gObjectInstanceData : register(t30);

#else

struct GpuBoneData
{
	row_major float3x4 objMatrixT;
	float4 extra;
};

struct ModelInstanceData
{
	uint boneArrayIndex;
	uint shaderConstantSet;
	uint flagsAndPrevFrameIndex;
	uint worldMatrix;
	uint siegeAnimStateOffset;
	uint prevFrameSiegeAnimStateOffset;
};

struct GpuShaderConstantSet
{
	float4 scriptVector0;
	float4 scriptVector1;
	float4 scriptVector2;
	float4 scriptVector3;
	float4 scriptVector4;
	float4 scriptVector5;
	float4 scriptVector6;
	float4 scriptVector7;
	float4 weaponParam0;
	float4 weaponParam1;
	float4 weaponParam2;
	float4 weaponParam3;
	float4 weaponParam4;
	float4 weaponParam5;
	float4 weaponParam6;
	float4 weaponParam7;
	float4 characterParam0;
	float4 characterParam1;
	float4 characterParam2;
	float4 characterParam3;
	float4 characterParam4;
	float4 characterParam5;
	float4 characterParam6;
	float4 characterParam7;
};

StructuredBuffer<ModelInstanceData> modelInstanceBuffer : register(t4);
StructuredBuffer<GpuBoneData> boneMatrixBuffer : register(t5);
StructuredBuffer<GpuBoneData> boneMatrixBufferPrevFrame : register(t8);

#endif

#endif


// Bundled include: code/hlslregreserve.h
#ifndef __CODE_REG_RESERVE__
#define __CODE_REG_RESERVE__

#endif


// Bundled include: code/hlslcodeconstantbuffers.h
#ifndef __CODE_CONSTANT_BUFFERS__
#define __CODE_CONSTANT_BUFFERS__

// Bundled include: hlslcodedefines.h
#ifndef __CODE_DEFINES__
#define __CODE_DEFINES__

// Bundled include: gfxcore/hlslcoredefines.h
#ifndef __GFX_CORE_DEFINES__
#define __GFX_CORE_DEFINES__

// Bundled include: hlslcoreplatform.h
#ifndef __GFX_CORE_PLATFORMS__
#define __GFX_CORE_PLATFORMS__

#endif


// Having these here might not be correct possibly moving it to hlslcoretypes

#define M_PI 3.141592653589793

struct CoreFogConstants
{
	float4 fogColor;
	float4 sunFogColor;
	float K0;
	float skyK0;
	float expMul;
	float expAdd;
	float heightFalloff;
	float skyHeightFalloff;
	float K0b;
	float padding0;
	float skyK0b;
	float3 wldSunFogDir;
	float2 sunFogAngles;
	float atmospheresunstrength;
	float atmosphereMieSchlickK;
	float2 atmosphereskyfogdensityatcamera;
	float atmosphereExtinctionIntensity;
	float atmosphereInScatterIntensity;
	float3 atmosphereRayleighDensity;
	float atmospherehazebasedist;
	float3 atmosphereMieDensity;
	float atmospherehazefadedist;
	float3 atmosphereTotalDensity;
	float worldfogskysize;
	float3 atmosphereInScatterIntensityOverTotalDensity;
	float blendAmount;
	float2 atmosphereskyfogheightdensityscale;
	float2 atmospherefogdistanceoffset;
	float2 atmospherefogdistancedensityscale;
	float2 atmospherefogheightdensityscale;
	float2 atmospherefogdensityatcamera;
	float2 padding1;
};

struct SSTConstants
{
	float2 dimensionInTiles;
	float inchesPerTexel;
	float spanInInches;
};

struct SSTLightingConstants
{
	SSTConstants constants;
	row_major float4x4 offToPinTransform;
	float coordScale;
	uint rootOffset;
	uint2 pad0;
};

struct SSTMinMaxConstants
{
	float2 sstToMinMaxScale;
	float2 pad0;
	float2 halfMinTexelSize;
	float rcpInchesDimLevel0;
	float shadowBiasInches;
};

struct CoreSunConstants
{
	float3 wldDir;
	float splitDepthOffset;
	float3 color;
	float specScale;
	float globalProbeExposure;
	float3 avgGlobalProbeColor;
	float4 splitPinTransform[3];
	uint sunCookieIndex;
	float sunCookieIntensity;
	float sunVolumetricCookieIntensity;
	uint toolsGfxDisableSunShadow;
	float4 sunCookieTransform[2];
	float intensity;
	int splitArrayOffset;
	float2 pad0;
	SSTLightingConstants sstLightingConstants;
};

struct CoreGlobalProbePack
{
	uint4 data[3];
};

struct CoreWeatherConsts
{
	float rain;
	float windSpeed;
	float windDirSin;
	float windDirCos;
	float weatherTile;
	float3 weatherVector;
	float3 weatherVector2;
	float padding0;
	float3 weatherTint;
	float padding1;
	float3 weatherTint2;
	float padding2;
};

struct CoreVolumetricConstants
{
	uint firstSpotLight;
	uint lastSpotLight;
	uint firstOmniLight;
	uint lastOmniLight;
	uint firstProbe;
	uint lastProbe;
	uint padding0;
	uint padding1;
};

struct CoreDecalConstantsPack
{
	uint4 data[8];
};

struct CoreReflectionProbeAttenuationPack
{
	uint4 data[6];
};

struct CoreReflectionProbePack
{
	float3 offOrigin; // 0x0 -> 0xC
	float3x3 invOrient; // 0xC -> 0x30
	float3 size; // 0x30 -> 0x3C
	float3 probeCenter; // 0x3C -> 0x48
	float weightMul; // 0x48 -> 0x4C
	float3 volumeCoordMul; // 0x4C -> 0x58
	float3 volumeCoordAdd; // 0x58 -> 0x64
	float exposure; // 0x64 -> 0x68
	float3 avgCubeColor; // 0x68 -> 0x74
	uint firstBlend_fade; // 0x74 -> 0x78 // packed as: (ushort and half)
	uint arraySlot_numBlends; // 0x78 -> 0x7C
	float4 prbClipPlanes[6]; // 0x80 -> 0xE0
};

struct CoreLightConstantsPack
{
	float3 offOrigin;
	float3 color;
	uint flags;
	float nearMul;
	float nearAdd;
	float farMul;
	float farAdd;
	float dAttenuation;
	float mShadowPenumbraRadius;
	float3 offProjOrigin;
	uint4 data[11];
};

struct CoreCullConstantsPack
{
	float3 origin;
	half3 bbExtents;
	half data1;
	uint3 data2;
	uint4 data3[3];
};

#endif


// Bundled include: lib/hlsl_to_pssl.h
#ifndef __LIB_HLSL_TO_PSSL__
#define __LIB_HLSL_TO_PSSL__

#endif


// Bundled include: gfxcore/hlslcorepssl_to_hlsl.h
#ifndef __GFX_CORE_PSSL_TO_HLSL__
#define __GFX_CORE_PSSL_TO_HLSL__

#endif


#if TOOLSGFX

struct CodeSceneTransforms
{
	row_major float4x4 wldToCamMatrix;
	row_major float4x4 camToOffMatrix;
	row_major float4x4 offToCamMatrix;
	row_major float4x4 camToClpMatrix;
	row_major float4x4 camToWldMatrix;
	row_major float4x4 wldToClpMatrix;
	row_major float4x4 offToClpMatrix;
	row_major float4x4 clpToCamMatrix;
};

struct TriDensitySettings
{
	uint4 flags;
	float4 params;
};

struct ShaderDebugConstants
{
	float4 debugTunable0;
	float4 debugTunable1;
	float4 debugTunable2;
	float4 debugTunable3;
	float debugSlider0;
	float debugSlider1;
	float debugSlider2;
	float debugSlider3;
	uint debugToggle0;
	uint debugToggle1;
	uint debugToggle2;
	uint debugToggle3;
};

struct CodeSceneConsts
{
	CodeSceneTransforms transforms;
	CoreFogConstants fog;
	CoreSunConstants sun;
	CoreGlobalProbePack globalProbe;
	CoreWeatherConsts weather;
	TriDensitySettings triDensity;
	SSTLightingConstants outdoorOcclusionTreeConstants;
	float4 outdoorPinToWorldZ;
	ShaderDebugConstants shaderDebugConstants;
	float3 wldCameraPosition;
	float padding1;
	float4 viewSpaceScaleBias;
	uint2 renderTargetSize;
	float2 renderTargetInvSize;
	float nearClip;
	float farClipScale;
	float time;
	float siegeTime;
	float exposure;
	float invExposure;
	float exposureClamped;
	float padding2;
	uint numLights;
	uint numProbes;
	uint numShadowedLights;
	uint numOverrideProbes;
	uint lightingMode;
	uint numLitFogVolumes;
	uint numComputeSprites;
	uint padding3;
	float2 gSpotShadowResolutionAndRcp;
	uint computeSpritesDebug;
	uint numComputeLmaps;
	float2 skyRotation;
	float skySize;
	float skyTransition;
	uint forceViewToNormal;
	uint numForwardDecals;
	uint numAttenuationVolumes;
	uint fullHDR;
	float4 extraClipPlane0;
	float4 extraClipPlane1;
};

struct CodeObjectBonesConst 
{
	row_major float3x4 objMatrixT;
	float4 extra;
};

#endif

#endif


// Bundled include: hlslcodeinstancing.h
#ifndef __CODE_INSTANCING__
#define __CODE_INSTANCING__

#if TOOLSGFX

struct CodeObjectConsts 
{
	row_major float4x4 worldMatrix;
	float4 customFloat4s[7];
	int4 customInt4s;
	uint hasBones;
	uint hasSiegeAnim;
	float siegeAnimOffset;
	float sortDepth;
};

StructuredBuffer<CodeObjectConsts> gObjectInstanceData : register(t30);

#else

struct GpuBoneData
{
	row_major float3x4 objMatrixT;
	float4 extra;
};

struct ModelInstanceData
{
	uint boneArrayIndex;
	uint shaderConstantSet;
	uint flagsAndPrevFrameIndex;
	uint worldMatrix;
	uint siegeAnimStateOffset;
	uint prevFrameSiegeAnimStateOffset;
};

struct GpuShaderConstantSet
{
	float4 scriptVector0;
	float4 scriptVector1;
	float4 scriptVector2;
	float4 scriptVector3;
	float4 scriptVector4;
	float4 scriptVector5;
	float4 scriptVector6;
	float4 scriptVector7;
	float4 weaponParam0;
	float4 weaponParam1;
	float4 weaponParam2;
	float4 weaponParam3;
	float4 weaponParam4;
	float4 weaponParam5;
	float4 weaponParam6;
	float4 weaponParam7;
	float4 characterParam0;
	float4 characterParam1;
	float4 characterParam2;
	float4 characterParam3;
	float4 characterParam4;
	float4 characterParam5;
	float4 characterParam6;
	float4 characterParam7;
};

StructuredBuffer<ModelInstanceData> modelInstanceBuffer : register(t4);
StructuredBuffer<GpuBoneData> boneMatrixBuffer : register(t5);
StructuredBuffer<GpuBoneData> boneMatrixBufferPrevFrame : register(t8);

#endif

#endif


// Bundled include: gfxcore/hlslcoretypes.h
#ifndef __GFX_CORE_TYPES__
#define __GFX_CORE_TYPES__

// Bundled include: hlslcoreenums.h
#ifndef __GFX_CORE_ENUMS__
#define __GFX_CORE_ENUMS__

// Bundled include: hlslcoredefines.h
#ifndef __GFX_CORE_DEFINES__
#define __GFX_CORE_DEFINES__

// Bundled include: hlslcoreplatform.h
#ifndef __GFX_CORE_PLATFORMS__
#define __GFX_CORE_PLATFORMS__

#endif


// Having these here might not be correct possibly moving it to hlslcoretypes

#define M_PI 3.141592653589793

struct CoreFogConstants
{
	float4 fogColor;
	float4 sunFogColor;
	float K0;
	float skyK0;
	float expMul;
	float expAdd;
	float heightFalloff;
	float skyHeightFalloff;
	float K0b;
	float padding0;
	float skyK0b;
	float3 wldSunFogDir;
	float2 sunFogAngles;
	float atmospheresunstrength;
	float atmosphereMieSchlickK;
	float2 atmosphereskyfogdensityatcamera;
	float atmosphereExtinctionIntensity;
	float atmosphereInScatterIntensity;
	float3 atmosphereRayleighDensity;
	float atmospherehazebasedist;
	float3 atmosphereMieDensity;
	float atmospherehazefadedist;
	float3 atmosphereTotalDensity;
	float worldfogskysize;
	float3 atmosphereInScatterIntensityOverTotalDensity;
	float blendAmount;
	float2 atmosphereskyfogheightdensityscale;
	float2 atmospherefogdistanceoffset;
	float2 atmospherefogdistancedensityscale;
	float2 atmospherefogheightdensityscale;
	float2 atmospherefogdensityatcamera;
	float2 padding1;
};

struct SSTConstants
{
	float2 dimensionInTiles;
	float inchesPerTexel;
	float spanInInches;
};

struct SSTLightingConstants
{
	SSTConstants constants;
	row_major float4x4 offToPinTransform;
	float coordScale;
	uint rootOffset;
	uint2 pad0;
};

struct SSTMinMaxConstants
{
	float2 sstToMinMaxScale;
	float2 pad0;
	float2 halfMinTexelSize;
	float rcpInchesDimLevel0;
	float shadowBiasInches;
};

struct CoreSunConstants
{
	float3 wldDir;
	float splitDepthOffset;
	float3 color;
	float specScale;
	float globalProbeExposure;
	float3 avgGlobalProbeColor;
	float4 splitPinTransform[3];
	uint sunCookieIndex;
	float sunCookieIntensity;
	float sunVolumetricCookieIntensity;
	uint toolsGfxDisableSunShadow;
	float4 sunCookieTransform[2];
	float intensity;
	int splitArrayOffset;
	float2 pad0;
	SSTLightingConstants sstLightingConstants;
};

struct CoreGlobalProbePack
{
	uint4 data[3];
};

struct CoreWeatherConsts
{
	float rain;
	float windSpeed;
	float windDirSin;
	float windDirCos;
	float weatherTile;
	float3 weatherVector;
	float3 weatherVector2;
	float padding0;
	float3 weatherTint;
	float padding1;
	float3 weatherTint2;
	float padding2;
};

struct CoreVolumetricConstants
{
	uint firstSpotLight;
	uint lastSpotLight;
	uint firstOmniLight;
	uint lastOmniLight;
	uint firstProbe;
	uint lastProbe;
	uint padding0;
	uint padding1;
};

struct CoreDecalConstantsPack
{
	uint4 data[8];
};

struct CoreReflectionProbeAttenuationPack
{
	uint4 data[6];
};

struct CoreReflectionProbePack
{
	float3 offOrigin; // 0x0 -> 0xC
	float3x3 invOrient; // 0xC -> 0x30
	float3 size; // 0x30 -> 0x3C
	float3 probeCenter; // 0x3C -> 0x48
	float weightMul; // 0x48 -> 0x4C
	float3 volumeCoordMul; // 0x4C -> 0x58
	float3 volumeCoordAdd; // 0x58 -> 0x64
	float exposure; // 0x64 -> 0x68
	float3 avgCubeColor; // 0x68 -> 0x74
	uint firstBlend_fade; // 0x74 -> 0x78 // packed as: (ushort and half)
	uint arraySlot_numBlends; // 0x78 -> 0x7C
	float4 prbClipPlanes[6]; // 0x80 -> 0xE0
};

struct CoreLightConstantsPack
{
	float3 offOrigin;
	float3 color;
	uint flags;
	float nearMul;
	float nearAdd;
	float farMul;
	float farAdd;
	float dAttenuation;
	float mShadowPenumbraRadius;
	float3 offProjOrigin;
	uint4 data[11];
};

struct CoreCullConstantsPack
{
	float3 origin;
	half3 bbExtents;
	half data1;
	uint3 data2;
	uint4 data3[3];
};

#endif


#endif


// Bundled include: hlslcorevolumedecal.h
#ifndef __GFX_CORE_VOLUME_DECAL__
#define __GFX_CORE_VOLUME_DECAL__

#endif


#endif


#if TOOLSGFX

cbuffer CodeSceneConstBuffer : register(b9) 
{
	CodeSceneConsts gScene : packoffset(c0.x);
};

cbuffer CodeObjectConstBuffer : register(b10) 
{
	CodeObjectConsts gObject : packoffset(c0.x);
};

cbuffer CodeObjectBonesConstBuffer : register(b11) 
{
	CodeObjectBonesConst gObjectBones[1024] : packoffset(c0.x);
};

#else

cbuffer PerSceneConsts : register(b1)
{
	row_major float4x4 projectionMatrix : packoffset(c0);
	row_major float4x4 viewMatrix : packoffset(c4);
	row_major float4x4 viewProjectionMatrix : packoffset(c8);
	row_major float4x4 inverseProjectionMatrix : packoffset(c12);
	row_major float4x4 inverseViewMatrix : packoffset(c16);
	row_major float4x4 inverseViewProjectionMatrix : packoffset(c20);
	float4 eyeOffset : packoffset(c24);
	float4 adsZScale : packoffset(c25);
	float4 hdrControl0 : packoffset(c26);
	float4 hdrControl1 : packoffset(c27);
	float4 fogColor : packoffset(c28);
	float4 fogConsts : packoffset(c29);
	float4 fogConsts2 : packoffset(c30);
	float4 fogConsts3 : packoffset(c31);
	float4 fogConsts4 : packoffset(c32);
	float4 fogConsts5 : packoffset(c33);
	float4 fogConsts6 : packoffset(c34);
	float4 fogConsts7 : packoffset(c35);
	float4 fogConsts8 : packoffset(c36);
	float4 fogConsts9 : packoffset(c37);
	float3 sunFogDir : packoffset(c38);
	float4 sunFogColor : packoffset(c39);
	float2 sunFog : packoffset(c40);
	float4 zNear : packoffset(c41);
	float3 clothPrimaryTint : packoffset(c42);
	float3 clothSecondaryTint : packoffset(c43);
	float4 renderTargetSize : packoffset(c44);
	float4 upscaledTargetSize : packoffset(c45);
	float4 materialColor : packoffset(c46);
	float4 cameraUp : packoffset(c47);
	float4 cameraLook : packoffset(c48);
	float4 cameraSide : packoffset(c49);
	float4 cameraVelocity : packoffset(c50);
	float4 skyMxR : packoffset(c51);
	float4 skyMxG : packoffset(c52);
	float4 skyMxB : packoffset(c53);
	float4 sunMxR : packoffset(c54);
	float4 sunMxG : packoffset(c55);
	float4 sunMxB : packoffset(c56);
	float4 skyRotationTransition : packoffset(c57);
	float4 debugColorOverride : packoffset(c58);
	float4 debugAlphaOverride : packoffset(c59);
	float4 debugNormalOverride : packoffset(c60);
	float4 debugSpecularOverride : packoffset(c61);
	float4 debugGlossOverride : packoffset(c62);
	float4 debugOcclusionOverride : packoffset(c63);
	float4 debugStreamerControl : packoffset(c64);
	float4 emblemLUTSelector : packoffset(c65);
	float4 colorMatrixR : packoffset(c66);
	float4 colorMatrixG : packoffset(c67);
	float4 colorMatrixB : packoffset(c68);
	float4 gameTime : packoffset(c69);
	float4 gameTick : packoffset(c70);
	float4 subpixelOffset : packoffset(c71);
	float4 viewportDimensions : packoffset(c72);
	float4 viewSpaceScaleBias : packoffset(c73);
	float4 ui3dUVSetup0 : packoffset(c74);
	float4 ui3dUVSetup1 : packoffset(c75);
	float4 ui3dUVSetup2 : packoffset(c76);
	float4 ui3dUVSetup3 : packoffset(c77);
	float4 ui3dUVSetup4 : packoffset(c78);
	float4 ui3dUVSetup5 : packoffset(c79);
	float4 clipSpaceLookupScale : packoffset(c80);
	float4 clipSpaceLookupOffset : packoffset(c81);
	uint4 computeSpriteControl : packoffset(c82);
	float4 invBcTexSizes : packoffset(c83);
	float4 invMaskTexSizes : packoffset(c84);
	float4 relHDRExposure : packoffset(c85);
	uint4 triDensityFlags : packoffset(c86);
	float4 triDensityParams : packoffset(c87);
	float4 voldecalRevealTextureInfo : packoffset(c88);
	float4 extraClipPlane0 : packoffset(c89);
	float4 extraClipPlane1 : packoffset(c90);
	float4 shaderDebug : packoffset(c91);
	uint isDepthHack : packoffset(c92);
}

cbuffer LightingGlobals : register(b2)
{
	uint numLights : packoffset(c0);
	uint numRefProbes : packoffset(c0.y);
	uint numRefProbeBlends : packoffset(c0.z);
	uint numDedicatedLights : packoffset(c0.w);
	float4 clearColor : packoffset(c1);
	float4 sssParams : packoffset(c2);
	CoreFogConstants fogConstants : packoffset(c3);
	CoreSunConstants sunConstants : packoffset(c17);
	SSTMinMaxConstants minMaxConstants : packoffset(c33);
	CoreGlobalProbePack globalProbeConstants : packoffset(c35);
	CoreWeatherConsts weather : packoffset(c38);
	SSTLightingConstants outdoorSSTConstants : packoffset(c43);
	float4 pinToWorldZ : packoffset(c49);
	CoreVolumetricConstants volumetric : packoffset(c50);
	uint viewID : packoffset(c52);
	uint enableCountDebug : packoffset(c52.y);
	uint centerGroupIDx : packoffset(c52.z);
	uint centerGroupIDy : packoffset(c52.w);
	uint viewmodelSunShadowRaw : packoffset(c53);
	uint debugDrawOverlayType : packoffset(c53.y);
	float drawNumLighstScale : packoffset(c53.z);
	float drawNumLightsAlpha : packoffset(c53.w);
	uint probeDebug : packoffset(c54);
	float probeDebugRadius : packoffset(c54.y);
	uint showSunVis : packoffset(c54.z);
	uint enableAO : packoffset(c54.w);
	uint showAO : packoffset(c55);
	uint numGpuCullTilesWidth : packoffset(c55.y);
	uint numGpuCullTilesHeight : packoffset(c55.z);
	int permuteHighlight : packoffset(c55.w);
	uint overdrawOverlayMaxValue : packoffset(c56);
	float overdrawOverlayAlpha : packoffset(c56.y);
	uint overdrawDecals : packoffset(c56.z);
	uint overdrawDecalsLayers : packoffset(c56.w);
	uint permuteStride : packoffset(c57);
	uint numDecals : packoffset(c57.y);
	uint numStaticDecals : packoffset(c57.z);
	uint numDynamicDecals : packoffset(c57.w);
	uint numOverrideProbes : packoffset(c58);
	uint enableDitheredShadow : packoffset(c58.y);
	uint oitMaxEntries : packoffset(c58.z);
	uint numAttenuationVolumes : packoffset(c58.w);
}

cbuffer GenericsCBuffer : register(b3)
{
	float4 scriptVector0 : packoffset(c0);
	float4 scriptVector1 : packoffset(c1);
	float4 scriptVector2 : packoffset(c2);
	float4 scriptVector3 : packoffset(c3);
	float4 scriptVector4 : packoffset(c4);
	float4 scriptVector5 : packoffset(c5);
	float4 scriptVector6 : packoffset(c6);
	float4 scriptVector7 : packoffset(c7);
	float4 weaponParam0 : packoffset(c8);
	float4 weaponParam1 : packoffset(c9);
	float4 weaponParam2 : packoffset(c10);
	float4 weaponParam3 : packoffset(c11);
	float4 weaponParam4 : packoffset(c12);
	float4 weaponParam5 : packoffset(c13);
	float4 weaponParam6 : packoffset(c14);
	float4 weaponParam7 : packoffset(c15);
}

#endif

#endif


uint GetOITMaxEntries()
{
    #if TOOLSGFX
    return 9;
    #else
    return oitMaxEntries;
    #endif
}

float GetTime()
{
    #if TOOLSGFX
    return gScene.time;
    #else
    return gameTime.w;
    #endif
}

float4 GetRenderTargetSize()
{
	#if TOOLSGFX
	return float4(gScene.renderTargetSize, gScene.renderTargetInvSize);
	#else
	return renderTargetSize;
	#endif
}

float GetAspectRatio()
{
    return GetRenderTargetSize().x / GetRenderTargetSize().y;
}

float SRGBToLinear(const float color)
{
	return color <= 0.04045 ? color / 12.92 : pow((color + 0.055) / 1.055, 2.4);
}

float3 SRGBToLinear(const float3 color)
{
	return float3(SRGBToLinear(color.r), SRGBToLinear(color.g), SRGBToLinear(color.b));
}

float4 SRGBToLinear(const float4 color)
{
	return float4(SRGBToLinear(color.r), SRGBToLinear(color.g), SRGBToLinear(color.b), color.a);
}

float LinearToSRGB(const float color)
{
	return color <= 0.0031308 ? color * 12.92 : pow(color, 1.0 / 2.4) * 1.055 - 0.055;
}

float3 LinearToSRGB(const float3 color)
{
	return float3(LinearToSRGB(color.r), LinearToSRGB(color.g), LinearToSRGB(color.b));
}

float4 LinearToSRGB(const float4 color)
{
	return float4(LinearToSRGB(color.r), LinearToSRGB(color.g), LinearToSRGB(color.b), color.a);
}

float GetIntensity(float3 color)
{
    return dot(color, float3(0.299, 0.587, 0.114));
}

float Luminance(const float3 rgb)
{
	return dot(rgb, float3(0.212585, 0.715195, 0.072220));
}

float2 GetSkyRotation()
{
    #if TOOLSGFX
    return gScene.skyRotation;
    #else
    return skyRotationTransition.xy;
    #endif
}

float GetSkySize()
{
    #if TOOLSGFX
    return gScene.skySize;
    #else
    return skyRotationTransition.z;
    #endif
}

float GetSkyTransition()
{
    #if TOOLSGFX
    return gScene.skyTransition;
    #else
    return skyRotationTransition.w;
    #endif
}

float RadialGradientExponential(float2 uvs, float2 centerPosition, float radius, float density, bool invertDensity = false)
{
    float result;
    
    centerPosition.y = 1 - centerPosition.y;
    
    float2 centeredUVs = uvs * 2 - 1;
    float distanceFromCenter = length(centeredUVs + (1 - (centerPosition * 2)));
    float radialGradient = 1 - saturate(distanceFromCenter / (radius * 2));
    
    if(invertDensity)
        density = 1.0 / density;
    
    result = pow(radialGradient, 1.0 / abs(density));
    
    return saturate(result);
}

// Credits: https://web.archive.org/web/20200207113336/http://lolengine.net/blog/2013/07/27/rgb-to-hsv-in-glsl

float3 RGB2HSV(float3 c)
{
    float4 K = float4(0.0, -1.0 / 3.0, 2.0 / 3.0, -1.0);
    float4 p = lerp(float4(c.bg, K.wz), float4(c.gb, K.xy), step(c.b, c.g));
    float4 q = lerp(float4(p.xyw, c.r), float4(c.r, p.yzx), step(p.x, c.r));

    float d = q.x - min(q.w, q.y);
    float e = 1.0e-10;
    return float3(abs(q.z + (q.w - q.y) / (6.0 * d + e)), d / (q.x + e), q.x);
}

float3 HSV2RGB(float3 c)
{
    float4 K = float4(1.0, 2.0 / 3.0, 1.0 / 3.0, 3.0);
    float3 p = abs(frac(c.xxx + K.xyz) * 6.0 - K.www);
    return c.z * lerp(K.xxx, saturate(p - K.xxx), c.y);
}

// Credits: https://www.youtube.com/watch?v=nM320eVlLvQ
float Random2D(float2 coord) 
{
	return frac(sin(dot(coord.xy, float2(12.9898, 78.233))) * 43758.5453);
}

#endif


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



// Base (diffuse) UV set: CW diffuse*UVs
float2 diffuseRotateUVs, diffuseScrollUVs, diffuseScaleUVs, diffuseOffsetUVs, diffuseZoomUVs;
float diffuseZoomRate;
// Emissive UV set: CW emissive*UVs (+ parallax depth)
float2 emissiveRotateUVs, emissiveScrollUVs, emissiveScaleUVs, emissiveOffsetUVs, emissiveZoomUVs;
float emissiveZoomRate, emissiveLayerDepth;
// Mask and distortion UV sets
float2 maskRotateUVs, maskScaleUVs, maskScrollUVs, maskOffsetUVs, maskZoomUVs;
float maskZoomRate;
float2 distortionRotateUVs, distortionScaleUVs, distortionScrollUVs, distortionOffsetUVs, distortionZoomUVs;
float distortionZoomRate, distortionAmount;
// Edge (soft-intersection) layer
float2 edgeScaleUVs, edgeScrollUVs, edgeOffsetUVs;
float edgeLayerDepth, edgeHDRScale;
bool edgeClampU, edgeClampV;
float3 colorTint2;
// Emission
float3 colorTint;
float hdrScale;
float emissiveFalloffScale, emissiveFalloffPower;
bool invertFalloff;
float alphaCooling, coolingFactor;
float zFeatherDistance;
// 0: base alpha = colorMap.a (3f10bf86); 1: base alpha = alphaMap.r * alphaScalar (e53ece18 binds alphaMap
// in the colorMap register; here it has its own linear revealMap slot)
float alphaMapMode, alphaScalar;

Texture2D<float4> colorMap, alphaMap, emissiveMap, alphaMask, distortionMap, edgeAlphaMask, edgeColorMap, edgeEmissiveMap;
Texture2D<float> floatZTexture;
SamplerState colorSampler, normalSampler;

float CwPortalFloatZ(float depth)
{
    return max(depth >= 0.984375 ? depth * 64.0 - 63.0 : depth * 1.0158730158730158, 1e-8);
}

// CW UV transform: (uv - 0.5 + offset + parallax) * scale, rotate by start + rate*time (degrees),
// + scale*scroll*time, / zoom(lerp min..max by 0.5 - 0.5cos(time*rate)). Caller adds 0.5 (+ distortion).
float2 CwPortalUV(float2 centered, float time, float2 rotation, float2 scroll, float2 scale,
                  float2 offset, float2 zoom, float zoomRate, float2 parallax)
{
    float2 p = (centered + offset + parallax) * scale;
    float angle = (rotation.x + time * rotation.y) * 0.017453292;
    float sine, cosine;
    sincos(angle, sine, cosine);
    float2 r = float2(dot(float2(cosine, sine), p), dot(float2(-sine, cosine), p));
    r += scale * scroll * time;
    float zoomNow = (0.5 - 0.5 * cos(time * zoomRate)) * (zoom.y - zoom.x) + zoom.x;
    return r / zoomNow;
}

#if USE_OIT
[earlydepthstencil]
#endif
void ps_main(float4 position : SV_POSITION0,
             float vertexAlpha : COLOR1,
             float2 uv : TEXCOORD0,
             nointerpolation float3 uvOffsets : UVOFFSETS0,
             float3 normal : TEXCOORD1,
             float3 tangent : TEXCOORD2,
             float3 bitangent : TEXCOORD3,
             float3 offsetPosition : OFFPOSITION0,
             float2 angularFade : TEXCOORD9,
             bool frontFace : SV_IsFrontFace,
             out float4 output : SV_TARGET0)
{
    float time = GetTime();
    float2 centered = uv - 0.5;

    // Parallax from the tangent frame (CW: zero when the view is behind the surface)
    float3 toEye = normalize(-offsetPosition);
    float vn = dot(toEye, normal);
    float2 parallax = vn > 0.0 ? float2(-dot(toEye, tangent), -dot(toEye, bitangent)) / vn : 0.0;

    // Distortion: map RG in [-1,1] (CW scale 1.99951171875), amount in render-target pixels
    float2 distUV = CwPortalUV(centered, time, distortionRotateUVs, distortionScrollUVs, distortionScaleUVs,
                               distortionOffsetUVs, distortionZoomUVs, distortionZoomRate, 0.0) + 0.5;
    float2 dist = distortionMap.Sample(normalSampler, distUV).rg * 1.99951171875 - 1.0;
    float2 distortion = dist * distortionAmount * GetRenderTargetSize().zw;

    float2 emissiveUV = distortion + 0.5 + CwPortalUV(centered, time, emissiveRotateUVs, emissiveScrollUVs,
        emissiveScaleUVs, emissiveOffsetUVs, emissiveZoomUVs, emissiveZoomRate, parallax * emissiveLayerDepth);
    float4 emission = emissiveMap.Sample(colorSampler, emissiveUV);

    float2 diffuseUV = distortion + 0.5 + CwPortalUV(centered, time, diffuseRotateUVs, diffuseScrollUVs,
        diffuseScaleUVs, diffuseOffsetUVs, diffuseZoomUVs, diffuseZoomRate, 0.0);
    float baseAlpha = (alphaMapMode != 0.0 ? alphaMap.Sample(colorSampler, diffuseUV).r * alphaScalar
                                           : colorMap.Sample(colorSampler, diffuseUV).a) * vertexAlpha;

    float3 tinted = emission.rgb * colorTint;
    float facing = saturate(emissiveFalloffScale * abs(dot(normal, normalize(offsetPosition))));
    float falloff = invertFalloff ? pow(1.0 - facing, emissiveFalloffPower) : pow(facing, emissiveFalloffPower);
    float k = falloff * emission.a;
    float3 em = tinted * k;
    float3 cooled = pow(saturate(em), max(alphaCooling, 0.001));
    float3 cooledHdr = k * hdrScale * cooled;

    #if TOOLSGFX
        float exposure = max(gScene.exposureClamped, 0.0001);
    #else
        float exposure = max(relHDRExposure.x, 0.0001);
    #endif
    float3 color = hdrScale * exposure * em;

    float2 maskUV = distortion + 0.5 + CwPortalUV(centered, time, maskRotateUVs, maskScrollUVs,
        maskScaleUVs, maskOffsetUVs, maskZoomUVs, maskZoomRate, 0.0);
    float alpha = baseAlpha * saturate(alphaMask.Sample(colorSampler, maskUV).r);

    // Edge UV = CW VS TEXCOORD10: edge UV set, no rotation or zoom, optional clamp
    float2 edgeUV = (centered + edgeOffsetUVs + parallax * edgeLayerDepth) * edgeScaleUVs
                    + edgeScaleUVs * edgeScrollUVs * time + 0.5;
    edgeUV = float2(edgeClampU ? saturate(edgeUV.x) : edgeUV.x, edgeClampV ? saturate(edgeUV.y) : edgeUV.y);
    float edgeMask = edgeAlphaMask.Sample(colorSampler, edgeUV).r;

    float feather = zFeatherDistance * edgeMask;
    float featherReciprocal = feather == 0.0 ? 60000.0 : 1.0 / feather;
    float fade = saturate(featherReciprocal *
        (1.0 / CwPortalFloatZ(floatZTexture.Load(int3((int2)position.xy, 0))) - 1.0 / CwPortalFloatZ(position.z)));

    float scale = exposure;
    if (fade < 1.0)
    {
        float2 edgeSampleUV = distortion + edgeUV;
        float edgeAlpha = edgeColorMap.Sample(colorSampler, edgeSampleUV).a * vertexAlpha;
        float4 edgeEmission = edgeEmissiveMap.Sample(colorSampler, edgeSampleUV);
        float3 edgeColor = edgeMask * vertexAlpha * exposure * edgeEmission.rgb * edgeEmission.a * colorTint2 * edgeHDRScale;
        alpha = lerp(edgeAlpha, alpha, fade) * fade;
        color = lerp(edgeColor, color, fade);
        scale = lerp(edgeHDRScale, hdrScale, fade) * exposure;
    }
    float3 cooledFinal = cooledHdr * scale;
    float3 finalColor = cooledFinal + (1.0 - coolingFactor) * alpha * (color - cooledFinal);
    output = CwBo3Output(float4(finalColor, alpha), position, offsetPosition);
}
