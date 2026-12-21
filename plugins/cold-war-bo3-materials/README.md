# Cold War to Black Ops 3 materials

After a Cold War model or material export, Greyhound runs this plugin. It reads the material text files, images and model
files that were just exported and writes a Black Ops 3 set and, next to it, a package anyone can install:

```
<export folder>\black_ops_cw\bo3_materials\<set>\                 the set: source_data, texture_assets, model_export, map_source, material_report.json
<export folder>\black_ops_cw\bo3_materials\<set>_bo3_package\     READ ME.txt, install.bat, install.ps1, package.json, report\, and
    bo3\   laid out like the game folder: source_data\<set>.gdt, texture_assets\<set>\, model_export\<set>\,
           map_source\_prefabs\<set>\<set>_gallery.map (every model once), share\raw\... (custom material types, only when used)
```

Nothing is copied into Black Ops 3 by the plugin: that is what `install.bat` in the package is for. Turn the automatic run off
with `"exportgdt_bo3": "false"` in `greyhound.json`. Output of a background run: `plugin_data\cold-war-bo3-materials\plugin.log`.

**Start here to port a map:** `HOW TO PORT A MAP.md` (the whole route, step by step, what each step does, and what went wrong on the way).

## One switch in the Greyhound window

**Export for Black Ops 3** (Settings > Models, and a chip beside the export buttons when Cold War is loaded). On, it sets what a
BO3 package needs and greys out the options that would clash: model format XMODEL_EXPORT only (the plugin fixes it and makes the
XMODEL_BIN itself, see below), all LODs, textures
beside each model, material data on, images as PNG. Turning it off puts back what was selected before. With it on the export
waits for the package ("Building the Black Ops 3 package..."), and the finished job's **Open folder** button opens the package:
run `install.bat` there. Pick one model or a thousand: the package holds exactly what was exported.
Not yet run with the game: the switch, the locking and the hand-off were checked in the window's browser mock and through
`Greyhound.exe plugin run ... auto`; an export from the window with Cold War running has not been done since this was built.

## Commands

```
Greyhound.exe plugin run cold-war-bo3-materials <command> ...        (or: python cw_bo3.py <command> ...)

convert FOLDER [FOLDER ...] [--out DIR] [--name SET] [--no-package] [--zip]     exported folders -> set + package
live (--names-file FILE | --name N ... | --glob G ... | --all) [--set NAME] [--out DIR] [--greyhound EXE] [--largest-lod] [--zip] [--dry-run]
                                                                               the running game -> Greyhound export in BO3 model formats -> set + package
package SET_FOLDER [--name SET] [--out DIR] [--prefabs FOLDER] [--map FILE zm|mp] [--report FILE ...] [--zip]
                                                                               a set that exists (the offline map export's stage set) -> the same package
world [--set NAME] [--out DIR] [--cell N] [--zip]                              the world surfaces of the map loaded in the game (walls, floors, everything drawn
                                                                               that is not a model) -> pieces as BO3 models + materials + a prefab -> set + package
world --from FOLDER --materials FOLDER ... [--set NAME] [--out DIR]            the same from saved arrays (the offline map toolkit writes them from the game's files)
splines [--cache MAP_KIT_CACHE] [--set NAME] [--out DIR] [--cell N] [--zip]    the spline models of the loaded map (cables, pipes, rails), baked and merged into pieces
terrain [--set NAME] [--out DIR] [--budget N]                                  the terrain of the loaded map by the TIN method (the only terrain method for now), with its
                                                                               height error in the report -> a prefab of terrain patches + plain per-surface materials
map --name zm_NAME|mp_NAME --cache MAP_KIT_CACHE [--out DIR] [--parts ...]     EXPORT MAP TO BLACK OPS 3: placed models, world surfaces, splines and terrain as ONE package;
                                                                               its installer asks for the Black Ops III folder and creates the map from the game's template
share [--out DIR] [--with-tests]                                               this plugin as one zip for another user (3 MB; refuses if a file holds an absolute path)
```

`world` and `splines` read the running game through the Map Kit plug-in beside this one (`plugins/cold-war-mapkit`); both write a report
(`world_report.json` / `splines_report.json`) whose `not_exportable_yet` list says plainly what did not come out and why.

Map batches written with `--model-batch-root` are not converted automatically: use `convert`.

## The package and its installer

* `install.bat` (double-click) finds Black Ops III by itself, on any drive: Windows' list of installed programs, then every
  Steam library folder (`libraryfolders.vdf`, with the folder name from `appmanifest_311210.acf`), then the usual library
  folder names on every drive. Not found: a folder window asks, and that answer is remembered for the next package. Dragging
  the Black Ops III folder (or `BlackOps3.exe`) onto `install.bat` uses that one.
* It refuses while Radiant, the Launcher or the game run; keeps a copy of every file it would replace (`backup_<time>` in the
  package); copies only what is new or different; updates the asset database (`gdtdb /update`).
* `install.bat -FindOnly` shows the folder it would use, `-DryRun` what it would copy, `-Uninstall` removes what it added.
* `package.json` says what is inside, whether the package is self-contained, and counts absolute paths left in its text
  files (0: reports are written with folder paths cut down to names).
* A package made from an offline export that reused pictures of other sets in the install (`--share-images`) says so in
  `READ ME.txt` and `package.json`: it is complete only on the PC it was made on.

## What stays when a map's files are deleted

`knowledge\` keeps what each exported map taught, small enough to ship (wz_zoo: 1,987 models, 4,672 materials, 0.5 MB):

```
knowledge\maps\<map>.json.xz    per material the inputs as read (techset, textures by meaning, constants) and the result with today's rules;
                                per model its LODs, triangles and materials; what could not be reproduced
knowledge\index.json            every map's summary and one row per Cold War techset across all maps (types chosen, exact / approx)
knowledge\reviews.json          by hand: what was seen in Radiant, the cause, the rule that came of it

python tools\knowledge.py add <map> --corpus FILE [--live FILE] [--report gallery_report.json]     add or refresh a map
python tools\knowledge.py find <model, material or techset>                                         every map that has it and what became of it
python tools\corpus.py check                                                                        plan every material of every map again
```

A rule learned on a later map is checked against every earlier map without exporting anything again. The map export writes
the corpus file in its check step.

## What the export needs

* image names on (`exportimgnames`), so each material has its text file;
* images as PNG, TGA or TIFF (`exportimg`); DDS is not read. A slot whose image was not exported keeps the type's default
  and is listed under `missing_images`.

## Models

Model entries are written when the export contains XMODEL_BIN or XMODEL_EXPORT files (the switch above turns both on, with all
LODs). An export that has only CAST files is still used: `cwbo3\cast.py` turns each into an XMODEL_EXPORT, rigid, with no bones.
SEModel and the other formats are not read.

* One `xmodel.gdf` entry per model: `filename` is the most detailed level, then `mediumLod`, `lowLod`, `lowestLod`,
  `lod4File` .. `lod7File`. No LOD distances are written, so BO3 computes them from the meshes.
* Greyhound's LOD number is not used as the order (with `match_game_lod_index` it is the game's slot, and Cold War's
  highest slot is the most detailed). Levels are ordered by face count (XMODEL_EXPORT) or, with only XMODEL_BIN, by file
  size. A level with no faces (an impostor level) or not smaller than the one above it is left out and listed.
* An XMODEL_BIN is copied as it is. If a material it uses was renamed for BO3 (a name over 63 characters), the
  XMODEL_EXPORT of that level is used instead, with the name rewritten; with no XMODEL_EXPORT the model is flagged.
* `type` is `animated` when the XMODEL_EXPORT has more than one bone, else `rigid`.
* `model_report` in `material_report.json` lists every model: levels kept and left out, materials missing from the GDT.
* Checked so far: CAST models of a live capture, converted and packaged (six models, and single models through Greyhound's
  plugin runner). Not checked: XMODEL_BIN / XMODEL_EXPORT written by a live Greyhound export, and no model of a package has
  been compiled in Black Ops 3.

## How a type is chosen

`rules\cw_bo3_rules.json.gz` is data; `cwbo3\planner.py` applies it. Both are rebuilt by `tools\build_rules.py` and checked by
`tools\test_parity.py` (every Nuketown material must get the reviewed plan).

* Stock types only, except where no stock type has the inputs. Special-purpose types (sky, UI, 2D, effect, hair, eye,
  skin) are used only when a rule names them.
* Techsets with a captured shader use that shader: one premultiplied target = colour-only decal, `baseColorMap` =
  BO3 `baseTintMap`, foliage `alphaMap` baked into the colour alpha, and so on.
* Other techsets use their decoded surface class and bound inputs, and are always marked `approx` with a `REVIEW` flag.
* `exact` means every authored texture reached a slot of that meaning. It does not mean the result was seen in game.

## One translation, whoever runs it

Everything that decides how a Cold War material becomes a Black Ops 3 material is in this plugin: the rule file, the planner,
`cwbo3\convert.py` (`plan`, `refine`, `tint_hint`) and the material database. A Greyhound export and the offline map exporter
(the `cw_map_export` toolkit, through `cw_planner_bridge.py`) both call `convert.plan`; neither has rules of its own.

**The material database** (`rules\cw_material_db.json.xz`, 2.4 MB, optional; `cwbo3\matdb.py`). Greyhound's material text carries about five shader
constants and names 474 of the 1,110 materials of a wz_zoo capture only as `xmaterial_<hash>`. The database holds, for 174,846
Cold War materials (every zone of one install), the techset, the surface class and all constants, by name and by hash.
`convert.enrich()` fills each material from it before planning. Measured on the wz_zoo capture against the offline export of the
same materials (the toolkit's `tools\compare_live_offline.py`):

| | same BO3 type and same settings |
|---|---|
| Greyhound text only | 474 of 1,094 |
| text + database | 1,093 of 1,094 |

(Type, every setting and the tint bake compared. The one that differs is a decal of which the offline reader sees one of four
textures. 16 captured materials are not in the offline set and 2 are not in the database.)

Where the database and Greyhound disagree the database wins: in every case seen Greyhound's value was a row of zeros
(`specColorTint` on 82 materials, `useColorSpec` 7, `baseNormalHeight` 3). Without the file the plugin works as before.
`CWBO3_NO_MATERIAL_DB=1` ignores it; `CWBO3_MATERIAL_DB=<file>` uses another one. Rebuild it with `tools\build_material_db.py`
(needs the offline reader's `shared_mats\patched_constants.json` and `patched_surface.json`).

The file is packed so nothing is stored twice: one sorted text of names, per name an index into the techsets, classes and
constant sets, 63,591 distinct (constant, value) pairs for 1.1 million constants. The material hash is not stored: it is
FNV-1a 64 of the full name and 0x0FFFFFFFFFFFFFFF (ten exceptions are kept). 7.7 MB as plain gzip, 2.4 MB packed; every row
and every hash lookup reads back the same (`tools\pack_material_db.py --verify`).

**A material that is not in the database** (a later game version) still gets its surface class and its tint constant from its
techset when the database knows the techset from other materials: across the database the techset alone gives the class of
99.98 % of the materials and the tint constants of 100.00 % (each material left out in turn). On the wz_zoo capture, planned
as if every material were missing: tint applied as the database would for 1,085 of 1,108, against 1,051 from Greyhound's text
alone (`tools\test_techset_profile.py`). `CWBO3_NO_TECHSET_PROFILE=1` switches it off.

**Tint mode from the constant's name.** Cold War has three base-colour tint constants and Greyhound prints all three as
`colorTint`. Which one a material carries says how the shader applies it:

| constant | applied as | reviewed shaders that agree |
|---|---|---|
| `colorTint` | multiply (written to the GDT) | 99 of 99 |
| `colorTintSoftLight` | soft light (baked into the colour map) | 7 of 7 |
| `colorTintColorLight` | colour light (baked into the colour map) | 1 of 1 |

So a techset whose shader was never reviewed still gets the right tint mode when the database (or the zone record) names the
constant. Only a material known from Greyhound's text alone keeps the old fallback: tint applied as a multiply and flagged
(`CW_TINT_UNKNOWN=off` drops it instead). A material that carries two of them with one value (454 in the database, mostly
clutter and character materials) is treated the same way: undecided.

**Constants copied by name.** Layer scales, second-layer tint and the other constants a BO3 type takes under the Cold War name
are written for every family (`copy_named_constants`; `CW_COPY_CONSTANTS=off` switches it off).

**Specular tint with a colour specular map.** With `useColorSpec = 1` the shader takes the specular colour from the map and
`specColorTint` is unused: it is 0 0 0 on all 21,736 such materials in the database. BO3 multiplies the map by the field, so
the black is not written (it would switch the specular off).

**A material no stock type fits.** When no stock BO3 type takes every input under the material's family (17 of the 4,672
wz_zoo materials: a layered mix whose surface class is alpha-test, an opaque material with a reveal map), `convert.fallback`
tries, in order: the same family without the inputs bound to built-in pictures; the family the inputs point to; that family
without built-in pictures; without the mask inputs; and last only colour, normal, gloss, specular and occlusion. The result
is `approx` with a `REVIEW` flag that names what was given up. A transparent type is never chosen this way for a material
that is not a blend.

**Rules from the Radiant review of wz_zoo (2026-11-25).** Each is in `cwbo3\convert.py` with its evidence in the comment.

| What was seen in Radiant | Cause | Rule |
|---|---|---|
| Foliage cut-outs wrong on tinted leaves | the tint bake replaced the step that puts the cut-out into the colour alpha | the tint is applied to the colour, the alpha still comes from the alpha picture |
| Branches not cut out | a separate `alphaMap` on a plain alpha-test type was dropped | `alpha_cutout`: `alphaMap.r` is baked into the colour alpha, the old colour alpha becomes the tint mask |
| A screen tiled 8 x 8 | the scrolling emissive types take their UV scale from `detailScaleX/Y`, BO3 default 8 | identity values are written when Cold War has no such constant |
| Paintings, a bottle, lamp covers glowing with a camo type | Cold War's `emissive` class is a draw group; these materials have no emissive data | without an emissive map or constant the class is read as opaque, or backlit when it has the backlit inputs |
| Olive "normal map" patches on floors | puddle decals bind the ripple normal in their colour and tint-mask slots | planned as BO3's puddle kind, `lit_decal_normal_gloss_reveal` |
| Layer blends too strong | `mixLevelsControls` (levels on the mix mask) was ignored | baked into the mask: `m' = c + saturate(saturate(m - a) / max(b - a, 1e-4)) * (d - c)`, from the shader disassembly |
| Blend layers drawn as solid quads | an opaque material with a reveal map was planned as plain lit | family `opaque_reveal`; the fallback keeps the reveal before occlusion and gloss |
| Rubble glowing | a type with exactly the material's slots won although it is an unlit emissive one | for solid classes an emissive, transparent or glass type is refused and the nearest lit type is used |
| One layer of a blend too glossy (a pallet) | the second and third layer's roughness map was baked with the first layer's range; a built-in gloss picture was treated as mirror-smooth | `gloss_layers`: each layer uses its own `perceptualRoughnessRange2/3`; a built-in picture or a range with lo = hi sets that layer's gloss range to the one value it means (`$white_gloss` = the smooth end of the range, `$black_gloss` = the rough end) |

**Custom techsets the plugin ships** (`bo3_techsets\`). No stock BO3 type has a detail map together with a reveal cut-out, so a
revealed Cold War layer with a detail map, gloss and occlusion (grass over paving, cliff pieces) uses a custom one:

| Techset | Slots | Shader |
|---|---|---|
| `cw_lit_detail_alphatest_reveal` | colour, normal, detail normal, reveal map, tint mask | `cw_lit_detail_alphatest_reveal.hlsl` |
| `cw_lit_detail_alphatest_reveal_plus` | the same plus gloss map and occlusion | the same file, `BASE_SPEC` |

They are copies of `zm_red_native_detail_alphatest_reveal(_plus)`, which was written to imitate one BO4 zm_red shader. Reviewed
2026-11-25 before using it for Cold War: the zm_red shader clamps the colour by the detail texture's X channel
(`albedo = min(albedo, detail.x)`), which caps bright colours at about 0.5 when the detail texture is a Cold War normal map. The
copy removes that line and three unused constants and renames the identifiers; the rest is the same code. Both the original and
the copy compile with the Windows SDK compiler against the install's shader library. The planner still names the zm_red techsets
(the Nuketown reference uses them); `convert.CW_TECHSETS` gives a Cold War material the copy. The map export tool's install
step and the package both carry the techsetdef and the shader source into `share\raw` (also the `_toolsgfx` folders) when a set
uses them. The shader's include files (19 `lib\silver_cw_*` files) ship in `bo3_techsets\shaders_stable\lib`
(`tools\ship_shader_lib.py`): with them the shader compiles from the plugin's files alone (Windows SDK compiler, entry
points `vs_main` / `ps_main`, four variants each). It has not been compiled by the BO3 tools or seen rendered.

**Checking that a change did not alter what was right.**

```
python tools\test_parity.py                 every Nuketown reference material still gets its reviewed plan
python tools\corpus.py check                every material of every map in knowledge\maps still gets the recorded result
python tools\corpus.py check --accept       after looking at the differences: make them the new expectation
python tools\corpus.py make <export folder> --out <file>      record a capture of your own (then knowledge.py add)
```

## Limits

* The database covers the zones of one install (final game version). A material that is not in it is planned from
  Greyhound's text alone: fewer settings, tint mode assumed.
* Models are passed through, not converted: only XMODEL_BIN / XMODEL_EXPORT exports get an entry (see Models).
* Roughness range falls back to a typical range when the export has none, or an impossible one.
* `mtl_zm_ndu_dark_aether_bio_01` is never written.
* Names longer than 63 characters are shortened with a hash; a model exported only as XMODEL_BIN that uses the long name
  will not find it (flagged in `model_report`).

## Checked on 2026-11-25 (and what was not)

* `install.bat` now says so when the asset database update did not run (it used to print "reports nothing" for a failed update, and stopped
  when the tool wrote to its error stream): exit code 3 means the files are copied and the database still has to be updated. Found with a
  sandbox folder holding the real `gdtdb.exe`. A database update that succeeds from `install.bat` is not proven: the tool does not run outside
  a full Black Ops III install, and no package has been installed into a real one yet.
* A package leaves out model text (XMODEL_EXPORT) that no GDT names and that has a binary twin: Black Ops 3 never reads it and it is most of
  the size (26 models: 396 MB with it, 214 MB without). `package ... --with-model-text` keeps it. Text a GDT names (a CAST export) stays.
* The offline exporter takes its material rows from this plugin's database on every PC, so an offline export and a live Greyhound export plan
  from the very same numbers.
* Not checked: an export from the Greyhound window with Cold War running (the "Export for Black Ops 3" switch end to end), and
  XMODEL_BIN / XMODEL_EXPORT files written by a live export.

## Installer and BO3-format models, proven against Black Ops 3's own tools (2026-11-25, late)

* `tools\installer_sandbox.py <sandbox> <package ...> --fresh` builds a stand-in for the game folder that holds the real asset database tool
  (`gdtdb.exe`, the definition files and the nine libraries it loads) and runs each package's own installer there. Measured: three live packages
  that share assets and one offline package installed one after another, then a full rebuild by the tool on its own: exit 0, no error line,
  4 GDTs, 1,051 assets.
* **Nothing is defined twice.** Black Ops 3 has one name space per asset type, and two exports often share a texture or a material. The first
  run of the tool names every asset the install already has; the installer takes those out of the GDT copy it just installed (the definition
  that was there stays in use), lists them in `already_defined.txt` and updates the database again. Seen: 43, 53 and 31 such assets on the
  second to fourth package. After removing an earlier package, run the later packages' `install.bat` again (the uninstall says so).
* `tools\make_xmodel_export_sample.py` makes an export in Black Ops 3's own model formats from a captured CAST export: the model text through
  `cwbo3\cast.py`, the binaries through BO3's `export2bin.exe`, no CAST file left. Run through `Greyhound.exe plugin run ... auto`: 3 models, 9
  levels (one model with 7 levels, in the right order), binaries passed through untouched, nothing flagged; the package installed with the real
  tool reading its GDT without complaint. This proves the plugin's handling of these files. It does not prove Greyhound's writing of them from
  the running game: that, and the "Export for Black Ops 3" switch end to end, still need one export with Cold War running.
* Still not done: an install into a real Black Ops III folder.

## The live route on real game output (2026-11-25, night)

The export that Greyhound made from the running game on 2026-11-06 (Nuketown: 998 models as XMODEL_EXPORT with all LODs, 2,266 material
texts, 3,181 pictures; its log starts "attaching to a supported game", its files carry the header of Greyhound's own XMODEL writer) was run
through this plugin by `Greyhound.exe plugin run cold-war-bo3-materials auto`, packaged, and installed with the package's installer into a
sandbox that holds the real asset database tool:

* 998 of 998 models written, 6,147 LOD levels; every material found in the database; 5 pictures failed (a second source picture was not
  in the export); the tool read the package's GDT, 6,445 assets, without one error line.
* **One bone for static props.** 51 of those models name bones that are not in their bone list (Cold War "siege" models: one fake bone,
  vertex weights to bones 47, 48 ...). The earlier Nuketown port fixed exactly those 51 by hand; `models.needs_one_bone` finds the same 51
  and `models.one_bone` rewrites them: one bone, `tag_origin`, every vertex on it. A model with a real skeleton (32 here) is written the
  same way by default, because these packages are static props and Radiant asserts on Cold War bone lists whose parent comes after the
  child; `CWBO3_KEEP_BONES=1` keeps a skeleton that is valid.
* **Binaries from Black Ops 3's own converter.** When the mod tools are found on the PC (`cwbo3\bo3find.py`: `CWBO3_BO3`, Windows' list of
  installed programs, every Steam library), the model text the plugin wrote is turned into XMODEL_BIN by `bin\export2bin.exe` - the
  converter every offline set goes through - and the text copy is dropped. So the switch in the Greyhound window asks Greyhound only for
  XMODEL_EXPORT, the format it is proven to write from the game. `CWBO3_NO_EXPORT2BIN=1` leaves the text.
* What this does not cover: the new switch in the window (its code waits for the plugin and points the job's Open folder at the package)
  has not been clicked with the game running, and no package has been installed into a real Black Ops III folder.

## The window's hand-off as a command, and a test against every GDT of an install (2026-11-25, 23:00)

* `Greyhound.exe plugin bo3-package FOLDER [FOLDER ...] [--images FOLDER]` runs the hand-off the window's switch uses - the C++ side writes the
  batch, waits for this plugin and reads back where the package is - for folders that were exported earlier. No game, no window. Run on a
  BO3-format model folder: 11 seconds, answer `{"package": "<export folder>/black_ops_cw/bo3_materials/<set>_bo3_package", "problem": ""}`.
  What it leaves untested of the switch: the few lines that put that folder on the finished job's Open folder button, and the switch itself in
  the real window, both of which need an export with Cold War running.
* `tools\installer_sandbox.py <folder> <package ...> --fresh --all-gdts` judges packages against everything an install already defines: it copies
  the install's GDTs and tool folders (1.3 GB, read only on the install's side), rebuilds the database from them, installs the packages with their
  own installers and compares the tool's error lines before and after. Measured on an install with 509 GDTs and 155,926 assets (274 duplicates
  of its own): a one-model live package, a 26-model offline package and the 998-model live package added no error; 0, 2 and 140 of their assets
  were already defined there and were left out of the installed GDT copies.

## World surfaces, splines, and what the running game taught (2026-11-26)

Checked against Cold War running on U-Bahn (`mp_sm_berlin_tunnel`), read-only.

**World surfaces** (`cwbo3/world.py`). A multiplayer map's tunnel walls, floors and tiles are not models: they are the map's drawn world (U-Bahn: 732 surfaces,
469,894 vertices, 489,021 triangles, 177 materials). `world` cuts them on a 1,024-unit grid into pieces of at most 60,000 vertices per material and 250
materials (the model text holds a triangle's material number in 8 bits), writes each piece as a BO3 model standing at the map origin, exports the
materials through the same rules as model materials, and writes `<set>_world.map`, a prefab that puts the pieces back together. The live read and the
offline read of the game's files gave the same arrays bit for bit (positions, UVs, normals, vertex colours, triangles, material of every triangle).
Live run: 51 pieces (all converted by `export2bin`), 177 materials (125 exact, 52 flagged), 434 textures, 0 picture failures.
Not exportable yet, and listed as such: where moving brush models (doors, 27 on U-Bahn) stand - their geometry is exported, stored around their own
origin, and left out of the prefab. Not seen in Radiant or in game yet.

**Splines** (`cwbo3/splines.py`). Greyhound bakes every bent placement (`assets export-splines`); the baked shapes are merged and cut like the world.
Only the full-detail shape exists: lower detail levels for the pieces are not exportable yet.

**Micro materials** (`convert.micro_material`, `images.micro_color`). A material that binds a `baseColor` picture next to its `colorMap` keeps its own,
unique colour in `baseColor`; `colorMap` / gloss / detail normal / specular colour are a small tiling material laid over it
(`albedo = baseColor * lerp(1, colorMap at the detail UV, blendStrength)`, reviewed shader `6dc84c77c6ac7484`). The planner wrote the tiling colour as
the colour map and dropped the unique one (a railway column came out flat grey). The product is now baked into the colour map and the gloss and
specular maps are repeated to match. 387 materials of the game's database carry this layout. `CWBO3_MICRO=off` switches it off.

**The live route, first run with the game:** three faults, all fixed. A status line printed in front of Greyhound's JSON result lost the whole result;
`--vertex-colors` was not passed, so every corner was white and every decal layer showed at full strength (the "For Black Ops 3" switch now locks vertex
colours on too); `--names-file` must be a JSON array (a plain list is converted). Greyhound numbers Cold War's detail levels smallest first in a raw
export; the plugin orders them by triangle count, so a package is right either way.

**From the live capture, in the offline reader** (not in this plugin): pictures of 4 to 32 pixels (constant specular colours, line masks) keep their
whole pixel chain inside the zone, with no mip table; the reader took those bytes for a table and reported 23 U-Bahn pictures as missing. Read the new
way, 19 of 19 equal the game's pixels. A picture whose table is shorter than its mip count (non-square pictures) was read at the wrong size.

## Export map to Black Ops 3, terrain, and an installer that asks (2026-11-26, later)

**`map`** (`cwbo3/mapexport.py`) runs `live` (every placed model), `world`, `splines` and `terrain` on the map the game is on and merges their packages
into one: `bo3/` laid out like the game folder, one prefab `_prefabs/<name>/<name>_cold_war.map` with a `misc_model` for every placement (position,
angles and scale from the Map Kit cache of the map) and the world, spline and terrain prefabs at the origin, and `map.json`. The Map Kit's native
viewer has the same thing as a button ("Export map to Black Ops 3": type zm_name or mp_name).

**The installer asks.** `install.bat` lists the Black Ops III folders it found and the user picks one, browses to another, or cancels; nothing is
installed into a folder nobody chose (`install.bat "<folder>"` or `-Yes` skips the question, for scripts). With `map.json` it then creates the map from
the game's own template (`rex\templates\ZM Mod Level` or `MP Mod Level`): `usermaps\<name>` with its scripts and zone file, and
`map_source\<zm|mp>\<name>.map` with the Cold War prefab added, so the map shows in the Launcher. A map of that name that exists is never replaced.
Checked in a stand-in game folder (templates copied in), not in a real install.

**Terrain is the TIN method, for now** (`cwbo3/terrain.py`, builder `cwbo3/tin_builder.py`; pydelatin and SciPy are bundled in `tools\runtime`): triangles of different
sizes fitted to Cold War's collision heights, drawn and collided, one plain material per surface type. It is an approximation and says by how much:
U-Bahn came out as 1,260 triangles with a height error of 0.0 (median), 1.08 (90 %), 2.29 (99 %) and 4.0 (worst) game units. The terrain's own
textures and blending are not exportable yet.

**Not exportable yet**, written in every report's `not_exportable_yet` and in the package's READ ME: vehicles as assembled units, where moving brush
models stand, lower detail levels for spline pieces, the terrain's textures and ground cover, lights / effects / scripts / spawns, model collision,
and (live) spline materials that Greyhound's material list does not have (28 of 67 on U-Bahn).

## Every placement is in the map, or the export says so (2026-11-26)

The first whole-map export of U-Bahn left 323 placements of 47 models out of the map, and said so in one line among forty. Since then:

- **Counted always.** `map` counts every placement of the Cold War map. Its last line is either
  `COMPLETE: all N placements of the Cold War map are in this map` or `INCOMPLETE: X of N placements ... are NOT in this map`.
  With placements missing the exit code is 2, the package has `missing_placements.txt` (model, how often it is placed, why),
  `map.json` and `report/map_report.json` carry the numbers, `READ ME.txt` starts with the headline, `install.bat` shows it before it
  copies anything, and the Map Kit's last status line leads with it.
- **Filled from sets exported earlier.** A model the running game did not give is looked for in sets already on disk (the offline
  exporter's sets, or any set or package this plugin made) and taken with its materials, pictures and files:
  `cw_bo3.py map ... --fill-from FOLDER` (a set, a package, or a folder of sets; repeatable), or as a standing choice
  `CWBO3_OFFLINE_SETS` / `"offline_sets"` in `tools/local_paths.json` (your own file, never shared). A model the offline exporter renamed
  because Black Ops 3 has one of that name (`<name>_cw`) is found under its new name. Files keep the paths of their set, so a PC that
  has that set installed copies nothing twice.
- **One name, one definition.** A material or picture two parts of the map both use (models and splines) is defined once in the
  package; the picture files only the second copy named are left out.
- **The name list is always given.** The model names of a Map Kit cache are resolved with a name list; the export now gives Greyhound
  the same list even when the Map Kit plug-in cannot be asked (the cause of the 45 names that were not found).
- Check: `python tools/test_map_coverage.py` (needs no game): 14 checks on a made-up map.

Models with no mesh in the game files (U-Bahn: `p9_vnm_bunker_papers_03b`, `p9_vnm_bunker_papers_01g`, 3 placements) cannot be
reproduced by either route; they stay on the list.

## Terrain from Greyhound's window (2026-11-26)

Settings > Terrain has two choices and one folder: **TIN for Black Ops 3** or **Source**, and the **Black Ops III folder**.
TIN (Cold War) runs `cw_bo3.py terrain --set NAME --out FOLDER --result FILE [--install-to BO3_FOLDER]`: the package is made, the
height error is reported in the status line, and with a folder chosen the package's own installer opens on it in its own window.
`--heights FILE` builds from heights saved by an earlier run (`_work/terrain.json`), without the game.
TIN from Black Ops 4 is NOT EXPORTABLE YET (the Source package is written instead).

## Custom material types travel with the package, for any material (2026-11-26)

Black Ops 3 finds a material type by a file: `share/raw/techsetdefs_stable/<category>/<type>.techsetdef`, and that file names its
shader source in `share/raw/shaders_stable`. A type the game does not have must therefore come with the package. How that works:

- **Where shippable types live.** A folder laid out like the game's `share/raw`: `techsetdefs_stable/<category folder>/<type>.techsetdef`
  and `shaders_stable/...` (the shader and the include files that are not the game's own). The plugin's own is `bo3_techsets/`; yours are
  named with `CWBO3_CUSTOM_TECHSETS` or `"custom_techsets"` in `tools/local_paths.json` (several folders: separate with `;`).
- **What a package carries.** Every type its GDTs use that is found in such a folder: the definition (and definitions it includes from
  the same folder) and that folder's shader source, each twice: for the game and linker, and the `_toolsgfx` copies Radiant and the
  asset editor read. Any category folder works; nothing is carried when only the game's own types are used.
- **Every package is audited.** `package.json` (`material_types`) and, for a map, `report/map_report.json` say for each type used whether
  it is the game's own, brought by the package, or NOT in the package. The last case is never passed over: the builder says it,
  `custom_material_types.txt` starts with it, `READ ME.txt` points to it and `install.bat` shows it before it copies anything.
- **What the person installing does.** Nothing by hand. `install.bat` copies the files to where the game looks, keeps a backup of a file
  of the same name with other contents, and `-Uninstall` removes them again. The shaders are compiled by the Launcher the first time
  a map that uses them is compiled and linked.
- Check: `python tools/test_custom_types.py` (18 checks, including the installer into a stand-in game folder).

Where this stands: the two types the plugin ships (`cw_lit_detail_alphatest_reveal`, `_plus`) compile with the Windows SDK compiler but
have not yet been compiled by the Black Ops 3 tools or seen rendered. U-Bahn uses none of them (57 types, all the game's own);
wz_zoo uses `cw_lit_detail_alphatest_reveal_plus` for 5 materials.

## The live route and the offline route together (2026-11-26)

`map` takes each placed model from the first place that has it:

1. the running game (the live export);
2. a set exported earlier (`--fill-from`, `offline_sets`);
3. the game's files, right then: the offline toolkit's `tools/export_models.py` is started for the names still missing and its set is
   used like any earlier one. It needs the toolkit set up on the PC (`CWBO3_CW_TOOLKIT`, or `"cw_toolkit"` in `tools/local_paths.json`);
   without it the report says the offline exporter was not tried. `--no-offline-export` switches the step off.

What nothing has is listed in `missing_placements.txt` with the reason from each step. `report/map_report.json` says how many models came
from the game, from earlier sets, and which were exported offline for this map.

**Same name twice: what happens.**
- Two parts of one package define the same material or picture: it stays once (the first), the copy is left out, and
  `report/defined_once.txt` lists every one by name. Nothing is renamed.
- The package defines something the Black Ops III folder already has (the game's own asset, or an earlier package): at install the
  definition that is there stays in use, the package's copy is left out of its installed GDT, and `already_defined.txt` lists every one.
  Nothing is renamed, so there are no twins; the cost is that an older definition wins over a newer one until the older set is
  installed again.
- The offline exporter alone renames: a model, material or picture whose name the install had when it ran is written as `<name>_cw`
  and the pair is recorded in the set's `gallery_report.json`, so the Cold War version is used. The fill step follows those names.

## Picture semantics review on zm_game_show (2026-11-28)
All in cwbo3/convert.py (and images.py), for every map; checked by planning the 4,238 cached model materials of zm_game_show without an export.
- `i_generic_lookup` is a picture Black Ops 3 ships (BO3_STOCK_PICTURES): the flicker lookup field names it and no picture is looked for. Before, 28 lit_emissive_scroll* materials fell back to `$white_reveal` (no flicker) and were listed as missing pictures.
- Layered screens: a material with emissiveMap1 (and no emissiveMap) uses layer 1 as its emissive picture (emissive_layer1); emissiveMap2 is flagged LOST. Before, 15 monitor / flipbook / TV materials had no emissive picture at all.
- Built-in pictures ($gray_color, $snow, $color, $black_reveal ...) are kept when stock BO3 binds them in a field of the same usage on any type (builtin_ok). Before, 108 colour maps became an unrelated built-in (car paint $gray_color -> $black_color).
- Micro materials whose tiling colour is a built-in colour keep their baseColor picture (the paintings of picture_frame_canvas were white).
- unk_semantic_0x<HASH> labels are said with their name in flags (semantic_hash: h = (h*33) ^ lower(byte); geometryMap = 0x9E4CFF66 newly resolved).
- The log says missing pictures, unconvertible pictures and authored pictures left out (loud_lines), not only material_report.json.
