// cw_terrain_bake (2026-12-10): the terrain lift bake of terrain_lift.py, every tile in ONE run.
// The older cw_terrain_harness.exe compiled the whole terrain shader for every tile (2 - 4 minutes each) and ran it on WARP, Windows'
// software renderer (on the CPU: ~14 minutes a 4,096 x 4,096 tile on Tundra). This one compiles once, runs on the graphics card when there
// is one (WARP otherwise, or when asked), and feeds each tile's bake constant (Cold War's generic constant 0: start x / y, sample step x / y)
// through a constant buffer instead of the shader source. Work goes out in strips of rows so no single GPU job runs long enough for Windows'
// 2-second GPU timeout.
// usage: cw_terrain_bake HARNESS.hlsl BINDINGS.txt TILES.txt OUT_DIR [hardware|warp]
//   BINDINGS.txt lines: <register> <width> <height> <srgb 0|1> <mips 0|1> <raw RGBA8 path>   (as cw_terrain_harness)
//   TILES.txt lines:    <name> <width> <height> <g0.x> <g0.y> <g0.z> <g0.w>   (the four uint bits of generic constant 0)
//   writes OUT_DIR\<name>\vt0.f32 and vt2.f32 (float4 per sample, row after row); prints one line per tile.
// The shader reads cbuffer CwBakeTile : register(b13) { uint4 cwTileGeneric0; uint4 cwTileBase; }  (base.xy = first sample of the strip,
// base.zw = the tile's width / height).
#include <windows.h>
#include <d3d11.h>
#include <d3dcompiler.h>
#include <dxgi.h>
#include <wrl.h>
#include <chrono>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <sstream>
#include <stdexcept>
#include <string>
#include <vector>
using Microsoft::WRL::ComPtr;
namespace fs = std::filesystem;

static void check(HRESULT h, const char* what) { if (FAILED(h)) throw std::runtime_error(std::string(what) + " failed: " + std::to_string((unsigned)h)); }

static std::vector<char> load(const fs::path& p)
{
    std::ifstream f(p, std::ios::binary | std::ios::ate);
    if (!f) throw std::runtime_error("cannot read " + p.string());
    std::vector<char> b((size_t)f.tellg());
    f.seekg(0);
    f.read(b.data(), b.size());
    return b;
}

struct Tile { std::string name; unsigned w, h; unsigned g[4]; };
struct alignas(16) TileConstants { unsigned g0[4]; unsigned base[4]; };

static double seconds(std::chrono::steady_clock::time_point t0)
{
    return std::chrono::duration<double>(std::chrono::steady_clock::now() - t0).count();
}

int main(int argc, char** argv)
{
    try {
        if (argc != 5 && argc != 6) throw std::runtime_error("usage: cw_terrain_bake HARNESS.hlsl BINDINGS.txt TILES.txt OUT_DIR [hardware|warp]");
        fs::path source = argv[1], bindings = argv[2], tilesFile = argv[3], out = argv[4];
        std::string want = argc == 6 ? argv[5] : "hardware";
        auto t0 = std::chrono::steady_clock::now();

        ComPtr<ID3D11Device> device;
        ComPtr<ID3D11DeviceContext> context;
        D3D_FEATURE_LEVEL level = D3D_FEATURE_LEVEL_11_0;
        std::string used = "warp";
        if (want != "warp" && SUCCEEDED(D3D11CreateDevice(nullptr, D3D_DRIVER_TYPE_HARDWARE, nullptr, 0, &level, 1, D3D11_SDK_VERSION, &device, nullptr, &context))) {
            used = "hardware";
            ComPtr<IDXGIDevice> dx;
            ComPtr<IDXGIAdapter> ad;
            DXGI_ADAPTER_DESC desc = {};
            if (SUCCEEDED(device.As(&dx)) && SUCCEEDED(dx->GetAdapter(&ad)) && SUCCEEDED(ad->GetDesc(&desc))) {
                char name[256] = {};
                WideCharToMultiByte(CP_UTF8, 0, desc.Description, -1, name, sizeof(name) - 1, nullptr, nullptr);
                used += std::string(" (") + name + ")";
            }
        } else {
            check(D3D11CreateDevice(nullptr, D3D_DRIVER_TYPE_WARP, nullptr, 0, &level, 1, D3D11_SDK_VERSION, &device, nullptr, &context), "D3D11CreateDevice(WARP)");
        }
        std::cout << "device " << used << std::endl;

        ComPtr<ID3DBlob> code, errors;
        std::wstring wide = source.wstring();
        HRESULT hr = D3DCompileFromFile(wide.c_str(), nullptr, D3D_COMPILE_STANDARD_FILE_INCLUDE, "cs_main", "cs_5_0",
                                        D3DCOMPILE_OPTIMIZATION_LEVEL1, 0, &code, &errors);
        if (errors) std::cerr << (const char*)errors->GetBufferPointer();
        check(hr, "D3DCompileFromFile");
        ComPtr<ID3D11ComputeShader> shader;
        check(device->CreateComputeShader(code->GetBufferPointer(), code->GetBufferSize(), nullptr, &shader), "CreateComputeShader");
        std::cout << "compiled once in " << seconds(t0) << " s" << std::endl;

        std::vector<ComPtr<ID3D11ShaderResourceView>> views(32);
        std::ifstream list(bindings);
        std::string line;
        while (std::getline(list, line)) {
            if (line.empty()) continue;
            std::istringstream s(line);
            unsigned reg, w, h, srgb, mips;
            std::string path;
            s >> reg >> w >> h >> srgb >> mips;
            std::getline(s >> std::ws, path);
            auto bytes = load(path);
            if (bytes.size() != (size_t)w * h * 4) throw std::runtime_error("raw size mismatch: " + path);
            D3D11_TEXTURE2D_DESC d = {};
            d.Width = w; d.Height = h; d.MipLevels = mips ? 0 : 1; d.ArraySize = 1;
            d.Format = srgb ? DXGI_FORMAT_R8G8B8A8_UNORM_SRGB : DXGI_FORMAT_R8G8B8A8_UNORM;
            d.SampleDesc.Count = 1; d.Usage = D3D11_USAGE_DEFAULT;
            d.BindFlags = D3D11_BIND_SHADER_RESOURCE | (mips ? D3D11_BIND_RENDER_TARGET : 0);
            d.MiscFlags = mips ? D3D11_RESOURCE_MISC_GENERATE_MIPS : 0;
            ComPtr<ID3D11Texture2D> texture;
            if (mips) {
                check(device->CreateTexture2D(&d, nullptr, &texture), "CreateTexture2D");
                context->UpdateSubresource(texture.Get(), 0, nullptr, bytes.data(), w * 4, 0);
            } else {
                D3D11_SUBRESOURCE_DATA init = {bytes.data(), w * 4, 0};
                check(device->CreateTexture2D(&d, &init, &texture), "CreateTexture2D");
            }
            check(device->CreateShaderResourceView(texture.Get(), nullptr, &views[reg]), "CreateShaderResourceView");
            if (mips) context->GenerateMips(views[reg].Get());
        }

        ComPtr<ID3D11SamplerState> samplers[2];
        for (int i = 0; i < 2; ++i) {
            D3D11_SAMPLER_DESC sd = {};
            sd.Filter = D3D11_FILTER_MIN_MAG_MIP_LINEAR;
            sd.AddressU = sd.AddressV = sd.AddressW = i ? D3D11_TEXTURE_ADDRESS_WRAP : D3D11_TEXTURE_ADDRESS_CLAMP;
            sd.MaxLOD = D3D11_FLOAT32_MAX;
            check(device->CreateSamplerState(&sd, &samplers[i]), "CreateSamplerState");
        }
        D3D11_BUFFER_DESC bd = {};
        bd.ByteWidth = sizeof(TileConstants); bd.Usage = D3D11_USAGE_DEFAULT; bd.BindFlags = D3D11_BIND_CONSTANT_BUFFER;
        ComPtr<ID3D11Buffer> cb;
        check(device->CreateBuffer(&bd, nullptr, &cb), "CreateBuffer(constants)");
        D3D11_QUERY_DESC qd = {D3D11_QUERY_EVENT, 0};
        ComPtr<ID3D11Query> done;
        check(device->CreateQuery(&qd, &done), "CreateQuery");

        std::vector<Tile> tiles;
        std::ifstream tf(tilesFile);
        while (std::getline(tf, line)) {
            if (line.empty()) continue;
            std::istringstream s(line);
            Tile t;
            s >> t.name >> t.w >> t.h >> t.g[0] >> t.g[1] >> t.g[2] >> t.g[3];
            if (!s || t.w == 0 || t.h == 0) throw std::runtime_error("bad tile line: " + line);
            tiles.push_back(t);
        }
        std::cout << "tiles " << tiles.size() << std::endl;

        std::vector<ID3D11ShaderResourceView*> raw(32);
        for (int i = 0; i < 32; ++i) raw[i] = views[i].Get();
        ID3D11SamplerState* sampler[2] = {samplers[0].Get(), samplers[1].Get()};
        context->CSSetShader(shader.Get(), nullptr, 0);
        context->CSSetShaderResources(0, 32, raw.data());
        context->CSSetSamplers(0, 2, sampler);
        ID3D11Buffer* cbs[14] = {};
        cbs[13] = cb.Get();
        context->CSSetConstantBuffers(0, 14, cbs);

        const unsigned STRIP = used == "warp" ? 4096u : 64u;          // rows per GPU job (WARP has no timeout)
        for (const Tile& t : tiles) {
            auto tt = std::chrono::steady_clock::now();
            ComPtr<ID3D11Texture2D> targets[3], staging[3];
            ComPtr<ID3D11UnorderedAccessView> uavs[3];
            for (int i = 0; i < 3; ++i) {
                D3D11_TEXTURE2D_DESC d = {};
                d.Width = t.w; d.Height = t.h; d.MipLevels = 1; d.ArraySize = 1;
                d.Format = DXGI_FORMAT_R32G32B32A32_FLOAT; d.SampleDesc.Count = 1;
                d.Usage = D3D11_USAGE_DEFAULT; d.BindFlags = D3D11_BIND_UNORDERED_ACCESS;
                check(device->CreateTexture2D(&d, nullptr, &targets[i]), "CreateTexture2D(out)");
                check(device->CreateUnorderedAccessView(targets[i].Get(), nullptr, &uavs[i]), "CreateUnorderedAccessView");
                d.Usage = D3D11_USAGE_STAGING; d.BindFlags = 0; d.CPUAccessFlags = D3D11_CPU_ACCESS_READ;
                check(device->CreateTexture2D(&d, nullptr, &staging[i]), "CreateTexture2D(staging)");
            }
            ID3D11UnorderedAccessView* outputs[3] = {uavs[0].Get(), uavs[1].Get(), uavs[2].Get()};
            context->CSSetUnorderedAccessViews(0, 3, outputs, nullptr);
            for (unsigned y = 0; y < t.h; y += STRIP) {
                unsigned rows = (t.h - y < STRIP) ? t.h - y : STRIP;
                TileConstants c = {{t.g[0], t.g[1], t.g[2], t.g[3]}, {0u, y, t.w, t.h}};
                context->UpdateSubresource(cb.Get(), 0, nullptr, &c, 0, 0);
                context->Dispatch((t.w + 7) / 8, (rows + 7) / 8, 1);
                context->End(done.Get());
                while (context->GetData(done.Get(), nullptr, 0, 0) == S_FALSE) Sleep(1);          // one strip at a time: no 2-second job
            }
            ID3D11UnorderedAccessView* none[3] = {};
            context->CSSetUnorderedAccessViews(0, 3, none, nullptr);
            fs::path dir = out / t.name;
            fs::create_directories(dir);
            for (int i : {0, 2}) {
                context->CopyResource(staging[i].Get(), targets[i].Get());
                D3D11_MAPPED_SUBRESOURCE m;
                check(context->Map(staging[i].Get(), 0, D3D11_MAP_READ, 0, &m), "Map");
                std::ofstream f(dir / ("vt" + std::to_string(i) + ".f32"), std::ios::binary);
                for (unsigned r = 0; r < t.h; ++r) f.write((const char*)m.pData + (size_t)r * m.RowPitch, (std::streamsize)t.w * 16);
                context->Unmap(staging[i].Get(), 0);
            }
            std::cout << "tile " << t.name << " " << t.w << "x" << t.h << " " << seconds(tt) << " s" << std::endl;
        }
        std::cout << "ok " << seconds(t0) << " s" << std::endl;
        return 0;
    } catch (const std::exception& e) {
        std::cerr << e.what() << "\n";
        return 1;
    }
}
