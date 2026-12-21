#pragma once

#include <cstdint>
#include <string>
#include <map>
#include <unordered_map>
#include <memory>

// A class that handles reading and writing settings
class SettingsManager
{
private:
    // The settings cache
    static std::unordered_map<std::string, std::string> SettingsCache;
    // The settings file name
    static std::string SettingsFileName;
    // Headless commands use an in-memory settings session so a command cannot
    // silently change the next GUI or CLI invocation.
    static bool PersistenceEnabled;

    // -- Functions

    // Decrypt value types
    static std::string ModifyValue(const std::string& Key, const std::string& Value);
    // Encrypt value types
    static std::string UnModifyValue(const std::string& Key, const std::string& Value);

public:
    // -- Functions

    // Loads the settings file from the disk
    static void LoadSettings(const std::string& SettingsName, const std::map<std::string, std::string>& Defaults);
    // Starts a settings session from stable defaults without reading or writing
    // the user's settings file.
    static void LoadTransientSettings(const std::map<std::string, std::string>& Defaults);
    // Reads one key from the user's saved settings file without loading or
    // writing it; Default when the file or key is missing.
    static std::string ReadSavedSetting(const std::string& SettingsName, const std::string& Key, const std::string& Default = "");
    // Saves the settings file to the disk, must have loaded first
    static void SaveSettings();

    // Gets a setting from the cache
    static std::string GetSetting(const std::string& Key, const std::string& Default = "");
    // Reads a setting WITHOUT storing anything when it is missing ("" then). GetSetting stores
    // its default, so reading with "" would change what later readers see.
    static std::string PeekSetting(const std::string& Key);
    // Sets a setting from the cache
    static void SetSetting(const std::string& Key, const std::string& Value);
};
