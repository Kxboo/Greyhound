# Greyhound plugins

A plugin is a folder with a `plugin.json`. Greyhound finds it, lists it, checks it and runs its entry point as a **separate
process**, so a plugin can never crash Greyhound and needs no special ABI. A plugin talks to Greyhound the same way any script
does: through the command line (`assets ...`, `placements`, `superterrain`) and its `--json` output.

**Plug and play:** drop a plugin folder into `plugins\` and it appears the next time the Plugins or Map export page is opened; take the
folder out and nothing else breaks. Plugins never find each other by folder name: they declare what they need (`needs`), what
they do (`provides`), and Greyhound tells each one where the others are.

## Where plugins live

Greyhound searches, in order:

1. `plugins\` next to `Greyhound.exe`
2. every folder in the `GREYHOUND_PLUGIN_PATH` environment variable (separated by `;`)
3. a `plugins\` folder in any parent of the Greyhound folder (this is how a source checkout finds the repository's `plugins\`)

If two folders hold the same plugin id, the first one wins and the other is shown on its card as "also in ... (not used)".
`Greyhound.exe plugin path` prints the folders. A plugin's data (`plugin_data\<id>` beside Greyhound.exe) is never inside its
folder, so removing or replacing the folder keeps its settings.

## Command line

```
Greyhound.exe plugin list [--json]
Greyhound.exe plugin info  <id> [--json]
Greyhound.exe plugin check <id> [--json]    runtime, entry point, needed plugins and required Python modules
Greyhound.exe plugin run   <id> [command] [args...]
Greyhound.exe plugin path  [--json]
```

`plugin run` waits for the plugin and returns its exit code. Its output goes to your console or pipe. A command marked
`"detached": true` starts in the background instead (a server, a viewer): `plugin run` returns at once and the plugin's
output is appended to `plugin_data\<id>\plugin.log`. The window never waits for a plugin: what it runs is always in the
background, and a question (`query`, below) is answered off the window thread.

## plugin.json

```json
{
  "schema": "greyhound-plugin-v1",
  "id": "my-plugin",
  "name": "My Plugin",
  "version": "0.2.0",
  "api": 2,
  "description": "One line shown on the plugin card.",
  "author": "you",
  "games": ["black_ops_cw"],
  "runtime": "python",
  "entry": "main.py",
  "requires": ["numpy", "scipy"],
  "needs": [ { "id": "other-plugin", "version": "0.3.0", "for": "exporting maps", "required": true } ],
  "provides": ["bo3.package"],
  "commands": [
    { "name": "prepare", "description": "Cache the loaded map", "args": ["prepare"] },
    { "name": "serve", "description": "Open the launcher", "args": ["serve"], "detached": true },
    { "name": "doctor", "description": "What this plugin needs and whether this PC has it", "args": ["doctor"] }
  ],
  "menu": { "label": "My Plugin...", "command": "serve" },
  "page": { "label": "My page", "after": "tools", "icon": "ui/icon.svg", "card": "ui/card.js" },
  "cards": [ { "where": "map-export", "label": "My game", "card": "ui/export_card.js", "style": "ui/export_card.css" },
             { "where": "plugins", "card": "ui/extra_card.js" } ],
  "app_settings": { "mykitdest": "", "mykitmode": "full" }
}
```

| field | meaning |
| --- | --- |
| `schema` | must be `greyhound-plugin-v1` |
| `id` | a simple name (letters, digits, `-`, `_`); used on the command line and by other plugins to find this one |
| `api` | the plugin contract it was written for (default `1`). A plugin newer than this Greyhound is listed as not usable: "needs a newer Greyhound" |
| `runtime` | `python` runs `<python> <entry> ...`; `exe` runs `<entry> ...` |
| `entry` | file inside the plugin folder (it may not point outside it) |
| `requires` | Python modules it imports; `plugin check` and its doctor try them |
| `needs` | other plugins, by **id**. `version` = the oldest that works, `for` = what it is needed for (shown to the user). A `required` one (the default) that is missing, older or not usable makes this plugin not usable, with one line saying which and why; `"required": false` keeps it usable and shows the line as a note on its card |
| `provides` | what it does, by name; Greyhound looks these up instead of a plugin id (table below). Another plugin can look them up too |
| `commands` | optional shortcuts. A first argument equal to a command `name` is replaced by that command's `args`; any other arguments go to the entry point unchanged |
| `menu` | the command the plugin card's main button runs |
| `page` | a page of its own in the sidebar: `card` is an ES module in the plugin folder (`export function mount(root, api)`), `icon` an SVG file in the plugin folder (or a Greyhound `i-*` symbol), `after` the page it follows, `style` an optional CSS file |
| `cards` | cards it adds to Greyhound's own pages (2026-12-21): `"where": "map-export"` = a game side of the **Export map to Black Ops 3** card (`label` is its button in the game switch), `"where": "plugins"` = a card under the plugin list on the **Plugins** page. `card` / `style` as for `page`. An element with `data-slot="game-switch"` in a map-export card is where Greyhound puts the game switch |
| `app_settings` | settings the plugin keeps in Greyhound's own `greyhound.json` (its Python side reads that file), with their defaults (strings). Greyhound stores them; only these can be saved through the plugin's cards (`api.app.setSettings`). A name Greyhound itself uses is never the plugin's |
| `bundled` | `false`: not put into Greyhound's release zip by `package_test_release.py` (a plugin shared on its own). Default `true` |
| anything else | the plugin's own; passed to the window untouched (`manifest`) and readable by other plugins (e.g. `cwbo3_plan_hooks`) |

A plugin that fails to load (bad JSON, wrong schema, missing entry, a required plugin missing) is still listed, marked
**not usable**, with the reason.

### Capabilities Greyhound looks up (`provides`)

| name | what Greyhound does with it | the plugin must have |
| --- | --- | --- |
| `bo3.package` | after a Cold War model / material export, hands the folders over (`auto BATCH.json`); shows the "For Black Ops 3" switch | command `auto` |
| `terrain.tin` | TIN terrain export (`terrain --set ... --out ... --result ...`) | command `terrain` |
| `greyhound.server` | the Server page (started with `serve-quiet`, shown from `http://127.0.0.1:8770/`) | command `serve-quiet` |
| `greyhound.update` | Diagnostics > Check for updates (`update-check` as a query, `update` to run it); the `greyhound-updater` plugin | commands `update-check`, `update` |

The first usable plugin (by id) that provides a name is used. With none, the feature says so in one line; nothing else breaks.
A plugin's own parts of Greyhound's pages (the Cold War side of Map export, the offline card) are `cards`, not capabilities: the plugin
brings the code, Greyhound only shows it.

### The doctor (convention)

A `doctor` command checks what the plugin needs on this PC and writes `<GREYHOUND_PLUGIN_DATA>\doctor.json`:

```json
{ "schema": "greyhound-plugin-doctor-v1", "ok": false,
  "rows": [ { "name": "numpy", "ok": true, "detail": "1.26.4", "fix": "" },
            { "name": "Black Ops III folder", "ok": false, "detail": "not found", "fix": "Choose it in Settings > Black Ops III" } ] }
```

It exits 0 also when rows fail, and prints the rows too. The plugin's card gets a **Check** button that runs it and shows the rows.

## What a plugin process gets

| variable | value |
| --- | --- |
| `GREYHOUND_EXE` | full path of `Greyhound.exe`: use it for `assets ...`, `placements`, `superterrain` |
| `GREYHOUND_DIR` | the Greyhound folder (the bundled tools are under `tools\`) |
| `GREYHOUND_PLUGIN_API` | `2` (the contract this Greyhound speaks) |
| `GREYHOUND_PLUGIN_ID` / `GREYHOUND_PLUGIN_DIR` | the plugin's id and folder (also the working directory) |
| `GREYHOUND_PLUGIN_DATA` | a writable folder owned by the plugin (`plugin_data\<id>` beside Greyhound.exe) for caches and settings |
| `GREYHOUND_PLUGIN_DATA_ROOT` | the folder of every plugin's data (`<root>\<id>`) |
| `GREYHOUND_PLUGIN_ROOTS` | the plugin search folders, `;` separated |
| `GREYHOUND_PLUGIN_DIR_<ID>` | the folder of every usable plugin, by id (upper-cased, anything but `A-Z 0-9` becomes `_`): `GREYHOUND_PLUGIN_DIR_COLD_WAR_MAPKIT` |
| `GREYHOUND_EXPORT_ROOT` | the export folder the user chose in Greyhound's settings. Put what a plugin produces (caches, exports) in a folder under it |

Python plugins run on the first of these that starts: `SUPERTERRAIN_PYTHON`, Greyhound's bundled runtime
(`tools\runtime\python.exe`, with NumPy, SciPy and Pillow), the one named in `terrain-python.txt` (a source checkout), and
`python.exe` on `PATH` only when there is no bundled runtime. `plugin check` uses the same one. The bundled runtime does **not**
put the script's own folder on `sys.path`: have the entry script insert it.

### Finding another plugin

By its id, never by guessing a folder name (it may be installed through `GREYHOUND_PLUGIN_PATH`, or renamed):

```python
import json, os, re
from pathlib import Path

def plugin_dir(pid):
    """the folder of the plugin whose plugin.json id is pid, or None"""
    d = os.environ.get('GREYHOUND_PLUGIN_DIR_' + re.sub(r'[^A-Z0-9]', '_', pid.upper()))
    if d and Path(d, 'plugin.json').is_file():
        return Path(d)
    roots = [r for r in os.environ.get('GREYHOUND_PLUGIN_ROOTS', '').split(';') if r] or [str(Path(__file__).resolve().parent.parent)]
    for root in roots:
        for pj in Path(root).glob('*/plugin.json'):
            try:
                if json.loads(pj.read_text(encoding='utf-8')).get('id', pj.parent.name) == pid:
                    return pj.parent
            except (OSError, ValueError):
                pass
    return None
```

Put another plugin's folder on `sys.path` with `append` (not `insert(0, ...)`), so a folder of the same name in your own plugin
(`tools`, `lib`) is never shadowed. When it is missing, say so in one line with what it was needed for.

## In the window

* The **Plugins** page (sidebar, above Server) shows one card per plugin: its games, its description (or why it is not usable), notes about
  optional plugins it lacks, other copies that are not used, its `menu` button, **Open folder**, and **Check** (its doctor).
* A plugin `page` and its `cards` get an `api`: `plugin` (id, name, version, folder, games), `run(command, args)` (in the
  background), `query(command, args)` (runs the command to its end and returns the JSON it wrote to
  `<GREYHOUND_PLUGIN_DATA>\<command>.json`), `file(path)` (a text file inside its folder), `settings()` / `setSettings(values)`
  (`page_settings.json` in its data folder, which its Python side reads too), `pickFolder(title, initial)`, `openPath(path)`,
  `toast`, `dialog`, and `app`: `settings()` (Greyhound's settings, a read-only copy), `setSettings(values)` (only its
  `app_settings`), `exportRoot()`.
* A card module is imported once per Greyhound run (its module-level state lasts while Greyhound runs); `mount(root, api)` is
  called each time its place is drawn. When it cannot be loaded, its place says which plugin, which file and why.

## Shipping a plugin

* `package_test_release.py` puts every valid plugin in the release zip, except `"bundled": false` and `--without ID`. A shipped
  plugin whose required `needs` are not shipped stops the packaging.
* To install one plugin: copy its folder into `plugins\` beside Greyhound.exe. To remove it: delete the folder (its data in
  `plugin_data\<id>` stays until you delete it too).
* Binaries (`bin\` folders) are not in git. A GitHub clone gets them from a release zip with `tools\fetch_plugin_bins.ps1`
  (`-From <zip>`, or the newest release of the repository); `plugins\README.md` lists where each one comes from.

## Rules of the road

* Never write images or textures unless the user asked for an export.
* Keep small settings in `GREYHOUND_PLUGIN_DATA`; put anything big under `GREYHOUND_EXPORT_ROOT`. Never write next to
  Greyhound.exe, inside your plugin folder, or inside another plugin's folder.
* Find other plugins by id (`plugin_dir`), look features up by `provides`, and say what is missing in one line.
* Treat `--json` results from Greyhound as the contract (`greyhound-cli-result-v1`); do not read the game's memory with your
  own offsets when Greyhound can tell you.
* A non-zero exit code means the plugin failed; Greyhound passes it through.
