//! Quality-of-life plumbing: talking to the mapkit server (Greyhound model export), per-map saved settings, named cut plans.
use serde::{Deserialize, Serialize};
use std::io::{Read, Write};
use std::net::TcpStream;
use std::path::{Path, PathBuf};
use std::sync::{Arc, Mutex};
use std::time::Duration;

use crate::state::{Bookmark, ExportStatus};

const SERVER: &str = "127.0.0.1:8770";

/// One small blocking HTTP call to the local mapkit server. The server only accepts POSTs that carry X-Viewer-Action.
pub fn http(method: &str, path: &str, body: Option<&str>) -> Option<String> {
    http_wait(method, path, body, 60)
}

/// The same, waiting up to `secs` for the answer (a folder window stays open as long as the user looks for the folder).
pub fn http_wait(method: &str, path: &str, body: Option<&str>, secs: u64) -> Option<String> {
    let mut s = TcpStream::connect_timeout(&SERVER.parse().ok()?, Duration::from_secs(2)).ok()?;
    s.set_read_timeout(Some(Duration::from_secs(secs))).ok()?;
    let b = body.unwrap_or("");
    let req = format!("{method} {path} HTTP/1.1\r\nHost: {SERVER}\r\nX-Viewer-Action: 1\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{b}", b.len());
    s.write_all(req.as_bytes()).ok()?;
    let mut out = Vec::new();
    let _ = s.read_to_end(&mut out);
    let text = String::from_utf8_lossy(&out).to_string();
    let i = text.find("\r\n\r\n")?;
    Some(text[i + 4..].to_string())
}

fn set(st: &Arc<Mutex<ExportStatus>>, f: impl FnOnce(&mut ExportStatus)) {
    if let Ok(mut g) = st.lock() {
        f(&mut g);
    }
}

/// Ask the server to export these models with Greyhound (all LODs, materials, an _images folder), then follow its progress.
pub fn start_export(st: Arc<Mutex<ExportStatus>>, map_id: String, names: Vec<String>, batch: bool, reverse_lod: bool, bo3: bool) {
    set(&st, |s| *s = ExportStatus { state: "starting".into(), total: names.len(), message: "Asking Greyhound to export...".into(), busy: true, ..Default::default() });
    std::thread::spawn(move || {
        let body = serde_json::json!({ "map_id": map_id, "names": names, "layout": if batch { "batch" } else { "folders" }, "reverse_lod": reverse_lod, "bo3": bo3 }).to_string();
        request_and_follow(st, "/api/export_models", body);
    });
}

/// World surfaces ("world") or spline models ("splines") of the map the game is on, as a Black Ops 3 package. The server runs the Cold War to BO3 plug-in.
pub fn start_bo3_kind(st: Arc<Mutex<ExportStatus>>, map_id: String, kind: String, dest: String, resume_folder: String) {
    set(&st, |s| *s = ExportStatus { state: "starting".into(), total: 0, message: format!("Asking Greyhound for the {kind} of this map..."), busy: true, ..Default::default() });
    std::thread::spawn(move || {
        let (kind, name) = match kind.split_once(':') {
            Some((k, n)) => (k.to_string(), n.to_string()),
            None => (kind.clone(), String::new()),
        };
        let (kind, gallery) = match kind.strip_suffix("+gallery") {
            Some(k) => (k.to_string(), true),
            None => (kind, false),
        };
        let resume = kind == "resume";          // explicit: continue the export in resume_folder (empty = the one the server finds for this map)
        let kind = if resume { "map".to_string() } else { kind };
        let body = serde_json::json!({ "map_id": map_id, "kind": kind, "name": name, "gallery": gallery, "dest": dest, "resume": resume, "resume_folder": resume_folder }).to_string();
        request_and_follow(st, "/api/export_bo3", body);
    });
}

/// "Show materials": ask the Map Kit server for one model's preview file (it has Greyhound read it from the game when it is not kept yet).
pub fn fetch_materials(slot: Arc<Mutex<Option<(usize, Result<(Vec<u8>, bool), String>)>>>, kept: Arc<Mutex<Option<(u64, u64)>>>, map_id: String, name: String, mi: usize) {
    std::thread::spawn(move || {
        let body = serde_json::json!({ "map_id": map_id, "name": name, "max_texture": 512 }).to_string();
        let res: Result<(Vec<u8>, bool), String> = match http_wait("POST", "/api/model_preview", Some(&body), 300) {
            None => Err("The Map Kit server did not answer. Open Server in Greyhound (or press Map Kit...) so it runs, then try again.".into()),
            Some(t) => match serde_json::from_str::<serde_json::Value>(&t) {
                Ok(v) if v["ok"].as_bool() == Some(true) => {
                    note_kept(&kept, &v["kept"]);
                    let file = v["file"].as_str().unwrap_or("").to_string();
                    std::fs::read(&file).map(|b| (b, v["cached"].as_bool() == Some(true))).map_err(|e| format!("the preview file could not be read ({file}): {e}"))
                }
                Ok(v) if v["ok"].as_bool() == Some(false) => Err(v["reason"].as_str().unwrap_or("the Map Kit server gave no reason").to_string()),
                _ => Err("The Map Kit server that is running is an older copy and cannot read materials. Open Server in Greyhound (or press Map Kit...) once: it replaces the old copy.".into()),
            },
        };
        if let Ok(mut g) = slot.lock() {
            *g = Some((mi, res));
        }
    });
}

fn note_kept(kept: &Arc<Mutex<Option<(u64, u64)>>>, v: &serde_json::Value) {
    if let (Some(f), Some(b)) = (v["files"].as_u64(), v["bytes"].as_u64()) {
        if let Ok(mut g) = kept.lock() {
            *g = Some((f, b));
        }
    }
}

/// How many material previews are kept with this map (clear = true deletes them first).
pub fn materials_kept(kept: Arc<Mutex<Option<(u64, u64)>>>, map_id: String, clear: bool) {
    std::thread::spawn(move || {
        let body = serde_json::json!({ "map_id": map_id }).to_string();
        if let Some(v) = http("POST", if clear { "/api/model_preview_clear" } else { "/api/model_preview_info" }, Some(&body)).and_then(|t| serde_json::from_str::<serde_json::Value>(&t).ok()) {
            note_kept(&kept, &v);
        }
    });
}

fn request_and_follow(st: Arc<Mutex<ExportStatus>>, path: &str, body: String) {
    {
        let Some(r) = http("POST", path, Some(&body)) else {
            set(&st, |s| {
                s.state = "failed".into();
                s.busy = false;
                s.message = "The Map Kit is not running. Start it from Greyhound (Plugins > Map Kit...) or with: Greyhound.exe plugin run cold-war-mapkit serve".into();
            });
            return;
        };
        let v: serde_json::Value = serde_json::from_str(r.trim()).unwrap_or_default();
        if v["started"].as_bool() != Some(true) {
            let why = v["reason"].as_str().unwrap_or("the server refused the export").to_string();
            set(&st, |s| {
                s.state = "failed".into();
                s.busy = false;
                s.message = why;
            });
            return;
        }
        loop {
            std::thread::sleep(Duration::from_millis(700));
            let Some(r) = http("GET", "/api/export_status", None) else { continue };
            let v: serde_json::Value = serde_json::from_str(r.trim()).unwrap_or_default();
            let state = v["state"].as_str().unwrap_or("").to_string();
            set(&st, |s| {
                s.state = state.clone();
                s.total = v["total"].as_u64().unwrap_or(0) as usize;
                s.done = v["done"].as_u64().unwrap_or(0) as usize;
                s.failed = v["failed"].as_u64().unwrap_or(0) as usize;
                s.message = v["message"].as_str().unwrap_or("").to_string();
                s.folder = v["folder"].as_str().unwrap_or("").to_string();
                s.busy = state == "running";
            });
            if state != "running" {
                break;
            }
        }
    }
}

pub fn cancel_export() {
    std::thread::spawn(|| {
        let _ = http("POST", "/api/export_cancel", Some("{}"));
    });
}

/// The finished package's installer, in its own console window: it shows the Black Ops III folders it found and the user picks one.
pub fn install_package() {
    std::thread::spawn(|| {
        let _ = http("POST", "/api/export_install", Some("{}"));
    });
}

pub fn open_export_folder() {
    std::thread::spawn(|| {
        let _ = http("POST", "/api/export_open", Some("{}"));
    });
}

// ------------------------------------------------------------------ saved per-map settings
#[derive(Serialize, Deserialize, Default, Clone, PartialEq)]
pub struct Saved {
    #[serde(default)]
    pub models: Option<bool>,
    #[serde(default)]
    pub terrain: Option<bool>,
    #[serde(default)]
    pub world: Option<bool>,
    #[serde(default)]
    pub splines: Option<bool>,
    #[serde(default)]
    pub class_vis: Vec<bool>,
    #[serde(default)]
    pub markers: Vec<bool>,
    #[serde(default)]
    pub d0: f32,
    #[serde(default)]
    pub d1: f32,
    #[serde(default)]
    pub draw_dist: f32,
    #[serde(default)]
    pub rad: f32,
    #[serde(default)]
    pub thin: u32,
    #[serde(default)]
    pub apply_all: bool,
    #[serde(default)]
    pub ph_mode: u8,
    #[serde(default)]
    pub ph_scale: f32,
    #[serde(default)]
    pub color_by: u8,
    #[serde(default)]
    pub sel_style: u8,
    #[serde(default)]
    pub tab: usize,
    #[serde(default)]
    pub export_batch: bool,
    #[serde(default)]
    pub bookmarks: Vec<Bookmark>,
    #[serde(default)]
    pub pad_off: bool,
    #[serde(default)]
    pub pad_invert: bool,
    #[serde(default)]
    pub pad_look: f32,
}

pub fn state_path(map_dir: &Path) -> PathBuf {
    map_dir.join("viewer_state.json")
}

pub fn load_saved(map_dir: &Path) -> Option<Saved> {
    serde_json::from_slice(&std::fs::read(state_path(map_dir)).ok()?).ok()
}

pub fn save_saved(map_dir: &Path, s: &Saved) {
    if let Ok(t) = serde_json::to_vec_pretty(s) {
        let _ = std::fs::write(state_path(map_dir), t);
    }
}

// ------------------------------------------------------------------ named cut plans
#[derive(Serialize, Deserialize, Default, Clone)]
pub struct Plan {
    pub dropped_models: Vec<String>,
    pub hidden_instances: Vec<usize>,
    pub rad: f32,
    pub thin: u32,
    pub apply_all: bool,
    pub count_splines: bool,
    pub class_vis: Vec<bool>,
}

fn plans_dir(map_dir: &Path) -> PathBuf {
    map_dir.join("plans")
}

pub fn list_plans(map_dir: &Path) -> Vec<String> {
    let mut v: Vec<String> = std::fs::read_dir(plans_dir(map_dir))
        .map(|rd| rd.flatten().filter_map(|e| e.path().file_stem().map(|s| s.to_string_lossy().to_string())).collect())
        .unwrap_or_default();
    v.sort();
    v
}

fn plan_file(map_dir: &Path, name: &str) -> PathBuf {
    let safe: String = name.chars().map(|c| if c.is_alphanumeric() || c == '-' || c == '_' || c == ' ' { c } else { '_' }).collect();
    plans_dir(map_dir).join(format!("{}.json", safe.trim()))
}

pub fn save_plan(map_dir: &Path, name: &str, p: &Plan) -> bool {
    let _ = std::fs::create_dir_all(plans_dir(map_dir));
    serde_json::to_vec_pretty(p).ok().map(|t| std::fs::write(plan_file(map_dir, name), t).is_ok()).unwrap_or(false)
}

pub fn load_plan(map_dir: &Path, name: &str) -> Option<Plan> {
    serde_json::from_slice(&std::fs::read(plan_file(map_dir, name)).ok()?).ok()
}

pub fn delete_plan(map_dir: &Path, name: &str) {
    let _ = std::fs::remove_file(plan_file(map_dir, name));
}
