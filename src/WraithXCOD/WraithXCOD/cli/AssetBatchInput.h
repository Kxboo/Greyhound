#pragma once

#include "json.hpp"
#include "exporters/ModelBatchSelection.h"
#include "exporters/ModelExportNaming.h"
#include <fstream>
#include <istream>
#include <map>
#include <set>
#include <stdexcept>
#include <string>
#include <vector>

// Small, independently testable CLI boundary. No game/process/storage access.
namespace AssetBatchInput
{
    constexpr size_t MaxFileBytes = 8 * 1024 * 1024;
    constexpr size_t MaxNames = 65536;
    constexpr size_t MaxNameBytes = 4096;

    inline std::vector<std::string> ReadNames(std::istream& Input)
    {
        std::string Text;
        char Buffer[4096];
        while (Input)
        {
            Input.read(Buffer, sizeof(Buffer));
            const auto Count = static_cast<size_t>(Input.gcount());
            if (Text.size() + Count > MaxFileBytes)
                throw std::runtime_error("--names-file exceeds 8 MiB");
            Text.append(Buffer, Count);
        }
        if (Input.bad()) throw std::runtime_error("could not read --names-file");
        // Reject nesting before a recursive DOM parser can consume an unbounded stack.
        size_t Entries = 0;
        const auto Document = nlohmann::json::parse(Text, [&Entries](int Depth,
            nlohmann::json::parse_event_t Event, nlohmann::json&) {
            if (Depth > 1 || (Depth == 1 && (Event == nlohmann::json::parse_event_t::array_start ||
                Event == nlohmann::json::parse_event_t::object_start)))
                throw std::runtime_error("--names-file requires a flat JSON array of strings");
            if (Depth == 1 && Event == nlohmann::json::parse_event_t::value && ++Entries > MaxNames)
                throw std::runtime_error("--names-file exceeds 65536 entries");
            return true;
        });
        if (!Document.is_array() || Document.empty() || Document.size() > MaxNames)
            throw std::runtime_error("--names-file requires 1..65536 exact-name strings");
        std::vector<std::string> Names;
        std::set<std::string> Seen;
        for (const auto& Entry : Document)
        {
            if (!Entry.is_string()) throw std::runtime_error("--names-file entries must be strings");
            const auto Name = Entry.get<std::string>();
            if (Name.empty() || Name.size() > MaxNameBytes ||
                std::any_of(Name.begin(), Name.end(), [](unsigned char C) { return C < 32 || C == 127; }) ||
                Name.find_first_not_of(' ') == std::string::npos)
                throw std::runtime_error("--names-file names must be nonempty, at most 4096 UTF-8 bytes, without controls");
            if (Seen.insert(Name).second) Names.push_back(Name);
        }
        return Names;
    }

    inline std::vector<std::string> ReadNamesFile(const std::string& Path)
    {
        std::ifstream Input(Path, std::ios::binary);
        if (!Input) throw std::runtime_error("could not open --names-file: " + Path);
        return ReadNames(Input);
    }

    inline void ValidateSelector(const std::string& Action, bool HasNamesFile, bool All)
    {
        if (!HasNamesFile) return;
        if (Action != "export" && Action != "list")
            throw std::runtime_error("--names-file is supported by assets export and list only");
        if (All) throw std::runtime_error("--all cannot be combined with --names-file");
    }

    struct NamedCandidate
    {
        std::string Name;
        ModelBatchSelection::Candidate Record;
    };
    struct Group
    {
        std::string Name;
        std::vector<ModelBatchSelection::Candidate> Candidates;
        size_t Selected;
    };

    inline std::vector<Group> SelectModels(const std::vector<NamedCandidate>& Records)
    {
        std::vector<Group> Groups;
        std::map<std::string, size_t> ByExactName;
        for (const auto& Item : Records)
        {
            const auto Found = ByExactName.emplace(Item.Name, Groups.size());
            if (Found.second) Groups.push_back({Item.Name, {}, (std::numeric_limits<size_t>::max)()});
            Groups[Found.first->second].Candidates.push_back(Item.Record);
        }
        for (auto& Group : Groups) Group.Selected = ModelBatchSelection::Select(Group.Candidates);
        return Groups;
    }

    inline std::string ModelDirectory(const std::string& ExactName)
    {
        const auto Stem = ModelExportNaming::FileStem(ExactName);
        if (Stem.empty() || Stem == "." || Stem == "..")
            throw std::runtime_error("unsafe model batch directory");
        return Stem;
    }
}
