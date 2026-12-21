#pragma once
#include "Hashing.h"
#include <cstring>
#include <fstream>
#include <filesystem>
#include <map>
#include <memory>
#include <set>
#include <stdexcept>
#include <string>
#include <vector>

// Opt-in sidecar; deliberately not wired into GameBlackOps4.cpp here.
// Measured BO4 layout: tools/bo4/bo4_world.py in the historical workspace,
// IX/Alpha Omega captures and instanced vertex shader 7c591266767dbea96ba9.
// Each read is bounded and repeated. Equal reads do not imply atomic capture.
template <typename PoolList, typename ResolveName>
bool CaptureBO4AdditionalPlacements(const PoolList& Pools, const std::string& Path,
    ResolveName Resolve, std::string* Failure = nullptr)
{
    // Caller reserves a fresh directory; never overwrite an earlier capture.
    std::error_code DirectoryError;
    if (!std::filesystem::is_directory(Path, DirectoryError) || DirectoryError
        || !std::filesystem::is_empty(Path, DirectoryError) || DirectoryError) {
        if (Failure) *Failure = "additional placement capture requires an existing empty directory";
        return false;
    }
    using J = nlohmann::json;
    using Bytes = std::vector<int8_t>;
    J Report = {{"schema", "greyhound-bo4-additional-placement-capture-v1"}, {"complete", false}};
    std::string Stage = "begin";
    uint64_t Charged = 0;
    const auto Hex = [](uint64_t V) { return Strings::Format("0x%llX", V); };
    const auto U32 = [](const int8_t* P) { uint32_t V; std::memcpy(&V, P, 4); return V; };
    const auto U64 = [](const int8_t* P) { uint64_t V; std::memcpy(&V, P, 8); return V; };
    const auto Require = [](bool OK, const char* Why) { if (!OK) throw std::runtime_error(Why); };
    const auto WriteReport = [&]() {
        std::ofstream O(FileSystems::CombinePath(Path, "additional_placement_capture.json"), std::ios::binary);
        if (!O) return false;
        O << Report.dump(2) << '\n'; O.close(); return !O.fail();
    };
    const auto Read = [&](uint64_t P, uint64_t N, uint32_t VolatileStride = 0) {
        Require(P >= 0x10000 && P < 0x800000000000ull && N && N <= (64ull << 20)
            && N <= 0x800000000000ull - P && Charged + 2 * N <= (256ull << 20), "read outside capture bounds");
        Charged += 2 * N;
        uintptr_t A = 0, B = 0;
        std::unique_ptr<int8_t[]> X(CoDAssets::GameInstance->Read(P, N, A));
        std::unique_ptr<int8_t[]> Y(CoDAssets::GameInstance->Read(P, N, B));
        Require(X && Y && A == N && B == N, "short or failed read");
        for (uint64_t I = 0; I < N; ++I) {
            // Only GfxWorld smodelUpdateFrame is allowed to change.
            const bool Frame = VolatileStride && I % VolatileStride >= 0x1B8 && I % VolatileStride < 0x1BC;
            Require(X[I] == Y[I] || Frame, "changed during capture");
        }
        return Bytes(X.get(), X.get() + N);
    };
    const auto Save = [&](const Bytes& B, uint64_t P, const std::string& File) {
        BinaryWriter W;
        Require(W.Create(FileSystems::CombinePath(Path, File)), "cannot create evidence file");
        if (!B.empty()) W.Write(B.data(), uint32_t(B.size()));
        W.Close();
        // BinaryWriter does not expose write failure; confirm exact saved bytes.
        std::ifstream In(FileSystems::CombinePath(Path, File), std::ios::binary | std::ios::ate);
        Require(In && In.tellg() == std::streamoff(B.size()), "evidence write size mismatch");
        In.seekg(0); Bytes Check(B.size());
        if (!Check.empty()) In.read(reinterpret_cast<char*>(Check.data()), std::streamsize(Check.size()));
        Require(bool(In) && Check == B, "evidence write readback failed");
        const auto Digest = Hashing::HashSHA1File(FileSystems::CombinePath(Path, File));
        Require(Digest.size() == 40, "cannot hash saved evidence");
        return J{{"pointer", Hex(P)}, {"bytes", B.size()}, {"file", File}, {"sha1", Digest},
                 {"status", B.empty() ? "empty" : "captured_stable"}};
    };
    try {
        Stage = "pool_occupancy";
        const auto Active = [&](uint32_t Index, uint32_t Width, Bytes& Raw) {
            const auto& P = Pools[Index];
            Report["pool_checks"].push_back({{"pool_index", Index}, {"asset_size", P.AssetSize},
                {"expected_size", Width}, {"capacity", P.PoolSize}, {"loaded", P.AssetsLoaded}});
            // Known fixed layouts have their own bound: GfxWorld is 6832
            // bytes. The generic 4096-byte XModel ceiling must not reject it.
            Require(P.AssetSize >= 8 && P.AssetSize <= (Width ? Width : 4096) && (!Width || P.AssetSize == Width)
                && P.PoolSize && P.PoolSize <= 1000000 && P.AssetsLoaded <= P.PoolSize, "unsupported pool layout");
            const uint64_t Span = uint64_t(P.AssetSize) * P.PoolSize;
            Raw = Read(P.PoolPtr, Span, Index == 14 ? P.AssetSize : 0);
            std::set<uint32_t> Free;
            uint64_t Next = P.PoolFreeHeadPtr;
            while (Next) {
                Require(Next >= P.PoolPtr && Next - P.PoolPtr < Span && (Next - P.PoolPtr) % P.AssetSize == 0,
                    "free chain outside pool or unaligned");
                const auto Slot = uint32_t((Next - P.PoolPtr) / P.AssetSize);
                Require(Free.insert(Slot).second, "free chain cycle");
                Next = U64(Raw.data() + uint64_t(Slot) * P.AssetSize);
            }
            Require(P.PoolSize - Free.size() == P.AssetsLoaded, "allocation count mismatch");
            std::set<uint32_t> Used;
            for (uint32_t I = 0; I < P.PoolSize; ++I) if (!Free.count(I)) Used.insert(I);
            return Used;
        };
        Bytes GfxPool, ModelPool, ClipPool;
        const auto GfxSlots = Active(14, 6832, GfxPool);
        const auto ModelSlots = Active(4, 0, ModelPool);
        const auto ClipSlots = Active(11, 728, ClipPool);
        Require(GfxSlots.size() == 1 && ClipSlots.size() == 1, "requires one occupied gfxworld and clipmap");
        const auto& G = Pools[14]; const auto& M = Pools[4]; const auto& C = Pools[11];
        const uint64_t GP = G.PoolPtr + uint64_t(*GfxSlots.begin()) * G.AssetSize;
        const uint64_t CP = C.PoolPtr + uint64_t(*ClipSlots.begin()) * C.AssetSize;
        Bytes GH(GfxPool.begin() + size_t(*GfxSlots.begin()) * G.AssetSize,
                 GfxPool.begin() + size_t(*GfxSlots.begin() + 1) * G.AssetSize);
        Bytes CH(ClipPool.begin() + size_t(*ClipSlots.begin()) * C.AssetSize,
                 ClipPool.begin() + size_t(*ClipSlots.begin() + 1) * C.AssetSize);
        Report["map_hash"] = Hex(U64(GH.data()) & 0xfffffffffffffff);
        Report["gfxworld_header"] = Save(GH, GP, "additional_gfxworld.bin");
        std::map<uint64_t, J> Models;
        const auto Model = [&](uint64_t P) {
            Require(P >= M.PoolPtr && (P - M.PoolPtr) % M.AssetSize == 0
                && (P - M.PoolPtr) / M.AssetSize < M.PoolSize, "model pointer outside pool");
            const auto Slot = uint32_t((P - M.PoolPtr) / M.AssetSize);
            Require(ModelSlots.count(Slot) != 0, "model points to free slot");
            if (!Models.count(P)) {
                auto B = Read(P, M.AssetSize);
                Require(U64(B.data()) == U64(ModelPool.data() + uint64_t(Slot) * M.AssetSize), "model identity changed");
                const auto Hash = U64(B.data()) & 0xfffffffffffffff;
                Models[P] = {{"address", Hex(P)}, {"slot", Slot}, {"name_hash_raw", Hex(U64(B.data()))}, {"name_hash60", Hex(Hash)}, {"name", Resolve(Hash)},
                    {"header", Save(B, P, "additional_model_" + std::to_string(Slot) + ".bin")}};
            }
            return Models.at(P);
        };
        Stage = "instanced";
        J Inst = {{"model_groups", J::array()}, {"resources", J::object()}};
        const uint64_t IP = U64(GH.data() + 0x470);
        if (!IP) {
            Inst["absent"] = true; Inst["instance_count"] = 0; Inst["model_group_count"] = 0;
        } else {
            const auto H = Read(IP, 144);
            Inst["header"] = Save(H, IP, "instanced_header.bin");
            const auto Count = U32(H.data()), Groups = U32(H.data() + 32);
            Require(Count <= 1000000 && Groups <= 65536 && (Count == 0) == (Groups == 0), "instancing counts outside supported bounds");
            Inst["instance_count"] = Count; Inst["model_group_count"] = Groups;
            const uint64_t GroupsP = U64(H.data() + 40);
            const auto B = Groups ? Read(GroupsP, uint64_t(Groups) * 128) : Bytes{};
            Inst["groups"] = Save(B, GroupsP, "instanced_groups.bin");
            struct Resource { const char* Name; uint32_t Offset, Stride, Count; };
            const Resource Resources[] = {{"instances",80,20,Count}, {"model_constants",88,144,Groups}, {"draw_records",96,12,U32(H.data()+20)}};
            for (const auto& R : Resources) {
                const auto RP = U64(H.data() + R.Offset);
                const auto RH = Read(RP, 64);
                const auto N = U32(RH.data() + 12), Stride = U32(RH.data() + 8);
                Require(Stride == R.Stride && N == R.Count && N <= 1000000, "instancing resource layout mismatch");
                const auto DP = U64(RH.data());
                const auto Data = N ? Read(DP, uint64_t(N) * Stride) : Bytes{};
                auto Row = Save(Data, DP, std::string("instanced_") + R.Name + ".bin");
                Row["stride"] = Stride; Row["count"] = N;
                Row["header"] = Save(RH, RP, std::string("instanced_") + R.Name + "_header.bin");
                Inst["resources"][R.Name] = Row;
            }
            std::vector<bool> Owned(Count, false);
            uint64_t ClusterTotal = 0;
            for (uint32_t I = 0; I < Groups; ++I) {
                const auto P = B.data() + uint64_t(I) * 128;
                const auto N = U32(P + 64); const auto At = U64(P + 72);
                Require(N <= 1000000 && ClusterTotal + N <= 1000000, "cluster bound exceeded"); ClusterTotal += N;
                const auto Clusters = N ? Read(At, uint64_t(N) * 52) : Bytes{};
                for (uint32_t K = 0; K < N; ++K) {
                    const auto Q = Clusters.data() + uint64_t(K) * 52;
                    const auto First = U32(Q), Length = U32(Q + 16);
                    Require(Length && Length == U32(Q + 20) && uint64_t(First) + Length <= Count, "invalid cluster range/count copy");
                    for (uint32_t V = First; V < First + Length; ++V) { Require(!Owned[V], "cluster overlap"); Owned[V] = true; }
                }
                Inst["model_groups"].push_back({{"group", I}, {"model", Model(U64(P + 32))},
                    {"clusters_capture", Save(Clusters, At, "instanced_group_" + std::to_string(I) + "_clusters.bin")}});
            }
            for (bool V : Owned) Require(V, "unowned instance");
            Require(Read(IP, 144) == H, "instancing root changed");
            Inst["instance_partition_exact"] = true;
        }
        Report["instanced"] = Inst;
        Stage = "dynamic_definitions_review";
        const auto Count = U32(CH.data() + 0x148);
        Require(Count == U32(CH.data() + 0x14C) && Count <= 100000, "dynamic count/copy outside supported bounds");
        const auto DP = U64(CH.data() + 0x150);
        const auto D = Count ? Read(DP, uint64_t(Count) * 392) : Bytes{};
        J Dynamic = {{"count", Count}, {"stride", 392}, {"count_copy", Count}, {"models", J::array()},
            {"header", Save(CH, CP, "dynamic_clipmap_header.bin")}, {"table", Save(D, DP, "dynamic_definitions.bin")}};
        std::set<uint64_t> DynamicModels;
        for (uint32_t I = 0; I < Count; ++I) {
            const auto P = U64(D.data() + uint64_t(I) * 392 + 32);
            if (P) DynamicModels.insert(P);
        }
        for (auto P : DynamicModels) Dynamic["models"].push_back(Model(P));
        Report["dynamic_review"] = Dynamic;
        Stage = "root_readback";
        const auto EndG = Read(GP, G.AssetSize, G.AssetSize);
        for (size_t I = 0; I < GH.size(); ++I) Require((I >= 0x1B8 && I < 0x1BC) || GH[I] == EndG[I], "gfxworld changed across capture");
        Require(Read(CP, C.AssetSize) == CH, "clipmap changed across capture");
        for (const auto& Pair : Models) {
            const auto Identity = Read(Pair.first, 8);
            Require(Hex(U64(Identity.data())) == Pair.second.at("name_hash_raw").template get<std::string>(), "model identity changed across capture");
        }
        Report["bytes_read"] = Charged;
        Report["limitations"] = {"Repeated stable reads are not an atomic snapshot.", "Instanced rows are rest poses; wind is not baked.",
            "Dynamic authored definitions are review-only; runtime poses, scripts and activation are not captured."};
        Report["complete"] = true;
        Require(WriteReport(), "cannot write final manifest");
        return true;
    } catch (const std::exception& E) {
        Report["complete"] = false; Report["stage"] = Stage; Report["error"] = E.what();
        if (Failure) *Failure = Stage + ": " + E.what();
        WriteReport(); return false;
    }
}
