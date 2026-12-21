# How cw_mapkit becomes a simple Greyhound plugin

> **Status (2026-11):** this plugin now exists as `plugins/cold-war-mapkit/` (manifest `plugin.json`,
> schema `greyhound-plugin-v1`), run by Greyhound's plugin host: `Greyhound.exe plugin run cold-war-mapkit <command>`,
> GUI menu item "Map Kit..." = `serve`. The plan below is the original proposal; it chose `tools/cold_war/mapkit/`,
> the plugin host replaced that with `plugins/<id>/`.
>
> * Done: item 1 / order step 1 (hardcoded paths removed: Greyhound exe, brush tools, capture tools (vendored as
>   `vendor/cw_terrain_surfaces.py`), cache and exports under `GREYHOUND_PLUGIN_DATA`); order step 5 in its plugin form
>   (folder, manifest with commands and the menu item; `Greyhound.exe plugin run` replaces a dedicated `mapkit` verb).
>   Native viewer is looked up in `bin/cw_view.exe` first, then `cw_view/target/release/`.
> * Not done: items 2-5 (memory reads still in mapkit, multi-process model export, meshoptimizer still optional and
>   missing from the bundled runtime, the Greyhound CLI flags), order step 6 (CI build of `cw_view.exe` into `bin/`).
>   `pause` / `resume` are launcher buttons only (resume = `prepare`), not CLI commands.

Greyhound has no plugin API, and it does not need one. It already ships a folder of tools and a bundled Python
runtime, and it already runs those tools from its own code. Mapkit can ride on exactly that.

## What Greyhound already gives us (verified in the repo)

| Piece | Where | Why it matters |
| --- | --- | --- |
| Bundled Python runtime with NumPy, SciPy, Pillow | `tools/runtime/python.exe` | mapkit needs NumPy (and SciPy for terrain). No separate Python install. |
| Tools folder mirrored into every install, inventoried by `tools/manifest.json` | `tools/<game>/<task>/`, `tools/shared/runtime/package_runtime.py` | Drop a folder in, list it, it ships. |
| Native code that launches a bundled script | `assets/CoDAssets.cpp` (`tools\<script>`), `shared/CWRadiantExport.h` (`export_brushes.py` with `-I`) | The "run a plugin" mechanism exists. Mapkit is one more script. |
| A CLI with a command table | `cli/AssetCli.cpp` (`commands`: assets list/export/export-splines/export-map, superterrain, placements) | A `mapkit` command can be listed next to those. |
| Stable machine-readable output | `--json`, `greyhound-cli-result-v1` | Mapkit already talks to Greyhound only through this. |

## Proposed shape

```
tools/cold_war/mapkit/
    mapkit.py             # CLI entry (prepare, status, pause, resume, clear, logs, serve)
    mapkit_core/          # the pipeline, unchanged
    launcher.html         # the Prepare / Pause / Resume / Detect page
    viewer/               # web viewer (optional)
    bin/cw_view.exe       # native viewer, 9 MB, built in CI
```

* **CLI verb:** `Greyhound.exe mapkit prepare|status|pause|resume|clear|serve|view`. It only starts
  `tools/runtime/python.exe -I tools/cold_war/mapkit/mapkit.py ...`, the same way export_brushes.py is started today.
* **GUI:** one menu item, "Map Kit...", that runs `mapkit serve` and opens the launcher page.
* **Cache:** one folder owned by Greyhound (for example next to its exported files), with the existing Clear cache
  buttons. Still no images, ever.
* **Packaging:** add the folder to `manifest.json`; `package_runtime.py` and `verify_runtime.py` pick it up.

## What has to change in mapkit first (the real work)

These are the things that make it "mine" instead of "Greyhound's":

1. **Hardcoded paths.** `GREYHOUND_EXE`, `CW_CAPTURE_TOOLS` (a TerrainReconstructor checkout under
   the author's own folder) and the brush tools path become paths relative to the install.
2. **Direct game-memory reads.** Mapkit reads the map hash and the camera itself (`cw_terrain_surfaces`, plus the
   offsets `CLIP_ROOT_RVA=0x1A109E60` and frame root `0x17c43698`). These belong inside Greyhound next to its other
   game layouts. Best fix: add `Greyhound.exe superterrain --map-info --json` (map hash, terrain present or not,
   camera pose) and have mapkit stop touching memory. That also fixes the "terrain layout differs on this map" crash class.
3. **Model export belongs inside Greyhound, in one process.** Mapkit currently starts several Greyhound processes
   side by side only because each one spends about 6 s attaching to the game and exports its models one at a time
   (measured: about 12 models/s across 3 processes). A native batch export, one attach and an internal worker pool,
   with `--no-model-images` honored, would replace all of that. It could also hand back the compact mesh directly,
   which removes the CAST write, read and delete round trip.
4. **Missing Python package.** `meshoptimizer` (used for LOD tiers) is not in the bundled runtime. Either vendor the
   wheel, or move LOD generation into `cw_view` (Rust already has the crate).
5. **Greyhound options we need, not workarounds.**
   * A capture-only flag for the clip-map export. Today `--cw-radiant-brushes` also runs the full Radiant prefab
     conversion, which took more than 8 minutes on a 125k-placement map when mapkit only needs the captured data.
   * `--no-model-images` must be honored together with `--model-batch-root` (it exports every texture today).
   * A real exit code or message when a capture is partial. Exit 4 with `attaching to a supported game` was how
     truncated captures of a busy game looked.

## Order of work

1. Remove hardcoded paths and make everything relative (small, safe).
2. Move map hash and camera into a Greyhound CLI command (small C++ change, large cleanup).
3. Vendor or replace meshoptimizer.
4. Add the capture-only flag and fix the batch-root image bug (small C++ changes).
5. Add `tools/cold_war/mapkit/` to the manifest, add the CLI verb and menu item, add a verify check.
6. CI builds `cw_view.exe` and drops it in `bin/`.

Nothing in this needs a plugin loader, a stable ABI or a new UI framework.
