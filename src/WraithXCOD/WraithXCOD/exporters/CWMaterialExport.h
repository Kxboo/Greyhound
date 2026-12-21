#pragma once

// After a Cold War model or material export, hands the exported folders to the
// plugin that makes Black Ops 3 packages (its plugin.json "provides" "bo3.package";
// today cold-war-bo3-materials), which writes a BO3 GDT and converted images.
// Controlled by the existing exportgdt_bo3 setting. A failure here never fails
// the export itself.

#include <algorithm>
#include <chrono>
#include <filesystem>
#include <fstream>
#include <string>
#include <vector>

#include "cli/PluginHost.h"
#include "json.hpp"

namespace CWMaterialExport
{
    // (2026-12-21) found by what it does, not by its id
    constexpr const char* Capability = "bo3.package";

    // Returns an empty string when the plugin was started, "skipped" when there
    // is nothing to do, or the reason it could not run.
    // With Package the call waits for the plugin (Detach is ignored) and Package
    // receives the folder of the drag-and-drop BO3 package it made, or stays empty.
    inline std::string Run(std::vector<std::string> Folders, const std::vector<std::string>& ImageRoots, bool Detach, std::string* Package = nullptr)
    {
        if (Package != nullptr) { Package->clear(); Detach = false; }
        std::sort(Folders.begin(), Folders.end());
        Folders.erase(std::unique(Folders.begin(), Folders.end()), Folders.end());
        if (Folders.empty())
            return "skipped";
        const auto All = PluginHost::Discover();
        const auto* Plugin = PluginHost::FindProvider(All, Capability);
        if (Plugin == nullptr)          // nothing asked for when no package was wanted: a Greyhound without that plugin just exports
            return Package != nullptr ? "no plugin that makes Black Ops 3 packages is installed (one whose plugin.json provides \"bo3.package\")"
                                      : "skipped";
        try
        {
            namespace fs = std::filesystem;
            const auto Dir = PluginHost::DataDir(*Plugin);
            const auto Stamp = std::chrono::duration_cast<std::chrono::milliseconds>(
                std::chrono::system_clock::now().time_since_epoch()).count();
            const auto Batch = Dir / ("batch_" + std::to_string(Stamp) + ".json");
            nlohmann::json Data = { {"schema", "cw-bo3-batch-v1"}, {"folders", Folders}, {"image_roots", ImageRoots} };
            // The plugin writes where the package is into this file when it is done.
            const auto ResultFile = Dir / ("batch_" + std::to_string(Stamp) + ".result.json");
            if (Package != nullptr) Data["result"] = ResultFile.string();
            std::ofstream Out(Batch, std::ios::binary);
            Out << Data.dump(1);
            Out.close();
            if (!Out)
                return "could not write " + Batch.string();
            std::string Message;
            const int Code = PluginHost::Run(*Plugin, { "auto", Batch.string() }, Detach, &Message);
            if (Code == -1)
                return Message.empty() ? "the plugin could not be started" : Message;
            if (Package != nullptr)
            {
                std::ifstream In(ResultFile, std::ios::binary);
                const auto Done = In ? nlohmann::json::parse(In, nullptr, false) : nlohmann::json();
                if (Done.is_object()) *Package = Done.value("package", std::string());
                // Exit code 2 means "made, with pictures that failed": the package is still there.
                if (!Package->empty()) return std::string();
            }
            return (Detach || Code == 0) ? std::string() : "the plugin exited with code " + std::to_string(Code);
        }
        catch (const std::exception& E)
        {
            return E.what();
        }
    }
}
