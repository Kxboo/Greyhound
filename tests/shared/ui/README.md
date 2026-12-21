# Preview UI checks

Run from the repository root:

```powershell
node tests/shared/ui/preview_transport_test.cjs
node tests/shared/ui/preview_mock_test.cjs
node tests/shared/ui/library_grid_test.cjs
node tests/shared/ui/terrain_mock_test.cjs
node tests/shared/ui/appearance_mock_test.cjs
node tests/shared/ui/settings_usability_test.cjs
node tests/shared/ui/library_columns_test.cjs
```

The transport check uses Node's built-in assertions and has no package dependencies. The browser check requires the `playwright` package and installed Microsoft Edge; set `NODE_PATH` to the existing package directory if it is not on Node's module path. It starts a temporary loopback server and a headless browser, then closes both. It does not attach to a game, export files, or change native Greyhound settings.

The browser fixture deliberately contains three model parts with the same material name: two reference different color textures and one has no available texture. The image fixture contains transparent pixels. The checks cover:

- Automatic preview on click and keyboard navigation (including uncached rows), focused-row identity and preserving multiple export selections.
- Duplicate-name texture slots, neutral fallback, missing-texture count and decoded image display.
- Orbit, zoom, fit, canvas resize and recovery after graphics context loss.
- List, Split and Viewer layouts, draggable divider and persistent layout settings.
- Pop-out replay, resizable secondary view, closing to dock, and an asset completed in the pop-out before focus changes in the main list.
- A newer focus or game unload overtaking a pending decode.
- Bounded buffer assembly, stale generations and replay transfers, incomplete or invalid geometry and image bounds, and the shared-buffer path.

Set `PREVIEW_SCREENSHOT_DIR` to an output directory to save model and image screenshots during the browser check. The fixture validates frontend behavior; game-specific decoding and LOD fallback require the native preview data checks and real game smoke tests.

`preview_native_smoke.cjs` is an explicit integration check for a caller-owned Greyhound instance launched with WebView remote debugging. It accepts a CDP endpoint, the verified native process ID and an output directory. It reads the running game, temporarily enables model and image rows, previews assets, closes its own pop-out through the native window close path, and unloads Greyhound's asset library; it never exports or closes the game. The caller must snapshot and restore Greyhound settings and owns application shutdown. Optional `NATIVE_PREVIEW_MODEL` and `NATIVE_PREVIEW_IMAGE` pick exact names among the first 100 sorted rows. It saves screenshots and `native-ui-smoke.json`.

The appearance check covers the Classic palette plus Midnight, Forest, Cobalt,
Parchment and Plum; custom hex colors and per-color resets; navigation placement;
type, spacing and shape controls; persistence and appearance-only reset; virtual
row geometry and keyboard navigation; and appearance updates in detached previews.
Set `APPEARANCE_SCREENSHOT_DIR` to save desktop and narrow-window screenshots.
`APPEARANCE_UI_ROOT` can select a staged UI directory for release verification.
The settings usability check covers grouped section order, keyboard navigation,
clickable toggle labels, named controls and pressed states, and the compact section
picker. It checks every settings card at 600/800 pixels with 120% text size and all
four navigation positions. Set `SETTINGS_SCREENSHOT_DIR` for screenshots and
`SETTINGS_UI_ROOT` to check a staged UI directory.
The library-column check verifies all nine category labels, header alignment and
preview bounds at three window sizes, all fonts, three text sizes and split extremes.
Set LIBRARY_SCREENSHOT to save a screenshot.

The Grid layout is the default rendered asset library, with 12 cards per page. A fresh game load opens Models when available. Search and type filters reset paging; selection is preserved across pages. Inspect or double-click opens the existing viewer, and Back to grid restores the current page. Other layouts remain selectable and persist. Existing saved layouts migrate to Grid once.

The grid check covers rendered pixels, 12 distinct asset requests, the page limit, selection, keyboard page transitions, inspection and pop-out docking, stale results, failed decodes and retry, search, narrow layouts, last/empty pages, unload and persistence. Set LIBRARY_SHARED=1 to exercise the WebView shared-buffer path (including buffer release); the default checks chunked transfer. LIBRARY_UI_ROOT selects a staged UI and LIBRARY_SCREENSHOT saves the grid. The fixture uses the same test mesh for every model name; real model geometry is supplied by the native host. Thumbnail rendering reuses one WebGL context and releases geometry after drawing each card.
