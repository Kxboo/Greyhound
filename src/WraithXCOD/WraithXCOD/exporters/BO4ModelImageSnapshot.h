#pragma once

#include "exporters/ModelImageCache.h"
#include "games/black_ops_4/reader/GameBlackOps4AssetLayouts.h"
#include <cstring>
#include <limits>

namespace ModelImageCache
{
    // Reader(buffer, address, length) must return the exact number read.
    // Streamed package hashes identify immutable source objects. Resident-only
    // images have mutable pixels with no version token: deliberately bypass.
    // At most a 0x88-byte header and 32 mip records, read twice for consistency.
    template<typename Reader>
    std::string BO4Snapshot(uint64_t Address, Reader Read)
    {
        BO4GfxImage Header{}, After{};
        if (!Address || Read(reinterpret_cast<uint8_t*>(&Header), Address, sizeof(Header)) != sizeof(Header) ||
            !Header.GfxMipMaps || Header.GfxMipMaps > 32 || !Header.GfxMipsPtr) return {};
        const size_t Size = sizeof(BO4GfxMip) * Header.GfxMipMaps;
        if (Header.GfxMipsPtr > std::numeric_limits<uint64_t>::max() - Size) return {};
        std::vector<BO4GfxMip> Mips(Header.GfxMipMaps), AfterMips(Header.GfxMipMaps);
        if (Read(reinterpret_cast<uint8_t*>(Mips.data()), Header.GfxMipsPtr, Size) != Size) return {};
        // Match LoadXImage's largest-width selection; zero hash falls back to
        // resident pixels, which are intentionally ineligible for reuse.
        const BO4GfxMip* Largest = nullptr;
        for (const auto& Mip : Mips)
            if (Mip.Width && (!Largest || Mip.Width > Largest->Width)) Largest = &Mip;
        if (!Largest || !Largest->HashID || !Largest->Height) return {};
        if (Read(reinterpret_cast<uint8_t*>(AfterMips.data()), Header.GfxMipsPtr, Size) != Size ||
            Read(reinterpret_cast<uint8_t*>(&After), Address, sizeof(After)) != sizeof(After) ||
            std::memcmp(&Header, &After, sizeof(Header)) || std::memcmp(Mips.data(), AfterMips.data(), Size)) return {};
        std::string Key;
        AppendValue(Key, Address);
        Append(Key, &Header, sizeof(Header));
        Append(Key, Mips.data(), Size);
        return Key;
    }
}
