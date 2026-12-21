//! The GPU-side scene plus per-frame culling: turns data + filters + camera into draw lists.
use crate::data::{self, Mesh};
use crate::state::*;
use bytemuck::{Pod, Zeroable};
use glam::{Mat4, Vec3, Vec4};
use std::collections::HashSet;
use wgpu::util::DeviceExt;

#[repr(C)]
#[derive(Clone, Copy, Pod, Zeroable)]
pub struct Inst {
    pub pos: [f32; 3],
    pub scale: f32,
    pub quat: [f32; 4],
    pub col: u32,
}

#[repr(C)]
#[derive(Clone, Copy, Pod, Zeroable)]
pub struct PInst {
    pub pos: [f32; 3],
    pub size: f32,
    pub col: u32,
}

#[derive(Clone, Copy, Default, Debug)]
pub struct MeshRec {
    pub base_vertex: i32,
    pub first_index: u32,
    pub index_count: u32,
}

pub fn rgba(c: u32, a: u8) -> u32 {
    ((c >> 16) & 255) | (((c >> 8) & 255) << 8) | ((c & 255) << 16) | ((a as u32) << 24)
}

pub fn hue(i: usize) -> u32 {
    let h = (i as f32 * 0.618_034) % 1.0;
    let (s, l) = (0.6f32, 0.62f32);
    let c = (1.0 - (2.0 * l - 1.0).abs()) * s;
    let x = c * (1.0 - ((h * 6.0) % 2.0 - 1.0).abs());
    let m = l - c / 2.0;
    let (r, g, b) = match (h * 6.0) as i32 {
        0 => (c, x, 0.0),
        1 => (x, c, 0.0),
        2 => (0.0, c, x),
        3 => (0.0, x, c),
        4 => (x, 0.0, c),
        _ => (c, 0.0, x),
    };
    (((r + m) * 255.0) as u32) << 16 | (((g + m) * 255.0) as u32) << 8 | ((b + m) * 255.0) as u32
}

pub struct ModelRt {
    pub tiers: [MeshRec; 3],
    pub tier_radius: [f32; 3],
    pub radius: f32,
    pub k: f32,
    pub cls: usize,
    pub src: usize,
    pub offset: usize,
    pub count: usize,
    pub has_mesh: bool,
}

/// A big stand-in model that covers many real placements; shown only when the camera is far away.
pub struct Placeholder {
    pub g: usize,
    pub mi: usize,
    pub children: usize,
    pub center: Vec3,
    pub half: Vec3,
    pub radius: f32,
}

pub struct SurfRt {
    pub rec: MeshRec,
    pub center: Vec3,
    pub radius: f32,
    pub cls: usize, // index into state.world_cls_vis
}

pub struct BoxRt {
    pub min: [f32; 3],
    pub max: [f32; 3],
    pub rec: MeshRec, // line indices
    pub ent: usize,
    pub cls: usize,
}

pub struct Layers {
    pub fill: Option<MeshRec>,
    pub lines: Option<MeshRec>,
}

pub struct Scene {
    pub id: String,
    pub file: data::SceneFile,
    pub inst_src: Vec<f32>,
    pub model_of: Vec<u32>,
    pub models: Vec<ModelRt>,
    pub world_rec: Option<MeshRec>,
    pub terrain_rec: Option<MeshRec>,
    pub spline_rec: Option<MeshRec>,
    pub spline_chunks: Vec<(u32, u32, [f32; 6])>,
    pub surfs: Vec<SurfRt>,
    pub groups: data::WorldGroups,
    pub mat_settings: std::collections::HashMap<usize, data::MatSettings>,
    pub brush_layers: [Layers; 7],
    pub brush_info: data::BrushInfo,
    pub brush_models: Vec<data::BrushModel>,
    pub coll_models: Vec<data::CollModel>,
    pub coll_idx: Vec<u32>,          // triangle indices of the collision meshes (CPU only, for picking); vertices live in vpos_cpu
    pub coll_tris: Vec<(usize, usize)>, // per collision model: (first, count) in coll_idx
    pub coll_lines: Vec<Option<MeshRec>>,
    pub coll_radius: Vec<f32>,
    pub coll_inst: Vec<f32>,
    pub coll_names: std::collections::HashMap<i64, String>,
    pub entities: Vec<data::Entity>,
    pub entity_class: Vec<usize>, // per entity: index into entity_classes
    pub entity_classes: Vec<String>,
    pub boxes: Vec<BoxRt>,
    pub markers: [Vec<[f32; 3]>; 5],
    pub unexported: Vec<data::Unexported>,
    pub assemblies: Vec<data::Assembly>,
    pub manifest: serde_json::Value,
    pub map_dir: std::path::PathBuf,
    pub world_vrange: (u32, u32),
    pub play: [f32; 4],
    // cached per-filter-version results
    pub mask: Vec<bool>,
    pub mask_version: u64,
    pub kept: Vec<usize>, // per model
    pub kept_total: usize,
    pub surf_colors: Vec<u32>,
    pub surf_color_key: (u64, u8),
    pub static_tris: u64,
    pub vpos_cpu: Vec<[f32; 3]>,
    pub idx_cpu: Vec<u32>,
    pub spline_names: Vec<String>,
    pub placeholders: Vec<Placeholder>,
    pub ph_role: Vec<u32>, // per placement: u32::MAX none, else (stand-in index << 1) | 1 if it is the stand-in, << 1 if it is one of its placements
    pub ph_vis: Vec<bool>,
    pub bay: std::collections::HashMap<String, (MeshRec, f32, f32)>, // assembly part meshes: (rec, radius, lowest z)
    pub bo3_elems: Vec<data::Bo3Elem>,   // Black Ops 3 collision pieces / clip brushes (picks); see data::Bo3Elem
    pub bo3_by_layer: [Vec<u32>; 4],     // per bo3 layer: element indices sorted by their first triangle
    pub bo3_meta: data::Bo3Meta,
}

impl Scene {
    /// The Black Ops 3 collision piece / clip brush that owns triangle `tri` of bo3 layer `layer` (0 players .. 3 phantom).
    pub fn bo3_elem_at(&self, layer: usize, tri: u32) -> Option<usize> {
        let list = self.bo3_by_layer.get(layer)?;
        let k = list.partition_point(|&e| self.bo3_elems[e as usize].first <= tri);
        let e = *list.get(k.checked_sub(1)?)? as usize;
        let el = &self.bo3_elems[e];
        (tri < el.first + el.count).then_some(e)
    }

    /// The drawn triangles of one bo3 element, as a record of its layer's mesh (for highlighting).
    pub fn bo3_elem_rec(&self, e: usize) -> Option<MeshRec> {
        let el = self.bo3_elems.get(e)?;
        let r = self.brush_layers.get(3 + el.layer as usize)?.fill?;
        if (el.first + el.count) * 3 > r.index_count {
            return None;
        }
        Some(MeshRec { base_vertex: r.base_vertex, first_index: r.first_index + el.first * 3, index_count: el.count * 3 })
    }

    pub fn bo3_name(&self, i: u32) -> &str {
        self.bo3_meta.names.get(i as usize).map(|s| s.as_str()).unwrap_or("?")
    }
}

/// The game itself links a stand-in to what it replaces: a placement flagged as a streaming-cell anchor owns every other
/// placement carrying the same cell id. Nothing is guessed from names or shapes. Returns the stand-ins and, per
/// placement, a role: u32::MAX none, else (stand-in index << 1) | 1 for the stand-in itself or << 1 for one of its placements.
fn find_placeholders(models: &[ModelRt], model_of: &[u32], inst: &[f32], cells: &[i32]) -> (Vec<Placeholder>, Vec<u32>) {
    let n = inst.len() / 8;
    let mut role = vec![u32::MAX; n];
    if cells.len() != n {
        return (Vec::new(), role);
    }
    let mut anchor_of: std::collections::HashMap<i32, usize> = std::collections::HashMap::new();
    for g in 0..n {
        if cells[g] >= 0 && cells[g] & 1 == 1 {
            anchor_of.insert(cells[g] >> 1, g);
        }
    }
    if anchor_of.is_empty() {
        return (Vec::new(), role);
    }
    // bounds of each cell's own placements
    let mut bb: std::collections::HashMap<i32, (Vec3, Vec3, usize)> = std::collections::HashMap::new();
    for g in 0..n {
        if cells[g] >= 0 && cells[g] & 1 == 0 && anchor_of.contains_key(&(cells[g] >> 1)) {
            let p = Vec3::new(inst[g * 8], inst[g * 8 + 1], inst[g * 8 + 2]);
            let e = bb.entry(cells[g] >> 1).or_insert((Vec3::splat(f32::MAX), Vec3::splat(f32::MIN), 0));
            e.0 = e.0.min(p);
            e.1 = e.1.max(p);
            e.2 += 1;
        }
    }
    let mut cells_sorted: Vec<i32> = anchor_of.keys().copied().collect();
    cells_sorted.sort();
    let mut out = Vec::new();
    let mut idx_of: std::collections::HashMap<i32, u32> = std::collections::HashMap::new();
    for cell in cells_sorted {
        let g = anchor_of[&cell];
        let mi = model_of[g] as usize;
        let Some(&(lo, hi, cnt)) = bb.get(&cell) else { continue };
        if cnt == 0 || !models[mi].has_mesh {
            continue; // nothing to swap, or the stand-in model itself was not exported
        }
        let pad = Vec3::splat(100.0);
        let (lo, hi) = (lo - pad, hi + pad);
        idx_of.insert(cell, out.len() as u32);
        role[g] = (out.len() as u32) << 1 | 1;
        out.push(Placeholder { g, mi, children: cnt, center: (lo + hi) * 0.5, half: (hi - lo) * 0.5, radius: (hi - lo).length() * 0.5 });
    }
    for g in 0..n {
        if cells[g] >= 0 && cells[g] & 1 == 0 {
            if let Some(&pi) = idx_of.get(&(cells[g] >> 1)) {
                role[g] = pi << 1;
            }
        }
    }
    (out, role)
}

/// Distance from the camera beyond which a placeholder is drawn instead of the real placements under it.
pub fn ph_switch(p: &Placeholder, scale: f32) -> f32 {
    (p.radius * 0.35).clamp(1500.0, 12000.0) * scale
}

fn mesh_radius(m: &Mesh) -> f32 {
    m.pos.iter().fold(0f32, |r, p| r.max((p[0] * p[0] + p[1] * p[1] + p[2] * p[2]).sqrt()))
}

fn edges(m: &Mesh) -> Vec<u32> {
    // every triangle edge once: pack (min,max) into a u64, sort, drop duplicates (no hashing)
    let mut keys: Vec<u64> = Vec::with_capacity(m.idx.len());
    for t in m.idx.chunks_exact(3) {
        for k in 0..3 {
            let (a, b) = (t[k], t[(k + 1) % 3]);
            keys.push((a.min(b) as u64) << 32 | a.max(b) as u64);
        }
    }
    keys.sort_unstable();
    keys.dedup();
    let mut out = Vec::with_capacity(keys.len() * 2);
    for k in keys {
        out.push((k >> 32) as u32);
        out.push(k as u32);
    }
    out
}

/// edges() for many meshes at once, on all cores
fn edges_par(ms: &[Mesh]) -> Vec<Vec<u32>> {
    let threads = std::thread::available_parallelism().map(|x| x.get()).unwrap_or(4).min(16);
    let mut out: Vec<Vec<u32>> = (0..ms.len()).map(|_| Vec::new()).collect();
    let chunk = ((ms.len() + threads - 1) / threads.max(1)).max(1);
    std::thread::scope(|s| {
        for (ci, part) in out.chunks_mut(chunk).enumerate() {
            let ms = &ms[ci * chunk..];
            s.spawn(move || {
                for (k, slot) in part.iter_mut().enumerate() {
                    *slot = edges(&ms[k]);
                }
            });
        }
    });
    out
}

pub struct Buffers {
    pub vbuf: wgpu::Buffer,
    pub ibuf: wgpu::Buffer,
    pub lbuf: wgpu::Buffer,
    pub inst: wgpu::Buffer,
    pub pinst: wgpu::Buffer,
    pub inst_cap: usize,
    pub pinst_cap: usize,
}

pub fn build(dev: &wgpu::Device, map: data::MapData) -> (Scene, Buffers) {
    let mut vpos: Vec<[f32; 3]> = Vec::new();
    let mut idx: Vec<u32> = Vec::new();
    let mut lidx: Vec<u32> = Vec::new();
    let add = |vpos: &mut Vec<[f32; 3]>, idx: &mut Vec<u32>, m: &Mesh| -> MeshRec {
        let r = MeshRec { base_vertex: vpos.len() as i32, first_index: idx.len() as u32, index_count: m.idx.len() as u32 };
        vpos.extend_from_slice(&m.pos);
        idx.extend_from_slice(&m.idx);
        r
    };
    let empty = MeshRec::default();
    let mut models = Vec::new();
    let mut model_of = vec![0u32; map.inst.len() / 8];
    let mut meshes = map.meshes;
    for (mi, sm) in map.scene.models.iter().enumerate() {
        for g in sm.offset..(sm.offset + sm.count).min(model_of.len()) {
            model_of[g] = mi as u32;
        }
        let mm = &mut meshes[mi];
        let cls = classify(&sm.name, &sm.cls);
        let src = SOURCES.iter().position(|c| *c == sm.source).unwrap_or(0);
        let t0 = mm.tiers[0].take();
        let Some(base) = t0.filter(|m| !m.idx.is_empty()) else {
            models.push(ModelRt { tiers: [empty; 3], tier_radius: [0.0; 3], radius: 0.0, k: 1.0, cls, src, offset: sm.offset, count: sm.count, has_mesh: false });
            continue;
        };
        let r0 = add(&mut vpos, &mut idx, &base);
        let r1 = mm.tiers[1].as_ref().filter(|m| !m.idx.is_empty()).map(|m| add(&mut vpos, &mut idx, m)).unwrap_or(r0);
        let r2 = mm.tiers[2].as_ref().filter(|m| !m.idx.is_empty()).map(|m| add(&mut vpos, &mut idx, m)).unwrap_or(r1);
        let tris = (base.idx.len() / 3).max(1) as f32;
        let rad0 = mesh_radius(&base);
        let rad1 = mm.tiers[1].as_ref().filter(|m| !m.idx.is_empty()).map(mesh_radius).unwrap_or(rad0);
        let rad2 = mm.tiers[2].as_ref().filter(|m| !m.idx.is_empty()).map(mesh_radius).unwrap_or(rad1);
        models.push(ModelRt { tiers: [r0, r1, r2], tier_radius: [rad0, rad1, rad2], radius: mesh_radius(&base), k: (1500.0 / tris).sqrt().clamp(0.2, 1.0), cls, src, offset: sm.offset, count: sm.count, has_mesh: true });
    }
    drop(meshes); // per-model CPU tiers are in the shared buffers now
    // world: one mesh, drawn per surface
    let mut world_rec = None;
    let mut surfs = Vec::new();
    let mut world_vrange = (0u32, 0u32);
    let mut static_tris = 0u64;
    let class_names: Vec<&str> = WORLD_CLASSES.iter().map(|c| c.0).collect();
    if let Some(w) = &map.world {
        if !w.idx.is_empty() {
            let r = add(&mut vpos, &mut idx, w);
            world_vrange = (r.base_vertex as u32, w.pos.len() as u32);
            world_rec = Some(r);
            static_tris += w.idx.len() as u64 / 3;
            for s in &map.groups.surfaces {
                let (a, b) = (s.tri0 * 3, ((s.tri0 + s.tris) * 3).min(w.idx.len()));
                if a >= b {
                    surfs.push(SurfRt { rec: MeshRec { base_vertex: r.base_vertex, first_index: r.first_index, index_count: 0 }, center: Vec3::ZERO, radius: 0.0, cls: 0 });
                    continue;
                }
                let (mut lo, mut hi) = (Vec3::splat(f32::MAX), Vec3::splat(f32::MIN));
                for &i in &w.idx[a..b] {
                    let p = Vec3::from(w.pos[i as usize]);
                    lo = lo.min(p);
                    hi = hi.max(p);
                }
                let key = if s.mover { "mover" } else { s.cls.as_str() };
                let cls = class_names.iter().position(|c| *c == key).unwrap_or(0);
                surfs.push(SurfRt { rec: MeshRec { base_vertex: r.base_vertex, first_index: r.first_index + a as u32, index_count: (b - a) as u32 }, center: (lo + hi) * 0.5, radius: (hi - lo).length() * 0.5, cls });
            }
        }
    }
    let terrain_rec = map.terrain.as_ref().filter(|m| !m.idx.is_empty()).map(|m| add(&mut vpos, &mut idx, m));
    let spline_rec = map.splines.as_ref().filter(|m| !m.idx.is_empty()).map(|m| add(&mut vpos, &mut idx, m));
    let mut bay = std::collections::HashMap::new();
    for (name, m) in &map.part_meshes {
        if m.idx.is_empty() {
            continue;
        }
        let zmin = m.pos.iter().fold(f32::MAX, |z, p| z.min(p[2]));
        bay.insert(name.clone(), (add(&mut vpos, &mut idx, m), mesh_radius(m), zmin));
    }
    drop(map.world);
    drop(map.terrain);
    drop(map.splines);
    drop(map.part_meshes);
    // brush layers: translucent fill + edges
    let mut brush_layers: [Layers; 7] = std::array::from_fn(|_| Layers { fill: None, lines: None });
    for k in 0..7 {
        if let Some(m) = &map.brush_meshes[k] {
            if !m.idx.is_empty() {
                let r = add(&mut vpos, &mut idx, m);
                let e = edges(m);
                let lr = MeshRec { base_vertex: r.base_vertex, first_index: lidx.len() as u32, index_count: e.len() as u32 };
                lidx.extend(e);
                brush_layers[k] = Layers { fill: Some(r), lines: Some(lr) };
            }
        }
    }
    drop(map.brush_meshes);
    // collision meshes as edge lists (instanced); vertices go into the shared buffer, triangle indices stay CPU-side for picking
    let mut coll_lines = Vec::new();
    let mut coll_radius = Vec::new();
    let mut coll_idx: Vec<u32> = Vec::new();
    let mut coll_tris: Vec<(usize, usize)> = Vec::new();
    let coll_edges = edges_par(&map.collision.meshes);
    for (m, e) in map.collision.meshes.iter().zip(coll_edges) {
        if m.idx.is_empty() {
            coll_lines.push(None);
            coll_radius.push(0.0);
            coll_tris.push((0, 0));
            continue;
        }
        let base_vertex = vpos.len() as i32;
        vpos.extend_from_slice(&m.pos);
        coll_tris.push((coll_idx.len(), m.idx.len()));
        coll_idx.extend_from_slice(&m.idx);
        coll_lines.push(Some(MeshRec { base_vertex, first_index: lidx.len() as u32, index_count: e.len() as u32 }));
        lidx.extend(e);
        coll_radius.push(mesh_radius(m));
    }
    drop(map.collision.meshes);
    // entities: classes, points, boxes (script_brushmodel)
    let mut entity_classes: Vec<String> = Vec::new();
    let mut entity_class = Vec::new();
    let mut boxes = Vec::new();
    for (ei, e) in map.entities.iter().enumerate() {
        let mut k = e.cls.clone();
        let mut bm_bounds = None;
        if e.cls == "script_brushmodel" {
            let bm = e.reference.and_then(|r| map.brush_models.get(r as usize));
            k = format!("script_brushmodel ({})", if bm.map(|b| b.surfaces > 0).unwrap_or(false) { "render mover" } else { "collision-only" });
            if let Some(b) = bm {
                let bb = b.bounds;
                if (bb[3] - bb[0]).is_finite() && bb[3] - bb[0] < 20000.0 && bb[4] - bb[1] < 20000.0 && bb[5] - bb[2] < 20000.0 {
                    bm_bounds = Some(bb);
                }
            }
        }
        let ci = match entity_classes.iter().position(|c| *c == k) {
            Some(i) => i,
            None => {
                entity_classes.push(k.clone());
                entity_classes.len() - 1
            }
        };
        entity_class.push(ci);
        if let Some(bb) = bm_bounds {
            let (mn, mx) = ([e.x + bb[0], e.y + bb[1], e.z + bb[2]], [e.x + bb[3], e.y + bb[4], e.z + bb[5]]);
            let base = vpos.len() as i32;
            for c in 0..8 {
                vpos.push([if c & 1 == 0 { mn[0] } else { mx[0] }, if c & 2 == 0 { mn[1] } else { mx[1] }, if c & 4 == 0 { mn[2] } else { mx[2] }]);
            }
            let first = lidx.len() as u32;
            for (a, b) in [(0, 1), (2, 3), (4, 5), (6, 7), (0, 2), (1, 3), (4, 6), (5, 7), (0, 4), (1, 5), (2, 6), (3, 7)] {
                lidx.push(a);
                lidx.push(b);
            }
            boxes.push(BoxRt { min: mn, max: mx, rec: MeshRec { base_vertex: base, first_index: first, index_count: 24 }, ent: ei, cls: ci });
        }
    }
    let vbuf = dev.create_buffer_init(&wgpu::util::BufferInitDescriptor { label: Some("verts"), contents: bytemuck::cast_slice(&vpos), usage: wgpu::BufferUsages::VERTEX });
    let ibuf = dev.create_buffer_init(&wgpu::util::BufferInitDescriptor { label: Some("indices"), contents: bytemuck::cast_slice(&idx), usage: wgpu::BufferUsages::INDEX });
    let lbuf = dev.create_buffer_init(&wgpu::util::BufferInitDescriptor {
        label: Some("line indices"),
        contents: if lidx.is_empty() { bytemuck::cast_slice(&[0u32, 0u32]) } else { bytemuck::cast_slice(&lidx) },
        usage: wgpu::BufferUsages::INDEX,
    });
    let inst_cap = map.inst.len() / 8 + surfs.len() + map.collision.inst.len() / 9 + boxes.len() + 64;
    let inst = dev.create_buffer(&wgpu::BufferDescriptor { label: Some("instances"), size: (inst_cap * std::mem::size_of::<Inst>()) as u64, usage: wgpu::BufferUsages::VERTEX | wgpu::BufferUsages::COPY_DST, mapped_at_creation: false });
    let pinst_cap = map.markers.fx.len() + map.markers.lights.len() + map.markers.probes.len() + map.markers.vehicles.len() + map.markers.scenes.len() + map.entities.len() + map.unexported.len() + 64;
    let pinst = dev.create_buffer(&wgpu::BufferDescriptor { label: Some("point instances"), size: (pinst_cap * std::mem::size_of::<PInst>()) as u64, usage: wgpu::BufferUsages::VERTEX | wgpu::BufferUsages::COPY_DST, mapped_at_creation: false });
    let n_inst = map.inst.len() / 8;
    let (placeholders, ph_role) = find_placeholders(&models, &model_of, &map.inst, &map.cells);
    println!("stand-ins: {} (from the game's streaming-cell links)", placeholders.len());
    let ph_vis = vec![true; placeholders.len()];
    let scene = Scene {
        id: map.id,
        file: map.scene,
        inst_src: map.inst,
        model_of,
        models,
        world_rec,
        terrain_rec,
        spline_rec,
        spline_chunks: map.spline_chunks,
        surfs,
        groups: map.groups,
        mat_settings: map.mat_settings,
        brush_layers,
        brush_info: map.brush_info,
        brush_models: map.brush_models,
        coll_models: map.collision.models,
        coll_idx,
        coll_tris,
        coll_lines,
        coll_radius,
        coll_inst: map.collision.inst,
        coll_names: map.collision.names,
        entities: map.entities,
        entity_class,
        entity_classes,
        boxes,
        markers: [map.markers.fx, map.markers.lights, map.markers.probes, map.markers.vehicles, map.markers.scenes],
        unexported: map.unexported,
        assemblies: map.assemblies,
        manifest: map.manifest,
        map_dir: map.dir,
        world_vrange,
        play: [0.0; 4],
        mask: vec![true; n_inst],
        mask_version: u64::MAX,
        kept: Vec::new(),
        kept_total: 0,
        surf_colors: Vec::new(),
        surf_color_key: (u64::MAX, 255),
        static_tris,
        vpos_cpu: vpos,
        idx_cpu: idx,
        spline_names: map.spline_names,
        placeholders,
        ph_role,
        ph_vis,
        bay,
        bo3_by_layer: {
            let mut by: [Vec<u32>; 4] = Default::default();
            for (i, e) in map.bo3_elems.iter().enumerate() {
                if (e.layer as usize) < 4 {
                    by[e.layer as usize].push(i as u32);
                }
            }
            for l in by.iter_mut() {
                l.sort_by_key(|&i| map.bo3_elems[i as usize].first);
            }
            by
        },
        bo3_elems: map.bo3_elems,
        bo3_meta: map.bo3_meta,
    };
    (scene, Buffers { vbuf, ibuf, lbuf, inst, pinst, inst_cap, pinst_cap })
}

/// 0 = cheap blue ... 1 = expensive red
pub fn heat(t: f32) -> u32 {
    let r = (255.0 * (2.0 * t).min(1.0)) as u32;
    let g = (255.0 * (2.0 * (1.0 - t)).min(1.0) * 0.85) as u32;
    let b = (255.0 * (1.0 - t) * 0.9) as u32;
    r << 16 | g << 8 | b
}

fn hash(i: usize) -> u32 {
    let mut i = i as u32;
    i = (i ^ (i >> 16)).wrapping_mul(0x45d9f3b);
    i = (i ^ (i >> 16)).wrapping_mul(0x45d9f3b);
    i ^ (i >> 16)
}

#[derive(Clone, Debug)]
pub enum DrawSrc {
    Model { mi: usize, tier: usize, gids: Vec<u32> },
    Surface(usize),
    Terrain,
    Spline(usize),
    Bay,
}

pub struct Frame {
    pub inst: Vec<Inst>,
    pub solid: Vec<(MeshRec, u32, u32)>,
    pub src: Vec<DrawSrc>,
    pub ghost: Vec<(MeshRec, u32, u32)>,
    pub lines: Vec<(MeshRec, u32, u32)>,
    pub overlay: Vec<(MeshRec, u32, u32)>,
    pub points: Vec<PInst>,
    pub world_points: Option<(u32, u32, u32)>, // base, count, instance
    pub outline: Vec<(MeshRec, u32)>,                   // (mesh, first of its 10 instances): drawn as an outline
    pub mat: Vec<(usize, u32, u32)>,                    // (model, first instance, end): drawn with its materials
    pub mat_skip: std::collections::HashSet<usize>,     // entries of `solid` that are not drawn plain because of that (they stay for picking)
    pub tris: u64,
    pub draws: u32,
    pub cull_ms: f32,
}

impl Scene {
    pub fn rect_dist(&self, x: f32, y: f32) -> f32 {
        let [x0, y0, x1, y1] = self.play;
        let dx = (x0 - x).max(0.0).max(x - x1);
        let dy = (y0 - y).max(0.0).max(y - y1);
        (dx * dx + dy * dy).sqrt()
    }

    /// Recompute which placements pass the filters (class, source, dropped models, hidden instances, radius + thin).
    pub fn update_mask(&mut self, st: &State) {
        if self.mask_version == st.version {
            return;
        }
        self.mask_version = st.version;
        self.kept = vec![0; self.models.len()];
        let mut total = 0;
        for (mi, m) in self.models.iter().enumerate() {
            let allowed = st.models && st.class_vis[m.cls] && st.src_vis[m.src] && !st.drop.contains(&mi) && st.isolate.as_ref().map(|s| s.contains(&mi)).unwrap_or(true);
            for i in 0..m.count {
                let g = m.offset + i;
                let mut ok = allowed && !st.hide_inst.contains(&g);
                if ok && ((m.cls == 1 || m.cls == 6) || st.apply_all) {
                    let o = g * 8;
                    if self.rect_dist(self.inst_src[o], self.inst_src[o + 1]) > st.rad && !(st.thin > 0 && hash(g) % st.thin == 0) {
                        ok = false;
                    }
                }
                self.mask[g] = ok;
                if ok {
                    self.kept[mi] += 1;
                    total += 1;
                }
            }
        }
        self.kept_total = total;
    }

    pub fn world_colors(&mut self, st: &State) -> &Vec<u32> {
        let mode = match st.world_color {
            WorldColor::Class => 0u8,
            WorldColor::Tech => 1,
            WorldColor::Flags => 2,
            WorldColor::Mover => 3,
        };
        if self.surf_color_key != (0, mode) || self.surf_colors.len() != self.groups.surfaces.len() {
            self.surf_color_key = (0, mode);
            self.surf_colors = self
                .groups
                .surfaces
                .iter()
                .map(|s| {
                    let c = match mode {
                        0 => {
                            let key = if s.mover { "mover" } else { s.cls.as_str() };
                            WORLD_CLASSES.iter().find(|c| c.0 == key).map(|c| c.1).unwrap_or(0xcccccc)
                        }
                        1 => hue(s.tech),
                        2 => match s.flags {
                            0x210 => 0xc9a7ff,
                            0x118 => 0x6ec6ff,
                            0x18 => 0x7be08a,
                            0x140 => 0xffd166,
                            0x40 => 0xff6b9a,
                            0x11c => 0xffffff,
                            _ => 0x999999,
                        },
                        _ => {
                            if s.mover {
                                0xff5252
                            } else {
                                0xc9a7ff
                            }
                        }
                    };
                    rgba(c, 255)
                })
                .collect();
        }
        &self.surf_colors
    }

    pub fn frame(&mut self, st: &State, vp: Mat4, cam: Vec3) -> Frame {
        let t0 = std::time::Instant::now();
        self.update_mask(st);
        self.world_colors(st);
        let r = [vp.row(0), vp.row(1), vp.row(2), vp.row(3)];
        let mut planes: [Vec4; 5] = [r[3] + r[0], r[3] - r[0], r[3] + r[1], r[3] - r[1], r[3] - r[2]];
        for p in planes.iter_mut() {
            *p /= Vec3::new(p.x, p.y, p.z).length().max(1e-9);
        }
        let vis = |c: Vec3, rad: f32| planes.iter().all(|p| p.x * c.x + p.y * c.y + p.z * c.z + p.w >= -rad);
        let mut f = Frame { inst: Vec::new(), solid: vec![], src: vec![], ghost: vec![], lines: vec![], overlay: vec![], points: vec![], world_points: None, outline: vec![], mat: vec![], mat_skip: Default::default(), tris: 0, draws: 0, cull_ms: 0.0 };
        let ident = |col: u32| Inst { pos: [0.0; 3], scale: 1.0, quat: [0.0, 0.0, 0.0, 1.0], col };
        // world surfaces (each its own draw so it can be coloured, filtered and hidden)
        if st.world {
            if let Some(w) = self.world_rec {
                let _ = w;
                for (si, s) in self.surfs.iter().enumerate() {
                    if s.rec.index_count == 0 || st.hide_surf.contains(&si) {
                        continue;
                    }
                    let gs = &self.groups.surfaces[si];
                    if !st.world_cls_vis.get(s.cls).map(|c| c.1).unwrap_or(true) || !st.world_tech_vis.get(gs.tech).copied().unwrap_or(true) || st.hide_mat.contains(&gs.mat) {
                        continue;
                    }
                    if !vis(s.center, s.radius) {
                        continue;
                    }
                    let n = f.inst.len() as u32;
                    f.inst.push(ident(self.surf_colors[si]));
                    f.solid.push((s.rec, n, n + 1));
                    f.src.push(DrawSrc::Surface(si));
                    f.tris += s.rec.index_count as u64 / 3;
                }
            }
        }
        if st.terrain {
            if let Some(r) = self.terrain_rec {
                let n = f.inst.len() as u32;
                f.inst.push(ident(rgba(0x6b6354, 255)));
                f.solid.push((r, n, n + 1));
                f.src.push(DrawSrc::Terrain);
                f.tris += r.index_count as u64 / 3;
            }
        }
        if st.splines {
            if let Some(r) = self.spline_rec {
                let n = f.inst.len() as u32;
                f.inst.push(ident(rgba(0xe0c040, 255)));
                if self.spline_chunks.is_empty() {
                    f.solid.push((r, n, n + 1));
                    f.src.push(DrawSrc::Spline(usize::MAX));
                    f.tris += r.index_count as u64 / 3;
                } else {
                    for (ci, (first, count, b)) in self.spline_chunks.iter().enumerate() {
                        let c = Vec3::new((b[0] + b[3]) * 0.5, (b[1] + b[4]) * 0.5, (b[2] + b[5]) * 0.5);
                        let rad = Vec3::new(b[3] - b[0], b[4] - b[1], b[5] - b[2]).length() * 0.5;
                        if (c - cam).length() - rad > st.draw_dist || !vis(c, rad) {
                            continue;
                        }
                        f.solid.push((MeshRec { base_vertex: r.base_vertex, first_index: r.first_index + first, index_count: *count }, n, n + 1));
                        f.src.push(DrawSrc::Spline(ci));
                        f.tris += *count as u64 / 3;
                    }
                }
            }
        }
        // placeholders: shown only when the camera is far; near them the real placements underneath are drawn instead
        for pi in 0..self.placeholders.len() {
            let p = &self.placeholders[pi];
            let show = match st.ph_mode {
                1 => true,
                2 => false,
                _ => {
                    let d = ((cam - p.center).abs() - p.half).max(Vec3::ZERO).length();
                    let sw = ph_switch(p, st.ph_scale);
                    if self.ph_vis[pi] {
                        d > sw * 0.9 // a band either side of the switch distance keeps it from flickering
                    } else {
                        d > sw * 1.1
                    }
                }
            };
            self.ph_vis[pi] = show;
        }
        // model placements: culled per instance, grouped by (model, detail level)
        if st.models {
            let mut tmp: [Vec<Inst>; 3] = [Vec::new(), Vec::new(), Vec::new()];
            let mut tmp_gid: [Vec<u32>; 3] = [Vec::new(), Vec::new(), Vec::new()];
            for (mi, m) in self.models.iter().enumerate() {
                if !m.has_mesh || m.count == 0 || self.kept[mi] == 0 {
                    continue;
                }
                for t in tmp.iter_mut() {
                    t.clear();
                }
                for t in tmp_gid.iter_mut() {
                    t.clear();
                }
                let textured = st.mat_on.contains(&mi) && st.mat_ready.contains_key(&mi);
                let col = if st.tint_model == Some(mi) {
                    rgba(0xff3b30, 255)
                } else {
                    match st.color_by {
                        1 => {
                            // triangle cost: placements x triangles of the stored mesh, blue (cheap) to red (expensive) on a log scale
                            let cost = self.file.models[mi].tris_low.max(1) as f32 * m.count as f32;
                            rgba(heat(((cost.log10() - 3.0) / 4.0).clamp(0.0, 1.0)), 255)
                        }
                        2 => rgba([0x8fa3b8, 0xffb86b, 0x35c6e0, 0xc04a4a][m.src.min(3)], 255),
                        _ => rgba(CLASS_COL[m.cls], 255),
                    }
                };
                for i in 0..m.count {
                    let g = m.offset + i;
                    if !self.mask[g] {
                        continue;
                    }
                    let role = if self.placeholders.is_empty() { u32::MAX } else { self.ph_role[g] };
                    if role != u32::MAX {
                        // far away only the stand-in is drawn, close up only the real placements: never both
                        let shown = self.ph_vis[(role >> 1) as usize];
                        if (role & 1 == 1) != shown {
                            continue;
                        }
                    }
                    let o = g * 8;
                    let q = &self.inst_src[o..o + 8];
                    let c = Vec3::new(q[0], q[1], q[2]);
                    let rad = m.radius * q[7].abs().max(1e-3);
                    if !vis(c, rad) {
                        continue;
                    }
                    let d = ((c - cam).length() - rad).max(0.0);
                    if d > st.draw_dist {
                        continue;
                    }
                    let kk = if m.cls == 6 { m.k * 0.35 } else { m.k }; // vistas are far by nature: reduced detail sooner
                    let tier = if d < st.d0 * kk { 0 } else if d < st.d1 * kk { 1 } else { 2 };
                    tmp[tier].push(Inst { pos: [q[0], q[1], q[2]], scale: q[7], quat: [q[3], q[4], q[5], q[6]], col });
                    tmp_gid[tier].push(g as u32);
                }
                for tier in 0..3 {
                    if tmp[tier].is_empty() {
                        continue;
                    }
                    let s = f.inst.len() as u32;
                    let n = tmp[tier].len() as u32;
                    f.inst.extend_from_slice(&tmp[tier]);
                    let rec = m.tiers[tier];
                    f.tris += (rec.index_count as u64 / 3) * n as u64;
                    if textured {
                        f.mat.push((mi, s, s + n));
                        f.mat_skip.insert(f.solid.len());
                    }
                    f.solid.push((rec, s, s + n));
                    f.src.push(DrawSrc::Model { mi, tier, gids: std::mem::take(&mut tmp_gid[tier]) });
                }
            }
        }
        // assembly browser: the chosen part model floats at a fixed spot (use the free camera to look at it)
        if let Some(name) = &st.bay {
            if let Some((rec, _r, zmin)) = self.bay.get(name) {
                let n = f.inst.len() as u32;
                f.inst.push(Inst { pos: [0.0, -4200.0, -zmin + 10.0], scale: 1.0, quat: [0.0, 0.0, 0.0, 1.0], col: rgba(0xffd166, 255) });
                f.solid.push((*rec, n, n + 1));
                f.src.push(DrawSrc::Bay);
                f.tris += rec.index_count as u64 / 3;
            }
        }
        // brush layers: translucent hulls + edges
        let bcol = [0xff8c42u32, 0x4cd964, 0xb07aff, 0x34c759, 0x5ac8fa, 0xffcc00, 0xff3b30];
        for k in 0..7 {
            if st.brushes[k] {
                let n = f.inst.len() as u32;
                if let Some(r) = self.brush_layers[k].fill {
                    f.inst.push(ident(rgba(bcol[k], 56)));
                    f.ghost.push((r, n, n + 1));
                }
                if let Some(r) = self.brush_layers[k].lines {
                    let m = f.inst.len() as u32;
                    f.inst.push(ident(rgba(bcol[k], 255)));
                    f.lines.push((r, m, m + 1));
                }
            }
        }
        // collision meshes (edges), instanced per model, culled per instance
        if st.collision && !self.coll_inst.is_empty() {
            let mut per: Vec<Vec<Inst>> = vec![Vec::new(); self.coll_lines.len()];
            for (ci, c) in self.coll_inst.chunks_exact(9).enumerate() {
                let slot = c[0] as usize;
                if slot >= per.len() || self.coll_lines[slot].is_none() || st.hide_coll.contains(&ci) {
                    continue;
                }
                let p = Vec3::new(c[1], c[2], c[3]);
                let rad = self.coll_radius[slot] * c[8].abs().max(1e-3);
                if (p - cam).length() - rad > st.draw_dist.min(30000.0) || !vis(p, rad) {
                    continue;
                }
                per[slot].push(Inst { pos: [c[1], c[2], c[3]], scale: c[8], quat: [c[4], c[5], c[6], c[7]], col: rgba(0x35e0c0, 160) });
            }
            for (slot, v) in per.iter().enumerate() {
                if v.is_empty() {
                    continue;
                }
                let s = f.inst.len() as u32;
                f.inst.extend_from_slice(v);
                f.lines.push((self.coll_lines[slot].unwrap(), s, s + v.len() as u32));
            }
        }
        // entity boxes + points
        for b in &self.boxes {
            if st.entity_classes.get(b.cls).map(|c| c.1).unwrap_or(false) && !st.hide_ent.contains(&b.ent) {
                let n = f.inst.len() as u32;
                f.inst.push(ident(rgba(hue(b.cls + 3), 255)));
                f.lines.push((b.rec, n, n + 1));
            }
        }
        let box_ents: HashSet<usize> = self.boxes.iter().map(|b| b.ent).collect();
        for (ei, e) in self.entities.iter().enumerate() {
            let ci = self.entity_class[ei];
            if st.entity_classes.get(ci).map(|c| c.1).unwrap_or(false) && !st.hide_ent.contains(&ei) && !box_ents.contains(&ei) {
                f.points.push(PInst { pos: [e.x, e.y, e.z], size: 6.0, col: rgba(hue(ci + 3), 255) });
            }
        }
        let mcol = [0xffd23fu32, 0xffffff, 0x7ad7ff, 0xff3030, 0xff69b4];
        for k in 0..5 {
            if st.markers[k] {
                for p in &self.markers[k] {
                    f.points.push(PInst { pos: *p, size: 7.0, col: rgba(mcol[k], 255) });
                }
            }
        }
        if st.unexported {
            for u in &self.unexported {
                f.points.push(PInst { pos: [u.x, u.y, u.z + 120.0], size: 12.0, col: rgba(0xff00ff, 255) });
            }
        }
        if st.world_points && self.world_vrange.1 > 0 {
            let n = f.inst.len() as u32;
            f.inst.push(ident(rgba(0xf5a3ff, 255)));
            f.world_points = Some((self.world_vrange.0, self.world_vrange.1, n));
        }
        f.draws = (f.solid.len() + f.ghost.len() + f.lines.len()) as u32;
        f.cull_ms = t0.elapsed().as_secs_f32() * 1000.0;
        f
    }
}
