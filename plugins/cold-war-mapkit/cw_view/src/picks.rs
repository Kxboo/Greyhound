//! Collision picks (2026-12-04): what a clicked Black Ops 3 collision piece / clip brush is, the text that is copied for it, and the
//! removal list saved for whoever removes them (bo3coll_elements.bin from bo3coll_view.py says what each piece is).
use crate::data::Bo3Elem;
use crate::scene::Scene;
use serde_json::json;

/// The contents bits a person can read (the ones we know). A piece blocks players when its contents share a bit with Black Ops 3's
/// walking mask 0x2818011 (bo3coll_view.py sets flag 1 from it).
pub fn contents_words(c: u32) -> String {
    let mut w = Vec::new();
    for (bit, name) in [(0x1, "solid"), (0x10, "glass"), (0x8000, "0x8000"), (0x10000, "player clip"), (0x800000, "0x800000"), (0x2000000, "0x2000000"),
                        (0x2000, "clip shot (bullets)"), (0x1000, "0x1000"), (0x80, "0x80"), (0x20000, "monster clip")] {
        if c & bit != 0 {
            w.push(name);
        }
    }
    if w.is_empty() {
        "none".into()
    } else {
        w.join(", ")
    }
}

fn kind_name(e: &Bo3Elem) -> &'static str {
    match e.kind {
        1 => "clip brush",
        2 => "phantom solid (non-convex piece: its whole hull blocks)",
        _ => {
            if e.flags & 2 != 0 {
                "collision piece (injected by us)"
            } else {
                "collision piece (compiled into the map)"
            }
        }
    }
}

fn v3(v: [f32; 3]) -> String {
    format!("{:.1} {:.1} {:.1}", v[0], v[1], v[2])
}

fn center(e: &Bo3Elem) -> [f32; 3] {
    [(e.min[0] + e.max[0]) * 0.5, (e.min[1] + e.max[1]) * 0.5, (e.min[2] + e.max[2]) * 0.5]
}

fn size(e: &Bo3Elem) -> [f32; 3] {
    [e.max[0] - e.min[0], e.max[1] - e.min[1], e.max[2] - e.min[2]]
}

/// A short, unique name: what you would say to remove it.
pub fn label(sc: &Scene, i: usize) -> String {
    let e = &sc.bo3_elems[i];
    match e.kind {
        1 => format!("clip brush {} ({}) at {}", e.id, sc.bo3_name(e.name), v3(center(e))),
        2 => format!("phantom piece {} at {}", e.id, v3(center(e))),
        _ if e.flags & 2 != 0 => format!("injected piece {} (package #{}) at {}", e.id, e.extra, v3(center(e))),
        _ => format!("compiled piece {} at {}", e.id, v3(center(e))),
    }
}

/// Rows for the click box.
pub fn rows(sc: &Scene, i: usize, hit: [f32; 3]) -> Vec<(String, String)> {
    let e = &sc.bo3_elems[i];
    let mut r: Vec<(String, String)> = vec![("what".into(), kind_name(e).into())];
    match e.kind {
        1 => {
            r.push(("brush number".into(), format!("{} (entity {}) in the clip prefab", e.id, e.extra)));
            r.push(("material".into(), sc.bo3_name(e.name).into()));
            if e.group != u32::MAX {
                r.push(("Radiant layer".into(), sc.bo3_name(e.group).into()));
            }
        }
        _ => {
            r.push(("piece number".into(), format!("{} in the compiled map", e.id)));
            if e.flags & 2 != 0 {
                r.push(("package piece".into(), format!("#{} of the injected collision package", e.extra)));
            }
            r.push(("material".into(), sc.bo3_name(e.name).into()));
            r.push(("contents".into(), format!("0x{:x}: {}", e.contents, contents_words(e.contents))));
        }
    }
    r.push(("blocks players".into(), if e.flags & 1 != 0 { "yes".into() } else { "no".into() }));
    r.push(("centre".into(), v3(center(e))));
    r.push(("size".into(), v3(size(e))));
    r.push(("bounds".into(), format!("{}  ..  {}", v3(e.min), v3(e.max))));
    r.push(("triangles drawn".into(), e.count.to_string()));
    r.push(("clicked at".into(), v3(hit)));
    r
}

/// One pick as JSON (the saved list and "Copy all").
pub fn pick_json(sc: &Scene, i: usize, hit: [f32; 3]) -> serde_json::Value {
    let e = &sc.bo3_elems[i];
    let kind = match e.kind {
        1 => "clip_brush",
        2 => "phantom_piece",
        _ if e.flags & 2 != 0 => "injected_piece",
        _ => "compiled_piece",
    };
    let layer = ["blocks players", "other collision", "clip brushes", "phantom solids"].get(e.layer as usize).copied().unwrap_or("?");
    let mut j = json!({
        "label": label(sc, i),
        "kind": kind,
        "layer": layer,
        "material": sc.bo3_name(e.name),
        "blocks_players": e.flags & 1 != 0,
        "centre": center(e), "size": size(e), "min": e.min, "max": e.max,
        "clicked_at": hit,
    });
    let o = j.as_object_mut().unwrap();
    if e.kind == 1 {
        o.insert("brush".into(), json!(e.id));
        o.insert("entity".into(), json!(e.extra));
        if e.group != u32::MAX {
            o.insert("radiant_layer".into(), json!(sc.bo3_name(e.group)));
        }
    } else {
        o.insert("piece".into(), json!(e.id));
        o.insert("contents".into(), json!(format!("0x{:x}", e.contents)));
        if e.flags & 2 != 0 {
            o.insert("package_piece".into(), json!(e.extra));
        }
    }
    j
}

/// The text "Copy details" puts on the clipboard for one piece.
pub fn detail_text(sc: &Scene, i: usize, hit: [f32; 3]) -> String {
    let mut s = format!("{}\n", label(sc, i));
    for (k, v) in rows(sc, i, hit) {
        s += &format!("  {k}: {v}\n");
    }
    s += &format!("  read from: {} (layers written {})\n", sc.bo3_meta.compiled_map, sc.bo3_meta.written);
    s
}

/// The whole removal list: where the layers came from (so the numbers can be matched) and every pick.
pub fn list_json(sc: &Scene, picks: &[(usize, [f32; 3])]) -> serde_json::Value {
    json!({
        "what": "collision pieces / clip brushes picked in cw_view for removal",
        "map_id": sc.id,
        "compiled_map": sc.bo3_meta.compiled_map,
        "brush_prefab": sc.bo3_meta.brush_prefab,
        "injection_receipt": sc.bo3_meta.receipt,
        "pieces_before_injection": sc.bo3_meta.base_pieces,
        "layers_written": sc.bo3_meta.written,
        "count": picks.len(),
        "picks": picks.iter().map(|(i, h)| pick_json(sc, *i, *h)).collect::<Vec<_>>(),
    })
}

/// Saves the list beside the map's viewer files (picks\collision_picks.json, the latest, plus a numbered copy). Returns the path.
pub fn save(sc: &Scene, picks: &[(usize, [f32; 3])]) -> std::io::Result<std::path::PathBuf> {
    save_to(&sc.map_dir.join("picks"), sc, picks)
}

/// save() into another folder (the self-test writes to the temp folder, never beside the map).
pub fn save_to(dir: &std::path::Path, sc: &Scene, picks: &[(usize, [f32; 3])]) -> std::io::Result<std::path::PathBuf> {
    std::fs::create_dir_all(dir)?;
    let text = serde_json::to_string_pretty(&list_json(sc, picks)).unwrap_or_default();
    let secs = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map(|d| d.as_secs()).unwrap_or(0);
    std::fs::write(dir.join(format!("collision_picks_{secs}.json")), &text)?;
    let latest = dir.join("collision_picks.json");
    std::fs::write(&latest, &text)?;
    Ok(latest)
}
