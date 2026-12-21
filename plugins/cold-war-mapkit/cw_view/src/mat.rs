//! "Show materials": one model drawn with its colour pictures instead of its flat class colour.
//!
//! The data comes from Greyhound's preview reader (`Greyhound.exe assets preview --out`), the same one behind the model preview in
//! Greyhound's own window: the mesh with texture coordinates and the small colour pictures of its materials, read from the running game.
//! Nothing is exported. The Map Kit server keeps the file per model beside the map's cache, so a model read once shows again at once.
//!
//! File (GHPREV1): "GHPREV1\n", u32 metadata length, metadata (JSON), zeros to a multiple of 4, u64 buffer length, buffer.
//! Buffer: per surface its vertices (36 bytes: position 3f, normal 3f, uv 2f, colour 4 x u8) and u32 indices; pictures as RGBA8.
use wgpu::util::DeviceExt;

use crate::state::MatInfo;

pub const VERTEX: usize = 36;

pub struct MatMesh {
    pub base_vertex: i32,
    pub first_index: u32,
    pub index_count: u32,
    pub bind: usize, // which picture (index into binds); the last bind is the plain grey one
}

/// One model's preview on the graphics card.
pub struct MatGpu {
    pub vbuf: wgpu::Buffer,
    pub ibuf: wgpu::Buffer,
    pub meshes: Vec<MatMesh>,
    pub binds: Vec<wgpu::BindGroup>,
}

pub struct MatPipe {
    pub pipeline: wgpu::RenderPipeline,
    pub layout: wgpu::BindGroupLayout,
    pub sampler: wgpu::Sampler,
    pub srgb: bool,
}

const SHADER: &str = r#"
struct Globals { view_proj: mat4x4<f32>, cam_pos: vec4<f32>, viewport: vec4<f32> };
@group(0) @binding(0) var<uniform> g: Globals;
@group(1) @binding(0) var tex: texture_2d<f32>;
@group(1) @binding(1) var smp: sampler;
struct VIn { @location(0) p: vec3<f32>, @location(1) ipos: vec3<f32>, @location(2) iscale: f32, @location(3) iquat: vec4<f32>, @location(4) icol: u32,
             @location(5) n: vec3<f32>, @location(6) uv: vec2<f32> };
struct VOut { @builtin(position) clip: vec4<f32>, @location(0) world: vec3<f32>, @location(1) n: vec3<f32>, @location(2) uv: vec2<f32> };
fn qrot(q: vec4<f32>, v: vec3<f32>) -> vec3<f32> { return v + 2.0 * cross(q.xyz, cross(q.xyz, v) + q.w * v); }
@vertex fn vs(v: VIn) -> VOut {
  var o: VOut;
  let w = v.ipos + qrot(v.iquat, v.p) * v.iscale;
  o.world = w; o.clip = g.view_proj * vec4<f32>(w, 1.0); o.n = qrot(v.iquat, v.n); o.uv = v.uv; return o;
}
@fragment fn fs(i: VOut) -> @location(0) vec4<f32> {
  let c = textureSample(tex, smp, i.uv);
  if (c.a < 0.015) { discard; }
  var n = normalize(i.n);
  let to_cam = normalize(g.cam_pos.xyz - i.world);
  if (dot(n, to_cam) < 0.0) { n = -n; }
  let l = normalize(vec3<f32>(0.35, 0.25, 0.9));
  let lit = 0.38 + 0.62 * max(dot(n, l), 0.0) + 0.12 * max(dot(n, -l), 0.0);
  return vec4<f32>(c.rgb * lit, 1.0);
}
"#;

const MAT_VERT_ATTRS: [wgpu::VertexAttribute; 3] = wgpu::vertex_attr_array![0 => Float32x3, 5 => Float32x3, 6 => Float32x2];

pub fn make_pipe(device: &wgpu::Device, globals: &wgpu::BindGroupLayout, inst: wgpu::VertexBufferLayout<'static>, format: wgpu::TextureFormat) -> MatPipe {
    let layout = device.create_bind_group_layout(&wgpu::BindGroupLayoutDescriptor {
        label: Some("material picture"),
        entries: &[
            wgpu::BindGroupLayoutEntry {
                binding: 0,
                visibility: wgpu::ShaderStages::FRAGMENT,
                ty: wgpu::BindingType::Texture { sample_type: wgpu::TextureSampleType::Float { filterable: true }, view_dimension: wgpu::TextureViewDimension::D2, multisampled: false },
                count: None,
            },
            wgpu::BindGroupLayoutEntry { binding: 1, visibility: wgpu::ShaderStages::FRAGMENT, ty: wgpu::BindingType::Sampler(wgpu::SamplerBindingType::Filtering), count: None },
        ],
    });
    let pl = device.create_pipeline_layout(&wgpu::PipelineLayoutDescriptor { label: Some("materials"), bind_group_layouts: &[globals, &layout], push_constant_ranges: &[] });
    let shader = device.create_shader_module(wgpu::ShaderModuleDescriptor { label: Some("materials"), source: wgpu::ShaderSource::Wgsl(SHADER.into()) });
    let pipeline = device.create_render_pipeline(&wgpu::RenderPipelineDescriptor {
        label: Some("materials"),
        layout: Some(&pl),
        vertex: wgpu::VertexState {
            module: &shader,
            entry_point: Some("vs"),
            compilation_options: Default::default(),
            buffers: &[wgpu::VertexBufferLayout { array_stride: VERTEX as u64, step_mode: wgpu::VertexStepMode::Vertex, attributes: &MAT_VERT_ATTRS }, inst],
        },
        primitive: wgpu::PrimitiveState { topology: wgpu::PrimitiveTopology::TriangleList, cull_mode: None, ..Default::default() },
        // the same depth rule as the plain models (the far plane is 0): a textured model sits in the world like any other
        depth_stencil: Some(wgpu::DepthStencilState { format: wgpu::TextureFormat::Depth32Float, depth_write_enabled: true, depth_compare: wgpu::CompareFunction::Greater, stencil: Default::default(), bias: Default::default() }),
        multisample: Default::default(),
        fragment: Some(wgpu::FragmentState { module: &shader, entry_point: Some("fs"), compilation_options: Default::default(), targets: &[Some(wgpu::ColorTargetState { format, blend: None, write_mask: wgpu::ColorWrites::ALL })] }),
        multiview: None,
        cache: None,
    });
    let sampler = device.create_sampler(&wgpu::SamplerDescriptor {
        label: Some("material picture"),
        address_mode_u: wgpu::AddressMode::Repeat,
        address_mode_v: wgpu::AddressMode::Repeat,
        address_mode_w: wgpu::AddressMode::Repeat,
        mag_filter: wgpu::FilterMode::Linear,
        min_filter: wgpu::FilterMode::Linear,
        mipmap_filter: wgpu::FilterMode::Linear,
        anisotropy_clamp: 8,
        ..Default::default()
    });
    MatPipe { pipeline, layout, sampler, srgb: format.is_srgb() }
}

/// The parts of a preview file: (metadata, buffer).
pub fn split(file: &[u8]) -> Result<(serde_json::Value, &[u8]), String> {
    if file.len() < 24 || &file[..8] != b"GHPREV1\n" {
        return Err("this is not a material preview file (it does not start with GHPREV1)".into());
    }
    let ml = u32::from_le_bytes(file[8..12].try_into().unwrap()) as usize;
    let mut at = 12usize.checked_add(ml).filter(|e| *e <= file.len()).ok_or("the preview file is cut short (metadata)")?;
    let meta: serde_json::Value = serde_json::from_slice(&file[12..at]).map_err(|e| format!("the preview file's description cannot be read: {e}"))?;
    at += (4 - at % 4) % 4;
    if at + 8 > file.len() {
        return Err("the preview file is cut short (buffer length)".into());
    }
    let bl = u64::from_le_bytes(file[at..at + 8].try_into().unwrap()) as usize;
    at += 8;
    let buf = file.get(at..at.checked_add(bl).ok_or("bad buffer length")?).ok_or("the preview file is cut short (buffer)")?;
    Ok((meta, buf))
}

fn mips(w: u32, h: u32, rgba: &[u8]) -> Vec<(u32, u32, Vec<u8>)> {
    let mut out = vec![(w, h, rgba.to_vec())];
    loop {
        let next = {
            let l = out.last().unwrap();
            let (pw, ph, prev) = (l.0, l.1, &l.2);
            if pw == 1 && ph == 1 {
                break;
            }
            let (nw, nh) = ((pw / 2).max(1), (ph / 2).max(1));
            let mut next = vec![0u8; (nw * nh * 4) as usize];
            for y in 0..nh {
                for x in 0..nw {
                    let (x0, y0) = ((x * 2).min(pw - 1), (y * 2).min(ph - 1));
                    let (x1, y1) = ((x * 2 + 1).min(pw - 1), (y * 2 + 1).min(ph - 1));
                    for c in 0..4usize {
                        let s = |xx: u32, yy: u32| prev[((yy * pw + xx) * 4) as usize + c] as u32;
                        next[((y * nw + x) * 4) as usize + c] = ((s(x0, y0) + s(x1, y0) + s(x0, y1) + s(x1, y1) + 2) / 4) as u8;
                    }
                }
            }
            (nw, nh, next)
        };
        out.push(next);
    }
    out
}

fn picture(device: &wgpu::Device, queue: &wgpu::Queue, pipe: &MatPipe, w: u32, h: u32, rgba: &[u8], label: &str) -> wgpu::BindGroup {
    let levels = mips(w, h, rgba);
    let tex = device.create_texture(&wgpu::TextureDescriptor {
        label: Some(label),
        size: wgpu::Extent3d { width: w, height: h, depth_or_array_layers: 1 },
        mip_level_count: levels.len() as u32,
        sample_count: 1,
        dimension: wgpu::TextureDimension::D2,
        format: if pipe.srgb { wgpu::TextureFormat::Rgba8UnormSrgb } else { wgpu::TextureFormat::Rgba8Unorm },
        usage: wgpu::TextureUsages::TEXTURE_BINDING | wgpu::TextureUsages::COPY_DST,
        view_formats: &[],
    });
    for (level, (lw, lh, data)) in levels.iter().enumerate() {
        queue.write_texture(
            wgpu::TexelCopyTextureInfo { texture: &tex, mip_level: level as u32, origin: wgpu::Origin3d::ZERO, aspect: wgpu::TextureAspect::All },
            data,
            wgpu::TexelCopyBufferLayout { offset: 0, bytes_per_row: Some(lw * 4), rows_per_image: Some(*lh) },
            wgpu::Extent3d { width: *lw, height: *lh, depth_or_array_layers: 1 },
        );
    }
    let view = tex.create_view(&Default::default());
    device.create_bind_group(&wgpu::BindGroupDescriptor {
        label: Some(label),
        layout: &pipe.layout,
        entries: &[wgpu::BindGroupEntry { binding: 0, resource: wgpu::BindingResource::TextureView(&view) }, wgpu::BindGroupEntry { binding: 1, resource: wgpu::BindingResource::Sampler(&pipe.sampler) }],
    })
}

/// A preview file -> the model on the graphics card and what the panel says about it. Every offset is checked: a damaged file is an error, never a crash.
pub fn build(device: &wgpu::Device, queue: &wgpu::Queue, pipe: &MatPipe, file: &[u8], from_disk: bool) -> Result<(MatGpu, MatInfo), String> {
    let (meta, buf) = split(file)?;
    if meta["kind"].as_str() != Some("model") || meta["vertexStride"].as_u64() != Some(VERTEX as u64) {
        return Err("the preview file is not a model in the layout this viewer knows".into());
    }
    let num = |v: &serde_json::Value| v.as_u64().map(|x| x as usize);
    let mut verts: Vec<u8> = Vec::new();
    let mut idx: Vec<u32> = Vec::new();
    let mut meshes = Vec::new();
    let mut info = MatInfo { from_disk, stand_in: meta["standIn"].as_bool() == Some(true), lod: meta["lod"].as_u64().unwrap_or(0) as u32, lod_count: meta["sourceLodCount"].as_u64().unwrap_or(0) as u32,
                             lod_fallback: meta["lodFallback"].as_bool() == Some(true), ..Default::default() };
    let textures = meta["textures"].as_array().cloned().unwrap_or_default();
    let grey = textures.len(); // the bind after the last picture
    for m in meta["meshes"].as_array().ok_or("the preview file lists no surfaces")? {
        let (vo, vc, io, ic) = (num(&m["vertexOffset"]).ok_or("surface without vertices")?, num(&m["vertexCount"]).ok_or("surface without vertices")?,
                                num(&m["indexOffset"]).ok_or("surface without triangles")?, num(&m["indexCount"]).ok_or("surface without triangles")?);
        let vb = buf.get(vo..vo.checked_add(vc.checked_mul(VERTEX).ok_or("bad surface")?).ok_or("bad surface")?).ok_or("a surface points outside the file (vertices)")?;
        let ib = buf.get(io..io.checked_add(ic.checked_mul(4).ok_or("bad surface")?).ok_or("bad surface")?).ok_or("a surface points outside the file (triangles)")?;
        if vc == 0 || ic == 0 || ic % 3 != 0 {
            continue;
        }
        let base = (verts.len() / VERTEX) as i32;
        let first = idx.len() as u32;
        verts.extend_from_slice(vb);
        for c in ib.chunks_exact(4) {
            let i = u32::from_le_bytes(c.try_into().unwrap());
            if i as usize >= vc {
                return Err("a triangle names a vertex its surface does not have".into());
            }
            idx.push(i);
        }
        let t = m["texture"].as_i64().unwrap_or(-1);
        let bind = if t >= 0 && (t as usize) < textures.len() { t as usize } else { grey };
        let material = m["materialName"].as_str().unwrap_or("").to_string();
        if bind == grey {
            info.without_picture.push(material.clone());
        }
        info.surfaces += 1;
        info.triangles += ic / 3;
        info.vertices += vc;
        info.materials.push((material, m["imageName"].as_str().unwrap_or("").to_string()));
        meshes.push(MatMesh { base_vertex: base, first_index: first, index_count: ic as u32, bind });
    }
    if meshes.is_empty() {
        return Err("the model has no surface with triangles in this preview".into());
    }
    let mut binds = Vec::new();
    for (k, t) in textures.iter().enumerate() {
        let (w, h, o, l) = (num(&t["width"]).unwrap_or(0), num(&t["height"]).unwrap_or(0), num(&t["offset"]).unwrap_or(usize::MAX), num(&t["byteLength"]).unwrap_or(0));
        let ok = w > 0 && h > 0 && w <= 4096 && h <= 4096 && l == w * h * 4;
        let data = if ok { o.checked_add(l).and_then(|e| buf.get(o..e)) } else { None };
        match data {
            Some(d) => {
                binds.push(picture(device, queue, pipe, w as u32, h as u32, d, &format!("material picture {k}")));
                info.pictures.push((t["name"].as_str().unwrap_or("").to_string(), w as u32, h as u32));
                info.gpu_bytes += l + l / 3;
            }
            None => return Err("a picture points outside the file".into()),
        }
    }
    binds.push(picture(device, queue, pipe, 1, 1, &[173, 176, 181, 255], "no picture")); // the neutral grey Greyhound's own preview uses
    info.gpu_bytes += verts.len() + idx.len() * 4;
    let vbuf = device.create_buffer_init(&wgpu::util::BufferInitDescriptor { label: Some("material preview verts"), contents: &verts, usage: wgpu::BufferUsages::VERTEX });
    let ibuf = device.create_buffer_init(&wgpu::util::BufferInitDescriptor { label: Some("material preview indices"), contents: bytemuck::cast_slice(&idx), usage: wgpu::BufferUsages::INDEX });
    Ok((MatGpu { vbuf, ibuf, meshes, binds }, info))
}
