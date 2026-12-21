# How to bring a Cold War map into Black Ops 3

This is the route that produced a complete U-Bahn in Radiant on 2026-11-26 (3,282 of 3,285 model placements, world surfaces, splines,
terrain, collision package), written so that anyone can repeat it on any map. Nothing here names a folder of a particular PC: where a
folder is needed it is found, asked for, or read from a settings file of your own.

## What you get

One package folder, `<map name>_bo3_package`, with:

| In the package | What it is |
|---|---|
| `install.bat` | asks which Black Ops III folder to use, copies the files, updates the asset database, creates the map from the game's own template so it shows in the Launcher |
| `bo3\` | everything that goes into the game folder: models with their levels of detail, materials, pictures, prefabs, custom material types when one is used |
| `READ ME.txt` | what is in it, how to install, and everything that is NOT exportable yet |
| `missing_placements.txt` | only when something is missing: every model that is not in the map, how often it is placed, and why |
| `custom_material_types.txt` | only when a material type is used that Black Ops 3 does not have: what the package brings, or what it could not bring |
| `inject_collision.bat`, `COLLISION READ ME.txt`, `collision\` | the Cold War map's world collision and the tool that puts it into the compiled map |
| `report\` | the numbers: placements, where each model came from, definitions kept once, material types, terrain height error |

## What you need, once

1. **Black Ops III with the Mod Tools**, and **Black Ops Cold War** (your own copies).
2. **Greyhound** (this build) with its `plugins` folder beside `Greyhound.exe`: `cold-war-bo3-materials` (this plugin) and `cold-war-mapkit`.
3. **Python:** nothing to install. Python and its helpers (NumPy, SciPy, Pillow, pydelatin and the rest) are bundled in Greyhound's
   `tools\runtime`, and Greyhound uses that one. Where this guide shows `python ...`, the bundled one is
   `<Greyhound folder>\tools\runtime\python.exe`.
4. For the offline half (models the game does not give, collision): nothing to install. The offline tools come with the Map Kit.
   In Greyhound: Map export, Plugins, the card **Prepare Cold War maps for offline use**:
   - **Prepare this map** reads the map that is loaded in Cold War right now (quick);
   - **All maps** reads every map once (long the first time, about 15 GB; a map that is already prepared is skipped);
   - **Folders** is only for pointing it at another Cold War or Black Ops III folder. Normally they are found, and when one is not,
     a folder window asks for it.
   A window shows five numbered steps: where things are, writing them into the tools' own config file, the check of what is
   missing, the preparation, and telling this plugin where the offline side is. The tools and what they make are kept in
   `cold_war_offline` inside Greyhound's export folder (`--data FOLDER` on the command line puts them elsewhere).
   The same from a command line: `python mapkit.py offline [--maps all|loaded|NAME] [--cw FOLDER] [--bo3 FOLDER]` in the Map Kit plugin.
   A PC that already has the toolkit somewhere (named by `"cw_toolkit"` in this plugin's `tools/local_paths.json`) keeps using that one.

Without step 4 the live route still works; what the game does not give is then listed instead of filled, and the collision package is
labelled NOT EXPORTABLE YET on this install.

The zone reader inside the offline tools is built on the open-source project "wolff" (GPL-3); its licence, a note and the sources of
the two small programs are in the tools' `cw_offline_probe/bin` folder.

## The run, step by step (in Greyhound)

Everything below is done from Greyhound's **Map export** tab, card **Export map to Black Ops 3**, game **Cold War**.
The card has the same steps under "Step by step".

1. **Have ready:** Black Ops Cold War, and Black Ops III with its Mod Tools (in Steam: "Call of Duty: Black Ops III - Mod Tools").
   Not needed first: the first **Export** of a map sets up its game files itself (a few minutes, about 1 GB, once per map).
   **Prepare this map** on the card "Prepare Cold War maps for offline use" only does that ahead of time (and makes the 3D viewer's copies).
2. **Load the map:** start Cold War and load the map (a custom match is enough). **Stay in it until the export has finished.**
   The card's "Map in the game" row shows the map once it is found.
3. **Export:** check the map name (`zm_` for Zombies, `mp_` for Multiplayer, then small letters, digits or `_`). The first time,
   leave Map template, Parts, Extras and Play area as they are. Press **Export**.
4. **Wait:** a window opens, says what it will do and waits for Enter. A full map often takes 20 to 60 minutes (U-Bahn: about
   25), longer on a slow disk. Do not close the window. The last line starts with **COMPLETE** or **INCOMPLETE**.
5. **Install:** close Radiant, the Launcher and Black Ops III. On the card open **Your exports** and press **Install** beside the
   export (or double-click `install.bat` in the package folder). When it asks, choose your Black Ops III folder: the one that
   contains `BlackOps3.exe` and the Mod Tools (folders `bin` and `radiant`). Wait for "Done".
6. **Open it:** start the Mod Tools Launcher. The map is in its list under its name. Open it in Radiant from there.
7. **Build and play:** in the Launcher select the map, tick **Compile**, **Light** and **Link** (and **Run** to start the game
   when it is done), then press **Build**. The first build of a big map can take an hour or more.
8. **Collision (optional):** when the package has `inject_collision.bat`, see "Collision" below.

### When something goes wrong

- The export folder (its name ends in `_bo3_map`) has `<map name>_export_log.txt`: everything the export window said.
- The package's `READ ME.txt` starts with `!!` when something is missing, and `notes\` lists what and why.
- Build errors are shown in the Launcher's own window: copy that text.
- Send the log file, `READ ME.txt` and a screenshot of the error to the author.

The same run from a command line, for scripts:

```
Greyhound.exe plugin run cold-war-mapkit prepare
python cw_bo3.py map --name mp_mymap --cache <the map's folder in the Map Kit cache> --out <a new folder> --gallery
```

### Parts, Extras and Advanced options (optional)

- **Parts** (the row just above Extras): Models, World pieces, Splines and Terrain, all on. Untick a part to leave it out of the
  export; the export log and the package's `READ ME.txt` say what was left out.
- **Extras** chips add experimental layers: lights, effects, probes, sun and sky, animated props, colour grade, entities + sounds,
  and **Clutter** (oil cans, hub caps, grass, cacti). All are off by default; Clutter is off because it takes a lot of Black Ops 3's
  model space.
- **Advanced options** (closed by default) holds the export's switches, each with a short description: which entity types to write,
  the **terrain lift** (Cold War's raised ground over road and lot edges; **off by default**, turn it on under Terrain), and the
  material, decal, model, light and file switches. The first choice of each is the default. Whatever you change is written at the
  top of the export log.

### Sending a map to someone

The package is complete on its own: near the end of the export log, `STANDALONE: yes` says everything it uses is inside it.
Not installed on your PC yet: send the package folder (or a zip of it). Already installed: make a clean copy without your PC's
install records, backups and work folders first, from the Greyhound folder:

```
tools\runtime\python.exe plugins\cold-war-bo3-materials\cw_bo3.py handoff "<the package folder>" --zip
```

The other person needs Black Ops III with its Mod Tools and double-clicks `install.bat`.

## What the export does, in order

Knowing the order tells you where a problem is.

1. **Models** from the running game (every placed model, all levels of detail, materials, pictures), by the names of the Map Kit cache.
2. **World surfaces** (the map's own geometry that is not models), cut into pieces Radiant can load.
3. **Splines** (rails, pipes, cables bent along a path), baked to models.
4. **Terrain** (triangles fitted to Cold War's ground heights). An approximation; the report gives the height error.
5. **One name, one definition**: a material or picture two parts both made stays once (`report/defined_once.txt` lists them).
6. **Models the game did not give**, taken from the first place that has them: a set exported earlier, then the game's files (the
   offline exporter is started for exactly those names).
7. **The map prefab**: one `misc_model` per placement, and the world, spline and terrain prefabs at the origin.
8. **Collision** read from the game's files, added with its injector.
9. **Material types** checked: each is the game's own, or travels with the package, or is named as missing.
10. **The count**: COMPLETE or INCOMPLETE, never silent.

## Installing, installing again, removing

- `install.bat` never guesses the folder: it shows the Black Ops III folders it found and you choose (or browse).
- A file it would replace is first copied to a `backup_...` folder in the package. A map that already exists is never replaced.
- An asset the game folder already defines (the game's own, or an earlier package) is left out of this package's installed GDT and listed
  in `already_defined.txt`: one name, one definition. The older definition stays in use, so after a fix to a set, install that set again.
- Installing the same package again takes seconds: unchanged files are recognised by size and time stamp.
- `install.bat -DryRun` shows what it would do.
- **Removing a map again (the easy way):** close Radiant, the Launcher and Black Ops III, then on the card open **Your exports**
  and press **Uninstall** beside the export. A window lists everything it would take out and asks you to type YES. Nothing is
  lost: every file identical to the package's copy is deleted from the game folder (the package keeps it), a file that differs
  is MOVED to a backup folder (`uninstalled_<date>` beside the package), the maps the package created are moved there too (they
  may hold work of your own), the tools' converted copies of these files (`share/assetconvert`) are cleared, and the asset
  database is updated. To put the map back, press **Install** again.
- **Without Greyhound:** double-click `uninstall.bat` in the package. It shows what it would remove, asks Y or N, removes the
  files that package added, puts back files it had replaced, and moves the map it made into a `removed_...` folder in the package.
- **From a command line:** `python cw_bo3.py uninstall <package folder> [<package folder> ...]` lists what it would do; `--apply`
  does it, `--ask` asks for YES first. Give every package of the map in one call. U-Bahn: 3.6 GB freed.
- **Deleting an export:** after uninstalling, delete the export's folder in Explorer (**Open** on the card shows it). It also
  holds the backup folders with your map: copy out anything you want to keep first.
- **One Black Ops III folder:** Greyhound > Settings > Output > Black Ops III folder. Install and Remove use it; when it is not chosen
  they ask.

## Exporting without the viewer, hidden things, continuing

- The Map Kit page (Greyhound > Map export > Map Kit) has "Export to Black Ops 3": name, Export map, progress, Install. The 3D viewer
  does not have to be open. The viewer's own Export tab does the same.
- What you hide in the viewer (a model, a single placement, a class switched off, a model dropped from the budget) is LEFT OUT of the
  export. Both the viewer and the page say how many before you start, the last line of the export says it, and the package lists them
  in `left_out_on_purpose.txt`. "Export hidden things too" (`--include-hidden`) puts them back. Hidden is not counted as missing.
- "Continue an export that stopped" picks up the newest unfinished export of that map and name: the parts it finished are kept.
- A part that makes nothing (for example a terrain the reader cannot read) is named in the last line (`INCOMPLETE: NOT MADE: ...`),
  in `missing_parts.txt`, at the top of the read-me, and by the installer before it copies anything.

## Collision

It is not something Radiant shows. Compile, light and link the map once in the Launcher, then run `inject_collision.bat`: it checks
everything without changing anything, and only after your yes backs up the compiled files, injects, verifies and links.
Run it again after every full rebuild. Props and rocks have no collision from it yet.

Making the collision package needs the map prepared for offline use (the card in Greyhound, or `mapkit.py offline`). It runs on the
bundled Python in `tools\runtime` (nothing to install); everything else it uses ships inside the offline tools
(`cw_offline_probe/collision_any/deps`). A collision model
that is an empty record (a header without shapes) is left out and listed. Checked from scratch on a map nobody had touched
(Game Show): prepared in 31 seconds, collision package in 34 seconds, 61,746 triangles in 10,986 pieces, one empty model left out.
A real injection into a compiled map of this route has not been done yet.

## The offline route, and the two together

The offline toolkit reads the same map from the game's files, without the game running:
`python export_map.py <map code name>` exports the models, materials and pictures of a map as a set, and
`python tools/export_models.py <set name> <names file>` exports any list of model names.
The whole-map export uses both by itself: live first, then earlier sets, then `export_models.py` for what is still missing.
On U-Bahn that recovered 45 of 47 models the first live run had missed, in 193 seconds.

### Why preparing is per PC

"Preparing" a map for the offline tools means reading that map's files out of the game install: the game stores each map as a base file
plus update patches, and the tools need the two put together, plus an index of where every picture and mesh sits in the game's packages.
On one install that is about 15 GB for all 68 maps. It is the game's own data, so it is not something to hand to someone else: every
user makes it from the copy of the game they own, with one command, and makes it again after a game update. What IS shared, because it
is knowledge and not game data: the tools, the translation rules, the material database, the list of map code names.

## Checks that must pass before a change is trusted

```
python tools/test_parity.py            every reference material still gets its reviewed result
python tools/test_models.py            model definitions
python tools/corpus.py check           every material of every recorded map still gets the recorded result
python tools/test_map_coverage.py      placements are complete or counted; the live and offline routes together
python tools/test_custom_types.py      custom material types travel with a package and get installed
python cw_bo3.py share --out <folder>  the shareable copy; refuses when any file holds a folder of this PC
```

## What went wrong on the way, and what now prevents it

| What was seen | The cause | What prevents it now |
|---|---|---|
| Stairs, door openings, train doors "invisible" in Radiant | 323 placements of 47 models were never written: the export asked for models by name without giving the name list, so 45 names were not found | the name list is always given; placements are counted and the export ends with COMPLETE or INCOMPLETE; missing models are filled from earlier sets or the game's files |
| An export that made a map with no models | the game was closed while the export ran | all placements are counted even when nothing came from the game; the installer shows the warning first |
| A fixed material still looked wrong after installing a new package | an older package already defined that material, and the older definition wins | the installer lists every such asset; the read-me says to install the older set again |
| The same material defined by two parts of one package | parts are made one after the other | kept once at build time, listed in `report/defined_once.txt` |
| A package that only worked on the PC it was made on | folders of that PC inside scripts, or a material type the other PC does not have | no absolute path in any shipped file (tested); every material type is audited and custom ones travel with the package |
| "Is it doing anything?" during install | no output while files were compared and the database updated | numbered steps, percentages, time left, a line every ten seconds |
| Clicking "Map Kit..." did nothing | the page was never opened, and every click started another hidden copy | the page opens by itself; a second click reuses the running copy |
| A column without its texture | small pictures were read from the wrong place in the image record | the image record is read by its table; checked against the running game |
| Collision could not be read for a small map | a tiny record was mistaken for another kind | a stricter rule first, then a tolerant one; U-Bahn gives the same counts offline as live |

## Not exportable yet

- **Not exported:** scripts. Moving brush models (doors, panels) are not exported yet.
- **Only with their Extras chip on (experimental):** lights, effects, probes, the sky, animated props, the colour grade, and the map's
  entities and sounds (without that chip the map gets only the template's own spawns); Clutter likewise.
- **Vehicles** are placed whole: they do not move or break.
- **Hidden in the Map Kit viewer:** models and placements you hid there are left out, and the package lists them.
- Also not yet: collision of props and rocks; lower levels of detail for spline pieces; models that have no mesh in the game's files
  (U-Bahn: two paper models, 3 placements). Each is listed in the package's `READ ME.txt` when it applies.

## Proven on

U-Bahn (`mp_sm_berlin_tunnel`), live and offline, installed and looked at in Radiant. The offline preparation and the collision
package were also run from a clean copy of the bundled tools on Game Show (`mp_sm_game_show`). Every other map is expected to work the same way
and has not been run yet; the first run on a new map is the test.
