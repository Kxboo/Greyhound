#pragma once

#include <functional>
#include <memory>
#include <string>
#include "json.hpp"
#include "assets/CoDAssetType.h"
#include "WraithModel.h"

// Black Ops 4 without the game running: a map is read straight from the install's storage (Data\, Battle.net's CASC)
// by bo4_reader.dll, and its static models are listed, previewed and exported like the assets of a running game.
//
// The reader is loaded into Greyhound on first use. It opens the install read-only and writes nothing to it.
// While a map is loaded CoDAssets::GameID is SupportedGames::BlackOps4Offline and CoDAssets::GameInstance is attached
// to Greyhound itself, so code that reads "game memory" for these assets reads the records this class keeps.
class BO4Offline
{
public:
    // Full path of bo4_reader.dll, or empty: BO4_READER_DLL, tools\black_ops_4\offline, the bo4-offline-export plugin.
    static std::string ReaderPath();
    // The Black Ops 4 folder (the one holding .build.info and Data\): the bo4offlineinstall setting, else found.
    static std::string Install();
    static bool IsInstall(const std::string& Folder);

    // {"ok", "install", "reader", "message", "maps": {"zm": [...], "mp": [...], "wz": [...]}, "names": {zone: title}}
    static nlohmann::json Maps();

    // Reads one map and fills CoDAssets::GameAssets with its static models. About a minute. Throws with a sentence
    // for the user on failure.
    static void Load(const std::string& Map);
    // Releases the map (called from CoDAssets::CleanUpGame).
    static void Unload();
    static bool Active();
    static const std::string& Map();
    // What the last Load opened: {"map", "title", "seconds", "models", "placements", "zones": [{"zone", "why"}]}
    static nlohmann::json Summary();

    static std::unique_ptr<XModel_t> ReadXModel(const CoDModel_t* Model);
    static std::unique_ptr<WraithModel> Translate(const std::unique_ptr<XModel_t>& Model, uint32_t LodIndex, bool JustBones);
    static std::unique_ptr<XImageDDS> LoadXImage(const XImage_t& Image);
    static std::string LoadStringEntry(uint64_t Index);

    // static_models.json + placement_report.json in the layout of the live Black Ops 4 placement export.
    static std::string ExportModelPlacements(const std::string& Directory, const std::function<void(uint32_t)>& Progress);
    // The model name hash kept at a model asset's AssetPointer (60 bits, as Greyhound names hashed BO4 assets).
    static uint64_t ModelHash(const CoDAsset_t* Asset);
};
