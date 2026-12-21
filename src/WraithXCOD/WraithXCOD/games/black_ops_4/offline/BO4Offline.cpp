#include "stdafx.h"

// The class we are implementing
#include "games/black_ops_4/offline/BO4Offline.h"

#include <algorithm>
#include <chrono>
#include <cmath>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <map>
#include <mutex>
#include <regex>
#include <set>
#include <stdexcept>
#include <vector>

#include "assets/CoDAssets.h"
#include "assets/SalukiNameDatabase.h"
#include "exporters/CoDRawImageTranslator.h"
#include "exporters/ModelExportNaming.h"
#include "games/black_ops_4/reader/GameBlackOps4.h"
#include "shared/BO4NameDatabase.h"
#include "FileSystems.h"
#include "HalfFloats.h"
#include "SettingsManager.h"
#include "Strings.h"

namespace fs = std::filesystem;
using json = nlohmann::json;

namespace
{
    // ---- bo4_reader.dll's records (the reader's own layout, not the game's)
    struct RecipeSlot { char Slot[32]; char Image[160]; int Srgb; };
    struct RecipeConstant { char Name[32]; float Value[4]; };
    struct Recipe { char Family[64]; int SlotCount; RecipeSlot Slots[12]; int ConstantCount; RecipeConstant Constants[96]; };
    struct ModelSurface
    {
        const char* Material; uint32_t VertexCount, TriCount; const float* Positions; const uint8_t* VertexInfo;
        const uint16_t* Indices; uint32_t RigidCount; void* Rigid; void* Weights; uint32_t PartBits[12];
    };
    struct Lod { uint32_t SurfaceCount; ModelSurface* Surfaces; float TriangleArea; };
    struct StaticModel
    {
        const char* Name; uint32_t LodCount; Lod* Lods; float Mins[3], Maxs[3], Radius; int BoneCount, RootBoneCount; void* Bones;
        int CollmapCount; void* Collmaps; int CollSurfCount, Contents; void* CollSurfs;
    };
    struct Inst
    {
        uint32_t Model; float Origin[3], Axis[3][3], Scale, Mins[3], Maxs[3]; uint32_t Contents, MiscGroup, CollisionGroup;
    };
    struct Texture { uint32_t Width, Height, MipCount, DxgiFormat; void* Data[16]; uint32_t Size[16]; };
    // one vertex of ModelSurface::VertexInfo: colour, half-float UV, normal and tangent as 10:10:10
    struct VertexInfo { uint8_t Color[4]; uint16_t U, V; uint32_t Normal, Tangent; };

    struct Reader
    {
        HMODULE Dll = nullptr;
        std::string Path, InstallSet;
        void (*SetInstall)(const char*) = nullptr;
        void (*SetCacheFolder)(const char*) = nullptr;
        void (*SetMapFolder)(const char*) = nullptr;
        int (*ListMaps)(const char*, char*, int) = nullptr;
        int (*LoadMap)(const char*, char*, int) = nullptr;
        void (*UnloadMap)() = nullptr;
        int (*GetStaticModels)(StaticModel**, uint32_t*, Inst**, uint32_t*) = nullptr;
        int (*GetRecipe)(const char*, Recipe*) = nullptr;
        int (*GetImage)(const char*, Texture*) = nullptr;
    };
    Reader R;
    // Export runs several models at once; the reader and the image-key table are used one caller at a time.
    std::mutex ReaderLock;

    // What a model row's AssetPointer points at. The hash comes first: Greyhound reads a BO4 model's name hash from
    // the first eight bytes of the asset.
    struct ModelRecord { uint64_t Hash; uint32_t Index; uint32_t Reserved; };

    struct Loaded
    {
        bool Active = false;
        std::string Map;
        json Summary;
        StaticModel* Models = nullptr;
        Inst* Insts = nullptr;
        uint32_t ModelCount = 0, InstCount = 0;
        std::vector<ModelRecord> Records;          // never resized after Load: rows point into it
        std::vector<std::string> ModelNames;       // by reader index
        std::map<std::string, std::string> ImageKeys;   // stable storage for XImage_t::ImagePtr
    };
    Loaded L;

    const std::map<std::string, std::string> MapTitles = {
        {"zm_zodt8", "Voyage of Despair"}, {"zm_towers", "IX"}, {"zm_escape", "Blood of the Dead"}, {"zm_office", "Classified"},
        {"zm_mansion", "Dead of the Night"}, {"zm_red", "Ancient Evil"}, {"zm_white", "Alpha Omega"}, {"zm_orange", "Tag der Toten"} };

    std::string DataFolder()
    {
        return (fs::path(FileSystems::GetApplicationPath()) / "plugin_data" / "bo4-offline-export").string();
    }

    template <typename T> bool Bind(T& Target, const char* Name)
    {
        Target = reinterpret_cast<T>(GetProcAddress(R.Dll, Name));
        return Target != nullptr;
    }

    // Loads the reader once and points it at the install.
    void Open()
    {
        if (R.Dll == nullptr)
        {
            const auto Path = BO4Offline::ReaderPath();
            if (Path.empty())
                throw std::runtime_error("The offline reader (bo4_reader.dll) is missing. It ships with the bo4-offline-export plugin, in its bin folder.");
            R.Dll = LoadLibraryExA(Path.c_str(), nullptr, LOAD_WITH_ALTERED_SEARCH_PATH);
            if (R.Dll == nullptr)
                throw std::runtime_error("The offline reader could not be loaded: " + Path);
            R.Path = Path;
            const bool Ok = Bind(R.SetInstall, "BO4_SetInstall") & Bind(R.SetCacheFolder, "BO4_SetCacheFolder") & Bind(R.SetMapFolder, "BO4_SetMapFolder") &
                Bind(R.ListMaps, "BO4_ListMaps") & Bind(R.LoadMap, "BO4_LoadMap") & Bind(R.UnloadMap, "BO4_Unload") &
                Bind(R.GetStaticModels, "BO4_GetStaticModels") & Bind(R.GetRecipe, "BO2_GetRecipe") & Bind(R.GetImage, "BO2_GetImage");
            void (*Set1)(int) = nullptr; void (*Set2)(int, int) = nullptr;
            if (!Ok) { FreeLibrary(R.Dll); R = Reader(); throw std::runtime_error("The offline reader is not the expected build: " + Path); }
            // static models with every level of detail, spline pieces, and models that live in shared zones; no texture
            // prefetch (an image is read when a preview or an export asks for it)
            if (Bind(Set1, "BO4_SetTexturePrefetch")) Set1(0);
            if (Bind(Set1, "BO4_SetStaticModels")) Set1(1);
            if (Bind(Set2, "BO4_SetSplineModels")) Set2(1, 4000000);
            if (Bind(Set1, "BO4_SetModelLods")) Set1(4);
            if (Bind(Set1, "BO4_SetSharedZoneModels")) Set1(1);
            // The reader wants a folder for per-zone layout notes; none are shipped (it works the layout out itself).
            std::error_code Ec;
            const auto Notes = fs::path(DataFolder()) / "zone_maps";
            fs::create_directories(Notes, Ec);
            R.SetCacheFolder("");
            R.SetMapFolder(Notes.generic_string().c_str());
        }
        const auto Install = BO4Offline::Install();
        if (!BO4Offline::IsInstall(Install))
            throw std::runtime_error("Choose the Black Ops 4 folder first (the one that holds BlackOps4.exe and Data).");
        if (R.InstallSet != Install) { R.SetInstall(Install.c_str()); R.InstallSet = Install; }
    }

    bool ParseHash(const std::string& Key, uint64_t& Hash)
    {
        // "bo4_sm_<hex name hash>"
        static const std::string Prefix = "bo4_sm_";
        if (Key.compare(0, Prefix.size(), Prefix) != 0 || Key.size() == Prefix.size()) return false;
        char* End = nullptr;
        Hash = std::strtoull(Key.c_str() + Prefix.size(), &End, 16);
        return End != nullptr && *End == 0;
    }

    std::string NameOf(const char* Type, uint64_t Hash)
    {
        Hash &= 0xFFFFFFFFFFFFFFF;
        const auto Known = GameBlackOps4::AssetNameCache.NameDatabase.find(Hash);
        if (Known != GameBlackOps4::AssetNameCache.NameDatabase.end() && !Known->second.empty()) return Known->second;
        return Strings::Format("%s_%llx", Type, Hash);
    }

    std::string Hex(uint64_t Value) { return Strings::Format("0x%llx", Value); }
}

std::string BO4Offline::ReaderPath()
{
    std::error_code Ec;
    char Env[MAX_PATH]{};
    if (GetEnvironmentVariableA("BO4_READER_DLL", Env, MAX_PATH) > 0 && fs::is_regular_file(Env, Ec)) return Env;
    const fs::path App = FileSystems::GetApplicationPath();
    const fs::path InPlugin = fs::path("plugins") / "bo4-offline-export" / "bin" / "bo4_reader.dll";
    for (const auto& Candidate : { App / "tools" / "black_ops_4" / "offline" / "bo4_reader.dll", App / InPlugin })
        if (fs::is_regular_file(Candidate, Ec)) return Candidate.string();
    // a source checkout runs Greyhound from src\...\x64\Release; the repository's plugins folder is a few levels up
    auto Up = App;
    for (int Depth = 0; Depth < 6 && Up.has_parent_path() && Up.parent_path() != Up; ++Depth)
    {
        Up = Up.parent_path();
        if (fs::is_regular_file(Up / InPlugin, Ec)) return (Up / InPlugin).string();
    }
    return {};
}

bool BO4Offline::IsInstall(const std::string& Folder)
{
    std::error_code Ec;
    return !Folder.empty() && fs::is_regular_file(fs::path(Folder) / ".build.info", Ec) && fs::is_directory(fs::path(Folder) / "Data", Ec);
}

std::string BO4Offline::Install()
{
    const auto Saved = SettingsManager::GetSetting("bo4offlineinstall", "");
    if (IsInstall(Saved)) return Saved;
    static std::string Found;
    if (IsInstall(Found)) return Found;
    std::vector<fs::path> Candidates;
    char Value[MAX_PATH]{}; DWORD Size = sizeof(Value);
    if (RegGetValueA(HKEY_LOCAL_MACHINE, "SOFTWARE\\WOW6432Node\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\Call of Duty Black Ops 4",
        "InstallLocation", RRF_RT_REG_SZ, nullptr, Value, &Size) == ERROR_SUCCESS) Candidates.emplace_back(Value);
    const DWORD Drives = GetLogicalDrives();
    for (char Letter = 'C'; Letter <= 'Z'; ++Letter)
    {
        if (!(Drives & (1u << (Letter - 'A')))) continue;
        const std::string Root = std::string(1, Letter) + ":\\";
        if (GetDriveTypeA(Root.c_str()) != DRIVE_FIXED) continue;
        for (const char* Parent : { "", "Games", "_games", "Program Files (x86)", "Program Files", "Battle.net", "Blizzard" })
            Candidates.push_back(fs::path(Root) / Parent / "Call of Duty Black Ops 4");
    }
    for (const auto& Candidate : Candidates)
        if (IsInstall(Candidate.string())) return Found = Candidate.string();
    return {};
}

json BO4Offline::Maps()
{
    json Result = { {"ok", false}, {"install", Install()}, {"reader", ReaderPath()}, {"message", ""},
        {"maps", { {"zm", json::array()}, {"mp", json::array()}, {"wz", json::array()} }}, {"names", MapTitles}, {"loaded", L.Active ? L.Map : ""} };
    try
    {
        Open();
        std::vector<char> Buffer(1 << 16);
        size_t Total = 0;
        for (const char* Kind : { "zm", "mp", "wz" })
        {
            Buffer[0] = 0;
            const auto Prefix = std::string(Kind) + "_";
            if (R.ListMaps(Prefix.c_str(), Buffer.data(), (int)Buffer.size()) > 0)
                for (const auto& Name : Strings::SplitString(Buffer.data(), ';'))
                    if (!Name.empty()) { Result["maps"][Kind].push_back(Name); ++Total; }
        }
        Result["ok"] = Total > 0;
        if (!Total) Result["message"] = "The install opened, but it lists no maps.";
    }
    catch (const std::exception& E) { Result["message"] = E.what(); }
    return Result;
}

bool BO4Offline::Active() { return L.Active; }
const std::string& BO4Offline::Map() { return L.Map; }
json BO4Offline::Summary() { return L.Active ? L.Summary : json(nullptr); }

uint64_t BO4Offline::ModelHash(const CoDAsset_t* Asset)
{
    return Asset != nullptr && Asset->AssetPointer ? reinterpret_cast<const ModelRecord*>(Asset->AssetPointer)->Hash : 0;
}

void BO4Offline::Unload()
{
    if (!L.Active) return;
    L = Loaded();
    if (R.UnloadMap) R.UnloadMap();
}

void BO4Offline::Load(const std::string& Map)
{
    Unload();
    Open();
    // names: the same databases a live Black Ops 4 load uses
    const auto Provider = SettingsManager::GetSetting("bo4namedatabase", "bundled");
    GameBlackOps4::AssetNameCache.NameDatabase.clear();
    for (const auto* File : BO4NameDatabase::Files)
        GameBlackOps4::AssetNameCache.LoadIndex(FileSystems::CombinePath(BO4NameDatabase::Root(BO4NameDatabase::Ready(Provider) ? Provider : "bundled"), File));
    SalukiNameDatabase::ApplyAssets(GameBlackOps4::AssetNameCache);

    std::vector<char> Text(1 << 18);
    const auto Started = std::chrono::steady_clock::now();
    const bool Ok = R.LoadMap(Map.c_str(), Text.data(), (int)Text.size()) != 0;
    const std::string Account = Text.data();
    if (!Ok)
        throw std::runtime_error(Map + " did not read from the install. " + (Account.empty() ? "The reader gave no reason." : Account.substr(0, 400)));
    StaticModel* Models = nullptr; Inst* Insts = nullptr; uint32_t ModelCount = 0, InstCount = 0;
    if (!R.GetStaticModels(&Models, &ModelCount, &Insts, &InstCount) || ModelCount == 0)
    {
        R.UnloadMap();
        throw std::runtime_error(Map + " read, but it holds no static models.");
    }
    L.Active = true; L.Map = Map;
    L.Models = Models; L.Insts = Insts; L.ModelCount = ModelCount; L.InstCount = InstCount;
    L.Records.resize(ModelCount);
    L.ModelNames.resize(ModelCount);

    CoDAssets::GameAssets.reset(new AssetPool());
    size_t Rigged = 0, Empty = 0, Named = 0;
    for (uint32_t I = 0; I < ModelCount; ++I)
    {
        const auto& Source = Models[I];
        const std::string Key = Source.Name ? Source.Name : "";
        uint64_t Hash = 0;
        const bool Hashed = ParseHash(Key, Hash);
        auto Name = Hashed ? NameOf("xmodel", Hash) : (Key.empty() ? Strings::Format("offline_model_%u", I) : Key);
        if (Hashed && Name.compare(0, 7, "xmodel_") != 0) ++Named;
        L.Records[I] = { Hash & 0xFFFFFFFFFFFFFFF, I, 0 };
        L.ModelNames[I] = Name;

        uint32_t Triangles = 0;
        if (Source.LodCount > 0)
            for (uint32_t S = 0; S < Source.Lods[0].SurfaceCount; ++S) Triangles += Source.Lods[0].Surfaces[S].TriCount;
        auto Asset = new CoDModel_t();
        Asset->AssetName = Name;
        Asset->AssetPointer = reinterpret_cast<uint64_t>(&L.Records[I]);
        Asset->BoneCount = (uint32_t)std::max(Source.BoneCount, 1);
        Asset->CosmeticBoneCount = 0;
        Asset->LodCount = (uint16_t)Source.LodCount;
        // Only what is read correctly is offered: a rigged model's vertices are stored per bone, which this source
        // does not assemble yet, so it is listed but cannot be previewed or exported.
        const bool Usable = Triangles > 0 && Source.BoneCount <= 1;
        if (!Triangles) ++Empty; else if (Source.BoneCount > 1) ++Rigged;
        Asset->AssetStatus = Usable ? WraithAssetStatus::Loaded : WraithAssetStatus::Placeholder;
        CoDAssets::GameAssets->LoadedAssets.push_back(Asset);
    }
    std::stable_sort(CoDAssets::GameAssets->LoadedAssets.begin(), CoDAssets::GameAssets->LoadedAssets.end(),
        [](const CoDAsset_t* A, const CoDAsset_t* B) { return A->AssetName < B->AssetName; });

    CoDAssets::GameID = SupportedGames::BlackOps4Offline;
    CoDAssets::GameFlags = SupportedGameFlags::Files;
    CoDAssets::GameXImageHandler = BO4Offline::LoadXImage;
    CoDAssets::GameStringHandler = BO4Offline::LoadStringEntry;
    // "The game" is this process: an asset pointer of this source is an address in Greyhound.
    CoDAssets::GameInstance = std::make_unique<ProcessReader>();
    CoDAssets::GameInstance->Attach((int)GetCurrentProcessId());

    json Zones = json::array({ { {"zone", Map}, {"why", "the map"} } });
    std::smatch Found;
    if (std::regex_search(Account, Found, std::regex("; zones: (.*?); stubs")))
    {
        const std::string List = Found[1];
        static const std::regex Entry("(\\S+) \\(([^)]*)\\)");
        for (auto It = std::sregex_iterator(List.begin(), List.end(), Entry); It != std::sregex_iterator(); ++It)
            Zones.push_back({ {"zone", (*It)[1].str()}, {"why", (*It)[2].str()} });
    }
    const auto Title = MapTitles.find(Map);
    L.Summary = { {"map", Map}, {"title", Title != MapTitles.end() ? Title->second : Map},
        {"seconds", std::chrono::duration_cast<std::chrono::seconds>(std::chrono::steady_clock::now() - Started).count()},
        {"models", ModelCount}, {"named", Named}, {"rigged", Rigged}, {"empty", Empty}, {"placements", InstCount}, {"zones", Zones},
        {"install", R.InstallSet} };
    std::error_code Ec;
    fs::create_directories(DataFolder(), Ec);
    std::ofstream(fs::path(DataFolder()) / "last_read.txt", std::ios::binary) << Account;
}

std::string BO4Offline::LoadStringEntry(uint64_t) { return {}; }

std::unique_ptr<XModel_t> BO4Offline::ReadXModel(const CoDModel_t* Model)
{
    if (!L.Active || Model == nullptr || !Model->AssetPointer) return nullptr;
    const auto Index = reinterpret_cast<const ModelRecord*>(Model->AssetPointer)->Index;
    if (Index >= L.ModelCount) return nullptr;
    const auto& Source = L.Models[Index];
    if (Source.BoneCount > 1) return nullptr;
    auto Result = std::make_unique<XModel_t>((uint16_t)Source.LodCount);
    Result->ModelName = Model->AssetName;
    Result->IsModelStreamed = true;
    Result->BoneCount = 1; Result->RootBoneCount = 1; Result->CosmeticBoneCount = 0;
    Result->BoneInfoPtr = Index;   // which reader model Translate builds
    static const std::map<std::string, ImageUsageType> Usage = { {"colorMap", ImageUsageType::DiffuseMap}, {"normalMap", ImageUsageType::NormalMap},
        {"specColorMap", ImageUsageType::SpecularMap}, {"glossMap", ImageUsageType::GlossMap} };
    for (uint32_t LodIndex = 0; LodIndex < Source.LodCount; ++LodIndex)
    {
        const auto& SourceLod = Source.Lods[LodIndex];
        Result->ModelLods.emplace_back((uint16_t)SourceLod.SurfaceCount);
        auto& NewLod = Result->ModelLods.back();
        NewLod.LodDistance = 100.0f * LodIndex;      // most detailed first, as the reader orders them
        NewLod.LodMaxDistance = 100.0f * (LodIndex + 1);
        for (uint32_t S = 0; S < SourceLod.SurfaceCount; ++S)
        {
            const auto& Surface = SourceLod.Surfaces[S];
            NewLod.Submeshes.emplace_back();
            auto& Submesh = NewLod.Submeshes.back();
            Submesh.VertexCount = Surface.VertexCount;
            Submesh.FaceCount = Surface.TriCount;
            const std::string Key = Surface.Material ? Surface.Material : "";
            auto MaterialData = std::make_unique<Recipe>();
            std::lock_guard<std::mutex> Guard(ReaderLock);
            const bool Read = !Key.empty() && R.GetRecipe(Key.c_str(), MaterialData.get()) != 0;
            const int Slots = Read ? std::min(MaterialData->SlotCount, 12) : 0;
            NewLod.Materials.emplace_back((uint32_t)Slots);
            auto& Material = NewLod.Materials.back();
            // The offline read has no material names: a material is named by its zone and index there.
            Material.MaterialName = Key.empty() ? Strings::Format("offline_material_%u_%u", Index, S) : Key;
            if (!Read) continue;
            const std::string Family = MaterialData->Family;
            Material.TechsetName = "offline_" + (Family.find(':') == std::string::npos ? Family : Family.substr(Family.find(':') + 1));
            for (int I = 0; I < Slots; ++I)
            {
                const std::string Slot = MaterialData->Slots[I].Slot;
                std::string Image = MaterialData->Slots[I].Image;
                // "bo4img:<name hash>" with optional reader-side modifiers after '|'; flat colours carry no image
                if (Image.compare(0, 7, "bo4img:") != 0 || Image.find("solid:") != std::string::npos) continue;
                Image = Image.substr(0, Image.find('|'));
                const auto Invert = Image.find(":invert");
                if (Invert != std::string::npos) Image.erase(Invert);
                char* End = nullptr;
                const uint64_t Hash = std::strtoull(Image.c_str() + 7, &End, 16);
                if (End == nullptr || *End != 0) continue;
                const auto Stored = L.ImageKeys.emplace(Image, Image).first;
                const auto Kind = Usage.find(Slot);
                Material.Images.emplace_back(Kind != Usage.end() ? Kind->second : ImageUsageType::Unknown, CoDAssets::SemanticHash(Slot),
                    reinterpret_cast<uint64_t>(Stored->second.c_str()), NameOf("ximage", Hash));
            }
            const int Constants = std::min(MaterialData->ConstantCount, 96);
            for (int I = 0; I < Constants; ++I)
                // (the setting type is written as "float" + the element count)
                Material.Settings.emplace_back(MaterialData->Constants[I].Name, "float", MaterialData->Constants[I].Value, (size_t)4);
        }
    }
    return Result;
}

std::unique_ptr<WraithModel> BO4Offline::Translate(const std::unique_ptr<XModel_t>& Model, uint32_t LodIndex, bool JustBones)
{
    if (!L.Active || Model == nullptr || Model->BoneInfoPtr >= L.ModelCount || LodIndex >= Model->ModelLods.size()) return nullptr;
    const auto& Source = L.Models[Model->BoneInfoPtr];
    if (LodIndex >= Source.LodCount) return nullptr;
    const auto& SourceLod = Source.Lods[LodIndex];
    auto& LodReference = Model->ModelLods[LodIndex];
    auto Result = std::make_unique<WraithModel>();
    Result->AssetName = Model->ModelName;
    Result->LodDistance = LodReference.LodDistance;
    Result->LodMaxDistance = LodReference.LodMaxDistance;
    Result->PrepareBones(1);
    auto& Bone = Result->AddBone();
    Bone.TagName = "tag_origin";
    Bone.BoneParent = -1;
    if (JustBones) return Result;

    std::map<std::string, uint32_t> Unique;
    std::vector<uint32_t> MaterialOf(LodReference.Materials.size());
    for (size_t I = 0; I < LodReference.Materials.size(); ++I)
    {
        const auto& Material = LodReference.Materials[I];
        const auto Known = Unique.find(Material.MaterialName);
        if (Known != Unique.end()) { MaterialOf[I] = Known->second; continue; }
        auto& NewMaterial = Result->AddMaterial();
        NewMaterial.MaterialName = Material.MaterialName;
        for (const auto& Image : Material.Images)
        {
            if (Image.ImageUsage == ImageUsageType::DiffuseMap) NewMaterial.DiffuseMapName = Image.ImageName;
            else if (Image.ImageUsage == ImageUsageType::NormalMap) NewMaterial.NormalMapName = Image.ImageName;
            else if (Image.ImageUsage == ImageUsageType::SpecularMap) NewMaterial.SpecularMapName = Image.ImageName;
        }
        MaterialOf[I] = (uint32_t)Unique.size();
        Unique.emplace(Material.MaterialName, MaterialOf[I]);
    }

    const bool Colors = CoDAssets::LoadVertexColors();
    Result->PrepareSubmeshes(SourceLod.SurfaceCount);
    for (uint32_t S = 0; S < SourceLod.SurfaceCount; ++S)
    {
        const auto& Surface = SourceLod.Surfaces[S];
        if (Surface.Positions == nullptr || Surface.VertexInfo == nullptr || Surface.Indices == nullptr) return nullptr;
        auto& Mesh = Result->AddSubmesh();
        Mesh.AddMaterial(S < MaterialOf.size() ? (int32_t)MaterialOf[S] : 0);
        Mesh.PrepareMesh(Surface.VertexCount, Surface.TriCount);
        const auto* Info = reinterpret_cast<const VertexInfo*>(Surface.VertexInfo);
        for (uint32_t V = 0; V < Surface.VertexCount; ++V)
        {
            auto& Vertex = Mesh.AddVertex();
            Vertex.Position = Vector3(Surface.Positions[V * 3], Surface.Positions[V * 3 + 1], Surface.Positions[V * 3 + 2]);
            Vertex.AddUVLayer(HalfFloats::ToFloat(Info[V].U), HalfFloats::ToFloat(Info[V].V));
            float N[3];
            for (int C = 0; C < 3; ++C) N[C] = (float)((int32_t)((Info[V].Normal >> (10 * C)) & 0x3FF) - 512) / 511.0f;
            const float Length = std::sqrt(N[0] * N[0] + N[1] * N[1] + N[2] * N[2]);
            Vertex.Normal = Length > 0.0f ? Vector3(N[0] / Length, N[1] / Length, N[2] / Length) : Vector3(0, 0, 1);
            for (int C = 0; C < 4; ++C) Vertex.Color[C] = Colors ? Info[V].Color[C] : 0xFF;
            Vertex.AddVertexWeight(0, 1.0f);
        }
        for (uint32_t F = 0; F < Surface.TriCount; ++F)
            Mesh.AddFace(Surface.Indices[F * 3], Surface.Indices[F * 3 + 1], Surface.Indices[F * 3 + 2]);
    }
    return Result;
}

std::unique_ptr<XImageDDS> BO4Offline::LoadXImage(const XImage_t& Image)
{
    if (!L.Active || !Image.ImagePtr) return nullptr;
    std::lock_guard<std::mutex> Guard(ReaderLock);
    Texture Data{};
    if (!R.GetImage(reinterpret_cast<const char*>(Image.ImagePtr), &Data) || Data.Size[0] == 0 || Data.Data[0] == nullptr) return nullptr;
    auto Format = Data.DxgiFormat;
    // sRGB block formats are written as their UNORM twins, as the live Black Ops 4 reader does
    switch (Format) { case 72: Format = 71; break; case 75: Format = 74; break; case 78: Format = 77; break; case 99: Format = 98; break; case 29: Format = 28; break; }
    auto Bytes = std::make_unique<uint8_t[]>(Data.Size[0]);
    std::memcpy(Bytes.get(), Data.Data[0], Data.Size[0]);
    auto Result = CoDRawImageTranslator::TranslateBC(Bytes, Data.Size[0], Data.Width, Data.Height, (uint8_t)Format);
    if (Result != nullptr && Image.ImageUsage == ImageUsageType::NormalMap && SettingsManager::GetSetting("patchnormals", "true") == "true")
        Result->ImagePatchType = ImagePatch::Normal_Expand;
    return Result;
}

std::string BO4Offline::ExportModelPlacements(const std::string& Directory, const std::function<void(uint32_t)>& Progress)
{
    if (!L.Active) return "Load an offline Black Ops 4 map first.";
    const auto Vec = [](double X, double Y, double Z) { return json{ {"X", X}, {"Y", Y}, {"Z", Z} }; };
    constexpr double Deg = 57.2957795130823208768;
    json Placements = json::array();
    std::set<uint32_t> Models;
    size_t UnknownInstances = 0, Skipped = 0;
    for (uint32_t I = 0; I < L.InstCount; ++I)
    {
        const auto& P = L.Insts[I];
        if (P.Model >= L.ModelCount) { ++Skipped; continue; }
        if ((I & 0x3FF) == 0) Progress(5 + (uint32_t)(90ull * I / L.InstCount));
        // The reader gives the placement's axes (forward, left, up); the rotation matrix has them as columns.
        double M[3][3];
        for (int C = 0; C < 3; ++C)
        {
            const double Len = std::sqrt((double)P.Axis[C][0] * P.Axis[C][0] + (double)P.Axis[C][1] * P.Axis[C][1] + (double)P.Axis[C][2] * P.Axis[C][2]);
            for (int Row = 0; Row < 3; ++Row) M[Row][C] = Len > 0 ? P.Axis[C][Row] / Len : (Row == C ? 1.0 : 0.0);
        }
        double X, Y, Z, W;
        const double Trace = M[0][0] + M[1][1] + M[2][2];
        if (Trace > 0) { const double S = std::sqrt(Trace + 1.0) * 2; W = 0.25 * S; X = (M[2][1] - M[1][2]) / S; Y = (M[0][2] - M[2][0]) / S; Z = (M[1][0] - M[0][1]) / S; }
        else if (M[0][0] > M[1][1] && M[0][0] > M[2][2]) { const double S = std::sqrt(1.0 + M[0][0] - M[1][1] - M[2][2]) * 2; W = (M[2][1] - M[1][2]) / S; X = 0.25 * S; Y = (M[0][1] + M[1][0]) / S; Z = (M[0][2] + M[2][0]) / S; }
        else if (M[1][1] > M[2][2]) { const double S = std::sqrt(1.0 + M[1][1] - M[0][0] - M[2][2]) * 2; W = (M[0][2] - M[2][0]) / S; X = (M[0][1] + M[1][0]) / S; Y = 0.25 * S; Z = (M[1][2] + M[2][1]) / S; }
        else { const double S = std::sqrt(1.0 + M[2][2] - M[0][0] - M[1][1]) * 2; W = (M[1][0] - M[0][1]) / S; X = (M[0][2] + M[2][0]) / S; Y = (M[1][2] + M[2][1]) / S; Z = 0.25 * S; }
        // XYZ Euler components of the ZYX rotation, as the live placement export writes them
        const double Pitch = std::max(-1.0, std::min(1.0, 2 * (W * Y - Z * X)));
        double EX = std::atan2(2 * (W * X + Y * Z), 1 - 2 * (X * X + Y * Y)) * Deg;
        double EY = std::asin(Pitch) * Deg;
        double EZ = std::atan2(2 * (W * Z + X * Y), 1 - 2 * (Y * Y + Z * Z)) * Deg;
        if (std::abs(Pitch) > 1.0 - 1e-14) { EX = 0; EY = Pitch > 0 ? 90 : -90; EZ = std::atan2(2 * (W * Z - X * Y), 1 - 2 * (X * X + Z * Z)) * Deg; }
        const auto& Name = L.ModelNames[P.Model];
        const bool Resolved = Name.compare(0, 7, "xmodel_") != 0;
        if (!Resolved) ++UnknownInstances;
        Models.insert(P.Model);
        json Row = { {"Name", Name}, {"NameResolved", Resolved}, {"ModelHash", Hex(L.Records[P.Model].Hash)},
            {"Position", Vec(P.Origin[0], P.Origin[1], P.Origin[2])}, {"RotationDegrees", Vec(EX, EY, EZ)},
            {"RotationQuaternion", { {"X", X}, {"Y", Y}, {"Z", Z}, {"W", W} }}, {"ModelScale", Vec(P.Scale, P.Scale, P.Scale)},
            {"BoundsMin", Vec(P.Mins[0], P.Mins[1], P.Mins[2])}, {"BoundsMax", Vec(P.Maxs[0], P.Maxs[1], P.Maxs[2])},
            {"RecordSlot", I}, {"PlacementSource", "offline_files"}, {"ContentsRaw", P.Contents}, {"MiscGroupRaw", P.MiscGroup},
            {"CollisionGroupRaw", P.CollisionGroup}, {"RequiresSplineDeformation", false},
            {"Rigged", L.Models[P.Model].BoneCount > 1} };
        ModelExportNaming::PublishPlacementName(Row);
        Placements.push_back(std::move(Row));
    }
    size_t UnknownModels = 0;
    for (auto Index : Models) if (L.ModelNames[Index].compare(0, 7, "xmodel_") == 0) ++UnknownModels;
    json Summary = { {"schema", "greyhound-bo4-model-placements-v1"}, {"game", "BlackOps4"}, {"source", "offline_files"}, {"map", L.Map},
        {"name_database", GameBlackOps4::ActiveNameDatabase}, {"complete", true}, {"instances", Placements.size()}, {"unique_models", Models.size()},
        {"unresolved_model_names", UnknownModels}, {"instances_with_unresolved_names", UnknownInstances}, {"instances_without_a_model", Skipped},
        {"coordinate_system", "BO4 world coordinates, unmodified"},
        {"rotation_convention", "quaternion XYZW; RotationDegrees XYZ components of ZYX rotation"},
        {"zones_read", L.Summary["zones"]},
        {"limitations", { "Read from the game's files: static world placements, including pieces the reader builds along splines (already shaped, placed by their own transform).",
            "Dynamic and script-spawned models are not included.",
            "Unresolved model names retain exact hash identifiers; no substitute models are assigned.",
            "Rows marked Rigged name models this source lists but cannot export yet." }} };
    std::ofstream Out(FileSystems::CombinePath(Directory, "static_models.json"), std::ios::binary);
    Out << Placements.dump(2); Out.close();
    if (!Out) return "Offline placements: could not write static_models.json.";
    std::ofstream Stats(FileSystems::CombinePath(Directory, "placement_report.json"), std::ios::binary);
    Stats << Summary.dump(2); Stats.close();
    Progress(100);
    return Strings::Format("Offline placement export complete: %llu placements of %llu models. Open static_models.json; scope is listed in placement_report.json.",
        (unsigned long long)Placements.size(), (unsigned long long)Models.size());
}
