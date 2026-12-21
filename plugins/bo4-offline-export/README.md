# Black Ops 4 offline export

Black Ops 4 read straight from the install's files (`Data\`, Battle.net's storage). The game does not run.

There are two ways in, and they share one reader (`bin\bo4_reader.dll`):

| where | what you get |
| --- | --- |
| **Greyhound's Library: the "Offline map" drop box** | The map's static models in Greyhound's own list: search, gallery, preview, Export selected / Export all in your model and image formats, plus **Map export → Export placements** and **Models from JSON** (the whole map's models in one batch). Host code: `src\WraithXCOD\WraithXCOD\games\black_ops_4\offline`. |
| **This plugin's page or command line** | A Black Ops 3 mod-tools package: `XMODEL_BIN`, PNG images and one GDT in which every material already has its BO3 `materialType`, texture slots, tints and constants, and optionally a gallery prefab. |

## What gets read, and how you can tell

Picking a map reads its zone, the shared zones it depends on and the indexes of their texture packs: about a minute.
Greyhound then shows which zone files were opened (hover the game chip; the plugin page lists them under "What was
read") and how many models and placements the map holds. Images are read one at a time, only when a preview or an
export needs them.

Not read yet: rigged models (listed, marked as placeholders, not exportable), animations, sounds, terrain, brushes.
Asset names are hashes in the files; Greyhound's Black Ops 4 name database resolves the ones it knows, the rest keep
their hash (`xmodel_<hash>`, `ximage_<hash>`). Material names are not in the offline read: a material is named by its
zone and index (`bo4_mat_...`).

Multiplayer and Blackout maps are listed but have only been checked on Zombies maps.

## Command line

```
Greyhound.exe plugin run bo4-offline-export open                 the selector page (http://127.0.0.1:8771/)
Greyhound.exe plugin run bo4-offline-export maps                 maps found in the install
Greyhound.exe plugin run bo4-offline-export scan zm_red          what a map holds, which zones were opened
Greyhound.exe plugin run bo4-offline-export export zm_red --count 200 [--prefix p_] [--install-to-bo3]
Greyhound.exe plugin run bo4-offline-export folders [--install DIR] [--bo3 DIR] [--out DIR]
```

Exports go to `<Greyhound export folder>\bo4_offline\<set>\`, laid out like the Black Ops 3 folder (`model_export`,
`texture_assets`, `source_data`, `map_source\_prefabs`), with `export_report.json` naming, for every material, the type
chosen and why. No asset-name prefix is added unless you ask for one. `--install-to-bo3` (the page's "Copy into Black
Ops 3") copies that tree into Black Ops 3 and runs `gdtdb /update`; it refuses while Radiant or the linker is open.
Keep the export folder path short: `export2bin` cannot open a path over 260 characters.

## How a material is translated

All BO3 knowledge is data in `rules\bo3_rules.json` (rebuild it with `tools\build_rules.py`); the code in
`offline\export.py` applies it, one `RULE` comment per rule:

1. **type-by-signature**: the type a finished port uses for the same BO4 family and authored inputs.
2. **type-by-inputs**: otherwise the stock BO3 techset of the same family whose inputs cover every authored slot.
3. **types-need-stock**: only techsets that a shipped BO3 material uses are candidates.
4. **spec-input**: a material whose specular mask matters moves to the type of the same line that has the input.
5. **techset-catalogue**: the type's own inputs give the GDT field, default image and image usage of each slot.
6. **stock-defaults**: an unused field takes the code image BO3's own materials of that type use most there.
7. **carry-defaults**: a BO4 engine default is carried by name only where BO3's materials use that image in that field.
8. **no-colour**: no colour input means black (transparent black on glass), never on decals.
9. **image-per-usage**: one image asset per usage; **spec-usage**: `_fullspec` types read a colour, others a mask.
10. **normal-z**: BO4 keeps gloss variance in a normal map's blue channel; blue is rebuilt from x and y.
11. **colour-alpha**: a colour map keeps its alpha when it carries anything.
12. **tint / constants / same-name constants**: colours go linear to sRGB; constants go to the GDT key of the same name
    or the key a port used for them.

## Files

```
bo4_offline.py        entry point (open, maps, scan, export, folders)
offline\reader.py     bo4_reader.dll bindings: install, map list, models, materials, images
offline\rules.py      rule data and name hashing
offline\export.py     models, images, GDT, gallery prefab, copy into BO3
offline\server.py     the selector page's local server; offline\worker.py reads one map per process
selector.html         the page
rules\                bo3_rules.json, known_names.txt.gz
bin\bo4_reader.dll    the reader (the BO3 compatibility translator's zone reader)
```
