#pragma once

#include <cstdint>
#include <memory>
#include <atomic>
#include <functional>

// We need the following WraithX classes
#include "ProcessReader.h"
#include "TextWriter.h"
#include "WraithModel.h"
#include "Image.h"
#include "WraithNameIndex.h"

// The Call of Duty asset type
#include "assets/CoDAssetType.h"
#include "packages/CoDPackageCache.h"
#include "exporters/CoDXConverter.h"
#include "packages/CoDCDNCache.h"
#include "packages/CoDCDNDownloader.h"

// Parasyte
#include "assets/Parasyte.h"

// Logger
#include <spdlog/async.h>
#include <spdlog/spdlog.h>
#include <spdlog/sinks/basic_file_sink.h>

// A list of supported Call of Duty games, or none for nothing loaded
enum class SupportedGames
{
    None,
    WorldAtWar,
    BlackOps,
    BlackOps2,
    BlackOps3,
    BlackOps4,
    BlackOpsCW,
    ModernWarfare,
    ModernWarfare2,
    ModernWarfare3,
    ModernWarfare4,
    ModernWarfare5,
    ModernWarfare6,
    QuantumSolace,
    ModernWarfareRemastered,
    ModernWarfare2Remastered,
    Ghosts,
    InfiniteWarfare,
    AdvancedWarfare,
    WorldWar2,
    Vanguard,
    Parasyte,
    // A Black Ops 4 map read from the install's files, the game not running (games/black_ops_4/offline)
    BlackOps4Offline,
};

// A list of supported game flags for Call of Duty
enum class SupportedGameFlags
{
    None,
    Files,
    SP,
    MP,
    ZM
};

// A set of FindGame() results
enum class FindGameResult
{
    Success,
    NoGamesRunning,
    FailedToLocateInfo,
    UnknownError
};

// A set of LoadFile() results
enum class LoadGameFileResult
{
    Success,
    InvalidFile,
    UnknownError
};

// A set of LoadGame() results
enum class LoadGameResult
{
    Success,
    NoAssetsFound,
    ProcessNotRunning,
    UnknownError
};

// A set of ExportAsset() results
enum class ExportGameResult
{
    Success,
    Placeholder,
    UnknownError
};

// Delegate for reading a ximage
typedef std::unique_ptr<XImageDDS>(*LoadXImageHandler)(const XImage_t& Image);
// Delegate for reading a string entry
typedef std::string(*LoadStringHandler)(uint64_t Index);

// Delegate callback for export progress
typedef void(*ExportProgressHandler)(void* Caller, uint32_t Progress);
typedef void(*ExportStatusHandler)(void* Caller, uint32_t AssetIndex);

// Represents a game process info
struct CoDGameProcess
{
    // The name of the process
    const char* ProcessName;
    // The game id of this process
    SupportedGames GameID;
    // The game flags of this process
    SupportedGameFlags GameFlags;

    CoDGameProcess(const char* Name, SupportedGames Game, SupportedGameFlags Flags)
    {
        // Set data
        ProcessName = Name;
        GameID = Game;
        GameFlags = Flags;
    }
};

// A class that handles reading assets from COD games
class CoDAssets
{
public:
    // -- Global variables

    // A list of game process info
    const static std::vector<CoDGameProcess> GameProcessInfo;

    // The running game instance, if any
    static std::unique_ptr<ProcessReader> GameInstance;
    // The asset log, if any
    static std::unique_ptr<TextWriter> XAssetLogWriter;
    // The main runtime log
    static std::shared_ptr<spdlog::logger> Log;
    // The running game ID, if any
    static SupportedGames GameID;
    // The running game flags, if any
    static SupportedGameFlags GameFlags;
    // The load game flags, if any
    static bool VerifiedHashes;

    // The game's loaded assets
    static std::unique_ptr<AssetPool> GameAssets;
    // The game's package cache, if any
    static std::unique_ptr<CoDPackageCache> GamePackageCache;
    // The game's package cache, if any
    static std::unique_ptr<CoDPackageCache> OnDemandCache;
    // The game's cdn downloader, if any
    static std::unique_ptr<CoDCDNDownloader> CDNDownloader;
    // The game's ximage read handler
    static LoadXImageHandler GameXImageHandler;
    // The game's string read handler
    static LoadStringHandler GameStringHandler;
    // The game's asset name database.
    static WraithNameIndex AssetNameCache;
    // The game's string database.
    static WraithNameIndex StringCache;

    // The directory where the game is stored.
    static std::string GameDirectory;

    // -- Global game information

    // A list of game offsets, varies per-game
    static std::vector<uint64_t> GameOffsetInfos;
    // A list of game pool sizes, varies per-game
    static std::vector<uint32_t> GamePoolSizes;

    // -- Loading and cleanup functions

    // Loads the game and finds assets if need be
    static FindGameResult BeginGameMode();
    // Loads the specified game file
    static LoadGameFileResult BeginGameFileMode(const std::string& FilePath);

    // Attempts to find one of the supported games (Process only, file support via LoadModtools())
    static FindGameResult FindGame();
    // Attempts to load assets from the loaded game
    static LoadGameResult LoadGame();
    // Attempts to load assets from the loaded game
    static LoadGameResult LoadGamePS();
    // Requests next XAsset
    static ps::XAsset64 ParasyteRequest(const uint64_t& AssetPointer);
    // Attempts to load assets from a file
    static LoadGameFileResult LoadFile(const std::string& FilePath);
    // Cleans up a game if attached
    static void CleanUpGame();

    // Logs XAsset on LoadGame
    static void LogXAsset(const std::string& Type, const std::string& Name);

    // -- Exporting functions

    // Occures to alert the dialog of progress
    static ExportProgressHandler OnExportProgress;
    // Occures to alert the dialog of an asset
    static ExportStatusHandler OnExportStatus;

    // A count of assets exported
    static std::atomic<uint32_t> ExportedAssetsCount;
    // A count of total assets to export
    static std::atomic<uint32_t> AssetsToExportCount;
    // Whether or not export can continue
    static std::atomic<bool> CanExportContinue;

    // Export all currently loaded game assets
    static void ExportAllAssets(void* Caller = NULL);
    // Export selected indicies only
    static void ExportSelection(const std::vector<uint32_t>& Indicies, void* Caller = NULL);
    // Exports exactly these assets. Each asset's AssetLoadedIndex is what
    // OnExportStatus reports back, so callers set it to their own row index.
    static void ExportAssetList(const std::vector<CoDAsset_t*>& Assets, void* Caller = NULL);

    // The latest export path
    static std::string LatestExportPath;
    // "Export for Black Ops 3" (export_bo3_ready): the drag-and-drop package the
    // last export made, empty when there is none. BuildingBo3Package is true
    // while the export waits for it.
    static std::string LatestBo3Package;
    static std::atomic<bool> BuildingBo3Package;
    // True only when native terrain export succeeded but source organization
    // or integrity sealing failed.
    static bool LatestTerrainFinalizationFailed;
    // Settings > Terrain (the window) has two choices, "tin" and "source" (setting terrainbo3mode), and a Black Ops III folder (bo3root).
    // The command line keeps its own terrain options: it sets TerrainCommandLine for its process (nothing is saved).
    static bool TerrainCommandLine;
    // What the last terrain export of the window made, in words for its status line, and the folder to open.
    static std::string LatestTerrainStatus;
    static std::string LatestTerrainPackage;

    // Returns the deterministic output directory used by ExportAsset.
    static std::string GetExportPath(const CoDAsset_t* Asset);

    // Runs a script from the tools folder beside the executable, e.g.
    // "cold_war/capture/organize_cw_placements.py". Returns the interpreter exit code,
    // or -1 when no interpreter or the script itself could not be found.
    // Post-processing of an already saved capture; it never touches the running game.
    // LogDirectory, when given, receives terrain_pipeline.log with the script's
    // stdout and stderr. Assertion-based auditors report their reason only there.
    static int RunCaptureScript(const std::string& ScriptName,
        const std::vector<std::string>& ScriptArguments,
        const std::string& LogDirectory = std::string());

    // The folder every export for the loaded game shares, e.g. "black_ops_cw".
    // Empty when the loaded game has no folder assigned.
    static std::string GameFolderName();
    // Root every export is written under: the "exportroot" setting when set,
    // otherwise exported_files beside the executable.
    static std::string ExportRoot();
    // <ExportRoot>\<game>\<Category>, for map-level exports that have no
    // CoDAsset_t to key off. Empty when GameFolderName() is empty.
    static std::string BuildMapExportPath(const std::string& Category);

    // Exports the game asset
    static ExportGameResult ExportAsset(const CoDAsset_t* Asset,
        void* ProgressCaller = nullptr, uint32_t ProgressStart = 0,
        uint32_t ProgressSpan = 100, bool TerrainSourceOnly = false);

    // Empty when the loaded game's requested terrain route is supported.
    // Check before reserving output folders or starting a capture.
    static std::string TerrainExportProblem(bool SourceOnly);
    static std::string DecalExportProblem(const CoDMaterial_t* Material);

    // Explicit per-call layout for Models from JSON; never changes saved settings.
    static ExportGameResult ExportJsonBatchModel(const CoDModel_t* Model, const std::string& Root);
    // Bake each saved CW spline placement and use the user's normal model formats.
    static bool ExportSplineModels(const std::string& Placements, const std::string& Controls,
        const std::string& Root, const std::function<void(uint32_t,const std::string&)>& Progress = {});

    // Gets a model asset for previewing
    static std::unique_ptr<WraithModel> GetModelForPreview(const CoDModel_t* Model);

    // Shared reader routes used by the on-demand viewer, before translation or
    // export. The caller owns the game-data lock for the complete read.
    static std::unique_ptr<XModel_t> LoadModelForPreview(const CoDModel_t* Model);
    static std::unique_ptr<XImageDDS> LoadImageForPreview(const CoDImage_t* Image);

    // A preview worker preserves source colors without changing export settings
    // or another thread's reader behavior. The scoped preview builder restores it.
    static thread_local bool PreviewVertexColors;
    static bool LoadVertexColors();

    // Gets an asset hash. If one is not found, a default value is used.
    static std::string GetHashedName(const std::string& type, const uint64_t hash);
    // The hash Greyhound keys a material image semantic by ("colorMap", "normalMap", ...), 0 when the name is not known
    static uint32_t SemanticHash(const std::string& Name);
    // Gets a string hash. If one is not found, a default value is used.
    static std::string GetHashedString(const std::string& type, const uint64_t hash);
private:
    // -- Game utility functions, internal

    // Attempt to locate the loaded game's offset info
    static bool LocateGameInfo();

    // Safely clean up the package cache if need be
    static void CleanupPackageCache();

    // Game generics, load generic assets of types

    // Loads a generic XAnim
    static std::unique_ptr<XAnim_t> LoadGenericAnimAsset(const CoDAnim_t* Anim);
    // Loads a generic XModel
    static std::unique_ptr<XModel_t> LoadGenericModelAsset(const CoDModel_t* Model);

    // -- Game export utility functions, internal

    // Builds the export path for the asset
    static std::string BuildExportPath(const CoDAsset_t* Asset);

    // Determines whether we should continue with exporting this anim based off if it exists
    static bool ShouldExportAnim(std::string ExportPath);
    // Determines whether we should continue with exporting this model based off if it exists
    static bool ShouldExportModel(std::string ExportPath);

    // Exports a game animation asset
    static ExportGameResult ExportAnimationAsset(const CoDAnim_t* Animation, const std::string& ExportPath);
    // Exports a game model asset
    static ExportGameResult ExportModelAsset(const CoDModel_t* Model, const std::string& ExportPath, const std::string& ImagesPath, const std::string& ImageRelativePath, const std::string& ImageExtension, const std::string& BatchRoot = std::string(), const std::function<void(WraithModel&)>& Transform = {}, bool BatchImages = true);
    // Exports a game image asset
    static ExportGameResult ExportImageAsset(const CoDImage_t* Image, const std::string& ExportPath, const std::string& ImageExtension);
    // Exports a game sound asset
    static ExportGameResult ExportSoundAsset(const CoDSound_t* Sound, const std::string& ExportPath, const std::string& SoundExtension);
    // Exports a game rawfile asset
    static ExportGameResult ExportRawfileAsset(const CoDRawFile_t* Rawfile, const std::string& ExportPath);
    // Exports an opaque TerrainGfx header and research metadata
    static ExportGameResult ExportTerrainAsset(const CoDTerrain_t* Terrain, const std::string& ExportPath,
        const std::function<void(uint32_t)>& ReportProgress);
    static ExportGameResult ExportBakedTerrain(const CoDTerrain_t* Terrain, const std::string& ExportPath,
        const std::function<void(uint32_t)>& ReportProgress);
    // Cold War terrain as a Black Ops 3 package by the TIN method (the cold-war-bo3-materials plugin makes it).
    static ExportGameResult ExportTinTerrain(const std::string& ExportPath, const std::string& AssetName,
        const std::function<void(uint32_t)>& ReportProgress);
    // Exports a game rawfile asset
    static ExportGameResult ExportMaterialAsset(const CoDMaterial_t* Material, const std::string& ExportPath, const std::string& ImagesPath, const std::string& ImageRelativePath, const std::string& ImageExtension);
    static ExportGameResult ExportDecalAsset(const CoDMaterial_t* Material, const std::string& ExportPath);

public:
    // Exports material semantic/image names and readable settings. Terrain
    // dependency exporters use this for material pointers that are not exposed
    // through the normal asset-list selection path (for example decals).
    static void ExportMaterialImageNames(const XMaterial_t& Material, const std::string& ExportPath);
    // Exports images from a specific game material
    static void ExportMaterialImages(const XMaterial_t& Material, const std::string& ImagesPath, const std::string& ImageExtension, ImageFormat ImageFormatType, const std::string& ReportsPath = std::string(), bool ModelImages = false);
private:

    // Export a WraithModel to the various formats specified in settings
    static void ExportWraithModel(const std::unique_ptr<WraithModel>& Model, const std::string& ExportPath, bool CastOnly = false);

    // Exports the asset in the list provided, in async
    static void ExportSelectedAssets(void* Caller, const std::unique_ptr<std::vector<CoDAsset_t*>>& Assets);

    // A locking mutex for proper async operations
    static std::mutex CodMutex;
};
