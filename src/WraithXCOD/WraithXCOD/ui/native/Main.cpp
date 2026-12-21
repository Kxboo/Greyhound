#include <conio.h>
#include <io.h>
#include <fcntl.h>
#include <share.h>
#include <sys/stat.h>
#include <iostream>
#include <cstdarg>
#include <vector>
#include <stdio.h>
#include <memory>
#include <chrono>
#include <map>
#include <fstream>
#include <string>
#include <spdlog/async.h>
#include <spdlog/spdlog.h>
#include <spdlog/sinks/basic_file_sink.h>

// Wraith application and api (Must be included before additional includes)
#include "WraithApp.h"
#include "WraithWindow.h"
#include "WraithTheme.h"
#include "WraithX.h"
#include "Instance.h"
#include "WraithUpdate.h"

#include "ui/native/MainWindow.h"
#include "ui/native/UiHost.h"

// The resource file
#include "resource.h"

// Settings manager
#include "SettingsManager.h"
#include "cli/AssetCli.h"
#include "cli/PluginHost.h"
#include "exporters/CWMaterialExport.h"
#include "assets/CoDAssets.h"
#include "games/cold_war/reader/GameBlackOpsCW.h"
#include "games/black_ops_4/reader/GameBlackOps4.h"
#include "exporters/ExportRun.h"
#include "FileSystems.h"
#include "json.hpp"
#include <set>

// Debug Helper
#include <dbghelp.h>
#pragma comment(lib, "dbghelp.lib")

// Allow modern GUI controls
#pragma comment(linker,"/manifestdependency:\"type='win32' name='Microsoft.Windows.Common-Controls' version='6.0.0.0' processorArchitecture='*' publicKeyToken='6595b64144ccf1df' language='*'\"")
// The WraithX App Instance
WraithApp WraithAppInstance;

// Handler for loading theme icons from resources
HICON LoadIconResource(WraithIconAssets AssetID)
{
    // Check the ID, if we have it, we can load it
    switch (AssetID)
    {
    case WraithIconAssets::ApplicationIcon:
        // Load the application icon
        return LoadIcon(GetModuleHandle(NULL), MAKEINTRESOURCE(IDI_MAINICON));
    case WraithIconAssets::ApplicationIconLarge:
        // Load the application icon large
        return (HICON)::LoadImage(GetModuleHandle(NULL), MAKEINTRESOURCE(IDI_MAINICON), IMAGE_ICON, 64, 64, LR_SHARED);
    case WraithIconAssets::CheckboxCheckedIcon:
        // Load the checkbox checked icon
        return LoadIcon(GetModuleHandle(NULL), MAKEINTRESOURCE(IDI_CHECKMARK));
    }
    // Failed
    return NULL;
}

// Handler for loading theme images from resources
Gdiplus::Bitmap* LoadImageResource(WraithImageAssets AssetID)
{
    // Check the ID, if we have it, we can load it
    CPngImage Image;
    // Temporary buffer for result
    CBitmap Result;

    // Check ID
    switch (AssetID)
    {
    case WraithImageAssets::SettingsNormalIcon:
        // Parse and load a PNG
        Image.Load(IDB_SETTINGSNORMAL, AfxGetInstanceHandle());
        // Converts the PNG object to a BITMAP
        Result.Attach(Image.Detach());
        // Return a GDI+ object
        return Gdiplus::Bitmap::FromHBITMAP((HBITMAP)Result, NULL);
    case WraithImageAssets::SettingsSelectedIcon:
        // Parse and load a PNG
        Image.Load(IDB_SETTINGSSELECT, AfxGetInstanceHandle());
        // Converts the PNG object to a BITMAP
        Result.Attach(Image.Detach());
        // Return a GDI+ object
        return Gdiplus::Bitmap::FromHBITMAP((HBITMAP)Result, NULL);
    case WraithImageAssets::SettingsHoverIcon:
        // Parse and load a PNG
        Image.Load(IDB_SETTINGSHOVER, AfxGetInstanceHandle());
        // Converts the PNG object to a BITMAP
        Result.Attach(Image.Detach());
        // Return a GDI+ object
        return Gdiplus::Bitmap::FromHBITMAP((HBITMAP)Result, NULL);
    }
    // Failed
    return nullptr;
}

// Cleanup old patch files before launch...
static void CleanupFilesystem()
{
    // Attempt to clean up the existing old files and folders
    auto CurrentPath = FileSystems::GetApplicationPath();

    // Attempt to delete the file
    FileSystems::DeleteFile(FileSystems::CombinePath(CurrentPath, "exhalelib.dll"));
    FileSystems::DeleteFile(FileSystems::CombinePath(CurrentPath, "latest_log.txt"));
    FileSystems::DeleteFile(FileSystems::CombinePath(CurrentPath, "settings.dat"));
    FileSystems::DeleteFile(FileSystems::CombinePath(CurrentPath, "Wraith.exe"));

    // Attempt to delete old cache
    FileSystems::DeleteDirectory(FileSystems::CombinePath(CurrentPath, "data"));
    // Attempt to delete old update cache
    FileSystems::DeleteDirectory(FileSystems::CombinePath(CurrentPath, "Temp"));
}

// a headless run (serve, assets, superterrain, placements, plugin): no one is watching it, so a crash must not wait on a dialog
// box (the caller would hang until someone clicks OK); the dump is still written and the caller sees the process end
static bool g_Headless = false;

LONG WINAPI MyUnhandledExceptionFilter(EXCEPTION_POINTERS* ExceptionInfo)
{
    if (!g_Headless) MessageBoxA(NULL, "Greyhound has encountered a fatal error and must close.\n\nA dump file will be written to where Greyhound's exe is located, please provide this and as much information as you can when reporting this crash.", "Greyhound", MB_OK | MB_ICONERROR);
    
    HANDLE hFile = CreateFile(
        L"crash_dump.dmp",
        GENERIC_READ | GENERIC_WRITE,
        FILE_SHARE_DELETE | FILE_SHARE_READ | FILE_SHARE_WRITE,
        NULL,
        CREATE_ALWAYS,
        FILE_ATTRIBUTE_NORMAL,
        NULL
    );
    MINIDUMP_EXCEPTION_INFORMATION mei{};
    mei.ThreadId = GetCurrentThreadId();
    mei.ClientPointers = TRUE;
    mei.ExceptionPointers = ExceptionInfo;
    MiniDumpWriteDump(
        GetCurrentProcess(),
        GetCurrentProcessId(),
        hFile,
        MiniDumpWithFullMemory,
        &mei,
        NULL,
        NULL);

    return EXCEPTION_EXECUTE_HANDLER;
}

// ---------------------------------------------------------------------------
// Headless SuperTerrain research export.
//
//     Greyhound.exe superterrain --list
//     Greyhound.exe superterrain --name <substring>
//     Greyhound.exe superterrain --all
//
// Attaches to the running game exactly like the GUI does, exports the matching
// TerrainGfx assets through the same CoDAssets::ExportAsset path, and exits.
// Progress goes to the attached console and to superterrain_cli.log beside the
// exe, because a Windows-subsystem process cannot rely on inherited stdout.
// ---------------------------------------------------------------------------
namespace
{
    FILE* CliLogFile = nullptr;

    void CliPrint(const char* Format, ...)
    {
        char Buffer[2048]{};
        va_list Arguments;
        va_start(Arguments, Format);
        vsnprintf(Buffer, sizeof(Buffer), Format, Arguments);
        va_end(Arguments);

        printf("%s\n", Buffer);
        fflush(stdout);

        if (CliLogFile != nullptr)
        {
            fprintf(CliLogFile, "%s\n", Buffer);
            fflush(CliLogFile);
        }
    }

    const char* FindGameResultText(FindGameResult Result)
    {
        switch (Result)
        {
        case FindGameResult::Success: return "success";
        case FindGameResult::NoGamesRunning: return "no supported game is running";
        case FindGameResult::FailedToLocateInfo: return "found the process but not its asset pools";
        default: return "unknown error";
        }
    }

    int RunSuperTerrainCli(int argc, char** argv)
    {
        if (AttachConsole(ATTACH_PARENT_PROCESS) == FALSE)
            AllocConsole();
        FILE* Redirected = nullptr;
        freopen_s(&Redirected, "CONOUT$", "w", stdout);

        auto LogPath = FileSystems::CombinePath(
            FileSystems::GetApplicationPath(), "superterrain_cli.log");
        fopen_s(&CliLogFile, LogPath.c_str(), "w");

        const bool Placements = strcmp(argv[1], "placements") == 0;
        std::string Match;
        bool ListOnly = false;
        bool ListPools = false;
        uint32_t PoolLimit = 0xDC;
        std::vector<uint32_t> DumpPools;
        bool SweepPools = false;
        std::vector<uint64_t> PeekAddresses;
        uint32_t PeekBytes = 512;
        uint32_t DumpLimit = 4096;          // --dump-limit: asset records per --dump-pool (2026-11-30: vehicle assemblies were past the first 4096)
        bool ExportAll = false;

        for (int i = 2; i < argc; i++)
        {
            if (strcmp(argv[i], "--name-db") == 0 && i+1<argc) {
                const std::string Provider=argv[++i];
                if (Provider!="bundled" && Provider!="echo000") { CliPrint("--name-db expects bundled or echo000"); return 1; }
                SettingsManager::SetSetting("bo4namedatabase",Provider);
            }
            else if (strcmp(argv[i], "--list") == 0)
                ListOnly = true;
            else if (strcmp(argv[i], "--non-static") == 0)
                SettingsManager::SetSetting("cwnonstaticplacements", "true");
            else if (strcmp(argv[i], "--static-only") == 0)
                SettingsManager::SetSetting("cwnonstaticplacements", "false");
            else if (Placements && strcmp(argv[i], "--organize") == 0) {
                SettingsManager::SetSetting("cworganizeplacements", "true");
                SettingsManager::SetSetting("cwnonstaticplacements", "true");
            }
            else if (Placements && strcmp(argv[i], "--verify") == 0) {
                SettingsManager::SetSetting("cwverifyplacements", "true");
                SettingsManager::SetSetting("cwnonstaticplacements", "true");
            }
            else if (strcmp(argv[i], "--list-pools") == 0)
                ListPools = true;
            else if (strcmp(argv[i], "--pool-limit") == 0 && i + 1 < argc)
                PoolLimit = (uint32_t)strtoul(argv[++i], nullptr, 0);
            else if (strcmp(argv[i], "--peek") == 0 && i + 1 < argc)
                PeekAddresses.push_back(strtoull(argv[++i], nullptr, 0));
            else if (strcmp(argv[i], "--peek-bytes") == 0 && i + 1 < argc)
                PeekBytes = (uint32_t)strtoul(argv[++i], nullptr, 0);
            else if (strcmp(argv[i], "--dump-limit") == 0 && i + 1 < argc)
                DumpLimit = (uint32_t)strtoul(argv[++i], nullptr, 0);
            else if (strcmp(argv[i], "--sweep-pools") == 0)
                SweepPools = true;
            else if (strcmp(argv[i], "--dump-pool") == 0 && i + 1 < argc)
                DumpPools.push_back((uint32_t)strtoul(argv[++i], nullptr, 0));
            else if (strcmp(argv[i], "--all") == 0)
                ExportAll = true;
            else if (strcmp(argv[i], "--name") == 0 && i + 1 < argc)
                Match = argv[++i];
            else if (strcmp(argv[i], "--export-root") == 0 && i + 1 < argc) {
                const std::string Root = argv[++i];
                if (Root.size() < 3 || Root[1] != ':' || (Root[2] != '\\' && Root[2] != '/')) {
                    CliPrint("--export-root expects a full path such as D:\\exports");
                    return 1;
                }
                SettingsManager::SetSetting("exportroot", Root);
            }
            else
            {
                CliPrint("unrecognised argument '%s'", argv[i]);
                return 1;
            }
        }

        // There is one terrain export mode: a complete source capture.
        CliPrint(Placements ? "mode: static model placements" : "mode: full source data only; reconstruction is external");

        if (PoolLimit > 0xDC || PeekBytes == 0 || PeekBytes > 16u * 1024u * 1024u ||
            std::any_of(DumpPools.begin(), DumpPools.end(), [](uint32_t P) { return P > 0xDC; }))
        {
            CliPrint("Research bounds: pools 0..0xDC; peeks 1..16777216 bytes.");
            return 1;
        }
        CliPrint("attaching to the game...");
        const auto Found = CliGame::Attach();
        if (Found != FindGameResult::Success)
        {
            CliPrint("attach failed: %s", FindGameResultText(Found));
            return 2;
        }

        if (CoDAssets::GameID==SupportedGames::BlackOps4)
            CliPrint("BO4 name database: %s (%zu names)",GameBlackOps4::ActiveNameDatabase.c_str(),GameBlackOps4::AssetNameCache.NameDatabase.size());
        if (CoDAssets::GameID==SupportedGames::BlackOpsCW)
            CliPrint("CW name database: %s (%zu names)",GameBlackOpsCW::ActiveNameDatabase.c_str(),GameBlackOpsCW::AssetNameCache.NameDatabase.size());
        if (Placements)
        {
            const auto Directory=ExportRun::Reserve("placements","run");
            if (Directory.empty()) { CliGame::Release(); return 4; }
            std::string Status;
            try {
                const auto Progress=[](uint32_t) {};
                Status=CoDAssets::GameID==SupportedGames::BlackOps4
                    ? GameBlackOps4::ExportModelPlacements(Directory,Progress)
                    : GameBlackOpsCW::ExportModelPlacements(Directory,Progress);
            } catch (const std::exception& E) { Status=std::string("Placement export failed: ")+E.what(); }
            CliPrint("%s",Status.c_str()); CliPrint("output: %s",Directory.c_str());
            const bool Okay=Status.find("Complete")==0 || Status.find("Static export: ")==0;
            CliGame::Release(); return Okay ? 0 : 4;
        }

        std::vector<CoDAsset_t*> Terrains;
        if (CoDAssets::GameAssets != nullptr)
        {
            for (auto& Asset : CoDAssets::GameAssets->LoadedAssets)
            {
                if (Asset != nullptr && Asset->AssetType == WraithAssetType::Terrain)
                    Terrains.push_back(Asset);
            }
        }

        CliPrint("attached; %zu loaded assets, %zu terraingfx",
            CoDAssets::GameAssets != nullptr ? CoDAssets::GameAssets->LoadedAssets.size() : 0,
            Terrains.size());
        for (size_t i = 0; i < Terrains.size(); i++)
            CliPrint("  [%zu] %s", i, Terrains[i]->AssetName.c_str());

        std::string ResearchPath;
        nlohmann::json ResearchSession;
        const auto SaveResearchSession = [&]() {
            std::ofstream Out(FileSystems::CombinePath(ResearchPath, "session.json"), std::ios::binary);
            Out << ResearchSession.dump(2);
            return Out.good();
        };
        if (!PeekAddresses.empty() || SweepPools || !DumpPools.empty() || ListPools)
        {
            if (CoDAssets::GameID != SupportedGames::BlackOpsCW)
            {
                CliPrint("These memory research commands support Black Ops Cold War only.");
                CliGame::Release(); return 2;
            }
            auto Root = FileSystems::CombinePath(CoDAssets::ExportRoot(), "_research_sessions");
            FileSystems::CreateDirectory(Root);
            SYSTEMTIME T{}; GetSystemTime(&T);
            ResearchPath = FileSystems::CombinePath(Root, Strings::Format(
                "%04u%02u%02uT%02u%02u%02u_%03uZ_%lu_%llu", T.wYear, T.wMonth,
                T.wDay, T.wHour, T.wMinute, T.wSecond, T.wMilliseconds, GetCurrentProcessId(), GetTickCount64()));
            if (!CreateDirectoryA(ResearchPath.c_str(), nullptr))
            {
                CliPrint("Cannot create a NEW research session.");
                CliGame::Release(); return 4;
            }
            ResearchSession = {{"schema", "superterrain-memory-session-v1"}, {"read_only", true},
                {"process_id", GetProcessId(CoDAssets::GameInstance->GetCurrentProcess())},
                {"module_base", Strings::Format("0x%llX", CoDAssets::GameInstance->GetMainModuleAddress())},
                {"process_path", CoDAssets::GameInstance->GetProcessPath()}, {"results", nlohmann::json::array()},
                {"scope", "bounded diagnostic reads; legacy pool sweeps are prefixes, not complete captures"}};
            SaveResearchSession();
            CliPrint("research session -> %s", ResearchPath.c_str());
        }
        if (!PeekAddresses.empty())
        {
            bool AllOk = true;
            std::set<uint64_t> Seen;
            for (const uint64_t Address : PeekAddresses)
            {
                if (!Seen.insert(Address).second) continue;
                const std::string Path = FileSystems::CombinePath(
                    ResearchPath,
                    Strings::Format("peek_%011llX.bin", Address));
                const bool Ok = GameBlackOpsCW::PeekMemory(Address, PeekBytes, Path);
                AllOk = AllOk && Ok;
                ResearchSession["results"].push_back({{"address", Strings::Format("0x%llX", Address)},
                    {"requested_bytes", PeekBytes}, {"file", Path}, {"complete", Ok}});
                // The first qword of an asset header is its name hash, and the
                // in-process dictionary covers far more names than any sampled
                // dump, so resolve it here rather than offline.
                const std::string Name = Ok
                    ? GameBlackOpsCW::ResolveNameHash(Address) : std::string();
                CliPrint("  peek 0x%llX -> %s %s", Address,
                    Ok ? Path.c_str() : "unreadable", Name.c_str());
            }
            AllOk = SaveResearchSession() && AllOk;
            CliGame::Release();
            return AllOk ? 0 : 4;
        }

        if (SweepPools)
        {
            const std::string Sweep = GameBlackOpsCW::DumpAllPools(
                PoolLimit, ResearchPath);
            const std::string Path = FileSystems::CombinePath(
                ResearchPath, "pool_sweep.txt");
            std::ofstream Out(Path, std::ios::binary | std::ios::trunc);
            Out << Sweep;
            Out.close();
            ResearchSession["results"].push_back({{"operation", "sweep_pools"}, {"pool_limit", PoolLimit},
                {"file", Path}, {"report_written", Out.good()}, {"complete_pool_contents", false}});
            const bool Ok = SaveResearchSession() && Out.good();
            CliPrint("swept pools -> %s", Path.c_str());
            CliGame::Release();
            return Ok ? 0 : 4;
        }

        if (!DumpPools.empty())
        {
            bool AllOk = true;
            std::set<uint32_t> Seen;
            for (const uint32_t PoolIndex : DumpPools)
            {
                if (!Seen.insert(PoolIndex).second) continue;
                const std::string DumpPath = FileSystems::CombinePath(
                    ResearchPath,
                    Strings::Format("pool_%03X.bin", PoolIndex));
                const bool Ok = GameBlackOpsCW::DumpAssetPool(
                    PoolIndex, DumpPath, DumpLimit);
                AllOk = AllOk && Ok;
                ResearchSession["results"].push_back({{"operation", "dump_pool"}, {"pool", PoolIndex},
                    {"file", DumpPath}, {"legacy_header_limit", DumpLimit}, {"export_call_succeeded", Ok}});
                CliPrint("  pool 0x%X -> %s", PoolIndex,
                    Ok ? DumpPath.c_str() : "unavailable");
                const std::string Arrays = GameBlackOpsCW::DumpAssetArrays(
                    PoolIndex, ResearchPath);
                if (!Arrays.empty())
                    CliPrint("%s", Arrays.c_str());
            }
            AllOk = SaveResearchSession() && AllOk;
            CliGame::Release();
            return AllOk ? 0 : 4;
        }

        if (ListPools)
        {
            // Decals are composited over the terrain layers and carry the road
            // markings, but they are not part of the TerrainGfx asset and their
            // pool index is unknown.  Dump the whole pool directory so the
            // candidate pools can be identified by shape and name hash.
            const std::string Report =
                GameBlackOpsCW::DescribeAssetPools(PoolLimit);
            const std::string ReportPath = FileSystems::CombinePath(
                ResearchPath, "asset_pools.csv");
            std::ofstream Output(ReportPath, std::ios::binary | std::ios::trunc);
            Output << Report;
            Output.close();
            ResearchSession["results"].push_back({{"operation", "list_pools"}, {"pool_limit", PoolLimit},
                {"file", ReportPath}, {"report_written", Output.good()}});
            const bool Ok = SaveResearchSession() && Output.good();
            CliPrint("%s", Report.c_str());
            CliPrint("wrote %s", ReportPath.c_str());
            CliGame::Release();
            return Ok ? 0 : 4;
        }

        if (ListOnly)
        {
            CliGame::Release();
            return Terrains.empty() ? 3 : 0;
        }

        std::vector<CoDAsset_t*> Selected;
        for (auto& Terrain : Terrains)
        {
            if (ExportAll || (!Match.empty() && Terrain->AssetName.find(Match) != std::string::npos))
                Selected.push_back(Terrain);
        }

        if (Selected.empty())
        {
            CliPrint("nothing selected; pass --all or --name <substring>");
            CliGame::Release();
            return 3;
        }

        int Failures = 0;
        bool TerrainFinalizationFailed = false;
        for (auto& Asset : Selected)
        {
            CliPrint("exporting %s ...", Asset->AssetName.c_str());
            const auto Started = std::chrono::steady_clock::now();
            const auto Result = CoDAssets::ExportAsset(Asset, nullptr, 0, 100, true);
            const auto Seconds = std::chrono::duration_cast<std::chrono::seconds>(
                std::chrono::steady_clock::now() - Started).count();

            if (Result == ExportGameResult::Success)
            {
                CliPrint("  exported in %llds -> %s",
                    static_cast<long long>(Seconds), CoDAssets::LatestExportPath.c_str());
                CliPrint("  source capture organized and sealed");
            }
            else
            {
                Failures++;
                if (CoDAssets::LatestTerrainFinalizationFailed)
                    TerrainFinalizationFailed = true;
                CliPrint("  failed after %llds (%s)", static_cast<long long>(Seconds),
                    Result == ExportGameResult::Placeholder ? "placeholder" : "error");
            }
        }

        CliGame::Release();
        CliPrint("done; %d terrain exports failed", Failures);
        if (TerrainFinalizationFailed)
            return 5;
        return Failures == 0 ? 0 : 4;
    }
}

// Main entry point of app
#ifdef _DEBUG
int main(int argc, char** argv)
#else
int APIENTRY WinMain(_In_ HINSTANCE hInstance, _In_opt_ HINSTANCE hPrevInstance, _In_ LPSTR lpCmdLine, _In_ int nCmdShow)
#endif
{
    // Assign filter before anything
    SetUnhandledExceptionFilter(MyUnhandledExceptionFilter);

    // Hook theme callbacks
    WraithTheme::OnLoadIconResource = LoadIconResource;
    WraithTheme::OnLoadImageResource = LoadImageResource;

    // Create Logger
    CoDAssets::Log = spdlog::basic_logger_mt<spdlog::async_factory>("HoundLogger", FileSystems::CombinePath(FileSystems::GetApplicationPath(), "TheHoundsLog.txt"));
    spdlog::flush_every(std::chrono::seconds(3));

    // Start the instance (We must provide the main window title, never include versions from now on)
    // auto CanContinue = Instance::BeginSingleInstance("Greyhound");

    // Only resume if we can
    // if (CanContinue)
    {
#ifndef _DEBUG
        int argc = __argc;
        char** argv = __argv;
#endif
        if (argc > 1)
            for (const char* Headless : { "serve", "assets", "superterrain", "placements", "plugin" })
                if (strcmp(argv[1], Headless) == 0) g_Headless = true;
        // `Greyhound.exe plugin bo3-package FOLDER [FOLDER ...] [--images FOLDER]`: the hand-off the window's "Export for Black Ops 3"
        // switch uses, for folders that were exported earlier. Waits for the cold-war-bo3-materials plugin and prints where the
        // drag-and-drop package is. No game attach, no window.
        if (argc > 3 && strcmp(argv[1], "plugin") == 0 && strcmp(argv[2], "bo3-package") == 0)
        {
            std::vector<std::string> Folders, ImageRoots;
            for (int I = 3; I < argc; ++I)
            {
                if (strcmp(argv[I], "--images") == 0 && I + 1 < argc) { ImageRoots.push_back(argv[++I]); continue; }
                Folders.push_back(argv[I]);
            }
            std::string Package;
            const auto Problem = CWMaterialExport::Run(Folders, ImageRoots, false, &Package);
            PluginHost::Say(nlohmann::json{ {"schema", "greyhound-bo3-package-v1"}, {"package", Package}, {"problem", Problem} }.dump());
            return Package.empty() ? 1 : 0;
        }
        // Plugin host: `Greyhound.exe plugin list|info|check|run|path`. No game attach, no window.
        if (argc > 1 && strcmp(argv[1], "plugin") == 0)
            return PluginHost::RunCli(argc, argv);
        const bool HeadlessCommand = argc > 1 &&
            (strcmp(argv[1], "superterrain") == 0 || strcmp(argv[1], "assets") == 0 || strcmp(argv[1], "placements") == 0);
        const std::map<std::string, std::string> DefaultSettings = {
            { "exportimg", "PNG" },
            { "exportsnd", "WAV" },
            { "keepsndpath", "true" },
            { "skipblankaudio", "false" },
            { "usesabindexbo4", "false" },
            { "sortbydetails", "false" },
            { "createxassetlog", "false" },
            { "exportmodelimg", "true" },
            { "exportalllods", "true" },
            { "exporthitbox", "false" },
            { "exportvtxcolor", "true" },
            { "exportimgnames", "true"},
            { "mdlmtlfolders", "true"},
            { "skipprevmodel", "true"},
            { "skipprevimg", "true"},
            { "skipprevsound", "true"},
            { "skipprevanim", "true"},
            { "export_ma", "false" },
            { "export_obj", "false" },
            { "export_xna", "false" },
            { "export_smd", "false" },
            { "export_xmexport", "false" },
            { "export_xmbin", "false" },
            { "export_seanim", "true" },
            { "export_semodel", "true" },
            { "export_castanim", "false" },
            { "export_castmdl", "false" },
            // { "export_fbx", "false" },
            { "export_gltf", "false" },
            { "export_glb", "false" },
            { "export_directxanim", "false" },
            { "directxanim_ver", "17" },
            { "global_images", "false" },
            { "patchnormals", "true" },
            { "patchcolor", "true" },
            { "showxanim", "true" },
            { "showxmodel", "true" },
            { "showximage", "false" },
            { "showefx", "false" },
            { "showxrawfiles", "false" },
            { "showxsounds", "false" },
            { "showxmtl", "false" },
            { "showxdecals", "false" },
            { "decalplacements", "false" },
            { "exportgdt_bo3", "true" },
            { "export_bo3_ready", "false" },
            { "bo3_ready_restore", "" },
            { "exportgdt_waw", "false" },
            { "cleargdt_exit", "true" },
            { "overwrite_gdt", "true" },
            { "cdn_downloader", "true" },
            { "match_game_lod_index", "false" },
            { "remove_mdl_basename", "false" }
        };
        // `Greyhound.exe serve`: one process for many headless commands. Each line on stdin is a JSON request
        //     {"argv": ["assets", "list", ...], "stdout": "<file>", "stderr": "<file>"}      or      {"quit": true}
        // The command runs exactly as `Greyhound.exe <argv...>` would (settings reset to the headless defaults first), its output
        // goes to the two files, and one JSON line answers on stdout: {"exit": N, "ms": T, "reused": bool}.
        // The game attach, the name database and the asset list are KEPT between commands (CliGame in AssetCli.h): that is
        // what every separate call paid (~30 s). A changed load setting or a game that is gone makes a new attach.
        if (argc > 1 && strcmp(argv[1], "serve") == 0)
        {
            const auto ResetSettings = [&]()
            {
                SettingsManager::LoadTransientSettings(DefaultSettings);
                const auto SavedExportRoot = SettingsManager::ReadSavedSetting("greyhound", "exportroot");
                if (!SavedExportRoot.empty())
                    SettingsManager::SetSetting("exportroot", SavedExportRoot);
                CoDAssets::VerifiedHashes = false;
            };
            ResetSettings();
            if (!WraithX::InitializeAPI(true))
            {
                printf("{\"serve\": \"failed\", \"why\": \"initializing Greyhound\"}\n");
                fflush(stdout);
                return 1;
            }
            CliGame::SetServing(true);
            _setmode(_fileno(stdin), _O_BINARY);
            const int Out0 = _dup(_fileno(stdout)), Err0 = _dup(_fileno(stderr));          // the answer channel, kept aside
            const auto Answer = [&](const nlohmann::json& J)
            {
                const auto Text = J.dump() + "\n";
                _write(Out0, Text.data(), (unsigned)Text.size());
            };
            Answer({ {"serve", "ready"}, {"pid", (uint32_t)GetCurrentProcessId()} });
            std::string Line;
            while (std::getline(std::cin, Line))
            {
                while (!Line.empty() && (Line.back() == '\r' || Line.back() == '\n')) Line.pop_back();
                if (Line.empty()) continue;
                nlohmann::json Req;
                try { Req = nlohmann::json::parse(Line); }
                catch (...) { Answer({ {"exit", 1}, {"error", "the request is not JSON"} }); continue; }
                if (Req.value("quit", false)) break;
                std::vector<std::string> Args = { "Greyhound.exe" };
                for (const auto& A : Req.value("argv", nlohmann::json::array())) Args.push_back(A.get<std::string>());
                std::vector<char*> Argv;
                for (auto& A : Args) Argv.push_back(A.data());
                Argv.push_back(nullptr);
                const auto OutPath = Req.value("stdout", std::string()), ErrPath = Req.value("stderr", std::string());
                int FOut = -1, FErr = -1;
                _sopen_s(&FOut, OutPath.c_str(), _O_WRONLY | _O_CREAT | _O_TRUNC | _O_BINARY, _SH_DENYNO, _S_IREAD | _S_IWRITE);
                _sopen_s(&FErr, ErrPath.c_str(), _O_WRONLY | _O_CREAT | _O_TRUNC | _O_BINARY, _SH_DENYNO, _S_IREAD | _S_IWRITE);
                if (FOut < 0 || FErr < 0)
                {
                    if (FOut >= 0) _close(FOut);
                    if (FErr >= 0) _close(FErr);
                    Answer({ {"exit", 1}, {"error", "could not open the output files"} });
                    continue;
                }
                fflush(stdout); fflush(stderr); std::cout.flush(); std::cerr.flush();
                _dup2(FOut, _fileno(stdout)); _dup2(FErr, _fileno(stderr));
                SetStdHandle(STD_OUTPUT_HANDLE, (HANDLE)_get_osfhandle(_fileno(stdout)));
                SetStdHandle(STD_ERROR_HANDLE, (HANDLE)_get_osfhandle(_fileno(stderr)));
                ResetSettings();
                for (size_t I = 1; I < Args.size(); I++)
                    if (Args[I] == "verifiedhashes") CoDAssets::VerifiedHashes = true;
                // the caller's environment for this command ("env": {"NAME": "value" or "" to unset}), as a separate process would get it
                std::vector<std::pair<std::string, std::string>> EnvBefore;
                // kept in a variable: .items() of the temporary that value() returns points at freed memory once that
                // temporary is gone (it crashed in serve on 2026-11-27, json iter_impl::operator++ on freed memory)
                const nlohmann::json Env = Req.contains("env") && Req["env"].is_object() ? Req["env"] : nlohmann::json::object();
                for (const auto& [K, V] : Env.items())
                {
                    char* Old = nullptr; size_t OldLen = 0;
                    _dupenv_s(&Old, &OldLen, K.c_str());
                    EnvBefore.emplace_back(K, Old ? std::string(Old) : std::string());
                    free(Old);
                    const auto Value = V.is_string() ? V.get<std::string>() : std::string();
                    _putenv_s(K.c_str(), Value.c_str());
                    SetEnvironmentVariableA(K.c_str(), Value.empty() ? nullptr : Value.c_str());
                }
                const auto Started = std::chrono::steady_clock::now();
                int Code = 1;
                std::string Problem;
                try
                {
                    const int N = (int)Args.size();
                    if (N > 1 && Args[1] == "assets") Code = AssetCli::Run(N, Argv.data());
                    else if (N > 1 && (Args[1] == "superterrain" || Args[1] == "placements")) Code = RunSuperTerrainCli(N, Argv.data());
                    else { Problem = "serve runs assets, superterrain and placements commands"; Code = 1; }
                }
                catch (const std::exception& E) { Problem = E.what(); Code = 99; CliGame::ForceRelease(); }
                catch (...) { Problem = "unknown exception"; Code = 99; CliGame::ForceRelease(); }
                fflush(stdout); fflush(stderr); std::cout.flush(); std::cerr.flush();
                _dup2(Out0, _fileno(stdout)); _dup2(Err0, _fileno(stderr));
                SetStdHandle(STD_OUTPUT_HANDLE, (HANDLE)_get_osfhandle(_fileno(stdout)));
                SetStdHandle(STD_ERROR_HANDLE, (HANDLE)_get_osfhandle(_fileno(stderr)));
                _close(FOut); _close(FErr);
                for (const auto& [K, V] : EnvBefore)
                {
                    _putenv_s(K.c_str(), V.c_str());
                    SetEnvironmentVariableA(K.c_str(), V.empty() ? nullptr : V.c_str());
                }
                nlohmann::json Reply = { {"exit", Code}, {"reused", CliGame::LastAttachReused()},
                    {"attach_s", CliGame::LastAttachSeconds()}, {"attaches", CliGame::AttachCount()},
                    {"ms", std::chrono::duration_cast<std::chrono::milliseconds>(std::chrono::steady_clock::now() - Started).count()} };
                if (!Problem.empty()) Reply["error"] = Problem;
                Answer(Reply);
            }
            CliGame::ForceRelease();
            WraithX::ShutdownAPI(true);
            return 0;
        }
        if (HeadlessCommand)
        {
            SettingsManager::LoadTransientSettings(DefaultSettings);
            // The export folder chosen in settings applies to headless runs too;
            // --export-root overrides it per run.
            const auto SavedExportRoot = SettingsManager::ReadSavedSetting("greyhound", "exportroot");
            if (!SavedExportRoot.empty())
                SettingsManager::SetSetting("exportroot", SavedExportRoot);
        }
        else
            SettingsManager::LoadSettings("greyhound", DefaultSettings);

        // Handle CLI 
        for (int i = 0; i < argc; i++)
        {
            if (strcmp(argv[i], "verifiedhashes") == 0)
            {
                CoDAssets::VerifiedHashes = true;
            }
        }

        // Headless research export: no window, no update check, no message pump.
        if (argc > 1 && (strcmp(argv[1], "superterrain") == 0 || strcmp(argv[1], "placements") == 0))
        {
            if (!WraithX::InitializeAPI(true))
            {
                CliPrint("a fatal error occured while initializing Greyhound");
                return -1;
            }
            // Never die silently: an uncaught exception used to end the process with
            // 0xE06D7363 and no message at all.
            int CliResult = 99;
            try { CliResult = RunSuperTerrainCli(argc, argv); }
            catch (const std::exception& E) { CliPrint("FAILED: %s", E.what()); CliGame::ForceRelease(); }
            catch (...) { CliPrint("FAILED: unknown exception"); CliGame::ForceRelease(); }
            WraithX::ShutdownAPI(true);
            return CliResult;
        }

        // General headless asset interface used by scripts and agentic tools.
        if (argc > 1 && strcmp(argv[1], "assets") == 0)
        {
            if (!WraithX::InitializeAPI(true))
                return 1;
            const int CliResult = AssetCli::Run(argc, argv);
            WraithX::ShutdownAPI(true);
            return CliResult;
        }

        // Clean up files
        CleanupFilesystem();
        // Check for updates
        WraithUpdate::CheckForUpdates("Scobalula", "Greyhound", "Greyhound", "greyhound.exe");

        // Initialize the API (This must be done BEFORE running a WraithApp)
        if (!WraithX::InitializeAPI(true))
        {
            // Failed to initialize
            MessageBoxA(NULL, "A fatal error occured while initializing Greyhound", "Greyhound", MB_OK | MB_ICONEXCLAMATION);
            // Failed
            return -1;
        }

        // Greyhound v2 runs in a WebView2 window. The classic window is kept for
        // --classic and for machines without the WebView2 runtime.
        bool Classic = false;
        for (int i = 1; i < argc; i++)
            if (strcmp(argv[i], "--classic") == 0) Classic = true;
        if (Classic || !UiHost::Available() || !UiHost::Run())
            WraithAppInstance.RunApplication(MainWindow());

        // Tell the asset cache to clean up (Prevents crash on async cache loading)
        CoDAssets::CleanUpGame();

        // Shutdown the API, we're done
        WraithX::ShutdownAPI(true);

        // Stop the instance
        Instance::EndSingleInstance();
    }

    // We're done here
    return 0;
}
