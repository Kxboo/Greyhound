#pragma once
// Greyhound plugin host.
//
// A plugin is a folder with a plugin.json manifest. Greyhound finds it, lists it, checks it, and runs its entry point
// as a separate process (so a plugin can never crash Greyhound), handing it the paths it needs through environment
// variables. There is no loader, no ABI and no in-process code: a plugin talks to Greyhound the way any script does,
// through the Greyhound CLI (`assets ...`, `placements`, `superterrain`) and its --json output.
//
//     Greyhound.exe plugin list [--json]
//     Greyhound.exe plugin info  <id> [--json]
//     Greyhound.exe plugin check <id>            runtime, entry point and required Python modules
//     Greyhound.exe plugin run   <id> [command] [args...]
//     Greyhound.exe plugin path                  where plugins are searched for
//
// Search order: <Greyhound folder>\plugins, every folder in GREYHOUND_PLUGIN_PATH (';' separated), and, for a
// source checkout, a plugins folder in any parent of the Greyhound folder.
//
// Every plugin process gets: GREYHOUND_EXE, GREYHOUND_DIR, GREYHOUND_EXPORT_ROOT, GREYHOUND_PLUGIN_API (=2), GREYHOUND_PLUGIN_ID,
// GREYHOUND_PLUGIN_DIR, GREYHOUND_PLUGIN_DATA (a writable folder that belongs to that plugin), GREYHOUND_PLUGIN_DATA_ROOT (the folder of
// every plugin's data: <root>\<id>), GREYHOUND_PLUGIN_ROOTS (the search roots, ';') and GREYHOUND_PLUGIN_DIR_<ID> for every usable
// plugin (id upper-cased, anything but A-Z 0-9 -> '_'): a plugin finds another by its id, never by guessing a folder name.
//
// Manifest (plugin.json; see docs\plugins.md):
//   { "schema": "greyhound-plugin-v1", "id": "my-plugin", "name": "...", "version": "0.1.0", "api": 2,
//     "description": "...", "author": "...", "games": ["black_ops_cw"],
//     "runtime": "python" | "exe", "entry": "main.py", "requires": ["numpy", "scipy"],
//     "needs": [ { "id": "other-plugin", "version": "0.2.0", "for": "exporting maps", "required": true } ],
//     "provides": ["bo3.package"],
//     "commands": [ { "name": "prepare", "description": "...", "args": ["prepare"], "detached": false } ],
//     "menu": { "label": "My plugin...", "command": "serve" },
//     "page": { "label": "My page", "after": "tools", "icon": "ui/icon.svg", "card": "ui/card.js" } }
// (2026-12-21) "api": the plugin contract it was written for (default 1); a plugin newer than this Greyhound is listed as not usable.
// "needs": other plugins by id; a required one that is missing, older or not usable makes this plugin not usable with one line saying
// which and why; an optional one ("required": false) is a note on its card. "provides": names of what it does that Greyhound (or another
// plugin) looks up instead of a plugin id (bo3.package, terrain.tin, greyhound.server, greyhound.update).
// Any other key is the plugin's own and is passed to the window untouched ("manifest"); the window itself reads "cards" (a plugin's
// parts of Greyhound's own pages, e.g. a game side of Map export) and "app_settings" (settings it keeps in greyhound.json) from there.
// "page" (2026-12-17): the plugin gets its own page in Greyhound's sidebar (placed after the page "after" names); "card" is an ES
// module inside the plugin's folder that draws it (export function mount(root, api)). Greyhound itself never changes for a new page.
// A first argument that matches a command name is expanded to that command's args; anything else is passed to the entry
// point unchanged, so a plugin does not have to list every sub-command.

#include <windows.h>

#include <algorithm>
#include <cctype>
#include <cstdio>
#include <cstring>
#include <cwchar>
#include <filesystem>
#include <fstream>
#include <functional>
#include <mutex>
#include <set>
#include <sstream>
#include <string>
#include <vector>

#include "json.hpp"

namespace PluginHost
{
    namespace fs = std::filesystem;
    using json = nlohmann::json;

    struct Command
    {
        std::string Name, Description;
        std::vector<std::string> Args;
        bool Detached = false;
    };

    // (2026-12-21) the plugin contract this Greyhound speaks (GREYHOUND_PLUGIN_API); a manifest asking for more is not usable
    constexpr int HostApi = 2;

    struct Need
    {
        std::string Id, Version, For;
        bool Required = true;
    };

    struct Plugin
    {
        std::string Id, Name, Version, Description, Author, Runtime = "python", Entry, MenuLabel, MenuCommand, Error;
        std::vector<std::string> Games, Requires, Provides;
        std::vector<Command> Commands;
        std::vector<Need> Needs;
        // (2026-12-21) optional needs that are missing (one line each) and other folders with the same id (not used: the first one wins)
        std::vector<std::string> Notes, AlsoFound;
        // (2026-12-17) a page of its own in Greyhound's window: { "label", "after", "card" } (see ToJson, UiBridge "plugins.file")
        json Page;
        // (2026-12-21) the whole plugin.json, passed to the window: a new manifest key never needs a Greyhound rebuild
        json Manifest;
        fs::path Dir;
        int Api = 1;
        bool Valid = false;
    };

    inline std::string AppDir()
    {
        char Buffer[MAX_PATH * 2]{};
        GetModuleFileNameA(nullptr, Buffer, (DWORD)sizeof(Buffer));
        return fs::path(Buffer).parent_path().string();
    }

    inline std::string AppExe()
    {
        char Buffer[MAX_PATH * 2]{};
        GetModuleFileNameA(nullptr, Buffer, (DWORD)sizeof(Buffer));
        return Buffer;
    }

    inline std::vector<fs::path> SearchRoots()
    {
        std::vector<fs::path> Roots;
        auto Add = [&](const fs::path& P)
        {
            std::error_code Ec;
            if (P.empty() || !fs::is_directory(P, Ec))
                return;
            const auto Canonical = fs::weakly_canonical(P, Ec);
            for (const auto& R : Roots)
                if (R == Canonical)
                    return;
            Roots.push_back(Canonical);
        };
        const fs::path App = AppDir();
        Add(App / "plugins");
        char Extra[32768]{};
        const DWORD Length = GetEnvironmentVariableA("GREYHOUND_PLUGIN_PATH", Extra, (DWORD)sizeof(Extra));
        if (Length > 0 && Length < sizeof(Extra))
        {
            std::stringstream Stream(std::string(Extra, Length));
            std::string Item;
            while (std::getline(Stream, Item, ';'))
                if (!Item.empty())
                    Add(Item);
        }
        // a source checkout runs Greyhound from src\...\x64\Release; the repository's plugins folder is a few levels up
        fs::path Walk = App;
        for (int Level = 0; Level < 6 && Walk.has_parent_path() && Walk != Walk.parent_path(); ++Level)
        {
            Walk = Walk.parent_path();
            Add(Walk / "plugins");
        }
        return Roots;
    }

    inline std::string Str(const json& J, const char* Key, const std::string& Default = std::string())
    {
        auto It = J.find(Key);
        return (It != J.end() && It->is_string()) ? It->get<std::string>() : Default;
    }

    inline std::vector<std::string> StrList(const json& J, const char* Key)
    {
        std::vector<std::string> Out;
        auto It = J.find(Key);
        if (It != J.end() && It->is_array())
            for (const auto& V : *It)
                if (V.is_string())
                    Out.push_back(V.get<std::string>());
        return Out;
    }

    inline Plugin Load(const fs::path& Dir)
    {
        Plugin P;
        P.Dir = Dir;
        P.Id = Dir.filename().string();
        try
        {
            std::ifstream File(Dir / "plugin.json");
            if (!File)
            {
                P.Error = "no plugin.json";
                return P;
            }
            const json J = json::parse(File, nullptr, true, true);
            if (Str(J, "schema") != "greyhound-plugin-v1")
            {
                P.Error = "plugin.json schema must be \"greyhound-plugin-v1\"";
                return P;
            }
            P.Manifest = J;
            P.Id = Str(J, "id", P.Id);
            P.Name = Str(J, "name", P.Id);
            P.Version = Str(J, "version", "0");
            P.Description = Str(J, "description");
            P.Author = Str(J, "author");
            P.Runtime = Str(J, "runtime", "python");
            P.Entry = Str(J, "entry");
            P.Games = StrList(J, "games");
            P.Requires = StrList(J, "requires");
            P.Provides = StrList(J, "provides");
            if (J.contains("api") && J["api"].is_number_integer())
                P.Api = J["api"].get<int>();
            if (J.contains("needs") && J["needs"].is_array())
                for (const auto& N : J["needs"])
                    if (N.is_object() && !Str(N, "id").empty())
                        P.Needs.push_back({Str(N, "id"), Str(N, "version"), Str(N, "for"), N.value("required", true)});
            if (J.contains("menu") && J["menu"].is_object())
            {
                P.MenuLabel = Str(J["menu"], "label", P.Name);
                P.MenuCommand = Str(J["menu"], "command");
            }
            if (J.contains("page") && J["page"].is_object())
                P.Page = J["page"];
            if (J.contains("commands") && J["commands"].is_array())
                for (const auto& C : J["commands"])
                {
                    Command Cmd;
                    Cmd.Name = Str(C, "name");
                    Cmd.Description = Str(C, "description");
                    Cmd.Args = StrList(C, "args");
                    Cmd.Detached = C.value("detached", false);
                    if (!Cmd.Name.empty())
                        P.Commands.push_back(Cmd);
                }
            if (P.Api > HostApi)
                P.Error = "needs a newer Greyhound (plugin api " + std::to_string(P.Api) + ", this Greyhound " + std::to_string(HostApi) + ")";
            else if (P.Runtime != "python" && P.Runtime != "exe")
                P.Error = "runtime must be \"python\" or \"exe\"";
            else if (P.Entry.empty())
                P.Error = "no entry";
            else if (P.Id.empty() || P.Id.find_first_of("\\/:*?\"<>| ") != std::string::npos)
                P.Error = "id must be a simple name (letters, digits, - and _)";
            else
            {
                const fs::path Entry = fs::weakly_canonical(Dir / P.Entry);
                const std::string Root = fs::weakly_canonical(Dir).string(), Real = Entry.string();
                if (Real.compare(0, Root.size(), Root) != 0)
                    P.Error = "entry must be inside the plugin folder";
                else if (!fs::exists(Entry))
                    P.Error = "entry not found: " + P.Entry;
                else
                    P.Valid = true;
            }
        }
        catch (const std::exception& E)
        {
            P.Error = std::string("plugin.json: ") + E.what();
        }
        return P;
    }

    // "1.10.2" against "1.9": part by part, numbers as numbers (a missing part is 0), then the text after the number. -1 / 0 / 1
    inline int CompareVersions(const std::string& A, const std::string& B)
    {
        std::stringstream SA(A), SB(B);
        std::string PA, PB;
        while (true)
        {
            const bool HasA = (bool)std::getline(SA, PA, '.'), HasB = (bool)std::getline(SB, PB, '.');
            if (!HasA && !HasB)
                return 0;
            if (!HasA) PA = "0";
            if (!HasB) PB = "0";
            char* EndA = nullptr;
            char* EndB = nullptr;
            const long NA = strtol(PA.c_str(), &EndA, 10), NB = strtol(PB.c_str(), &EndB, 10);
            if (NA != NB)
                return NA < NB ? -1 : 1;
            const int Rest = std::string(EndA).compare(EndB);
            if (Rest != 0)
                return Rest < 0 ? -1 : 1;
        }
    }

    // (2026-12-21) every "needs" checked against what was found, until nothing changes (a plugin that needs one that turned out unusable
    // becomes unusable too). A required need -> not usable with one line; an optional one -> a note.
    inline void ResolveNeeds(std::vector<Plugin>& All)
    {
        for (bool Changed = true; Changed;)
        {
            Changed = false;
            for (auto& P : All)
            {
                if (!P.Valid)
                    continue;
                for (const auto& N : P.Needs)
                {
                    const Plugin* Other = nullptr;
                    for (const auto& X : All)
                        if (X.Id == N.Id)
                        {
                            Other = &X;
                            break;
                        }
                    std::string Why;
                    if (Other == nullptr)
                        Why = "not installed";
                    else if (!Other->Valid)
                        Why = "not usable: " + Other->Error;
                    else if (!N.Version.empty() && CompareVersions(Other->Version, N.Version) < 0)
                        Why = "found " + Other->Version;
                    if (Why.empty())
                        continue;
                    const std::string Line = "needs " + N.Id + (N.Version.empty() ? "" : " " + N.Version + " or newer") +
                        (N.For.empty() ? "" : " for " + N.For) + " (" + Why + ")";
                    if (N.Required)
                    {
                        P.Valid = false;
                        P.Error = Line;
                        Changed = true;
                        break;
                    }
                    if (std::find(P.Notes.begin(), P.Notes.end(), Line) == P.Notes.end())
                        P.Notes.push_back(Line);
                }
            }
        }
    }

    inline std::vector<Plugin> Discover()
    {
        std::vector<Plugin> Found;
        for (const auto& Root : SearchRoots())
        {
            std::error_code Ec;
            for (const auto& Entry : fs::directory_iterator(Root, Ec))
            {
                if (!Entry.is_directory(Ec) || !fs::exists(Entry.path() / "plugin.json", Ec))
                    continue;
                Plugin P = Load(Entry.path());
                // the first folder in the search order wins; (2026-12-21) a second one is said on the first one's card, not dropped silently
                auto Same = std::find_if(Found.begin(), Found.end(), [&](const Plugin& Q) { return Q.Id == P.Id; });
                if (Same != Found.end())
                {
                    Same->AlsoFound.push_back(P.Dir.string());
                    continue;
                }
                Found.push_back(std::move(P));
            }
        }
        std::sort(Found.begin(), Found.end(), [](const Plugin& A, const Plugin& B) { return A.Id < B.Id; });
        ResolveNeeds(Found);
        return Found;
    }

    inline const Plugin* Find(const std::vector<Plugin>& All, const std::string& Id)
    {
        for (const auto& P : All)
            if (P.Id == Id)
                return &P;
        return nullptr;
    }

    // (2026-12-21) the first usable plugin (by id) whose "provides" names Capability: Greyhound looks plugins up by what they do, not by id
    inline const Plugin* FindProvider(const std::vector<Plugin>& All, const std::string& Capability)
    {
        for (const auto& P : All)
            if (P.Valid && std::find(P.Provides.begin(), P.Provides.end(), Capability) != P.Provides.end())
                return &P;
        return nullptr;
    }

    inline json ToJson(const Plugin& P)
    {
        json Commands = json::array(), Needs = json::array();
        for (const auto& C : P.Commands)
            Commands.push_back({{"name", C.Name}, {"description", C.Description}, {"args", C.Args}, {"detached", C.Detached}});
        for (const auto& N : P.Needs)
            Needs.push_back({{"id", N.Id}, {"version", N.Version}, {"for", N.For}, {"required", N.Required}});
        return {{"id", P.Id}, {"name", P.Name}, {"version", P.Version}, {"description", P.Description}, {"author", P.Author},
                {"games", P.Games}, {"runtime", P.Runtime}, {"entry", P.Entry}, {"requires", P.Requires},
                {"commands", Commands}, {"menu", {{"label", P.MenuLabel}, {"command", P.MenuCommand}}},
                {"page", P.Page}, {"folder", P.Dir.string()}, {"valid", P.Valid}, {"error", P.Error},
                {"api", P.Api}, {"provides", P.Provides}, {"needs", Needs}, {"notes", P.Notes}, {"also_found", P.AlsoFound},
                {"manifest", P.Manifest.is_object() ? P.Manifest : json::object()}};
    }

    // ---- output: a Windows-subsystem exe has no stdout unless it was given a pipe or attaches to the parent console ----
    inline HANDLE& OutHandle()
    {
        static HANDLE Handle = nullptr;
        return Handle;
    }

    inline bool OutIsPipe()
    {
        static int State = -1;
        if (State < 0)
        {
            HANDLE H = GetStdHandle(STD_OUTPUT_HANDLE);
            if (H && H != INVALID_HANDLE_VALUE && GetFileType(H) != FILE_TYPE_UNKNOWN)
            {
                OutHandle() = H;
                State = GetFileType(H) == FILE_TYPE_CHAR ? 0 : 1;
            }
            else
            {
                AttachConsole(ATTACH_PARENT_PROCESS);
                OutHandle() = CreateFileA("CONOUT$", GENERIC_WRITE, FILE_SHARE_WRITE, nullptr, OPEN_EXISTING, 0, nullptr);
                State = 0;
            }
        }
        return State == 1;
    }

    inline void Say(const std::string& Text, bool Newline = true)
    {
        OutIsPipe();
        HANDLE H = OutHandle();
        if (!H || H == INVALID_HANDLE_VALUE)
            return;
        const std::string Line = Newline ? Text + "\n" : Text;
        DWORD Written = 0;
        WriteFile(H, Line.data(), (DWORD)Line.size(), &Written, nullptr);
    }

    inline std::string Quote(const std::string& Argument)
    {
        if (!Argument.empty() && Argument.find_first_of(" \t\"") == std::string::npos)
            return Argument;
        std::string Out = "\"";
        size_t Slashes = 0;
        for (char C : Argument)
        {
            if (C == '\\')
            {
                ++Slashes;
                continue;
            }
            if (C == '"')
                Out.append(Slashes * 2 + 1, '\\');
            else
                Out.append(Slashes, '\\');
            Slashes = 0;
            Out.push_back(C);
        }
        Out.append(Slashes * 2, '\\');
        return Out + "\"";
    }

    // The interpreter a Python plugin runs on: SUPERTERRAIN_PYTHON, then Greyhound's bundled runtime, then the one named in
    // terrain-python.txt, then python.exe on PATH. Same order Greyhound's own bundled tools use.
    inline std::vector<std::string> PythonCandidates()
    {
        std::vector<std::string> Out;
        char Env[32768]{};
        const DWORD Length = GetEnvironmentVariableA("SUPERTERRAIN_PYTHON", Env, (DWORD)sizeof(Env));
        if (Length > 0 && Length < sizeof(Env))
            Out.emplace_back(Env, Length);
        const fs::path Bundled = fs::path(AppDir()) / "tools" / "runtime" / "python.exe";
        std::error_code Ec;
        if (fs::exists(Bundled, Ec))
            Out.push_back(Bundled.string());
        std::ifstream Runtime(fs::path(AppDir()) / "terrain-python.txt");
        std::string Line;
        if (Runtime && std::getline(Runtime, Line) && !Line.empty())
            Out.push_back(Line);
        // (2026-12-21) beside the bundled runtime, never a python.exe from PATH (another install, or the Store alias that starts and exits)
        if (!fs::exists(Bundled, Ec))
            Out.push_back("python.exe");
        return Out;
    }

    inline fs::path DataDir(const Plugin& P)
    {
        const fs::path Dir = fs::path(AppDir()) / "plugin_data" / P.Id;
        std::error_code Ec;
        fs::create_directories(Dir, Ec);
        return Dir;
    }

    // The export folder the user chose in Greyhound (greyhound.json, key exportroot), or <Greyhound folder>\exported_files.
    inline std::string ExportRoot()
    {
        try
        {
            std::ifstream File(fs::path(AppDir()) / "greyhound.json");
            if (File)
            {
                const json J = json::parse(File, nullptr, false, true);
                if (J.is_object())
                {
                    const std::string Saved = Str(J, "exportroot");
                    if (!Saved.empty())
                        return fs::path(Saved).is_absolute() ? Saved : (fs::path(AppDir()) / Saved).string();
                }
            }
        }
        catch (...) {}
        return (fs::path(AppDir()) / "exported_files").string();
    }

    // "cold-war-mapkit" -> GREYHOUND_PLUGIN_DIR_COLD_WAR_MAPKIT
    inline std::wstring PluginDirVariable(const std::string& Id)
    {
        std::wstring Name = L"GREYHOUND_PLUGIN_DIR_";
        for (unsigned char C : Id)
            Name.push_back(std::isalnum(C) ? (wchar_t)std::toupper(C) : L'_');
        return Name;
    }

    // The environment a plugin process inherits (this process's own: callers hold EnvLock from here until the process has started).
    inline void SetEnvironment(const Plugin& P)
    {
        SetEnvironmentVariableA("GREYHOUND_EXPORT_ROOT", ExportRoot().c_str());
        SetEnvironmentVariableW(L"GREYHOUND_EXE", fs::path(AppExe()).wstring().c_str());
        SetEnvironmentVariableW(L"GREYHOUND_DIR", fs::path(AppDir()).wstring().c_str());
        SetEnvironmentVariableA("GREYHOUND_PLUGIN_API", std::to_string(HostApi).c_str());
        SetEnvironmentVariableA("GREYHOUND_PLUGIN_ID", P.Id.c_str());
        SetEnvironmentVariableW(L"GREYHOUND_PLUGIN_DIR", P.Dir.wstring().c_str());
        SetEnvironmentVariableW(L"GREYHOUND_PLUGIN_DATA", DataDir(P).wstring().c_str());
        // (2026-12-21) where every plugin's data lives, the search roots, and every usable plugin's folder by its id
        SetEnvironmentVariableW(L"GREYHOUND_PLUGIN_DATA_ROOT", (fs::path(AppDir()) / "plugin_data").wstring().c_str());
        std::wstring Roots;
        for (const auto& R : SearchRoots())
            Roots += (Roots.empty() ? L"" : L";") + R.wstring();
        SetEnvironmentVariableW(L"GREYHOUND_PLUGIN_ROOTS", Roots.c_str());
        std::vector<std::wstring> Old;          // a plugin taken out since the last start must not stay findable
        if (LPWCH Block = GetEnvironmentStringsW())
        {
            for (LPWCH E = Block; *E; E += wcslen(E) + 1)
                if (_wcsnicmp(E, L"GREYHOUND_PLUGIN_DIR_", 21) == 0)
                {
                    const wchar_t* Eq = wcschr(E, L'=');
                    Old.emplace_back(E, Eq ? (size_t)(Eq - E) : wcslen(E));
                }
            FreeEnvironmentStringsW(Block);
        }
        for (const auto& Name : Old)
            SetEnvironmentVariableW(Name.c_str(), nullptr);
        for (const auto& Q : Discover())
            if (Q.Valid)
                SetEnvironmentVariableW(PluginDirVariable(Q.Id).c_str(), Q.Dir.wstring().c_str());
    }

    // (2026-12-21) plugins start from the window thread AND from worker threads (queries, exports): setting the environment and starting the
    // process is one step under this lock, or one plugin could start with another's GREYHOUND_PLUGIN_ID
    inline std::mutex& EnvLock()
    {
        static std::mutex Lock;
        return Lock;
    }

    // Starts one process. Returns the exit code when waiting, 0 when detached, or -1 when it could not start.
    inline int Spawn(const std::vector<std::string>& Arguments, const fs::path& WorkDir, bool Wait, const fs::path& LogFile, DWORD* Pid = nullptr,
                     const std::function<void()>& Prepare = nullptr)
    {
        std::string Line;
        for (const auto& A : Arguments)
            Line += (Line.empty() ? "" : " ") + Quote(A);
        std::vector<char> Mutable(Line.begin(), Line.end());
        Mutable.push_back('\0');

        STARTUPINFOA Startup{};
        Startup.cb = sizeof(Startup);
        PROCESS_INFORMATION Process{};
        HANDLE Log = INVALID_HANDLE_VALUE;
        DWORD Flags = 0;
        SECURITY_ATTRIBUTES Inherit{sizeof(SECURITY_ATTRIBUTES), nullptr, TRUE};
        if (!Wait)   // background plugin (a server, a viewer): its output goes to a log file, it must not hold this process's console
        {
            // our own stdout/stderr/stdin may be a pipe a script is reading until it closes: the background process must not keep it open
            for (DWORD Std : {STD_OUTPUT_HANDLE, STD_ERROR_HANDLE, STD_INPUT_HANDLE})
            {
                HANDLE H = GetStdHandle(Std);
                if (H && H != INVALID_HANDLE_VALUE)
                    SetHandleInformation(H, HANDLE_FLAG_INHERIT, 0);
            }
            Log = CreateFileA(LogFile.string().c_str(), FILE_APPEND_DATA, FILE_SHARE_READ | FILE_SHARE_WRITE, &Inherit, OPEN_ALWAYS, FILE_ATTRIBUTE_NORMAL, nullptr);
            Startup.dwFlags = STARTF_USESTDHANDLES;
            Startup.hStdOutput = Startup.hStdError = Log;
            Startup.hStdInput = nullptr;
            Flags = CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP;
        }
        else if (OutIsPipe())   // our caller reads a pipe: hand the same pipe to the plugin
        {
            Startup.dwFlags = STARTF_USESTDHANDLES;
            Startup.hStdOutput = GetStdHandle(STD_OUTPUT_HANDLE);
            Startup.hStdError = GetStdHandle(STD_ERROR_HANDLE);
            Startup.hStdInput = GetStdHandle(STD_INPUT_HANDLE);
            if (Startup.hStdError == nullptr || Startup.hStdError == INVALID_HANDLE_VALUE)
                Startup.hStdError = Startup.hStdOutput;
            Flags = CREATE_NO_WINDOW;
        }
        else if (GetConsoleWindow() == nullptr)   // the Greyhound window (no console of its own): without this flag Windows opens a
        {                                         // console window for every plugin question (python -c checks at start, export-status)
            Flags = CREATE_NO_WINDOW;
            if (!LogFile.empty())
            {
                std::error_code Ignored;
                fs::create_directories(LogFile.parent_path(), Ignored);
                Log = CreateFileA(LogFile.string().c_str(), FILE_APPEND_DATA, FILE_SHARE_READ | FILE_SHARE_WRITE, &Inherit, OPEN_ALWAYS, FILE_ATTRIBUTE_NORMAL, nullptr);
                if (Log != INVALID_HANDLE_VALUE)
                {
                    Startup.dwFlags = STARTF_USESTDHANDLES;
                    Startup.hStdOutput = Startup.hStdError = Log;
                    Startup.hStdInput = nullptr;
                }
            }
        }
        // else: attached to the parent console, the plugin shares it
        BOOL Started = FALSE;
        {
            std::lock_guard<std::mutex> Lock(EnvLock());
            if (Prepare)
                Prepare();
            Started = CreateProcessA(nullptr, Mutable.data(), nullptr, nullptr, TRUE, Flags, nullptr, WorkDir.string().c_str(), &Startup, &Process);
        }
        if (Log != INVALID_HANDLE_VALUE)
            CloseHandle(Log);
        if (!Started)
            return -1;
        if (Pid)
            *Pid = Process.dwProcessId;
        int Code = 0;
        if (Wait)
        {
            WaitForSingleObject(Process.hProcess, INFINITE);
            DWORD Exit = 0;
            GetExitCodeProcess(Process.hProcess, &Exit);
            Code = (int)Exit;
        }
        CloseHandle(Process.hThread);
        CloseHandle(Process.hProcess);
        return Code;
    }

    // plugin command line: [python, entry] or [entry], then the expanded command and the caller's arguments
    inline std::vector<std::string> BuildArguments(const Plugin& P, const std::string& Python, const std::vector<std::string>& Args, bool* Detached)
    {
        std::vector<std::string> Out;
        if (P.Runtime == "python")
            Out.push_back(Python);
        Out.push_back((P.Dir / P.Entry).string());
        size_t Skip = 0;
        if (!Args.empty())
            for (const auto& C : P.Commands)
                if (C.Name == Args[0])
                {
                    Out.insert(Out.end(), C.Args.begin(), C.Args.end());
                    if (Detached)   // (2026-12-21) a caller that must not wait (the window) is never overruled by the command's own setting
                        *Detached = *Detached || C.Detached;
                    Skip = 1;
                    break;
                }
        Out.insert(Out.end(), Args.begin() + Skip, Args.end());
        return Out;
    }

    // Runs one plugin command. Used by `plugin run` and by the Greyhound window's plugin menu.
    inline int Run(const Plugin& P, const std::vector<std::string>& Args, bool ForceDetach, std::string* Message = nullptr)
    {
        if (!P.Valid)
        {
            if (Message) *Message = "plugin is not usable: " + P.Error;
            return -1;
        }
        bool Detached = ForceDetach;
        const auto Candidates = P.Runtime == "python" ? PythonCandidates() : std::vector<std::string>{std::string()};
        for (const auto& Python : Candidates)
        {
            const auto Arguments = BuildArguments(P, Python, Args, &Detached);
            const int Code = Spawn(Arguments, P.Dir, !Detached, fs::path(AppDir()) / "plugin_data" / P.Id / "plugin.log", nullptr,
                                   [&] { SetEnvironment(P); });
            if (Code != -1 || Python == Candidates.back())
            {
                if (Code == -1 && Message) *Message = "could not start " + Arguments[0];
                return Code;
            }
        }
        return -1;
    }

    inline int RunCli(int Argc, char** Argv)
    {
        const std::string Verb = Argc > 2 ? Argv[2] : "list";
        bool AsJson = false;
        std::vector<std::string> Rest;
        for (int I = 3; I < Argc; ++I)
        {
            if (strcmp(Argv[I], "--json") == 0 && Verb != "run")
                AsJson = true;
            else
                Rest.push_back(Argv[I]);
        }
        auto Fail = [&](const std::string& Text, int Code)
        {
            if (AsJson)
                Say(json{{"schema", "greyhound-cli-error-v1"}, {"event", "error"}, {"error", Text}, {"exit_code", Code}}.dump());
            else
                Say("plugin: " + Text);
            return Code;
        };
        if (Verb == "path")
        {
            json Roots = json::array();
            for (const auto& R : SearchRoots())
                Roots.push_back(R.string());
            if (AsJson)
                Say(json{{"schema", "greyhound-cli-result-v1"}, {"event", "plugin_path"}, {"roots", Roots},
                         {"default", (fs::path(AppDir()) / "plugins").string()}}.dump());
            else
            {
                for (const auto& R : Roots)
                    Say(R.get<std::string>());
                if (Roots.empty())
                    Say("no plugin folders yet; create " + (fs::path(AppDir()) / "plugins").string());
            }
            return 0;
        }
        const auto All = Discover();
        if (Verb == "list")
        {
            if (AsJson)
            {
                json List = json::array();
                for (const auto& P : All)
                    List.push_back(ToJson(P));
                Say(json{{"schema", "greyhound-cli-result-v1"}, {"event", "plugins"}, {"plugins", List}}.dump());
            }
            else if (All.empty())
                Say("no plugins found (Greyhound.exe plugin path shows where they are searched)");
            else
                for (const auto& P : All)
                {
                    Say(P.Id + "  " + P.Version + "  " + (P.Valid ? P.Name + " - " + P.Description : "NOT USABLE: " + P.Error));
                    for (const auto& Note : P.Notes)
                        Say("    note: " + Note);
                    for (const auto& Other : P.AlsoFound)
                        Say("    also found (not used): " + Other);
                }
            return 0;
        }
        if (Verb != "info" && Verb != "check" && Verb != "run")
            return Fail("unknown plugin command '" + Verb + "' (list, info, check, run, path)", 2);
        if (Rest.empty())
            return Fail("plugin " + Verb + " needs a plugin id", 2);
        const Plugin* P = Find(All, Rest[0]);
        if (!P)
            return Fail("no plugin called '" + Rest[0] + "' (Greyhound.exe plugin list)", 3);
        if (Verb == "info")
        {
            if (AsJson)
                Say(json{{"schema", "greyhound-cli-result-v1"}, {"event", "plugin"}, {"plugin", ToJson(*P)}}.dump());
            else
            {
                Say(P->Name + " " + P->Version + "  [" + P->Id + "]\n" + P->Description + "\nfolder: " + P->Dir.string());
                if (!P->Valid)
                    Say("NOT USABLE: " + P->Error);
                for (const auto& Note : P->Notes)
                    Say("note: " + Note);
                for (const auto& Other : P->AlsoFound)
                    Say("also found (not used): " + Other);
                for (const auto& C : P->Commands)
                    Say("  " + C.Name + "  " + C.Description);
            }
            return 0;
        }
        if (Verb == "check")
        {
            json Report = {{"id", P->Id}, {"valid", P->Valid}, {"problems", json::array()}, {"notes", P->Notes}};
            if (!P->Valid)
                Report["problems"].push_back(P->Error);
            if (P->Valid && P->Runtime == "python")
            {
                std::string Code;
                for (const auto& M : P->Requires)
                    Code += "import " + M + ";";
                if (Code.empty())
                    Code = "pass";
                int Result = -1;
                std::string Used;
                for (const auto& Python : PythonCandidates())
                {
                    Result = Spawn({Python, "-c", Code}, P->Dir, true, fs::path(), nullptr, [&] { SetEnvironment(*P); });
                    Used = Python;
                    if (Result != -1)   // (2026-12-21) the interpreter `run` uses: the first one that starts, not the first that has the modules
                        break;
                }
                Report["python"] = Used;
                if (Result == -1)
                    Report["problems"].push_back("no Python could be started (tools\\runtime\\python.exe beside Greyhound.exe is the bundled one)");
                else if (Result != 0)
                    Report["problems"].push_back("the Python runtime could not import: " + [&] { std::string S; for (const auto& M : P->Requires) S += M + " "; return S; }());
            }
            Report["ok"] = Report["problems"].empty();
            if (AsJson)
                Say(json{{"schema", "greyhound-cli-result-v1"}, {"event", "plugin_check"}, {"check", Report}}.dump());
            else
            {
                Say(Report["ok"].get<bool>() ? "ok: " + P->Id + " is ready" : "problems with " + P->Id + ":");
                for (const auto& Problem : Report["problems"])
                    Say("  - " + Problem.get<std::string>());
            }
            return Report["ok"].get<bool>() ? 0 : 1;
        }
        std::vector<std::string> Args(Rest.begin() + 1, Rest.end());
        std::string Message;
        const int Code = Run(*P, Args, false, &Message);
        if (Code == -1)
            return Fail(Message.empty() ? "could not start the plugin" : Message, 1);
        return Code;
    }
}
