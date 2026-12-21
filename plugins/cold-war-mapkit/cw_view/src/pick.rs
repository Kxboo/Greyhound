//! Picking = "what you see is what you get".
//!
//! The ray is tested against exactly the triangles that were drawn in the last frame (the detail level that was on
//! screen, the instances that were visible), with the camera of that frame, and the nearest hit wins. Wire / translucent
//! layers (collision, brush hulls, entity boxes) and point layers only count if they are in front of the nearest
//! opaque surface, because that is when you can see them.
use crate::scene::*;
use crate::state::*;
use glam::{Mat4, Quat, Vec3, Vec4};

pub struct Ray {
    pub o: Vec3,
    pub d: Vec3,
}

pub fn make_ray(vp: Mat4, nx: f32, ny: f32) -> Ray {
    let inv = vp.inverse();
    let un = |z: f32| {
        let p = inv * Vec4::new(nx, ny, z, 1.0);
        Vec3::new(p.x, p.y, p.z) / p.w
    };
    let (a, b) = (un(1.0), un(0.001)); // reverse-Z: 1 is the near plane
    Ray { o: a, d: (b - a).normalize() }
}

fn sphere_t(r: &Ray, c: Vec3, rad: f32) -> Option<f32> {
    let oc = c - r.o;
    let t = oc.dot(r.d);
    let d2 = oc.length_squared() - t * t;
    if d2 > rad * rad {
        return None;
    }
    let h = (rad * rad - d2).sqrt();
    let t0 = t - h;
    if t + h < 0.0 {
        return None;
    }
    Some(t0.max(0.0))
}

fn tri_t(o: Vec3, d: Vec3, a: Vec3, b: Vec3, c: Vec3) -> Option<f32> {
    let (e1, e2) = (b - a, c - a);
    let p = d.cross(e2);
    let det = e1.dot(p);
    if det.abs() < 1e-12 {
        return None;
    }
    let inv = 1.0 / det;
    let t0 = o - a;
    let u = t0.dot(p) * inv;
    if !(0.0..=1.0).contains(&u) {
        return None;
    }
    let q = t0.cross(e1);
    let v = d.dot(q) * inv;
    if v < 0.0 || u + v > 1.0 {
        return None;
    }
    let t = e2.dot(q) * inv;
    if t > 1e-4 {
        Some(t)
    } else {
        None
    }
}

/// Nearest hit of a ray (in the mesh's own space) with the triangles of a drawn mesh record.
fn rec_t(sc: &Scene, rec: &MeshRec, o: Vec3, d: Vec3) -> Option<f32> {
    let mut best: Option<f32> = None;
    let first = rec.first_index as usize;
    let end = (first + rec.index_count as usize).min(sc.idx_cpu.len());
    let base = rec.base_vertex as usize;
    let mut i = first;
    while i + 3 <= end {
        let v = |k: usize| Vec3::from(sc.vpos_cpu[base + sc.idx_cpu[k] as usize]);
        if let Some(t) = tri_t(o, d, v(i), v(i + 1), v(i + 2)) {
            if best.map(|b| t < b).unwrap_or(true) {
                best = Some(t);
            }
        }
        i += 3;
    }
    best
}

/// Like rec_t, and also which triangle of the record was hit (0-based within the record).
fn rec_hit(sc: &Scene, rec: &MeshRec, o: Vec3, d: Vec3) -> Option<(f32, u32)> {
    let mut best: Option<(f32, u32)> = None;
    let first = rec.first_index as usize;
    let end = (first + rec.index_count as usize).min(sc.idx_cpu.len());
    let base = rec.base_vertex as usize;
    let mut i = first;
    while i + 3 <= end {
        let v = |k: usize| Vec3::from(sc.vpos_cpu[base + sc.idx_cpu[k] as usize]);
        if let Some(t) = tri_t(o, d, v(i), v(i + 1), v(i + 2)) {
            if best.map(|b| t < b.0).unwrap_or(true) {
                best = Some((t, ((i - first) / 3) as u32));
            }
        }
        i += 3;
    }
    best
}

fn tris_t(vpos: &[[f32; 3]], idx: &[u32], base: usize, o: Vec3, d: Vec3) -> Option<f32> {
    let mut best: Option<f32> = None;
    for t in idx.chunks_exact(3) {
        let v = |k: usize| Vec3::from(vpos[base + t[k] as usize]);
        if let Some(h) = tri_t(o, d, v(0), v(1), v(2)) {
            if best.map(|b| h < b).unwrap_or(true) {
                best = Some(h);
            }
        }
    }
    best
}

fn box_t(r: &Ray, mn: [f32; 3], mx: [f32; 3]) -> Option<f32> {
    let (mut t0, mut t1) = (0.0f32, f32::MAX);
    for k in 0..3 {
        let (o, d) = (r.o[k], r.d[k]);
        if d.abs() < 1e-9 {
            if o < mn[k] || o > mx[k] {
                return None;
            }
        } else {
            let (a, b) = ((mn[k] - o) / d, (mx[k] - o) / d);
            t0 = t0.max(a.min(b));
            t1 = t1.min(a.max(b));
            if t0 > t1 {
                return None;
            }
        }
    }
    Some(t0)
}

fn fmt3(v: [f32; 3]) -> String {
    format!("{:.1}, {:.1}, {:.1}", v[0], v[1], v[2])
}

fn num(v: f32) -> String {
    if v.fract() == 0.0 && v.abs() < 1e9 {
        format!("{}", v as i64)
    } else {
        format!("{:.3}", v)
    }
}

pub struct PickInput<'a> {
    pub scene: &'a Scene,
    pub st: &'a State,
    pub frame: &'a Frame, // the last frame that was drawn
    pub vp: Mat4,         // camera of that frame
    pub cam: Vec3,
    pub ndc: (f32, f32),
    pub px: (f32, f32),   // cursor in pixels inside the 3D viewport
    pub size: (f32, f32), // viewport size in pixels
}

fn model_candidate(sc: &Scene, st: &State, mi: usize, g: usize, tier: usize, t: f32) -> Candidate {
    let meta = &sc.file.models[mi];
    let o = g * 8;
    let (p, q, s) = (Vec3::new(sc.inst_src[o], sc.inst_src[o + 1], sc.inst_src[o + 2]), Quat::from_xyzw(sc.inst_src[o + 3], sc.inst_src[o + 4], sc.inst_src[o + 5], sc.inst_src[o + 6]).normalize(), sc.inst_src[o + 7].abs().max(1e-6));
    let i = g - meta.offset;
    let (yaw, pitch, roll) = q.to_euler(glam::EulerRot::ZYX);
    Candidate {
        key: format!("m{g}"),
        title: meta.name.clone(),
        rows: vec![
            ("type".into(), "model instance".into()),
            ("class".into(), CLASS_INFO[sc.models[mi].cls].0.to_string()),
            ("source".into(), meta.source.clone()),
            ("instance".into(), format!("{} of {}", i + 1, meta.count)),
            ("position".into(), fmt3([p.x, p.y, p.z])),
            ("yaw / pitch / roll".into(), format!("{:.1} / {:.1} / {:.1}", yaw.to_degrees(), pitch.to_degrees(), roll.to_degrees())),
            ("Radiant origin".into(), format!("{:.2} {:.2} {:.2}", p.x, p.y, p.z)),
            ("Radiant angles (pitch yaw roll)".into(), format!("{:.2} {:.2} {:.2}", pitch.to_degrees(), yaw.to_degrees(), roll.to_degrees())),
            ("scale".into(), format!("{:.3}", s)),
            ("triangles, most detailed LOD (game LOD0)".into(), meta.tris_low.to_string()),
            ("triangles, simplest LOD".into(), meta.tris0.to_string()),
            ("LODs".into(), meta.lods.to_string()),
            ("draw surfaces".into(), meta.surfaces.to_string()),
            ("drawn as".into(), ["full detail", "reduced detail", "distance blob"][tier.min(2)].into()),
        ],
        notes: match sc.ph_role.get(g).copied().filter(|r| *r != u32::MAX && !sc.placeholders.is_empty()) {
            Some(role) => {
                let p = &sc.placeholders[(role >> 1) as usize];
                if role & 1 == 1 {
                    vec![format!("Stand-in model: the game links it to {} placements (its streaming cell). Drawn only when the camera is farther than {:.0} m; closer in, those real placements are shown instead.", p.children, ph_switch(p, st.ph_scale) * 0.0254)]
                } else {
                    vec![format!("Part of the stand-in {} ({} placements). Shown when the camera is closer than {:.0} m; farther out the stand-in replaces them.", sc.file.models[p.mi].name, p.children, ph_switch(p, st.ph_scale) * 0.0254)]
                }
            }
            None => vec![],
        },
        actions: vec![
            ("Hide this one".into(), Action::HideInstance(g)),
            (format!("Hide all {} of this model", meta.count), Action::HideModel(mi)),
            (if st.tint_model == Some(mi) { "Remove red tint".into() } else { "Tint model red".into() }, Action::Tint(mi)),
            ("Export with Greyhound (LODs + materials)".into(), Action::ExportModel(mi)),
        ],
        highlight: Highlight::Instance { model: mi, inst: g },
        dist: t,
        prio: 0,
    }
}

fn surface_candidate(sc: &Scene, si: usize, t: f32) -> Candidate {
    let gs = &sc.groups.surfaces[si];
    let mat = sc.groups.materials.get(gs.mat);
    let same = sc.groups.surfaces.iter().filter(|x| x.mat == gs.mat).count();
    let mut notes = Vec::new();
    if let Some(ms) = sc.mat_settings.get(&gs.mat) {
        let mut keys: Vec<_> = ms.settings.keys().collect();
        keys.sort();
        for k in keys {
            let v = &ms.settings[k];
            notes.push(format!("{}: {}", k, v.value.iter().map(|x| num(*x)).collect::<Vec<_>>().join(", ")));
        }
    }
    Candidate {
        key: format!("w{si}"),
        title: format!("World surface #{si}"),
        rows: vec![
            ("type".into(), if gs.mover { "brush-model surface (mover)".into() } else { "static world surface".into() }),
            ("render class".into(), gs.cls.clone()),
            ("material".into(), mat.map(|m| m.name.clone()).unwrap_or_default()),
            ("techset".into(), mat.and_then(|m| m.techset.clone()).unwrap_or_default()),
            ("flags".into(), format!("0x{:x}", gs.flags)),
            ("triangles".into(), gs.tris.to_string()),
            ("brush-model group".into(), if gs.grp < 0 { "none".into() } else { gs.grp.to_string() }),
            ("sub".into(), gs.sub.to_string()),
            ("texture inputs".into(), format!("{} (images are not loaded here)", mat.map(|m| m.semantics.join(", ")).unwrap_or_default())),
            ("other surfaces, same material".into(), (same.saturating_sub(1)).to_string()),
        ],
        notes,
        actions: vec![("Hide this surface".into(), Action::HideSurface(si)), (format!("Hide all with this material ({})", same), Action::HideMaterial(gs.mat))],
        highlight: Highlight::Surface(si),
        dist: t,
        prio: 0,
    }
}

pub fn pick(inp: &PickInput) -> Vec<Candidate> {
    let (sc, st, fr) = (inp.scene, inp.st, inp.frame);
    let ray = make_ray(inp.vp, inp.ndc.0, inp.ndc.1);
    let mut opaque: Vec<Candidate> = Vec::new();

    // ---- everything opaque that was drawn: models, world surfaces, splines, terrain ----
    let mut model_hits: Vec<(f32, usize, usize)> = Vec::new(); // (sphere entry, draw index, instance k)
    for (di, ((rec, s, _e), src)) in fr.solid.iter().zip(fr.src.iter()).enumerate() {
        match src {
            DrawSrc::Model { mi, tier, gids } => {
                let rad0 = sc.models[*mi].tier_radius[*tier];
                for (k, _) in gids.iter().enumerate() {
                    let inst = &fr.inst[*s as usize + k];
                    let c = Vec3::from(inst.pos);
                    if let Some(t) = sphere_t(&ray, c, rad0 * inst.scale.abs().max(1e-3)) {
                        model_hits.push((t, di, k));
                    }
                }
            }
            DrawSrc::Surface(si) => {
                let sf = &sc.surfs[*si];
                if sphere_t(&ray, sf.center, sf.radius).is_some() {
                    if let Some(t) = rec_t(sc, rec, ray.o, ray.d) {
                        opaque.push(surface_candidate(sc, *si, t));
                    }
                }
            }
            DrawSrc::Terrain => {
                if let Some(t) = rec_t(sc, rec, ray.o, ray.d) {
                    opaque.push(Candidate {
                        key: "terrain".into(),
                        title: "Terrain".into(),
                        rows: vec![("type".into(), "terrain placeholder surface".into()), ("note".into(), "render heightfield stand-in; the real terrain is built separately".into())],
                        notes: vec![],
                        actions: vec![("Hide terrain".into(), Action::HideLayer("terrain".to_string()))],
                        highlight: Highlight::None,
                        dist: t,
                        prio: 0,
                    });
                }
            }
            DrawSrc::Spline(ci) => {
                let hit = if *ci == usize::MAX {
                    rec_t(sc, rec, ray.o, ray.d)
                } else {
                    let b = sc.spline_chunks[*ci].2;
                    let c = Vec3::new((b[0] + b[3]) * 0.5, (b[1] + b[4]) * 0.5, (b[2] + b[5]) * 0.5);
                    let rad = Vec3::new(b[3] - b[0], b[4] - b[1], b[5] - b[2]).length() * 0.5;
                    if sphere_t(&ray, c, rad).is_some() {
                        rec_t(sc, rec, ray.o, ray.d)
                    } else {
                        None
                    }
                };
                if let Some(t) = hit {
                    let name = sc.spline_names.get(*ci).cloned().unwrap_or_default();
                    opaque.push(Candidate {
                        key: format!("s{ci}"),
                        title: if name.is_empty() { format!("Spline #{}", ci.wrapping_add(1)) } else { format!("Spline: {name}") },
                        rows: vec![
                            ("type".into(), "baked spline geometry".into()),
                            ("source model".into(), name),
                            ("spline instance".into(), if *ci == usize::MAX { "?".into() } else { (ci + 1).to_string() }),
                            ("splines on this map".into(), sc.file.splines.to_string()),
                            ("note".into(), "hide the whole layer; splines are one merged mesh".into()),
                        ],
                        notes: vec![],
                        actions: vec![("Hide all splines".into(), Action::HideLayer("splines".to_string()))],
                        highlight: Highlight::None,
                        dist: t,
                        prio: 0,
                    });
                }
            }
            DrawSrc::Bay => {}
        }
    }
    // placements: nearest sphere entry first; exact triangle test against the drawn detail level.
    // Keep testing until the next sphere starts beyond the nearest real hit, then a few more for the "behind" list.
    model_hits.sort_by(|a, b| a.0.partial_cmp(&b.0).unwrap());
    let mut best = f32::MAX;
    let mut extra = 0;
    for (entry, di, k) in model_hits {
        if entry > best {
            extra += 1;
            if extra > 12 {
                break;
            }
        }
        let (rec, s, _) = fr.solid[di];
        let DrawSrc::Model { mi, tier, gids } = &fr.src[di] else { continue };
        let inst = &fr.inst[s as usize + k];
        let (p, q, sc_) = (Vec3::from(inst.pos), Quat::from_xyzw(inst.quat[0], inst.quat[1], inst.quat[2], inst.quat[3]).normalize(), inst.scale.abs().max(1e-6));
        let inv = q.inverse();
        if let Some(t) = rec_t(sc, &rec, inv * (ray.o - p) / sc_, inv * ray.d / sc_) {
            best = best.min(t);
            opaque.push(model_candidate(sc, st, *mi, gids[k] as usize, *tier, t));
        }
    }
    let t_near = opaque.iter().map(|c| c.dist).fold(f32::MAX, f32::min);
    let visible = |t: f32| t <= t_near * 1.005 + 1.0;

    // ---- wire / translucent layers: only when they are in front of the nearest opaque surface ----
    let mut overlay: Vec<Candidate> = Vec::new();
    if st.collision {
        for (ci, c) in sc.coll_inst.chunks_exact(9).enumerate() {
            let slot = c[0] as usize;
            if slot >= sc.coll_tris.len() || st.hide_coll.contains(&ci) || sc.coll_lines[slot].is_none() {
                continue;
            }
            let p = Vec3::new(c[1], c[2], c[3]);
            let rad = sc.coll_radius[slot] * c[8].abs().max(1e-3);
            if (p - inp.cam).length() - rad > st.draw_dist.min(30000.0) || sphere_t(&ray, p, rad).is_none() {
                continue;
            }
            let (q, s) = (Quat::from_xyzw(c[4], c[5], c[6], c[7]).normalize(), c[8].abs().max(1e-6));
            let inv = q.inverse();
            let (cf, cn) = sc.coll_tris[slot];
            let cbase = sc.coll_lines[slot].map(|r| r.base_vertex as usize).unwrap_or(0);
            if let Some(t) = tris_t(&sc.vpos_cpu, &sc.coll_idx[cf..cf + cn], cbase, inv * (ray.o - p) / s, inv * ray.d / s) {
                let mdl = &sc.coll_models[slot];
                let nm = sc.coll_names.get(&mdl.model).cloned().unwrap_or_else(|| format!("collision model {}", mdl.model));
                overlay.push(Candidate {
                    key: format!("c{ci}"),
                    title: format!("Collision: {nm}"),
                    rows: vec![
                        ("type".into(), "collision mesh (candidate geometry)".into()),
                        ("model".into(), nm),
                        ("vertices".into(), mdl.nv.to_string()),
                        ("triangles".into(), (mdl.ni / 3).to_string()),
                        ("position".into(), fmt3([p.x, p.y, p.z])),
                        ("scale".into(), format!("{:.3}", s)),
                    ],
                    notes: vec![],
                    actions: vec![("Hide this one".into(), Action::HideCollision(ci))],
                    highlight: Highlight::Collision(ci),
                    dist: t,
                    prio: 1,
                });
            }
        }
    }
    for b in &sc.boxes {
        if !st.entity_classes.get(b.cls).map(|c| c.1).unwrap_or(false) || st.hide_ent.contains(&b.ent) {
            continue;
        }
        if let Some(t) = box_t(&ray, b.min, b.max) {
            let mut c = entity_candidate(sc, b.ent, t, Highlight::Box { min: b.min, max: b.max });
            c.prio = 1;
            overlay.push(c);
        }
    }
    let names = ["reference", "volumes", "triggers"];
    for k in 0..3 {
        if st.brushes[k] {
            if let Some(rec) = sc.brush_layers[k].fill {
                if let Some(t) = rec_t(sc, &rec, ray.o, ray.d) {
                    let bs = match k {
                        0 => &sc.brush_info.reference,
                        1 => &sc.brush_info.volumes,
                        _ => &sc.brush_info.triggers,
                    };
                    overlay.push(Candidate {
                        key: format!("br{k}"),
                        title: format!("Brush layer: {}", names[k]),
                        rows: vec![("type".into(), "brush geometry layer".into()), ("brushes".into(), bs.brushes.to_string()), ("drawn".into(), bs.drawn.to_string()), ("triangles".into(), bs.tris.to_string()), ("note".into(), "the layer is one merged mesh; hide it as a whole".into())],
                        notes: vec![],
                        actions: vec![("Hide this layer".into(), Action::HideLayer(["brush reference", "brush volumes", "brush triggers"][k].to_string()))],
                        highlight: Highlight::None,
                        dist: t,
                        prio: 1,
                    });
                }
            }
        }
    }
    // the Black Ops 3 collision we inject (bo3coll_*.bin): one merged mesh per layer
    let bo3 = [("triangles that block players", "bo3 players", "injected triangles whose contents stop players (solid, player clip, glass)"),
               ("other triangles", "bo3 other", "injected triangles that only stop bullets, missiles, AI, items or sight"),
               ("clip brushes", "bo3 brushes", "Treyarch-style clip brushes from the map's collision prefab"),
               ("PHANTOM SOLID (invisible wall)", "bo3 phantom", "a collision piece that is not one convex shape: the game makes its whole hull solid, so this space blocks players although no triangle is here")];
    for (i, (name, layer, what)) in bo3.iter().enumerate() {
        let k = 3 + i;
        if st.brushes[k] {
            if let Some(rec) = sc.brush_layers[k].fill {
                if let Some((t, tri)) = rec_hit(sc, &rec, ray.o, ray.d) {
                    let hit = ray.o + ray.d * t;
                    // 2026-12-04: the piece / brush that owns this triangle (bo3coll_elements), so it can be named, copied and listed
                    if let Some(e) = sc.bo3_elem_at(i, tri) {
                        let on_list = st.picks.iter().any(|(p, _)| *p == e);
                        let hit3 = [hit.x, hit.y, hit.z];
                        overlay.push(Candidate {
                            key: format!("bo3e{e}"),
                            title: format!("{}{}", if on_list { "[on removal list] " } else { "" }, crate::picks::label(sc, e)),
                            rows: crate::picks::rows(sc, e, hit3),
                            notes: vec![],
                            actions: vec![(if on_list { "Take off removal list  (X)".into() } else { "Add to removal list  (X)".into() }, Action::PickToggle(e, hit3)),
                                          ("Copy details".into(), Action::CopyText(crate::picks::detail_text(sc, e, hit3))),
                                          ("Hide this layer".into(), Action::HideLayer((*layer).to_string()))],
                            highlight: Highlight::Bo3 { elem: e, hit: hit3 },
                            dist: t,
                            prio: 1,
                        });
                        continue;
                    }
                    overlay.push(Candidate {
                        key: format!("br{k}"),
                        title: format!("Black Ops 3 collision: {name}"),
                        rows: vec![("type".into(), (*what).into()), ("triangles in layer".into(), (rec.index_count / 3).to_string()),
                                   ("hit at".into(), format!("x {:.1}  y {:.1}  z {:.1}", hit.x, hit.y, hit.z)),
                                   ("note".into(), "read from the installed compiled map; the layer is one merged mesh".into())],
                        notes: vec![],
                        actions: vec![("Hide this layer".into(), Action::HideLayer((*layer).to_string()))],
                        highlight: Highlight::None,
                        dist: t,
                        prio: 1,
                    });
                }
            }
        }
    }

    // ---- point layers (entities, markers, unexported): nearest on screen within a few pixels, and only if not hidden behind something ----
    let project = |p: Vec3| -> Option<(f32, f32, f32)> {
        let c = inp.vp * Vec4::new(p.x, p.y, p.z, 1.0);
        if c.w <= 0.0 {
            return None;
        }
        let (nx, ny) = (c.x / c.w, c.y / c.w);
        if !(-1.0..=1.0).contains(&nx) || !(-1.0..=1.0).contains(&ny) {
            return None;
        }
        Some(((nx * 0.5 + 0.5) * inp.size.0, (1.0 - (ny * 0.5 + 0.5)) * inp.size.1, (p - inp.cam).length()))
    };
    let mut pts: Vec<(f32, Candidate)> = Vec::new();
    let mut push = |p: [f32; 3], mk: &dyn Fn() -> Candidate| {
        if let Some((sx, sy, d)) = project(Vec3::from(p)) {
            let dd = ((sx - inp.px.0).powi(2) + (sy - inp.px.1).powi(2)).sqrt();
            if dd < 8.0 {
                let mut c = mk();
                c.dist = d;
                c.prio = if d <= t_near + 20.0 { 0 } else { 3 };
                pts.push((dd, c));
            }
        }
    };
    let box_ents: std::collections::HashSet<usize> = sc.boxes.iter().map(|b| b.ent).collect();
    for (ei, e) in sc.entities.iter().enumerate() {
        let ci = sc.entity_class[ei];
        if st.entity_classes.get(ci).map(|c| c.1).unwrap_or(false) && !st.hide_ent.contains(&ei) && !box_ents.contains(&ei) {
            push([e.x, e.y, e.z], &|| entity_candidate(sc, ei, 0.0, Highlight::Point([e.x, e.y, e.z])));
        }
    }
    let mnames = ["fx", "lights", "probes", "vehicles", "scenes"];
    for k in 0..5 {
        if st.markers[k] {
            for (i, p) in sc.markers[k].iter().enumerate() {
                let p = *p;
                push(p, &|| Candidate {
                    key: format!("mk{k}_{i}"),
                    title: format!("Marker: {}", mnames[k]),
                    rows: vec![("type".into(), "marker point".into()), ("layer".into(), mnames[k].into()), ("index".into(), i.to_string()), ("position".into(), fmt3(p))],
                    notes: vec![],
                    actions: vec![("Hide this layer".into(), Action::HideLayer(["fx", "lights", "probes", "vehicles", "scenes"][k].to_string()))],
                    highlight: Highlight::Point(p),
                    dist: 0.0,
                    prio: 0,
                });
            }
        }
    }
    pts.sort_by(|a, b| a.0.partial_cmp(&b.0).unwrap());

    // ---- assemble: visible things by distance (a dot you are pointing at wins), then what is behind ----
    let mut out: Vec<Candidate> = Vec::new();
    let mut near_pts: Vec<Candidate> = pts.iter().filter(|(dd, c)| *dd <= 6.0 && c.prio == 0).map(|(_, c)| c.clone()).collect();
    near_pts.truncate(3);
    out.extend(near_pts);
    let mut vis: Vec<Candidate> = opaque.into_iter().chain(overlay.iter().filter(|c| visible(c.dist)).cloned()).chain(pts.iter().filter(|(_, c)| c.prio == 0).map(|(_, c)| c.clone())).collect();
    vis.sort_by(|a, b| a.dist.partial_cmp(&b.dist).unwrap());
    out.extend(vis);
    let mut behind: Vec<Candidate> = overlay.into_iter().filter(|c| !visible(c.dist)).chain(pts.into_iter().filter(|(_, c)| c.prio == 3).map(|(_, c)| c)).collect();
    behind.sort_by(|a, b| a.dist.partial_cmp(&b.dist).unwrap());
    for mut c in behind {
        c.title = format!("{}  (hidden behind)", c.title);
        c.prio = 3;
        out.push(c);
    }
    let mut seen = std::collections::HashSet::new();
    out.retain(|c| seen.insert(c.key.clone()));
    out.truncate(16);
    // (2026-12-06) every card can be copied as text to paste into the chat: what it is, its rows, where it was clicked, the camera
    for c in out.iter_mut() {
        if !c.actions.iter().any(|(_, a)| matches!(a, Action::CopyText(_))) {
            let hit = if c.dist > 0.0 { Some(ray.o + ray.d * c.dist) } else { None };
            let t = details_text(sc, c, hit, ray.o);
            c.actions.insert(0, ("Copy details".into(), Action::CopyText(t)));
        }
    }
    out
}

/// The text "Copy details" puts on the clipboard for any card: title, map, every row, the clicked point, the camera, the notes.
fn details_text(sc: &Scene, c: &Candidate, hit: Option<Vec3>, cam: Vec3) -> String {
    let mut s = format!("{}\n  map: {}\n", c.title, sc.id);
    for (k, v) in &c.rows {
        s += &format!("  {k}: {v}\n");
    }
    if let Some(h) = hit {
        s += &format!("  clicked at: {}\n", fmt3([h.x, h.y, h.z]));
    }
    s += &format!("  camera at: {}\n", fmt3([cam.x, cam.y, cam.z]));
    for n in &c.notes {
        s += &format!("  note: {n}\n");
    }
    s
}

/// Reference answer for tests: nearest opaque hit by brute force (every drawn instance, every triangle, no early exit).
pub fn brute_nearest(sc: &Scene, fr: &Frame, vp: Mat4, ndc: (f32, f32)) -> Option<f32> {
    let ray = make_ray(vp, ndc.0, ndc.1);
    let mut best: Option<f32> = None;
    for ((rec, s, e), src) in fr.solid.iter().zip(fr.src.iter()) {
        if matches!(src, DrawSrc::Bay) {
            continue;
        }
        for k in *s..*e {
            let inst = &fr.inst[k as usize];
            let (p, q, sc_) = (Vec3::from(inst.pos), Quat::from_xyzw(inst.quat[0], inst.quat[1], inst.quat[2], inst.quat[3]).normalize(), inst.scale.abs().max(1e-6));
            let inv = q.inverse();
            if let Some(t) = rec_t(sc, rec, inv * (ray.o - p) / sc_, inv * ray.d / sc_) {
                if best.map(|b| t < b).unwrap_or(true) {
                    best = Some(t);
                }
            }
        }
    }
    best
}

fn entity_candidate(sc: &Scene, ei: usize, dist: f32, hl: Highlight) -> Candidate {
    let e = &sc.entities[ei];
    let k = &sc.entity_classes[sc.entity_class[ei]];
    let mut rows = vec![
        ("type".into(), "entity".into()),
        ("group".into(), k.clone()),
        ("cls".into(), e.cls.clone()),
        ("grp".into(), e.grp.clone()),
        ("position".into(), fmt3([e.x, e.y, e.z])),
        ("angles".into(), format!("{:.1}, {:.1}, {:.1}", e.pitch, e.yaw, e.roll)),
        ("name".into(), e.name.clone()),
    ];
    if let Some(r) = e.reference {
        if r != 4294967295 {
            rows.push(("ref".into(), r.to_string()));
            if let Some(bm) = sc.brush_models.get(r as usize) {
                rows.push(("brush model".into(), if bm.surfaces > 0 { format!("{} render surfaces", bm.surfaces) } else { "collision only".into() }));
            }
        }
    }
    Candidate {
        key: format!("e{ei}"),
        title: format!("{} ({})", if e.name.is_empty() { &e.cls } else { &e.name }, e.cls),
        rows,
        notes: vec![],
        actions: vec![("Hide this entity".into(), Action::HideEntity(ei)), (format!("Hide all {k}"), Action::HideEntityClass(k.clone()))],
        highlight: hl,
        dist,
        prio: 0,
    }
}
