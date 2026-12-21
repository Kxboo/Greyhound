# cw_mapkit: per-map cache for Cold War maps, on top of Greyhound

## As a Greyhound plugin (`cold-war-mapkit`)

This folder is a Greyhound plugin (`plugin.json`). Run it from Greyhound's GUI (**Map Kit...**) or the command line:

    Greyhound.exe plugin run cold-war-mapkit serve        # launcher + web viewer on http://127.0.0.1:8770/ (runs in the background)
    Greyhound.exe plugin run cold-war-mapkit status       # what the game has loaded, what is cached
    Greyhound.exe plugin run cold-war-mapkit prepare      # build (or reuse) the cache for the loaded map
    Greyhound.exe plugin run cold-war-mapkit view         # native viewer (cw_view.exe) for the loaded map

Also `load`, `verify`, `clear`, `logs`, `label`; extra arguments are passed on (for example `prepare --force`).

* **Needs:** Black Ops Cold War running with a map loaded (Windowed or Borderless for the overlay), and Greyhound's bundled
  Python runtime (`tools/runtime/python.exe`, NumPy + SciPy). `meshoptimizer` is optional (distance tiers are skipped without it).
  Greyhound's brush tools (`tools/cold_war/brushes`) are used for collision.
* **No images, ever:** the cache holds meshes, terrain, collision, positions and text only. Textures are only written by the
  explicit "Export with Greyhound" feature, into `exports/` outside the cache.
* **Where things go:** the cache is `<GREYHOUND_PLUGIN_DATA>/cache` (Greyhound's per-plugin data folder); without the host it
  is `cache/` next to this file. Overrides: `CW_MAPKIT_CACHE`, `GREYHOUND_EXE`, `CW_BRUSH_TOOLS`, `CW_CAPTURE_TOOLS`,
  `CW_MAPKIT_PYTHON`, `VIEWER_PORT`.
* **Native viewer:** `bin/cw_view.exe` if shipped, else build `cw_view/` with `cargo build --release`.
* `vendor/cw_terrain_surfaces.py` is the read-only game reader, copied from TerrainReconstructor `tools/capture`.

The `.bat` files mentioned below belong to the standalone copy and are not part of the plugin; use `python mapkit.py ...`
or `Greyhound.exe plugin run cold-war-mapkit ...` instead.

### Where Map Kit stores things

By default inside Greyhound's export folder: `<export folder>\map_kit\cache` (saved maps and the shared model library) and
`<export folder>\map_kit\exports` (models exported from the viewer). Change Greyhound's export folder and Map Kit follows it.
To use another folder, open the launcher, **Where Map Kit stores things**, **Choose another folder...**; the box
*bring my saved maps along* moves the existing maps and exports there. If the folder changes and the old one still holds maps,
the launcher offers to move them. `CW_MAPKIT_CACHE` overrides the cache folder alone (development).

## About

A companion to Greyhound (it is not part of Greyhound's source). It calls the Greyhound CLI that is already on this
machine and reads the running game the same read-only way Greyhound's research tools do, then keeps one folder per map.

**What it exports (and nothing else):** unique models (most detailed LOD mesh = the game's LOD0, no textures), terrain surface, reflection probes /
lights / fx positions, brushes + collision, world mesh and its materials (text descriptions only), baked splines,
entities, vehicle assemblies. **No images or textures are exported or kept, ever.**

## Use

1. Start Cold War and load a map. Open `Open_Viewer.bat` (or `mapkit.bat serve`, then http://127.0.0.1:8770/).
2. The launcher shows the map in the game.
   * Cache found: **Open viewer**. Nothing is exported.
   * No cache: **Prepare this map** (first time only; roughly 1 model per second, so ~20 min for a big map).
3. **Clear cache** deletes that map's folder (or every map). **Keep it** and the map opens instantly next time.

Command line: `mapkit.bat status | prepare [--force] [--steps a,b] [--keep-source] | load | verify | clear [ID|--all] | label NAME | serve`

## Cache layout (`cache/<map_id>/`, map_id = `cw_<terrain header hash>`)

| folder | holds |
|---|---|
| `viewer/` | everything the viewer reads: meshes, tiers, scene, terrain, brushes, world, collision, entities |
| `source/` | small decoded data (placement table, spline controls, brush `.map` prefabs, catalog) |
| `manifest.json` | each step's status, timing, counts |
| `_work/` | scratch, deleted at the end of every run |

`--keep-source` additionally keeps the exported CAST models and the full-resolution terrain grids.

## Steps (all resumable)

`pools` -> `placements` -> `vehicles` -> `models` -> `splines` -> `terrain` -> `brushes` -> `world` -> `pack`

| step | how |
|---|---|
| pools | `Greyhound superterrain --list-pools` |
| placements | `Greyhound placements --non-static`; the 100 MB raw JSON is compacted and deleted |
| vehicles | pool 0xD4 assembly records read from memory |
| models | `Greyhound assets export --type model --names-file ... --all-lods --no-model-images`, converted per batch, CAST deleted |
| splines | `assets export --type rawfile ... --cw-splines --cw-map-data`, then `assets export-splines`, merged to one mesh |
| terrain | `vendor/cw_terrain_surfaces.py` decode (about 1 s; from TerrainReconstructor `tools/capture`) |
| brushes | `assets export --type rawfile --name cw_pool_018_clip_map_headers --cw-radiant-brushes ...` + Greyhound's clip-mesh decoder |
| world | gfx_map pool read from memory; materials via `assets export --type material --material-metadata-only` |
| pack | scene / instance buffers, distance tiers (meshoptimizer is bundled in `tools\runtime`) |

## Known limits

* Memory offsets (gfx_map, assemblies, camera) are measured on the current Cold War build; a game update can move them.
  The world step validates the layout and fails loudly instead of writing a wrong mesh.
* Animated scene props (scriptbundle pool) and per-preset vehicle variants are only partly generic.
* Collision meshes are candidate geometry (Greyhound's decoder), not verified clip data.
* Paths to Greyhound and the tools are worked out in `mapkit_core/common.py` relative to this folder (env overrides: `GREYHOUND_EXE`, `CW_CAPTURE_TOOLS`, `CW_BRUSH_TOOLS`, `CW_MAPKIT_CACHE`).

## Native viewer (cw_view, Rust + wgpu)

`cw_view/` is a native viewer for the same cache (`cargo build --release`, about 1 minute). Run `Open_Native.bat`, or press
**Open fast native viewer** on the launcher. Why: the browser spends about 16 ms of CPU per frame submitting ~2,400 draw calls;
cw_view spends about 3.5 ms (culling 0.2 ms, 1,150 instanced draws), picks the high-performance GPU on hybrid laptops, and
reads the game camera straight from memory (no HTTP).

* Overlay: always on top, never takes focus (`WS_EX_NOACTIVATE`), topmost re-asserted every second.
  Cold War must be Windowed or Borderless: no normal window can sit above an exclusive-fullscreen game.
* Keys (global Ctrl+Shift chords work while the game has focus; plain keys when the window has focus):
  `F` follow game camera / free camera (WASD QE, right-drag, wheel = speed), `1` models `2` terrain `3` world `4` splines `5` foliage,
  `B` overlay on/off, `[` `]` detail distance, `-` `=` draw distance, `Esc` / Ctrl+Shift+Q quit.
* Flags: `--map ID`, `--mini` (small window, foliage hidden, 45 fps cap), `--normal` (ordinary window), `--fps N`,
  `--uncapped`, `--bench --exit-after SECONDS` (prints CPU/GPU timings).
* Same menu as the web viewer, in the side panel (`M` hides it; the small window starts with it hidden): budget meter against the BO3 limit,
  camera and eye offset, performance and detail distances, cuts (foliage radius, thin, count splines, apply to all), source filters,
  all layers (model classes, splines, terrain, markers, brushes, world mesh, world vertices, collision, unexported), world surfaces
  (colour by class / technique / flags / mover, class and technique filters), entities by class, vehicle assemblies (a part's **show**
  button floats it at a fixed spot and flies the free camera to it), the models table (tint, drop, export keep list), per-class totals,
  and the map cache panel (size, clear).
* Selection is exact: a click is a ray cast against the triangles that were actually drawn last frame (the detail level on screen, the visible instances, the camera of that frame); the nearest hit wins. Wire and translucent layers and point markers only count when they are in front of the nearest surface. Hovering shows a blue outline and a tip with the name and distance; clicking the same spot again steps to the next thing behind it. `--selftest` checks the picker against a brute-force ray cast.
* Click selects (models, world surfaces with material settings, collision, entity boxes and points, markers, brush layers, splines, terrain):
  info panel, hide this / hide all / hide material / hide class, "also under the cursor" list, hidden list with show / show all.
* The pack step also writes `meshpack.bin` + `meshpack.json` (one file with every mesh) so cw_view loads in about 2 s instead of ~15 s.
* Flags for testing: `--selftest` (headless checks of filters, budget and picking), `--show brush,collision,entities,markers,wpoints,nofollow`.

## Vistas and placeholder models (native viewer)

Big Warzone-style maps place huge stand-in models (vista cities, `sgon_*` blocks, far-hill mattes, vehicle clusters) on top of
the real placements they replace in the game. Greyhound does not decode the game's replacement rules, so the viewer infers it:
a stand-in is a placement of a stand-in-looking model (name contains vista, matte, proxy, cluster, sgon_, roughout, capsule ...)
or a huge single-use model, with at least 8 (named) or 300 (unnamed) placements of other models inside its bounds.

* Shown only when the camera is farther than a switch distance (about 35% of its size, 1.5 km to 12 km); closer in, the real
  placements show instead, so nothing overlaps. A 10% band either side stops flicker.
* Layers tab, "Placeholder models": swap by distance / always show / always hide, a switch-distance multiplier, and a list with
  a "go" button for each. Clicking one in the view says what it stands in for.
* Vista models are their own class ("Vistas / distant backdrops") and drop to reduced detail sooner. Foliage cuts (radius, thinning)
  also apply to vista foliage.
* Maps without stand-ins (mp_amerika, the mall map) simply show none.

## Quality-of-life features (native viewer)

**Find tab:** search models by part of a name (counts, "go" to the nearest one, show only the matches, drop them all, tick them for
export), go to x y z, search entities by class or name, camera bookmarks (saved per map), cut plans (save and load named sets of
dropped models, hidden placements, radius and thinning), and "Fly to where I am in the game".

**Export with Greyhound:** tick models in Find (or press "Export with Greyhound" on a selected model), then Export chosen. The mapkit
server asks Greyhound to export them from the running game: every LOD, with materials and an `_images` folder, into
`<plugin data>/exports/<map>/<time>/` (`GREYHOUND_PLUGIN_DATA`, or this folder; outside the cache, so clearing a map never deletes it). LOD0 is the most detailed mesh unless you
untick that option; a bulk layout puts `_images` inside each model's folder. Cold War must be on the same map; if it is not, the
viewer says which map to load. Nothing from an export is loaded into the viewer or kept in the cache, which still never holds a texture.
`export_info.json` in the folder lists what was exported, what failed and the LOD numbering used.

**Camera and tools:** `<` `>` buttons or Backspace go back and forward through camera positions; R measures (click two points, shows
metres, flat distance and height); F12 or the Screenshot button saves a PNG to `<mapkit>/screenshots/`; Ctrl+Z / Ctrl+Y undo and redo
hide, drop and show; "Colour by" (Layers tab) can colour models by class, triangle cost or source. The Budget tab lists the most
expensive models (placements x triangles) with go and drop buttons.

**Remembered per map:** layers, distances, cuts, colour mode, tab and bookmarks are saved to `<cache>/<map>/viewer/viewer_state.json`.

**Launcher:** Copy support report (versions, every map's steps and errors, the last log lines), sort saved maps, rename a map, Check
files, Copy log, Pause / Stop / Resume, and a note on how to finish an incomplete map.
