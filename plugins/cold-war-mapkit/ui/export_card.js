// Cold War Map Kit: the Cold War side of Greyhound's "Export map to Black Ops 3" card (Greyhound > Map export).
// (2026-12-21) moved here from Greyhound's own ui\app.js, the user: "fix those issues": the plugin brings its card, Greyhound only shows it.
// plugin.json "cards": [{ "where": "map-export", "label": "Cold War", "card": "ui/export_card.js", "style": "ui/export_card.css" }]; the
// settings it keeps in greyhound.json (mapkit_core and the materials plugin read them there) are listed under "app_settings".
// Greyhound calls mount(root, api) each time the page is shown and imports this module once per run, so KEEP (the open tab and Advanced
// group) lasts while Greyhound runs. api (docs\plugins.md): run / query (this plugin's commands), pickFolder, openPath, toast, dialog,
// app.settings() (Greyhound's settings, a read-only copy), app.setSettings(values) (only the app_settings keys), app.exportRoot().
// The element with data-slot="game-switch" is where Greyhound puts its game switch (Cold War / Black Ops 4).
const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const CHECK = `<svg><use href="#i-check"/></svg>`;          // Greyhound's own check mark (index.html)
const KEEP = { expTab: "", expAdvGroup: "", moreFolders: false, moreFoldersSeen: false };

export function mount(root, api) {
  root.appendChild(exportCard(api));
}

// The Cold War side of the export card. Nothing is guessed silently: the destination, the name and the export to resume are all shown,
// can be opened, and can be changed before Export is pressed.
function exportCard(api) {
  const S = { get settings() { return api.app.settings(); } };          // Greyhound's settings, read fresh (a copy: saved only through api.app.setSettings)
  const card = document.createElement("div");
  const base = api.app.exportRoot();
  const ownRoot = base ? base.replace(/[\\/]+$/, "") + "\\map_kit\\exports" : "";
  // the EXPERIMENTAL extras, one chip each (the export takes them as a comma list: cold-war-bo3-materials/cwbo3/experimental.py).
  // Animated props, the colour grade and Entities + sounds are never part of "all": they are only made when their own chip is on (2026-12-02 / 12-06, the user).
  const EXTRAS = [
    ["lights", "Lights", "Cold War's lights with their settings, cookies, flicker and lighting states."],
    ["fx", "Effects", "The effects, made for Black Ops 3 and placed with their states and script groups (install.bat installs their files)."],
    ["probes", "Probes", "Reflection probes, as a prefab you add yourself (not placed)."],
    ["sky", "Sun and sky", "The sun and the sky picture."],
    ["siege", "Animated props", "Moving props (cloth, lights on strings, hanging signs): Black Ops 3 siege models with Cold War's own animation."],
    ["grade", "Colour grade", "Cold War's colour grade (LUT) and fog. Unverified in game."],
    ["entities", "Entities + sounds", "Triggers, volumes, structs, spawn points and zombie spawners translated by rule, plus Cold War's own sounds for the emitters. Being tested: off, the map gets only the template's own spawns."],
    // (2026-12-09, the user) clutter is optional and off by default: it takes a lot of Black Ops 3's static model space
    ["clutter", "Clutter", "The small props Cold War scatters as clutter (oil cans, hub caps, grass, cacti). Off by default: they take a lot of Black Ops 3's model space."],
  ];
  // (2026-12-09, the user) ADVANCED OPTIONS, closed by default: the entity kinds to write, the terrain lift and extra switches. Greyhound keeps only
  // the settings it knows, so they ride in the same list as the Extras chips (cwbo3experimental) as name=value entries, which the export
  // applies and writes at the top of its log (cold-war-bo3-materials/cwbo3/mapexport.py). Untouched, nothing is added.
  const ENT_TYPES = [
    ["triggers", "Triggers", "Trigger areas the map's scripts use (damage, out of bounds, use triggers)."],
    ["volumes", "Volumes", "Volumes such as reverb / fog / light grid areas."],
    ["spawns", "Spawn points", "Player spawn points for each game mode."],
    ["structs", "Script structs", "Points the map's scripts read (positions, directions)."],
    ["audio", "Sound pieces", "Sound emitters, rooms, footstep and bump triggers."],
    ["zombies", "Zombies pieces", "Doors, barriers, power switches, zombie spawners."],
    ["vehicles", "Vehicle paths", "Paths that vehicles follow."],
    ["misc", "Other", "Everything else the translator writes (origins, misc script entities)."],
  ];
  // (2026-12-09, the user: "COMMANDS LIKE THAT NEED SOMEWHERE THE USER CAN INTERACT WITH FREELY") the export's switches, grouped; the first option
  // of a list is the default and adds nothing. [group, switch, label, options ([[value, label]...]) or a placeholder text, what it does]
  const ON_OFF = [["", "On (default)"], ["off", "Off"]], ON_OFF_0 = [["", "On (default)"], ["0", "Off"]], OFF_ON1 = [["", "Off (default)"], ["1", "On"]];
  const SWITCHES = [
    ["Terrain", "CWBO3_TERRAIN_LIFT", "Terrain lift", [["", "On (default)"], ["off", "Off"]], "Cold War's raised ground where the terrain meets models and roads (sand over the edges), baked into a picture over the play area (a few minutes on the graphics card) and drawn as depth, no parallax. Radiant shows the flat ground."],
    ["Terrain", "CWBO3_TERRAIN_FLOORS", "Terrain under floors", [["", "Cold War's heights (default)"], ["0", "Off"], ["1", "Lowered (test)"]], "Where Cold War's terrain runs at the height of a floor laid over it (plazas, car parks), the terrain can show through in blocky patches. Cold War's heights (the default, seen in game on Drive): where OUR simplified ground rises above an opaque floor and Cold War's own does not, Cold War's exact heights are used there, and the lifted ground drawn on top is held under the floors Cold War's own lifted ground stays under (nothing is lowered; the rest of the terrain is unchanged; skipped and said if it would not fit the budgets). Off: the terrain as built, nothing held. Lowered: the older test, that terrain goes 4 units down and has no lift there."],
    ["Terrain", "CWBO3_TERRAIN_LIFT_FADE", "Lift fade distances", "1024 2048", "Only for the older per-pixel lift (CWBO3_TERRAIN_LIFT=depth): from how far (units) it starts to fade, and where it is gone."],
    ["Terrain", "CWBO3_TERRAIN_LIFT_CAP", "Lift cap", "no cap", "Only for the older per-pixel lift (CWBO3_TERRAIN_LIFT=depth): the most it may rise, in units (0 = no cap)."],
    ["Terrain", "CWBO3_TERRAIN_DECALS", "Terrain decals", ON_OFF, "Road edges and tire tracks Cold War paints on the terrain."],
    ["Terrain", "CWBO3_SKIRTS", "Model skirts", ON_OFF, "The bases of rocks and props blend into the terrain like in Cold War."],
    ["Terrain", "CWBO3_DECAL_DISPLACEMENT", "Decal shapes in the ground", ON_OFF_0, "The ground's height follows the terrain decals (ruts, road edges)."],
    ["Terrain", "CWBO3_TERRAIN_STRIPS", "Terrain strips", ON_OFF_0, "Builds the terrain in strips, which keeps it under Black Ops 3's draw-surface limit."],
    ["Materials", "CWBO3_EXTRAS", "Detail colour and weather grime", ON_OFF, "Cold War's tiling detail colour and dirt/dust on upward faces."],
    ["Materials", "CWBO3_VERTEX_COLOUR", "Painted vertex colour", ON_OFF, "Colour painted on world pieces (lots, walls)."],
    ["Materials", "CWBO3_COLOUR_SETS", "Per-placement colours", ON_OFF, "Props that Cold War recolours per placement (oil drums, mailboxes)."],
    ["Materials", "CWBO3_MICRO", "Micro detail", ON_OFF, "Cold War's close-up micro detail textures."],
    ["Materials", "CWBO3_CW_REVEAL_DECALS", "Reveal decals", ON_OFF, "Decals that blend in by a height picture (worn paint, dirt edges)."],
    ["Materials", "CWBO3_GLOW_GLASS", "Glowing lamp glass", ON_OFF, "Lamp glass lit by a light inside its fixture glows."],
    ["Materials", "CWBO3_GLOW_CARDS", "Glow cards", ON_OFF, "See-through glow cards around lights."],
    ["Materials", "CWBO3_WATER", "Flowing water", ON_OFF, "Rivers and puddles with Cold War's flow."],
    ["Materials", "CWBO3_OCEAN", "Ocean", ON_OFF, "The sea surface like Cold War's."],
    // (2026-12-21) two readers: Miami's sea has its waves unless "off"; Cold War's FFT sea (Armada, Hijacked) has its swell waves only with "on"
    // (they drew stripes on Hijacked in game, 12-20: the plug-in's convert.ocean_fft_waves_on). "" = each sea's own default.
    ["Materials", "CWBO3_OCEAN_WAVES", "Ocean waves", [["", "Default (off on the FFT sea)"], ["on", "On everywhere"], ["off", "Off everywhere"]], "Moving swell waves on the sea. Default: on for most seas; off on Cold War's FFT sea (Armada, Hijacked), where they drew stripes in game. On everywhere brings those back."],
    // (2026-12-19, Armada: "DECODE THIS AND TRANSLATE the water"; the user: "if i told you i was testing it why wasnt it turned on by default?") ON by default, still not seen in game; the plug-in's convert.ocean_fft
    ["Materials", "CWBO3_OCEAN_FFT", "Cold War FFT sea", [["", "Treyarch ocean + Cold War waves (default)"], ["test", "Our FFT shader (test)"], ["off", "Off"]], "Armada's and Hijacked's sea is Cold War's FFT ocean (its waves are computed every frame; Black Ops 3 cannot). Default: Treyarch's own swell water and open-ocean pictures, with Cold War's waves for the map (4 swell waves) and its highlight; colours are open-ocean stand-ins (Cold War keeps none). Our FFT shader (test): the waves baked into looping pictures and drawn by the plug-in's own shader; on Hijacked 12-20 it showed pale silver with streaks, not fixed yet. Off: the plain translation, not a sea look."],
    // (2026-12-13, the user on Raid's pool: jagged screen-space reflections) off by default; the plug-in's convert.water_ssr
    ["Materials", "CWBO3_WATER_SSR", "Water screen-space reflections", [["", "Off (default)"], ["1", "On"]], "Reflections on water from what is on screen. Off by default: in Black Ops 3 they break into jagged, stepped copies of stairs and walls. Off, the water reflects the reflection probes."],
    // (2026-12-13, the user on Raid: "make refraction default to 0") off by default; the plug-in's convert.water_refraction
    ["Materials", "CWBO3_WATER_REFRACTION", "Water refraction", [["", "Off (default)"], ["1", "On"]], "Bending of what is seen under the water. Off by default: in Black Ops 3 it copies stairs and ground sideways. Treyarch's own default is off too."],
    // (2026-12-13, Raid's terrace tiles jogged in game) BO3 keeps model UVs as half floats; the plug-in's uv_repair.recentre_tree
    ["Materials", "CWBO3_UV_PRECISION", "World UV precision fix", [["", "On (default)"], ["0", "Off"]], "Black Ops 3 stores model texture coordinates at half precision. Far from the map centre the world's tiles and lines shear between triangles. On, their coordinates are moved by whole repeats toward 0: the pictures look the same and stay sharp."],
    ["Decals", "CWBO3_VOLUME_DECALS", "Volume decals", ON_OFF, "Decals projected in a box (paint, stains on walls)."],
    ["Decals", "CWBO3_VOLDECAL_FACING", "Volume decals with another facing angle", [["", "Placed up to 70 degrees (default)"], ["strict", "Leave out all (strict)"], ["wide", "Include all (test)"]], "Black Ops 3 paints volume decals within a fixed 60 degrees. Default: decals Cold War limits differently are placed when the difference is small (up to 70 degrees wide, or a narrower limit on a thin box); far wider ones stay out for accuracy."],
    ["Models", "CWBO3_LOD_FLOOR", "Distant detail floor", ON_OFF, "Keeps small props from switching to their lowest detail too early."],
    ["Models", "CWBO3_SPLINES_PER_PLACEMENT", "Splines", [["", "By source model, nearby (default)"], ["cell", "Merged pieces by area"], ["1", "One model per placement"]], "Cables, pipes and rails. By source model (default): one model per kind of spline per area, so a cable and a kerb never share a model and one kind can be hidden or deleted in Radiant. Merged by area: every spline in an area in one piece, fewest models. One per placement: every placement its own model; most files, and each counts toward Black Ops 3's 65,536 static models."],
    ["Models", "CWBO3_KEEP_BONES", "Keep model bones", OFF_ON1, "Keeps every bone of skinned models (bigger files)."],
    ["Lights and sky", "CWBO3_UMBRA_TREYARCH", "Umbra settings like Treyarch (test)", [["", "Off (default)"], ["1", "On"]], "What hides what in game (Umbra). On: the map gets the settings Treyarch uses on its own maps (smallest hole 7, smallest occluder 48), not the ZM template's 16 / 96, where every gap under 16 units (blinds, railings, boards) counts as a solid wall and what is behind it vanishes. Written when the map is installed, only over the template's values."],
    ["Lights and sky", "CWBO3_SHADOW_BRUSHES", "Shadow boxes as shadowcaster brushes (test)", [["", "Off (default)"], ["1", "On"]], "Cold War's invisible shadow boxes (shadow-only surfaces) as Black Ops 3 brushes with its own shadowcaster material, in their own prefab (layer \"<map> shadow casters (TEST)\": delete it in Radiant to take them out). They cast the room's shadow and draw nothing. Off: the boxes draw nothing and cast nothing, as before. Test: on by default only after it is seen in game."],
    ["Lights and sky", "CWBO3_LIGHT_GROUP_SCAN", "Light group names from the game", OFF_ON1, "Searches Cold War's memory for the names of light groups the scripts switch (up to 2.5 min an export; it rarely finds any). Off: they keep their hash names."],
    ["Lights and sky", "CWBO3_SUN_FLIP", "Sun direction fix", ON_OFF_0, "Turns Cold War's sun direction into Black Ops 3's."],
    ["Lights and sky", "CWBO3_PROBE_EXPOSURE", "Probe brightness key", [["", "evcomp (default)"], ["brightnessadjust", "brightnessAdjust"]], "Which Black Ops 3 key carries the reflection probes' brightness (with the Probes extra)."],
    ["Lights and sky", "CWBO3_PROBE_BOX_MARGIN", "Probe box top margin", "0", "Raises the top of each reflection probe box by this many units (with the Probes extra)."],
    ["Sounds", "CWBO3_FX_SOUNDS", "Effect sounds", [["", "On (default)"], ["0", "Muted"]], "Sounds the effects play (fire crackle, sparks, steam). On by default (with the Entities + sounds extra). Muted: the effects play silent; the map's own ambience (sound emitters, rooms, footsteps) is not affected."],
    ["Entities", "CWBO3_GLASS", "Glass panes", [["", "Breakable (default)"], ["0", "Off"], ["solid", "Solid panes (do not break)"]], "Cold War's window glass (its glass entities), in its own prefab (layer \"<map> glass (TEST)\": delete it in Radiant to take it out). Needs the Entities + sounds extra. Breakable: every pane is a BO3 glass entity as Treyarch makes them (type glass_t7_clear_mp: it cracks and shatters; BO3's glass look, not Cold War's). Solid: Cold War's pane model with glass collision, it does not break. Off: windows stay open, as before."],
    ["Files", "CWBO3_KEEP_WORK", "Keep working files", OFF_ON1, "Keeps the export's temporary files (for the author when something went wrong; uses a lot of disk)."],
  ];
  const ADV_ALIASES = { ents: "CWBO3_ENTITY_TYPES", lift: "CWBO3_TERRAIN_LIFT", liftfade: "CWBO3_TERRAIN_LIFT_FADE", liftcap: "CWBO3_TERRAIN_LIFT_CAP" };
  // (2026-12-09, the user: "why is terrain not an option") the four parts of a map export, all on; unticked ones are left out (--parts)
  const PARTS = [
    ["models", "Models", "Every placed model (props, buildings, vehicles, foliage)."],
    ["world", "World pieces", "Walls, floors, lots: everything Cold War draws that is not a model."],
    ["splines", "Splines", "Cables, pipes and rails bent along their paths."],
    ["terrain", "Terrain", "The ground, with Cold War's own terrain shader."],
  ];
  const advFrom = v => String(v || "").split(",").map(x => x.trim()).filter(x => x.includes("="));
  const extrasFrom = v => { const s = new Set(String(v || "").split(",").map(x => x.trim()).filter(Boolean)); if (s.has("all")) { s.delete("all"); ["lights", "fx", "probes", "sky"].forEach(k => s.add(k)); } return EXTRAS.map(e => e[0]).filter(k => s.has(k)); };
  // (2026-12-19, the user: "it feels so cluttered" ... "I'm liking B") the card in tabs: Export (this map on the left, what goes in on the right,
  // the setup read back as one sentence above Export), Your exports, Folders, Advanced (its groups listed on the left) and Help. Every row and
  // switch is the one the card had before; only where it sits changed. "Play area" is called "Model limit" (the user, same day).
  const ADV_GROUPS = ["Entity types", ...new Set(SWITCHES.map(s => s[0])), "Extra switches"];
  card.className = "exp-card";
  card.innerHTML = `
    <div class="exp-stop-row" hidden><button class="exp-stop" title="Stops the export window and everything it started (Greyhound in the background, the helpers). What is finished is kept; Resume an export continues it.">STOP EXPORT</button><div class="exp-stop-note"></div></div>
    <div class="exp-tabs" role="tablist">
      <button class="exp-tab on" role="tab" data-tab="export">Export</button>
      <button class="exp-tab" role="tab" data-tab="exports">Your exports<span class="exp-tab-n exp-count"></span></button>
      <button class="exp-tab" role="tab" data-tab="folders">Folders<span class="exp-tab-n warn exp-folders-n"></span></button>
      <button class="exp-tab" role="tab" data-tab="adv">Advanced<span class="exp-tab-n accent exp-adv-n"></span></button>
      <button class="exp-tab" role="tab" data-tab="help">Help</button>
      <span class="exp-tabs-gap"></span><span class="exp-game-slot" data-slot="game-switch"></span>
    </div>
    <div class="exp-pane" data-pane="export" role="tabpanel">
      <div class="exp-cols">
        <div class="exp-col">
          <div class="exp-colhead">This map</div>
          <div class="exp-game-line"><span class="exp-dot"></span><span class="exp-game">Asking the Map Kit which map is loaded…</span></div>
          <div class="exp-name-row" title="The name the map gets in Black Ops 3: zm_ for Zombies, mp_ for Multiplayer, then small letters, digits or _. Filled in with the map's real name; change it if you like.">
            <input type="text" class="exp-name" aria-label="Map name" spellcheck="false" placeholder="mp_ or zm_ and a name">
            <span class="tag ok exp-mode" hidden></span>
          </div>
          <div class="exp-resume-row" hidden>
            <div class="exp-k">Resume from</div>
            <div class="path exp-resume"></div>
            <div class="h exp-resume-what"></div>
            <div class="path-controls"><button class="btn sm exp-resume-open">Open</button><button class="btn sm exp-resume-pick">Choose…</button><button class="btn sm exp-resume-reset" title="Back to the export that was found">Found one</button></div>
          </div>
          <div class="exp-kv">
            <span class="exp-k">Export</span>
            <select class="exp-kind" aria-label="What to export"><option value="map">Full map (new)</option><option value="resume">Resume an export</option><option value="gallery">Gallery</option><option value="fxgallery">Effects gallery</option></select>
            <span></span><div class="h exp-what"></div>
            <span class="exp-k">Template</span>
            <select class="exp-tpl" aria-label="Map template" title="The starting map install.bat makes your map from."></select>
            <span></span><div class="h exp-tpl-what">The default is fine.</div>
            <span class="exp-k" title="Black Ops 3 compiles at most 65,536 static models; big maps place more (Nuketown: 82,398, most of it distant desert foliage). Auto keeps everything that fits and, over the limit, leaves out the foliage farthest from the play area first. Collision is kept in the play area and 2,048 units around it.">Model limit</span>
            <select class="exp-play" aria-label="Model limit" title="Black Ops 3 compiles at most 65,536 static models; big maps place more (Nuketown: 82,398, most of it distant desert foliage). Auto keeps everything that fits and, over the limit, leaves out the foliage farthest from the play area first. Collision is kept in the play area and 2,048 units around it."><option value="auto">Auto: fit Black Ops 3's limit</option><option value="off">Off: keep everything (may not compile)</option><option value="8192">Foliage within 8,192 units</option><option value="16384">Foliage within 16,384 units</option><option value="32768">Foliage within 32,768 units</option></select>
            <span></span><div class="h">Black Ops 3 compiles at most 65,536 models. Auto cuts the farthest foliage, only if needed.</div>
          </div>
        </div>
        <div class="exp-col">
          <div class="exp-colhead">What goes in</div>
          <div class="exp-parts-row">
            <div class="exp-sub"><span id="label-exp-parts">Parts</span> · <span class="exp-parts-what">All four. Untick one to leave it out.</span></div>
            <div class="chips exp-parts" role="group" aria-labelledby="label-exp-parts">${PARTS.map(([k, l, tip]) => `<button class="chip on" data-k="${k}" aria-pressed="true" title="${esc(tip)}"><span class="box">${CHECK}</span>${esc(l)}</button>`).join("")}</div>
          </div>
          <div class="exp-exper-row">
            <div class="exp-sub"><span id="label-exp-extras">Extras</span> <span class="tag warn">EXPERIMENTAL</span> <span class="exp-extras-what">Off unless you turn them on. Each one is a layer of its own in the map, so you can hide or delete it in Radiant.</span></div>
            <div class="chips exp-extras" role="group" aria-labelledby="label-exp-extras">${EXTRAS.map(([k, l, tip]) => `<button class="chip" data-k="${k}" aria-pressed="false" title="${esc(tip)}"><span class="box">${CHECK}</span>${esc(l)}</button>`).join("")}
              <select class="exp-sky" aria-label="Sky picture width" style="width:110px" title="Width of the sky picture. Cold War stores 8192; smaller is lighter."><option value="1024">Sky 1K</option><option value="2048">Sky 2K</option><option value="4096">Sky 4K</option></select></div>
          </div>
          <div class="h exp-in-none" hidden>A gallery has its own pieces: nothing to choose here.</div>
        </div>
      </div>
      <div class="exp-sumbar">
        <div class="exp-sum"><div class="exp-sentence"></div><div class="exp-sum-sub"><span class="exp-adv-sum"></span><span class="exp-folders-sum"></span> · Cold War must stay on the map until the export ends.</div></div>
        <button class="btn primary exp-go" title="Cold War must be running with the map loaded. A window shows what will happen and waits for Enter. A full map often takes 20 to 60 minutes."><svg><use href="#i-export"/></svg>Export</button>
      </div>
    </div>
    <div class="exp-pane exp-exports" data-pane="exports" role="tabpanel" hidden>
      <div class="h">Pick an export, then use the buttons under it. Close Radiant, the Launcher and Black Ops III first. <b>Install</b> / <b>Uninstall</b> put a package into Black Ops III or take it out; <b>More…</b> has Inject world and Inject collision (after Compile + Light). Every button opens a window that shows what will happen and asks first; nothing is ever deleted.</div>
      <div class="exp-list-box"><div class="exp-list"></div></div>
    </div>
    <div class="exp-pane exp-folders" data-pane="folders" role="tabpanel" hidden>
      <!-- (2026-12-21, the user: "why not streamline ... less is much better") ONE folder to choose; the others follow by default and sit
           under More folders, always named on the line below so nothing is hidden -->
      <div class="opts rows">
        <div class="row stack exp-dest-row">
          <div class="lbl"><div class="t">Export folder</div><div class="h">Each export gets a folder of its own here, with the package (install.bat, uninstall.bat, READ ME.txt) and its log.</div></div>
          <div class="path-controls"><div class="path exp-root"></div><button class="btn sm exp-open">Open</button><button class="btn sm exp-dest-pick">Choose…</button><button class="btn sm exp-reset" title="Back to the default: map_kit\exports in Greyhound's export folder">Default</button></div>
          <div class="h exp-others"></div>
        </div>
      </div>
      <details class="exp-more-folders">
        <summary>More folders <span class="exp-more-what">temporary files, Map Kit cache, Cold War</span></summary>
        <div class="opts rows">
          <div class="row stack exp-work-row">
            <div class="lbl"><div class="t">Temporary files</div><div class="h">What the export reads from the game while it runs (up to about 20 GB), deleted when the map is done. Default: Windows' temp folder. A fast drive (SSD) helps.</div></div>
            <div class="path-controls"><div class="path exp-work"></div><button class="btn sm exp-work-pick">Choose…</button><button class="btn sm exp-work-reset" title="Back to the default: Windows' temp folder">Default</button></div>
          </div>
          <div class="row stack exp-cache-row">
            <div class="lbl"><div class="t">Map Kit cache</div><div class="h exp-cache-what"></div></div>
            <div class="path-controls"><div class="path exp-cache"></div><button class="btn sm exp-cache-open">Open</button></div>
          </div>
          <div class="row stack exp-cw-row">
            <div class="lbl"><div class="t">Cold War folder</div><div class="h exp-cw-what"></div></div>
            <div class="path-controls"><div class="path exp-cw"></div><button class="btn sm exp-cw-pick">Choose…</button><button class="btn sm exp-cw-reset" title="Back to the folder found by itself">Found one</button></div>
          </div>
        </div>
      </details>
    </div>
    <div class="exp-pane exp-adv" data-pane="adv" role="tabpanel" hidden>
      <div class="exp-adv-wrap">
        <div class="exp-adv-nav">${ADV_GROUPS.map(g => `<button data-g="${esc(g)}"><span>${esc(g)}</span><span class="exp-sw-n"></span></button>`).join("")}
          <button class="btn sm ghost exp-adv-reset" title="Every Advanced switch back to its default, all entity types ticked, the extra switches emptied. Asks first.">Back to defaults</button></div>
        <div class="exp-adv-panels">
          <div class="opts rows exp-sw-group" data-g="Entity types">
            <div class="row stack">
              <div class="lbl"><div class="t" id="label-exp-ents">Entity types</div><div class="h exp-ents-what">With "Entities + sounds" on. Untick a kind to leave it out.</div></div>
              <div class="chips exp-ents" role="group" aria-labelledby="label-exp-ents">${ENT_TYPES.map(([k, l, tip]) => `<button class="chip" data-k="${k}" aria-pressed="true" title="${esc(tip)}"><span class="box">${CHECK}</span>${esc(l)}</button>`).join("")}</div>
            </div>
          </div>
          ${[...new Set(SWITCHES.map(s => s[0]))].map(g => `<div class="opts rows exp-sw-group" data-g="${esc(g)}" hidden>${SWITCHES.filter(s => s[0] === g).map(([, env, label, opts, help]) => `
            <div class="row"><div class="lbl"><div class="t">${esc(label)}</div><div class="h">${esc(help)} <span class="muted">(${esc(env)})</span></div></div>
            ${Array.isArray(opts) ? `<select class="exp-sw" data-env="${env}" aria-label="${esc(label)}" style="width:240px">${opts.map(([v, l]) => `<option value="${esc(v)}">${esc(l)}</option>`).join("")}</select>`
              : `<input class="exp-sw" data-env="${env}" aria-label="${esc(label)}" style="width:240px" spellcheck="false" placeholder="${esc(opts)}">`}</div>`).join("")}</div>`).join("")}
          <div class="opts rows exp-sw-group" data-g="Extra switches" hidden>
            <div class="row stack">
              <div class="lbl"><div class="t">Extra switches</div><div class="h">Anything not listed in the other groups, when the author asks for one: one CWBO3_NAME=value per line (letters, digits, spaces, . - _). Each is written at the top of the export log. Leave empty if unsure.</div></div>
              <textarea class="exp-switches" rows="3" spellcheck="false" aria-label="Extra switches" style="width:100%;font-family:Consolas,monospace" placeholder="CWBO3_TERRAIN_LIFT_FADE=1024 2048"></textarea>
            </div>
          </div>
        </div>
      </div>
    </div>
    <div class="exp-pane exp-howto" data-pane="help" role="tabpanel" hidden>
      <div class="exp-help-cols">
        <div>
          <div class="exp-colhead">Step by step: from Cold War to playing the map in Black Ops 3</div>
          <ol>
            <li><b>Have ready:</b> Black Ops Cold War and Black Ops III with its Mod Tools (in Steam: "Call of Duty: Black Ops III - Mod Tools"), both on this PC.</li>
            <li><b>Load the map:</b> start Cold War and load the map (a custom match is enough). Stay in it until the export has finished. "This map" on the Export tab shows the map once it is found.</li>
            <li><b>Export:</b> check the map name (zm_ for Zombies, mp_ for Multiplayer). The first time, leave Template, Extras and Model limit as they are. Press <b>Export</b>.</li>
            <li><b>Wait:</b> a black window opens, says what it will do and waits for Enter. A full map often takes 20 to 60 minutes, longer on a slow disk. Do not close the window. It ends with COMPLETE or INCOMPLETE and says what is missing.</li>
            <li><b>Install:</b> close Radiant, the Launcher and Black Ops III. Open the <b>Your exports</b> tab and press <b>Install</b> (or double-click install.bat in the package folder). When it asks, choose your Black Ops III folder: the one that contains BlackOps3.exe and the Mod Tools (folders bin and radiant). Wait for "Done".</li>
            <li><b>Open it:</b> start the Mod Tools Launcher. Your map is in its list under its name. Open it in Radiant from there to look at it or change it.</li>
            <li><b>Build and play:</b> in the Launcher select the map, tick <b>Compile</b>, <b>Light</b> and <b>Link</b> (and <b>Run</b> to start the game when it is done), then press <b>Build</b>. The first build of a big map can take an hour or more.</li>
            <li><b>Collision (optional):</b> if the package has inject_collision.bat, read COLLISION READ ME.txt in the package. It runs only after one full Compile, Light and Link.</li>
            <li><b>If something goes wrong:</b> the export folder has a file named after your map ending in _export_log.txt: everything the export window said. Send that file, the package's READ ME.txt and a screenshot of the error to the author. Build errors show in the Launcher window: copy that text too.</li>
            <li><b>Take a map out again:</b> close Radiant and the Launcher, then pick the export in the <b>Your exports</b> tab and press <b>Uninstall</b> (or double-click uninstall.bat in the package). It lists everything first and asks. Nothing is lost: your map and any changed file are moved to a backup folder beside the package.</li>
            <li><b>Delete an export:</b> after Uninstall, delete its folder in Explorer (<b>Open</b> in the Your exports tab shows where it is). That folder also holds the backup with your map: copy out anything you want to keep first.</li>
          </ol>
        </div>
        <div>
          <div class="exp-colhead">Limitations</div>
          <dl>
            <dt>Not exported</dt>
            <dd>Scripts. Lights, effects, probes, the sky, animated props, the colour grade and the map's entities and sounds only with their Extras chip on. Vehicles are placed whole (they do not move or break); moving brush models (doors, panels) are not exported yet.</dd>
            <dt>Hidden in the viewer</dt>
            <dd>Models and placements you hid in the Map Kit viewer are left out, and the package lists them.</dd>
          </dl>
        </div>
      </div>
    </div>`;
  const q = sel => card.querySelector(sel);
  const input = q(".exp-name"), kind = q(".exp-kind"), what = q(".exp-what");
  let status = null, typedName = S.settings.cwbo3mapname || "";
  let pickedExport = "";          // the export picked in Your exports (its package or folder)
  input.value = typedName;
  kind.value = ["map", "resume", "gallery", "fxgallery"].includes(S.settings.cwbo3exportkind) ? S.settings.cwbo3exportkind : "map";
  const dest = () => S.settings.cwbo3dest || ownRoot;
  const resumeFolder = () => S.settings.cwbo3resumefolder || (status && status.unfinished ? status.unfinished.folder : "");
  const open = path => path ? api.openPath(path) : api.toast("No folder yet", "err");
  const short = t => t && t.length > 46 ? "…" + t.slice(-44) : t;
  let extras = extrasFrom(S.settings.cwbo3experimental);
  const skyQ = q(".exp-sky");
  skyQ.value = ["1024", "2048", "4096"].includes(String(S.settings.cwbo3skywidth)) ? String(S.settings.cwbo3skywidth) : "2048";
  const playQ = q(".exp-play");          // "Model limit" (was "Play area"): Black Ops 3's static model limit (cold-war-bo3-materials/cwbo3/playarea.py)
  playQ.value = ["auto", "off", "8192", "16384", "32768"].includes(String(S.settings.cwbo3playarea)) ? String(S.settings.cwbo3playarea) : "auto";
  const showExtras = () => {
    card.querySelectorAll(".exp-extras .chip").forEach(c => { const on = extras.includes(c.dataset.k); c.classList.toggle("on", on); c.setAttribute("aria-pressed", on ? "true" : "false"); });
    skyQ.hidden = !extras.includes("sky");
    const gal = kind.value === "gallery" || kind.value === "fxgallery";
    q(".exp-exper-row").hidden = gal;
    q(".exp-in-none").hidden = !gal;
    q(".exp-extras-what").textContent = !extras.length ? "None on."
      : "Each lands on its own layer in Radiant.";
    showSum();
  };
  // Advanced options: read back from the same setting, written with the chips (expString)
  const SWITCH_RE = /^(CWBO3|CW)_[A-Z0-9_]{1,60}=[A-Za-z0-9_.\- ]{0,200}$/i;
  // the saved entries, the card's short names (ents, lift ...) turned into the switch they set
  const advPairs = advFrom(S.settings.cwbo3experimental).map(x => { const i = x.indexOf("="), k = x.slice(0, i).trim(); return [ADV_ALIASES[k.toLowerCase()] || k.toUpperCase(), x.slice(i + 1).trim()]; });
  const advVal = env => { const p = advPairs.find(([k]) => k === env); return p ? p[1] : null; };
  let entsOn = (advVal("CWBO3_ENTITY_TYPES") || ENT_TYPES.map(e => e[0]).join(",")).replace(/\+/g, ",").split(",").filter(k => ENT_TYPES.some(e => e[0] === k));
  let partsOn = (advVal("PARTS") || PARTS.map(e => e[0]).join(",")).replace(/\+/g, ",").split(",").filter(k => PARTS.some(e => e[0] === k));
  if (!partsOn.length) partsOn = PARTS.map(e => e[0]);
  const switchesQ = q(".exp-switches");
  const swCtl = [...card.querySelectorAll(".exp-sw")];
  const listed = new Set(SWITCHES.map(s => s[1]));
  swCtl.forEach(c => {
    const v = advVal(c.dataset.env);
    if (v === null) return;
    if (c.tagName === "SELECT") { const o = [...c.options].find(o => o.value.toLowerCase() === v.toLowerCase()); c.value = o ? o.value : ""; }
    else c.value = v;
  });
  switchesQ.value = advPairs.filter(([k]) => k !== "CWBO3_ENTITY_TYPES" && k !== "PARTS" && !listed.has(k)).map(([k, v]) => k + "=" + v).join("\n");
  const advTokens = () => {
    const t = [];
    if (partsOn.length < PARTS.length) t.push("parts=" + partsOn.join("+"));
    if (entsOn.length < ENT_TYPES.length) t.push("ents=" + (entsOn.join("+") || "none"));
    swCtl.forEach(c => { const v = c.value.trim().replace(/\s+/g, " "); if (v) t.push(c.dataset.env + "=" + v); });
    switchesQ.value.split(/\r?\n/).map(x => x.trim()).filter(Boolean).forEach(x => t.push(x));
    return t;
  };
  const expString = () => [...extras, ...advTokens()].join(",");
  const showAdv = () => {
    card.querySelectorAll(".exp-parts .chip").forEach(c => { const on = partsOn.includes(c.dataset.k); c.classList.toggle("on", on); c.setAttribute("aria-pressed", on ? "true" : "false"); });
    const offParts = PARTS.filter(e => !partsOn.includes(e[0])).map(e => e[1].toLowerCase());
    q(".exp-parts-what").textContent = offParts.length ? "Left out: " + offParts.join(", ") + "." : "All four. Untick one to leave it out.";
    q(".exp-parts-row").hidden = kind.value !== "map";          // a gallery has its own parts; a resumed export keeps the parts it was started with
    card.querySelectorAll(".exp-ents .chip").forEach(c => { const on = entsOn.includes(c.dataset.k); c.classList.toggle("on", on); c.setAttribute("aria-pressed", on ? "true" : "false"); });
    const off = ENT_TYPES.filter(e => !entsOn.includes(e[0])).map(e => e[1].toLowerCase());
    q(".exp-ents-what").textContent = (extras.includes("entities") ? "" : "Only with the Extras chip \"Entities + sounds\" on. ")
      + (off.length ? "Left out: " + off.join(", ") + "." : "All kinds. Untick one to leave it out.");
    // (2026-12-11, the user: "it says 1 set but doesn't show where") name what is set, count it per group and mark its row
    const setNames = [];
    if (partsOn.length < PARTS.length) setNames.push("Map parts");
    if (entsOn.length < ENT_TYPES.length) setNames.push("Entity types");
    swCtl.forEach(c => {
      const on = !!c.value.trim();
      const row = c.closest(".row");
      if (row) { row.style.boxShadow = on ? "inset 3px 0 0 var(--accent, #e8825f)" : ""; row.style.paddingLeft = on ? "8px" : ""; }
      if (on) setNames.push(c.getAttribute("aria-label") || c.dataset.env);
    });
    switchesQ.value.split(/\r?\n/).map(x => x.trim()).filter(Boolean).forEach(x => setNames.push(x.split("=")[0]));
    // (2026-12-19, B) each group's count on its button in the Advanced tab; the tab and the line above Export name what is set. Parts live on
    // the Export tab (the sentence says which), so they are not counted as Advanced here.
    const extraN = switchesQ.value.split(/\r?\n/).map(x => x.trim()).filter(Boolean).length;
    card.querySelectorAll(".exp-adv-nav button[data-g]").forEach(b => {
      const g = b.dataset.g, d = [...card.querySelectorAll(".exp-sw-group")].find(x => x.dataset.g === g);
      const k = g === "Entity types" ? (entsOn.length < ENT_TYPES.length ? 1 : 0) : g === "Extra switches" ? extraN : d ? [...d.querySelectorAll(".exp-sw")].filter(c => c.value.trim()).length : 0;
      b.querySelector(".exp-sw-n").textContent = k ? k + " set" : "";
    });
    const advNames = setNames.filter(s => s !== "Map parts");
    const shown = advNames.slice(0, 3).join(", ") + (advNames.length > 3 ? " +" + (advNames.length - 3) + " more" : "");
    q(".exp-adv-n").textContent = advNames.length ? advNames.length + " set" : "";
    q(".exp-adv-sum").textContent = advNames.length ? "Advanced: " + advNames.length + " set (" + shown + ") · " : "";
    showSum();
  };
  const saveAdv = async () => {
    const bad = switchesQ.value.split(/\r?\n/).map(x => x.trim()).filter(x => x && !SWITCH_RE.test(x));
    if (bad.length) { api.toast("Not a switch: " + bad[0] + " (use CWBO3_NAME=value; letters, digits, spaces, . - _)", "err"); return false; }
    const badVal = swCtl.find(c => c.tagName === "INPUT" && c.value.trim() && !/^[A-Za-z0-9_.\- ]{1,200}$/.test(c.value.trim()));
    if (badVal) { api.toast(badVal.getAttribute("aria-label") + ": only letters, digits, spaces, . - _", "err"); return false; }
    await api.app.setSettings({ cwbo3experimental: expString() });
    showAdv();
    return true;
  };
  // (2026-12-05) "Map template": the templates in the user's own Black Ops III folder for the kind the name starts with (zm_ / mp_), read by the
  // Map Kit (export-status map_templates, cold-war-bo3-materials/cwbo3/templates.py). "" in the setting = the game's own Mod Level.
  const tplQ = q(".exp-tpl");
  const nameKind = () => { const v = (input.value || (status && status.default_name) || "").trim().toLowerCase(); return v.startsWith("mp_") ? "mp" : "zm"; };
  const tplDefault = k => { const mt = status && status.map_templates; return (mt && mt.default && mt.default[k]) || (k === "mp" ? "MP Mod Level" : "ZM Mod Level"); };
  const fillTemplates = () => {
    const k = nameKind(), def = tplDefault(k), mt = status && status.map_templates;
    const list = ((mt && mt.templates) || []).filter(t => t.kind === k);
    if (!list.some(t => t.name === def)) list.unshift({ name: def, kind: k, default: true, about: "the game's own" });
    const want = S.settings.cwbo3template || "";
    // (2026-12-10, a user: "why does it say this when I clearly have it?") a saved template that could not be CHECKED (the Black Ops III folder
    // not found here) is kept, not replaced by the default and called "not a zm_ template": install.bat checks it on the real folder
    const unchecked = !!status && (!mt || !mt.bo3);
    if (unchecked && want && !list.some(t => t.name === want))
      list.push({ name: want, kind: k, about: "your choice: install.bat checks it on your Black Ops III folder (if it is not there, the game's own is used)" });
    const pick = list.some(t => t.name === want) ? want : def;
    tplQ.innerHTML = list.map(t => `<option value="${esc(t.name)}">${esc(t.name)}${t.default ? " (default)" : ""}</option>`).join("");
    tplQ.value = pick;
    const cur = list.find(t => t.name === pick), about = cur && cur.about ? cur.about.charAt(0).toUpperCase() + cur.about.slice(1) + "." : "";
    q(".exp-tpl-what").textContent = ""
      + (!status ? "Checking which templates your Black Ops III has…"
        : unchecked ? "Not listed: choose your Black Ops III folder in Greyhound's settings. "
        : "")
      + (want && want !== pick && !unchecked ? `${want} is not ${k === "mp" ? "an" : "a"} ${k}_ template in your Black Ops III: ${def} is used. ` : "")
      + about;
    showSum();
  };
  // (2026-12-19, B, from concept C) the setup read back as one sentence above Export, and Multiplayer / Zombies beside the name. Only reads the
  // controls; nothing is changed from here.
  const showSum = () => {
    const k = kind.value, u = status && status.unfinished;
    const nm = (input.value.trim() || (status && status.default_name) || "").toLowerCase();
    const mode = q(".exp-mode");
    mode.textContent = nm.startsWith("mp_") ? "Multiplayer" : nm.startsWith("zm_") ? "Zombies" : "";
    mode.hidden = !mode.textContent;
    const b = t => "<b>" + esc(t) + "</b>";
    let s;
    if (k === "resume") {
      const mine = S.settings.cwbo3resumefolder, r = resumeFolder();
      s = !r ? "Nothing to resume was found yet: choose its folder on the left."
        : "Resume " + b(!mine && u ? u.name : r.split(/[\\/]/).pop()) + (!mine && u ? ": still to do " + b(u.parts_left.join(", ")) : "") + ".";
    } else {
      s = "Export " + b(k === "gallery" ? "a model gallery" : k === "fxgallery" ? "an effects gallery" : "the full map")
        + " as " + (nm ? '<b class="mono">' + esc(nm) + "</b>" : "the map's own name") + " on " + b(tplQ.value || "the default template");
      if (k === "map") {
        const parts = partsOn.length === PARTS.length ? "all " + PARTS.length + " parts" : PARTS.filter(e => partsOn.includes(e[0])).map(e => e[1]).join(", ");
        s += " with " + b(parts) + " and " + (extras.length ? b(extras.length + (extras.length === 1 ? " extra" : " extras")) : "no extras");
      }
      if (playQ.value !== "auto") s += ", model limit " + b(playQ.selectedOptions[0] ? playQ.selectedOptions[0].textContent : playQ.value);
      s += ".";
    }
    q(".exp-sentence").innerHTML = s;
    q(".exp-sentence").title = extras.length && k !== "resume" ? "Extras: " + EXTRAS.filter(e => extras.includes(e[0])).map(e => e[1]).join(", ") : "";
  };
  tplQ.addEventListener("change", async () => { await api.app.setSettings({ cwbo3template: tplQ.value === tplDefault(nameKind()) ? "" : tplQ.value }); fillTemplates(); });
  // (2026-12-10, the user: "just add a big red stop button, it stops all") shown while an export runs; the card asks every few seconds then
  let pollTimer = 0, pollBoost = 0;
  const poll = () => {
    clearTimeout(pollTimer);
    if (!card.isConnected && pollBoost <= 0) return;
    if ((status && status.running_export) || pollBoost > 0) pollTimer = setTimeout(() => { pollBoost = Math.max(0, pollBoost - 1); refresh(); }, 4000);
  };
  const showStop = () => {
    const re = status && status.running_export;
    q(".exp-stop-row").hidden = !re;
    if (re) q(".exp-stop-note").textContent = "An export is running" + (re.label ? " (" + re.label + ")" : "") + (re.minutes != null ? ", for " + Math.round(re.minutes) + " min" : "") + ". Stop ends its window and everything it started; what is finished is kept.";
    poll();
  };
  const show = () => {
    showStop();
    const k = kind.value, u = status && status.unfinished;
    what.textContent = k === "fxgallery" ? "Every effect once, in rows."
      : k === "gallery" ? "Every model once, in rows."
      : k === "resume" ? "Continue an unfinished export."
      : "Models, world, splines, terrain, collision.";
    q(".exp-name-row").hidden = k === "resume";
    q(".exp-resume-row").hidden = k !== "resume";
    q(".exp-dest-row").hidden = k === "resume";
    const d = dest();
    q(".exp-root").textContent = d || "the Map Kit folder beside Greyhound"; q(".exp-root").title = d;
    q(".exp-reset").hidden = !S.settings.cwbo3dest;
    const w = S.settings.cwbo3work || "";
    q(".exp-work").textContent = w || "Windows' temp folder (%TEMP%), the default";
    q(".exp-work").title = w || "%TEMP%\\cwbo3";
    q(".exp-work-reset").hidden = !w;
    const gf = (status && status.game_files) || null, cwSet = S.settings.cwinstallroot || "";
    const cwPath = cwSet || (gf && gf.cw) || "";
    q(".exp-cw").textContent = cwPath || (status ? "Not found yet: the export looks for it and asks" : "Checking…");
    q(".exp-cw").title = cwPath;
    q(".exp-cw-reset").hidden = !cwSet;
    const cwBad = cwSet && gf && gf.cw !== cwSet;
    q(".exp-cw-what").textContent = "The folder with BlackOpsColdWar.exe. Found by itself; choose it only if that fails. "
      + (cwBad ? "!! There is no BlackOpsColdWar.exe in the folder you chose: it is not used. " : "")
      + (!gf ? "" : gf.ready ? `Game files ready for ${gf.zone}.` : gf.zone ? `Game files for ${gf.zone} are set up first (once per map, a few minutes).` : (status && status.game_running ? `Game files: ${gf.why}.` : ""));
    // (2026-12-19, the user: "why the fuck is that even a default especially when its not shown any where in greyhound") the Map Kit's cache
    // folder: chosen in the Map Kit's own settings (plugin_data\cold-war-mapkit\settings.json "folder"), shown here so it is never hidden
    const cache = (status && status.cache_root) || "";
    q(".exp-cache").textContent = cache || (status ? "Not reported (an older Map Kit)" : "Checking…"); q(".exp-cache").title = cache;
    q(".exp-cache-what").textContent = "Placements, prepared game files and the model library, for each map. "
      + (status && status.home_source === "custom" ? "Chosen in the Map Kit's launcher (Map Kit… on its plugin card)." : status && status.home_source === "export" ? "Follows Greyhound's export folder." : "");
    // the line under the Export folder: where the other folders are (never hidden), and a wrong Cold War folder opens More folders itself
    q(".exp-others").textContent = "Temporary files: " + (w || "Windows' temp folder") + "  ·  Map Kit cache: " + (cache || (status ? "not reported" : "checking…"))
      + (cwBad ? "  ·  !! Cold War folder: the one you chose has no BlackOpsColdWar.exe (More folders)" : "");
    if (cwBad && !KEEP.moreFoldersSeen) { q(".exp-more-folders").open = true; KEEP.moreFoldersSeen = true; }
    q(".exp-folders-sum").textContent = (k === "resume" ? "into " + (short(resumeFolder()) || "the export you choose") : "into " + (short(d) || "the Map Kit's exports folder"))
      + (cwBad ? " · !! Cold War folder: the one you chose has no BlackOpsColdWar.exe (Folders tab, More folders)" : "");
    q(".exp-folders-n").textContent = cwBad ? "!!" : "";
    const r = resumeFolder();
    q(".exp-resume").textContent = r || "No unfinished export of the loaded map was found. Choose its folder."; q(".exp-resume").title = r;
    q(".exp-resume-reset").hidden = !S.settings.cwbo3resumefolder;
    q(".exp-resume-what").textContent = S.settings.cwbo3resumefolder ? "The folder you chose. A started export keeps the name it was started with."
      : u ? `Found: ${u.name} · made: ${u.parts_made.join(", ") || "nothing"} · still to do: ${u.parts_left.join(", ")}`
      : "The folder of the export itself: its name ends in _bo3_map.";
    q(".exp-game").textContent = !status ? "Asking the Map Kit which map is loaded…"
      : !status.game_running ? "Not loaded: start Cold War and load the map (a custom match is enough)."
      : `In Cold War now: ${status.label} (${status.map_id})` + (u ? ` · an export of this map is unfinished: ${u.name}, still to do ${u.parts_left.join(", ")}. Choose "Resume an export" to continue it.` : "");
    q(".exp-game").style.color = status && status.game_running && u ? "var(--warn, #d9a441)" : "";
    q(".exp-dot").className = "exp-dot" + (status && status.game_running ? (u ? " warn" : " live") : "");
    // (2026-12-10, the user: "why does it auto correct directly in the box ... that mess users up") the card NEVER changes the text in the box.
    // An empty box exports under the map's own name, shown as grey hint text; what is typed stays as typed. A name another Cold War map's
    // export already uses is warned about in big letters by the export window before Enter.
    input.placeholder = status && status.default_name ? status.default_name + "  (this map's own name)" : "mp_ or zm_ and a name";
    fillTemplates();
    const L = (status && status.exports) || [];
    const inst = L.filter(e => e.installed === "installed" || e.installed === "partly installed").length;
    q(".exp-count").textContent = L.length ? L.length + (inst ? " · " + inst + " installed" : "") : "";
    const box = q(".exp-list");
    // (2026-12-10, a user ran an OLD Greyhound from another folder without knowing) which Greyhound this is: folder, build, code fingerprint
    let gb = box.parentElement.querySelector(".exp-build");
    if (!gb) { gb = document.createElement("div"); gb.className = "h exp-build"; gb.style.cssText = "padding:2px 0 8px;overflow-wrap:anywhere"; box.before(gb); }
    const g = status && status.greyhound;
    gb.textContent = g ? "This Greyhound: " + g.folder + (g.made ? " · built " + new Date(g.made).toLocaleString([], { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" }) : "") + " · code " + g.code : "";
    box.innerHTML = L.length ? "" : '<div class="h" style="padding:6px 0">None yet.</div>';
    if (!L.length) return;
    // (2026-12-14, the user: "one row the user can select from different maps so they all use the same buttons ... like a dropdown of map
    // selections") one picker for every export, its folder under it, and ONE row of buttons for the picked one; rare actions under More.
    const key = e => e.package || e.folder + (e.into ? "@" + e.into : "");
    if (!L.some(e => key(e) === pickedExport)) pickedExport = key(L.find(e => e.this_map) || L.find(e => e.installed === "installed") || L[0]);
    const kindName = e => e.kind === "gallery" ? "gallery" : e.kind === "fxgallery" ? "effects gallery" : "full map";
    const instName = e => e.no_package ? "Installed, package gone" : !e.package ? "" : e.installed === "installed" ? "Installed" : e.installed === "partly installed" ? "Partly installed" : "Not installed";
    const wrap = document.createElement("div");
    wrap.innerHTML = '<select class="exp-pick" aria-label="Your exports" style="width:100%"></select>'
      + '<div class="h exp-pick-info" style="overflow-wrap:anywhere;padding:6px 0 8px"></div><div class="exp-row-btns" style="display:flex;gap:6px;flex-wrap:wrap"></div>';
    box.appendChild(wrap);
    const sel = wrap.querySelector(".exp-pick");
    sel.innerHTML = L.map(e => `<option value="${esc(key(e))}">${esc(e.name + " · " + (e.into ? "inside your map " + e.into : kindName(e)) + (instName(e) ? " · " + instName(e) : "") + (e.state === "done" ? "" : " · " + e.state) + (e.this_map ? " · the loaded map" : ""))}</option>`).join("");
    sel.value = pickedExport;
    const draw = () => {
      const e = L.find(x => key(x) === pickedExport) || L[0];
      const info = wrap.querySelector(".exp-pick-info");
      info.textContent = "";
      if (e.package) {
        const tag = document.createElement("span");
        tag.className = "tag " + (e.installed === "installed" ? "ok" : e.installed === "partly installed" ? "warn" : "muted");
        tag.textContent = instName(e);
        info.append(tag, " ");
      }
      // (2026-12-21, the user: "Does inject world work if the user deleted their previous greyhound which held their packages?") a map installed
      // in Black Ops III whose package folder is not here: Inject world needs only Black Ops III's own files, so it is offered by the map's name
      if (e.no_package) info.append(e.into
        ? "Installed into your map " + e.into + " (Install into my map), but its package folder is not here any more. Inject world still works on " + e.into + ": it reads only Black Ops III's own files (the Cold War prefab must still sit at 0 0 0, not turned). Uninstall needs the package. "
        : "In Black Ops III, but its package folder is not here any more (an older Greyhound folder deleted or moved?). Inject world still works: it reads only Black Ops III's own files. Install, Repair and Uninstall need the package. ");
      if (e.parts_left.length && e.kind === "map") info.append("Still to do: " + e.parts_left.join(", ") + " · ");
      info.append(e.package || e.folder);
      info.style.color = e.state === "done" ? "" : "var(--warn, #d9a441)";
      const ctl = wrap.querySelector(".exp-row-btns");
      ctl.textContent = "";
      const btn = (label, cls, fn, title) => { const b = document.createElement("button"); b.className = cls; b.textContent = label; if (title) b.title = title; b.addEventListener("click", fn); ctl.appendChild(b); return b; };
      const more = [];
      if (e.package && e.state === "done") {
        if (e.installed !== "installed") btn("Install", "btn sm primary", () => pkgAction("install", e), "Runs this package's install.bat in a window: it shows what it will copy into Black Ops III and asks first");
        // (2026-12-10, the user: "add repair package option") brings the package's installer up to this Greyhound (also adds inject_world.bat
        // to exports made before it), then its install.bat UPDATES the map in Black Ops III. No export.
        if (e.installed !== "not installed") btn("Repair", "btn sm", () => pkgAction("repair", e), "Fixes this installed map without exporting it again: brings the package's installer up to this Greyhound (older exports get inject_world.bat too), then runs install.bat. It updates the map in Black Ops III and asks first");
        if (e.installed !== "not installed") btn("Uninstall", "btn sm", () => pkgAction("uninstall", e), "Takes this package out of Black Ops III in a window: it lists everything first and asks. Your map and changed files are moved to a backup folder, never deleted");
        // (2026-12-14, the user: "have inject world under more, add inject collision there too") the two injects into the compiled map
        if (e.installed !== "not installed" && e.kind === "map") more.push(["Inject world", () => pkgAction("world", e), "After Compile + Light: the world drawn as world surfaces instead of placed models, which stops the flicker. Then Link. Run it again after every Compile + Light (after Inject collision, when you use both)"]);
        if (e.installed !== "not installed" && e.collision) more.push(["Inject collision", () => pkgAction("collision", e), "After the map is compiled, lit and linked once: Cold War's world collision into the compiled map (it compiles and links by itself). When you use Inject world too, run this first"]);
        // (2026-12-15, the user: "targeted updates, repairs, or hotfixes (such as repairing or updating audio) without requiring a full re-export")
        // one part of the package made again (cw_bo3.py patch), then the installed map updated from it like Repair; the Map Kit's UPDATE_PARTS
        // (2026-12-15, the user: "into maps that already exist in my black ops 3 radiant") the Cold War map as one prefab in a map of the user's
        if (e.installed === "not installed" && e.kind === "map") more.push(["Install into my map…", () => pkgAction("into", e), "Puts this Cold War map into a map you already have in Black Ops III (instead of a map of its own): the window lists your maps. Your map's sun, sky, fog and sounds stay yours; uninstall takes out only what it added"]);
        if (e.kind === "map") more.push(["Update parts…", () => setTimeout(() => openExportMenu(ctl.lastElementChild, UPDATE_PARTS.map(([part, label, title]) => [label, () => pkgAction("update", e, part, label), title])), 0), "Makes one part of this map again from Cold War's files (sounds, lights, effects, entities, ropes, decals, UV fix) without exporting it again; an installed map is updated from it. Asks first"]);
        if (e.kind === "map") more.push(["Add clutter", () => pkgAction("clutter", e), "Adds Cold War's clutter (oil cans, hub caps, grass, cacti) to this package; the static model limit is planned again"]);
        if (e.kind === "map" && /^zm_/i.test(e.name)) more.push(["Make an MP copy", () => pkgAction("mp", e), "A multiplayer copy of this zombies map beside it; this package is not changed"]);
        if (e.kind === "map" && /^mp_/i.test(e.name)) more.push(["Make a ZM copy", () => pkgAction("zm", e), "A zombies copy of this multiplayer map beside it; this package is not changed"]);
      }
      if (e.no_package) btn("Inject world", "btn sm primary", () => pkgAction("world", e), "After Compile + Light: the world drawn as world surfaces instead of placed models, which stops the flicker. Then Link. Run it again after every Compile + Light. Reads only Black Ops III's own files (no package needed)");
      btn("Open", "btn sm", () => open(e.package || e.folder), "Shows the folder in Explorer");
      if (more.length) btn("More…", "btn sm", ev => openExportMenu(ev.currentTarget, more), "Install into my map, Inject world, Inject collision, Update parts, Add clutter, or a zombies / multiplayer copy");
    };
    sel.addEventListener("change", () => { pickedExport = sel.value; draw(); });
    draw();
  };
  // the More… menu of the export picker: the window's own menu style (#rowMenu), one shared element
  const openExportMenu = (anchor, items) => {
    let m = document.getElementById("expMoreMenu");
    if (!m) {
      m = document.createElement("div"); m.className = "menu"; m.id = "expMoreMenu"; document.body.appendChild(m);
      document.addEventListener("mousedown", ev => { if (!ev.target.closest("#expMoreMenu")) m.classList.remove("show"); });
      document.addEventListener("scroll", () => m.classList.remove("show"), true);          // a fixed menu would stay behind when the card scrolls
    }
    m.textContent = "";
    for (const [label, fn, title] of items) {
      const b = document.createElement("button"); b.textContent = label; if (title) b.title = title;
      b.addEventListener("click", () => { m.classList.remove("show"); fn(); });
      m.appendChild(b);
    }
    m.classList.add("show");
    const r = anchor.getBoundingClientRect();
    m.style.left = Math.max(8, Math.min(r.left, innerWidth - m.offsetWidth - 8)) + "px";
    m.style.top = Math.min(r.bottom + 4, innerHeight - m.offsetHeight - 8) + "px";
  };
  // the parts More > Update parts… offers: [Map Kit part, label, what it does]; only parts that need no running game
  const UPDATE_PARTS = [
    ["sounds", "Sounds", "Cold War's sounds for the emitters, rooms, step and bump triggers, converted again"],
    ["lights", "Lights", "The lights from the map's data placed again"],
    ["effects", "Effects", "Effect brightness and the looping vehicle lights (light bars, blinkers, head lights)"],
    ["entities", "Entities", "Triggers, volumes, structs, spawns and sound pieces translated again"],
    ["ropes", "Ropes", "Rope entities with their end points from the map's files"],
    ["decals", "Decals", "Volume decals (graffiti) and terrain decals (road edges, tire tracks)"],
    ["uvs", "UV fix", "Model UVs repaired (far-away UVs and ones the linker refuses)"],
  ];
  const pkgAction = async (action, e, part, partLabel) => {
    if (action === "into") {
      const answer = await api.dialog("Install " + e.name + " into one of your maps?", "Close Radiant, the Launcher and Black Ops III first. A window opens and lists the maps you have in Black Ops III; pick one by its number. The Cold War map's files are installed as usual, and your map gets the Cold War map as one prefab (at 0 0 0) with its scripts and sound aliases. Your map's sun, sky, fog, colour grade, rooms and minimap are not changed. Everything added is recorded: uninstall.bat takes out exactly that and leaves your map. Then Compile, Light and Link your map.",
        [{ id: "cancel", label: "Cancel" }, { id: "go", label: "Choose my map", primary: true }]);
      if (answer !== "go") return;
    }
    if (action === "update") {
      const inst = e.installed !== "not installed";
      const answer = await api.dialog("Update " + partLabel + " in " + e.name + "?", "Close Radiant, the Launcher and Black Ops III first. A window opens: it makes " + partLabel.toLowerCase() + " of this package again from Cold War's files (no export; Cold War does not need to run)" + (inst ? ", then updates the installed map from the package the way Repair does: install.bat shows what it will update and asks first. Then Compile / Link as usual." : ". Then press Install."),
        [{ id: "cancel", label: "Cancel" }, { id: "go", label: "Update " + partLabel, primary: true }]);
      if (answer !== "go") return;
    }
    if (action === "uninstall") {
      const answer = await api.dialog("Uninstall " + e.name + "?", "Close Radiant, the Launcher and Black Ops III first. A window opens and lists everything it would take out of Black Ops III, then asks you to type YES before it does anything. Nothing is lost: files identical to the package are deleted (the package still has them); your map, its compiled files and anything that differs are moved to a backup folder (uninstalled_...) beside the package. To install it again later, press Install.",
        [{ id: "cancel", label: "Cancel" }, { id: "go", label: "Open the uninstall window", primary: true }]);
      if (answer !== "go") return;
    }
    if (action === "world") {
      const answer = await api.dialog("Inject the world into " + (e.into ? "your map " + e.into + " (Cold War " + e.name + ")" : e.name) + "?", "Do this after Compile + Light in the Launcher (with the world prefab, as usual), with Radiant and Black Ops III closed. A window opens: it takes the world pieces out of the compiled map and adds their triangles as world surfaces, which stops the flicker, then asks you to type YES before it writes anything (a copy of the compiled map is kept). Then Link the map: Link only, do not run Light again after it (Light would bake over the injected map). A new Compile undoes it: run it again after every Compile + Light. Inject collision compiles the map again too: when you use both, run Inject collision first.",
        [{ id: "cancel", label: "Cancel" }, { id: "go", label: "Inject the world", primary: true }]);
      if (answer !== "go") return;
    }
    if (action === "collision") {
      const answer = await api.dialog("Inject the collision into " + e.name + "?", "Do this after the map is compiled, lit and linked once in the Launcher, with Radiant and Black Ops III closed. A window opens and runs this package's inject_collision.bat: it checks first and asks before it changes anything, then compiles the map's BSP again, injects Cold War's world collision, verifies and links. When you use Inject world too, run this FIRST: its compile throws an injected world away.",
        [{ id: "cancel", label: "Cancel" }, { id: "go", label: "Inject the collision", primary: true }]);
      if (answer !== "go") return;
    }
    if (action === "repair") {
      const answer = await api.dialog("Repair " + e.name + "?", "Close Radiant, the Launcher and Black Ops III first. A window opens: it brings this package's installer up to this Greyhound (nothing else in the package changes), then runs install.bat, which shows what it will update and asks first. Your map file and your own changes are kept. It takes a few minutes, no export.",
        [{ id: "cancel", label: "Cancel" }, { id: "go", label: "Repair", primary: true }]);
      if (answer !== "go") return;
    }
    if (action === "mp") {
      const mp = "mp_" + e.name.replace(/^(mp_|zm_)/i, "");
      const tpl = S.settings.cwbo3template && /^mp/i.test(S.settings.cwbo3template) ? S.settings.cwbo3template : "MP Mod Level";
      const answer = await api.dialog("Make a multiplayer copy of " + e.name + "?", "A new package " + mp + " is made beside this one, from the \"" + tpl + "\" template. Every name inside follows; the files are shared on disk, so it takes almost no extra space. This package is not changed. Then press Install on the new row.",
        [{ id: "cancel", label: "Cancel" }, { id: "go", label: "Make the MP copy", primary: true }]);
      if (answer !== "go") return;
    }
    if (action === "zm") {
      const zm = "zm_" + e.name.replace(/^(mp_|zm_)/i, "");
      const tpl = S.settings.cwbo3template && /^zm/i.test(S.settings.cwbo3template) ? S.settings.cwbo3template : "ZM Mod Level";
      const answer = await api.dialog("Make a zombies copy of " + e.name + "?", "A new package " + zm + " is made beside this one, from the \"" + tpl + "\" template (Template on the Export tab chooses it). Every name inside follows; the files are shared on disk, so it takes almost no extra space. This package is not changed. Cold War's multiplayer maps have no zombie data: the copy has the template's basics, so lay out zones and zombie spawners in Radiant to play it as a real zombies map. Then press Install on the new row.",
        [{ id: "cancel", label: "Cancel" }, { id: "go", label: "Make the ZM copy", primary: true }]);
      if (answer !== "go") return;
    }
    if (action === "clutter") {
      const answer = await api.dialog("Add clutter to " + e.name + "?", "Cold War's clutter (oil cans, hub caps, grass, cacti) is added to this package, read from the game files. Black Ops 3's static model limit is planned again with it: clutter near the play area stays, the foliage farthest away gives way (left_out_play_area.txt lists it). A window shows each step; it takes a few minutes. Afterwards press Install (or run install.bat again if the map is installed already) and build the map.",
        [{ id: "cancel", label: "Cancel" }, { id: "go", label: "Add clutter", primary: true }]);
      if (answer !== "go") return;
    }
    // (2026-12-21 review) a Greyhound started before this Map Kit was installed does not store cwbo3pkgmap (it learns the Map Kit's settings when
    // it starts): said, instead of a window that says "no package was chosen"
    if (e.no_package && !("cwbo3pkgmap" in api.app.settings() && "cwbo3pkginto" in api.app.settings())) { api.toast("Restart Greyhound first: the Map Kit was updated while it was running", "err"); return; }
    await api.app.setSettings({ cwbo3pkgaction: action, cwbo3pkgfolder: e.package, cwbo3pkgpart: part || "", cwbo3pkgmap: e.no_package ? e.name : "", cwbo3pkginto: e.no_package && e.into ? e.into : "" });
    const r = await api.run("package-bo3");
    api.toast(r && r.ok ? "A window opened: it shows what will happen and asks first" : "Could not start: " + ((r && r.message) || "unknown error"), r && r.ok ? "ok" : "err");
  };
  show(); showExtras();
  const refresh = () => api.query("export-status").then(r => { status = r && r.ok ? r.result : { game_running: false, exports: [] }; show(); }).catch(() => { status = { game_running: false, exports: [] }; show(); });
  refresh();
  // (2026-12-19, B) the tabs; the one open is kept while Greyhound runs (the card is rebuilt when the page is shown again)
  const tabTo = (t, first) => {
    KEEP.expTab = t;
    card.querySelectorAll(".exp-tab").forEach(b => { const on = b.dataset.tab === t; b.classList.toggle("on", on); b.setAttribute("aria-selected", on ? "true" : "false"); });
    card.querySelectorAll(".exp-pane").forEach(d => { d.hidden = d.dataset.pane !== t; });
    if (t === "exports" && !first) refresh();          // the install state may have changed since the card was built
  };
  card.querySelectorAll(".exp-tab").forEach(b => b.addEventListener("click", () => tabTo(b.dataset.tab)));
  tabTo(["export", "exports", "folders", "adv", "help"].includes(KEEP.expTab) ? KEEP.expTab : "export", true);
  const advTo = g => {
    KEEP.expAdvGroup = g;
    card.querySelectorAll(".exp-adv-nav button[data-g]").forEach(b => b.classList.toggle("on", b.dataset.g === g));
    card.querySelectorAll(".exp-sw-group").forEach(d => { d.hidden = d.dataset.g !== g; });
  };
  card.querySelectorAll(".exp-adv-nav button[data-g]").forEach(b => b.addEventListener("click", () => advTo(b.dataset.g)));
  q(".exp-adv-reset").addEventListener("click", async () => {
    const setNow = advTokens().filter(t => !t.startsWith("parts="));
    if (!setNow.length) { api.toast("Everything in Advanced is at its default already", "ok"); return; }
    const answer = await api.dialog("Set Advanced back to the defaults?", "Every switch in Advanced goes back to its default, every entity type is ticked again and the extra switches are emptied (" + setNow.length + " set now: " + setNow.join(", ") + "). Parts and Extras on the Export tab stay as they are.",
      [{ id: "cancel", label: "Cancel" }, { id: "go", label: "Back to defaults", primary: true }]);
    if (answer !== "go") return;
    swCtl.forEach(c => { c.value = ""; });
    switchesQ.value = "";
    entsOn = ENT_TYPES.map(e => e[0]);
    await saveAdv();
  });
  input.addEventListener("input", () => { typedName = input.value.trim(); fillTemplates(); });          // zm_ / mp_ decides which templates fit
  kind.addEventListener("change", async () => { await api.app.setSettings({ cwbo3exportkind: kind.value }); show(); showExtras(); showAdv(); });
  card.querySelectorAll(".exp-extras .chip").forEach(c => c.addEventListener("click", async () => {
    const k = c.dataset.k;
    extras = extras.includes(k) ? extras.filter(x => x !== k) : EXTRAS.map(e => e[0]).filter(x => x === k || extras.includes(x));
    await api.app.setSettings({ cwbo3experimental: expString() });
    showExtras();
    showAdv();
  }));
  card.querySelectorAll(".exp-parts .chip").forEach(c => c.addEventListener("click", async () => {
    const k = c.dataset.k;
    const next = partsOn.includes(k) ? partsOn.filter(x => x !== k) : PARTS.map(e => e[0]).filter(x => x === k || partsOn.includes(x));
    if (!next.length) { api.toast("Keep at least one part", "err"); return; }
    partsOn = next;
    await saveAdv();
  }));
  card.querySelectorAll(".exp-ents .chip").forEach(c => c.addEventListener("click", async () => {
    const k = c.dataset.k;
    entsOn = entsOn.includes(k) ? entsOn.filter(x => x !== k) : ENT_TYPES.map(e => e[0]).filter(x => x === k || entsOn.includes(x));
    await saveAdv();
  }));
  swCtl.forEach(c => c.addEventListener("change", saveAdv));
  switchesQ.addEventListener("change", saveAdv);
  showAdv();
  {
    const withSet = [...card.querySelectorAll(".exp-adv-nav button[data-g]")].find(b => b.querySelector(".exp-sw-n").textContent);
    advTo(ADV_GROUPS.includes(KEEP.expAdvGroup) ? KEEP.expAdvGroup : withSet ? withSet.dataset.g : ADV_GROUPS[0]);
  }
  skyQ.addEventListener("change", async () => { await api.app.setSettings({ cwbo3skywidth: skyQ.value }); });
  playQ.addEventListener("change", async () => { await api.app.setSettings({ cwbo3playarea: playQ.value }); showSum(); });
  q(".exp-open").addEventListener("click", () => open(dest()));
  q(".exp-cache-open").addEventListener("click", () => open(status && status.cache_root));
  q(".exp-more-folders").open = !!KEEP.moreFolders;
  q(".exp-more-folders").addEventListener("toggle", () => { KEEP.moreFolders = q(".exp-more-folders").open; });
  q(".exp-dest-pick").addEventListener("click", async () => { const v = await api.pickFolder("Your export folder (each export gets a folder of its own in it)", dest()); if (v) { await api.app.setSettings({ cwbo3dest: v }); show(); } });
  q(".exp-reset").addEventListener("click", async () => { await api.app.setSettings({ cwbo3dest: "" }); show(); });
  q(".exp-work-pick").addEventListener("click", async () => { const v = await api.pickFolder("Where the export keeps its temporary files", S.settings.cwbo3work || dest()); if (v) { await api.app.setSettings({ cwbo3work: v }); show(); } });
  q(".exp-work-reset").addEventListener("click", async () => { await api.app.setSettings({ cwbo3work: "" }); show(); });
  q(".exp-cw-pick").addEventListener("click", async () => {
    const v = await api.pickFolder("Your Black Ops Cold War folder (the one with BlackOpsColdWar.exe in it)", S.settings.cwinstallroot || (status && status.game_files && status.game_files.cw) || "");
    if (v) { await api.app.setSettings({ cwinstallroot: v }); show(); }
  });
  q(".exp-cw-reset").addEventListener("click", async () => { await api.app.setSettings({ cwinstallroot: "" }); show(); });
  q(".exp-resume-open").addEventListener("click", () => open(resumeFolder()));
  q(".exp-resume-pick").addEventListener("click", async () => { const v = await api.pickFolder("The export to resume (its folder ends in _bo3_map)", resumeFolder() || dest()); if (v) { await api.app.setSettings({ cwbo3resumefolder: v }); show(); } });
  q(".exp-resume-reset").addEventListener("click", async () => { await api.app.setSettings({ cwbo3resumefolder: "" }); show(); });
  q(".exp-stop").addEventListener("click", async () => {
    const answer = await api.dialog("Stop the export?", "The export window closes and everything it started ends with it (Greyhound in the background, the helpers). What is finished so far is kept: choose Resume an export to continue it later.",
      [{ id: "cancel", label: "Keep it running" }, { id: "go", label: "Stop it", primary: true }]);
    if (answer !== "go") return;
    q(".exp-stop").disabled = true;
    const r = await api.query("stop-export");
    q(".exp-stop").disabled = false;
    const okStop = r && r.ok && r.result && r.result.stopped;
    api.toast(okStop ? (r.result.message || "Export stopped. What was finished is kept.") : "Could not stop it: " + ((r && r.result && r.result.message) || (r && r.message) || "close its window, or end it in Task Manager"), okStop ? "ok" : "err");
    refresh();
  });
  q(".exp-go").addEventListener("click", async () => {
    // (2026-12-10) ALWAYS ask which map is loaded now, then read the box. Asked only when the card knew no map: Tundra was exported while the
    // card still had Satellite, so "zm_sat" was saved for Satellite and the export set it aside as typed for another map.
    try { await refresh(); } catch (e) { /* the export says what is loaded */ }
    const name = input.value.trim().toLowerCase().replace(/ +/g, "_");
    if (kind.value !== "resume" && name && !/^(zm|mp)_[a-z0-9_]{1,24}$/.test(name)) { api.toast("The name starts with zm_ or mp_, then small letters, digits and _", "err"); return; }
    if (kind.value === "resume" && !resumeFolder()) { api.toast("Nothing to resume was found: choose the folder of the export", "err"); return; }
    // (2026-12-04) the name belongs to the map loaded NOW: ask again when the card does not know it yet ("zm_nuke" was saved with no map and
    // the export dropped it); if it is still unknown, "clicked" says the user pressed Export with this name in the box, and the export uses it
    if (!(status && status.map_id)) { try { await refresh(); } catch (e) { /* the export says what is loaded */ } }
    if (!(await saveAdv())) return;          // an extra switch that is not one: said, nothing started
    await api.app.setSettings({ cwbo3exportkind: kind.value, cwbo3mapname: status && name === status.default_name ? "" : name, cwbo3mapnamefor: (status && status.map_id) || (name ? "clicked" : ""), cwbo3experimental: expString() });
    const r = await api.run("export-bo3");
    api.toast(r && r.ok ? "A window opened: it shows what will happen and waits for Enter" : "Could not start: " + ((r && r.message) || "unknown error"), r && r.ok ? "ok" : "err");
    if (r && r.ok) { pollBoost = 15; poll(); }          // the Stop button appears once the window has started
  });
  return card;
}
