#pragma once

#include <cstdint>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <map>
#include <string>
#include <vector>

// Opt-in, worker-thread-local batch scope. Construct Session on the thread that
// calls ExportModelAsset; destroy it before changing game/map/package caches.
// No disk cache, global lifetime, hardlinks, or sharing between worker threads.
namespace ModelImageCache
{
    struct Counters
    {
        uint64_t Hits = 0, Misses = 0, Conversions = 0;
        uint64_t Invalidations = 0, CopyFailures = 0, Admissions = 0;
    };

    inline bool EnvironmentDisabled()
    {
#ifdef _MSC_VER
        char* Value = nullptr;
        size_t Length = 0;
        if (_dupenv_s(&Value, &Length, "GREYHOUND_DISABLE_IMAGE_CACHE") != 0) return true;
        const bool Disabled = Value && *Value && std::strcmp(Value, "0") != 0;
        std::free(Value);
        return Disabled;
#else
        const auto Value = std::getenv("GREYHOUND_DISABLE_IMAGE_CACHE");
        return Value && *Value && std::string(Value) != "0";
#endif
    }

    // Length framing preserves binary snapshots and prevents alias/setting
    // boundary collisions. Callers must include ALL conversion inputs.
    inline void Append(std::string& Key, const void* Data, size_t Size)
    {
        const uint64_t Length = Size;
        Key.append(reinterpret_cast<const char*>(&Length), sizeof(Length));
        if (Size) Key.append(static_cast<const char*>(Data), Size);
    }
    inline void Append(std::string& Key, const std::string& Value)
    {
        Append(Key, Value.data(), Value.size());
    }
    template<typename T> inline void AppendValue(std::string& Key, const T& Value)
    {
        Append(Key, &Value, sizeof(Value));
    }

    class Session;
    inline thread_local Session* Active = nullptr;

    class Session
    {
        struct Entry { std::string Path; std::vector<char> Bytes; uint64_t Age; };
        std::map<std::string, Entry> Entries;
        size_t Used = 0, Budget, Limit;
        uint64_t Age = 0;
        Session* Previous;
        bool Enabled;

        static bool Read(const std::string& Path, size_t Maximum, std::vector<char>& Bytes)
        {
            std::ifstream Input(Path, std::ios::binary | std::ios::ate);
            if (!Input) return false;
            const auto Size = Input.tellg();
            if (Size <= 0 || static_cast<uint64_t>(Size) > Maximum) return false;
            Bytes.resize(static_cast<size_t>(Size));
            Input.seekg(0);
            Input.read(Bytes.data(), static_cast<std::streamsize>(Bytes.size()));
            // Reject truncation/growth while reading, including same-size edits
            // on subsequent reuse (compared byte-for-byte against the snapshot).
            return Input.good() && Input.peek() == std::char_traits<char>::eof();
        }

        void Erase(std::map<std::string, Entry>::iterator It)
        {
            Used -= It->first.size() + It->second.Path.size() + It->second.Bytes.size();
            Entries.erase(It);
        }

    public:
        Counters Stats;
        explicit Session(size_t Bytes = 128u * 1024u * 1024u, size_t Count = 2048)
            : Budget(Bytes), Limit(Count), Previous(Active), Enabled(!EnvironmentDisabled()) { Active = this; }
        ~Session() { Active = Previous; }
        Session(const Session&) = delete;
        Session& operator=(const Session&) = delete;
        bool IsEnabled() const { return Enabled; }
        size_t BytesUsed() const { return Used; }
        size_t EntryCount() const { return Entries.size(); }

        // False always means run the ordinary decoder/converter. Missing or
        // edited originals cannot seed other targets, even if bytes are in RAM.
        bool Restore(const std::string& Key, const std::string& Target)
        {
            if (!Enabled || Key.empty()) return false;
            auto It = Entries.find(Key);
            if (It == Entries.end()) { ++Stats.Misses; return false; }
            std::vector<char> Current;
            if (!Read(It->second.Path, It->second.Bytes.size(), Current) || Current != It->second.Bytes)
            {
                Erase(It); ++Stats.Invalidations; ++Stats.Misses; return false;
            }
            if (Target != It->second.Path)
            {
                std::ofstream Output(Target, std::ios::binary | std::ios::trunc);
                Output.write(Current.data(), static_cast<std::streamsize>(Current.size()));
                Output.close();
                if (!Output) { ++Stats.CopyFailures; ++Stats.Misses; return false; }
            }
            It->second.Age = ++Age;
            ++Stats.Hits;
            return true;
        }

        // Call ONLY after successful conversion AND stable source recheck.
        // Pre-existing skipped outputs, failed conversions and DDS never enter.
        void Remember(const std::string& Key, const std::string& Path)
        {
            if (!Enabled || Key.empty() || !Budget || !Limit) return;
            std::vector<char> Bytes;
            if (!Read(Path, Budget, Bytes)) return;
            const auto Cost = Key.size() + Path.size() + Bytes.size();
            if (Cost > Budget) return;
            const auto Existing = Entries.find(Key);
            if (Existing != Entries.end()) Erase(Existing);
            while (!Entries.empty() && (Entries.size() >= Limit || Used > Budget - Cost))
            {
                auto Oldest = Entries.begin();
                for (auto It = Entries.begin(); It != Entries.end(); ++It)
                    if (It->second.Age < Oldest->second.Age) Oldest = It;
                Erase(Oldest);
            }
            Entries.emplace(Key, Entry{Path, std::move(Bytes), ++Age});
            Used += Cost; ++Stats.Admissions;
        }
    };
}
