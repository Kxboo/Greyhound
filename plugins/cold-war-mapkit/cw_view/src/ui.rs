//! The interface (egui): top bar, tabbed menu on the left, inspector on the right, status bar, help.
//! Layout: nothing floats over the 3D view; the view sits in the space the panels leave.
use crate::scene::{hue, Scene};
use crate::state::*;
use egui::{Color32, RichText};

pub struct Info {
    pub fps: f32,
    pub frame_ms: f32,
    pub cpu_ms: f32,
    pub cull_ms: f32,
    pub tris: u64,
    pub draws: u32,
    pub gpu: String,
    pub follow_text: String,
    pub cache_bytes: u64,
    pub cache_path: String,
    pub game_attached: bool,
    pub pad_text: String,
}

#[derive(Default)]
pub struct UiOut {
    pub clear_cache: bool,
    pub toggle_top: bool,
    pub open_web: bool,
    pub open_launcher: bool,
    pub export_keep: bool,
}

const PAD_HELP: &str = "Left stick fly (forward goes where you look), right stick look, RT / LT up / down, RB fast, LB slow, click the left stick = fast, D-pad up / down speed, A select the middle of the view, B clear the selection, Y menu, View follow the game on / off. Left alone while a game window is in front.";

const GREEN: Color32 = Color32::from_rgb(63, 178, 127);
const RED: Color32 = Color32::from_rgb(229, 83, 75);
const AMBER: Color32 = Color32::from_rgb(224, 160, 48);
const MUTED: Color32 = Color32::from_rgb(141, 150, 163);
pub const TABS: [&str; 8] = ["Budget", "Find", "Layers", "World", "Models", "Vehicles", "Settings", "Export"];

fn col(c: u32) -> Color32 {
    Color32::from_rgb((c >> 16) as u8, (c >> 8) as u8, c as u8)
}

fn swatch(ui: &mut egui::Ui, c: u32) {
    let (r, _) = ui.allocate_exact_size(egui::vec2(10.0, 10.0), egui::Sense::hover());
    ui.painter().rect_filled(r, 2.0, col(c));
}

fn fmt_bytes(b: u64) -> String {
    if b >= 1_000_000_000 {
        format!("{:.1} GB", b as f64 / 1e9)
    } else if b >= 1_000_000 {
        format!("{:.0} MB", b as f64 / 1e6)
    } else {
        format!("{:.0} KB", b as f64 / 1e3)
    }
}

fn thousands(n: usize) -> String {
    let s = n.to_string();
    let mut out = String::new();
    for (i, c) in s.chars().enumerate() {
        if i > 0 && (s.len() - i) % 3 == 0 {
            out.push(',');
        }
        out.push(c);
    }
    out
}

fn heading(ui: &mut egui::Ui, text: &str) {
    ui.add_space(8.0);
    ui.label(RichText::new(text).strong().size(13.5));
    ui.add_space(2.0);
}

fn hint(ui: &mut egui::Ui, text: &str) {
    ui.label(RichText::new(text).color(MUTED).size(11.5));
}

/// A checkbox row with a colour swatch.
fn layer(ui: &mut egui::Ui, c: u32, v: &mut bool, name: &str, tip: &str) -> bool {
    let mut changed = false;
    ui.horizontal(|ui| {
        swatch(ui, c);
        changed = ui.checkbox(v, name).on_hover_text(tip).changed();
    });
    changed
}

pub fn budget_of(st: &State, sc: &Scene) -> (usize, usize) {
    (sc.kept_total + if st.count_splines { sc.file.splines } else { 0 }, sc.file.limit)
}

// ------------------------------------------------------------------ top bar
pub fn top_bar(ctx: &egui::Context, st: &mut State, sc: &Scene, info: &Info, out: &mut UiOut) {
    egui::TopBottomPanel::top("top").show(ctx, |ui| {
        ui.add_space(3.0);
        ui.horizontal_wrapped(|ui| {
            if ui.selectable_label(st.panel, "\u{2630} Menu").on_hover_text("Show or hide the side menu (M)").clicked() {
                st.panel = !st.panel;
            }
            ui.separator();
            ui.checkbox(&mut st.follow, "Follow game camera").on_hover_text("Follow the live Cold War camera (F). Turn off to fly around yourself with the free camera.");
            if st.follow && !info.game_attached {
                ui.label(RichText::new("waiting for the game...").color(AMBER).size(12.0));
            }
            if ui.checkbox(&mut st.on_top, "Always on top").on_hover_text("Keep this window above the game without taking focus from it (B).").changed() {
                out.toggle_top = true;
            }
            ui.separator();
            if ui.add_enabled(!st.nav_back.is_empty(), egui::Button::new("\u{2039}")).on_hover_text("Back to the previous camera position (Backspace)").clicked() {
                st.nav = Some(Nav::Back);
            }
            if ui.add_enabled(!st.nav_fwd.is_empty(), egui::Button::new("\u{203A}")).on_hover_text("Forward again").clicked() {
                st.nav = Some(Nav::Forward);
            }
            if ui.selectable_label(st.ruler, "Ruler").on_hover_text("Click two points in the view to measure the distance (R)").clicked() {
                st.ruler = !st.ruler;
                st.ruler_pts.clear();
                st.touch();
            }
            if ui.button("Screenshot").on_hover_text("Save the view as a PNG in the screenshots folder (F12)").clicked() {
                st.shot_req = true;
            }
            if st.ruler {
                let t = match st.ruler_pts.as_slice() {
                    [a, b] => {
                        let d = *b - *a;
                        format!("{:.2} m  (flat {:.2}, height {:.2})", d.length() * 0.0254, d.truncate().length() * 0.0254, d.z.abs() * 0.0254)
                    }
                    [_] => "click the second point".to_string(),
                    _ => "click the first point".to_string(),
                };
                ui.label(RichText::new(t).color(GREEN).strong());
            }
            ui.separator();
            let mut ch = false;
            ch |= ui.checkbox(&mut st.models, "Models").on_hover_text("All model placements (1)").changed();
            ch |= ui.checkbox(&mut st.terrain, "Terrain").on_hover_text("Terrain surface (2)").changed();
            ch |= ui.checkbox(&mut st.world, "World").on_hover_text("World mesh (3)").changed();
            ch |= ui.checkbox(&mut st.splines, "Splines").on_hover_text("Roads, curbs, rails, cables (4)").changed();
            ch |= ui.checkbox(&mut st.class_vis[1], "Foliage").on_hover_text("Bushes, trees and grass (5)").changed();
            if ch {
                st.touch();
            }
            ui.separator();
            let (total, limit) = budget_of(st, sc);
            let (txt, c) = if total <= limit { (format!("{} / {} static models", thousands(total), thousands(limit)), GREEN) } else { (format!("{} / {}  OVER by {}", thousands(total), thousands(limit), thousands(total - limit)), RED) };
            ui.label(RichText::new(txt).color(c).strong()).on_hover_text("Placements counted against the BO3 static model limit after your cuts.");
            ui.with_layout(egui::Layout::right_to_left(egui::Align::Center), |ui| {
                if ui.button("?").on_hover_text("Controls and help").clicked() {
                    st.help = !st.help;
                }
            });
        });
        ui.add_space(3.0);
    });
}

// ------------------------------------------------------------------ status bar
pub fn status_bar(ctx: &egui::Context, st: &mut State, info: &Info) {
    egui::TopBottomPanel::bottom("status").show(ctx, |ui| {
        // the export's message on a row of its own, cut with "..." when it is longer than the window (the whole text is on hover and in the Export tab)
        let export_line = st.export_st.lock().ok().and_then(|g| (!g.state.is_empty() && g.state != "idle").then(|| (g.state.clone(), g.message.clone())));
        if let Some((state, message)) = export_line {
            let red = state == "failed" || message.contains("INCOMPLETE");
            let color = if red { RED } else if state == "done" { GREEN } else { AMBER };
            ui.add(egui::Label::new(RichText::new(&message).color(color).size(11.5)).truncate()).on_hover_text(&message);
        }
        ui.horizontal(|ui| {
            ui.label(RichText::new(format!("{:.0} fps  \u{00b7}  {:.2}M triangles  \u{00b7}  {} draws  \u{00b7}  CPU {:.1} ms  \u{00b7}  {}", info.fps, info.tris as f32 / 1e6, info.draws, info.cpu_ms, info.gpu)).color(MUTED).size(11.5));
            ui.with_layout(egui::Layout::right_to_left(egui::Align::Center), |ui| {
                if ui.add_enabled(!st.redo.is_empty(), egui::Button::new("Redo").small()).on_hover_text("Ctrl+Y").clicked() {
                    st.redo_step();
                }
                if ui.add_enabled(!st.undo.is_empty(), egui::Button::new("Undo").small()).on_hover_text("Undo the last hide, drop or show (Ctrl+Z)").clicked() {
                    st.undo_step();
                }
                if !st.hidden.is_empty() {
                    if ui.small_button("Show all").clicked() {
                        while !st.hidden.is_empty() {
                            st.unhide(st.hidden.len() - 1);
                        }
                    }
                    ui.label(RichText::new(format!("{} hidden", st.hidden.len())).color(AMBER).size(11.5));
                } else if st.selected.is_none() {
                    ui.label(RichText::new("Click anything in the view to inspect it").color(MUTED).size(11.5));
                }
            });
        });
    });
}


// ------------------------------------------------------------------ find / go to / bookmarks / plans / export
fn goto_point(st: &mut State, p: glam::Vec3, size: f32) {
    let d = (size * 2.5).clamp(250.0, 6000.0);
    st.goto = Some((p + glam::Vec3::new(d * 0.7, -d * 0.7, d * 0.45), p));
    st.follow = false;
}

fn nearest_instance(sc: &Scene, mi: usize, from: glam::Vec3) -> Option<glam::Vec3> {
    let m = &sc.models[mi];
    let mut best: Option<(f32, glam::Vec3)> = None;
    for g in m.offset..(m.offset + m.count).min(sc.inst_src.len() / 8) {
        let p = glam::Vec3::new(sc.inst_src[g * 8], sc.inst_src[g * 8 + 1], sc.inst_src[g * 8 + 2]);
        let d = (p - from).length_squared();
        if best.map(|b| d < b.0).unwrap_or(true) {
            best = Some((d, p));
        }
    }
    best.map(|b| b.1)
}

fn tab_find(ui: &mut egui::Ui, st: &mut State, sc: &Scene) {
    heading(ui, "Find a model");
    ui.horizontal(|ui| {
        ui.add(egui::TextEdit::singleline(&mut st.find).hint_text("part of a model name").desired_width(230.0));
        if !st.find.is_empty() && ui.small_button("clear").clicked() {
            st.find.clear();
        }
    });
    let q = st.find.trim().to_lowercase();
    if !q.is_empty() {
        let hits: Vec<usize> = (0..sc.file.models.len()).filter(|&i| sc.file.models[i].name.to_lowercase().contains(&q)).collect();
        let placements: usize = hits.iter().map(|&i| sc.file.models[i].count).sum();
        ui.label(RichText::new(format!("{} models, {} placements", hits.len(), thousands(placements))).color(MUTED));
        ui.horizontal_wrapped(|ui| {
            if ui.button("Show only these").on_hover_text("Hide every other model until you press Show everything").clicked() {
                st.isolate = Some(hits.iter().copied().collect());
                st.touch();
            }
            if ui.button("Choose all for export").clicked() {
                for &i in &hits {
                    st.export_sel.insert(i);
                }
            }
            if ui.button("Drop all").on_hover_text("Remove these models from the budget").clicked() {
                for &i in &hits {
                    if !st.drop.contains(&i) {
                        st.hide(Hidden::Model(i), format!("all {}", sc.file.models[i].name));
                    }
                }
            }
        });
        egui::Grid::new("findhits").striped(true).num_columns(4).spacing([8.0, 3.0]).show(ui, |ui| {
            for &i in hits.iter().take(40) {
                let m = &sc.file.models[i];
                let mut chosen = st.export_sel.contains(&i);
                if ui.checkbox(&mut chosen, "").on_hover_text("Choose for export").changed() {
                    if chosen {
                        st.export_sel.insert(i);
                    } else {
                        st.export_sel.remove(&i);
                    }
                }
                let name = if m.name.len() > 26 { format!("{}...", &m.name[..26]) } else { m.name.clone() };
                if ui.selectable_label(st.tint_model == Some(i), RichText::new(name).size(11.5)).on_hover_text(format!("{}\nclick to tint it red in the view", m.name)).clicked() {
                    st.tint_model = if st.tint_model == Some(i) { None } else { Some(i) };
                    st.touch();
                }
                ui.label(thousands(m.count));
                if ui.small_button("go").on_hover_text("Fly to the nearest one").clicked() {
                    if let Some(p) = nearest_instance(sc, i, st.cam_now.0) {
                        goto_point(st, p, sc.models[i].radius);
                    }
                }
                ui.end_row();
            }
        });
        if hits.len() > 40 {
            hint(ui, &format!("{} more: narrow the search", hits.len() - 40));
        }
    }
    if st.isolate.is_some() {
        ui.horizontal(|ui| {
            ui.label(RichText::new("Showing only the found models").color(AMBER));
            if ui.button("Show everything").clicked() {
                st.isolate = None;
                st.touch();
            }
        });
    }

    heading(ui, "Go to a position");
    ui.horizontal(|ui| {
        for (i, l) in ["x", "y", "z"].iter().enumerate() {
            ui.label(*l);
            ui.add(egui::DragValue::new(&mut st.goto_xyz[i]).speed(10.0));
        }
        if ui.button("Go").clicked() {
            let p = glam::Vec3::from(st.goto_xyz);
            goto_point(st, p, 300.0);
        }
    });
    if ui.small_button("use where the camera is now").clicked() {
        st.goto_xyz = st.cam_now.0.to_array();
    }

    heading(ui, "Find an entity");
    ui.add(egui::TextEdit::singleline(&mut st.find_ent).hint_text("class or name, e.g. spawn, trigger, door").desired_width(260.0));
    let qe = st.find_ent.trim().to_lowercase();
    if !qe.is_empty() {
        let mut shown = 0;
        let mut total = 0;
        for e in sc.entities.iter() {
            if !(e.name.to_lowercase().contains(&qe) || e.cls.to_lowercase().contains(&qe)) {
                continue;
            }
            total += 1;
            if shown < 25 {
                shown += 1;
                ui.horizontal(|ui| {
                    if ui.small_button("go").clicked() {
                        goto_point(st, glam::Vec3::new(e.x, e.y, e.z), 200.0);
                    }
                    ui.label(RichText::new(format!("{} ({})", if e.name.is_empty() { "-" } else { &e.name }, e.cls)).size(11.5));
                });
            }
        }
        if total > shown {
            hint(ui, &format!("{total} matches, showing {shown}"));
        } else if total == 0 {
            hint(ui, "no entity matches");
        }
    }

    heading(ui, "Bookmarks");
    ui.horizontal(|ui| {
        ui.add(egui::TextEdit::singleline(&mut st.bm_name).hint_text("name").desired_width(170.0));
        if ui.button("Save here").on_hover_text("Remember the camera position and direction").clicked() {
            let name = if st.bm_name.trim().is_empty() { format!("Bookmark {}", st.bookmarks.len() + 1) } else { st.bm_name.trim().to_string() };
            st.bookmarks.push(Bookmark { name, eye: st.cam_now.0.to_array(), yaw: st.cam_now.1, pitch: st.cam_now.2 });
            st.bm_name.clear();
        }
    });
    let mut remove: Option<usize> = None;
    for (i, b) in st.bookmarks.clone().iter().enumerate() {
        ui.horizontal(|ui| {
            if ui.small_button("go").clicked() {
                st.nav = Some(Nav::Bookmark(i));
            }
            ui.label(RichText::new(&b.name).size(12.0));
            if ui.small_button("\u{2715}").on_hover_text("Delete this bookmark").clicked() {
                remove = Some(i);
            }
        });
    }
    if let Some(i) = remove {
        st.bookmarks.remove(i);
    }
    if ui.small_button("Fly to where I am in the game").on_hover_text("Teleport the free camera to the live game camera").clicked() {
        st.nav = Some(Nav::GamePose);
    }

    heading(ui, "Cut plans");
    hint(ui, "Save the current cuts (dropped models, hidden placements, radius and thinning) under a name and load them later.");
    ui.horizontal(|ui| {
        ui.add(egui::TextEdit::singleline(&mut st.plan_name).hint_text("plan name").desired_width(170.0));
        if ui.button("Save plan").clicked() {
            st.plan_req = Some(PlanReq::Save(st.plan_name.clone()));
        }
    });
    for p in st.plans.clone() {
        ui.horizontal(|ui| {
            if ui.small_button("Load").clicked() {
                st.plan_req = Some(PlanReq::Load(p.clone()));
            }
            if ui.small_button("\u{2715}").on_hover_text("Delete this plan").clicked() {
                st.plan_req = Some(PlanReq::Delete(p.clone()));
            }
            ui.label(RichText::new(&p).size(12.0));
        });
    }

}

// ------------------------------------------------------------------ tab: Export (the whole map first, then single parts)
fn tab_export(ui: &mut egui::Ui, st: &mut State, sc: &Scene) {
    let busy = st.export_st.lock().map(|g| g.busy).unwrap_or(false);
    heading(ui, "Export map to Black Ops 3");
    let hid_m = sc.file.models.iter().enumerate().filter(|(mi, _)| st.drop.contains(mi) || st.is_hidden(&Hidden::Model(*mi)) || !st.class_vis[sc.models[*mi].cls]).count();
    let hid_i = st.hide_inst.len();
    if hid_m + hid_i > 0 {
        if st.export_include_hidden {
            ui.label(RichText::new(format!("{hid_m} models and {hid_i} single placements are hidden in the viewer. They WILL be exported (the box below is ticked).")).color(MUTED).size(12.0));
        } else {
            ui.label(RichText::new(format!("{hid_m} models and {hid_i} single placements are hidden in the viewer: they will be LEFT OUT of the export.")).color(RED).strong().size(12.5));
        }
        ui.checkbox(&mut st.export_include_hidden, "Export hidden things too");
    } else {
        hint(ui, "Nothing is hidden in the viewer, so everything is exported. Models and placements you hide, drop from the budget or switch off by class are left out of the export.");
    }
    egui::CollapsingHeader::new("What the export does").default_open(false).show(ui, |ui| {
        for (title, text) in [
            ("Part 1: placed models (the longest)", "Every model placed on the map is read from the running game: its mesh at every level of detail, its materials and textures. The materials are translated to Black Ops 3 types and the meshes converted for Radiant."),
            ("Part 2: world surfaces", "The map's own geometry that is not a model (walls, floors, ceilings), cut into pieces Radiant can load, with its materials, as a prefab at the map origin."),
            ("Part 3: splines", "Cables, pipes and rails that Cold War bends along a path, baked into their real shape and merged into pieces. Full detail only for now."),
            ("Part 4: terrain (TIN)", "The ground rebuilt as triangles fitted to Cold War's collision heights. An approximation: the report gives the height error. Plain materials for now."),
            ("Then", "Definitions two parts share are kept once. Models the game did not give are looked for in earlier offline sets, then exported from the game's files. The map file is written: one placement per model plus the three prefabs. The collision package is made. Every material type is checked."),
            ("The last line", "COMPLETE, or INCOMPLETE with the number of placements that are not in the map (the package then lists each one in missing_placements.txt)."),
        ] {
            ui.label(RichText::new(title).strong().size(12.0));
            hint(ui, text);
        }
        hint(ui, "Keep Cold War running on this map until the last line appears. Then close Radiant and press Install into Black Ops 3.");
    });
    hint(ui, "One button: every placed model at its place, the world surfaces, the splines and the terrain (TIN method), with their materials, as one package. Its installer asks which Black Ops III folder to use and creates the map there from the game's own template, so it shows in the Launcher.");
    // ---- the plan, before anything is exported: where it goes, the name, what can be resumed
    st.export_plan_want = true;
    let answered = st.export_plan.lock().ok().map(|g| g.is_some()).unwrap_or(false);
    let plan: Option<serde_json::Value> = st.export_plan.lock().ok().and_then(|g| g.clone()).and_then(|t| serde_json::from_str(&t).ok()).filter(|v: &serde_json::Value| v["ok"].as_bool() == Some(true));
    let text = |v: &serde_json::Value| v.as_str().unwrap_or("").to_string();
    let list = |v: &serde_json::Value| v.as_array().map(|a| a.iter().filter_map(|x| x.as_str()).collect::<Vec<_>>().join(", ")).unwrap_or_default();
    if st.export_name_auto && st.export_map_name.trim().is_empty() {          // filled in for the user, who may change it
        st.export_map_name = match plan.as_ref() {
            Some(p) => text(&p["default_name"]),
            None => format!("mp_map_{}", sc.id.trim_start_matches("cw_").chars().take(8).collect::<String>()),
        };
    }
    if plan.is_none() {
        let waited = st.export_plan_asked.map(|t| t.elapsed().as_secs_f32() > 3.0).unwrap_or(false);
        if answered || waited {
            ui.label(RichText::new("The Map Kit server is not answering, or an older copy of it is still running. In Greyhound press \"Map Kit...\" once: it restarts the server. Until then the destination and Resume cannot be shown here.").color(RED).strong().size(12.5));
        } else {
            hint(ui, "Asking the Map Kit server where exports go...");
        }
    }
    let dest = if !st.export_dest.trim().is_empty() { st.export_dest.trim().to_string() } else { plan.as_ref().map(|p| text(&p["destination"])).unwrap_or_default() };
    ui.label(RichText::new("Destination").strong().size(12.5));
    ui.add(egui::Label::new(RichText::new(if dest.is_empty() { "(not known yet)".to_string() } else { dest.clone() }).monospace().size(11.5)).wrap());
    ui.horizontal_wrapped(|ui| {
        if ui.add_enabled(!dest.is_empty(), egui::Button::new("Open folder")).on_hover_text("Open the destination in Explorer").clicked() {
            st.export_open_req = Some(dest.clone());
        }
        if ui.add_enabled(plan.is_some(), egui::Button::new("Change...")).on_hover_text("Choose another folder for this viewer's exports (a folder window opens)").clicked() {
            st.export_pick_req = Some("dest");
        }
        if !st.export_dest.trim().is_empty() && ui.button("Default").on_hover_text("Back to the Map Kit's own exports folder").clicked() {
            st.export_dest.clear();
            st.export_plan_asked = None;
        }
    });
    hint(ui, "A new folder is made inside for each export; the package with install.bat is in it. Nothing goes into Black Ops III until you run install.bat.");
    ui.add_space(4.0);
    ui.horizontal_wrapped(|ui| {
        ui.label("Map name");
        if ui.add(egui::TextEdit::singleline(&mut st.export_map_name).desired_width(170.0).hint_text("zm_name or mp_name")).changed() {
            st.export_name_auto = false;
        }
        let n = st.export_map_name.trim().to_lowercase().replace(' ', "_");
        let ok = (n.starts_with("zm_") || n.starts_with("mp_")) && n.len() > 3 && n.chars().all(|c| c.is_ascii_lowercase() || c.is_ascii_digit() || c == '_');
        if ui.add_enabled(ok && !busy, egui::Button::new("Export map (new)")).on_hover_text("A NEW export of the whole map. zm_ makes a Zombies map, mp_ a Multiplayer map. Cold War must be on this map. To continue one that did not finish, use Resume below.").clicked() {
            st.export_kind_req = Some(format!("{}:{n}", if st.export_with_gallery { "map+gallery" } else { "map" }));
        }
        if ui.add_enabled(ok && !busy, egui::Button::new("Gallery map only")).on_hover_text("Only the models: a map of this name that shows every placed model once, in rows, to look at models and materials. No world, splines or terrain.").clicked() {
            st.export_kind_req = Some(format!("gallery:{n}"));
        }
    });
    hint(ui, "The name is filled in from the map's own name; change it if you like (mp_ or zm_, small letters, digits and _).");
    ui.checkbox(&mut st.export_with_gallery, "The whole-map export also makes a gallery map (name_gallery: every model once, in rows)");
    ui.add_space(10.0);
    heading(ui, "Resume an export that did not finish");
    let unfinished = plan.as_ref().map(|p| p["unfinished"].clone()).filter(|u| u.is_object());
    let chosen = st.export_resume_folder.trim().to_string();
    let target = if !chosen.is_empty() { chosen.clone() } else { unfinished.as_ref().map(|u| text(&u["folder"])).unwrap_or_default() };
    if !chosen.is_empty() {
        ui.label(RichText::new("The folder you chose:").color(AMBER).strong().size(12.5));
    } else if let Some(u) = unfinished.as_ref() {
        ui.label(RichText::new(format!("Found: {}   made: {}   still to do: {}", text(&u["name"]), list(&u["parts_made"]), list(&u["parts_left"]))).color(AMBER).strong().size(12.5));
    } else if plan.is_some() {
        hint(ui, "No unfinished export of this map was found. If it is somewhere else, press Find... and pick its folder (its name ends in _bo3_map).");
    }
    if !target.is_empty() {
        ui.add(egui::Label::new(RichText::new(target.clone()).monospace().size(11.5)).wrap());
    }
    ui.horizontal_wrapped(|ui| {
        if ui.add_enabled(!target.is_empty() && !busy, egui::Button::new("Resume")).on_hover_text("Continue that export: its finished parts are kept, the rest is made. Cold War must be on this map.").clicked() {
            st.export_kind_req = Some("resume".into());
        }
        if ui.add_enabled(!target.is_empty(), egui::Button::new("Open folder")).on_hover_text("Open that export's folder in Explorer").clicked() {
            st.export_open_req = Some(target.clone());
        }
        if ui.add_enabled(plan.is_some(), egui::Button::new("Find...")).on_hover_text("Pick the folder of another export to resume (a folder window opens)").clicked() {
            st.export_pick_req = Some("resume");
        }
        if !chosen.is_empty() && ui.button("Found one").on_hover_text("Back to the export that was found for this map").clicked() {
            st.export_resume_folder.clear();
        }
    });
    ui.add_space(10.0);
    heading(ui, "Only some of it: chosen models, or one part of the map");
    hint(ui, "Exports the chosen models straight from the running game: every LOD, with materials and an _images folder. Nothing from this is loaded into the viewer or saved in the map cache. Cold War must be on this map.");
    ui.horizontal_wrapped(|ui| {
        ui.label(format!("{} models chosen", st.export_sel.len()));
        if ui.add_enabled(!st.export_sel.is_empty() && !busy, egui::Button::new("Export chosen")).clicked() {
            let mut v: Vec<usize> = st.export_sel.iter().copied().collect();
            v.sort();
            st.export_req = Some(v);
        }
        if ui.add_enabled(!busy, egui::Button::new("Export all (not dropped)")).on_hover_text("Every model you have not dropped from the budget").clicked() {
            st.export_req = Some((0..sc.file.models.len()).filter(|i| !st.drop.contains(i)).collect());
        }
        if !st.export_sel.is_empty() && ui.small_button("clear choice").clicked() {
            st.export_sel.clear();
        }
    });
    ui.checkbox(&mut st.export_reverse, "LOD0 = most detailed (BO3 numbering)").on_hover_text("Greyhound's own default names the simplest mesh LOD0");
    ui.checkbox(&mut st.export_batch, "One folder per model with _images inside (bulk layout)");
    ui.checkbox(&mut st.export_bo3, "Ready for Black Ops 3 (one package: models, materials, textures, install script)")
        .on_hover_text("The chosen models go through the Cold War to BO3 plug-in: Black Ops 3 model files, a material GDT, converted textures and install.bat. Off: raw Greyhound folders (CAST).");
    ui.add_space(4.0);
    ui.label(RichText::new("Not models, exportable for Black Ops 3 too:").size(12.0));
    ui.horizontal_wrapped(|ui| {
        if ui.add_enabled(!busy, egui::Button::new("World surfaces")).on_hover_text("Walls, floors and everything drawn that is not a model: cut into pieces, with their materials and a prefab that puts them back at the map origin").clicked() {
            st.export_kind_req = Some("world".into());
        }
        if ui.add_enabled(!busy, egui::Button::new("Splines")).on_hover_text("Cables, pipes, rails: every bent placement baked into its real shape and merged into pieces, with a prefab").clicked() {
            st.export_kind_req = Some("splines".into());
        }
        if ui.add_enabled(!busy, egui::Button::new("Terrain (TIN)")).on_hover_text("TIN method, the only terrain method for now: triangles fitted to Cold War's collision heights. An approximation: its height error is shown when it is done. Plain materials, one per surface type.").clicked() {
            st.export_kind_req = Some("terrain".into());
        }
    });
    hint(ui, "NOT EXPORTABLE YET: vehicles as assembled units (their part models export as models), where moving brush models (doors) stand, lower detail levels for spline pieces, the terrain's own textures.");
    let status = st.export_st.lock().map(|g| g.clone()).unwrap_or_default();
    if !status.state.is_empty() && status.state != "idle" {
        if status.state == "running" || status.state == "starting" {
            let f = if status.total > 0 { status.done as f32 / status.total as f32 } else { 0.0 };
            ui.add(egui::ProgressBar::new(f).text(format!("{} / {}", status.done, status.total)));
        }
        ui.label(RichText::new(&status.message).color(if status.state == "failed" { RED } else if status.state == "done" { GREEN } else { MUTED }).size(12.0));
        ui.horizontal(|ui| {
            if busy && ui.button("Cancel").clicked() {
                crate::qol::cancel_export();
            }
            if !status.folder.is_empty() && ui.button("Open folder").clicked() {
                crate::qol::open_export_folder();
            }
            if status.state == "done" && status.message.contains("Ready for Black Ops 3") && ui.button("Install into Black Ops 3...").on_hover_text("Opens the package's installer in its own window: it shows the Black Ops III folders it found and you pick one. Close Radiant and the Launcher first.").clicked() {
                crate::qol::install_package();
            }
        });
    }
}

// ------------------------------------------------------------------ left menu
pub fn side_panel(ctx: &egui::Context, st: &mut State, sc: &Scene, info: &Info, out: &mut UiOut) {
    egui::SidePanel::left("side").resizable(true).default_width(330.0).width_range(260.0..=520.0).show(ctx, |ui| {
        let label = sc.manifest["label"].as_str().unwrap_or(&sc.id).to_string();
        ui.add_space(4.0);
        ui.label(RichText::new(&label).strong().size(17.0));
        hint(ui, "models drawn at their most detailed LOD (game LOD0)");
        ui.add_space(4.0);
        ui.horizontal_wrapped(|ui| {
            for (i, t) in TABS.iter().enumerate() {
                if ui.selectable_label(st.tab == i, *t).clicked() {
                    st.tab = i;
                }
            }
        });
        ui.separator();
        egui::ScrollArea::vertical().auto_shrink([false, false]).show(ui, |ui| {
            ui.set_max_width(ui.available_width() - 18.0); // long lines wrap inside the panel instead of running off its edge
            match st.tab {
            0 => tab_budget(ui, st, sc),
            1 => tab_find(ui, st, sc),
            2 => tab_layers(ui, st, sc),
            3 => tab_world(ui, st, sc),
            4 => tab_models(ui, st, sc, out),
            5 => tab_vehicles(ui, st, sc),
            6 => tab_settings(ui, st, sc, info, out),
            _ => tab_export(ui, st, sc),
            }
        });
    });
}

fn tab_budget(ui: &mut egui::Ui, st: &mut State, sc: &Scene) {
    let (total, limit) = budget_of(st, sc);
    ui.group(|ui| {
        ui.label(RichText::new("Static models after your cuts").color(MUTED));
        ui.label(RichText::new(thousands(total)).size(30.0).strong());
        let f = total as f32 / limit as f32;
        ui.add(egui::ProgressBar::new(f.min(1.0)).fill(if f <= 1.0 { GREEN } else { RED }).text(format!("limit {}", thousands(limit))));
        if total <= limit {
            ui.colored_label(GREEN, format!("Under the limit by {}", thousands(limit - total)));
        } else {
            ui.colored_label(RED, format!("Over by {}: cut more", thousands(total - limit)));
        }
        hint(ui, "Measured by compiling a test map: cod2map stops with \"Exceeded 65536 static map models\".");
    });

    heading(ui, "Cuts");
    let mut ch = false;
    let all = st.rad >= 140000.0;
    ch |= ui.add(egui::Slider::new(&mut st.rad, 0.0..=140000.0).text("foliage kept within").custom_formatter(|v, _| if v >= 140000.0 { "everything".to_string() } else { format!("{:.0}", v) })).on_hover_text("Foliage farther than this from the play area is removed (max = no cut).").changed();
    let mut thin = st.thin as f32;
    ch |= ui.add(egui::Slider::new(&mut thin, 0.0..=200.0).text("keep 1 in N beyond")).on_hover_text("Beyond that distance keep only every Nth foliage placement (0 = keep none).").changed();
    st.thin = thin as u32;
    ch |= ui.checkbox(&mut st.apply_all, "Apply the radius to every class").on_hover_text("Not just foliage").changed();
    ch |= ui.checkbox(&mut st.count_splines, format!("Count baked spline models ({})", thousands(sc.file.splines))).on_hover_text("Splines also use static model slots in BO3").changed();
    if all && !st.apply_all {
        hint(ui, "No distance cut is active.");
    }

    heading(ui, "Where placements come from");
    ui.horizontal_wrapped(|ui| {
        for (i, n) in SOURCES.iter().enumerate() {
            ch |= ui.checkbox(&mut st.src_vis[i], *n).changed();
        }
    });
    hint(ui, "static = baked into the map, entity = script models, dynamic = movers, assembly = vehicle parts");
    if ch {
        st.touch();
    }

    heading(ui, "By class");
    egui::Grid::new("classes").striped(true).spacing([14.0, 3.0]).show(ui, |ui| {
        for h in ["class", "kept", "of", "draw surf"] {
            ui.label(RichText::new(h).color(MUTED));
        }
        ui.end_row();
        for (ci, _n) in CLASSES.iter().enumerate() {
            let (mut kept, mut of, mut ds) = (0usize, 0usize, 0usize);
            for (mi, m) in sc.file.models.iter().enumerate() {
                if sc.models[mi].cls == ci {
                    kept += sc.kept.get(mi).copied().unwrap_or(0);
                    of += m.count;
                    ds += m.surfaces as usize * m.count;
                }
            }
            ui.horizontal(|ui| {
                swatch(ui, CLASS_COL[ci]);
                ui.label(CLASS_INFO[ci].0).on_hover_text(CLASS_INFO[ci].1);
            });
            ui.label(thousands(kept));
            ui.label(thousands(of));
            ui.label(thousands(ds));
            ui.end_row();
        }
    });

    heading(ui, "In this map");
    let m = &sc.file;
    hint(ui, &format!("{} placements of {} models, {} baked splines ({} triangles)", thousands(sc.inst_src.len() / 8), thousands(sc.models.len()), thousands(m.splines), thousands(m.spline_tris)));
    hint(ui, &format!("world mesh: {} surfaces, {} triangles, {} materials", m.world.surfaces, thousands(m.world.triangles), m.world.materials));
    hint(ui, &format!("brushes: {} reference, {} volumes, {} triggers  \u{00b7}  collision: {} meshes, {} instances (candidate geometry)", sc.brush_info.reference.brushes, sc.brush_info.volumes.brushes, sc.brush_info.triggers.brushes, m.collision.models, thousands(m.collision.instances)));
    hint(ui, &format!("{} placements have no exported model", sc.unexported.len()));

    heading(ui, "Most expensive models");
    hint(ui, "Placements x triangles after your cuts. Drop or thin the top ones first.");
    let mut costly: Vec<(usize, f32)> = (0..sc.models.len()).map(|mi| (mi, sc.kept.get(mi).copied().unwrap_or(0) as f32 * sc.file.models[mi].tris_low as f32)).filter(|x| x.1 > 0.0).collect();
    costly.sort_by(|a, b| b.1.partial_cmp(&a.1).unwrap_or(std::cmp::Ordering::Equal));
    egui::Grid::new("costly").striped(true).num_columns(5).spacing([8.0, 3.0]).show(ui, |ui| {
        for (mi, cost) in costly.iter().take(15) {
            let m = &sc.file.models[*mi];
            let name = if m.name.len() > 24 { format!("{}...", &m.name[..24]) } else { m.name.clone() };
            ui.label(RichText::new(name).size(11.5)).on_hover_text(&m.name);
            ui.label(thousands(sc.kept.get(*mi).copied().unwrap_or(0)));
            ui.label(format!("{:.1}M", cost / 1e6));
            if ui.small_button("go").on_hover_text("Fly to the nearest one").clicked() {
                if let Some(p) = nearest_instance(sc, *mi, st.cam_now.0) {
                    goto_point(st, p, sc.models[*mi].radius);
                }
            }
            if ui.small_button("drop").on_hover_text("Remove every placement of this model from the budget").clicked() {
                st.hide(Hidden::Model(*mi), format!("all {}", m.name));
            }
            ui.end_row();
        }
    });
}

fn tab_layers(ui: &mut egui::Ui, st: &mut State, sc: &Scene) {
    let mut ch = false;
    heading(ui, "Model placements");
    ch |= ui.checkbox(&mut st.models, "Show all model placements").changed();
    ui.horizontal(|ui| {
        ui.label("Colour by");
        for (i, l) in ["class", "triangle cost", "source"].iter().enumerate() {
            if ui.selectable_label(st.color_by == i as u8, *l).on_hover_text(["Each model class has its own colour", "Blue = cheap, red = many triangles in total (placements x triangles)", "static / entity / dynamic / assembly"][i]).clicked() {
                st.color_by = i as u8;
                ch = true;
            }
        }
    });
    for (i, _n) in CLASSES.iter().enumerate() {
        let kept: usize = sc.models.iter().enumerate().filter(|(_, m)| m.cls == i).map(|(mi, _)| sc.kept.get(mi).copied().unwrap_or(0)).sum();
        ui.horizontal(|ui| {
            swatch(ui, CLASS_COL[i]);
            ch |= ui.checkbox(&mut st.class_vis[i], format!("{}  ({})", CLASS_INFO[i].0, thousands(kept))).on_hover_text(CLASS_INFO[i].1).changed();
        });
    }
    if !sc.placeholders.is_empty() {
        heading(ui, &format!("Stand-in models ({})", sc.placeholders.len()));
        hint(ui, "Big models the game uses in place of a whole group of placements (read from its streaming-cell links, not guessed). Close up the real placements are shown and the stand-in is hidden; far away it is the other way round, so nothing overlaps.");
        ui.horizontal(|ui| {
            for (i, l) in ["Swap by distance", "Stand-ins only", "Real placements only"].iter().enumerate() {
                if ui.selectable_label(st.ph_mode == i as u8, *l).clicked() {
                    st.ph_mode = i as u8;
                    ch = true;
                }
            }
        });
        ch |= ui.add(egui::Slider::new(&mut st.ph_scale, 0.25..=4.0).logarithmic(true).text("switch distance x")).changed();
        let mut order: Vec<usize> = (0..sc.placeholders.len()).collect();
        order.sort_by(|a, b| sc.placeholders[*b].children.cmp(&sc.placeholders[*a].children));
        for &pi in order.iter().take(10) {
            let p = &sc.placeholders[pi];
            ui.horizontal(|ui| {
                swatch(ui, CLASS_COL[6]);
                ui.label(RichText::new(format!("{}  ({} placements, switch at {:.0} m)", sc.file.models[p.mi].name, thousands(p.children), crate::scene::ph_switch(p, st.ph_scale) * 0.0254)).size(11.0));
                if ui.small_button("go").clicked() {
                    let r = p.radius.min(6000.0);
                    st.goto = Some((p.center + glam::Vec3::new(r * 1.2, -r * 1.2, r * 0.6), p.center));
                    st.follow = false;
                    ch = true;
                }
            });
        }
        if order.len() > 10 {
            hint(ui, &format!("{} more", order.len() - 10));
        }
    }
    heading(ui, "Scenery");
    ch |= layer(ui, 0xe0c040, &mut st.splines, "Splines", "Roads, curbs, rails and cables, deformed along their splines");
    ch |= layer(ui, 0x6b6354, &mut st.terrain, "Terrain", "Terrain surface");
    ch |= layer(ui, 0xc9a7ff, &mut st.world, "World mesh (surfaces)", "Buildings and ground; see the World tab to sort and filter it");
    ch |= layer(ui, 0xf5a3ff, &mut st.world_points, "World mesh vertices", "Every world vertex as a dot");
    ch |= layer(ui, 0xff00ff, &mut st.unexported, "Placements without a model", "Placements whose model could not be exported");
    heading(ui, "Markers");
    for (i, (n, c, tip)) in [("FX", 0xffd23f, "Effect placements"), ("Lights", 0xffffff, "Light placements"), ("Probes", 0x7ad7ff, "Reflection probes"), ("Vehicle entities", 0xff3030, "Where vehicles spawn"), ("Scene props", 0xff69b4, "Animated scene props")].iter().enumerate() {
        ch |= layer(ui, *c, &mut st.markers[i], &format!("{n}  ({})", sc.markers[i].len()), tip);
    }
    heading(ui, "Brushes and collision");
    for (i, (n, c, cnt, tip)) in [
        ("Non-blocking reference brushes", 0xff8c42, sc.brush_info.reference.brushes, "Editor reference geometry that does not block anything (the CW_Reference layer): guides, not collision. Players walk through it."),
        ("Named volumes", 0x4cd964, sc.brush_info.volumes.brushes, "Invisible named zones from the editor that scripts use (for example hurt, kill, out-of-bounds or objective areas)"),
        ("Trigger zones", 0xb07aff, sc.brush_info.triggers.brushes, "Invisible zones that fire script events when a player enters or uses them"),
    ]
    .iter()
    .enumerate()
    {
        ch |= layer(ui, *c, &mut st.brushes[i], &format!("{n}  ({cnt})"), tip);
    }
    heading(ui, "Black Ops 3 collision (what we inject)");
    hint(ui, "The collision our Black Ops 3 map gets: triangles injected into the compiled map, and the Treyarch-style clip brushes in its prefab. Follow the game (F) and walk to where you fall: the live position is at the bottom.");
    for (i, (n, c, tip)) in [
        ("Triangles that block players", 0x34c759, "Injected triangles whose contents stop players (solid, player clip, glass)"),
        ("Other triangles", 0x5ac8fa, "Injected triangles that only stop bullets, missiles, AI, items or sight"),
        ("Clip brushes (Treyarch style)", 0xffcc00, "Convex pieces written as clip brushes into the map's collision prefab"),
        ("Phantom solids (invisible walls)", 0xff3b30, "Collision pieces that are not one convex shape: Black Ops 3 makes each piece's whole hull solid, so the space between its triangles blocks players (a doorway filled by its own frame). Drawn as that hull. Should be empty."),
    ]
    .iter()
    .enumerate()
    {
        let k = 3 + i;
        let cnt = sc.brush_layers[k].fill.map(|r| r.index_count / 3).unwrap_or(0);
        ch |= layer(ui, *c, &mut st.brushes[k], &format!("{n}  ({} triangles)", thousands(cnt as usize)), tip);
    }
    ch |= layer(ui, 0x35e0c0, &mut st.collision, &format!("Clip / collision meshes  ({})", thousands(sc.file.collision.instances)), "The clips: invisible solid shapes that actually block players, bullets and vehicles (player clip, vehicle clip, model collision). Decoded outside Greyhound, so treat as candidate geometry. What you see rendered is not collision.");
    heading(ui, "Entities by class");
    hint(ui, "Boxes for brush-model entities, dots for the rest. All off by default.");
    let mut counts = vec![0usize; st.entity_classes.len()];
    for c in &sc.entity_class {
        counts[*c] += 1;
    }
    let mut order: Vec<usize> = (0..st.entity_classes.len()).collect();
    order.sort_by(|a, b| st.entity_classes[*a].0.cmp(&st.entity_classes[*b].0));
    ui.horizontal(|ui| {
        if ui.small_button("All on").clicked() {
            st.entity_classes.iter_mut().for_each(|c| c.1 = true);
            ch = true;
        }
        if ui.small_button("All off").clicked() {
            st.entity_classes.iter_mut().for_each(|c| c.1 = false);
            ch = true;
        }
    });
    for i in order {
        ui.horizontal(|ui| {
            swatch(ui, hue(i + 3));
            let n = st.entity_classes[i].0.clone();
            ch |= ui.checkbox(&mut st.entity_classes[i].1, format!("{n}  ({})", counts[i])).changed();
        });
    }
    if ch {
        st.touch();
    }
}

fn tab_world(ui: &mut egui::Ui, st: &mut State, sc: &Scene) {
    hint(ui, "Sort and filter the world mesh by how it renders. Click a surface in the view to see its material and settings.");
    heading(ui, "Colour by");
    ui.horizontal_wrapped(|ui| {
        for (m, n, tip) in [
            (WorldColor::Class, "Render class", "opaque, blend, multi-layer, alpha-tested, decal ..."),
            (WorldColor::Tech, "Shader technique", "one colour per techset"),
            (WorldColor::Flags, "Surface flags", "the flag word of each surface"),
            (WorldColor::Mover, "Static / mover", "brush-model movers in red"),
        ] {
            ui.selectable_value(&mut st.world_color, m, n).on_hover_text(tip);
        }
    });
    heading(ui, "Render classes");
    let mut counts = vec![0usize; WORLD_CLASSES.len()];
    for (si, s) in sc.surfs.iter().enumerate() {
        counts[s.cls] += sc.groups.surfaces[si].tris;
    }
    let mut ch = false;
    for (i, (n, c)) in WORLD_CLASSES.iter().enumerate() {
        if counts[i] == 0 {
            continue;
        }
        ui.horizontal(|ui| {
            swatch(ui, *c);
            if let Some(v) = st.world_cls_vis.get_mut(i) {
                ch |= ui.checkbox(&mut v.1, format!("{}  ({} tris)", world_label(n).0, thousands(counts[i]))).on_hover_text(world_label(n).1).changed();
            }
        });
    }
    heading(ui, &format!("Shader techniques ({})", sc.groups.techsets.len()));
    let mut tt = vec![0usize; sc.groups.techsets.len()];
    for s in &sc.groups.surfaces {
        if s.tech < tt.len() {
            tt[s.tech] += s.tris;
        }
    }
    ui.horizontal(|ui| {
        if ui.small_button("All on").clicked() {
            st.world_tech_vis.iter_mut().for_each(|v| *v = true);
            ch = true;
        }
        if ui.small_button("All off").clicked() {
            st.world_tech_vis.iter_mut().for_each(|v| *v = false);
            ch = true;
        }
    });
    for (i, n) in sc.groups.techsets.iter().enumerate() {
        ui.horizontal(|ui| {
            swatch(ui, hue(i));
            if let Some(v) = st.world_tech_vis.get_mut(i) {
                ch |= ui.checkbox(v, format!("{}  ({})", n.trim_start_matches("techset_"), thousands(tt[i]))).changed();
            }
        });
    }
    if ch {
        st.touch();
    }
}

fn tab_models(ui: &mut egui::Ui, st: &mut State, sc: &Scene, out: &mut UiOut) {
    hint(ui, "Click a name to tint every instance red in the view. Tick Drop to remove a model entirely from the budget.");
    ui.horizontal(|ui| {
        if ui.button("Export keep list (JSON)").on_hover_text("Writes keep_list.json into this map's cache folder").clicked() {
            out.export_keep = true;
        }
        if st.tint_model.is_some() && ui.button("Clear tint").clicked() {
            st.tint_model = None;
            st.touch();
        }
    });
    if !st.message.is_empty() {
        hint(ui, &st.message);
    }
    ui.horizontal(|ui| {
        ui.label(RichText::new(format!("{} models", thousands(sc.models.len()))).color(MUTED));
        ui.label(RichText::new("showing").color(MUTED));
        for n in [60usize, 120, 300, 1000] {
            ui.selectable_value(&mut st.models_limit, n, n.to_string());
        }
    });
    egui::Grid::new("models").striped(true).num_columns(6).spacing([10.0, 3.0]).show(ui, |ui| {
        for h in ["model", "src", "kept", "of", "tris", "drop"] {
            ui.label(RichText::new(h).color(MUTED));
        }
        ui.end_row();
        for (mi, m) in sc.file.models.iter().enumerate().take(st.models_limit) {
            let sel = st.tint_model == Some(mi);
            let name = if m.name.len() > 34 { format!("{}...", &m.name[..34]) } else { m.name.clone() };
            if ui.selectable_label(sel, RichText::new(name).size(11.5)).on_hover_text(&m.name).clicked() {
                st.tint_model = if sel { None } else { Some(mi) };
                st.touch();
            }
            ui.label(m.source.chars().next().map(|c| c.to_string()).unwrap_or_default());
            ui.label(thousands(sc.kept.get(mi).copied().unwrap_or(0)));
            ui.label(thousands(m.count));
            ui.label(thousands(m.tris_low as usize));
            let mut dropped = st.drop.contains(&mi);
            if ui.checkbox(&mut dropped, "").changed() {
                if dropped {
                    st.hide(Hidden::Model(mi), format!("all {}", m.name));
                } else if let Some(p) = st.hidden.iter().position(|h| h.kind == Hidden::Model(mi)) {
                    st.unhide(p);
                } else {
                    st.drop.remove(&mi);
                    st.touch();
                }
            }
            ui.end_row();
        }
    });
}

fn tab_vehicles(ui: &mut egui::Ui, st: &mut State, sc: &Scene) {
    hint(ui, "Decoded vehicle assemblies. Press show on a part to float it in the view and fly the camera to it.");
    if sc.assemblies.is_empty() {
        ui.label("No vehicle assemblies on this map.");
        return;
    }
    if st.bay.is_some() && ui.button("Hide the shown part").clicked() {
        st.bay = None;
        st.touch();
    }
    for a in &sc.assemblies {
        let name = a.name.replace("veh_t9_", "").replace("_assembly", "");
        egui::CollapsingHeader::new(RichText::new(format!("{name}  ({} parts)", a.parts.len())).strong()).default_open(false).show(ui, |ui| {
            hint(ui, &format!("{} materials, {} entities on this map", a.materials.len(), a.entities.len()));
            egui::Grid::new(format!("asm{}", a.name)).striped(true).spacing([10.0, 3.0]).show(ui, |ui| {
                for h in ["part", "model", "variant", "entities", ""] {
                    ui.label(RichText::new(h).color(MUTED));
                }
                ui.end_row();
                for p in &a.parts {
                    ui.label(p.index.to_string());
                    ui.label(RichText::new(p.model_a.clone().unwrap_or_default()).size(11.0));
                    ui.label(if p.paint_variants.is_empty() { "-".to_string() } else { p.paint_variants.join("/") });
                    ui.label(a.entities.iter().filter(|e| e.part == p.index).map(|e| e.preset.clone()).collect::<Vec<_>>().join(", "));
                    if let Some(n) = &p.model_a {
                        if sc.bay.contains_key(n) && ui.small_button("show").clicked() {
                            let (_, r, zmin) = sc.bay[n];
                            st.bay = Some(n.clone());
                            st.follow = false;
                            let c = glam::Vec3::new(0.0, -4200.0, -zmin + 10.0 + r * 0.5);
                            st.goto = Some((c + glam::Vec3::new(r * 1.6, -r * 1.6, r * 0.9), c));
                            st.touch();
                        }
                    }
                    ui.end_row();
                }
            });
            if !a.materials.is_empty() {
                ui.collapsing(format!("Material list ({})", a.materials.len()), |ui| {
                    for m in &a.materials {
                        ui.label(RichText::new(m.replace("mc/mtl_", "")).size(11.0));
                    }
                });
            }
        });
    }
}

fn tab_settings(ui: &mut egui::Ui, st: &mut State, sc: &Scene, info: &Info, out: &mut UiOut) {
    heading(ui, "Camera");
    ui.checkbox(&mut st.follow, "Follow the live game camera");
    hint(ui, &info.follow_text);
    ui.horizontal(|ui| {
        ui.label("Eye offset");
        ui.add(egui::Slider::new(&mut st.eye_offset, -100.0..=100.0)).on_hover_text("Raise or lower the followed camera");
    });
    heading(ui, "Xbox controller");
    ui.checkbox(&mut st.pad_on, "Fly the free camera with a controller").on_hover_text(PAD_HELP);
    hint(ui, &info.pad_text);
    if st.pad_on {
        ui.horizontal(|ui| {
            ui.label("Look speed");
            ui.add(egui::Slider::new(&mut st.pad_look, 0.5..=8.0)).on_hover_text("How fast the right stick turns the view");
        });
        ui.checkbox(&mut st.pad_invert, "Invert look up / down");
        hint(ui, PAD_HELP);
    }
    heading(ui, "Selection");
    ui.horizontal(|ui| {
        ui.label("Selected things are marked with");
        egui::ComboBox::from_id_salt("selstyle").selected_text(if st.sel_style == 1 { "Outline" } else { "Highlight" }).show_ui(ui, |ui| {
            ui.selectable_value(&mut st.sel_style, 0, "Highlight").on_hover_text("The whole thing is painted over in yellow (light blue under the cursor)");
            ui.selectable_value(&mut st.sel_style, 1, "Outline").on_hover_text("A line is drawn around it; the thing itself keeps its own colours");
        });
    });
    hint(ui, "Highlight paints the selected model or surface over; Outline draws a line around it and leaves it as it is.");
    heading(ui, "Window");
    if ui.checkbox(&mut st.on_top, "Always on top (never takes focus)").changed() {
        out.toggle_top = true;
    }
    hint(ui, "Cold War must be Windowed or Borderless: no normal window can sit above an exclusive-fullscreen game.");
    heading(ui, "Speed");
    ui.label(format!("{:.0} fps  \u{00b7}  frame {:.1} ms  \u{00b7}  CPU {:.1} ms (culling {:.2} ms)", info.fps, info.frame_ms, info.cpu_ms, info.cull_ms));
    ui.label(format!("{:.2}M triangles  \u{00b7}  {} draw calls", info.tris as f32 / 1e6, info.draws));
    hint(ui, &format!("Drawing on: {}", info.gpu));
    ui.horizontal(|ui| {
        ui.label("Max frame rate");
        egui::ComboBox::from_id_salt("fps").selected_text(if st.fps_cap == 0 { "unlimited".to_string() } else { st.fps_cap.to_string() }).show_ui(ui, |ui| {
            for v in [0u32, 144, 90, 60, 45, 30, 20, 15] {
                ui.selectable_value(&mut st.fps_cap, v, if v == 0 { "unlimited".to_string() } else { v.to_string() });
            }
        });
    });
    let mut d0 = st.d0;
    if ui.add(egui::Slider::new(&mut d0, 200.0..=12000.0).logarithmic(true).text("full detail within")).on_hover_text("Distance up to which models draw at full detail ([ and ] keys)").changed() {
        st.d1 = st.d1 / st.d0 * d0;
        st.d0 = d0;
    }
    ui.add(egui::Slider::new(&mut st.draw_dist, 5000.0..=140000.0).logarithmic(true).text("draw distance")).on_hover_text("Nothing beyond this is drawn (- and = keys)");
    hint(ui, "Heavy models draw as distance tiers (full, about 12%, bare blob) and are culled per instance. The picture only redraws when something changes.");
    heading(ui, "Map cache");
    hint(ui, &format!("{} on disk in {}", fmt_bytes(info.cache_bytes), info.cache_path));
    hint(ui, "Keep it and this map opens instantly next time. Clearing deletes everything cached for this map and closes the viewer.");
    ui.horizontal(|ui| {
        let armed = st.clear_armed.map(|t| t.elapsed().as_secs() < 6).unwrap_or(false);
        if ui.add(egui::Button::new(if armed { "Click again to delete" } else { "Clear this map's cache" }).fill(if armed { Color32::from_rgb(139, 43, 38) } else { Color32::from_gray(50) })).clicked() {
            if armed {
                out.clear_cache = true;
            } else {
                st.clear_armed = Some(std::time::Instant::now());
            }
        }
        if ui.button("Open map launcher").on_hover_text("The page that lists, prepares and clears maps").clicked() {
            out.open_launcher = true;
        }
        if ui.button("Web viewer").on_hover_text("Open this map in the browser viewer").clicked() {
            out.open_web = true;
        }
    });
    let _ = sc;
}

// ------------------------------------------------------------------ inspector (right)
pub fn inspector(ctx: &egui::Context, st: &mut State, sc: &Scene, apply: &mut Vec<Action>) {
    if st.selected.is_none() && st.hidden.is_empty() && st.picks.is_empty() {
        return;
    }
    egui::SidePanel::right("inspector").resizable(true).default_width(310.0).width_range(240.0..=480.0).show(ctx, |ui| {
        egui::ScrollArea::vertical().auto_shrink([false, false]).show(ui, |ui| {
            ui.add_space(4.0);
            if let Some(c) = st.selected.clone() {
                ui.horizontal(|ui| {
                    ui.label(RichText::new(&c.title).strong().size(14.5));
                    ui.with_layout(egui::Layout::right_to_left(egui::Align::Center), |ui| {
                        if ui.button("\u{2715}").on_hover_text("Close").clicked() {
                            st.selected = None;
                            st.cands.clear();
                        }
                    });
                });
                ui.add_space(2.0);
                egui::Grid::new("selrows").num_columns(2).striped(true).spacing([10.0, 3.0]).show(ui, |ui| {
                    for (k, v) in &c.rows {
                        ui.label(RichText::new(k).color(MUTED).size(12.0));
                        ui.label(RichText::new(v).size(12.0));
                        ui.end_row();
                    }
                });
                if !c.notes.is_empty() {
                    egui::CollapsingHeader::new(format!("Material settings ({})", c.notes.len())).show(ui, |ui| {
                        for n in &c.notes {
                            ui.label(RichText::new(n).size(11.0));
                        }
                    });
                }
                ui.add_space(4.0);
                ui.horizontal_wrapped(|ui| {
                    for (label, a) in &c.actions {
                        if ui.button(label).clicked() {
                            apply.push(a.clone());
                        }
                    }
                });
                if let (true, Highlight::Instance { model, .. }) = (st.mat_ui, c.highlight.clone()) {
                    materials_block(ui, st, model);
                }
                if st.cands.len() > 1 {
                    ui.add_space(6.0);
                    ui.label(RichText::new("Also under the cursor, nearest first (click the same spot again to step through)").color(MUTED).size(11.5));
                    let list = st.cands.clone();
                    for (i, k) in list.iter().enumerate() {
                        if ui.selectable_label(k.key == c.key, format!("{}   {:.1} m", k.title, k.dist * 0.0254)).clicked() {
                            st.selected = Some(list[i].clone());
                        }
                    }
                }
            }
            if !st.hidden.is_empty() {
                ui.add_space(8.0);
                ui.separator();
                let mut unhide: Option<usize> = None;
                let mut all = false;
                ui.horizontal(|ui| {
                    ui.label(RichText::new(format!("Hidden ({})", st.hidden.len())).strong());
                    if ui.small_button("Show all").clicked() {
                        all = true;
                    }
                });
                for (i, h) in st.hidden.iter().enumerate() {
                    ui.horizontal(|ui| {
                        if ui.small_button("Show").clicked() {
                            unhide = Some(i);
                        }
                        ui.label(RichText::new(&h.label).size(12.0));
                    });
                }
                if all {
                    while !st.hidden.is_empty() {
                        st.unhide(st.hidden.len() - 1);
                    }
                } else if let Some(i) = unhide {
                    st.unhide(i);
                }
            }
            if !st.picks.is_empty() {
                removal_list(ui, st, sc, apply);
            }
        });
    });
}

/// Collision picks (2026-12-04): the pieces / clip brushes put on the removal list (red in the view), to save or copy for removal.
fn removal_list(ui: &mut egui::Ui, st: &mut State, sc: &Scene, apply: &mut Vec<Action>) {
    ui.add_space(8.0);
    ui.separator();
    ui.label(RichText::new(format!("Removal list ({})", st.picks.len())).strong().size(13.5));
    ui.label(RichText::new("Magenta in the view. Click a collision piece (it turns white), then X (or the button) adds or removes it. Save the list for Claude, or copy it and paste it into the chat.").color(MUTED).size(11.5));
    let armed_id = egui::Id::new("picks_clear_armed");
    let armed = ui.data(|d| d.get_temp::<bool>(armed_id).unwrap_or(false));
    ui.horizontal_wrapped(|ui| {
        if ui.button("Save for Claude").on_hover_text("Writes picks\\collision_picks.json beside this map's viewer files (and a numbered copy)").clicked() {
            st.message = match crate::picks::save(sc, &st.picks) {
                Ok(p) => format!("Saved {} picks to {}", st.picks.len(), p.display()),
                Err(e) => format!("Could not save the removal list: {e}"),
            };
        }
        if ui.button("Copy all").on_hover_text("The whole list as text, to paste into the chat").clicked() {
            apply.push(Action::CopyText(serde_json::to_string_pretty(&crate::picks::list_json(sc, &st.picks)).unwrap_or_default()));
        }
        if ui.button(if armed { "Click again to clear" } else { "Clear" }).clicked() {
            if armed {
                st.picks.clear();
                st.message = "Removal list cleared".into();
                ui.data_mut(|d| d.insert_temp(armed_id, false));
            } else {
                ui.data_mut(|d| d.insert_temp(armed_id, true));
            }
        }
    });
    if st.message.starts_with("Saved ") || st.message.starts_with("Could not save") || st.message.starts_with("Copied") {
        ui.label(RichText::new(&st.message).color(GREEN).size(11.5));
    }
    let mut remove: Option<usize> = None;
    let mut show: Option<usize> = None;
    for (k, (e, _)) in st.picks.iter().enumerate() {
        ui.horizontal(|ui| {
            if ui.small_button("\u{2715}").on_hover_text("Take off the list").clicked() {
                remove = Some(k);
            }
            if ui.selectable_label(false, RichText::new(crate::picks::label(sc, *e)).size(11.5)).on_hover_text("Show its details").clicked() {
                show = Some(k);
            }
        });
    }
    if let Some(k) = remove {
        st.picks.remove(k);
    }
    if let Some(k) = show {
        let (e, hit) = st.picks[k];
        st.selected = Some(Candidate {
            key: format!("bo3e{e}"),
            title: format!("[on removal list] {}", crate::picks::label(sc, e)),
            rows: crate::picks::rows(sc, e, hit),
            notes: vec![],
            actions: vec![("Take off removal list  (X)".into(), Action::PickToggle(e, hit)), ("Copy details".into(), Action::CopyText(crate::picks::detail_text(sc, e, hit)))],
            highlight: Highlight::Bo3 { elem: e, hit },
            dist: 0.0,
            prio: 1,
        });
        st.cands.clear();
    }
}

/// "Show materials" in the click box of a model: what is shown, what is missing and why, and what is kept on disk.
fn materials_block(ui: &mut egui::Ui, st: &mut State, model: usize) {
    ui.add_space(8.0);
    ui.separator();
    ui.label(RichText::new("Materials").strong().size(13.0));
    let on = st.mat_on.contains(&model);
    let loading = st.mat_loading.filter(|(m, _)| *m == model).map(|(_, t)| t.elapsed().as_secs_f32());
    if let Some(info) = st.mat_ready.get(&model).cloned() {
        if on {
            ui.label(RichText::new("Shown with its colour pictures.").color(GREEN).strong().size(12.5));
        }
        if info.stand_in {
            ui.label(RichText::new("TEST DATA: made from an exported model, not read from the game.").color(AMBER).strong().size(12.0));
        }
        ui.label(RichText::new(format!("{} surfaces, {} pictures (longest side at most 512), {:.1} MB on the graphics card; {}.", info.surfaces, info.pictures.len(), info.gpu_bytes as f32 / 1048576.0,
            if info.from_disk { "from the copy kept with this map" } else { "read from the game just now" })).color(MUTED).size(11.5));
        if !info.without_picture.is_empty() {
            ui.label(RichText::new(format!("{} of {} surfaces have NO colour picture in the game's data and are drawn grey: {}", info.without_picture.len(), info.surfaces, info.without_picture.join(", "))).color(AMBER).size(12.0));
        }
        if info.lod_fallback {
            ui.label(RichText::new(format!("A lower detail level is shown (level {} of {}): the most detailed one could not be read from the game.", info.lod, info.lod_count)).color(AMBER).size(12.0));
        }
        if ui.button(if on { "Hide materials" } else { "Show materials" }).clicked() {
            if on {
                st.mat_on.remove(&model);
            } else {
                st.mat_on.insert(model);
            }
        }
        egui::CollapsingHeader::new(format!("Pictures ({})", info.pictures.len())).id_salt(("matpics", model)).show(ui, |ui| {
            for (name, w, h) in &info.pictures {
                ui.label(RichText::new(format!("{name}   {w} x {h}")).size(11.0));
            }
            for (material, image) in &info.materials {
                ui.label(RichText::new(format!("{material}  ->  {}", if image.is_empty() { "(no colour picture)" } else { image })).color(MUTED).size(11.0));
            }
        });
    } else if let Some(secs) = loading {
        ui.horizontal(|ui| {
            ui.spinner();
            ui.label(format!("Reading this model's materials from the game... {secs:.0} s"));
        });
        hint(ui, "The first read of a model starts Greyhound in the background and can take a little while. Nothing is exported.");
    } else if st.mat_queue.contains(&model) {
        ui.horizontal(|ui| {
            ui.spinner();
            ui.label("Waiting for the model before it...");
        });
    } else {
        if let Some(e) = st.mat_failed.get(&model) {
            ui.label(RichText::new(format!("NOT SHOWN: {e}")).color(RED).strong().size(12.5));
        }
        if ui.button("Show materials").on_hover_text("Draw every placement of this model with its colour pictures").clicked() {
            st.mat_on.insert(model);
            st.mat_queue.push(model);
        }
        hint(ui, "Draws this model with its colour pictures. They are read from the running game the first time (Cold War must be on this map); after that the small copy kept with this map is used.");
    }
    hint(ui, "Colour pictures only for now: tints, vertex colours, normal maps and other material settings are not applied, so a material can look lighter or greyer than in the game.");
    let kept = st.mat_kept.lock().ok().and_then(|g| *g);
    ui.horizontal_wrapped(|ui| {
        if !st.mat_on.is_empty() && ui.small_button(format!("Hide all materials ({})", st.mat_on.len())).clicked() {
            st.mat_on.clear();
        }
        if let Some((files, bytes)) = kept.filter(|k| k.0 > 0) {
            ui.label(RichText::new(format!("Kept with this map: {files} models, {:.1} MB", bytes as f32 / 1048576.0)).color(MUTED).size(11.5));
            if ui.small_button("Clear").on_hover_text("Delete the material previews kept for this map. A model's pictures are read from the game again when you ask for them.").clicked() {
                st.mat_clear_req = true;
            }
        }
    });
}

// ------------------------------------------------------------------ help
pub fn help_window(ctx: &egui::Context, st: &mut State) {
    if !st.help {
        return;
    }
    let mut open = true;
    egui::Window::new("Controls").open(&mut open).collapsible(false).resizable(false).anchor(egui::Align2::CENTER_CENTER, [0.0, 0.0]).show(ctx, |ui| {
        egui::Grid::new("help").num_columns(2).spacing([20.0, 5.0]).show(ui, |ui| {
            for (k, v) in [
                ("Left click", "select what is under the cursor (info on the right); click the same spot again for the next thing behind it"),
                ("Hover", "a blue outline and a tip show what a click would select, with its distance"),
                ("Right-drag", "look around (free camera)"),
                ("W A S D  Q E", "move, down / up (free camera); Shift = fast"),
                ("Mouse wheel", "free camera speed"),
                ("F", "follow the game camera / free camera"),
                ("M", "show or hide the menu"),
                ("R", "ruler: click two points to measure"),
                ("Backspace", "back to the previous camera position (the < > buttons go back and forward)"),
                ("Ctrl+Z  Ctrl+Y", "undo / redo the last hide, drop or show"),
                ("F12", "save a screenshot (PNG) into the screenshots folder"),
                ("1  2  3  4  5", "models, terrain, world, splines, foliage"),
                ("B", "always on top on / off"),
                ("[  ]", "less / more full-detail distance"),
                ("-  =", "shorter / longer draw distance"),
                ("Esc", "quit"),
                ("Xbox controller", PAD_HELP),
                ("Ctrl+Shift + F M 1-5 B Q", "the same keys while the game has focus"),
            ] {
                ui.label(RichText::new(k).strong());
                ui.label(v);
                ui.end_row();
            }
        });
        ui.add_space(6.0);
        hint(ui, "When always-on-top is on, this window never takes focus, so plain keys only work if you click it first; the Ctrl+Shift keys always work.");
    });
    if !open {
        st.help = false;
    }
}
