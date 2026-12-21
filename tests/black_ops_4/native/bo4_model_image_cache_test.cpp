#include "exporters/BO4ModelImageSnapshot.h"
#include <cassert>
#include <chrono>
#include <filesystem>
#include <iostream>
#include <thread>

namespace fs = std::filesystem;
static void Write(const fs::path& Path, const std::string& Bytes)
{
    std::ofstream Out(Path, std::ios::binary); Out << Bytes; Out.close(); assert(Out.good());
}
static std::string Read(const fs::path& Path)
{
    std::ifstream In(Path, std::ios::binary);
    return {std::istreambuf_iterator<char>(In), std::istreambuf_iterator<char>()};
}

int main()
{
    using namespace ModelImageCache;
    _putenv_s("GREYHOUND_DISABLE_IMAGE_CACHE", "0");
    const auto Root = fs::temp_directory_path() / ("bo4-image-cache-" + std::to_string(
        std::chrono::steady_clock::now().time_since_epoch().count()));
    fs::create_directories(Root);
    const auto Source = (Root / "source.png").string();
    const auto Target = (Root / "target.png").string();
    const std::string Pixels("PNG\0alpha\xff\x80\0", 13);
    Write(Source, Pixels);
    assert(!Active);
    {
        Session Cache(4096, 2);
        assert(Active == &Cache);
        assert(!Cache.Restore("key", Target));
        Cache.Remember("key", Source);
        assert(Cache.Restore("key", Target));
        assert(Read(Target) == Pixels && Read(Source) == Pixels);
        // Independent files: editing the new copy must not modify its seed.
        Write(Target, "edited destination");
        assert(Read(Source) == Pixels);
        assert(Cache.Restore("key", Target) && Read(Target) == Pixels);
        // Same-size edits must invalidate, even without timestamps changing.
        Write(Source, std::string(Pixels.size(), 'x'));
        assert(!Cache.Restore("key", Target));
        assert(Cache.Stats.Invalidations == 1 && Cache.EntryCount() == 0);
        Cache.Remember("missing", Source);
        fs::remove(Source);
        assert(!Cache.Restore("missing", Target));
        Cache.Remember("missing", Source);
        assert(Cache.EntryCount() == 0);
        Write(Source, ""); Cache.Remember("empty", Source);
        assert(Cache.EntryCount() == 0);
        Write(Source, Pixels); Cache.Remember("valid", Source);
        // Failed target copy must fall back rather than count as a hit.
        const auto Hits = Cache.Stats.Hits;
        assert(!Cache.Restore("valid", (Root / "absent" / "bad.png").string()));
        assert(Cache.Stats.CopyFailures == 1 && Cache.Stats.Hits == Hits);
        Cache.Remember("two", Source); Cache.Remember("three", Source);
        assert(Cache.EntryCount() == 2 && Cache.BytesUsed() <= 4096);
        assert(!Cache.Restore("valid", Target)); // Oldest entry evicted.
        {
            Session Inner;
            assert(Active == &Inner && !Inner.Restore("two", Target));
        }
        assert(Active == &Cache);
        std::thread Worker([] { assert(!Active); }); Worker.join();
    }
    assert(!Active);
    { Session Fresh; assert(!Fresh.Restore("three", Target)); }
    { Session Tiny(2, 2); Tiny.Remember("key", Source); assert(Tiny.BytesUsed() == 0); }
    { Session None(4096, 0); None.Remember("key", Source); assert(None.EntryCount() == 0); }
    _putenv_s("GREYHOUND_DISABLE_IMAGE_CACHE", "1");
    { Session Disabled; assert(!Disabled.IsEnabled()); Disabled.Remember("key", Source);
      assert(!Disabled.Restore("key", Target) && Disabled.EntryCount() == 0); }
    _putenv_s("GREYHOUND_DISABLE_IMAGE_CACHE", "0");

    BO4GfxImage Header{};
    Header.NamePtr = 0x123456; Header.GfxMipsPtr = 0x2000; Header.GfxMipMaps = 1;
    Header.ImageFormat = 98;
    BO4GfxMip Mip{}; Mip.HashID = 0xabc; Mip.Width = Mip.Height = 1024; Mip.Size = 16384;
    const auto Reader = [&](uint8_t* Data, uint64_t Address, size_t Size) -> size_t
    {
        if (Address == 0x1000 && Size == sizeof(Header)) std::memcpy(Data, &Header, Size);
        else if (Address == 0x2000 && Size == sizeof(Mip)) std::memcpy(Data, &Mip, Size);
        else return 0;
        return Size;
    };
    const auto Identity = BO4Snapshot(0x1000, Reader);
    assert(!Identity.empty());
    Mip.HashID++; assert(BO4Snapshot(0x1000, Reader) != Identity); Mip.HashID--;
    Header.ImageFormat++; assert(BO4Snapshot(0x1000, Reader) != Identity); Header.ImageFormat--;
    Header.NamePtr++; assert(BO4Snapshot(0x1000, Reader) != Identity); Header.NamePtr--;
    Mip.Width--; assert(BO4Snapshot(0x1000, Reader) != Identity); Mip.Width++;
    Mip.HashID = 0; assert(BO4Snapshot(0x1000, Reader).empty()); Mip.HashID = 0xabc;
    Header.GfxMipMaps = 0; assert(BO4Snapshot(0x1000, Reader).empty());
    Header.GfxMipMaps = 33; assert(BO4Snapshot(0x1000, Reader).empty()); Header.GfxMipMaps = 1;
    Header.GfxMipsPtr = std::numeric_limits<uint64_t>::max() - 1;
    assert(BO4Snapshot(0x1000, Reader).empty()); Header.GfxMipsPtr = 0x2000;
    assert(BO4Snapshot(0x1000, [](uint8_t*, uint64_t, size_t) -> size_t {return 0;}).empty());
    int Calls = 0;
    assert(BO4Snapshot(0x1000, [&](uint8_t* Data, uint64_t Address, size_t Size)
    {
        const auto Result = Reader(Data, Address, Size);
        if (++Calls == 3) Data[0] ^= 1; // Mip list changed between reads.
        return Result;
    }).empty());
    Calls = 0;
    assert(BO4Snapshot(0x1000, [&](uint8_t* Data, uint64_t Address, size_t Size)
    {
        const auto Result = Reader(Data, Address, Size);
        if (++Calls == 4) Data[0] ^= 1; // Header changed between reads.
        return Result;
    }).empty());
    // Settings, semantic, alias, output format and snapshot must never collide.
    const auto Key = [&](std::string Snapshot, int Usage, int Semantic, std::string Patch,
                         std::string Format, std::string Alias)
    {
        AppendValue(Snapshot, Usage); AppendValue(Snapshot, Semantic);
        Append(Snapshot, Patch); Append(Snapshot, Format); Append(Snapshot, Alias); return Snapshot;
    };
    const auto Base = Key(Identity, 1, 42, "true", "PNG", "normal");
    Session Variants;
    Variants.Remember(Base, Source);
    assert(!Variants.Restore(Key(Identity, 2, 42, "true", "PNG", "normal"), Target));
    assert(!Variants.Restore(Key(Identity, 1, 43, "true", "PNG", "normal"), Target));
    assert(!Variants.Restore(Key(Identity, 1, 42, "false", "PNG", "normal"), Target));
    assert(!Variants.Restore(Key(Identity, 1, 42, "true", "DDS", "normal"), Target));
    assert(!Variants.Restore(Key(Identity, 1, 42, "true", "PNG", "other"), Target));
    assert(!Variants.Restore(Key(Identity + "new", 1, 42, "true", "PNG", "normal"), Target));
    assert(Key(Identity, 1, 42, "a", "bc", "d") != Key(Identity, 1, 42, "ab", "c", "d"));
    // Caller conversion contract: failed conversion never admits stale output.
    int Conversions = 0;
    const auto Attempt = [&](const std::string& K, bool Success)
    {
        if (Variants.Restore(K, Target)) return true;
        ++Conversions;
        if (!Success) return false;
        Write(Target, Pixels); Variants.Remember(K, Target); return true;
    };
    assert(!Attempt("failure", false));
    assert(Attempt("failure", true) && Conversions == 2);
    assert(Attempt("failure", true) && Conversions == 2);
    const auto BeforeFailedCopy = Conversions;
    // Recover through conversion if the cache seed was subsequently deleted.
    fs::remove(Target);
    assert(Attempt("failure", true) && Conversions == BeforeFailedCopy + 1);
    assert(Attempt("failure", true) && Conversions == BeforeFailedCopy + 1);
    fs::remove_all(Root);
    std::cout << "BO4 model image cache: scope, exact bytes/alpha, independent copies, bounds, bypass, stale target/source, settings/semantic/format/alias, failed conversion fallback passed\n";
}
