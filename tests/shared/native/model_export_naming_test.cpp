#include "exporters/ModelExportNaming.h"
#include "json.hpp"
#include <cassert>
#include <iostream>
int main()
{
    using namespace ModelExportNaming;
    assert(FileStem("*doorframe_single_4.map_psh7ma2cqrgytjnmi6llllbdbn_16") == "doorframe_single_4");
    assert(FileStem("%2Adoorframe_single_4.map_build_16") == "doorframe_single_4");
    assert(FileStem("%2adoorframe_single_4.MAP_build_16") == "doorframe_single_4");
    assert(FileStem("*_zm_silver_terrain_vista.map_a_16") == "_zm_silver_terrain_vista");
    assert(Escape(Stem("*stairs.map_variant_16") + "_LOD3") == "stairs_LOD3");
    assert(FileStem("p8_wmd_generator") == "p8_wmd_generator");
    assert(FileStem("xmodel_adb096a827c177f") == "xmodel_adb096a827c177f");
    assert(FileStem("ordinary.map_name") == "ordinary.map_name");
    assert(FileStem("*x.maple") == "%2Ax.maple");
    assert(FileStem("*.map_bad") == "%2A.map_bad");
    assert(FileStem("*folder/thing.map_id") == "folder%2Fthing");
    assert(Stem("splm/track") == "splm_track");
    assert(FileStem("splm/track") == "splm_track");
    assert(FileStem("SplM/Track") == "splm_Track");
    assert(FileStem("splm/track/part") == "splm_track%2Fpart");
    assert(FileStem("splm_track") == "splm_track");
    assert(FileStem("splm%2Ftrack") == "splm%252Ftrack");
    assert(FileStem("*splm/track.map_variant") == "splm_track");
    assert(Escape(Stem("splm/track") + "_LOD3") == "splm_track_LOD3");
    assert(SplineName("splm/track", 7) == "splm_track_7");
    assert(FileStem("*stairs.map_a") == FileStem("*stairs.map_b")); // Requires identity guard, never dedup by this stem.
    assert(LodSuffix(false, false, 0).empty());
    assert(LodSuffix(false, false, 3).empty());
    assert(LodSuffix(true, false, 0) == "_LOD0");
    assert(LodSuffix(true, false, 3) == "_LOD3");
    assert(LodSuffix(false, true, 3) == "_LOD3");
    struct Surface { uint32_t FaceCount, VertexCount; };
    struct Lod { std::vector<Surface> Submeshes; };
    const std::vector<Lod> Unordered = {{{{20,30}}}, {{{100,120},{20,30}}}, {{{5,8}}}, {{{20,40}}}, {{}}, {{{20,40}}}};
    const auto Ranks = DetailRanks(Unordered);
    assert((Ranks == std::vector<int>{3,0,4,1,5,2}));
    assert(LodSuffix(false, true, Ranks[1]) == "_LOD0");
    assert((DetailRanks(std::vector<Lod>{{{{1,3}}}}) == std::vector<int>{0}));
    assert(DetailRanks(std::vector<Lod>{}).empty());
    assert((DetailRanks(std::vector<Lod>{{{{1,3}}}, {{{10,12}}}, {{{100,102}}}}) == std::vector<int>{2,1,0}));
    nlohmann::json Row = {{"Name","*stairs.map_a"},{"Position",{1,2,3}},
        {"RotationQuaternion",{0,0,0,1}},{"ModelScale",2.5},{"ExportName","stairs"}};
    const auto Original = Row;
    PublishPlacementName(Row);
    assert(Row["Name"] == "stairs" && Row["SourceName"] == "*stairs.map_a");
    assert(Row["Position"] == Original["Position"] && Row["RotationQuaternion"] == Original["RotationQuaternion"] && Row["ModelScale"] == Original["ModelScale"]);
    assert(!Row.contains("ExportName"));
    const auto Published = Row; PublishPlacementName(Row); assert(Row == Published);
    nlohmann::json Spline = {{"Name","splm%2Ftrack"},{"SourceName","splm/track"},
        {"SplineInstanceIndex",42},{"Position",{0,0,0}}};
    PublishPlacementName(Spline);
    assert(Spline["Name"] == "splm_track" && Spline["SourceName"] == "splm/track");
    assert(Spline["SplineInstanceIndex"] == 42 && Spline["Position"] == nlohmann::json({0,0,0}));
    const auto PublishedSpline = Spline; PublishPlacementName(Spline); assert(Spline == PublishedSpline);
    SourceLookup Lookup; Lookup.Add("*stairs.map_a"); Lookup.Add("*stairs.map_a");
    assert(Lookup.Resolve("stairs", "") == "*stairs.map_a");
    assert(Lookup.Resolve("*stairs.map_a", "") == "*stairs.map_a");
    Lookup.Add("*stairs.map_b");
    assert(Lookup.Resolve("stairs", "*stairs.map_b") == "*stairs.map_b");
    bool Ambiguous = false;
    try { Lookup.Resolve("stairs", ""); } catch (const std::runtime_error&) { Ambiguous = true; }
    assert(Ambiguous);
    assert(Lookup.Resolve("missing", "") == "missing");
    Lookup.Add("splm/decoded_track", "xmodel_123abc");
    assert(Lookup.Resolve("xmodel_123abc", "") == "splm/decoded_track");
    assert(Lookup.Resolve("xmodel_123abc", "xmodel_123abc") == "splm/decoded_track");
    assert(Lookup.Resolve("unused", "splm/decoded_track") == "splm/decoded_track");
    assert(Lookup.Resolve("splm_decoded_track", "") == "splm/decoded_track");
    assert(Lookup.Resolve("splm%2Fdecoded_track", "") == "splm/decoded_track");
    SourceLookup SplineCollision;
    SplineCollision.Add("splm/track"); SplineCollision.Add("*splm_track.map_variant");
    Ambiguous = false;
    try { SplineCollision.Resolve("splm_track", ""); } catch (const std::runtime_error&) { Ambiguous = true; }
    assert(Ambiguous);
    assert(SplineCollision.Resolve("splm_track", "splm/track") == "splm/track");
    std::cout << "model export naming tests passed\n";
}
