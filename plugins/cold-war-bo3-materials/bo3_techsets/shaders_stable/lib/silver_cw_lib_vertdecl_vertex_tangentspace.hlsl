#ifndef __LIB_VERTDECL_VERTEX_TANGENTSPACE__
#define __LIB_VERTDECL_VERTEX_TANGENTSPACE__

// No-op guard-only dependency removed: vertdecl_packedunitvec.hlsl
#include "lib/silver_cw_lib_vertdecl_vertex_binormal.hlsl"

float3 Vertex_DecodeNormal(const float3 normal)
{
	#if TOOLSGFX
	return normal;
	#else
	return normal * 2 - 1;
	#endif
}

#endif