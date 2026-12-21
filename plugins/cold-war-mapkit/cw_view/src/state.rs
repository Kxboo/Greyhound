//! UI / filter state shared by the renderer, the picker and the panels.
use std::collections::HashSet;

pub const CLASSES: [&str; 7] = ["animated", "foliage", "structure", "debris", "vehicle", "props", "vista"];
/// (label, what it means) for each model class, in CLASSES order
pub const CLASS_INFO: [(&str, &str); 7] = [
    ("Animated / moving", "Models that animate or are moved by script: fxanim pieces, doors, fans, flags"),
    ("Foliage", "Bushes, trees, grass, weeds and tumbleweeds"),
    ("Building pieces", "The parts a level is built from: walls, floors, ceilings, roofs and shingles, trim, curbs, sidewalks, beams, doors and windows"),
    ("Debris & rubble", "Rubble, splinters and other broken-up pieces"),
    ("Vehicles", "Vehicle models and their parts"),
    ("Props & other", "Everything else: furniture, shop goods, signs, lights, clutter"),
    ("Vistas / distant backdrops", "Low-detail stand-ins for faraway scenery (\"vista\", \"matte\", \"far\" models). They are drawn at reduced detail from far sooner, and big ones that cover real placements swap out when you get close"),
];

/// Sort a model into a class from its name (the cache only stores a coarse class, so this works on every saved map).
pub fn classify(name: &str, file_cls: &str) -> usize {
    let ln = name.to_ascii_lowercase();
    if ln.contains("vista") || ln.contains("matte") || ln.contains("_far_") {
        return 6;
    }
    match file_cls {
        "animated" => return 0,
        "foliage" => return 1,
        "debris" => return 3,
        "vehicle" => return 4,
        _ => {}
    }
    let l = name.to_ascii_lowercase();
    const STRUCT: [&str; 34] = [
        "wall", "floor", "ceiling", "roof", "shingle", "baseboard", "trim", "curb", "sidewalk", "beam", "column", "pillar", "stair", "drywall", "plaster", "brick", "concrete", "fence", "railing", "balcony", "foundation", "siding", "facade", "awning", "doorframe", "door_frame", "window", "frame_", "girder", "rafter", "joist", "stud", "gutter", "cornice",
    ];
    if STRUCT.iter().any(|k| l.contains(k)) {
        return 2;
    }
    5
}

/// (label, what it means) for the world render classes, keyed by the name stored in the cache
pub fn world_label(key: &str) -> (&'static str, &'static str) {
    match key {
        "opaque" => ("Solid", "Normal solid surfaces: walls, floors, ground"),
        "blend (reveal map)" => ("Blended ground / paint layers", "Surfaces that blend two materials with a reveal map (dirt over concrete, worn paint)"),
        "multi-layer" => ("Multi-layer materials", "Several material layers combined in one surface"),
        "alpha-tested" => ("Cut-out (fences, leaves)", "Surfaces with holes cut by a texture's transparency"),
        "decal" => ("Decals / overlays", "Dirt, stains and signs stuck on top of other surfaces"),
        "shadowcaster" => ("Shadow-only", "Not drawn; only casts shadows"),
        "glass" => ("Glass", "Transparent windows"),
        "mover" => ("Moving brush models", "Doors, shutters and platforms that move in the game"),
        _ => ("Other", ""),
    }
}
pub const CLASS_COL: [u32; 7] = [0x35c6e0, 0x4caf50, 0xd9822b, 0xb08968, 0xc04a4a, 0x8fa3b8, 0x9b8cff];
pub const SOURCES: [&str; 4] = ["static", "entity", "dynamic", "assembly"];

pub const WORLD_CLASSES: [(&str, u32); 8] = [
    ("opaque", 0xc9a7ff),
    ("blend (reveal map)", 0x6ec6ff),
    ("multi-layer", 0xffb86b),
    ("alpha-tested", 0x7be08a),
    ("decal", 0xff6b9a),
    ("shadowcaster", 0xffffff),
    ("glass", 0x9fe3ff),
    ("mover", 0xff5252),
];

#[derive(Clone, Copy, PartialEq, Eq, Debug)]
pub enum WorldColor {
    Class,
    Tech,
    Flags,
    Mover,
}

#[derive(Clone, PartialEq, Debug)]
pub enum Hidden {
    Instance(usize),
    Model(usize),
    Surface(usize),
    Material(usize),
    Entity(usize),
    EntityClass(usize),
    Collision(usize),
    Layer(String),
}

#[derive(Clone, Debug)]
pub struct HiddenEntry {
    pub kind: Hidden,
    pub label: String,
}

#[derive(Clone, Debug)]
pub enum Action {
    HideInstance(usize),
    HideModel(usize),
    Tint(usize),
    HideSurface(usize),
    HideMaterial(usize),
    HideEntity(usize),
    HideEntityClass(String),
    HideCollision(usize),
    HideLayer(String),
    ExportModel(usize),
    PickToggle(usize, [f32; 3]), // put a bo3 collision piece / clip brush on the removal list, or take it off
    CopyText(String),            // copy to the Windows clipboard
}

/// What the click box says about a model that is shown with its materials.
#[derive(Clone, Default, Debug)]
pub struct MatInfo {
    pub surfaces: usize,
    pub triangles: usize,
    pub vertices: usize,
    pub materials: Vec<(String, String)>,     // (material, its colour picture) per surface
    pub without_picture: Vec<String>,         // materials that have no colour picture: drawn grey
    pub pictures: Vec<(String, u32, u32)>,    // (name, width, height)
    pub gpu_bytes: usize,
    pub lod: u32,
    pub lod_count: u32,
    pub lod_fallback: bool,                   // not the most detailed level: that one could not be read
    pub from_disk: bool,                      // the copy kept with the map (not read from the game just now)
    pub stand_in: bool,                       // test data made from an export
}

#[derive(Clone, Debug)]
pub enum Highlight {
    None,
    Instance { model: usize, inst: usize },
    Surface(usize),
    Point([f32; 3]),
    Box { min: [f32; 3], max: [f32; 3] },
    Collision(usize),
    Bo3 { elem: usize, hit: [f32; 3] }, // one Black Ops 3 collision piece / clip brush (its own triangles)
}

#[derive(Clone, Debug)]
pub struct Candidate {
    pub key: String,
    pub title: String,
    pub rows: Vec<(String, String)>,
    pub notes: Vec<String>,
    pub actions: Vec<(String, Action)>,
    pub highlight: Highlight,
    pub dist: f32,
    pub prio: u8, // 0 solid, 1 points, 2 big background layers
}

/// Everything the user can change. `version` bumps whenever a filter changes so cached masks are rebuilt.
pub struct State {
    pub version: u64,
    pub panel: bool,
    pub follow: bool,
    pub eye_offset: f32,
    pub pad_on: bool,          // Xbox controller flies the free camera
    pub pad_invert: bool,
    pub pad_look: f32,          // look speed at full tilt, radians per second
    pub on_top: bool,
    pub fps_cap: u32,
    pub d0: f32,
    pub d1: f32,
    pub draw_dist: f32,
    // layers
    pub models: bool,
    pub class_vis: [bool; 7],
    pub ph_mode: u8,  // stand-ins: 0 swap by distance, 1 stand-ins only, 2 real placements only
    pub ph_scale: f32, // multiplies every placeholder switch distance
    pub src_vis: [bool; 4],
    pub terrain: bool,
    pub world: bool,
    pub splines: bool,
    pub world_points: bool,
    pub unexported: bool,
    pub markers: [bool; 5], // fx, lights, probes, vehicles, scenes
    pub brushes: [bool; 7], // reference, volumes, triggers, BO3 collision: players, other, brushes, phantom solids
    pub collision: bool,
    pub entity_classes: Vec<(String, bool)>,
    // cuts
    pub rad: f32,
    pub thin: u32,
    pub apply_all: bool,
    pub count_splines: bool,
    // world surface sorting
    pub world_color: WorldColor,
    pub world_cls_vis: Vec<(String, bool)>,
    pub world_tech_vis: Vec<bool>,
    // hiding / selection
    pub drop: HashSet<usize>,
    pub hide_inst: HashSet<usize>,
    pub hide_surf: HashSet<usize>,
    pub hide_ent: HashSet<usize>,
    pub hide_mat: HashSet<usize>,
    pub hide_coll: HashSet<usize>,
    pub tint_model: Option<usize>,
    pub hidden: Vec<HiddenEntry>,
    pub selected: Option<Candidate>,
    pub cands: Vec<Candidate>,
    pub models_row: Option<usize>,
    pub clear_armed: Option<std::time::Instant>,
    pub message: String,
    pub bay: Option<String>,
    pub tab: usize,
    pub help: bool,
    pub models_limit: usize,
    pub goto: Option<(glam::Vec3, glam::Vec3)>, // (eye, target) requested by the UI
    // ---- quality of life
    pub find: String,
    pub find_ent: String,
    pub goto_xyz: [f32; 3],
    pub export_sel: HashSet<usize>,
    pub export_st: std::sync::Arc<std::sync::Mutex<ExportStatus>>,
    pub export_batch: bool,
    pub export_reverse: bool,
    pub export_bo3: bool,                     // chosen models come out as a Black Ops 3 package (the Cold War to BO3 plug-in), not raw CAST folders
    pub export_kind_req: Option<String>,      // "world" | "splines" | "terrain" | "map:<name>": asked for in the panel, started by the app
    pub export_map_name: String,              // zm_... or mp_...: the Black Ops 3 map the one-button export creates
    pub export_dest: String,                  // where export folders are made; empty = the Map Kit's own exports folder (shown from the plan)
    pub export_resume_folder: String,         // the export to resume; empty = the one the server found for this map
    pub export_name_auto: bool,               // the name field still holds what was filled in for the user (not typed by them)
    pub export_plan: std::sync::Arc<std::sync::Mutex<Option<String>>>,          // the server's plan for an export of this map (JSON), refreshed while the tab is open
    pub export_plan_asked: Option<std::time::Instant>,
    pub export_plan_want: bool,
    pub export_open_req: Option<String>,      // a folder to open in Explorer
    // ---- "Show materials": models drawn with their colour pictures
    pub mat_on: HashSet<usize>,                                      // models the user wants to see with materials
    pub mat_ready: std::collections::HashMap<usize, MatInfo>,        // read and on the graphics card
    pub mat_failed: std::collections::HashMap<usize, String>,        // could not be shown, and why
    pub mat_queue: Vec<usize>,                                       // still to read, in order
    pub mat_loading: Option<(usize, std::time::Instant)>,
    pub mat_result: std::sync::Arc<std::sync::Mutex<Option<(usize, Result<(Vec<u8>, bool), String>)>>>,
    pub mat_kept: std::sync::Arc<std::sync::Mutex<Option<(u64, u64)>>>,          // (models, bytes) kept on disk for this map
    pub mat_clear_req: bool,
    pub export_pick_req: Option<&'static str>,          // "dest" | "resume": show a folder window for it
    pub export_picked: std::sync::Arc<std::sync::Mutex<Option<(&'static str, String)>>>,          // what the folder window gave
    pub export_include_hidden: bool,          // export what is hidden in the viewer too (default: hidden things are left out)
    pub export_with_gallery: bool,            // the whole-map export also creates <name>_gallery (every model once, in rows)
    pub export_req: Option<Vec<usize>>,
    pub bookmarks: Vec<Bookmark>,
    pub bm_name: String,
    pub cam_now: (glam::Vec3, f32, f32), // eye, yaw, pitch: kept current by the app so panels can save and measure from it
    pub nav_back: Vec<(glam::Vec3, f32, f32)>,
    pub nav_fwd: Vec<(glam::Vec3, f32, f32)>,
    pub nav: Option<Nav>,
    pub ruler: bool,
    pub ruler_pts: Vec<glam::Vec3>,
    pub isolate: Option<HashSet<usize>>,
    pub color_by: u8, // 0 class, 1 triangle cost, 2 source
    pub sel_style: u8, // how the selected / hovered thing is marked: 0 highlight (filled), 1 outline
    pub mat_ui: bool,  // offer "Show materials" in the click box (off: it does not work against the game yet)
    pub undo: Vec<Snap>,
    pub redo: Vec<Snap>,
    pub plan_name: String,
    pub plans: Vec<String>,
    pub plan_req: Option<PlanReq>,
    pub shot_req: bool,
    pub picks: Vec<(usize, [f32; 3])>, // collision pieces / clip brushes on the removal list: (bo3 element, where it was clicked)
}

#[derive(Clone, Debug, PartialEq, serde::Serialize, serde::Deserialize)]
pub struct Bookmark {
    pub name: String,
    pub eye: [f32; 3],
    pub yaw: f32,
    pub pitch: f32,
}

#[derive(Clone, Default, Debug)]
pub struct ExportStatus {
    pub state: String,
    pub total: usize,
    pub done: usize,
    pub failed: usize,
    pub message: String,
    pub folder: String,
    pub busy: bool,
}

#[derive(Clone, Debug)]
pub enum Nav {
    Back,
    Forward,
    Bookmark(usize),
    GamePose,
}

#[derive(Clone, Debug)]
pub enum PlanReq {
    Save(String),
    Load(String),
    Delete(String),
}

/// Everything "hide / drop / show" can change, so Ctrl+Z / Ctrl+Y can step back and forward.
#[derive(Clone)]
pub struct Snap {
    drop: HashSet<usize>,
    hide_inst: HashSet<usize>,
    hide_surf: HashSet<usize>,
    hide_ent: HashSet<usize>,
    hide_mat: HashSet<usize>,
    hide_coll: HashSet<usize>,
    hidden: Vec<HiddenEntry>,
    entity_classes: Vec<(String, bool)>,
    layers: [bool; 3],
    markers: [bool; 5],
    brushes: [bool; 7],
}

impl State {
    pub fn touch(&mut self) {
        self.version += 1;
    }
    fn snap(&self) -> Snap {
        Snap {
            drop: self.drop.clone(),
            hide_inst: self.hide_inst.clone(),
            hide_surf: self.hide_surf.clone(),
            hide_ent: self.hide_ent.clone(),
            hide_mat: self.hide_mat.clone(),
            hide_coll: self.hide_coll.clone(),
            hidden: self.hidden.clone(),
            entity_classes: self.entity_classes.clone(),
            layers: [self.terrain, self.splines, self.world],
            markers: self.markers,
            brushes: self.brushes,
        }
    }
    fn restore(&mut self, s: Snap) {
        self.drop = s.drop;
        self.hide_inst = s.hide_inst;
        self.hide_surf = s.hide_surf;
        self.hide_ent = s.hide_ent;
        self.hide_mat = s.hide_mat;
        self.hide_coll = s.hide_coll;
        self.hidden = s.hidden;
        self.entity_classes = s.entity_classes;
        [self.terrain, self.splines, self.world] = s.layers;
        self.markers = s.markers;
        self.brushes = s.brushes;
        self.touch();
    }
    /// Remember the state before a hide / drop / show so it can be undone.
    pub fn push_undo(&mut self) {
        let s = self.snap();
        self.undo.push(s);
        if self.undo.len() > 100 {
            self.undo.remove(0);
        }
        self.redo.clear();
    }
    pub fn undo_step(&mut self) {
        if let Some(s) = self.undo.pop() {
            let cur = self.snap();
            self.redo.push(cur);
            self.restore(s);
        }
    }
    pub fn redo_step(&mut self) {
        if let Some(s) = self.redo.pop() {
            let cur = self.snap();
            self.undo.push(cur);
            self.restore(s);
        }
    }
    pub fn is_hidden(&self, k: &Hidden) -> bool {
        self.hidden.iter().any(|h| &h.kind == k)
    }
    pub fn set_layer(&mut self, name: &str, on: bool) {
        match name {
            "terrain" => self.terrain = on,
            "splines" => self.splines = on,
            "world" => self.world = on,
            "fx" => self.markers[0] = on,
            "lights" => self.markers[1] = on,
            "probes" => self.markers[2] = on,
            "vehicles" => self.markers[3] = on,
            "scenes" => self.markers[4] = on,
            "brush reference" => self.brushes[0] = on,
            "brush volumes" => self.brushes[1] = on,
            "brush triggers" => self.brushes[2] = on,
            "bo3 players" => self.brushes[3] = on,
            "bo3 other" => self.brushes[4] = on,
            "bo3 brushes" => self.brushes[5] = on,
            "bo3 phantom" => self.brushes[6] = on,
            _ => {}
        }
    }

    pub fn hide(&mut self, kind: Hidden, label: String) {
        self.push_undo();
        match &kind {
            Hidden::Instance(i) => {
                self.hide_inst.insert(*i);
            }
            Hidden::Model(m) => {
                self.drop.insert(*m);
            }
            Hidden::Surface(s) => {
                self.hide_surf.insert(*s);
            }
            Hidden::Material(m) => {
                self.hide_mat.insert(*m);
            }
            Hidden::Entity(e) => {
                self.hide_ent.insert(*e);
            }
            Hidden::EntityClass(c) => {
                if let Some(x) = self.entity_classes.get_mut(*c) {
                    x.1 = false;
                }
            }
            Hidden::Collision(c) => {
                self.hide_coll.insert(*c);
            }
            Hidden::Layer(n) => {
                let n = n.clone();
                self.set_layer(&n, false);
            }
        }
        if !self.is_hidden(&kind) {
            self.hidden.push(HiddenEntry { kind, label });
        }
        self.touch();
    }

    pub fn unhide(&mut self, idx: usize) {
        if idx >= self.hidden.len() {
            return;
        }
        self.push_undo();
        let h = self.hidden.remove(idx);
        match h.kind {
            Hidden::Instance(i) => {
                self.hide_inst.remove(&i);
            }
            Hidden::Model(m) => {
                self.drop.remove(&m);
            }
            Hidden::Surface(s) => {
                self.hide_surf.remove(&s);
            }
            Hidden::Material(m) => {
                self.hide_mat.remove(&m);
            }
            Hidden::Entity(e) => {
                self.hide_ent.remove(&e);
            }
            Hidden::EntityClass(c) => {
                if let Some(x) = self.entity_classes.get_mut(c) {
                    x.1 = true;
                }
            }
            Hidden::Collision(c) => {
                self.hide_coll.remove(&c);
            }
            Hidden::Layer(n) => self.set_layer(&n, true),
        }
        self.touch();
    }
}
