#include "stdafx.h"

#include "cli/AssetCli.h"
#include "exporters/CWMaterialExport.h"
#include "cli/AssetBatchInput.h"
#include "assets/SalukiNameDatabase.h"

#include <algorithm>
#include <atomic>
#include <chrono>
#include <cctype>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <map>
#include <set>
#include <sstream>
#include <mutex>
#include <string>
#include <thread>
#include <vector>

#include "assets/CoDAssets.h"
#include "games/black_ops_4/offline/BO4Offline.h"
#include "assets/preview/PreviewData.h"
#include "FileSystems.h"
#include "SettingsManager.h"
#include "Strings.h"
#include "json.hpp"
#include "exporters/ModelExportNaming.h"
#include "exporters/ModelImageCache.h"
#include "exporters/ExportJobs.h"

namespace
{
    using json = nlohmann::json;

    enum class OutputMode
    {
        Human,
        Json,
        JsonLines,
    };

    struct AssetOptions
    {
        std::string Action;
        std::string PreviewFile;
        // assets preview --out FILE: the preview packet (metadata + buffer) is written there. --max-texture N: longest picture side.
        std::string PreviewOut;
        uint32_t PreviewMaxTexture = 0;
    // --offline-map: a Black Ops 4 map read from the install's files instead of a running game
    std::string OfflineMap;
    // --offline-placements: write that map's static_models.json into this folder and stop
    std::string OfflinePlacements;
        std::string ModelBatchRoot;
        uint32_t Jobs = 1; // --jobs N: export models on N threads inside this one process (one game attach)
        std::string SplinePlacements, SplineControls, SplineOutput;
        OutputMode Output = OutputMode::Human;
        bool JsonRequested = false;
        bool JsonLinesRequested = false;
        std::set<std::string> Types;
        std::vector<std::string> Names;
        std::string NamesFile;
        std::set<std::string> FileNames;
        std::vector<std::string> Globs;
        // (2026-12-06) sounds picked by the game's hash: every --name / names-file entry written xsound_<hex> or #<hex> (filled on first use)
        mutable std::set<uint64_t> SoundHashes;
        mutable bool SoundHashesReady = false;
        bool All = false;
        bool DryRun = false;
        bool TerrainSource = false;
        bool MapSourceOnly = false;
        bool TerrainBakeDecals = false;
        std::string TerrainVersion;
        bool TerrainAreaExplicit = false;
        std::string TerrainArea = "whole";
        std::string TerrainOutput;
        bool CWProbe = false;
        bool CWDeepProbe = false;
        bool CWMapData = false;
        bool CWRadiantBrushes = false;
        bool CWCaptureEntities = true;
        bool CWCapturePlacements = true;
        bool CWCaptureCollision = true;
        bool CWCaptureSplines = false;
        // Build-pinned research dump that replaces the CW pool evidence export.
        bool CWCollisionCodeProbe = false;
        bool CWNonStaticPlacements = false;
        bool CWRadiantTypes = true;
        bool CWRadiantVolumes = true;
        bool CWProxyFilter = false;
        bool CWOrganizePlacements = false;
        bool CWVerifyPlacements = false;
        bool CWFloatTriangles = false;
        bool CWModelTriangles = false;
        std::string BO4NameDatabase = "bundled";
        std::string NameDbFolder;
        bool UpdateNames = false;
        // Which capture a Black Ops 4 terrain export runs; "0" is the terrain probe.
        std::string BO4CaptureMode = "0";
        bool BO4CaptureModeExplicit = false;
        std::string BO3Root;
        bool DecalPlacements = false;
        uint32_t Limit = 0;

        std::set<std::string> ModelFormats;
        std::set<std::string> AnimationFormats;
        std::string ImageFormat = "png";
        std::string SoundFormat = "wav";
        bool ModelFormatExplicit = false;
        bool AnimationFormatExplicit = false;
        bool ImageFormatExplicit = false;
        bool SoundFormatExplicit = false;

        bool AllLods = false;
        bool ReverseLods = false;
        bool Hitbox = false;
        bool VertexColors = false;
        bool MaterialMetadataOnly = false;
        bool ModelImages = true;
        bool ImageNames = false;
        bool MaterialFolders = true;
        bool GlobalImages = false;
        bool PatchNormals = true;
        bool PatchColor = true;
        bool KeepSoundPath = true;
        bool SkipBlankAudio = false;
        bool Overwrite = false;
        bool ExportOptionsUsed = false;

    };

    struct FileState
    {
        uint64_t Size = 0;
        uint64_t Modified = 0;

        bool operator==(const FileState& Other) const
        {
            return Size == Other.Size && Modified == Other.Modified;
        }
    };

    using FileSnapshot = std::map<std::string, FileState>;

    std::ofstream CliLog;

    std::string Lower(std::string Value)
    {
        std::transform(Value.begin(), Value.end(), Value.begin(),
            [](unsigned char Character) { return (char)std::tolower(Character); });
        return Value;
    }

    // (2026-12-06) "xsound_<hex>" or "#<hex>" (1-16 hex digits) -> the sound's hash, masked to 60 bits as the readers keep it
    bool SoundHashSelector(const std::string& Value, uint64_t& Hash)
    {
        std::string Hex;
        if (Value.rfind("xsound_", 0) == 0) Hex = Value.substr(7);
        else if (Value.rfind("#", 0) == 0) Hex = Value.substr(1);
        else return false;
        if (Hex.empty() || Hex.size() > 16) return false;
        uint64_t Result = 0;
        for (const char C : Hex)
        {
            int Digit;
            if (C >= '0' && C <= '9') Digit = C - '0';
            else if (C >= 'a' && C <= 'f') Digit = C - 'a' + 10;
            else if (C >= 'A' && C <= 'F') Digit = C - 'A' + 10;
            else return false;
            Result = (Result << 4) | (uint64_t)Digit;
        }
        Hash = Result & 0xFFFFFFFFFFFFFFFull;
        return true;
    }

    bool WriteHandle(DWORD HandleId, const std::string& Text)
    {
        HANDLE Handle = GetStdHandle(HandleId);
        if (Handle == nullptr || Handle == INVALID_HANDLE_VALUE)
        {
            AttachConsole(ATTACH_PARENT_PROCESS);
            Handle = GetStdHandle(HandleId);
        }
        if (Handle == nullptr || Handle == INVALID_HANDLE_VALUE)
            return false;
        DWORD Written = 0;
        return WriteFile(Handle, Text.data(), (DWORD)Text.size(), &Written, nullptr) != FALSE;
    }

    void Stdout(const std::string& Text)
    {
        WriteHandle(STD_OUTPUT_HANDLE, Text);
    }

    void Diagnostic(const std::string& Text)
    {
        WriteHandle(STD_ERROR_HANDLE, Text + "\r\n");
        if (CliLog.is_open())
        {
            CliLog << Text << "\n";
            CliLog.flush();
        }
    }

    std::string TypeName(WraithAssetType Type)
    {
        switch (Type)
        {
        case WraithAssetType::Animation: return "animation";
        case WraithAssetType::Image: return "image";
        case WraithAssetType::Model: return "model";
        case WraithAssetType::Sound: return "sound";
        case WraithAssetType::Effect: return "effect";
        case WraithAssetType::RawFile: return "rawfile";
        case WraithAssetType::Material: return "material";
        case WraithAssetType::Terrain: return "terrain";
        case WraithAssetType::Custom: return "custom";
        default: return "unknown";
        }
    }

    std::string TypeName(const CoDAsset_t* Asset)
    {
        return Asset->AssetType == WraithAssetType::Material && static_cast<const CoDMaterial_t*>(Asset)->IsVolumeDecal
            ? "decal" : TypeName(Asset->AssetType);
    }

    bool IsExportable(WraithAssetType Type)
    {
        switch (Type)
        {
        case WraithAssetType::Animation:
        case WraithAssetType::Image:
        case WraithAssetType::Model:
        case WraithAssetType::Sound:
        case WraithAssetType::RawFile:
        case WraithAssetType::Material:
        case WraithAssetType::Terrain:
            return true;
        default:
            return false;
        }
    }

    void VerifyPreviewPacket(const PreviewData::Result& Preview)
    {
        const auto Require = [](bool Condition, const char* Message)
        {
            if (!Condition) throw std::runtime_error(std::string("Invalid preview packet: ") + Message);
        };
        const auto& Meta = Preview.metadata;
        Require(Meta.at("byteLength").get<uint64_t>() == Preview.bytes.size(), "byte length");
        const auto Range = [&](uint64_t Offset, uint64_t Count, uint64_t Stride)
        {
            Require(Offset % 4 == 0 && Offset <= Preview.bytes.size(), "unaligned/outside offset");
            Require(Stride != 0 && Count <= (Preview.bytes.size() - Offset) / Stride, "buffer range");
        };
        const auto& Textures = Meta.at("textures");
        Require(Textures.is_array(), "texture list");
        for (const auto& Texture : Textures)
        {
            const auto Width = Texture.at("width").get<uint64_t>();
            const auto Height = Texture.at("height").get<uint64_t>();
            Require(Width > 0 && Width <= 2048 && Height > 0 && Height <= 2048, "texture dimensions");
            Require(Texture.at("byteLength").get<uint64_t>() == Width * Height * 4, "RGBA length");
            Range(Texture.at("offset").get<uint64_t>(), Width * Height, 4);
        }
        if (Meta.at("kind") == "image")
        {
            Require(Textures.size() == 1, "selected image count");
            return;
        }
        Require((Meta.at("kind") == "model" || Meta.at("kind") == "terrain") &&
            Meta.at("vertexStride") == 36, "mesh vertex format");
        uint64_t Vertices = 0, Indices = 0, Missing = 0;
        for (const auto& Mesh : Meta.at("meshes"))
        {
            const auto Count = Mesh.at("vertexCount").get<uint64_t>();
            const auto IndexCount = Mesh.at("indexCount").get<uint64_t>();
            const auto Offset = Mesh.at("indexOffset").get<uint64_t>();
            Require(Count > 0 && IndexCount > 0 && IndexCount % 3 == 0, "empty/nontriangle mesh");
            Range(Mesh.at("vertexOffset").get<uint64_t>(), Count, 36);
            Range(Offset, IndexCount, 4);
            for (uint64_t I = 0; I < IndexCount; ++I)
            {
                uint32_t Index = 0;
                std::memcpy(&Index, Preview.bytes.data() + Offset + I * 4, sizeof(Index));
                Require(Index < Count, "face index exceeds its submesh");
            }
            const auto Texture = Mesh.at("texture").get<int64_t>();
            Require(Texture == -1 || (Texture >= 0 && uint64_t(Texture) < Textures.size()), "texture binding");
            Missing += Meta.at("kind") == "model" && Texture == -1 ? 1 : 0;
            Vertices += Count;
            Indices += IndexCount;
        }
        Require(Vertices == Meta.at("vertexCount").get<uint64_t>(), "vertex total");
        Require(Indices / 3 == Meta.at("triangleCount").get<uint64_t>(), "triangle total");
        Require(Missing == Meta.at("missingTextures").get<uint64_t>(), "missing texture total");
    }

    std::string AssetStatusName(WraithAssetStatus Status)
    {
        switch (Status)
        {
        case WraithAssetStatus::Loaded: return "loaded";
        case WraithAssetStatus::Exported: return "exported";
        case WraithAssetStatus::NotLoaded: return "not_loaded";
        case WraithAssetStatus::Placeholder: return "placeholder";
        case WraithAssetStatus::Processing: return "processing";
        case WraithAssetStatus::Error: return "error";
        default: return "unknown";
        }
    }

    std::string GameName(SupportedGames Game)
    {
        switch (Game)
        {
        case SupportedGames::WorldAtWar: return "world_at_war";
        case SupportedGames::BlackOps: return "black_ops_1";
        case SupportedGames::BlackOps2: return "black_ops_2";
        case SupportedGames::BlackOps3: return "black_ops_3";
        case SupportedGames::BlackOps4: return "black_ops_4";
        case SupportedGames::BlackOpsCW: return "black_ops_cw";
        case SupportedGames::ModernWarfare: return "modern_warfare";
        case SupportedGames::ModernWarfare2: return "modern_warfare_2";
        case SupportedGames::ModernWarfare3: return "modern_warfare_3";
        case SupportedGames::ModernWarfare4: return "modern_warfare_4";
        case SupportedGames::ModernWarfare5: return "modern_warfare_5";
        case SupportedGames::ModernWarfare6: return "modern_warfare_6";
        case SupportedGames::QuantumSolace: return "quantum_of_solace";
        case SupportedGames::ModernWarfareRemastered: return "modern_warfare_remastered";
        case SupportedGames::ModernWarfare2Remastered: return "modern_warfare_2_remastered";
        case SupportedGames::Ghosts: return "ghosts";
        case SupportedGames::InfiniteWarfare: return "infinite_warfare";
        case SupportedGames::AdvancedWarfare: return "advanced_warfare";
        case SupportedGames::WorldWar2: return "world_war_2";
        case SupportedGames::Vanguard: return "vanguard";
        case SupportedGames::Parasyte: return "parasyte";
        default: return "none";
        }
    }

    bool WildcardMatch(const std::string& PatternValue, const std::string& TextValue)
    {
        const std::string Pattern = Lower(PatternValue);
        const std::string Text = Lower(TextValue);
        size_t PatternIndex = 0, TextIndex = 0;
        size_t Star = std::string::npos, Match = 0;
        while (TextIndex < Text.size())
        {
            if (PatternIndex < Pattern.size() &&
                (Pattern[PatternIndex] == '?' || Pattern[PatternIndex] == Text[TextIndex]))
            {
                PatternIndex++;
                TextIndex++;
            }
            else if (PatternIndex < Pattern.size() && Pattern[PatternIndex] == '*')
            {
                Star = PatternIndex++;
                Match = TextIndex;
            }
            else if (Star != std::string::npos)
            {
                PatternIndex = Star + 1;
                TextIndex = ++Match;
            }
            else
                return false;
        }
        while (PatternIndex < Pattern.size() && Pattern[PatternIndex] == '*')
            PatternIndex++;
        return PatternIndex == Pattern.size();
    }

    bool ValidType(const std::string& Value)
    {
        static const std::set<std::string> Types{
            "model", "animation", "image", "material", "decal", "sound", "rawfile",
            "terrain", "effect", "custom", "unknown" };
        return Types.find(Value) != Types.end();
    }

    bool ParseUnsigned(const char* Value, uint32_t& Result)
    {
        if (Value == nullptr || Value[0] == '\0' || Value[0] == '-')
            return false;
        char* End = nullptr;
        const unsigned long Parsed = strtoul(Value, &End, 10);
        if (End == Value || *End != '\0' || Parsed > UINT32_MAX)
            return false;
        Result = (uint32_t)Parsed;
        return true;
    }

    const char* NeedValue(int& Index, int argc, char** argv, std::string& Error)
    {
        if (Index + 1 >= argc)
        {
            Error = std::string(argv[Index]) + " requires a value";
            return nullptr;
        }
        return argv[++Index];
    }

    bool ParseOptions(int argc, char** argv, AssetOptions& Options, std::string& Error)
    {
        if (argc < 3)
        {
            Options.Action = "help";
            return true;
        }
        Options.Action = Lower(argv[2]);
        if (Options.Action == "--help" || Options.Action == "-h" || Options.Action == "help")
        {
            Options.Action = "help";
            return true;
        }
        if (Options.Action != "capabilities" && Options.Action != "list" && Options.Action != "preview" &&
            Options.Action != "export" && Options.Action != "export-splines" && Options.Action != "export-map")
        {
            Error = "unknown assets action '" + Options.Action + "'";
            return false;
        }

        for (int Index = 3; Index < argc; Index++)
        {
            const std::string Argument = Lower(argv[Index]);
            const char* Value = nullptr;
            if (Options.Action == "export-map" && Argument != "--json" && Argument != "--jsonl" &&
                Argument != "--help" && Argument != "-h" && Argument != "--export-root" &&
                Argument != "--bo4-name-database" && Argument != "--name-db-folder" && Argument != "--source-only")
            {
                Error = "export-map accepts output/name-database options and --source-only";
                return false;
            }
            if (Argument == "--json") { Options.Output = OutputMode::Json; Options.JsonRequested = true; }
            else if (Argument == "--jsonl") { Options.Output = OutputMode::JsonLines; Options.JsonLinesRequested = true; }
            else if (Argument == "--source-only")
            {
                if (Options.Action != "export-map") { Error = "--source-only requires assets export-map"; return false; }
                Options.MapSourceOnly = true;
            }
            else if (Argument == "--help" || Argument == "-h") Options.Action = "help";
            else if (Argument == "--file")
            {
                Value = NeedValue(Index, argc, argv, Error); if (!Value) return false;
                Options.PreviewFile = Value;
            }
            else if (Argument == "--out")
            {
                Value = NeedValue(Index, argc, argv, Error); if (!Value) return false;
                Options.PreviewOut = Value;
            }
            else if (Argument == "--max-texture")
            {
                Value = NeedValue(Index, argc, argv, Error); if (!Value) return false;
                const long Side = std::strtol(Value, nullptr, 10);
                if (Side < 16 || Side > 2048) { Error = "--max-texture expects a number from 16 to 2048"; return false; }
                Options.PreviewMaxTexture = static_cast<uint32_t>(Side);
            }
            else if (Argument == "--offline-map" || Argument == "--offline-placements")
            {
                Value = NeedValue(Index, argc, argv, Error); if (!Value) return false;
                (Argument == "--offline-map" ? Options.OfflineMap : Options.OfflinePlacements) = Value;
            }
            else if (Argument == "--placements" || Argument == "--spline-controls" || Argument == "--output")
            {
                Value = NeedValue(Index, argc, argv, Error); if (!Value) return false;
                if (Argument == "--placements") Options.SplinePlacements = Value;
                else if (Argument == "--spline-controls") Options.SplineControls = Value;
                else Options.SplineOutput = Value;
            }
            else if (Argument == "--type")
            {
                Value = NeedValue(Index, argc, argv, Error); if (!Value) return false;
                const std::string Type = Lower(Value);
                if (!ValidType(Type)) { Error = "unsupported asset type '" + Type + "'"; return false; }
                Options.Types.insert(Type);
            }
            else if (Argument == "--name")
            {
                Value = NeedValue(Index, argc, argv, Error); if (!Value) return false;
                Options.Names.push_back(Value);
            }
            else if (Argument == "--names-file")
            {
                Value = NeedValue(Index, argc, argv, Error); if (!Value) return false;
                if (!Options.NamesFile.empty() || !*Value)
                { Error = "--names-file requires one nonempty path and cannot be repeated"; return false; }
                Options.NamesFile = Value;
            }
            else if (Argument == "--glob")
            {
                Value = NeedValue(Index, argc, argv, Error); if (!Value) return false;
                Options.Globs.push_back(Value);
            }
            else if (Argument == "--all") Options.All = true;
            else if (Argument == "--bo3-root") {
                // Legacy compatibility: exports now use the bundled BO3 template.
                Value = NeedValue(Index, argc, argv, Error); if (!Value) return false;
                Options.BO3Root = Value; Options.ExportOptionsUsed = true;
            }
            else if (Argument == "--decal-placements") { Options.DecalPlacements = true; Options.ExportOptionsUsed = true; }
            else if (Argument == "--terrain-source") { Options.TerrainSource = true; Options.ExportOptionsUsed = true; }
            else if (Argument == "--terrain-bake-decals") { Options.TerrainBakeDecals = true; Options.ExportOptionsUsed = true; }
            else if (Argument == "--terrain-version") {
                Value = NeedValue(Index, argc, argv, Error); if (!Value) return false;
                Options.TerrainVersion = Value; Options.ExportOptionsUsed = true;
                if (Options.TerrainVersion != "source" && Options.TerrainVersion != "native" && Options.TerrainVersion != "baked")
                { Error = "--terrain-version must be source, native, or baked"; return false; }
            }
            else if (Argument == "--terrain-output") {
                Value = NeedValue(Index, argc, argv, Error); if (!Value) return false;
                Options.TerrainOutput = Value; Options.ExportOptionsUsed = true;
            }
            else if (Argument == "--terrain-area") {
                Value = NeedValue(Index, argc, argv, Error); if (!Value) return false;
                Options.TerrainArea = Value; Options.TerrainAreaExplicit = true; Options.ExportOptionsUsed = true;
                if (Options.TerrainArea!="whole" && Options.TerrainArea!="nearby") { Error="--terrain-area must be whole or nearby"; return false; }
            }
            else if (Argument == "--dry-run") Options.DryRun = true;
            else if (Argument == "--cw-probe") Options.CWProbe = true;
            else if (Argument == "--cw-deep-probe") Options.CWProbe = Options.CWDeepProbe = true;
            else if (Argument == "--cw-radiant-brushes") { Options.CWRadiantBrushes=true; Options.CWMapData=true; }
            else if (Argument == "--cw-map-data") Options.CWMapData = true;
            else if (Argument == "--cw-skip-entities") Options.CWCaptureEntities = false;
            else if (Argument == "--cw-skip-placements") Options.CWCapturePlacements = false;
            else if (Argument == "--cw-splines") Options.CWCaptureSplines = true;
            else if (Argument == "--cw-collision-code-probe") Options.CWCollisionCodeProbe = true;
            else if (Argument == "--cw-skip-collision") Options.CWCaptureCollision = false;
            else if (Argument == "--cw-non-static-placements") Options.CWNonStaticPlacements = true;
            else if (Argument == "--cw-skip-radiant-types") Options.CWRadiantTypes = false;
            else if (Argument == "--cw-skip-radiant-volumes") Options.CWRadiantVolumes = false;
            // Sorting keys off the focused capture the non-static stage writes,
            // so it implies that stage rather than failing later.
            else if (Argument == "--cw-organize-placements")
            { Options.CWOrganizePlacements = true; Options.CWNonStaticPlacements = true; }
            // The auditors read the non-static stage's files, so asking for them
            // implies that stage exactly as sorting does.
            else if (Argument == "--cw-verify-placements")
            { Options.CWVerifyPlacements = true; Options.CWNonStaticPlacements = true; }
            else if (Argument == "--cw-proxy-filter") Options.CWProxyFilter = true;
            else if (Argument == "--cw-float-triangles") Options.CWFloatTriangles = true;
            else if (Argument == "--cw-model-triangles") Options.CWModelTriangles = true;
            else if (Argument == "--name-db-folder")
            {
                Value = NeedValue(Index, argc, argv, Error); if (!Value) return false;
                Options.NameDbFolder = Value;
            }
            else if (Argument == "--export-root")
            {
                Value = NeedValue(Index, argc, argv, Error); if (!Value) return false;
                const std::string Root = Value;
                if (Root.size() < 3 || Root[1] != ':' || (Root[2] != '\\' && Root[2] != '/'))
                { Error = "--export-root expects a full path such as D:\\exports"; return false; }
                SettingsManager::SetSetting("exportroot", Root);
            }
            else if (Argument == "--update-names") Options.UpdateNames = true;
            else if (Argument == "--bo4-name-database")
            {
                Value = NeedValue(Index, argc, argv, Error); if (!Value) return false;
                Options.BO4NameDatabase = Value;
                if (Options.BO4NameDatabase != "bundled" && Options.BO4NameDatabase != "echo000")
                { Error = "--bo4-name-database must be 'bundled' or 'echo000'"; return false; }
            }
            else if (Argument == "--bo4-capture-mode")
            {
                Value = NeedValue(Index, argc, argv, Error); if (!Value) return false;
                Options.BO4CaptureMode = Value;
                Options.BO4CaptureModeExplicit = true;
                Options.ExportOptionsUsed = true;
                if (Options.BO4CaptureMode.size() != 1 ||
                    Options.BO4CaptureMode[0] < '0' || Options.BO4CaptureMode[0] > '7')
                { Error = "--bo4-capture-mode must be 0-7 (0 = terrain source probe)"; return false; }
            }
            else if (Argument == "--limit")
            {
                Value = NeedValue(Index, argc, argv, Error); if (!Value) return false;
                if (!ParseUnsigned(Value, Options.Limit) || Options.Limit == 0)
                { Error = "--limit must be a positive integer"; return false; }
            }
            else if (Argument == "--jobs")
            {
                Value = NeedValue(Index, argc, argv, Error); if (!Value) return false;
                if (!ParseUnsigned(Value, Options.Jobs) || Options.Jobs == 0 || Options.Jobs > 64)
                { Error = "--jobs must be an integer from 1 to 64"; return false; }
                Options.ExportOptionsUsed = true;
            }
            else if (Argument == "--model-batch-root")
            {
                Value = NeedValue(Index, argc, argv, Error); if (!Value) return false;
                Options.ModelBatchRoot = Value; Options.ExportOptionsUsed = true;
            }
            else if (Argument == "--model-format")
            {
                Value = NeedValue(Index, argc, argv, Error); if (!Value) return false;
                Options.ModelFormats.insert(Lower(Value));
                Options.ModelFormatExplicit = Options.ExportOptionsUsed = true;
            }
            else if (Argument == "--animation-format")
            {
                Value = NeedValue(Index, argc, argv, Error); if (!Value) return false;
                Options.AnimationFormats.insert(Lower(Value));
                Options.AnimationFormatExplicit = Options.ExportOptionsUsed = true;
            }
            else if (Argument == "--image-format")
            {
                Value = NeedValue(Index, argc, argv, Error); if (!Value) return false;
                Options.ImageFormat = Lower(Value);
                Options.ImageFormatExplicit = Options.ExportOptionsUsed = true;
            }
            else if (Argument == "--sound-format")
            {
                Value = NeedValue(Index, argc, argv, Error); if (!Value) return false;
                Options.SoundFormat = Lower(Value);
                Options.SoundFormatExplicit = Options.ExportOptionsUsed = true;
            }
            else if (Argument == "--all-lods") { Options.AllLods = true; Options.ExportOptionsUsed = true; }
            else if (Argument == "--reverse-lod-numbering") { Options.ReverseLods = true; Options.ExportOptionsUsed = true; }
            else if (Argument == "--no-reverse-lod-numbering") { Options.ReverseLods = false; Options.ExportOptionsUsed = true; }
            else if (Argument == "--largest-lod") { Options.AllLods = false; Options.ExportOptionsUsed = true; }
            else if (Argument == "--hitbox") { Options.Hitbox = true; Options.ExportOptionsUsed = true; }
            else if (Argument == "--no-hitbox") { Options.Hitbox = false; Options.ExportOptionsUsed = true; }
            else if (Argument == "--vertex-colors") { Options.VertexColors = true; Options.ExportOptionsUsed = true; }
            else if (Argument == "--no-vertex-colors") { Options.VertexColors = false; Options.ExportOptionsUsed = true; }
            else if (Argument == "--material-metadata-only") { Options.MaterialMetadataOnly = true; Options.ExportOptionsUsed = true; }
            else if (Argument == "--model-images") { Options.ModelImages = true; Options.ExportOptionsUsed = true; }
            else if (Argument == "--no-model-images") { Options.ModelImages = false; Options.ExportOptionsUsed = true; }
            else if (Argument == "--image-names") { Options.ImageNames = true; Options.ExportOptionsUsed = true; }
            else if (Argument == "--no-image-names") { Options.ImageNames = false; Options.ExportOptionsUsed = true; }
            else if (Argument == "--material-folders") { Options.MaterialFolders = true; Options.ExportOptionsUsed = true; }
            else if (Argument == "--flat-materials") { Options.MaterialFolders = false; Options.ExportOptionsUsed = true; }
            else if (Argument == "--global-images") { Options.GlobalImages = true; Options.ExportOptionsUsed = true; }
            else if (Argument == "--local-images") { Options.GlobalImages = false; Options.ExportOptionsUsed = true; }
            else if (Argument == "--patch-normals") { Options.PatchNormals = true; Options.ExportOptionsUsed = true; }
            else if (Argument == "--no-patch-normals") { Options.PatchNormals = false; Options.ExportOptionsUsed = true; }
            else if (Argument == "--patch-color") { Options.PatchColor = true; Options.ExportOptionsUsed = true; }
            else if (Argument == "--no-patch-color") { Options.PatchColor = false; Options.ExportOptionsUsed = true; }
            else if (Argument == "--keep-sound-path") { Options.KeepSoundPath = true; Options.ExportOptionsUsed = true; }
            else if (Argument == "--flat-sound-path") { Options.KeepSoundPath = false; Options.ExportOptionsUsed = true; }
            else if (Argument == "--skip-blank-audio") { Options.SkipBlankAudio = true; Options.ExportOptionsUsed = true; }
            else if (Argument == "--include-blank-audio") { Options.SkipBlankAudio = false; Options.ExportOptionsUsed = true; }
            else if (Argument == "--overwrite") { Options.Overwrite = true; Options.ExportOptionsUsed = true; }
            else if (Argument == "--skip-existing") { Options.Overwrite = false; Options.ExportOptionsUsed = true; }
            else
            {
                Error = "unrecognised argument '" + std::string(argv[Index]) + "'";
                return false;
            }
        }
        return true;
    }

    bool Validate(AssetOptions& Options, std::string& Error)
    {
        try
        {
            AssetBatchInput::ValidateSelector(Options.Action, !Options.NamesFile.empty(), Options.All);
            if (!Options.NamesFile.empty())
            {
                const auto Names = AssetBatchInput::ReadNamesFile(Options.NamesFile);
                Options.FileNames.insert(Names.begin(), Names.end());
            }
        }
        catch (const std::exception& E) { Error = E.what(); return false; }
        if (!Options.PreviewFile.empty() && Options.Action != "preview")
        { Error = "--file is supported by assets preview only"; return false; }
        if ((!Options.PreviewOut.empty() || Options.PreviewMaxTexture) && Options.Action != "preview")
        { Error = "--out and --max-texture are supported by assets preview only"; return false; }
        if (Options.Action == "preview")
        {
            if (Options.Types.size() != 1 || (!Options.Types.count("model") && !Options.Types.count("image") &&
                !Options.Types.count("terrain")) ||
                Options.Names.size() != 1 || !Options.Globs.empty() || Options.All || Options.DryRun ||
                Options.Limit || Options.ExportOptionsUsed || !Options.ModelBatchRoot.empty())
            { Error = "preview requires one --type model|image|terrain and one --name EXACT; export options are not used"; return false; }
            if (!Options.PreviewFile.empty() && !Options.Types.count("image"))
            { Error = "--file previews image package entries only"; return false; }
        }
        if (Options.Action == "export-splines")
        {
            if (Options.SplinePlacements.empty() || Options.SplineControls.empty() || Options.SplineOutput.empty())
            { Error = "export-splines requires --placements JSON --spline-controls splined_models.json --output NEW_FOLDER"; return false; }
            if (!Options.Names.empty() || !Options.Globs.empty() || Options.All || Options.DryRun || Options.Limit || !Options.ModelBatchRoot.empty() ||
                (!Options.Types.empty() && Options.Types != std::set<std::string>{"model"}))
            { Error = "export-splines uses spline placement rows instead of asset selectors or --model-batch-root"; return false; }
            Options.Types = {"model"};
            if (Options.ModelFormats.empty()) Options.ModelFormats = {"cast"};
        }
        else if (!Options.SplinePlacements.empty() || !Options.SplineControls.empty() || !Options.SplineOutput.empty())
        { Error = "--placements, --spline-controls and --output require export-splines"; return false; }
        if (Options.JsonRequested && Options.JsonLinesRequested)
        {
            Error = "--json and --jsonl are mutually exclusive";
            return false;
        }
        if (Options.Action == "capabilities")
        {
            if (!Options.Types.empty() || !Options.Names.empty() || !Options.Globs.empty() ||
                Options.All || Options.DryRun || Options.Limit != 0 || Options.ExportOptionsUsed)
            {
                Error = "capabilities accepts only --json or --jsonl";
                return false;
            }
            return true;
        }
        if (Options.Action == "list" && (Options.DryRun || Options.ExportOptionsUsed))
        {
            Error = "list accepts selection filters, --limit, and output options only";
            return false;
        }
        if (Options.Action == "export")
        {
            if (Options.Types.empty())
            {
                Error = "export requires at least one --type";
                return false;
            }
            if (!Options.All && Options.Names.empty() && Options.FileNames.empty() && Options.Globs.empty())
            {
                Error = "export requires --name, --names-file, --glob, or explicit --all";
                return false;
            }
            if (Options.All && (!Options.Names.empty() || !Options.Globs.empty()))
            {
                Error = "--all cannot be combined with --name or --glob";
                return false;
            }
        }

        if (Options.MaterialMetadataOnly && (Options.Action != "export" || Options.Types.size() != 1 || !Options.Types.count("material")))
        { Error = "--material-metadata-only requires assets export --type material"; return false; }

        static const std::set<std::string> ModelFormats{
            "semodel", "gltf", "glb", "obj", "smd", "ma", "xna",
            "xmodel-export", "xmodel-bin", "cast" };
        static const std::set<std::string> AnimationFormats{
            "seanim", "xanim-v17", "xanim-v19", "cast" };
        static const std::set<std::string> ImageFormats{ "png", "dds", "tga", "tiff" };
        static const std::set<std::string> SoundFormats{ "wav", "flac" };
        for (const auto& Format : Options.ModelFormats)
            if (ModelFormats.find(Format) == ModelFormats.end())
            { Error = "unsupported model format '" + Format + "'"; return false; }
        for (const auto& Format : Options.AnimationFormats)
            if (AnimationFormats.find(Format) == AnimationFormats.end())
            { Error = "unsupported animation format '" + Format + "'"; return false; }
        if (ImageFormats.find(Options.ImageFormat) == ImageFormats.end())
        { Error = "unsupported image format '" + Options.ImageFormat + "'"; return false; }
        if (SoundFormats.find(Options.SoundFormat) == SoundFormats.end())
        { Error = "unsupported sound format '" + Options.SoundFormat + "'"; return false; }
        if (Options.AnimationFormats.count("xanim-v17") && Options.AnimationFormats.count("xanim-v19"))
        { Error = "xanim-v17 and xanim-v19 cannot be exported in the same run"; return false; }
        if ((Options.TerrainSource || !Options.TerrainVersion.empty() || Options.TerrainBakeDecals || Options.TerrainAreaExplicit || !Options.TerrainOutput.empty()) && !Options.Types.count("terrain"))
        { Error = "Terrain options require --type terrain"; return false; }
        if (!Options.TerrainVersion.empty() && (Options.TerrainSource || Options.TerrainBakeDecals))
        { Error = "Choose --terrain-version or a legacy terrain flag, not both"; return false; }
        if (!Options.TerrainVersion.empty() && Options.ModelFormatExplicit &&
            (Options.ModelFormats.size()!=1 || !Options.ModelFormats.count("cast")))
        { Error = "BO4 terrain versions export CAST models only"; return false; }
        if (Options.TerrainSource && Options.TerrainBakeDecals)
        { Error = "--terrain-bake-decals requires model export, not --terrain-source"; return false; }
        if (Options.TerrainBakeDecals && Options.ModelFormatExplicit &&
            (Options.ModelFormats.size() != 1 || !Options.ModelFormats.count("cast")))
        { Error = "BO4 terrain decal bake currently exports CAST models only"; return false; }
        if (Options.BO4CaptureModeExplicit && (!Options.TerrainSource || !Options.Types.count("terrain")))
        { Error = "--bo4-capture-mode requires --type terrain --terrain-source"; return false; }
        if (Options.TerrainSource && Options.TerrainAreaExplicit)
        { Error = "--terrain-area applies to Cold War baked terrain, not raw source capture"; return false; }
        if ((!Options.BO3Root.empty() || Options.DecalPlacements) && !Options.Types.count("decal"))
        { Error = "--bo3-root and --decal-placements require --type decal"; return false; }
        if (Options.ModelFormatExplicit && !Options.Types.count("model") && (!Options.Types.count("terrain") || Options.TerrainSource))
        { Error = "--model-format requires model assets or baked terrain"; return false; }
        if (!Options.ModelBatchRoot.empty() && (Options.Action != "export" || Options.Types.size()!=1 || !Options.Types.count("model")))
        { Error = "--model-batch-root requires assets export --type model"; return false; }
        if (!Options.ModelBatchRoot.empty())
        {
            if (Options.ModelFormatExplicit && (Options.ModelFormats.size()!=1 || !Options.ModelFormats.count("cast")))
            { Error = "--model-batch-root supports Cold War / BO4 CAST only"; return false; }
            Options.ModelFormats = {"cast"};
        }
        if (Options.AnimationFormatExplicit && !Options.Types.count("animation"))
        { Error = "--animation-format requires --type animation"; return false; }
        if (Options.SoundFormatExplicit && !Options.Types.count("sound"))
        { Error = "--sound-format requires --type sound"; return false; }
        if (Options.ImageFormatExplicit && !Options.Types.count("image") &&
            !Options.Types.count("model") && !Options.Types.count("material"))
        { Error = "--image-format requires image, model, or material assets"; return false; }
        if (Options.ModelFormats.empty()) Options.ModelFormats.insert("semodel");
        if (Options.AnimationFormats.empty()) Options.AnimationFormats.insert("seanim");
        return true;
    }

    json Capabilities()
    {
        return {
            {"schema", "greyhound-cli-capabilities-v1"},
            {"commands", {"assets capabilities", "assets list", "assets preview", "assets export", "assets export-splines", "assets export-map", "superterrain", "placements", "plugin list", "plugin info", "plugin check", "plugin run", "plugin path"}},
            {"editable_map", {{"command", "assets export-map"}, {"game", "black_ops_4"}, {"profile", "bo3_editable"},
                {"exports_model_meshes", false}, {"automatic_merging", false}}},
            {"preview_command", {
                {"syntax", "assets preview --type model|image|terrain --name EXACT [--file PACKAGE] [--out FILE] [--max-texture N] [--json]"},
                {"writes_export_files", false}, {"output", "preview metadata and binary buffer size; with --out FILE the packet itself (GHPREV1: metadata + buffer) is written to FILE"}
            }},
            {"placement_command", {
                {"syntax", "placements [--name-db bundled|echo000] [--export-root PATH] [--non-static|--static-only] [--verify] [--organize]"},
                {"games", {"black_ops_cw", "black_ops_4"}},
                {"cw_only_options", {"--non-static", "--verify", "--organize"}},
                {"organization", "opt_in; categorized_in_place; requires_non_static"},
                {"output_mode", "human"}, {"exports_meshes", false}
            }},
            {"output_modes", {"human", "json", "jsonl"}},
            {"names_file", {{"option", "--names-file"}, {"actions", {"export", "list"}},
                {"format", "JSON array of nonempty exact-name strings; case-sensitive; duplicates coalesced"},
                {"max_bytes", AssetBatchInput::MaxFileBytes}, {"max_entries", AssetBatchInput::MaxNames},
                {"max_name_bytes", AssetBatchInput::MaxNameBytes}, {"combines_with", {"--name", "--glob"}},
                {"conflicts_with", {"--all"}}}},
            {"model_batch", {{"option", "--model-batch-root"}, {"duplicate_policy", "ModelBatchSelection; one usable record per exact runtime name"},
                {"snapshot_scope", "per_model_directory"}, {"generated_files_relative_to", "output_directory"},
                {"root_shared_files", {"model_identities.json"}}}},
            {"source_research", {
                {"mode", "source_data_only"}, {"new_session_per_export", true}, {"preview_mesh", false},
                {"manifest", "_source/research_capture.report.json"},
                {"evidence", "_source/capture/research/evidence.json"}, {"memory_access", "read_only"},
                {"additional_evidence_budget_bytes", 7297ull * 1024 * 1024},
                {"evidence_schema", "superterrain-source-evidence-v2"},
                {"readable_range_preflight", true}, {"isolated_budget_lanes", true},
                {"raw_package_retention", true}, {"indexed_small_records", true},
                {"capture_and_hash_progress", true},
                {"authored_splines", "unresolved; candidate bytes retained"},
                {"live_snapshot", "non_atomic; addresses valid only for their original process"}
            }},
            {"asset_types", json::array({
                {{"name", "model"}, {"exportable", true}},
                {{"name", "animation"}, {"exportable", true}},
                {{"name", "image"}, {"exportable", true}},
                {{"name", "material"}, {"exportable", true}},
                {{"name", "decal"}, {"exportable", true}, {"games", {"black_ops_4"}}},
                {{"name", "sound"}, {"exportable", true}},
                {{"name", "rawfile"}, {"exportable", true}},
                {{"name", "terrain"}, {"exportable", true}},
                {{"name", "effect"}, {"exportable", false}},
                {{"name", "custom"}, {"exportable", false}},
                {{"name", "unknown"}, {"exportable", false}}
            })},
            {"formats", {
                {"model", {"semodel", "gltf", "glb", "obj", "smd", "ma", "xna", "xmodel-export", "xmodel-bin", "cast"}},
                {"animation", {"seanim", "xanim-v17", "xanim-v19", "cast"}},
                {"image", {"png", "dds", "tga", "tiff"}},
                {"sound", {"wav", "flac"}}
            }},
            {"terrain_support", {
                {"black_ops_cw", {{"model_packages", true}, {"source_capture", true},
                    {"terrain_material_layers", "included"}, {"separate_decals_in_model_packages", "omitted"}}},
                {"black_ops_4", {{"model_packages", true}, {"source_capture", true},
                    {"source_option", "--terrain-source"}, {"baked_decals_option", "--terrain-bake-decals"},
                    {"version_option", "--terrain-version"}, {"versions", {"source", "native", "baked"}},
                    {"patch_generation", "TerrainReconstructor"}, {"baked_model_format", "cast"}, {"baked_model_limit", 4096}, {"baked_texture_limit", 1024}}}
            }},
            {"decal_support", {{"black_ops_4", {{"format", "bo3_root_overlay"},
                {"shader_families", {"6e0a762e671e6047"}}, {"placements", "optional_validated_subset"},
                {"template", "bundled"}, {"requires_bo3_installation", false}}},
                {"black_ops_cw", {{"native_bo3", false}}}}},
            {"options", {
                {"selection", {"--type", "--name", "--names-file", "--glob", "--all", "--limit", "--dry-run"}},
                {"existing_files", {"--skip-existing", "--overwrite"}},
                {"model", {"--all-lods", "--largest-lod", "--reverse-lod-numbering", "--no-reverse-lod-numbering", "--hitbox", "--no-hitbox",
                    "--vertex-colors", "--no-vertex-colors", "--model-images", "--no-model-images",
                    "--image-names", "--no-image-names", "--material-folders", "--flat-materials",
                    "--global-images", "--local-images"}},
                {"material", {"--material-metadata-only"}},
                {"image", {"--patch-normals", "--no-patch-normals", "--patch-color", "--no-patch-color"}},
                {"sound", {"--keep-sound-path", "--flat-sound-path", "--skip-blank-audio", "--include-blank-audio"}},
                {"terrain", {"--terrain-source", "--terrain-version", "--terrain-bake-decals", "--terrain-area", "--terrain-output"}},
                {"decal", {"--decal-placements"}}
            }},
            {"stable_defaults", {
                {"model_format", {"semodel"}}, {"animation_format", {"seanim"}},
                {"image_format", "png"}, {"sound_format", "wav"},
                {"lod", "largest"}, {"reverse_lod_numbering", false}, {"model_images", true},
                {"material_folders", true}, {"global_images", false},
                {"patch_normals", true}, {"patch_color", true},
                {"existing_files", "skip"}, {"terrain_export", "game_specific"},
                {"bo4_terrain_version", "source"}, {"cw_terrain_export", "baked_model_packages"},
                {"terrain_export_games", {"black_ops_cw", "black_ops_4"}}, {"terrain_area", "whole"},
                {"terrain_model_format", "cast"}, {"terrain_bake_decals", false}
            }},
            {"selection", {
                {"exact", "repeat --name"}, {"glob", "repeat --glob"},
                {"bulk", "explicit --all"}, {"bulk_controls", {"--dry-run", "--limit"}}
            }},
            {"exit_codes", {{"success", 0}, {"usage", 1}, {"attach_failed", 2},
                {"no_matches", 3}, {"export_failed", 4}, {"terrain_finalization_failed", 5}}}
        };
    }

    std::string HelpText()
    {
        return
            "Greyhound agent asset CLI\r\n\r\n"
            "  Greyhound-cli.exe assets capabilities [--json|--jsonl]\r\n"
            "  Greyhound-cli.exe assets list [--type TYPE] [--name EXACT] [--names-file PATH] [--glob PATTERN] [--limit N] [--json|--jsonl]\r\n"
            "  Greyhound-cli.exe assets preview --type model|image|terrain --name EXACT [--file PACKAGE] [--out FILE] [--max-texture N] [--json]\r\n"
            "      Builds the viewer's in-memory data and reports metadata; creates no export files.\r\n"
            "  Greyhound-cli.exe assets export --type TYPE (--name EXACT|--names-file PATH|--glob PATTERN|--all) [options]\r\n"
            "      --names-file: JSON array of 1..65536 nonempty exact names, case-sensitive; max 8 MiB, 4096 bytes/name.\r\n"
            "      Export/list only; combines with --name/--glob, rejects --all and repeated files. Duplicate entries coalesce.\r\n"
            "      Sounds: a name xsound_<hash> or #<hash> picks the one file with that hash even when its short name is shared\r\n"
            "      (Cold War); the list gives every sound's hash and folder. Two picked files with the same folder and name get _<hash>.\r\n\r\n"
            "  Greyhound-cli.exe assets export-map [--source-only] [--export-root PATH] [--name-db-folder PATH] [--json]\r\n"
            "      Loaded BO4 map; same editable profile and completion checks as Map export in the UI.\r\n\r\n"
            "      --source-only saves world/material/placement evidence for later offline conversion.\r\n"
            "  Greyhound-cli.exe assets export-splines --placements JSON --spline-controls splined_models.json --output NEW_FOLDER [--model-format FORMAT ...]\r\n"
            "      CW only; default CAST. Per-instance folders include _images and _mat_info. No GDT.\r\n\r\n"
            "  Greyhound-cli.exe placements [--name-db bundled|echo000] [--export-root PATH]\r\n"
            "      CW options: --non-static | --static-only; --verify; --organize\r\n"
            "      --verify and --organize enable non-static capture. Organization is in place.\r\n"
            "      This command writes placement JSON, not model meshes.\r\n\r\n"
            "Formats (repeat model/animation options to emit more than one):\r\n"
            "  --model-format semodel|gltf|glb|obj|smd|ma|xna|xmodel-export|xmodel-bin|cast\r\n"
            "  --model-batch-root PATH (CW / BO4 CAST; model-name folders with _images and _mat_info)\r\n"
            "  --jobs N (models without --model-batch-root: export on N threads in this one process, one game attach)\r\n"
            "  --animation-format seanim|xanim-v17|xanim-v19|cast\r\n"
            "  --image-format png|dds|tga|tiff   --sound-format wav|flac\r\n\r\n"
            "Controls:\r\n"
            "  --dry-run --limit N --overwrite|--skip-existing --all-lods|--largest-lod\r\n"
            "  --reverse-lod-numbering|--no-reverse-lod-numbering (BO4 / Cold War only)\r\n"
            "  --cw-probe (one-hop prefixes) --cw-deep-probe (bounded two-hop evidence graph)\r\n"
            "  --cw-splines (capture spline inputs; no deformed meshes)\r\n"
            "  --cw-collision-code-probe (dump the collision reader code span instead of\r\n"
            "      the pool evidence; pinned to the measured CW build)\r\n"
            "  --cw-skip-entities | --cw-skip-placements | --cw-skip-collision (omit typed sections)\r\n"
            "  --cw-radiant-brushes (verified CW brush prefab .map + metadata; bundled runtime)\r\n"
            "  --cw-skip-radiant-types | --cw-skip-radiant-volumes (omit automatic BO3 types / trigger JSON)\r\n"
            "  --cw-float-triangles --cw-model-triangles (captured collision surfaces beside the brushes)\r\n"
            "  --cw-map-data (supported map records and collision payloads with readback)\r\n"
            "  --cw-non-static-placements (entity-class model placements and per-class JSON)\r\n"
            "  --cw-proxy-filter (drop building proxies duplicating captured detail models)\r\n"
            "  --cw-organize-placements (categorize the finished run in place; implies non-static)\r\n"
            "  --cw-verify-placements (audit the finished run against its captured bytes;\r\n"
            "      implies non-static; a discrepancy is reported, the export is kept)\r\n"
            "  --bo4-name-database bundled|echo000\r\n"
            "  --name-db-folder PATH    Supplement unresolved names using Saluki CDB / CSV\r\n"
            "  --type decal            BO4 native BO3 decal asset; uses bundled BO3 defaults\r\n"
            "  --bo3-root PATH         Legacy option; accepted but no longer required or read\r\n"
            "  --decal-placements      Add validated original placements as a Radiant prefab\r\n"
            "  --terrain-version source|native|baked  BO4 export version\r\n"
            "  --terrain-bake-decals   Alias for BO4 baked CAST with decals\r\n"
            "  --update-names           Download / update Saluki names directly from GitHub\r\n"
            "  --export-root PATH       Export folder for this run (default: the saved\r\n"
            "      exportroot setting, else exported_files beside Greyhound.exe)\r\n"
            "  --bo4-capture-mode 0-7 (BO4 --terrain-source: 0 terrain probe, 1 world pools,\r\n"
            "      2 model collision, 3 model physics, 4 placements, 5 Radiant brushes,\r\n"
            "      6 collision handlers, 7 surface-flag declarations)\r\n"
            "  --hitbox --vertex-colors --model-images|--no-model-images --image-names\r\n"
            "  --material-metadata-only  Material TXT with images/settings references only;\r\n"
            "      requires assets export --type material; exports no image pixels or meshes.\r\n"
            "  --material-folders|--flat-materials --global-images|--local-images\r\n"
            "  --patch-normals|--no-patch-normals --patch-color|--no-patch-color\r\n"
            "  --keep-sound-path|--flat-sound-path --skip-blank-audio|--include-blank-audio\r\n\r\n"
            "Cold War terrain exports baked model packages (CAST default), without separate decals.\r\n"
            "--terrain-area whole|nearby applies to Cold War baked terrain only.\r\n"
            "BO4 terrain: --terrain-version source, native (original materials), or baked.\r\n"
            "Use the packaged source in TerrainReconstructor for patches and collision budgets.\r\n"
            "Use --terrain-output FOLDER to choose the destination; --terrain-source also supports CW.\r\n";
    }

    json OptionsJson(const AssetOptions& Options)
    {
        return {
            {"types", Options.Types}, {"names", Options.Names}, {"globs", Options.Globs},
            {"names_file", Options.NamesFile}, {"names_file_exact_names", Options.FileNames},
            {"all", Options.All}, {"dry_run", Options.DryRun},
            {"cw_probe", Options.CWProbe}, {"cw_deep_probe", Options.CWDeepProbe},
            {"cw_map_data", Options.CWMapData}, {"cw_radiant_brushes", Options.CWRadiantBrushes},
            {"cw_capture_entities", Options.CWCaptureEntities},
            {"cw_capture_placements", Options.CWCapturePlacements},
            {"cw_capture_collision", Options.CWCaptureCollision},
            {"cw_non_static_placements", Options.CWNonStaticPlacements},
            {"cw_radiant_types", Options.CWRadiantTypes},
            {"cw_radiant_volumes", Options.CWRadiantVolumes},
            {"cw_proxy_filter", Options.CWProxyFilter},
            {"cw_organize_placements", Options.CWOrganizePlacements},
            {"cw_verify_placements", Options.CWVerifyPlacements},
            {"cw_collision_code_probe", Options.CWCollisionCodeProbe},
            {"cw_float_triangles", Options.CWFloatTriangles},
            {"cw_model_triangles", Options.CWModelTriangles},
            {"bo4_name_database", Options.BO4NameDatabase},
            {"name_db_folder", Options.NameDbFolder}, {"update_names", Options.UpdateNames},
            {"bo4_capture_mode", Options.BO4CaptureMode},
            {"limit", Options.Limit == 0 ? json(nullptr) : json(Options.Limit)},
            {"model_formats", Options.ModelFormats},
            {"animation_formats", Options.AnimationFormats},
            {"image_format", Options.ImageFormat}, {"sound_format", Options.SoundFormat},
            {"all_lods", Options.AllLods}, {"reverse_lod_numbering", Options.ReverseLods}, {"hitbox", Options.Hitbox},
            {"vertex_colors", Options.VertexColors}, {"model_images", Options.ModelImages},
            {"material_metadata_only", Options.MaterialMetadataOnly},
            {"image_names", Options.ImageNames}, {"material_folders", Options.MaterialFolders},
            {"model_batch_root",Options.ModelBatchRoot},
            {"global_images", Options.GlobalImages}, {"patch_normals", Options.PatchNormals},
            {"patch_color", Options.PatchColor}, {"keep_sound_path", Options.KeepSoundPath},
            {"skip_blank_audio", Options.SkipBlankAudio},
            {"existing_files", Options.Overwrite ? "overwrite" : "skip"},
            {"decal", {{"template", "bundled"}, {"include_placements", Options.DecalPlacements}, {"format", "bo3_root_overlay"}}},
            {"terrain", {{"mode", Options.TerrainSource ? "source_data_only" :
                (CoDAssets::GameID == SupportedGames::BlackOps4 ? "bo4_selected_version" : "baked_model_packages")},
                {"bo4_version", Options.TerrainVersion.empty() ? (Options.TerrainBakeDecals ? "baked" : "source") : Options.TerrainVersion}, {"bake_decals", Options.TerrainBakeDecals}, {"area", Options.TerrainArea},
                {"output_root", Options.TerrainOutput}, {"model_formats", Options.TerrainSource ? std::set<std::string>{} : (Options.ModelFormatExplicit ? Options.ModelFormats : std::set<std::string>{"cast"})}}}
        };
    }

    json SelectorsJson(const AssetOptions& Options)
    {
        json Names = json::array();
        json Globs = json::array();
        for (const auto& Name : Options.Names) Names.push_back(Lower(Name));
        for (const auto& Glob : Options.Globs) Globs.push_back(Lower(Glob));
        return { {"types", Options.Types}, {"exact_names", Names}, {"globs", Globs},
            {"names_file", Options.NamesFile}, {"names_file_exact_names", Options.FileNames},
            {"all", Options.All},
            {"limit", Options.Limit == 0 ? json(nullptr) : json(Options.Limit)} };
    }

    void SetBool(const char* Key, bool Value)
    {
        SettingsManager::SetSetting(Key, Value ? "true" : "false");
    }

    void EnableAllAssetDiscovery()
    {
        // Greyhound's GUI visibility preferences are consulted while loading
        // pools. A headless inventory must not inherit the historical defaults
        // that hide images, materials, sounds, effects, and raw files.
        const char* VisibilityKeys[] = { "showxmodel", "showxanim", "showximage",
            "showxmtl", "showxdecals", "showxsounds", "showxrawfiles", "showefx", "showxterrain",
            "showcwcollision", "showcwworld", "showcwnav", "showcwfx",
            "showcwentities", "showcwtriggers", "showcwai" };
        for (const auto Key : VisibilityKeys)
            SetBool(Key, true);
    }

    bool ApplyExportSettings(AssetOptions& Options, std::string& Error)
    {
        const char* ModelKeys[] = { "export_semodel", "export_gltf", "export_glb",
            "export_obj", "export_smd", "export_ma", "export_xna", "export_xmexport",
            "export_xmbin", "export_castmdl" };
        for (const auto Key : ModelKeys) SetBool(Key, false);
        const std::map<std::string, const char*> ModelSettings{
            {"semodel", "export_semodel"}, {"gltf", "export_gltf"}, {"glb", "export_glb"},
            {"obj", "export_obj"}, {"smd", "export_smd"}, {"ma", "export_ma"},
            {"xna", "export_xna"}, {"xmodel-export", "export_xmexport"},
            {"xmodel-bin", "export_xmbin"}, {"cast", "export_castmdl"} };
        for (const auto& Format : Options.ModelFormats) SetBool(ModelSettings.at(Format), true);

        SetBool("export_seanim", Options.AnimationFormats.count("seanim") != 0);
        SetBool("export_castanim", Options.AnimationFormats.count("cast") != 0);
        const bool DirectX = Options.AnimationFormats.count("xanim-v17") ||
            Options.AnimationFormats.count("xanim-v19");
        SetBool("export_directxanim", DirectX);
        SettingsManager::SetSetting("directxanim_ver",
            Options.AnimationFormats.count("xanim-v19") ? "19" : "17");

        SettingsManager::SetSetting("exportimg", Lower(Options.ImageFormat) == "tiff" ?
            "TIFF" : (Lower(Options.ImageFormat) == "tga" ? "TGA" :
            (Lower(Options.ImageFormat) == "dds" ? "DDS" : "PNG")));
        SettingsManager::SetSetting("exportsnd", Options.SoundFormat == "flac" ? "FLAC" : "WAV");
        SetBool("exportalllods", Options.AllLods);
        SetBool("reverse_lod_numbering", Options.ReverseLods);
        SetBool("exporthitbox", Options.Hitbox);
        SetBool("exportvtxcolor", Options.VertexColors);
        SetBool("materialmetadataonly", Options.MaterialMetadataOnly);
        SetBool("exportmodelimg", Options.ModelImages);
        SetBool("exportimgnames", Options.ImageNames);
        SetBool("mdlmtlfolders", Options.MaterialFolders);
        SetBool("global_images", Options.GlobalImages);
        SetBool("patchnormals", Options.PatchNormals);
        SetBool("patchcolor", Options.PatchColor);
        SetBool("keepsndpath", Options.KeepSoundPath);
        SetBool("skipblankaudio", Options.SkipBlankAudio);
        SetBool("skipprevmodel", !Options.Overwrite);
        SetBool("skipprevanim", !Options.Overwrite);
        SetBool("skipprevimg", !Options.Overwrite);
        SetBool("skipprevsound", !Options.Overwrite);
        SetBool("skipprevterrain", !Options.Overwrite);
        SetBool("decalplacements", Options.DecalPlacements);
        SetBool("terrainbakedecals", Options.TerrainBakeDecals);
        SettingsManager::SetSetting("bo4terrainversion", Options.TerrainVersion.empty() ?
            (Options.TerrainBakeDecals ? "baked" : "source") : Options.TerrainVersion);

        return true;
    }

    bool Matches(const CoDAsset_t* Asset, const AssetOptions& Options)
    {
        if (Asset == nullptr)
            return false;
        const std::string Type = TypeName(Asset);
        if (!Options.Types.empty() && !Options.Types.count(Type))
            return false;
        if (Options.All || (Options.Names.empty() && Options.FileNames.empty() && Options.Globs.empty()))
            return true;
        if (Options.FileNames.count(Asset->AssetName)) return true;
        const std::string Name = Lower(Asset->AssetName);
        for (const auto& Exact : Options.Names)
            if (Name == Lower(Exact)) return true;
        for (const auto& Glob : Options.Globs)
            if (WildcardMatch(Glob, Asset->AssetName)) return true;
        if (Asset->AssetType == WraithAssetType::Sound && static_cast<const CoDSound_t*>(Asset)->SourceHash != 0)
        {
            if (!Options.SoundHashesReady)
            {
                for (const auto& Exact : Options.Names) { uint64_t H = 0; if (SoundHashSelector(Exact, H)) Options.SoundHashes.insert(H); }
                for (const auto& Exact : Options.FileNames) { uint64_t H = 0; if (SoundHashSelector(Exact, H)) Options.SoundHashes.insert(H); }
                Options.SoundHashesReady = true;
            }
            if (Options.SoundHashes.count(static_cast<const CoDSound_t*>(Asset)->SourceHash & 0xFFFFFFFFFFFFFFFull)) return true;
        }
        return false;
    }

    std::vector<CoDAsset_t*> SelectAssets(const AssetOptions& Options, json& BatchSelection)
    {
        std::vector<CoDAsset_t*> Result;
        if (CoDAssets::GameAssets != nullptr)
        {
            for (auto Asset : CoDAssets::GameAssets->LoadedAssets)
                if (Matches(Asset, Options)) Result.push_back(Asset);
        }
        std::stable_sort(Result.begin(), Result.end(), [](const CoDAsset_t* Left, const CoDAsset_t* Right)
        {
            const std::string LeftType = TypeName(Left);
            const std::string RightType = TypeName(Right);
            if (LeftType != RightType) return LeftType < RightType;
            const std::string LeftName = Lower(Left->AssetName);
            const std::string RightName = Lower(Right->AssetName);
            if (LeftName != RightName) return LeftName < RightName;
            return Left->AssetPointer < Right->AssetPointer;
        });
        // One record per model name for EVERY model export, not only batch roots: the game lists some models twice (loaded from two zones),
        // and both copies write the same folder. With --jobs two threads then wrote it at once and one "failed" on the other's open files
        // (mp_sm_amsterdam, 2026-11-27: 26 names twice, 24 reported failed although their twin had written every file). The same choice
        // as batches: a usable, loaded record wins, and the choice is in the result ("batch_selection").
        const bool AllModels = !Result.empty() && std::all_of(Result.begin(), Result.end(), [](const CoDAsset_t* A) { return A->AssetType == WraithAssetType::Model; });
        if (!Options.ModelBatchRoot.empty() || AllModels)
        {
            std::vector<AssetBatchInput::NamedCandidate> Candidates;
            for (size_t Index = 0; Index < Result.size(); ++Index)
            {
                const auto Asset = Result[Index];
                const auto State = Asset->AssetStatus;
                Candidates.push_back({Asset->AssetName, {Asset->AssetPointer, Index,
                    State != WraithAssetStatus::Placeholder && State != WraithAssetStatus::NotLoaded && State != WraithAssetStatus::Processing,
                    State == WraithAssetStatus::Exported, State == WraithAssetStatus::Loaded}});
            }
            std::vector<CoDAsset_t*> Unique;
            for (const auto& Group : AssetBatchInput::SelectModels(Candidates))
            {
                const bool Usable = Group.Selected < Result.size();
                json Evidence = {{"policy", "ModelBatchSelection"}, {"candidate_count", Group.Candidates.size()},
                    {"duplicate_count", Group.Candidates.size() - 1}, {"usable", Usable},
                    {"selected_source_index", Usable ? json(Group.Selected) : json(nullptr)},
                    {"selected_address", Usable ? json(Result[Group.Selected]->AssetPointer) : json(nullptr)},
                    {"candidates", json::array()}};
                for (const auto& Candidate : Group.Candidates)
                    Evidence["candidates"].push_back({{"source_index", Candidate.SourceIndex}, {"address", Candidate.Address},
                        {"usable", Candidate.Usable}, {"previously_exported", Candidate.PreviouslyExported},
                        {"loaded", Candidate.Loaded}, {"loaded_status", AssetStatusName(Result[Candidate.SourceIndex]->AssetStatus)}});
                BatchSelection[Group.Name] = Evidence;
                // Keep one failed result when all records are unavailable; never export it.
                Unique.push_back(Result[Usable ? Group.Selected : Group.Candidates.front().SourceIndex]);
            }
            Result.swap(Unique);
        }
        // (2026-12-06) two picked sound files with the same folder and short name would write one file: every one after the first gets
        // _<hash> on its name (Cold War: 745 short names are shared; its "hash" in the result says which file it is)
        {
            std::set<std::string> Seen;
            for (auto Asset : Result)
            {
                if (Asset->AssetType != WraithAssetType::Sound) continue;
                auto Sound = static_cast<CoDSound_t*>(Asset);
                const std::string Key = Lower(Sound->FullPath) + "/" + Lower(Sound->AssetName);
                if (!Seen.insert(Key).second && Sound->SourceHash != 0)
                    Sound->AssetName += Strings::Format("_%llx", Sound->SourceHash);
            }
        }
        if (Options.Limit > 0 && Result.size() > Options.Limit)
            Result.resize(Options.Limit);
        return Result;
    }

    json AssetDescription(const CoDAsset_t* Asset)
    {
        const std::string Type = TypeName(Asset);
        json Record = {
            {"id", Type + ":" + Asset->AssetName}, {"type", Type},
            {"name", Asset->AssetName}, {"exportable", IsExportable(Asset->AssetType)},
            {"loaded_status", AssetStatusName(Asset->AssetStatus)},
            {"size", Asset->AssetSize < 0 ? json(nullptr) : json(Asset->AssetSize)},
            {"streamed", Asset->Streamed}
        };
        if (Asset->AssetType == WraithAssetType::Model)
            Record["source_lod_count"] = static_cast<const CoDModel_t*>(Asset)->LodCount;
        if (Asset->AssetType == WraithAssetType::Sound)
        {
            // (2026-12-06) the file's own hash and folder: short names are shared, so pick by hash (--name xsound_<hash>)
            const auto Sound = static_cast<const CoDSound_t*>(Asset);
            if (Sound->SourceHash != 0) Record["hash"] = Strings::Format("%llx", Sound->SourceHash);
            Record["path"] = Sound->FullPath;
            Record["frames"] = Sound->FrameCount;
            Record["frame_rate"] = Sound->FrameRate;
            Record["channels"] = Sound->ChannelsCount;
        }
        return Record;
    }

    uint64_t FileTimeValue(const FILETIME& Value)
    {
        ULARGE_INTEGER Result{};
        Result.LowPart = Value.dwLowDateTime;
        Result.HighPart = Value.dwHighDateTime;
        return Result.QuadPart;
    }

    void SnapshotDirectory(const std::string& Root, const std::string& Relative, FileSnapshot& Result)
    {
        const std::string Directory = Relative.empty() ? Root : FileSystems::CombinePath(Root, Relative);
        WIN32_FIND_DATAA Data{};
        HANDLE Search = FindFirstFileA(FileSystems::CombinePath(Directory, "*").c_str(), &Data);
        if (Search == INVALID_HANDLE_VALUE)
            return;
        do
        {
            const std::string Name = Data.cFileName;
            if (Name == "." || Name == "..") continue;
            const std::string Child = Relative.empty() ? Name : FileSystems::CombinePath(Relative, Name);
            if (Data.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY)
                SnapshotDirectory(Root, Child, Result);
            else
            {
                ULARGE_INTEGER Size{};
                Size.LowPart = Data.nFileSizeLow;
                Size.HighPart = Data.nFileSizeHigh;
                Result[Child] = { Size.QuadPart, FileTimeValue(Data.ftLastWriteTime) };
            }
        } while (FindNextFileA(Search, &Data));
        FindClose(Search);
    }

    FileSnapshot Snapshot(const std::string& Root)
    {
        FileSnapshot Result;
        SnapshotDirectory(Root, "", Result);
        return Result;
    }

    json FilesJson(const FileSnapshot& Files)
    {
        json Result = json::array();
        for (const auto& Entry : Files)
            Result.push_back({ {"path", Entry.first}, {"size", Entry.second.Size} });
        return Result;
    }

    std::string RunId()
    {
        SYSTEMTIME Time{};
        GetSystemTime(&Time);
        return Strings::Format("%04u%02u%02uT%02u%02u%02u.%03uZ-%lu",
            Time.wYear, Time.wMonth, Time.wDay, Time.wHour, Time.wMinute,
            Time.wSecond, Time.wMilliseconds, GetCurrentProcessId());
    }

    std::string WriteManifest(const json& Result, const std::string& Id)
    {
        const auto Root = FileSystems::CombinePath(
            CoDAssets::ExportRoot(), "_manifests");
        FileSystems::CreateDirectory(Root);
        const auto Path = FileSystems::CombinePath(Root, Id + ".json");
        std::ofstream Output(Path, std::ios::binary | std::ios::trunc);
        if (!Output) return "";
        Output << Result.dump(2) << "\n";
        return Path;
    }

    void Emit(const AssetOptions& Options, const json& Result)
    {
        if (Options.Output == OutputMode::Json)
            Stdout(Result.dump() + "\r\n");
        else if (Options.Output == OutputMode::JsonLines)
        {
            if (Result.contains("assets"))
            {
                json Start = Result;
                Start.erase("assets");
                Start["event"] = "start";
                Stdout(Start.dump() + "\r\n");
                for (const auto& Asset : Result["assets"])
                    Stdout(json({{"schema", "greyhound-cli-event-v1"}, {"event", "asset"}, {"asset", Asset}}).dump() + "\r\n");
                Stdout(json({{"schema", "greyhound-cli-event-v1"}, {"event", "summary"},
                    {"counts", Result.value("counts", json::object())},
                    {"manifest", Result.value("manifest", json(nullptr))},
                    {"exit_code", Result.value("exit_code", 0)}}).dump() + "\r\n");
            }
            else
                Stdout(Result.dump() + "\r\n");
        }
        else
        {
            if (Result.contains("assets"))
            {
                for (const auto& Asset : Result["assets"])
                {
                    Stdout(Asset.value("status", Asset.value("loaded_status", "loaded")) +
                        "  " + Asset.value("type", "unknown") + ":" + Asset.value("name", "") + "\r\n");
                }
                if (Result.contains("manifest") && !Result["manifest"].is_null())
                    Stdout("manifest  " + Result["manifest"].get<std::string>() + "\r\n");
            }
            else
                Stdout(Result.dump(2) + "\r\n");
        }
    }

    void EmitJsonLine(const json& Event)
    {
        Stdout(Event.dump() + "\r\n");
    }

    void AppendAssetResult(json& Result, const AssetOptions& Options, const json& Record)
    {
        Result["assets"].push_back(Record);
        if (Options.Output == OutputMode::JsonLines)
            EmitJsonLine({ {"schema", "greyhound-cli-event-v1"},
                {"event", "asset"}, {"asset", Record} });
    }

    int EmitError(const AssetOptions& Options, const std::string& Message, int ExitCode)
    {
        json Error = { {"schema", "greyhound-cli-error-v1"}, {"event", "error"},
            {"error", Message}, {"exit_code", ExitCode} };
        if (Options.Output == OutputMode::Human)
            WriteHandle(STD_ERROR_HANDLE, "error: " + Message + "\r\n");
        else
            Stdout(Error.dump() + "\r\n");
        return ExitCode;
    }
}

int AssetCli::Run(int argc, char** argv)
{
    AssetOptions Options;
    // Determine the requested output channel before parsing so usage errors are
    // machine-readable even when the bad argument appears before --json.
    for (int Index = 2; Index < argc; Index++)
    {
        if (_stricmp(argv[Index], "--json") == 0)
        { Options.Output = OutputMode::Json; Options.JsonRequested = true; }
        if (_stricmp(argv[Index], "--jsonl") == 0)
        { Options.Output = OutputMode::JsonLines; Options.JsonLinesRequested = true; }
    }

    const auto LogPath = FileSystems::CombinePath(
        FileSystems::GetApplicationPath(), "assets_cli.log");
    CliLog.open(LogPath, std::ios::out | std::ios::trunc);

    std::string Error;
    if (!ParseOptions(argc, argv, Options, Error) || !Validate(Options, Error))
        return EmitError(Options, Error, 1);
    if (Options.Action == "help")
    {
        Stdout(HelpText());
        return 0;
    }
    if (Options.Action == "capabilities")
    {
        const json Result = Capabilities();
        if (Options.Output == OutputMode::Human)
            Stdout(Result.dump(2) + "\r\n");
        else
            Stdout(Result.dump() + "\r\n");
        return 0;
    }
    if ((Options.Action == "export" || Options.Action == "export-splines") && !ApplyExportSettings(Options, Error))
        return EmitError(Options, Error, 1);

    SetBool("cli_bo4_material_metadata_only", Options.MaterialMetadataOnly);
    EnableAllAssetDiscovery();
    SetBool("cwprobepayloads", Options.CWProbe);
    SetBool("cwdeepProbe", Options.CWDeepProbe);
    SetBool("cwmapdata", Options.CWMapData);
    SetBool("cwradiantbrushes", Options.CWRadiantBrushes);
    SetBool("cwcaptureentities", Options.CWCaptureEntities);
    SetBool("cwcaptureplacements", Options.CWCapturePlacements);
    SetBool("cwcapturecollision", Options.CWCaptureCollision);
    SetBool("cwcapturesplines", Options.CWCaptureSplines);
    SetBool("cwcollisioncodeprobe", Options.CWCollisionCodeProbe);
    SetBool("cwnonstaticplacements", Options.CWNonStaticPlacements);
    SetBool("cwradianttypes", Options.CWRadiantTypes);
    SetBool("cwradiantvolumes", Options.CWRadiantVolumes);
    SetBool("cwproxyfilter", Options.CWProxyFilter);
    SetBool("cworganizeplacements", Options.CWOrganizePlacements);
    SetBool("cwverifyplacements", Options.CWVerifyPlacements);
    SetBool("cwfloattriangles", Options.CWFloatTriangles);
    SetBool("cwmodeltriangles", Options.CWModelTriangles);
    SettingsManager::SetSetting("bo4namedatabase", Options.BO4NameDatabase);
    SettingsManager::SetSetting("bo4capturemode", Options.BO4CaptureMode);
    CoDAssets::TerrainCommandLine = true;          // the window's two-choice Terrain setting does not apply here
    SettingsManager::SetSetting("terrainarea", Options.TerrainArea);
    SettingsManager::SetSetting("terrainoutputroot", Options.TerrainOutput);
    SettingsManager::SetSetting("terrainmodelformats", Options.ModelFormatExplicit ? "selected" : "cast");
    try
    {
        if (Options.UpdateNames && !Options.NameDbFolder.empty())
            return EmitError(Options, "Choose --update-names or --name-db-folder, not both", 1);
        if (Options.UpdateNames) Options.NameDbFolder = SalukiNameDatabase::Update(true, Diagnostic);
        else if (!Options.NameDbFolder.empty()) SalukiNameDatabase::Validate(Options.NameDbFolder);
        SettingsManager::SetSetting("salukinamefolder", Options.NameDbFolder);
    }
    catch (const std::exception& E) { return EmitError(Options, E.what(), 1); }

    if (!Options.OfflineMap.empty() || !Options.PreviewFile.empty())
        CliGame::ForceRelease();          // not the live game: a kept attach is not used for (nor kept after) these
    if (!Options.OfflineMap.empty())
    {
        Diagnostic("reading " + Options.OfflineMap + " from the Black Ops 4 files (about a minute)");
        try { BO4Offline::Load(Options.OfflineMap); }
        catch (const std::exception& E) { CliGame::Release(); return EmitError(Options, E.what(), 2); }
        if (!Options.OfflinePlacements.empty())
        {
            FileSystems::CreateDirectory(Options.OfflinePlacements);
            const auto Status = BO4Offline::ExportModelPlacements(Options.OfflinePlacements, [](uint32_t) {});
            std::cout << nlohmann::json({ {"status", Status}, {"folder", Options.OfflinePlacements}, {"read", BO4Offline::Summary()} }).dump(1) << std::endl;
            CliGame::Release();
            return 0;
        }
    }
    else if (Options.PreviewFile.empty())
    {
        Diagnostic("attaching to a supported game");
        if (CliGame::Attach() != FindGameResult::Success)
            return EmitError(Options, "could not attach to a supported running game", 2);
        if (CliGame::LastAttachReused())
            Diagnostic("using the game attach kept by `Greyhound.exe serve` (no new attach, names and asset list as loaded)");
        else
            Diagnostic(Strings::Format("attach_seconds %.1f (attach to the game, name database, asset list)", CliGame::LastAttachSeconds()));
    }
    else
    {
        Diagnostic("reading preview image package");
        if (CoDAssets::BeginGameFileMode(Options.PreviewFile) != LoadGameFileResult::Success)
            return EmitError(Options, "could not read the preview image package", 2);
    }
    if (Options.BO4CaptureModeExplicit && CoDAssets::GameID != SupportedGames::BlackOps4)
    {
        CliGame::Release();
        return EmitError(Options, "--bo4-capture-mode requires a loaded Black Ops 4 map", 1);
    }
    if (Options.Action == "export-map")
    {
        struct CliMapSink final : JobSink
        {
            std::string Previous;
            void Status(const std::string& Text) override
            { if (Text != Previous) { Diagnostic(Text); Previous = Text; } }
            void Progress(uint32_t) override {}
            int Ask(const std::string&, const std::string&) override { return IDCANCEL; }
        } Sink;
        const auto Result = Options.MapSourceOnly ? ExportJobs::CaptureBo4Map(Sink) : ExportJobs::EditableBo4Map(Sink);
        CliGame::Release();
        Stdout(json({{"schema", "greyhound-cli-map-export-v1"}, {"command", "assets export-map"},
            {"profile", Options.MapSourceOnly ? "source_capture" : "bo3_editable"}, {"complete", Result.Ok}, {"status", Result.Status},
            {"output_directory", Result.Path}, {"exit_code", Result.Ok ? 0 : 4}}).dump(2)+"\r\n");
        return Result.Ok ? 0 : 4;
    }
    if (Options.Action == "export-splines")
    {
        bool Okay = false;
        try {
            if (FileSystems::DirectoryExists(Options.SplineOutput)) throw std::runtime_error("Spline output must be a new directory");
            Okay = CoDAssets::ExportSplineModels(Options.SplinePlacements, Options.SplineControls, Options.SplineOutput,
                [](uint32_t, const std::string& Stage) { Diagnostic(Stage); });
        } catch (const std::exception& E) { CliGame::Release(); return EmitError(Options, E.what(), 4); }
        CliGame::Release();
        Stdout(json({{"command","assets export-splines"},{"complete",Okay},{"output_directory",Options.SplineOutput},
            {"report",FileSystems::CombinePath(Options.SplineOutput,"spline_export_report.json")}}).dump(2)+"\r\n");
        return Okay ? 0 : 4;
    }

    const std::string Id = RunId();
    json Result = {
        {"schema", "greyhound-cli-result-v1"}, {"run_id", Id},
        {"command", "assets " + Options.Action}, {"game", GameName(CoDAssets::GameID)},
        {"selectors", SelectorsJson(Options)},
        {"effective_options", OptionsJson(Options)}, {"assets", json::array()}
    };
    json BatchSelection = json::object();
    auto Selected = SelectAssets(Options, BatchSelection);
    if (Selected.empty())
    {
        CliGame::Release();
        return EmitError(Options, "no loaded assets matched the selection", 3);
    }

    if (Options.Action == "preview")
    {
        if (Selected.size() != 1)
        {
            CliGame::Release();
            return EmitError(Options, "preview requires exactly one matching asset; the name is ambiguous", 3);
        }
        const HRESULT ComResult = CoInitializeEx(nullptr, COINIT_MULTITHREADED);
        const auto Started = std::chrono::steady_clock::now();
        try
        {
            PreviewData::Options PreviewOptions;
            if (Options.PreviewMaxTexture) PreviewOptions.maxTextureDimension = Options.PreviewMaxTexture;
            if (!Options.PreviewOut.empty())
            {
                // A file for another program: every material gets its picture. (The preview in Greyhound's own
                // window stops at 64 pictures and 24 MB.)
                PreviewOptions.maxBytes = 256ull * 1024 * 1024;
                PreviewOptions.maxTextureBytes = 200ull * 1024 * 1024;
                PreviewOptions.maxTextures = 4096;
            }
            auto Preview = PreviewData::Build(Selected.front(), PreviewOptions);
            // ...and the file stays small: a model whose pictures add up to more than this is read again with
            // pictures of half the size (a vehicle with 130 materials at 512 pixels is 130 MB; at 256 it is 33 MB).
            const uint64_t PictureBudget = 48ull * 1024 * 1024;
            while (!Options.PreviewOut.empty() && Preview.error.empty() && !Preview.cancelled && Preview.metadata.is_object() &&
                Preview.metadata.value("textureBytes", uint64_t(0)) > PictureBudget && PreviewOptions.maxTextureDimension > 128)
            {
                PreviewOptions.maxTextureDimension /= 2;
                Preview = PreviewData::Build(Selected.front(), PreviewOptions);
            }
            if (!Preview.error.empty() || Preview.cancelled || Preview.bytes.empty() || !Preview.metadata.is_object())
                throw std::runtime_error(Preview.error.empty() ? "Preview returned no usable data" : Preview.error);
            VerifyPreviewPacket(Preview);
            json PreviewFiles = json::array();
            if (!Options.PreviewOut.empty())
            {
                // One file: "GHPREV1\n", u32 metadata length, the metadata (JSON, UTF-8), zeros up to a multiple of 4,
                // u64 buffer length, the buffer. Offsets in the metadata count from the start of the buffer.
                json Meta = Preview.metadata;
                Meta["assetName"] = Selected.front()->AssetName;
                Meta["game"] = GameName(CoDAssets::GameID);
                Meta["textureLimit"] = PreviewOptions.maxTextureDimension;
                const std::string MetaText = Meta.dump();
                const std::string Temporary = Options.PreviewOut + ".part";
                {
                    std::ofstream Out(Temporary, std::ios::binary | std::ios::trunc);
                    if (!Out) throw std::runtime_error("could not create the preview file: " + Options.PreviewOut);
                    const uint32_t MetaLength = static_cast<uint32_t>(MetaText.size());
                    const uint64_t BufferLength = Preview.bytes.size();
                    Out.write("GHPREV1\n", 8);
                    Out.write(reinterpret_cast<const char*>(&MetaLength), sizeof MetaLength);
                    Out.write(MetaText.data(), MetaText.size());
                    const size_t Written = 8 + sizeof MetaLength + MetaText.size();
                    const char Zeros[4] = {};
                    Out.write(Zeros, (4 - Written % 4) % 4);
                    Out.write(reinterpret_cast<const char*>(&BufferLength), sizeof BufferLength);
                    Out.write(reinterpret_cast<const char*>(Preview.bytes.data()), Preview.bytes.size());
                    Out.flush();
                    if (!Out) throw std::runtime_error("could not write the preview file: " + Options.PreviewOut);
                }
                std::error_code Moved;
                std::filesystem::rename(Temporary, Options.PreviewOut, Moved);
                if (Moved)
                {
                    std::filesystem::remove(Options.PreviewOut, Moved);
                    std::filesystem::rename(Temporary, Options.PreviewOut, Moved);
                    if (Moved) throw std::runtime_error("could not finish the preview file: " + Options.PreviewOut);
                }
                PreviewFiles.push_back(Options.PreviewOut);
            }
            const json PreviewResult = {
                {"schema", "greyhound-cli-preview-v1"}, {"command", "assets preview"},
                {"game", GameName(CoDAssets::GameID)}, {"asset", AssetDescription(Selected.front())},
                {"preview", Preview.metadata}, {"buffer_bytes", Preview.bytes.size()},
                {"duration_ms", std::chrono::duration_cast<std::chrono::milliseconds>(
                    std::chrono::steady_clock::now() - Started).count()},
                {"generated_files", PreviewFiles}, {"packet_verified", true}, {"complete", true}
            };
            CliGame::Release();
            if (SUCCEEDED(ComResult)) CoUninitialize();
            Stdout(PreviewResult.dump(Options.Output == OutputMode::Human ? 2 : -1) + "\r\n");
            return 0;
        }
        catch (const std::exception& Exception)
        {
            CliGame::Release();
            if (SUCCEEDED(ComResult)) CoUninitialize();
            return EmitError(Options, Exception.what(), 4);
        }
    }

    if (Options.Output == OutputMode::JsonLines)
    {
        json Start = Result;
        Start.erase("assets");
        Start["schema"] = "greyhound-cli-event-v1";
        Start["event"] = "start";
        Start["matched"] = Selected.size();
        EmitJsonLine(Start);
    }

    int Exported = 0, Planned = 0, Skipped = 0, Failed = 0, Unsupported = 0;
    std::vector<std::string> CwFolders;   // exported Cold War models and materials, for the BO3 material step
    bool TerrainPostProcessFailed = false;
    // One bounded cache for this exporting thread and this attached game only.
    // Destroy it before CleanUpGame invalidates the package/source identity.
    std::unique_ptr<ModelImageCache::Session> ImageCache;
    if (!Options.ModelBatchRoot.empty() && !Options.DryRun)
        ImageCache = std::make_unique<ModelImageCache::Session>();
    // --jobs N: plain model exports on a small thread pool. The attach to the game (about 6 s) is paid once instead of once
    // per process, and the models are read and written concurrently. Everything shared (counts, result list, log) is guarded.
    const bool ParallelModels = Options.Jobs > 1 && Options.Action == "export" && Options.ModelBatchRoot.empty() && !Options.DryRun &&
        std::all_of(Selected.begin(), Selected.end(), [](const auto* A) { return A->AssetType == WraithAssetType::Model; });
    if (ParallelModels)
    {
        std::mutex Guard;
        std::atomic<size_t> Next{ 0 };
        const auto Work = [&]()
        {
            const HRESULT Com = CoInitializeEx(nullptr, COINIT_MULTITHREADED);
            for (;;)
            {
                const size_t Index = Next.fetch_add(1);
                if (Index >= Selected.size()) break;
                const auto* Asset = Selected[Index];
                json Record;
                std::string OutputPath;
                {
                    std::lock_guard<std::mutex> Lock(Guard);
                    Record = AssetDescription(Asset);
                    OutputPath = CoDAssets::GetExportPath(Asset);
                    Record["output_directory"] = OutputPath;
                    Diagnostic("exporting " + TypeName(Asset) + ":" + Asset->AssetName);
                }
                const auto Before = Snapshot(OutputPath);
                const auto Started = std::chrono::steady_clock::now();
                auto ExportResult = ExportGameResult::UnknownError;
                try { ExportResult = CoDAssets::ExportAsset(Asset, nullptr, 0, 100, false); }
                catch (const std::exception& E) { Record["error"] = E.what(); }
                const auto Milliseconds = std::chrono::duration_cast<std::chrono::milliseconds>(
                    std::chrono::steady_clock::now() - Started).count();
                const auto After = Snapshot(OutputPath);
                Record["duration_ms"] = Milliseconds;
                Record["generated_files"] = FilesJson(After);
                std::lock_guard<std::mutex> Lock(Guard);
                if (ExportResult == ExportGameResult::Success)
                {
                    if (!Options.Overwrite && !After.empty() && Before == After) { Record["status"] = "skipped"; Skipped++; }
                    else { Record["status"] = "exported"; Exported++; }
                }
                else
                {
                    Record["status"] = "failed";
                    if (!Record.contains("error")) Record["error"] = ExportResult == ExportGameResult::Placeholder ?
                        "asset is a placeholder" : "asset exporter returned an error";
                    Failed++;
                }
                AppendAssetResult(Result, Options, Record);
            }
            if (SUCCEEDED(Com)) CoUninitialize();
        };
        std::vector<std::thread> Pool;
        const size_t Threads = std::min<size_t>(Options.Jobs, Selected.size());
        for (size_t T = 0; T < Threads; T++) Pool.emplace_back(Work);
        for (auto& T : Pool) T.join();
    }
    for (auto Asset : (ParallelModels ? decltype(Selected){} : Selected))
    {
        json Record = AssetDescription(Asset);
        if (!Options.ModelBatchRoot.empty())
        {
            Record["batch_selection"] = BatchSelection.at(Asset->AssetName);
            if (!Record["batch_selection"]["usable"].get<bool>())
            {
                Record["status"] = "failed";
                Record["error"] = "no usable runtime record for this exact model name";
                Record["generated_files"] = json::array();
                Failed++;
                AppendAssetResult(Result, Options, Record);
                continue;
            }
        }
        if (Options.Action == "list")
        {
            Record["status"] = IsExportable(Asset->AssetType) ? "loaded" : "unsupported";
            if (Asset->AssetType == WraithAssetType::Terrain)
                Record["terrain_support"] = {{"model_packages", CoDAssets::TerrainExportProblem(false).empty()},
                    {"source_capture", CoDAssets::TerrainExportProblem(true).empty()}};
            if (TypeName(Asset) == "decal")
            {
                const auto Material = static_cast<const CoDMaterial_t*>(Asset);
                Record["decal_support"] = {{"bo3_shader_supported", Material->VolumeDecalSupported},
                    {"placements", Material->VolumeDecalInstances}};
            }
            AppendAssetResult(Result, Options, Record);
            continue;
        }

        if (Asset->AssetType == WraithAssetType::Terrain)
        {
            if ((!Options.TerrainVersion.empty() || Options.TerrainBakeDecals) && CoDAssets::GameID != SupportedGames::BlackOps4)
                return EmitError(Options, "--terrain-version is for Black Ops 4", 1);
            const auto Problem = CoDAssets::TerrainExportProblem(Options.TerrainSource);
            if (!Problem.empty())
            {
                Record["status"] = "unsupported";
                Record["error"] = Problem;
                Record["generated_files"] = json::array();
                Unsupported++;
                AppendAssetResult(Result, Options, Record);
                continue;
            }
        }
        if (TypeName(Asset) == "decal")
        {
            const auto Problem = CoDAssets::DecalExportProblem(static_cast<const CoDMaterial_t*>(Asset));
            if (!Problem.empty())
            {
                Record["status"] = "unsupported";
                Record["error"] = Problem;
                Record["generated_files"] = json::array();
                Unsupported++;
                AppendAssetResult(Result, Options, Record);
                continue;
            }
        }
        std::string BatchDirectory;
        if (!Options.ModelBatchRoot.empty())
        {
            try { BatchDirectory = AssetBatchInput::ModelDirectory(Asset->AssetName); }
            catch (const std::exception& E)
            {
                Record["status"] = "failed"; Record["error"] = E.what();
                Record["generated_files"] = json::array(); Failed++;
                AppendAssetResult(Result, Options, Record); continue;
            }
            Record["batch_root"] = Options.ModelBatchRoot;
            Record["generated_files_relative_to"] = "output_directory";
            Record["batch_shared_files"] = {{"relative_to", "batch_root"}, {"paths", {"model_identities.json"}}};
        }
        const std::string OutputPath = !Options.ModelBatchRoot.empty() ? FileSystems::CombinePath(Options.ModelBatchRoot, BatchDirectory) :
            (Asset->AssetType == WraithAssetType::Terrain && Options.TerrainSource ?
                FileSystems::CombinePath(Options.TerrainOutput.empty() ? CoDAssets::BuildMapExportPath("dev_tools/terrain_sources") : FileSystems::CombinePath(Options.TerrainOutput,"dev_tools/terrain_sources"), ModelExportNaming::FileStem(Asset->AssetName)) : CoDAssets::GetExportPath(Asset));
        Record["output_directory"] = OutputPath;
        if (!IsExportable(Asset->AssetType))
        {
            Record["status"] = "unsupported";
            Record["error"] = "Greyhound has no exporter for this asset type";
            Unsupported++;
            AppendAssetResult(Result, Options, Record);
            continue;
        }
        if (Options.DryRun)
        {
            Record["status"] = "planned";
            Record["generated_files"] = json::array();
            Planned++;
            AppendAssetResult(Result, Options, Record);
            continue;
        }

        Diagnostic("exporting " + TypeName(Asset) + ":" + Asset->AssetName);
        if (Options.Output == OutputMode::JsonLines)
            EmitJsonLine({{"schema", "greyhound-cli-event-v1"}, {"event", "asset_start"},
                {"asset", Record}, {"completed", Result["assets"].size()}, {"total", Selected.size()}});
        const auto Before = Snapshot(OutputPath);
        const auto Started = std::chrono::steady_clock::now();
        auto ExportResult = ExportGameResult::UnknownError;
        try
        {
            ExportResult = Options.ModelBatchRoot.empty() ? CoDAssets::ExportAsset(Asset,nullptr,0,100,Options.TerrainSource) :
                CoDAssets::ExportJsonBatchModel(static_cast<const CoDModel_t*>(Asset), Options.ModelBatchRoot);
        }
        catch (const std::exception& E) { Record["error"] = E.what(); Diagnostic(E.what()); }
        const auto Milliseconds = std::chrono::duration_cast<std::chrono::milliseconds>(
            std::chrono::steady_clock::now() - Started).count();
        // ExportJsonBatchModel exposes the shared root via LatestExportPath. Its
        // owned files live only under this model's folder; never enumerate siblings.
        const auto ActualPath = !Options.ModelBatchRoot.empty() || CoDAssets::LatestExportPath.empty() ? OutputPath : CoDAssets::LatestExportPath;
        Record["output_directory"] = ActualPath;
        const auto After = Snapshot(ActualPath);
        Record["duration_ms"] = Milliseconds;
        Record["generated_files"] = FilesJson(After);
        if (ExportResult == ExportGameResult::Success)
        {
            if (!Options.Overwrite && ActualPath == OutputPath && !After.empty() && Before == After)
            {
                Record["status"] = "skipped";
                Skipped++;
            }
            else
            {
                Record["status"] = "exported";
                Exported++;
                // Map batches (--model-batch-root) convert with `plugin run cold-war-bo3-materials convert`.
                if (CoDAssets::GameID == SupportedGames::BlackOpsCW && Options.ModelBatchRoot.empty() &&
                    (Asset->AssetType == WraithAssetType::Model || Asset->AssetType == WraithAssetType::Material))
                    CwFolders.push_back(ActualPath);
            }
        }
        else
        {
            Record["status"] = "failed";
            if (!Record.contains("error")) Record["error"] = ExportResult == ExportGameResult::Placeholder ?
                "asset is a placeholder" : "asset exporter returned an error";
            Failed++;
            if (Asset->AssetType == WraithAssetType::Terrain &&
                CoDAssets::LatestTerrainFinalizationFailed)
                TerrainPostProcessFailed = true;
        }
        AppendAssetResult(Result, Options, Record);
    }

    if (ImageCache)
    {
        const auto& Counts = ImageCache->Stats;
        Result["model_image_cache"] = {{"enabled", ImageCache->IsEnabled()},
            {"hits", Counts.Hits}, {"misses", Counts.Misses}, {"conversions", Counts.Conversions},
            {"invalidations", Counts.Invalidations}, {"copy_failures", Counts.CopyFailures},
            {"admissions", Counts.Admissions}, {"retained_bytes", ImageCache->BytesUsed()},
            {"retained_entries", ImageCache->EntryCount()}};
        ImageCache.reset();
    }
    if (!CwFolders.empty() && SettingsManager::GetSetting("exportgdt_bo3", "true") == "true")
    {
        std::vector<std::string> ImageRoots;
        if (SettingsManager::GetSetting("global_images", "true") == "true")
            for (const auto& Folder : CwFolders)
                ImageRoots.push_back(FileSystems::CombinePath(FileSystems::GetDirectoryName(Folder), "_images"));
        std::sort(ImageRoots.begin(), ImageRoots.end());
        ImageRoots.erase(std::unique(ImageRoots.begin(), ImageRoots.end()), ImageRoots.end());
        const auto Problem = CWMaterialExport::Run(CwFolders, ImageRoots, true);   // detached: its output must not mix with --json
        Result["bo3_materials"] = Problem.empty() ? "started" : Problem;
        if (!Problem.empty() && Problem != "skipped") Diagnostic("BO3 materials: " + Problem);
    }
    CliGame::Release();
    Result["counts"] = { {"matched", Selected.size()}, {"exported", Exported},
        {"planned", Planned}, {"skipped", Skipped}, {"failed", Failed},
        {"unsupported", Unsupported} };
    int ExitCode = 0;
    if (TerrainPostProcessFailed) ExitCode = 5;
    else if (Failed > 0 || Unsupported > 0) ExitCode = 4;
    Result["exit_code"] = ExitCode;
    Result["manifest"] = nullptr;
    const std::string Manifest = WriteManifest(Result, Id);
    if (!Manifest.empty())
    {
        Result["manifest"] = Manifest;
        // Rewrite once so the file contains its own final location.
        WriteManifest(Result, Id);
    }
    if (Options.Output == OutputMode::JsonLines)
    {
        json Summary = { {"schema", "greyhound-cli-event-v1"}, {"event", "summary"},
            {"counts", Result["counts"]}, {"manifest", Result["manifest"]},
            {"exit_code", ExitCode} };
        if (Result.contains("model_image_cache")) Summary["model_image_cache"] = Result["model_image_cache"];
        EmitJsonLine(Summary);
    }
    else
        Emit(Options, Result);
    return ExitCode;
}

// ------------------------------------------------------------------ the kept game attach of `Greyhound.exe serve` (AssetCli.h)
namespace
{
    bool GServing = false;
    bool GAttached = false;          // a live game attach made by CliGame::Attach is in place
    bool GReused = false;
    std::string GKey;
    uint32_t GPid = 0;
    double GSeconds = 0.0;
    int GCount = 0;
}

namespace CliGame
{
    std::string LoadKey()
    {
        // Everything GameBlackOpsCW::LoadAssets / PerformInitialSetup (and the other readers' loads) read from the settings:
        // which pools are listed, which research pool rows exist, and which name database names them.
        static const char* Keys[] = { "showxanim", "showxmodel", "showximage", "showxrawfiles", "showxmtl", "showxsounds", "showxterrain",
            "showxdecals", "showefx", "showcwcollision", "showcwworld", "showcwnav", "showcwfx", "showcwentities", "showcwtriggers", "showcwai",
            "needsextinfo", "cwradiantbrushes", "bo4namedatabase", "salukinamefolder", "bo4capturemode" };
        std::string Key;
        for (const auto* K : Keys)
            // PeekSetting, never GetSetting(K, ""): that stored "" for every missing key, which turned
            // terrain listing off and made the name database "unknown" (terrain captures exited 0xE06D7363).
            Key += std::string(K) + "=" + SettingsManager::PeekSetting(K) + ";";
        Key += CoDAssets::VerifiedHashes ? "verified;" : "";
        return Key;
    }

    FindGameResult Attach()
    {
        GReused = false;
        const auto Key = LoadKey();
        if (GServing && GAttached && Key == GKey && CoDAssets::GameAssets != nullptr && CoDAssets::GameInstance != nullptr &&
            CoDAssets::GameInstance->IsRunning() && CoDAssets::GameInstance->GetProcessID() == GPid)
        {
            GReused = true;
            GSeconds = 0.0;
            return FindGameResult::Success;
        }
        if (GAttached)
            CoDAssets::CleanUpGame();          // another setting, or the game is gone: start again
        GAttached = false;
        const auto T0 = std::chrono::steady_clock::now();
        const auto Result = CoDAssets::BeginGameMode();
        GSeconds = std::chrono::duration<double>(std::chrono::steady_clock::now() - T0).count();
        GCount++;
        if (Result == FindGameResult::Success && CoDAssets::GameInstance != nullptr)
        {
            GAttached = true;
            GKey = Key;
            GPid = CoDAssets::GameInstance->GetProcessID();
        }
        return Result;
    }

    void Release()
    {
        if (GServing && GAttached)
            return;          // kept for the next command
        ForceRelease();
    }

    void ForceRelease()
    {
        CoDAssets::CleanUpGame();
        GAttached = false;
        GKey.clear();
        GPid = 0;
    }

    void SetServing(bool Serving) { GServing = Serving; }
    bool Serving() { return GServing; }
    bool LastAttachReused() { return GReused; }
    double LastAttachSeconds() { return GSeconds; }
    int AttachCount() { return GCount; }
}
