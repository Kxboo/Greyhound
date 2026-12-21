# Plug-in binaries: where each one comes from

`bin\` folders are git-ignored, so a GitHub clone does not have them. The full release zip does.

| File | Used by | In git? | How a clone gets it | Origin / licence |
|---|---|---|---|---|
| `bo4-offline-export\bin\bo4_reader.dll` | BO4 plug-in, BO4 drop box, Cold War offline export | no | fetch script (binary only, no source here) | unknown: no source and no version info in this repo |
| `cold-war-mapkit\bin\cw_view.exe` | native map viewer | no | fetch script, or `cd plugins\cold-war-mapkit\cw_view` then `cargo build --release` | this project (Rust source in `cw_view`) |
| `cold-war-mapkit\bin\fx\cw_fx_export.exe` | effects of maps | no | fetch script, or `powershell -File plugins\cold-war-mapkit\fx_src\build.ps1 -Install` (.NET Framework csc; needs the two DLLs below) | this project: source `cold-war-mapkit\fx_src\cw_fx_export.cs` (rebuilds the shipped tool exactly) |
| `cold-war-mapkit\bin\fx\HydraX.Library.dll`, `PhilLibX.dll` | effect decoder | no | fetch script (release zip) | third party, by Philip/Scobalula: HydraX (GPL-3.0, https://github.com/Scobalula/HydraX) and PhilLibX (MIT, https://github.com/Scobalula/PhilLibX); notices in `cold-war-mapkit\fx_src\THIRD_PARTY_NOTICES.txt`, shipped beside the DLLs |
| `cold-war-bo3-materials\cwbo3\terrain_shader\bin\cw_terrain_bake.exe` | terrain lift (off by default) | no | fetch script, or `cwbo3\terrain_shader\harness_src\build.ps1` (Visual Studio C++ tools) | this project |
| `...\bin\cw_terrain_harness.exe` | terrain lift tests (off by default) | no | fetch script only | unknown: no source in this repo |
| `package_index\*.wni` (next to `Greyhound.exe`) | asset names, every export | no | fetch script | name tables shipped with Greyhound; origin of this copy not documented here |

## Get them in a clone
1. Build Greyhound as usual (so `src\WraithXCOD\x64\Release` exists), then in PowerShell from the repo root:
   `powershell -ExecutionPolicy Bypass -File tools\fetch_plugin_bins.ps1`
2. No published release yet, or no internet: download a full release zip and run `... -File tools\fetch_plugin_bins.ps1 -From <the zip>`.
3. It checks the SHA-256, never overwrites a file you already have (add `-Force` to replace), and each plug-in's Check says what is still missing.