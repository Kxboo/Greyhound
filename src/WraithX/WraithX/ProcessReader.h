#pragma once

#include <cstdint>
#include <cstring>
#include <string>
#include <vector>
#include <memory>
#include <mutex>
#include <atomic>
#include <Windows.h>

// A class that handles reading and scanning a process for data
class ProcessReader
{
private:
    // A handle to the process
    HANDLE ProcessHandle;

    // Local read overlays: buffers that are not in the attached process (e.g. streamed asset data extracted
    // from game packages) mapped at reserved virtual addresses, so existing pointer-based readers can consume them.
    struct OverlayEntry { uintptr_t Base; std::shared_ptr<std::vector<uint8_t>> Data; };
    struct OverlayRegistry { std::mutex Lock; std::vector<OverlayEntry> Entries; std::atomic<size_t> Count{ 0 }; };
    static OverlayRegistry& Overlays() { static OverlayRegistry Registry; return Registry; }

public:
    // Map Data at Base for all reads until UnregisterOverlay(Base).
    static void RegisterOverlay(uintptr_t Base, std::shared_ptr<std::vector<uint8_t>> Data)
    {
        auto& R = Overlays();
        std::lock_guard<std::mutex> Guard(R.Lock);
        R.Entries.push_back({ Base, std::move(Data) });
        R.Count = R.Entries.size();
    }
    static void UnregisterOverlay(uintptr_t Base)
    {
        auto& R = Overlays();
        std::lock_guard<std::mutex> Guard(R.Lock);
        for (size_t i = 0; i < R.Entries.size(); i++)
        {
            if (R.Entries[i].Base == Base) { R.Entries.erase(R.Entries.begin() + i); break; }
        }
        R.Count = R.Entries.size();
    }
    // Serve a read entirely inside an overlay; false when the range is not overlaid.
    static bool ReadOverlay(uintptr_t Offset, void* Out, size_t Length)
    {
        auto& R = Overlays();
        if (R.Count == 0)
            return false;
        std::lock_guard<std::mutex> Guard(R.Lock);
        for (const auto& E : R.Entries)
        {
            const auto Size = (uintptr_t)E.Data->size();
            if (Offset >= E.Base && Offset - E.Base <= Size && Length <= Size - (Offset - E.Base))
            {
                std::memcpy(Out, E.Data->data() + (Offset - E.Base), Length);
                return true;
            }
        }
        return false;
    }
    ProcessReader();
    ~ProcessReader();

    // Attach this reader to a process with the given ID
    bool Attach(int ProcessID);
    // Attach this reader to a process with the given name
    bool Attach(const std::string& ProcessName);
    // Connect this reader to a process with the given handle
    bool Connect(HANDLE ProcessHandleReference);

    // Figure out whether or not the process is still running
    bool IsRunning();

    // Wait until the process exit's
    void WaitForExit();

    // Detatch from the currently attached process
    void Detatch();

    // Gets the address of the main module for this process
    uintptr_t GetMainModuleAddress();
    // Gets the amount of memory required to load this module
    uintptr_t GetMainModuleMemorySize();
    // Gets the address of the module for this process
    uintptr_t GetModuleAddress(const std::string& ModuleName);
    // Gets the amount of memory required to load this module
    uintptr_t GetModuleMemorySize(const std::string& ModuleName);

    // Gets the size of 'code' the main module uses
    uintptr_t GetSizeOfCode();
    // Gets the size of 'code' at the address
    uintptr_t GetSizeOfCode(uintptr_t Address);

    // Gets the full path of the process
    std::string GetProcessPath();
    // Gets the attached process id (0 if not attached)
    uint32_t GetProcessID() const { return ProcessHandle != nullptr ? (uint32_t)::GetProcessId(ProcessHandle) : 0; }

    // Gets the current handle of the process
    HANDLE GetCurrentProcess() const;

    template <class T>
    // Read a block of memory from the process with the given type
    T Read(uintptr_t Offset)
    {
        // Read a block of memory from a process based on the type
        if (ProcessHandle != NULL)
        {
            // We must read the data based on type.
            T ResultValue;
            // Zero out the memory
            std::memset(&ResultValue, 0, sizeof(ResultValue));
            // Local overlay (streamed data) takes precedence over process memory
            if (ReadOverlay(Offset, &ResultValue, sizeof(ResultValue)))
                return ResultValue;
            // Read the value from the process
            ReadProcessMemory(ProcessHandle, (void*)Offset, &ResultValue, sizeof(ResultValue), 0);
            // Return the result
            return ResultValue;
        }
        // Failed to perform read
#ifdef _DEBUG
        throw new std::exception("Not attached to any process");
#else
        throw new std::exception("");
#endif
    }
    // Read a null-terminated string from the process with the given offset
    std::string ReadNullTerminatedString(uintptr_t Offset);

    // Read a block of memory from the process with the given length
    int8_t* Read(uintptr_t Offset, uintptr_t Length, uintptr_t& Result);
    // Read a block of memory from the process with the given length
    size_t Read(uint8_t* Buffer, uintptr_t Offset, uintptr_t Length);

    // Scan the process for a pattern (In the main modules code, or full memory if specified)
    intptr_t Scan(const std::string& Pattern, bool UseExtendedMemoryScan = false);
    // Scan the process for a pattern with the given offset and length
    intptr_t Scan(const std::string& Pattern, uintptr_t Offset, uintptr_t Length);
};