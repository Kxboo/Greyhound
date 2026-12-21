//! Reads a cw_mapkit cache (`cache/<map_id>/viewer/`): everything the web viewer reads, in the same formats.
use anyhow::{anyhow, Context, Result};
use serde::Deserialize;
use std::collections::HashMap;
use std::path::{Path, PathBuf};

#[derive(Deserialize, Clone, Debug, Default)]
pub struct SceneModel {
    pub name: String,
    pub cls: String,
    #[serde(default)]
    pub source: String,
    pub count: usize,
    pub offset: usize,
    #[serde(default)]
    pub surfaces: u32,
    #[serde(default)]
    pub tris0: u32,
    #[serde(default, rename = "trisLow")]
    pub tris_low: u32,
    #[serde(default)]
    pub lods: u32,
}

#[derive(Deserialize, Debug, Default, Clone)]
pub struct WorldInfo {
    #[serde(default)]
    pub surfaces: usize,
    #[serde(default)]
    pub triangles: usize,
    #[serde(default)]
    pub materials: usize,
}

#[derive(Deserialize, Debug, Default, Clone)]
pub struct CollInfo {
    #[serde(default)]
    pub models: usize,
    #[serde(default)]
    pub instances: usize,
}

#[derive(Deserialize, Debug)]
pub struct SceneFile {
    pub models: Vec<SceneModel>,
    pub play: [f32; 4],
    #[serde(default)]
    pub splines: usize,
    #[serde(default)]
    pub spline_tris: usize,
    #[serde(default = "default_limit")]
    pub limit: usize,
    #[serde(default)]
    pub world: WorldInfo,
    #[serde(default)]
    pub collision: CollInfo,
}
fn default_limit() -> usize {
    65536
}

pub struct Mesh {
    pub pos: Vec<[f32; 3]>,
    pub idx: Vec<u32>,
}

/// PWG1 file: magic(4) nv(u32) ni(u32) then nv*3 f32 positions then ni u32 indices.
pub fn read_pwg(path: &Path) -> Option<Mesh> {
    parse_pwg(&std::fs::read(path).ok()?)
}

pub fn parse_pwg(b: &[u8]) -> Option<Mesh> {
    if b.len() < 12 {
        return None;
    }
    let nv = u32::from_le_bytes(b[4..8].try_into().ok()?) as usize;
    let ni = u32::from_le_bytes(b[8..12].try_into().ok()?) as usize;
    if b.len() < 12 + nv * 12 + ni * 4 {
        return None;
    }
    // bulk copies (files are little-endian like this machine), not one from_le_bytes per number
    let pos = bytemuck::pod_collect_to_vec::<u8, [f32; 3]>(&b[12..12 + nv * 12]);
    let idx = bytemuck::pod_collect_to_vec::<u8, u32>(&b[12 + nv * 12..12 + nv * 12 + ni * 4]);
    Some(Mesh { pos, idx })
}

pub fn read_f32s(path: &Path) -> Vec<f32> {
    std::fs::read(path).map(|b| bytemuck::pod_collect_to_vec::<u8, f32>(&b[..b.len() / 4 * 4])).unwrap_or_default()
}

/// What the loader is doing right now (the loading screen shows it).
pub static PROGRESS: std::sync::Mutex<String> = std::sync::Mutex::new(String::new());
pub fn progress(s: &str) {
    if let Ok(mut g) = PROGRESS.lock() {
        *g = s.to_string();
    }
}

pub fn read_json<T: for<'de> Deserialize<'de>>(path: &Path) -> Option<T> {
    serde_json::from_slice(&std::fs::read(path).ok()?).ok()
}

pub struct ModelMeshes {
    pub tiers: [Option<Mesh>; 3], // [most detailed LOD (game LOD0), ~12% tier, blob]; missing tiers fall back to the one before
}

#[derive(Deserialize, Clone, Debug)]
pub struct Entity {
    pub cls: String,
    #[serde(default)]
    pub grp: String,
    pub x: f32,
    pub y: f32,
    pub z: f32,
    #[serde(default)]
    pub pitch: f32,
    #[serde(default)]
    pub yaw: f32,
    #[serde(default)]
    pub roll: f32,
    #[serde(default, rename = "ref")]
    pub reference: Option<u64>,
    #[serde(default)]
    pub name: String,
}

#[derive(Deserialize, Default)]
pub struct Markers {
    #[serde(default)]
    pub fx: Vec<[f32; 3]>,
    #[serde(default)]
    pub lights: Vec<[f32; 3]>,
    #[serde(default)]
    pub probes: Vec<[f32; 3]>,
    #[serde(default)]
    pub vehicles: Vec<[f32; 3]>,
    #[serde(default)]
    pub scenes: Vec<[f32; 3]>,
}

#[derive(Deserialize, Clone, Debug)]
pub struct BrushModel {
    pub index: usize,
    pub bounds: [f32; 6],
    #[serde(default)]
    pub surfaces: u32,
    #[serde(default)]
    pub first: u64,
}

#[derive(Deserialize, Clone, Debug, Default)]
pub struct BrushStats {
    #[serde(default)]
    pub brushes: usize,
    #[serde(default)]
    pub drawn: usize,
    #[serde(default)]
    pub tris: usize,
}

#[derive(Deserialize, Default, Clone, Debug)]
pub struct BrushInfo {
    #[serde(default)]
    pub reference: BrushStats,
    #[serde(default)]
    pub volumes: BrushStats,
    #[serde(default)]
    pub triggers: BrushStats,
}

#[derive(Deserialize, Clone, Debug)]
pub struct CollModel {
    pub model: i64,
    pub nv: usize,
    pub ni: usize,
    pub off: usize,
}

#[derive(Deserialize, Clone, Debug)]
pub struct WSurface {
    pub i: usize,
    pub mat: usize,
    pub tri0: usize,
    pub tris: usize,
    pub tech: usize,
    pub cls: String,
    pub flags: u32,
    #[serde(default)]
    pub sub: i64,
    #[serde(default)]
    pub mover: bool,
    #[serde(default)]
    pub grp: i64,
}

#[derive(Deserialize, Clone, Debug)]
pub struct WMaterial {
    pub i: usize,
    pub name: String,
    #[serde(default)]
    pub hash: String,
    #[serde(default)]
    pub tris: usize,
    #[serde(default)]
    pub cls: String,
    #[serde(default)]
    pub techset: Option<String>,
    #[serde(default)]
    pub semantics: Vec<String>,
}

#[derive(Deserialize, Default)]
pub struct WorldGroups {
    #[serde(default)]
    pub surfaces: Vec<WSurface>,
    #[serde(default)]
    pub materials: Vec<WMaterial>,
    #[serde(default)]
    pub techsets: Vec<String>,
}

#[derive(Deserialize, Clone, Debug)]
pub struct MatSetting {
    #[serde(default, rename = "type")]
    pub kind: String,
    pub value: Vec<f32>,
}

#[derive(Deserialize, Clone, Debug)]
pub struct MatSettings {
    pub mat: usize,
    #[serde(default)]
    pub settings: HashMap<String, MatSetting>,
}

#[derive(Deserialize, Clone, Debug, Default)]
pub struct AsmPart {
    pub index: usize,
    #[serde(default)]
    pub model_a: Option<String>,
    #[serde(default)]
    pub model_b: Option<String>,
    #[serde(default)]
    pub paint_variants: Vec<String>,
    #[serde(default)]
    pub graffiti: Vec<String>,
}

#[derive(Deserialize, Clone, Debug, Default)]
pub struct AsmEntity {
    #[serde(default)]
    pub preset: String,
    #[serde(default)]
    pub part: usize,
    #[serde(default)]
    pub mapped: bool,
}

#[derive(Deserialize, Clone, Debug)]
pub struct Assembly {
    pub name: String,
    #[serde(default)]
    pub parts: Vec<AsmPart>,
    #[serde(default)]
    pub materials: Vec<String>,
    #[serde(default)]
    pub entities: Vec<AsmEntity>,
}

#[derive(Deserialize, Clone, Debug)]
pub struct Unexported {
    pub name: String,
    pub x: f32,
    pub y: f32,
    pub z: f32,
}

pub struct CollisionData {
    pub models: Vec<CollModel>,
    pub meshes: Vec<Mesh>, // per model, local space
    pub inst: Vec<f32>,    // 9 floats: slot x y z qx qy qz qw scale
    pub names: HashMap<i64, String>,
}

pub struct MapData {
    pub id: String,
    pub manifest: serde_json::Value,
    pub dir: PathBuf,
    pub scene: SceneFile,
    pub inst: Vec<f32>, // 8 floats per instance: x y z qx qy qz qw scale
    pub meshes: Vec<ModelMeshes>,
    pub world: Option<Mesh>,
    pub terrain: Option<Mesh>,
    pub splines: Option<Mesh>,
    pub spline_chunks: Vec<(u32, u32, [f32; 6])>,
    pub entities: Vec<Entity>,
    pub markers: Markers,
    pub brush_info: BrushInfo,
    pub brush_meshes: [Option<Mesh>; 7], // reference, volumes, triggers; then the Black Ops 3 collision we inject: blocks players, other, brushes, phantom solids
    pub brush_models: Vec<BrushModel>,
    pub collision: CollisionData,
    pub groups: WorldGroups,
    pub mat_settings: HashMap<usize, MatSettings>,
    pub assemblies: Vec<Assembly>,
    pub unexported: Vec<Unexported>,
    pub part_meshes: HashMap<String, Mesh>, // assembly part models (most detailed LOD), from the mesh pack
    pub spline_names: Vec<String>,           // source model of each spline, in the same order as spline_chunks
    pub cells: Vec<i32>,                     // per placement: -1 none, else streaming cell * 2 + (1 if it is the cell's stand-in)
    pub bo3_elems: Vec<Bo3Elem>,             // what each Black Ops 3 collision piece / clip brush is (bo3coll_elements.bin), for picks
    pub bo3_meta: Bo3Meta,
}

/// One Black Ops 3 collision piece (partition), phantom hull or clip brush of the bo3coll layers (bo3coll_view.py, 2026-12-04): its
/// triangles are the run first..first+count of its layer's mesh. layer 0 blocks players, 1 other, 2 clip brushes, 3 phantom solids;
/// kind 0 piece, 1 clip brush, 2 phantom hull; flags 1 blocks players, 2 injected by us; extra = package piece (injected) or the
/// brush's entity; group = the brush's Radiant layer name (index into Bo3Meta.names), u32::MAX when none.
#[derive(Clone, Copy, Debug, Default, bytemuck::Pod, bytemuck::Zeroable)]
#[repr(C)]
pub struct Bo3Elem {
    pub layer: u8,
    pub kind: u8,
    pub flags: u8,
    pub pad: u8,
    pub name: u32,
    pub id: u32,
    pub contents: u32,
    pub first: u32,
    pub count: u32,
    pub extra: u32,
    pub group: u32,
    pub min: [f32; 3],
    pub max: [f32; 3],
}

#[derive(Deserialize, Default, Clone, Debug)]
pub struct Bo3Meta {
    #[serde(default)]
    pub written: String,
    #[serde(default)]
    pub compiled_map: String,
    #[serde(default)]
    pub brush_prefab: Option<String>,
    #[serde(default)]
    pub receipt: Option<String>,
    #[serde(default)]
    pub base_pieces: Option<u64>,
    #[serde(default)]
    pub names: Vec<String>,
}

fn read_bo3_elems(path: &Path) -> Vec<Bo3Elem> {
    let Ok(b) = std::fs::read(path) else { return Vec::new() };
    if b.len() < 12 || &b[0..4] != b"PWE1" {
        return Vec::new();
    }
    let n = u32::from_le_bytes(b[4..8].try_into().unwrap()) as usize;
    let size = u32::from_le_bytes(b[8..12].try_into().unwrap()) as usize;
    if size != std::mem::size_of::<Bo3Elem>() || 12 + n * size > b.len() {
        println!("bo3coll_elements.bin: record size {size} (viewer expects {}) or short file: collision picks off", std::mem::size_of::<Bo3Elem>());
        return Vec::new();
    }
    bytemuck::pod_collect_to_vec::<u8, Bo3Elem>(&b[12..12 + n * size])
}

pub fn cache_root() -> PathBuf {
    if let Ok(p) = std::env::var("CW_MAPKIT_CACHE") {
        return PathBuf::from(p);
    }
    // run by Greyhound's plugin host (or a server it started): the per-plugin data folder holds the cache
    if let Ok(p) = std::env::var("GREYHOUND_PLUGIN_DATA") {
        if !p.is_empty() {
            return PathBuf::from(p).join("cache");
        }
    }
    if let Ok(exe) = std::env::current_exe() {
        for a in exe.ancestors() {
            if a.join("cache").is_dir() && a.join("mapkit.py").exists() {
                return a.join("cache");
            }
        }
        // the plugin folder (bin\cw_view.exe or cw_view\target\release\cw_view.exe), even before its first cache exists
        for a in exe.ancestors() {
            if a.join("mapkit.py").exists() {
                return a.join("cache");
            }
        }
    }
    PathBuf::from("cache")
}

/// The newest cache whose manifest says every step is done, unless one is named.
pub fn pick_map(root: &Path, wanted: Option<&str>) -> Result<String> {
    if let Some(w) = wanted {
        return Ok(w.to_string());
    }
    let mut best: Option<(f64, String)> = None;
    for e in std::fs::read_dir(root).with_context(|| format!("no cache folder at {}", root.display()))? {
        let e = e?;
        let m = e.path().join("manifest.json");
        if !m.exists() {
            continue;
        }
        let v: serde_json::Value = serde_json::from_slice(&std::fs::read(&m)?)?;
        let steps = v["steps"].as_object();
        let done = steps.map(|s| ["placements", "models", "terrain", "world", "pack"].iter().all(|k| s.get(*k).map(|x| x["status"] == "done").unwrap_or(false))).unwrap_or(false);
        let upd = v["updated"].as_f64().unwrap_or(0.0);
        if done && best.as_ref().map(|b| upd > b.0).unwrap_or(true) {
            best = Some((upd, e.file_name().to_string_lossy().to_string()));
        }
    }
    best.map(|b| b.1).ok_or_else(|| anyhow!("no complete map cache in {}; prepare one with cw_mapkit first", root.display()))
}

pub fn load(root: &Path, id: &str) -> Result<MapData> {
    let dir = root.join(id).join("viewer");
    let t_all = std::time::Instant::now();
    let lap = |what: &str| println!("  [{:>5.2}s] {what}", t_all.elapsed().as_secs_f32());
    progress("Reading scene description…");
    let scene: SceneFile = serde_json::from_slice(&std::fs::read(dir.join("scene.json")).context("scene.json")?)?;
    lap("scene.json");
    let n = scene.models.len();
    let threads = std::thread::available_parallelism().map(|x| x.get()).unwrap_or(4).min(16);
    let mut meshes: Vec<Option<ModelMeshes>> = (0..n).map(|_| None).collect();
    let chunk = ((n + threads - 1) / threads.max(1)).max(1);
    let dirr = &dir;

    // everything big and independent is read at the same time; the model meshes are parsed on this thread's own workers
    let (inst, world, terrain, splines, brush_meshes, (cmodels, cmeshes), assemblies, part_meshes) = std::thread::scope(|s| {
        let h_inst = s.spawn(move || read_f32s(&dirr.join("inst.bin")));
        let h_world = s.spawn(move || read_pwg(&dirr.join("world_mesh.bin")));
        let h_terrain = s.spawn(move || read_pwg(&dirr.join("terrain.bin")));
        let h_splines = s.spawn(move || read_pwg(&dirr.join("splines.bin")));
        let h_brush = s.spawn(move || [read_pwg(&dirr.join("brush_reference.bin")), read_pwg(&dirr.join("brush_volumes.bin")), read_pwg(&dirr.join("brush_triggers.bin")),
                                       read_pwg(&dirr.join("bo3coll_players.bin")), read_pwg(&dirr.join("bo3coll_other.bin")), read_pwg(&dirr.join("bo3coll_brushes.bin")),
                                       read_pwg(&dirr.join("bo3coll_phantom.bin"))]);
        let h_coll = s.spawn(move || {
            let cmodels: Vec<CollModel> = read_json(&dirr.join("collision_models.json")).unwrap_or_default();
            let cbin = std::fs::read(dirr.join("collision_models.bin")).unwrap_or_default();
            let cmeshes: Vec<Mesh> = cmodels
                .iter()
                .map(|m| {
                    let pe = m.off + m.nv * 12;
                    let ie = pe + m.ni * 4;
                    if ie > cbin.len() {
                        return Mesh { pos: vec![], idx: vec![] };
                    }
                    Mesh { pos: bytemuck::pod_collect_to_vec::<u8, [f32; 3]>(&cbin[m.off..pe]), idx: bytemuck::pod_collect_to_vec::<u8, u32>(&cbin[pe..ie]) }
                })
                .collect();
            (cmodels, cmeshes)
        });
        // model meshes: one pack file (meshpack.bin + meshpack.json) instead of ~3,000 small files
        progress("Reading model meshes…");
        let pack: Option<(Vec<u8>, HashMap<String, Vec<Option<[usize; 2]>>>)> = read_json(&dirr.join("meshpack.json")).and_then(|ix| std::fs::read(dirr.join("meshpack.bin")).ok().map(|b| (b, ix)));
        lap("pack file read");
        std::thread::scope(|s2| {
            for (ci, part) in meshes.chunks_mut(chunk).enumerate() {
                let models = &scene.models;
                let pack = &pack;
                s2.spawn(move || {
                    for (k, slot) in part.iter_mut().enumerate() {
                        let name = &models[ci * chunk + k].name;
                        let tiers = if let Some((bin, ix)) = pack {
                            let get = |t: usize| ix.get(name).and_then(|e| e.get(t).copied().flatten()).and_then(|[o, l]| parse_pwg(bin.get(o..o + l)?));
                            [get(0), get(1), get(2)]
                        } else {
                            [
                                read_pwg(&dirr.join("meshes").join(format!("{name}.bin"))),
                                read_pwg(&dirr.join("meshes_lod").join(format!("{name}.t1.bin"))),
                                read_pwg(&dirr.join("meshes_lod").join(format!("{name}.t2.bin"))),
                            ]
                        };
                        *slot = Some(ModelMeshes { tiers });
                    }
                });
            }
        });
        lap("model meshes parsed");
        progress("Reading assembly parts…");
        let assemblies: Vec<Assembly> = read_json(&dirr.join("assemblies.json")).unwrap_or_default();
        let mut part_meshes = HashMap::new();
        if let Some((bin, ix)) = &pack {
            for a in &assemblies {
                for p in &a.parts {
                    for name in [&p.model_a, &p.model_b].into_iter().flatten() {
                        if part_meshes.contains_key(name) {
                            continue;
                        }
                        if let Some(m) = ix.get(name).and_then(|e| e.first().copied().flatten()).and_then(|[o, l]| parse_pwg(bin.get(o..o + l)?)) {
                            part_meshes.insert(name.clone(), m);
                        }
                    }
                }
            }
        }
        drop(pack); // ~100 MB of file bytes, no longer needed
        progress("Reading world, terrain, collision…");
        let r = (h_inst.join().unwrap(), h_world.join().unwrap(), h_terrain.join().unwrap(), h_splines.join().unwrap(), h_brush.join().unwrap(), h_coll.join().unwrap(), assemblies, part_meshes);
        lap("big files + collision");
        r
    });

    progress("Reading splines, entities, groups…");
    let mut spline_chunks = Vec::new();
    if let Ok(b) = std::fs::read(dir.join("splines_index.bin")) {
        if b.len() >= 4 {
            let cnt = u32::from_le_bytes(b[0..4].try_into().unwrap()) as usize;
            for i in 0..cnt {
                let o = 4 + i * 32;
                if o + 32 > b.len() {
                    break;
                }
                let u = |k: usize| u32::from_le_bytes(b[o + k..o + k + 4].try_into().unwrap());
                let f = |k: usize| f32::from_le_bytes(b[o + k..o + k + 4].try_into().unwrap());
                spline_chunks.push((u(0), u(4), [f(8), f(12), f(16), f(20), f(24), f(28)]));
            }
        }
    }
    let cnames_raw: HashMap<String, String> = read_json(&dir.join("collision_names.json")).unwrap_or_default();
    let names = cnames_raw.into_iter().filter_map(|(k, v)| k.parse::<i64>().ok().map(|k| (k, v))).collect();
    let mat_list: Vec<MatSettings> = read_json(&dir.join("world_material_settings.json")).unwrap_or_default();
    let out = MapData {
        id: id.to_string(),
        manifest: read_json(&root.join(id).join("manifest.json")).unwrap_or(serde_json::Value::Null),
        scene,
        inst,
        meshes: meshes.into_iter().map(|m| m.unwrap()).collect(),
        world,
        terrain,
        splines,
        spline_chunks,
        entities: read_json(&dir.join("entities.json")).unwrap_or_default(),
        markers: read_json(&dir.join("markers.json")).unwrap_or_default(),
        brush_info: read_json(&dir.join("brushes.json")).unwrap_or_default(),
        brush_meshes,
        brush_models: read_json(&dir.join("brush_models.json")).unwrap_or_default(),
        collision: CollisionData { models: cmodels, meshes: cmeshes, inst: read_f32s(&dir.join("collision_instances.bin")), names },
        groups: read_json(&dir.join("world_groups.json")).unwrap_or_default(),
        mat_settings: mat_list.into_iter().map(|m| (m.mat, m)).collect(),
        assemblies,
        part_meshes,
        spline_names: read_json(&dir.join("splines_info.json")).unwrap_or_default(),
        cells: std::fs::read(dir.join("cells.bin")).map(|b| bytemuck::pod_collect_to_vec::<u8, i32>(&b[..b.len() / 4 * 4])).unwrap_or_default(),
        unexported: read_json(&dir.join("unexported.json")).unwrap_or_default(),
        bo3_elems: read_bo3_elems(&dir.join("bo3coll_elements.bin")),
        bo3_meta: read_json(&dir.join("bo3coll_elements.json")).unwrap_or_default(),
        dir,
    };
    lap("all data read");
    Ok(out)
}
