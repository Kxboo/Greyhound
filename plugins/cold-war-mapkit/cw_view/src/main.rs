//! cw_view: native viewer for cw_mapkit map caches (Rust + wgpu + egui).
//!
//! Why native: the browser viewer spends about 16 ms of CPU per frame just submitting ~2,400 draw calls (WebGL) while the
//! GPU sits idle. Here the same scene is culled on the CPU in a fraction of a millisecond and drawn with one instanced
//! draw per (model, detail level), on the high-performance GPU, with the game camera read directly from memory.
mod clip;
mod data;
mod mat;
mod game;
mod pad;
mod pick;
mod picks;
mod qol;
mod scene;
mod state;
mod ui;

use glam::{Mat4, Vec3};
use scene::*;
use state::*;
use std::sync::Arc;
use std::time::{Duration, Instant};
use winit::application::ApplicationHandler;
use winit::dpi::PhysicalSize;
use winit::event::{ElementState, MouseButton, MouseScrollDelta, WindowEvent};
use winit::event_loop::{ActiveEventLoop, ControlFlow, EventLoop};
use winit::keyboard::{KeyCode, PhysicalKey};
use winit::window::{Window, WindowId, WindowLevel};

/// Overlay behaviour on Windows: the window never takes keyboard focus from the game (WS_EX_NOACTIVATE), stays above
/// other windows (topmost, re-asserted every second because a borderless game can push it back), and the main controls
/// also work as global Ctrl+Shift hotkeys so you never have to click into it. Exclusive-fullscreen games cannot be
/// overlaid by any normal window: set Cold War to Windowed or Fullscreen Borderless.
#[cfg(windows)]
mod overlay {
    use windows::Win32::Foundation::HWND;
    use windows::Win32::UI::Input::KeyboardAndMouse::GetAsyncKeyState;
    use windows::Win32::UI::WindowsAndMessaging::*;
    use winit::raw_window_handle::{HasWindowHandle, RawWindowHandle};

    fn hwnd(w: &winit::window::Window) -> Option<HWND> {
        match w.window_handle().ok()?.as_raw() {
            RawWindowHandle::Win32(h) => Some(HWND(h.hwnd.get() as *mut _)),
            _ => None,
        }
    }
    pub fn set(w: &winit::window::Window, on: bool) {
        let Some(h) = hwnd(w) else { return };
        unsafe {
            let ex = GetWindowLongPtrW(h, GWL_EXSTYLE);
            let flags = (WS_EX_NOACTIVATE.0 | WS_EX_TOOLWINDOW.0) as isize;
            SetWindowLongPtrW(h, GWL_EXSTYLE, if on { ex | flags } else { ex & !flags });
            let _ = SetWindowPos(h, if on { HWND_TOPMOST } else { HWND_NOTOPMOST }, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_FRAMECHANGED);
        }
    }
    pub fn keep_on_top(w: &winit::window::Window) {
        if let Some(h) = hwnd(w) {
            unsafe {
                let _ = SetWindowPos(h, HWND_TOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE);
            }
        }
    }
    /// True once per Ctrl+Shift+<vk> press, even when another window has focus.
    pub fn chord(vk: i32, was: &mut bool) -> bool {
        unsafe {
            let down = GetAsyncKeyState(0x11) as u16 & 0x8000 != 0 && GetAsyncKeyState(0x10) as u16 & 0x8000 != 0 && GetAsyncKeyState(vk) as u16 & 0x8000 != 0;
            let fire = down && !*was;
            *was = down;
            fire
        }
    }
}

#[repr(C)]
#[derive(Clone, Copy, bytemuck::Pod, bytemuck::Zeroable)]
struct Globals {
    view_proj: [[f32; 4]; 4],
    cam_pos: [f32; 4],
    viewport: [f32; 4],
}

const SHADER: &str = r#"
struct Globals { view_proj: mat4x4<f32>, cam_pos: vec4<f32>, viewport: vec4<f32> };
@group(0) @binding(0) var<uniform> g: Globals;
struct VIn { @location(0) p: vec3<f32>, @location(1) ipos: vec3<f32>, @location(2) iscale: f32, @location(3) iquat: vec4<f32>, @location(4) icol: u32 };
struct VOut { @builtin(position) clip: vec4<f32>, @location(0) world: vec3<f32>, @location(1) col: vec4<f32> };
fn qrot(q: vec4<f32>, v: vec3<f32>) -> vec3<f32> { return v + 2.0 * cross(q.xyz, cross(q.xyz, v) + q.w * v); }
@vertex fn vs(v: VIn) -> VOut {
  var o: VOut;
  let w = v.ipos + qrot(v.iquat, v.p) * v.iscale;
  o.world = w; o.clip = g.view_proj * vec4<f32>(w, 1.0); o.col = unpack4x8unorm(v.icol); return o;
}
@fragment fn fs(i: VOut) -> @location(0) vec4<f32> {
  var n = normalize(cross(dpdx(i.world), dpdy(i.world)));
  let to_cam = normalize(g.cam_pos.xyz - i.world);
  if (dot(n, to_cam) < 0.0) { n = -n; }
  let l = normalize(vec3<f32>(0.35, 0.25, 0.9));
  let lit = 0.38 + 0.62 * max(dot(n, l), 0.0) + 0.12 * max(dot(n, -l), 0.0);
  return vec4<f32>(i.col.rgb * lit, 1.0);
}
@fragment fn fs_flat(i: VOut) -> @location(0) vec4<f32> { return i.col; }
// Outline of a mesh: the alpha byte of the instance colour is a direction (0..7); the copy is moved viewport.z pixels that way.
@vertex fn vs_outline(v: VIn) -> VOut {
  var o: VOut;
  let w = v.ipos + qrot(v.iquat, v.p) * v.iscale;
  var clip = g.view_proj * vec4<f32>(w, 1.0);
  let a = f32((v.icol >> 24u) & 255u) * 0.7853982;
  clip.x = clip.x + cos(a) * 2.0 * g.viewport.z / g.viewport.x * clip.w;
  clip.y = clip.y + sin(a) * 2.0 * g.viewport.z / g.viewport.y * clip.w;
  o.world = w; o.clip = clip; o.col = vec4<f32>(unpack4x8unorm(v.icol).rgb, 1.0); return o;
}
@fragment fn fs_outline(i: VOut) -> @location(0) vec4<f32> { return vec4<f32>(i.col.rgb, 1.0); }
// Only the alpha of the picture is written (0 cuts the mesh's shape out, 1 puts it back): the outline is drawn where alpha is whole.
@fragment fn fs_mask(i: VOut) -> @location(0) vec4<f32> { return vec4<f32>(0.0, 0.0, 0.0, i.col.a); }

struct PIn { @builtin(vertex_index) vi: u32, @location(0) pos: vec3<f32>, @location(1) size: f32, @location(2) icol: u32 };
struct POut { @builtin(position) clip: vec4<f32>, @location(0) col: vec4<f32>, @location(1) uv: vec2<f32> };
@vertex fn vs_point(v: PIn) -> POut {
  var corners = array<vec2<f32>, 6>(vec2<f32>(-1.0, -1.0), vec2<f32>(1.0, -1.0), vec2<f32>(1.0, 1.0), vec2<f32>(-1.0, -1.0), vec2<f32>(1.0, 1.0), vec2<f32>(-1.0, 1.0));
  let c = corners[v.vi];
  var o: POut;
  var clip = g.view_proj * vec4<f32>(v.pos, 1.0);
  if (clip.w <= 0.0) { clip = vec4<f32>(2.0, 2.0, 2.0, 1.0); }
  clip.x = clip.x + c.x * v.size / g.viewport.x * clip.w;
  clip.y = clip.y + c.y * v.size / g.viewport.y * clip.w;
  o.clip = clip; o.col = unpack4x8unorm(v.icol); o.uv = c; return o;
}
@fragment fn fs_point(i: POut) -> @location(0) vec4<f32> {
  if (dot(i.uv, i.uv) > 1.0) { discard; }
  return vec4<f32>(i.col.rgb, 1.0);
}
"#;

struct Cfg {
    map: Option<String>,
    mini: bool,
    fps: u32,
    uncapped: bool,
    on_top: bool,
    exit_after: f32,
    bench: bool,
    selftest: bool,
    show: String,
    max_h: u32, // the window (and so the picture drawn) is never taller than this; 0 = no limit
}

fn parse_args() -> Cfg {
    let mut c = Cfg { map: None, mini: false, fps: 0, uncapped: false, on_top: true, exit_after: 0.0, bench: false, selftest: false, show: String::new(), max_h: 720 };
    let a: Vec<String> = std::env::args().skip(1).collect();
    let mut i = 0;
    while i < a.len() {
        match a[i].as_str() {
            "--map" => {
                i += 1;
                c.map = a.get(i).cloned();
            }
            "--mini" => c.mini = true,
            "--normal" => c.on_top = false,
            "--uncapped" => c.uncapped = true,
            "--bench" => c.bench = true,
            "--selftest" => c.selftest = true,
            "--show" => {
                i += 1;
                c.show = a.get(i).cloned().unwrap_or_default();
            }
            "--exit-after" => {
                i += 1;
                c.exit_after = a.get(i).and_then(|s| s.parse().ok()).unwrap_or(0.0);
            }
            "--fps" => {
                i += 1;
                c.fps = a.get(i).and_then(|s| s.parse().ok()).unwrap_or(0);
            }
            "--max-height" => {
                i += 1;
                c.max_h = a.get(i).and_then(|s| s.parse().ok()).unwrap_or(720);
            }
            "--help" | "-h" => {
                println!("cw_view [--map ID] [--mini] [--normal] [--fps N] [--max-height N] [--normal-priority] [--uncapped] [--bench --exit-after S] [--selftest]\n  Left click selects; right-drag looks (free camera); WASD QE move; F follow the game; M side panel; Esc quit.\n  Xbox controller (free camera): left stick fly, right stick look, RT/LT up/down, RB fast, LB slow, A select the middle, B clear, Y menu, View follow.\n  Ctrl+Shift+F/M/1-5/B/Q work while the game has focus.");
                std::process::exit(0);
            }
            _ => {}
        }
        i += 1;
    }
    c
}

struct Pipelines {
    solid: wgpu::RenderPipeline,
    ghost: wgpu::RenderPipeline,
    overlay: wgpu::RenderPipeline,
    lines: wgpu::RenderPipeline,
    points: wgpu::RenderPipeline,
    pointlist: wgpu::RenderPipeline,
    mask: wgpu::RenderPipeline,    // writes only alpha (the outline's cut-out)
    outline: wgpu::RenderPipeline, // draws where alpha is whole
}

struct Gpu {
    window: Arc<Window>,
    surface: wgpu::Surface<'static>,
    device: wgpu::Device,
    queue: wgpu::Queue,
    config: wgpu::SurfaceConfiguration,
    depth: wgpu::TextureView,
    pipes: Pipelines,
    globals: wgpu::Buffer,
    bind: wgpu::BindGroup,
    egui_renderer: egui_wgpu::Renderer,
    mat_pipe: mat::MatPipe,          // draws a model with its colour pictures ("Show materials")
    adapter_name: String,
}

struct App {
    cfg: Cfg,
    gpu: Option<Gpu>,
    scene: Option<Scene>,
    st: State,
    egui_ctx: egui::Context,
    egui_state: Option<egui_winit::State>,
    clip_seen: Option<String>,          // the clipboard text the UI and Windows last agreed on
    mat_gpu: std::collections::HashMap<usize, mat::MatGpu>,          // models read for "Show materials", on the graphics card
    test_mat: Option<Vec<String>>,          // test hook CW_VIEW_MATERIALS=model[,model]: show these with materials, save a screenshot, close
    test_stage: u8,
    test_frames: u32,
    game: Option<game::Game>,
    next_attach: Instant,
    pad: pad::Pad,
    pad_seen: Option<Instant>,          // when the controller last moved the camera (the aim mark shows for a few seconds)
    pad_sprint: bool,          // left stick clicked: fast until the stick is let go
    cam: Vec3,
    yaw: f32,
    pitch: f32,
    fov_y: f32,
    speed: f32,
    keys: std::collections::HashSet<KeyCode>,
    rmb: bool,
    lmb_down: Option<(f64, f64)>,
    cursor: (f64, f64),
    last_mouse: Option<(f64, f64)>,
    view_px: [f32; 4], // 3D viewport in pixels: x, y, w, h
    last_vp: Mat4,
    last_version: u64,
    dirty: bool,
    frames: u32,
    last_title: Instant,
    last_frame: Instant,
    start: Instant,
    last_tris: u64,
    last_draws: u32,
    cull_ms: f32,
    cpu_ms: f32,
    fps_now: f32,
    frame_ms: f32,
    err: Option<String>,
    hot_was: [bool; 10],
    last_top: Instant,
    follow_text: String,
    pending_pick: Option<(f64, f64)>,
    shown: Option<Frame>,
    shown_vp: Mat4,
    shown_eye: Vec3,
    hover: Option<Candidate>,
    last_hover: Instant,
    last_click: Option<(f64, f64)>,
    apply: Vec<Action>,
    cache_bytes: u64,
    pending_export: bool,
    buf: Option<Buffers>,
    loader: Option<Loader>,
    load_msg: String,
    saved_last: qol::Saved,
    last_save: Instant,
}

/// The map is read and turned into GPU buffers on a worker thread so the window stays alive and responsive.
struct Loader {
    rx: std::sync::mpsc::Receiver<anyhow::Result<(Scene, Buffers, u64)>>,
    t0: Instant,
}

#[cfg(windows)]
fn mem_mb() -> (f32, f32) {
    use windows::Win32::System::ProcessStatus::{GetProcessMemoryInfo, PROCESS_MEMORY_COUNTERS_EX};
    use windows::Win32::System::Threading::GetCurrentProcess;
    unsafe {
        let mut c = PROCESS_MEMORY_COUNTERS_EX::default();
        c.cb = std::mem::size_of::<PROCESS_MEMORY_COUNTERS_EX>() as u32;
        if GetProcessMemoryInfo(GetCurrentProcess(), &mut c as *mut _ as *mut _, c.cb).is_ok() {
            return (c.WorkingSetSize as f32 / 1048576.0, c.PrivateUsage as f32 / 1048576.0);
        }
    }
    (0.0, 0.0)
}
#[cfg(not(windows))]
fn mem_mb() -> (f32, f32) {
    (0.0, 0.0)
}

fn dir_size(p: &std::path::Path) -> u64 {
    let mut total = 0;
    let mut stack = vec![p.to_path_buf()];
    while let Some(d) = stack.pop() {
        if let Ok(rd) = std::fs::read_dir(&d) {
            for e in rd.flatten() {
                match e.metadata() {
                    Ok(m) if m.is_dir() => stack.push(e.path()),
                    Ok(m) => total += m.len(),
                    _ => {}
                }
            }
        }
    }
    total
}

fn make_depth(device: &wgpu::Device, w: u32, h: u32) -> wgpu::TextureView {
    device
        .create_texture(&wgpu::TextureDescriptor {
            label: Some("depth"),
            size: wgpu::Extent3d { width: w.max(1), height: h.max(1), depth_or_array_layers: 1 },
            mip_level_count: 1,
            sample_count: 1,
            dimension: wgpu::TextureDimension::D2,
            format: wgpu::TextureFormat::Depth32Float,
            usage: wgpu::TextureUsages::RENDER_ATTACHMENT,
            view_formats: &[],
        })
        .create_view(&Default::default())
}

const INST_ATTRS: [wgpu::VertexAttribute; 4] = wgpu::vertex_attr_array![1 => Float32x3, 2 => Float32, 3 => Float32x4, 4 => Uint32];
const VERT_ATTRS: [wgpu::VertexAttribute; 1] = wgpu::vertex_attr_array![0 => Float32x3];
const PT_ATTRS: [wgpu::VertexAttribute; 3] = wgpu::vertex_attr_array![0 => Float32x3, 1 => Float32, 2 => Uint32];

fn inst_layout() -> wgpu::VertexBufferLayout<'static> {
    wgpu::VertexBufferLayout { array_stride: std::mem::size_of::<Inst>() as u64, step_mode: wgpu::VertexStepMode::Instance, attributes: &INST_ATTRS }
}

fn make_pipelines(device: &wgpu::Device, layout: &wgpu::PipelineLayout, shader: &wgpu::ShaderModule, format: wgpu::TextureFormat) -> Pipelines {
    let depth = |write: bool, cmp: wgpu::CompareFunction| Some(wgpu::DepthStencilState { format: wgpu::TextureFormat::Depth32Float, depth_write_enabled: write, depth_compare: cmp, stencil: Default::default(), bias: Default::default() });
    let mesh = |label: &str, topo: wgpu::PrimitiveTopology, fs: &str, write: bool, cmp: wgpu::CompareFunction, blend: Option<wgpu::BlendState>| {
        device.create_render_pipeline(&wgpu::RenderPipelineDescriptor {
            label: Some(label),
            layout: Some(layout),
            vertex: wgpu::VertexState {
                module: shader,
                entry_point: Some("vs"),
                compilation_options: Default::default(),
                buffers: &[wgpu::VertexBufferLayout { array_stride: 12, step_mode: wgpu::VertexStepMode::Vertex, attributes: &VERT_ATTRS }, inst_layout()],
            },
            primitive: wgpu::PrimitiveState { topology: topo, cull_mode: None, ..Default::default() },
            depth_stencil: depth(write, cmp),
            multisample: Default::default(),
            fragment: Some(wgpu::FragmentState { module: shader, entry_point: Some(fs), compilation_options: Default::default(), targets: &[Some(wgpu::ColorTargetState { format, blend, write_mask: wgpu::ColorWrites::ALL })] }),
            multiview: None,
            cache: None,
        })
    };
    let points = device.create_render_pipeline(&wgpu::RenderPipelineDescriptor {
        label: Some("points"),
        layout: Some(layout),
        vertex: wgpu::VertexState {
            module: shader,
            entry_point: Some("vs_point"),
            compilation_options: Default::default(),
            buffers: &[wgpu::VertexBufferLayout { array_stride: std::mem::size_of::<PInst>() as u64, step_mode: wgpu::VertexStepMode::Instance, attributes: &PT_ATTRS }],
        },
        primitive: Default::default(),
        depth_stencil: depth(false, wgpu::CompareFunction::GreaterEqual),
        multisample: Default::default(),
        fragment: Some(wgpu::FragmentState { module: shader, entry_point: Some("fs_point"), compilation_options: Default::default(), targets: &[Some(format.into())] }),
        multiview: None,
        cache: None,
    });
    let special = |label: &str, vs: &str, fs: &str, blend: Option<wgpu::BlendState>, write_mask: wgpu::ColorWrites| {
        device.create_render_pipeline(&wgpu::RenderPipelineDescriptor {
            label: Some(label),
            layout: Some(layout),
            vertex: wgpu::VertexState {
                module: shader,
                entry_point: Some(vs),
                compilation_options: Default::default(),
                buffers: &[wgpu::VertexBufferLayout { array_stride: 12, step_mode: wgpu::VertexStepMode::Vertex, attributes: &VERT_ATTRS }, inst_layout()],
            },
            primitive: wgpu::PrimitiveState { topology: wgpu::PrimitiveTopology::TriangleList, cull_mode: None, ..Default::default() },
            depth_stencil: depth(false, wgpu::CompareFunction::Always),
            multisample: Default::default(),
            fragment: Some(wgpu::FragmentState { module: shader, entry_point: Some(fs), compilation_options: Default::default(), targets: &[Some(wgpu::ColorTargetState { format, blend, write_mask })] }),
            multiview: None,
            cache: None,
        })
    };
    // the outline shows only where the picture's alpha is still 1, and leaves that alpha as it is
    let where_alpha = wgpu::BlendState {
        color: wgpu::BlendComponent { src_factor: wgpu::BlendFactor::DstAlpha, dst_factor: wgpu::BlendFactor::OneMinusDstAlpha, operation: wgpu::BlendOperation::Add },
        alpha: wgpu::BlendComponent { src_factor: wgpu::BlendFactor::Zero, dst_factor: wgpu::BlendFactor::One, operation: wgpu::BlendOperation::Add },
    };
    Pipelines {
        mask: special("outline mask", "vs", "fs_mask", None, wgpu::ColorWrites::ALPHA),
        outline: special("outline", "vs_outline", "fs_outline", Some(where_alpha), wgpu::ColorWrites::ALL),
        solid: mesh("solid", wgpu::PrimitiveTopology::TriangleList, "fs", true, wgpu::CompareFunction::Greater, None),
        ghost: mesh("ghost", wgpu::PrimitiveTopology::TriangleList, "fs_flat", false, wgpu::CompareFunction::Greater, Some(wgpu::BlendState::ALPHA_BLENDING)),
        overlay: mesh("overlay", wgpu::PrimitiveTopology::TriangleList, "fs_flat", false, wgpu::CompareFunction::Always, Some(wgpu::BlendState::ALPHA_BLENDING)),
        lines: mesh("lines", wgpu::PrimitiveTopology::LineList, "fs_flat", false, wgpu::CompareFunction::Greater, Some(wgpu::BlendState::ALPHA_BLENDING)),
        points,
        pointlist: mesh("pointlist", wgpu::PrimitiveTopology::PointList, "fs_flat", false, wgpu::CompareFunction::Greater, None),
    }
}

impl App {
    fn init_gpu(&mut self, el: &ActiveEventLoop) -> anyhow::Result<()> {
        // size the window to the screen (never larger than it)
        let (mw, mh) = el.primary_monitor().map(|m| (m.size().width as f32, m.size().height as f32)).unwrap_or((1920.0, 1080.0));
        let (mut ww, mut wh) = if self.cfg.mini { ((mw * 0.5).clamp(720.0, 1100.0), (mh * 0.5).clamp(420.0, 700.0)) } else { (mw * 0.8, mh * 0.8) };
        // The viewer runs beside the game: nothing is drawn above --max-height (default 720 lines, 16:9), whatever the screen is.
        let cap = if self.cfg.max_h > 0 { Some(((self.cfg.max_h as f32 * 16.0 / 9.0).round(), self.cfg.max_h as f32)) } else { None };
        if let Some((cw, ch)) = cap {
            ww = ww.min(cw);
            wh = wh.min(ch);
        }
        let mut attrs = Window::default_attributes()
            .with_title("cw_view")
            .with_inner_size(PhysicalSize::new(ww as u32, wh as u32))
            .with_active(!self.cfg.on_top)
            .with_window_level(if self.cfg.on_top { WindowLevel::AlwaysOnTop } else { WindowLevel::Normal });
        if let Some((cw, ch)) = cap {
            attrs = attrs.with_max_inner_size(PhysicalSize::new(cw as u32, ch as u32));
        }
        let window = Arc::new(el.create_window(attrs)?);
        #[cfg(windows)]
        overlay::set(&window, self.cfg.on_top);
        let instance = wgpu::Instance::default();
        let surface = instance.create_surface(window.clone())?;
        let adapter = pollster::block_on(instance.request_adapter(&wgpu::RequestAdapterOptions {
            power_preference: wgpu::PowerPreference::HighPerformance, // the NVIDIA card on hybrid laptops, not the Intel chip
            compatible_surface: Some(&surface),
            force_fallback_adapter: false,
        }))
        .ok_or_else(|| anyhow::anyhow!("no graphics adapter"))?;
        let info = adapter.get_info();
        let (device, queue) = pollster::block_on(adapter.request_device(&wgpu::DeviceDescriptor { label: None, required_features: wgpu::Features::empty(), required_limits: adapter.limits(), memory_hints: wgpu::MemoryHints::Performance }, None))?;
        let size = window.inner_size();
        let mut config = surface.get_default_config(&adapter, size.width.max(1), size.height.max(1)).ok_or_else(|| anyhow::anyhow!("surface not supported"))?;
        let caps = surface.get_capabilities(&adapter);
        if caps.usages.contains(wgpu::TextureUsages::COPY_SRC) {
            config.usage |= wgpu::TextureUsages::COPY_SRC; // lets the screenshot button read the frame back
        }
        if let Some(f) = caps.formats.iter().find(|f| !f.is_srgb()) {
            config.format = *f; // colours are used as written (hex values from the web viewer)
        }
        config.present_mode = if self.cfg.uncapped { wgpu::PresentMode::Immediate } else { wgpu::PresentMode::AutoVsync };
        surface.configure(&device, &config);
        let depth = make_depth(&device, config.width, config.height);

        // load the map on a worker thread (read -> build GPU buffers); the window keeps running and shows progress
        {
            let (tx, rx) = std::sync::mpsc::channel();
            let wanted = self.cfg.map.clone();
            let (dev, t0) = (device.clone(), Instant::now());
            std::thread::spawn(move || {
                let r = (|| -> anyhow::Result<(Scene, Buffers, u64)> {
                    let root = data::cache_root();
                    let id = data::pick_map(&root, wanted.as_deref())?;
                    println!("loading {id} from {}", root.display());
                    let dir = root.join(&id);
                    let sz = std::thread::spawn(move || dir_size(&dir));
                    let map = data::load(&root, &id)?;
                    println!("loaded in {:.2}s: {} models, {} instances", t0.elapsed().as_secs_f32(), map.scene.models.len(), map.inst.len() / 8);
                    data::progress("Building GPU buffers…");
                    let (mut sc, buf) = build(&dev, map);
                    sc.play = sc.file.play;
                    println!("scene built at {:.2}s", t0.elapsed().as_secs_f32());
                    Ok((sc, buf, sz.join().unwrap_or(0)))
                })();
                let _ = tx.send(r);
            });
            self.loader = Some(Loader { rx, t0 });
        }

        let globals = device.create_buffer(&wgpu::BufferDescriptor { label: Some("globals"), size: std::mem::size_of::<Globals>() as u64, usage: wgpu::BufferUsages::UNIFORM | wgpu::BufferUsages::COPY_DST, mapped_at_creation: false });
        let bgl = device.create_bind_group_layout(&wgpu::BindGroupLayoutDescriptor {
            label: None,
            entries: &[wgpu::BindGroupLayoutEntry { binding: 0, visibility: wgpu::ShaderStages::VERTEX | wgpu::ShaderStages::FRAGMENT, ty: wgpu::BindingType::Buffer { ty: wgpu::BufferBindingType::Uniform, has_dynamic_offset: false, min_binding_size: None }, count: None }],
        });
        let bind = device.create_bind_group(&wgpu::BindGroupDescriptor { label: None, layout: &bgl, entries: &[wgpu::BindGroupEntry { binding: 0, resource: globals.as_entire_binding() }] });
        let layout = device.create_pipeline_layout(&wgpu::PipelineLayoutDescriptor { label: None, bind_group_layouts: &[&bgl], push_constant_ranges: &[] });
        let mat_pipe = mat::make_pipe(&device, &bgl, inst_layout(), config.format);
        let shader = device.create_shader_module(wgpu::ShaderModuleDescriptor { label: None, source: wgpu::ShaderSource::Wgsl(SHADER.into()) });
        let pipes = make_pipelines(&device, &layout, &shader, config.format);
        println!("GPU: {} ({:?}); surface {:?}", info.name, info.backend, config.format);

        let egui_renderer = egui_wgpu::Renderer::new(&device, config.format, None, 1, false);
        self.egui_state = Some(egui_winit::State::new(self.egui_ctx.clone(), egui::ViewportId::ROOT, &window, Some(window.scale_factor() as f32), window.theme(), None));
        let mut visuals = egui::Visuals::dark();
        visuals.window_shadow = egui::Shadow::NONE;
        visuals.panel_fill = egui::Color32::from_rgba_unmultiplied(28, 32, 39, 245);
        self.egui_ctx.set_visuals(visuals);

        self.gpu = Some(Gpu { window, surface, device, queue, config, depth, pipes, globals, bind, egui_renderer, mat_pipe, adapter_name: format!("{} ({:?})", info.name, info.backend) });
        Ok(())
    }

    /// Called once the worker has handed over the finished scene.
    fn finish_load(&mut self, sc: Scene, buf: Buffers, bytes: u64) {
        self.cache_bytes = bytes;
        self.mat_gpu.clear(); // model numbers belong to one map
        self.st.mat_on.clear();
        self.st.mat_ready.clear();
        self.st.mat_failed.clear();
        self.st.mat_queue.clear();
        self.st.mat_loading = None;
        qol::materials_kept(self.st.mat_kept.clone(), sc.id.clone(), false);
        self.buf = Some(buf);
        let mut sc = sc;
        sc.play = sc.file.play;
        self.st.world_cls_vis = WORLD_CLASSES.iter().map(|c| (c.0.to_string(), true)).collect();
        self.st.world_tech_vis = vec![true; sc.groups.techsets.len()];
        self.st.entity_classes = sc.entity_classes.iter().map(|c| (c.clone(), false)).collect();
        if let Some(sv) = self.scene.as_ref().and_then(|s| qol::load_saved(&s.map_dir)) {
            self.apply_saved(sv);
        }
        if let Some(sc) = self.scene.as_ref() {
            self.st.plans = qol::list_plans(&sc.map_dir);
        }
        self.saved_last = self.collect_saved();
        for w in self.cfg.show.split(',') {
            match w {
                "brush" => self.st.brushes = [true, true, true, false, false, false, false],
                "collision" => self.st.collision = true,
                "bo3coll" => { self.st.brushes[3] = true; self.st.brushes[4] = true; self.st.brushes[5] = true; self.st.brushes[6] = true; }
                "entities" => self.st.entity_classes.iter_mut().for_each(|c| c.1 = true),
                "markers" => self.st.markers = [true; 5],
                "wpoints" => self.st.world_points = true,
                "nofollow" => self.st.follow = false,
                _ => {}
            }
        }
        let [x0, y0, x1, _y1] = sc.play;
        self.cam = Vec3::new((x0 + x1) / 2.0, y0 - 1500.0, 1400.0);
        self.yaw = std::f32::consts::FRAC_PI_2;
        self.pitch = -0.35;
        self.scene = Some(sc);
        self.start = Instant::now();
        self.dirty = true;
        let (ws, pv) = mem_mb();
        println!("ready: working set {ws:.0} MB, private {pv:.0} MB");
    }

    fn poll_loader(&mut self) -> bool {
        let Some(l) = &self.loader else { return self.scene.is_some() };
        match l.rx.try_recv() {
            Ok(Ok((sc, buf, bytes))) => {
                println!("map ready {:.2}s after window", l.t0.elapsed().as_secs_f32());
                self.loader = None;
                self.finish_load(sc, buf, bytes);
                true
            }
            Ok(Err(e)) => {
                eprintln!("error: {e:#}");
                self.err = Some(format!("{e:#}"));
                self.load_msg = format!("Could not load the map: {e:#}");
                self.loader = None;
                false
            }
            Err(std::sync::mpsc::TryRecvError::Empty) => false,
            Err(_) => {
                self.loader = None;
                self.load_msg = "The loader stopped unexpectedly".into();
                false
            }
        }
    }

    /// Block until the map is loaded (selftest / headless use).
    fn wait_loader(&mut self) {
        while self.loader.is_some() {
            if self.poll_loader() {
                break;
            }
            std::thread::sleep(Duration::from_millis(10));
        }
    }

    /// Loading screen: the window is up at once, this shows what the worker is doing.
    fn render_loading(&mut self) {
        let msg = if self.loader.is_some() { data::PROGRESS.lock().map(|g| g.clone()).unwrap_or_default() } else { self.load_msg.clone() };
        let secs = self.loader.as_ref().map(|l| l.t0.elapsed().as_secs_f32()).unwrap_or(0.0);
        let failed = self.loader.is_none();
        let (Some(gpu), Some(es)) = (self.gpu.as_mut(), self.egui_state.as_mut()) else { return };
        let raw = es.take_egui_input(&gpu.window);
        let ppp = self.egui_ctx.pixels_per_point();
        let full = self.egui_ctx.run(raw, |ctx| {
            let h = ctx.screen_rect().height();
            egui::CentralPanel::default().frame(egui::Frame::none().fill(egui::Color32::from_rgb(20, 23, 28))).show(ctx, |ui| {
                ui.vertical_centered(|ui| {
                    ui.add_space(h * 0.36);
                    ui.heading("cw_view");
                    ui.add_space(10.0);
                    if !failed {
                        ui.spinner();
                        ui.add_space(6.0);
                    }
                    ui.label(egui::RichText::new(&msg).size(15.0));
                    if !failed {
                        ui.weak(format!("{secs:.1} s"));
                    } else {
                        ui.weak("Press Esc to close.");
                    }
                });
            });
        });
        let frame = match gpu.surface.get_current_texture() {
            Ok(fr) => fr,
            Err(_) => {
                gpu.surface.configure(&gpu.device, &gpu.config);
                return;
            }
        };
        let view = frame.texture.create_view(&Default::default());
        let mut enc = gpu.device.create_command_encoder(&Default::default());
        let paint = self.egui_ctx.tessellate(full.shapes, ppp);
        let screen = egui_wgpu::ScreenDescriptor { size_in_pixels: [gpu.config.width, gpu.config.height], pixels_per_point: ppp };
        for (id, delta) in &full.textures_delta.set {
            gpu.egui_renderer.update_texture(&gpu.device, &gpu.queue, *id, delta);
        }
        let extra = gpu.egui_renderer.update_buffers(&gpu.device, &gpu.queue, &mut enc, &paint, &screen);
        {
            let mut pass = enc
                .begin_render_pass(&wgpu::RenderPassDescriptor {
                    label: Some("loading"),
                    color_attachments: &[Some(wgpu::RenderPassColorAttachment { view: &view, resolve_target: None, ops: wgpu::Operations { load: wgpu::LoadOp::Clear(wgpu::Color { r: 0.078, g: 0.09, b: 0.11, a: 1.0 }), store: wgpu::StoreOp::Store } })],
                    depth_stencil_attachment: None,
                    timestamp_writes: None,
                    occlusion_query_set: None,
                })
                .forget_lifetime();
            gpu.egui_renderer.render(&mut pass, &paint, &screen);
        }
        for id in &full.textures_delta.free {
            gpu.egui_renderer.free_texture(id);
        }
        let mut cmds = extra;
        cmds.push(enc.finish());
        gpu.queue.submit(cmds);
        gpu.window.pre_present_notify();
        frame.present();
        es.handle_platform_output(&gpu.window, full.platform_output);
    }

    fn fwd_dir(&self) -> Vec3 {
        let (sy, cy) = self.yaw.sin_cos();
        let (sp, cp) = self.pitch.sin_cos();
        Vec3::new(cy * cp, sy * cp, sp)
    }

    fn set_fwd(&mut self, f: Vec3) {
        self.yaw = f.y.atan2(f.x);
        self.pitch = f.z.clamp(-1.0, 1.0).asin();
    }

    fn eye(&self) -> Vec3 {
        self.cam + Vec3::new(0.0, 0.0, if self.st.follow { self.st.eye_offset } else { 0.0 })
    }

    fn view_proj(&self, aspect: f32) -> Mat4 {
        let view = Mat4::look_to_rh(self.eye(), self.fwd_dir(), Vec3::Z);
        Mat4::perspective_infinite_reverse_rh(self.fov_y, aspect, 3.0) * view
    }

    fn update_camera(&mut self, dt: f32) {
        // ---- Xbox controller: buttons first; moving a stick while following switches to the free camera
        let pin = if self.st.pad_on { self.pad.poll() } else { None };
        if let Some(p) = pin {
            if p.down(pad::BACK) {
                self.st.follow = !self.st.follow;
                self.st.touch();
            }
            if p.down(pad::Y) {
                self.st.panel = !self.st.panel;
                self.st.touch();
            }
            if p.down(pad::B) {
                self.st.selected = None;
                self.st.cands.clear();
                self.dirty = true;
            }
            if p.down(pad::DPAD_UP) {
                self.speed = (self.speed * 1.25).clamp(50.0, 40000.0);
                self.st.message = format!("free camera speed {:.0}", self.speed);
            }
            if p.down(pad::DPAD_DOWN) {
                self.speed = (self.speed / 1.25).clamp(50.0, 40000.0);
                self.st.message = format!("free camera speed {:.0}", self.speed);
            }
            if p.down(pad::A) {
                // select what is in the middle of the view, as a click there would
                let [vx, vy, vw, vh] = self.view_px;
                self.pending_pick = Some(((vx + vw * 0.5) as f64, (vy + vh * 0.5) as f64));
                self.pad_seen = Some(Instant::now());
                self.dirty = true;
            }
            if p.sticks_moving() && self.st.follow {
                self.st.follow = false;
                self.st.touch();
            }
        }
        if self.st.follow {
            if self.game.is_none() && Instant::now() >= self.next_attach {
                self.game = game::Game::attach();
                self.next_attach = Instant::now() + Duration::from_secs(2);
            }
            if let Some(g) = &self.game {
                match g.camera() {
                    Some(s) => {
                        if (s.pos - self.cam).length() > 0.05 || (s.fov_y - self.fov_y).abs() > 1e-4 || s.fwd.dot(self.fwd_dir()) < 0.999_999 {
                            self.dirty = true;
                        }
                        self.cam = s.pos;
                        self.fov_y = s.fov_y;
                        self.set_fwd(s.fwd);
                        self.follow_text = format!("live: x {:.0}  y {:.0}  z {:.0}   yaw {:.0}", s.pos.x, s.pos.y, s.pos.z, self.yaw.to_degrees());
                    }
                    None => {
                        self.follow_text = "waiting: camera block not valid (loading screen or menu?)".into();
                        if Instant::now() >= self.next_attach {
                            self.game = None;
                        }
                    }
                }
            } else {
                self.follow_text = "waiting for Cold War to run".into();
            }
            return;
        }
        self.follow_text = "off (free camera)".into();
        let (sy, cy) = self.yaw.sin_cos();
        let fwd = Vec3::new(cy, sy, 0.0);
        let right = Vec3::new(sy, -cy, 0.0);
        if let Some(p) = pin {
            if p.held(pad::L3) && (p.lx != 0.0 || p.ly != 0.0) {
                self.pad_sprint = true;
            }
            if p.lx == 0.0 && p.ly == 0.0 {
                self.pad_sprint = false;
            }
            if p.rx != 0.0 || p.ry != 0.0 {
                let inv = if self.st.pad_invert { -1.0 } else { 1.0 };
                self.yaw -= p.rx * self.st.pad_look * dt;
                self.pitch = (self.pitch + p.ry * inv * self.st.pad_look * 0.75 * dt).clamp(-1.5, 1.5);
                self.dirty = true;
            }
            // noclip-style: forward follows the look direction, sideways stays level, triggers go straight up / down
            let mv = self.fwd_dir() * p.ly + right * p.lx + Vec3::Z * (p.rt - p.lt);
            if mv != Vec3::ZERO {
                let mut mult = 1.0;
                if p.held(pad::RB) || self.pad_sprint {
                    mult *= 4.0;
                }
                if p.held(pad::LB) {
                    mult *= 0.25;
                }
                self.cam += mv * self.speed * mult * dt;
                self.dirty = true;
            }
            if p.sticks_moving() {
                self.pad_seen = Some(Instant::now());
                self.last_click = None; // A on the same screen spot after moving is a new pick, not "the next thing behind"
            }
        }
        let mut v = Vec3::ZERO;
        for k in &self.keys {
            match k {
                KeyCode::KeyW => v += fwd,
                KeyCode::KeyS => v -= fwd,
                KeyCode::KeyD => v += right,
                KeyCode::KeyA => v -= right,
                KeyCode::KeyE => v += Vec3::Z,
                KeyCode::KeyQ => v -= Vec3::Z,
                _ => {}
            }
        }
        if v != Vec3::ZERO {
            let fast = if self.keys.contains(&KeyCode::ShiftLeft) { 4.0 } else { 1.0 };
            self.cam += v.normalize() * self.speed * fast * dt;
            self.dirty = true;
        }
    }

    fn apply_action(&mut self, a: Action) {
        let Some(sc) = self.scene.as_ref() else { return };
        let st = &mut self.st;
        // collision picks: these keep the click box open (the title / button text follow the list)
        match &a {
            Action::PickToggle(e, hit) => {
                if let Some(k) = st.picks.iter().position(|(p, _)| p == e) {
                    st.picks.remove(k);
                    st.message = format!("Taken off the removal list ({} on it)", st.picks.len());
                } else {
                    st.picks.push((*e, *hit));
                    st.message = format!("Added to the removal list ({} on it): {}", st.picks.len(), picks::label(sc, *e));
                }
                let on = st.picks.iter().any(|(p, _)| p == e);
                if let Some(c) = st.selected.as_mut() {
                    if c.key == format!("bo3e{e}") {
                        let base = picks::label(sc, *e);
                        c.title = if on { format!("[on removal list] {base}") } else { base };
                        if let Some(b) = c.actions.first_mut() {
                            b.0 = if on { "Take off removal list  (X)".into() } else { "Add to removal list  (X)".into() };
                        }
                    }
                }
                self.dirty = true;
                return;
            }
            Action::CopyText(t) => {
                clip::set(t);
                st.message = "Copied to the clipboard".into();
                self.dirty = true;
                return;
            }
            _ => {}
        }
        match a {
            Action::PickToggle(..) | Action::CopyText(_) => {}
            Action::HideInstance(g) => {
                let mi = sc.model_of[g] as usize;
                let i = g - sc.file.models[mi].offset;
                st.hide(Hidden::Instance(g), format!("{} #{}", sc.file.models[mi].name, i + 1));
            }
            Action::HideModel(mi) => st.hide(Hidden::Model(mi), format!("all {}", sc.file.models[mi].name)),
            Action::Tint(mi) => {
                st.tint_model = if st.tint_model == Some(mi) { None } else { Some(mi) };
                st.touch();
            }
            Action::HideSurface(s) => st.hide(Hidden::Surface(s), format!("surface #{s}")),
            Action::HideMaterial(m) => {
                let n = sc.groups.surfaces.iter().filter(|s| s.mat == m).count();
                st.hide(Hidden::Material(m), format!("material {} ({n})", sc.groups.materials.get(m).map(|x| x.name.as_str()).unwrap_or("?")));
            }
            Action::HideEntity(e) => st.hide(Hidden::Entity(e), if sc.entities[e].name.is_empty() { sc.entities[e].cls.clone() } else { sc.entities[e].name.clone() }),
            Action::HideEntityClass(k) => {
                if let Some(ci) = sc.entity_classes.iter().position(|c| *c == k) {
                    st.hide(Hidden::EntityClass(ci), format!("entities: {k}"));
                }
            }
            Action::HideCollision(c) => st.hide(Hidden::Collision(c), format!("collision #{c}")),
            Action::HideLayer(n) => st.hide(Hidden::Layer(n.clone()), format!("layer: {n}")),
            Action::ExportModel(mi) => st.export_req = Some(vec![mi]),
        }
        st.selected = None;
        st.cands.clear();
        self.dirty = true;
    }

    // ---------------------------------------------------------------- quality of life
    fn push_nav(&mut self, pose: (Vec3, f32, f32)) {
        self.st.nav_back.push(pose);
        if self.st.nav_back.len() > 60 {
            self.st.nav_back.remove(0);
        }
        self.st.nav_fwd.clear();
    }

    fn set_pose(&mut self, eye: Vec3, yaw: f32, pitch: f32) {
        self.st.follow = false;
        self.cam = eye;
        self.yaw = yaw;
        self.pitch = pitch;
        self.dirty = true;
    }

    fn start_export(&mut self, v: Vec<usize>) {
        let Some(sc) = self.scene.as_ref() else { return };
        let names: Vec<String> = v.iter().filter_map(|&i| sc.file.models.get(i).map(|m| m.name.clone())).collect();
        if names.is_empty() {
            return;
        }
        qol::start_export(self.st.export_st.clone(), sc.id.clone(), names, self.st.export_batch, self.st.export_reverse, self.st.export_bo3);
    }

    fn handle_plan(&mut self, r: PlanReq) {
        let Some(sc) = self.scene.as_ref() else { return };
        let dir = sc.map_dir.clone();
        match r {
            PlanReq::Save(name) => {
                if name.trim().is_empty() {
                    self.st.message = "Type a name for the plan first".into();
                    return;
                }
                let mut hidden_instances: Vec<usize> = self.st.hide_inst.iter().copied().collect();
                hidden_instances.sort();
                let mut dropped: Vec<String> = self.st.drop.iter().map(|i| sc.file.models[*i].name.clone()).collect();
                dropped.sort();
                let plan = qol::Plan { dropped_models: dropped, hidden_instances, rad: self.st.rad, thin: self.st.thin, apply_all: self.st.apply_all, count_splines: self.st.count_splines, class_vis: self.st.class_vis.to_vec() };
                self.st.message = if qol::save_plan(&dir, &name, &plan) { format!("Saved plan '{}'", name.trim()) } else { "Could not save the plan".into() };
                self.st.plans = qol::list_plans(&dir);
            }
            PlanReq::Load(name) => {
                let Some(p) = qol::load_plan(&dir, &name) else {
                    self.st.message = format!("Could not read plan '{name}'");
                    return;
                };
                self.st.push_undo();
                let idx: std::collections::HashMap<&str, usize> = sc.file.models.iter().enumerate().map(|(i, m)| (m.name.as_str(), i)).collect();
                let n_inst = sc.inst_src.len() / 8;
                self.st.drop = p.dropped_models.iter().filter_map(|n| idx.get(n.as_str()).copied()).collect();
                self.st.hide_inst = p.hidden_instances.iter().copied().filter(|g| *g < n_inst).collect();
                self.st.rad = p.rad;
                self.st.thin = p.thin;
                self.st.apply_all = p.apply_all;
                self.st.count_splines = p.count_splines;
                if p.class_vis.len() == self.st.class_vis.len() {
                    for (i, v) in p.class_vis.iter().enumerate() {
                        self.st.class_vis[i] = *v;
                    }
                }
                self.st.hidden.retain(|h| !matches!(h.kind, Hidden::Model(_) | Hidden::Instance(_)));
                let mut drops: Vec<usize> = self.st.drop.iter().copied().collect();
                drops.sort();
                for i in drops {
                    self.st.hidden.push(HiddenEntry { kind: Hidden::Model(i), label: format!("all {}", sc.file.models[i].name) });
                }
                let mut hi: Vec<usize> = self.st.hide_inst.iter().copied().collect();
                hi.sort();
                for g in hi {
                    let mi = sc.model_of[g] as usize;
                    self.st.hidden.push(HiddenEntry { kind: Hidden::Instance(g), label: format!("{} #{}", sc.file.models[mi].name, g - sc.file.models[mi].offset + 1) });
                }
                self.st.touch();
                self.st.message = format!("Loaded plan '{name}'");
            }
            PlanReq::Delete(name) => {
                qol::delete_plan(&dir, &name);
                self.st.plans = qol::list_plans(&dir);
            }
        }
    }

    fn collect_saved(&self) -> qol::Saved {
        qol::Saved {
            models: Some(self.st.models),
            terrain: Some(self.st.terrain),
            world: Some(self.st.world),
            splines: Some(self.st.splines),
            class_vis: self.st.class_vis.to_vec(),
            markers: self.st.markers.to_vec(),
            d0: self.st.d0,
            d1: self.st.d1,
            draw_dist: self.st.draw_dist,
            rad: self.st.rad,
            thin: self.st.thin,
            apply_all: self.st.apply_all,
            ph_mode: self.st.ph_mode,
            ph_scale: self.st.ph_scale,
            color_by: self.st.color_by,
            sel_style: self.st.sel_style,
            tab: self.st.tab,
            export_batch: self.st.export_batch,
            bookmarks: self.st.bookmarks.clone(),
            pad_off: !self.st.pad_on,
            pad_invert: self.st.pad_invert,
            pad_look: self.st.pad_look,
        }
    }

    fn apply_saved(&mut self, s: qol::Saved) {
        if let Some(v) = s.models { self.st.models = v; }
        if let Some(v) = s.terrain { self.st.terrain = v; }
        if let Some(v) = s.world { self.st.world = v; }
        if let Some(v) = s.splines { self.st.splines = v; }
        if s.class_vis.len() == self.st.class_vis.len() {
            for (i, v) in s.class_vis.iter().enumerate() {
                self.st.class_vis[i] = *v;
            }
        }
        if s.markers.len() == self.st.markers.len() {
            for (i, v) in s.markers.iter().enumerate() {
                self.st.markers[i] = *v;
            }
        }
        if s.d0 > 0.0 && s.d1 > 0.0 { self.st.d0 = s.d0; self.st.d1 = s.d1; }
        if s.draw_dist > 0.0 { self.st.draw_dist = s.draw_dist; }
        if s.rad > 0.0 { self.st.rad = s.rad; }
        self.st.thin = s.thin;
        self.st.apply_all = s.apply_all;
        self.st.ph_mode = s.ph_mode;
        if s.ph_scale > 0.0 { self.st.ph_scale = s.ph_scale; }
        self.st.color_by = s.color_by;
        self.st.sel_style = s.sel_style.min(1);
        self.st.pad_on = !s.pad_off;
        self.st.pad_invert = s.pad_invert;
        if s.pad_look > 0.0 { self.st.pad_look = s.pad_look; }
        if s.tab < ui::TABS.len() { self.st.tab = s.tab; }
        self.st.export_batch = s.export_batch;
        self.st.bookmarks = s.bookmarks;
    }

    /// Remember layers, distances, cuts and bookmarks for this map (<cache>/<map>/viewer/viewer_state.json).
    fn save_settings(&mut self) {
        let Some(sc) = self.scene.as_ref() else { return };
        let now = self.collect_saved();
        if now != self.saved_last {
            qol::save_saved(&sc.map_dir, &now);
            self.saved_last = now;
        }
    }

    fn autosave(&mut self) {
        if self.last_save.elapsed() > Duration::from_secs(15) {
            self.last_save = Instant::now();
            self.save_settings();
            self.write_export_exclude();          // kept current, so an export started from the Map Kit page leaves out the same things
        }
    }

    /// What is hidden in the viewer, for the Black Ops 3 export, which leaves it out (<cache>/<map>/viewer/export_exclude.json):
    /// models that are hidden, dropped from the budget or of a class that is switched off, and single placements that are hidden.
    fn write_export_exclude(&self) {
        let Some(sc) = self.scene.as_ref() else { return };
        let st = &self.st;
        let mut models: Vec<String> = Vec::new();
        let mut placements = Vec::new();
        if !st.export_include_hidden {
            for (mi, m) in sc.file.models.iter().enumerate() {
                if st.drop.contains(&mi) || st.is_hidden(&Hidden::Model(mi)) || !st.class_vis[sc.models[mi].cls] {
                    models.push(m.name.clone());
                }
            }
            for g in st.hide_inst.iter() {
                let mi = sc.model_of.get(*g).copied().unwrap_or(0) as usize;
                if let (Some(m), Some(p)) = (sc.file.models.get(mi), sc.inst_src.get(g * 8..g * 8 + 3)) {
                    placements.push(serde_json::json!([m.name, p[0], p[1], p[2]]));
                }
            }
        }
        let v = serde_json::json!({ "schema": "cw-mapkit-export-exclude-v1", "models": models, "placements": placements });
        let _ = std::fs::write(sc.map_dir.join("export_exclude.json"), serde_json::to_vec(&v).unwrap_or_default());
    }

    fn export_keep(&mut self) {
        let Some(sc) = self.scene.as_ref() else { return };
        let mut keep = serde_json::Map::new();
        for (mi, m) in sc.file.models.iter().enumerate() {
            if !self.st.models || !self.st.class_vis[sc.models[mi].cls] || self.st.drop.contains(&mi) {
                continue;
            }
            let ids: Vec<usize> = (0..m.count).filter(|i| sc.mask.get(m.offset + i).copied().unwrap_or(false)).collect();
            keep.insert(m.name.clone(), if ids.len() == m.count { serde_json::json!("all") } else { serde_json::json!(ids) });
        }
        let dropped: Vec<&String> = self.st.drop.iter().map(|i| &sc.file.models[*i].name).collect();
        let v = serde_json::json!({ "radius": self.st.rad, "thin": self.st.thin, "applyAll": self.st.apply_all, "dropped": dropped, "keep": keep });
        let p = sc.map_dir.join("keep_list.json");
        self.st.message = match std::fs::write(&p, serde_json::to_vec(&v).unwrap_or_default()) {
            Ok(_) => format!("Saved {}", p.display()),
            Err(e) => format!("Could not save: {e}"),
        };
    }

    fn render(&mut self) {
        if self.gpu.is_none() || self.scene.is_none() {
            return;
        }
        let t_cpu = Instant::now();
        // ---- egui ----
        let (full, ppp) = {
            let gpu = self.gpu.as_ref().unwrap();
            let es = self.egui_state.as_mut().unwrap();
            let raw = es.take_egui_input(&gpu.window);
            let ppp = self.egui_ctx.pixels_per_point();
            let info = ui::Info {
                fps: self.fps_now,
                frame_ms: self.frame_ms,
                cpu_ms: self.cpu_ms,
                cull_ms: self.cull_ms,
                tris: self.last_tris,
                draws: self.last_draws,
                gpu: gpu.adapter_name.clone(),
                follow_text: self.follow_text.clone(),
                cache_bytes: self.cache_bytes,
                cache_path: self.scene.as_ref().unwrap().map_dir.parent().map(|p| p.display().to_string()).unwrap_or_default(),
                game_attached: self.game.is_some() && self.follow_text.starts_with("live"),
                pad_text: if self.st.pad_on { self.pad.status.clone() } else { "off".into() },
            };
            let aim_mark = !self.st.follow && self.pad_seen.map(|t| t.elapsed() < Duration::from_secs(8)).unwrap_or(false);
            let sc = self.scene.as_ref().unwrap();
            let st = &mut self.st;
            let mut out = ui::UiOut::default();
            let mut actions: Vec<Action> = Vec::new();
            let panel = st.panel;
            let hover_txt = self.hover.as_ref().map(|h| format!("{}   {:.1} m", h.title, h.dist * 0.0254));
            let cursor_pos = egui::pos2(self.cursor.0 as f32 / ppp, self.cursor.1 as f32 / ppp);
            let mut view_rect = egui::Rect::NOTHING;
            let full = self.egui_ctx.run(raw, |ctx| {
                ui::top_bar(ctx, st, sc, &info, &mut out);
                ui::status_bar(ctx, st, &info);
                if panel {
                    ui::side_panel(ctx, st, sc, &info, &mut out);
                }
                ui::inspector(ctx, st, sc, &mut actions);
                ui::help_window(ctx, st);
                if let Some(txt) = &hover_txt {
                    egui::Area::new(egui::Id::new("hover_tip")).order(egui::Order::Tooltip).fixed_pos(cursor_pos + egui::vec2(16.0, 18.0)).interactable(false).show(ctx, |ui| {
                        egui::Frame::popup(ui.style()).show(ui, |ui| {
                            ui.label(egui::RichText::new(txt).size(12.0));
                        });
                    });
                }
                view_rect = ctx.available_rect();
                if aim_mark {
                    // where A selects: the middle of the view
                    let c = view_rect.center();
                    let p = ctx.layer_painter(egui::LayerId::new(egui::Order::Foreground, egui::Id::new("pad_aim")));
                    let dark = egui::Stroke::new(3.0f32, egui::Color32::from_black_alpha(160));
                    let light = egui::Stroke::new(1.5f32, egui::Color32::from_white_alpha(230));
                    for s in [dark, light] {
                        p.line_segment([c - egui::vec2(9.0, 0.0), c + egui::vec2(9.0, 0.0)], s);
                        p.line_segment([c - egui::vec2(0.0, 9.0), c + egui::vec2(0.0, 9.0)], s);
                    }
                }
            });
            self.view_px = [view_rect.min.x * ppp, view_rect.min.y * ppp, view_rect.width() * ppp, view_rect.height() * ppp];
            self.apply.extend(actions);
            if out.clear_cache {
                if let Some(d) = sc.map_dir.parent().map(|p| p.to_path_buf()) {
                    // only ever delete a cw_<hash> map folder that sits in a folder called "cache"
                    let ok = d.file_name().map(|n| n.to_string_lossy().starts_with("cw_")).unwrap_or(false) && d.parent().and_then(|p| p.file_name()).map(|n| n == "cache").unwrap_or(false);
                    if ok {
                        let _ = std::fs::remove_dir_all(&d);
                        std::process::exit(0);
                    }
                }
            }
            if out.toggle_top {
                self.cfg.on_top = st.on_top;
                let g = self.gpu.as_ref().unwrap();
                g.window.set_window_level(if st.on_top { WindowLevel::AlwaysOnTop } else { WindowLevel::Normal });
                #[cfg(windows)]
                overlay::set(&g.window, st.on_top);
            }
            if out.open_launcher {
                let _ = std::process::Command::new("cmd").args(["/C", "start", "", "http://127.0.0.1:8770/"]).spawn();
            }
            if out.open_web {
                let id = sc.id.clone();
                let _ = std::process::Command::new("cmd").args(["/C", "start", "", &format!("http://127.0.0.1:8770/m/{id}/index.html")]).spawn();
            }
            if out.export_keep {
                self.pending_export = true;
            }
            (full, ppp)
        };
        if self.pending_export {
            self.pending_export = false;
            self.export_keep();
        }
        for a in std::mem::take(&mut self.apply) {
            self.apply_action(a);
        }
        if let Some(v) = self.st.export_req.take() {
            self.start_export(v);
        }
        if let Some(kind) = self.st.export_kind_req.take() {
            self.write_export_exclude();
            if let Some(sc) = self.scene.as_ref() {
                qol::start_bo3_kind(self.st.export_st.clone(), sc.id.clone(), kind, self.st.export_dest.trim().to_string(), self.st.export_resume_folder.trim().to_string());
            }
            self.st.export_plan_asked = None;
        }
        // ---- "Show materials": one model after another is asked from the Map Kit server and put on the graphics card
        if self.st.mat_loading.is_none() && !self.st.mat_queue.is_empty() {
            let mi = self.st.mat_queue.remove(0);
            if !self.mat_gpu.contains_key(&mi) {
                if let Some((id, name)) = self.scene.as_ref().and_then(|sc| sc.file.models.get(mi).map(|m| (sc.id.clone(), m.name.clone()))) {
                    self.st.mat_failed.remove(&mi);
                    self.st.mat_loading = Some((mi, Instant::now()));
                    qol::fetch_materials(self.st.mat_result.clone(), self.st.mat_kept.clone(), id, name, mi);
                }
            }
        }
        let got = self.st.mat_result.lock().ok().and_then(|mut g| g.take());
        if let Some((mi, res)) = got {
            self.st.mat_loading = None;
            let built = match (res, self.gpu.as_ref()) {
                (Ok((bytes, from_disk)), Some(gpu)) => mat::build(&gpu.device, &gpu.queue, &gpu.mat_pipe, &bytes, from_disk),
                (Err(e), _) => Err(e),
                _ => Err("the graphics card is not ready".into()),
            };
            match built {
                Ok((g, info)) => {
                    self.mat_gpu.insert(mi, g);
                    self.st.mat_ready.insert(mi, info);
                }
                Err(e) => {
                    self.st.mat_failed.insert(mi, e); // said in the click box, in red: the model stays as it was
                    self.st.mat_on.remove(&mi);
                }
            }
            self.dirty = true;
        }
        if self.st.mat_loading.is_some() {
            self.dirty = true; // keeps the seconds counting and the answer looked for
        }
        if std::mem::take(&mut self.st.mat_clear_req) {
            self.mat_gpu.clear();
            self.st.mat_on.clear();
            self.st.mat_ready.clear();
            self.st.mat_failed.clear();
            self.st.mat_queue.clear();
            if let Some(sc) = self.scene.as_ref() {
                qol::materials_kept(self.st.mat_kept.clone(), sc.id.clone(), true);
            }
            self.dirty = true;
        }
        // test hook (CW_VIEW_MATERIALS): show the named models with their materials, look at the first, save a screenshot, close
        if self.test_mat.is_some() && self.scene.is_some() && self.test_stage < 3 {
            self.dirty = true;
            let names = self.test_mat.clone().unwrap_or_default();
            let sc = self.scene.as_ref().unwrap();
            let ids: Vec<usize> = names.iter().filter_map(|n| sc.file.models.iter().position(|m| m.name.eq_ignore_ascii_case(n))).collect();
            match self.test_stage {
                0 => {
                    println!("materials test: {} of {} models are placed on this map", ids.len(), names.len());
                    for mi in &ids {
                        self.st.mat_on.insert(*mi);
                        self.st.mat_queue.push(*mi);
                    }
                    if let Some(m) = ids.first().map(|mi| &sc.models[*mi]).filter(|m| m.count > 0) {
                        let o = m.offset * 8;
                        let p = glam::Vec3::new(sc.inst_src[o], sc.inst_src[o + 1], sc.inst_src[o + 2]);
                        let d = (m.radius * sc.inst_src[o + 7].abs().max(1e-3) * 2.4).clamp(30.0, 4000.0);
                        self.st.goto = Some((p + glam::Vec3::new(d * 0.7, -d * 0.7, d * 0.45), p));
                        self.st.follow = false;
                    }
                    if std::env::var("CW_VIEW_MATERIALS_ALONE").is_ok() {          // only the models: nothing in front of the one that is looked at
                        self.st.world = false;
                        self.st.terrain = false;
                        self.st.splines = false;
                        self.st.panel = false;
                        self.st.version += 1;
                    }
                    self.test_stage = 1;
                }
                1 => {
                    if self.st.mat_loading.is_none() && self.st.mat_queue.is_empty() {
                        for mi in &ids {
                            let said = match (self.st.mat_ready.get(mi), self.st.mat_failed.get(mi)) {
                                (Some(i), _) => format!("shown: {} surfaces, {} triangles, {} pictures, {} surfaces without a picture, {:.2} MB", i.surfaces, i.triangles, i.pictures.len(), i.without_picture.len(), i.gpu_bytes as f32 / 1048576.0),
                                (_, Some(e)) => format!("NOT SHOWN: {e}"),
                                _ => "nothing came back".into(),
                            };
                            println!("materials test: {} -> {}", sc.file.models[*mi].name, said);
                        }
                        self.test_stage = 2;
                        self.test_frames = 0;
                    }
                }
                _ => {
                    self.test_frames += 1;
                    if self.test_frames == 6 {
                        let [vx, vy, vw, vh] = self.view_px;
                        self.pending_pick = Some(((vx + vw * 0.5) as f64, (vy + vh * 0.5) as f64)); // what is in the middle of the view: its box opens
                    }
                    if self.test_frames == 30 {
                        self.st.shot_req = true;
                    }
                    if self.test_frames > 60 {
                        self.test_stage = 3;
                        self.cfg.exit_after = 0.001;
                    }
                }
            }
        }
        if let Some(which) = self.st.export_pick_req.take() {          // a folder window (the server shows it): the answer comes back into the field
            let slot = self.st.export_picked.clone();
            std::thread::spawn(move || {
                let title = if which == "dest" { "Where the export folders are made" } else { "The export to resume (its folder ends in _bo3_map)" };
                let r = qol::http_wait("POST", "/api/pick_folder", Some(&serde_json::json!({ "title": title }).to_string()), 900);
                let folder = r.and_then(|t| serde_json::from_str::<serde_json::Value>(&t).ok()).and_then(|v| v["folder"].as_str().map(|x| x.to_string())).unwrap_or_default();
                if !folder.is_empty() {
                    if let Ok(mut g) = slot.lock() {
                        *g = Some((which, folder));
                    }
                }
            });
        }
        let picked = self.st.export_picked.lock().ok().and_then(|mut g| g.take());
        if let Some((which, folder)) = picked {
            if which == "dest" {
                self.st.export_dest = folder;
            } else {
                self.st.export_resume_folder = folder;
            }
            self.st.export_plan_asked = None;
        }
        if let Some(folder) = self.st.export_open_req.take() {
            std::thread::spawn(move || {
                let _ = qol::http("POST", "/api/export_open_folder", Some(&serde_json::json!({ "folder": folder }).to_string()));
            });
        }
        if self.st.export_plan_want {          // the Export tab is open: keep its plan (destination, name, what can be resumed) fresh
            self.st.export_plan_want = false;
            let due = self.st.export_plan_asked.map(|t| t.elapsed() > Duration::from_secs(5)).unwrap_or(true);
            if due {
                self.st.export_plan_asked = Some(Instant::now());
                if let Some(sc) = self.scene.as_ref() {
                    let (slot, id, dest) = (self.st.export_plan.clone(), sc.id.clone(), self.st.export_dest.trim().to_string());
                    std::thread::spawn(move || {
                        let r = qol::http("POST", "/api/export_plan", Some(&serde_json::json!({ "map_id": id, "dest": dest }).to_string()));
                        if let Ok(mut g) = slot.lock() {
                            *g = r;
                        }
                    });
                }
            }
        }
        if let Some(r) = self.st.plan_req.take() {
            self.handle_plan(r);
        }
        // ---- picking: against the frame that is on screen, with the camera that drew it ----
        let [vx0, vy0, vw0, vh0] = self.view_px;
        let over_ui = self.egui_ctx.is_pointer_over_area() || self.egui_ctx.wants_pointer_input();
        let cur = self.cursor;
        let (cpx, cpy) = (cur.0 as f32 - vx0, cur.1 as f32 - vy0);
        let in_view = cpx >= 0.0 && cpy >= 0.0 && cpx < vw0 && cpy < vh0 && vw0 > 1.0 && vh0 > 1.0 && !over_ui;
        let run_pick = |app: &App, px: f32, py: f32| -> Vec<Candidate> {
            match (&app.shown, app.scene.as_ref()) {
                (Some(fr), Some(sc)) => pick::pick(&pick::PickInput { scene: sc, st: &app.st, frame: fr, vp: app.shown_vp, cam: app.shown_eye, ndc: (px / vw0 * 2.0 - 1.0, 1.0 - py / vh0 * 2.0), px: (px, py), size: (vw0, vh0) }),
                _ => Vec::new(),
            }
        };
        if let Some((cx, cy)) = self.pending_pick.take() {
            let (px, py) = (cx as f32 - vx0, cy as f32 - vy0);
            if px >= 0.0 && py >= 0.0 && px < vw0 && py < vh0 && vw0 > 1.0 && vh0 > 1.0 {
                if self.st.ruler {
                    // measuring: the nearest thing under the click is a ruler point
                    let cands = run_pick(self, px, py);
                    if let Some(c) = cands.first() {
                        let ndc = (px / vw0 * 2.0 - 1.0, 1.0 - py / vh0 * 2.0);
                        let p = self.shown_vp.inverse() * glam::Vec4::new(ndc.0, ndc.1, 1.0, 1.0);
                        let dir = ((p.truncate() / p.w) - self.shown_eye).normalize();
                        if self.st.ruler_pts.len() >= 2 {
                            self.st.ruler_pts.clear();
                        }
                        self.st.ruler_pts.push(self.shown_eye + dir * c.dist);
                    }
                    self.last_click = None;
                    self.hover = None;
                    self.dirty = true;
                } else {
                // clicking the same spot again steps to the next thing under the cursor
                let again = self.last_click.map(|(lx, ly)| ((lx - cx).powi(2) + (ly - cy).powi(2)).sqrt() < 5.0).unwrap_or(false) && self.st.cands.len() > 1;
                if again {
                    let cur_key = self.st.selected.as_ref().map(|c| c.key.clone());
                    let i = self.st.cands.iter().position(|c| Some(&c.key) == cur_key.as_ref()).map(|i| (i + 1) % self.st.cands.len()).unwrap_or(0);
                    self.st.selected = Some(self.st.cands[i].clone());
                } else {
                    let cands = run_pick(self, px, py);
                    self.st.selected = cands.first().cloned();
                    self.st.cands = cands;
                }
                self.last_click = Some((cx, cy));
                self.hover = None;
                }
            }
        } else if in_view && self.last_hover.elapsed() > Duration::from_millis(60) {
            self.last_hover = Instant::now();
            let cands = run_pick(self, cpx, cpy);
            self.hover = cands.into_iter().next();
        } else if !in_view {
            self.hover = None;
        }
        if self.st.shot_req {
            println!("screenshot requested");
        }
        let shot_dir: Option<std::path::PathBuf> = if std::mem::take(&mut self.st.shot_req) {
            self.scene.as_ref().and_then(|s| s.map_dir.ancestors().nth(3).map(|p| p.join("screenshots")))
        } else {
            None
        };
        // ---- 3D ----
        let [vx, vy, vw, vh] = self.view_px;
        let (vw, vh) = (vw.max(1.0), vh.max(1.0));
        let vp = self.view_proj(vw / vh);
        let eye = self.eye();
        let sc = self.scene.as_mut().unwrap();
        let mut f = sc.frame(&self.st, vp, eye);
        self.cull_ms = f.cull_ms;
        // collision picks (2026-12-04): everything on the removal list stays painted red
        for (e, _) in &self.st.picks {
            if let Some(r) = sc.bo3_elem_rec(*e) {
                let n = f.inst.len() as u32;
                f.inst.push(Inst { pos: [0.0; 3], scale: 1.0, quat: [0.0, 0.0, 0.0, 1.0], col: rgba(0xff2bd6, 200) });
                f.overlay.push((r, n, n + 1));
            }
        }
        if let Some(c) = &self.st.selected {
            let ident = |col: u32| Inst { pos: [0.0; 3], scale: 1.0, quat: [0.0, 0.0, 0.0, 1.0], col };
            match &c.highlight {
                Highlight::Bo3 { elem, hit } => {
                    if let Some(r) = sc.bo3_elem_rec(*elem) {
                        let n = f.inst.len() as u32;
                        f.inst.push(ident(rgba(0xffffff, 200)));
                        f.overlay.push((r, n, n + 1));
                    }
                    if let Some(el) = sc.bo3_elems.get(*elem) {
                        let (min, max) = (el.min, el.max);
                        for c in 0..8 {
                            f.points.push(PInst { pos: [if c & 1 == 0 { min[0] } else { max[0] }, if c & 2 == 0 { min[1] } else { max[1] }, if c & 4 == 0 { min[2] } else { max[2] }], size: 8.0, col: rgba(0xffffff, 255) });
                        }
                    }
                    f.points.push(PInst { pos: *hit, size: 11.0, col: rgba(0xffffff, 255) });
                }
                Highlight::Instance { model, inst } => {
                    let o = inst * 8;
                    let q = &sc.inst_src[o..o + 8];
                    let n = f.inst.len() as u32;
                    let at = |a: u8| Inst { pos: [q[0], q[1], q[2]], scale: q[7], quat: [q[3], q[4], q[5], q[6]], col: rgba(0xffe14d, a) };
                    if self.st.sel_style == 1 {          // an outline: cut-out, eight moved copies, alpha back
                        f.inst.push(at(0));
                        f.inst.extend((0..8u8).map(at));
                        f.inst.push(at(255));
                        f.outline.push((sc.models[*model].tiers[0], n));
                    } else if !(self.st.mat_on.contains(model) && self.st.mat_ready.contains_key(model)) {          // shown with its materials: not painted over
                        f.inst.push(at(150));
                        f.overlay.push((sc.models[*model].tiers[0], n, n + 1));
                    }
                }
                Highlight::Surface(si) => {
                    let n = f.inst.len() as u32;
                    f.inst.push(ident(rgba(0xffe14d, 150)));
                    f.overlay.push((sc.surfs[*si].rec, n, n + 1));
                }
                Highlight::Point(p) => f.points.push(PInst { pos: *p, size: 16.0, col: rgba(0xffe14d, 255) }),
                Highlight::Box { min, max } => {
                    for c in 0..8 {
                        f.points.push(PInst { pos: [if c & 1 == 0 { min[0] } else { max[0] }, if c & 2 == 0 { min[1] } else { max[1] }, if c & 4 == 0 { min[2] } else { max[2] }], size: 9.0, col: rgba(0xffe14d, 255) });
                    }
                }
                Highlight::Collision(ci) => {
                    let c9 = &sc.coll_inst[ci * 9..ci * 9 + 9];
                    if let Some(r) = sc.coll_lines.get(c9[0] as usize).and_then(|x| *x) {
                        let n = f.inst.len() as u32;
                        f.inst.push(Inst { pos: [c9[1], c9[2], c9[3]], scale: c9[8], quat: [c9[4], c9[5], c9[6], c9[7]], col: rgba(0xffe14d, 255) });
                        f.lines.push((r, n, n + 1));
                    }
                }
                Highlight::None => {}
            }
        }
        if let Some(h) = &self.hover {
            if self.st.selected.as_ref().map(|s| s.key != h.key).unwrap_or(true) {
                match &h.highlight {
                    Highlight::Instance { model, inst } => {
                        let o = inst * 8;
                        let q = &sc.inst_src[o..o + 8];
                        let n = f.inst.len() as u32;
                        let at = |a: u8| Inst { pos: [q[0], q[1], q[2]], scale: q[7], quat: [q[3], q[4], q[5], q[6]], col: rgba(0x7fd1ff, a) };
                        if self.st.sel_style == 1 {
                            f.inst.push(at(0));
                            f.inst.extend((0..8u8).map(at));
                            f.inst.push(at(255));
                            f.outline.push((sc.models[*model].tiers[0], n));
                        } else {
                            f.inst.push(at(90));
                            f.overlay.push((sc.models[*model].tiers[0], n, n + 1));
                        }
                    }
                    Highlight::Surface(si) => {
                        let n = f.inst.len() as u32;
                        f.inst.push(Inst { pos: [0.0; 3], scale: 1.0, quat: [0.0, 0.0, 0.0, 1.0], col: rgba(0x7fd1ff, 90) });
                        f.overlay.push((sc.surfs[*si].rec, n, n + 1));
                    }
                    Highlight::Point(p) => f.points.push(PInst { pos: *p, size: 14.0, col: rgba(0x7fd1ff, 255) }),
                    Highlight::Bo3 { elem, .. } => {
                        if let Some(r) = sc.bo3_elem_rec(*elem) {
                            let n = f.inst.len() as u32;
                            f.inst.push(Inst { pos: [0.0; 3], scale: 1.0, quat: [0.0, 0.0, 0.0, 1.0], col: rgba(0xffffff, 90) });
                            f.overlay.push((r, n, n + 1));
                        }
                    }
                    _ => {}
                }
            }
        }
        for p in &self.st.ruler_pts {
            f.points.push(PInst { pos: p.to_array(), size: 14.0, col: rgba(0x00ffcc, 255) });
        }
        if let [a, b] = self.st.ruler_pts.as_slice() {
            for k in 1..24 {
                f.points.push(PInst { pos: a.lerp(*b, k as f32 / 24.0).to_array(), size: 5.0, col: rgba(0x00ffcc, 255) });
            }
        }
        self.last_tris = f.tris;
        self.last_draws = f.draws;
        let gpu = self.gpu.as_mut().unwrap();
        let buf = self.buf.as_ref().unwrap();
        let n_inst = f.inst.len().min(buf.inst_cap);
        let n_pts = f.points.len().min(buf.pinst_cap);
        gpu.queue.write_buffer(&gpu.globals, 0, bytemuck::bytes_of(&Globals { view_proj: vp.to_cols_array_2d(), cam_pos: [eye.x, eye.y, eye.z, 0.0], viewport: [vw, vh, 2.5, 0.0] }));
        if n_inst > 0 {
            gpu.queue.write_buffer(&buf.inst, 0, bytemuck::cast_slice(&f.inst[..n_inst]));
        }
        if n_pts > 0 {
            gpu.queue.write_buffer(&buf.pinst, 0, bytemuck::cast_slice(&f.points[..n_pts]));
        }
        let frame = match gpu.surface.get_current_texture() {
            Ok(fr) => fr,
            Err(_) => {
                gpu.surface.configure(&gpu.device, &gpu.config);
                self.dirty = true;
                return;
            }
        };
        let view = frame.texture.create_view(&Default::default());
        let mut enc = gpu.device.create_command_encoder(&Default::default());
        {
            let mut pass = enc.begin_render_pass(&wgpu::RenderPassDescriptor {
                label: None,
                color_attachments: &[Some(wgpu::RenderPassColorAttachment { view: &view, resolve_target: None, ops: wgpu::Operations { load: wgpu::LoadOp::Clear(wgpu::Color { r: 0.078, g: 0.09, b: 0.11, a: 1.0 }), store: wgpu::StoreOp::Store } })],
                depth_stencil_attachment: Some(wgpu::RenderPassDepthStencilAttachment { view: &gpu.depth, depth_ops: Some(wgpu::Operations { load: wgpu::LoadOp::Clear(0.0), store: wgpu::StoreOp::Store }), stencil_ops: None }),
                timestamp_writes: None,
                occlusion_query_set: None,
            });
            let (fw, fh) = (gpu.config.width as f32, gpu.config.height as f32);
            let (vx2, vy2) = (vx.clamp(0.0, fw - 1.0), vy.clamp(0.0, fh - 1.0));
            let (vw2, vh2) = (vw.min(fw - vx2).max(1.0), vh.min(fh - vy2).max(1.0));
            pass.set_viewport(vx2, vy2, vw2, vh2, 0.0, 1.0);
            pass.set_scissor_rect(vx2 as u32, vy2 as u32, vw2 as u32, vh2 as u32);
            pass.set_bind_group(0, &gpu.bind, &[]);
            pass.set_vertex_buffer(0, buf.vbuf.slice(..));
            pass.set_vertex_buffer(1, buf.inst.slice(..));
            let cap = buf.inst_cap as u32;
            let tri = |pass: &mut wgpu::RenderPass, list: &[(MeshRec, u32, u32)]| {
                for (rec, s, e) in list {
                    if *e <= cap {
                        pass.draw_indexed(rec.first_index..rec.first_index + rec.index_count, rec.base_vertex, *s..*e);
                    }
                }
            };
            pass.set_index_buffer(buf.ibuf.slice(..), wgpu::IndexFormat::Uint32);
            pass.set_pipeline(&gpu.pipes.solid);
            if f.mat_skip.is_empty() {
                tri(&mut pass, &f.solid);
            } else {
                for (k, (rec, s, e)) in f.solid.iter().enumerate() {
                    if *e <= cap && !f.mat_skip.contains(&k) {
                        pass.draw_indexed(rec.first_index..rec.first_index + rec.index_count, rec.base_vertex, *s..*e);
                    }
                }
                // the models shown with their materials: the same placements, their own mesh with texture coordinates and pictures
                pass.set_pipeline(&gpu.mat_pipe.pipeline);
                for (mi, s, e) in &f.mat {
                    if let Some(mg) = self.mat_gpu.get(mi).filter(|_| *e <= cap) {
                        pass.set_vertex_buffer(0, mg.vbuf.slice(..));
                        pass.set_index_buffer(mg.ibuf.slice(..), wgpu::IndexFormat::Uint32);
                        for m in &mg.meshes {
                            pass.set_bind_group(1, &mg.binds[m.bind], &[]);
                            pass.draw_indexed(m.first_index..m.first_index + m.index_count, m.base_vertex, *s..*e);
                        }
                    }
                }
                pass.set_vertex_buffer(0, buf.vbuf.slice(..));
                pass.set_index_buffer(buf.ibuf.slice(..), wgpu::IndexFormat::Uint32);
            }
            pass.set_pipeline(&gpu.pipes.ghost);
            tri(&mut pass, &f.ghost);
            if let Some((base, count, n)) = f.world_points {
                pass.set_pipeline(&gpu.pipes.pointlist);
                pass.draw(base..base + count, n..n + 1);
            }
            pass.set_pipeline(&gpu.pipes.lines);
            pass.set_index_buffer(buf.lbuf.slice(..), wgpu::IndexFormat::Uint32);
            for (rec, s, e) in &f.lines {
                if *e <= cap {
                    pass.draw_indexed(rec.first_index..rec.first_index + rec.index_count, rec.base_vertex, *s..*e);
                }
            }
            pass.set_index_buffer(buf.ibuf.slice(..), wgpu::IndexFormat::Uint32);
            pass.set_pipeline(&gpu.pipes.overlay);
            tri(&mut pass, &f.overlay);
            for (rec, s) in &f.outline {          // each: its shape out of the alpha, the line around it, the alpha back
                if *s + 10 <= cap {
                    let range = rec.first_index..rec.first_index + rec.index_count;
                    pass.set_pipeline(&gpu.pipes.mask);
                    pass.draw_indexed(range.clone(), rec.base_vertex, *s..*s + 1);
                    pass.set_pipeline(&gpu.pipes.outline);
                    pass.draw_indexed(range.clone(), rec.base_vertex, *s + 1..*s + 9);
                    pass.set_pipeline(&gpu.pipes.mask);
                    pass.draw_indexed(range, rec.base_vertex, *s + 9..*s + 10);
                }
            }
            if n_pts > 0 {
                pass.set_pipeline(&gpu.pipes.points);
                pass.set_vertex_buffer(0, buf.pinst.slice(..));
                pass.draw(0..6, 0..n_pts as u32);
            }
        }
        // ---- egui over the top ----
        let paint = self.egui_ctx.tessellate(full.shapes, ppp);
        let screen = egui_wgpu::ScreenDescriptor { size_in_pixels: [gpu.config.width, gpu.config.height], pixels_per_point: ppp };
        for (id, delta) in &full.textures_delta.set {
            gpu.egui_renderer.update_texture(&gpu.device, &gpu.queue, *id, delta);
        }
        let extra = gpu.egui_renderer.update_buffers(&gpu.device, &gpu.queue, &mut enc, &paint, &screen);
        {
            let mut pass = enc
                .begin_render_pass(&wgpu::RenderPassDescriptor {
                    label: Some("egui"),
                    color_attachments: &[Some(wgpu::RenderPassColorAttachment { view: &view, resolve_target: None, ops: wgpu::Operations { load: wgpu::LoadOp::Load, store: wgpu::StoreOp::Store } })],
                    depth_stencil_attachment: None,
                    timestamp_writes: None,
                    occlusion_query_set: None,
                })
                .forget_lifetime();
            gpu.egui_renderer.render(&mut pass, &paint, &screen);
        }
        for id in &full.textures_delta.free {
            gpu.egui_renderer.free_texture(id);
        }
        let (fw, fh) = (gpu.config.width, gpu.config.height);
        let shot_bpr = (fw * 4 + 255) / 256 * 256;
        let shot_buf = shot_dir.as_ref().map(|_| gpu.device.create_buffer(&wgpu::BufferDescriptor { label: Some("screenshot"), size: (shot_bpr * fh) as u64, usage: wgpu::BufferUsages::MAP_READ | wgpu::BufferUsages::COPY_DST, mapped_at_creation: false }));
        if let Some(b) = &shot_buf {
            enc.copy_texture_to_buffer(
                wgpu::TexelCopyTextureInfo { texture: &frame.texture, mip_level: 0, origin: wgpu::Origin3d::ZERO, aspect: wgpu::TextureAspect::All },
                wgpu::TexelCopyBufferInfo { buffer: b, layout: wgpu::TexelCopyBufferLayout { offset: 0, bytes_per_row: Some(shot_bpr), rows_per_image: Some(fh) } },
                wgpu::Extent3d { width: fw, height: fh, depth_or_array_layers: 1 },
            );
        }
        let mut cmds = extra;
        cmds.push(enc.finish());
        gpu.queue.submit(cmds);
        if let (Some(b), Some(dir)) = (shot_buf, shot_dir) {
            let slice = b.slice(..);
            let (tx, rx) = std::sync::mpsc::channel();
            slice.map_async(wgpu::MapMode::Read, move |r| {
                let _ = tx.send(r);
            });
            gpu.device.poll(wgpu::Maintain::Wait);
            if rx.recv().map(|r| r.is_ok()).unwrap_or(false) {
                let bgra = matches!(gpu.config.format, wgpu::TextureFormat::Bgra8Unorm | wgpu::TextureFormat::Bgra8UnormSrgb);
                let data = slice.get_mapped_range();
                let mut rgba = Vec::with_capacity((fw * fh * 4) as usize);
                for y in 0..fh {
                    let row = &data[(y * shot_bpr) as usize..(y * shot_bpr + fw * 4) as usize];
                    for px in row.chunks_exact(4) {
                        if bgra {
                            rgba.extend_from_slice(&[px[2], px[1], px[0], 255]);
                        } else {
                            rgba.extend_from_slice(&[px[0], px[1], px[2], 255]);
                        }
                    }
                }
                drop(data);
                b.unmap();
                let secs = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).map(|d| d.as_secs()).unwrap_or(0);
                let label = self.scene.as_ref().and_then(|s| s.manifest["label"].as_str().map(|x| x.to_string())).unwrap_or_else(|| "map".into());
                let safe: String = label.chars().map(|c| if c.is_alphanumeric() { c } else { '_' }).collect();
                let path = dir.join(format!("{safe}_{secs}.png"));
                let _ = std::fs::create_dir_all(&dir);
                let ok = std::fs::File::create(&path)
                    .ok()
                    .and_then(|f| {
                        let mut enc = png::Encoder::new(std::io::BufWriter::new(f), fw, fh);
                        enc.set_color(png::ColorType::Rgba);
                        enc.set_depth(png::BitDepth::Eight);
                        enc.write_header().ok()?.write_image_data(&rgba).ok()
                    })
                    .is_some();
                self.st.message = if ok { format!("Saved screenshot {}", path.display()) } else { "Could not save the screenshot".into() };
                println!("{}", self.st.message);
            } else {
                println!("screenshot: could not read the frame back");
            }
        }
        self.cpu_ms = self.cpu_ms * 0.9 + t_cpu.elapsed().as_secs_f32() * 1000.0 * 0.1;
        if self.cfg.bench {
            gpu.device.poll(wgpu::Maintain::Wait);
        }
        gpu.window.pre_present_notify();
        frame.present();
        self.frames += 1;
        if let Some(es) = self.egui_state.as_mut() {
            es.handle_platform_output(&gpu.window, full.platform_output);
            let copied = es.clipboard_text();          // the UI copied something: give it to Windows
            if copied.is_some() && copied != self.clip_seen {
                clip::set(copied.as_deref().unwrap_or(""));
                self.clip_seen = copied;
            }
        }
        self.shown_vp = vp;
        self.shown_eye = eye;
        self.shown = Some(f);
        if full.viewport_output.values().any(|v| v.repaint_delay.is_zero()) {
            self.dirty = true;
        }
    }

    fn global_keys(&mut self, el: &ActiveEventLoop) {
        #[cfg(windows)]
        {
            let keys: [i32; 10] = [b'F' as i32, b'1' as i32, b'2' as i32, b'3' as i32, b'4' as i32, b'5' as i32, b'B' as i32, b'Q' as i32, b'M' as i32, 0];
            for (i, vk) in keys.iter().enumerate() {
                if *vk == 0 {
                    continue;
                }
                if overlay::chord(*vk, &mut self.hot_was[i]) {
                    self.dirty = true;
                    match i {
                        0 => self.st.follow = !self.st.follow,
                        1 => self.st.models = !self.st.models,
                        2 => self.st.terrain = !self.st.terrain,
                        3 => self.st.world = !self.st.world,
                        4 => self.st.splines = !self.st.splines,
                        5 => self.st.class_vis[1] = !self.st.class_vis[1],
                        6 => {
                            self.st.on_top = !self.st.on_top;
                            self.cfg.on_top = self.st.on_top;
                            if let Some(g) = &self.gpu {
                                g.window.set_window_level(if self.st.on_top { WindowLevel::AlwaysOnTop } else { WindowLevel::Normal });
                                overlay::set(&g.window, self.st.on_top);
                            }
                        }
                        7 => el.exit(),
                        8 => self.st.panel = !self.st.panel,
                        _ => {}
                    }
                    self.st.touch();
                }
            }
            if self.st.on_top && self.last_top.elapsed() > Duration::from_secs(1) {
                self.last_top = Instant::now();
                if let Some(g) = &self.gpu {
                    overlay::keep_on_top(&g.window);
                }
            }
        }
        let _ = el;
    }

    fn title(&mut self) {
        if self.last_title.elapsed() < Duration::from_secs(1) {
            return;
        }
        let secs = self.last_title.elapsed().as_secs_f32();
        self.fps_now = self.frames as f32 / secs;
        self.frame_ms = 1000.0 * secs / self.frames.max(1) as f32;
        if self.cfg.bench || self.cfg.exit_after > 0.0 {
            println!("{:.0} fps | {:.2}M tris | {} draws | cull {:.2} ms | CPU {:.2} ms | frame {:.2} ms | kept {}", self.fps_now, self.last_tris as f32 / 1e6, self.last_draws, self.cull_ms, self.cpu_ms, self.frame_ms, self.scene.as_ref().map(|s| s.kept_total).unwrap_or(0));
        }
        if let (Some(g), Some(sc)) = (self.gpu.as_ref(), self.scene.as_ref()) {
            g.window.set_title(&format!("cw_view {} | {:.0} fps | {:.2}M tris | {} draws", sc.id.trim_start_matches("cw_").chars().take(8).collect::<String>(), self.fps_now, self.last_tris as f32 / 1e6, self.last_draws));
        }
        self.frames = 0;
        self.last_title = Instant::now();
    }

    fn selftest_pick(&self, fr: &Frame, ndc: (f32, f32)) -> Vec<Candidate> {
        let (vw, vh) = (1000.0f32, 600.0f32);
        let vp = self.view_proj(vw / vh);
        let inp = pick::PickInput { scene: self.scene.as_ref().unwrap(), st: &self.st, frame: fr, vp, cam: self.eye(), ndc, px: ((ndc.0 * 0.5 + 0.5) * vw, (0.5 - ndc.1 * 0.5) * vh), size: (vw, vh) };
        pick::pick(&inp)
    }

    /// Headless checks of every function: filters, budget, picking of each kind of thing, and every hide / unhide action.
    /// Collision picks (2026-12-04): aim at a known piece of each bo3 layer, click the middle, it must name THAT piece; the removal list
    /// toggles and saves. Runs first in --selftest. Returns the number of failures.
    fn selftest_picks(&mut self) -> usize {
        let mut fails = 0;
        let mut check = |name: &str, ok: bool, detail: String| {
            println!("{} {}: {}", if ok { "PASS" } else { "FAIL" }, name, detail);
            if !ok {
                fails += 1;
            }
        };
        let (vw, vh) = (1000.0f32, 600.0f32);
        self.view_px = [0.0, 0.0, vw, vh];
        self.fov_y = 70f32.to_radians();
        // collision picks (2026-12-04): aim at a known piece of each bo3 layer, click the middle, it must name THAT piece; toggle it onto the
        // removal list and off again; save the list (to the temp folder) and read it back
        let n_el = self.scene.as_ref().map(|s| s.bo3_elems.len()).unwrap_or(0);
        if n_el == 0 {
            check("collision picks", true, "no bo3coll_elements.bin for this map (skipped)".into());
        } else {
            self.st.brushes = [false, false, false, true, true, true, true];
            self.st.touch();
            let targets: Vec<usize> = {
                let sc = self.scene.as_ref().unwrap();
                let mut t = Vec::new();
                for layer in 0..4u8 {
                    // a mid-sized piece of this layer (big enough to hit from 150 units, not a sky-sized plane)
                    if let Some(i) = sc.bo3_elems.iter().position(|e| {
                        let s = [e.max[0] - e.min[0], e.max[1] - e.min[1], e.max[2] - e.min[2]];
                        e.layer == layer && s.iter().all(|v| *v > 8.0) && s.iter().all(|v| *v < 400.0)
                    }) {
                        t.push(i);
                    }
                }
                t
            };
            for &ti in &targets {
                let (el, label) = {
                    let sc = self.scene.as_ref().unwrap();
                    (sc.bo3_elems[ti], picks::label(sc, ti))
                };
                // aim at the middle of the piece's first drawn triangle, straight at it from both sides (a bounding-box middle can be
                // empty air: thin tilted terrain sheets), then from a few slanted directions
                let (c, nrm) = {
                    let sc = self.scene.as_ref().unwrap();
                    let r = sc.bo3_elem_rec(ti).unwrap();
                    let v = |k: u32| Vec3::from(sc.vpos_cpu[(r.base_vertex as i64 + sc.idx_cpu[(r.first_index + k) as usize] as i64) as usize]);
                    let (a, b, cc) = (v(0), v(1), v(2));
                    ((a + b + cc) / 3.0, (b - a).cross(cc - a).normalize_or_zero())
                };
                let mut ok = false;
                let mut got = String::from("nothing hit");
                for dir in [-nrm, nrm, Vec3::new(1.0, 0.3, -0.4), Vec3::new(-1.0, 0.2, -0.4), Vec3::new(0.1, 0.1, -1.0)] {
                    if dir.length_squared() < 0.5 {
                        continue;
                    }
                    let d = dir.normalize();
                    self.cam = c - d * 150.0;
                    self.set_fwd(d);
                    let fr = {
                        let vp = self.view_proj(vw / vh);
                        let eye = self.eye();
                        self.scene.as_mut().unwrap().frame(&self.st, vp, eye)
                    };
                    let cands = self.selftest_pick(&fr, (0.0, 0.0));
                    let mine = cands.iter().find(|k| matches!(k.highlight, Highlight::Bo3 { elem, .. } if elem == ti));
                    if let Some(h) = mine.or_else(|| cands.iter().find(|k| matches!(k.highlight, Highlight::Bo3 { .. }))) {
                        if let Highlight::Bo3 { elem, hit } = h.highlight {
                            let sc = self.scene.as_ref().unwrap();
                            let e2 = &sc.bo3_elems[elem];
                            let inside = (0..3).all(|k| hit[k] >= e2.min[k] - 0.05 && hit[k] <= e2.max[k] + 0.05);
                            got = format!("{} ({} rows)", h.title, h.rows.len());
                            if elem == ti && inside && h.rows.len() >= 8 {
                                ok = true;
                                break;
                            }
                        }
                    }
                }
                check(&format!("pick names the piece (layer {})", el.layer), ok, format!("aimed at {label}; got {got}"));
            }
            if let Some(&ti) = targets.first() {
                self.apply_action(Action::PickToggle(ti, [0.0; 3]));
                let on = self.st.picks.iter().any(|(p, _)| *p == ti);
                self.apply_action(Action::PickToggle(ti, [0.0; 3]));
                let off = !self.st.picks.iter().any(|(p, _)| *p == ti);
                check("removal list toggles", on && off, format!("on {on}, off again {off}"));
                for &t in &targets {
                    self.st.picks.push((t, [1.0, 2.0, 3.0]));
                }
                let dir = std::env::temp_dir().join("cw_view_selftest_picks");
                let sc = self.scene.as_ref().unwrap();
                let saved = picks::save_to(&dir, sc, &self.st.picks);
                let back: Option<serde_json::Value> = saved.as_ref().ok().and_then(|p| std::fs::read(p).ok()).and_then(|b| serde_json::from_slice(&b).ok());
                let n_back = back.as_ref().and_then(|v| v["picks"].as_array().map(|a| a.len())).unwrap_or(0);
                check("removal list saves", n_back == targets.len(), format!("{} picks read back from {}", n_back, saved.map(|p| p.display().to_string()).unwrap_or_else(|e| e.to_string())));
                if let Some(v) = back {
                    println!("  saved list, first pick: {}", v["picks"][0]);
                }
                self.st.picks.clear();
            }
        }
        fails
    }

    fn selftest(&mut self) {
        let mut fails = self.selftest_picks();
        let mut check = |name: &str, ok: bool, detail: String| {
            println!("{} {}: {}", if ok { "PASS" } else { "FAIL" }, name, detail);
            if !ok {
                fails += 1;
            }
        };
        let (vw, vh) = (1000.0f32, 600.0f32);
        self.view_px = [0.0, 0.0, vw, vh];
        self.fov_y = 70f32.to_radians();
        // everything on, so every kind of thing can be found
        self.st.brushes = [true, true, true, false, false, false, false];          // the injected-collision layers (700k triangles) would make every test click crawl
        self.st.collision = true;
        self.st.markers = [true; 5];
        self.st.entity_classes.iter_mut().for_each(|c| c.1 = true);
        self.st.touch();
        let (x0, y0, x1, y1) = {
            let p = self.scene.as_ref().unwrap().play;
            (p[0], p[1], p[2], p[3])
        };
        let (cx, cy) = ((x0 + x1) / 2.0, (y0 + y1) / 2.0);
        {
            let vp = self.view_proj(vw / vh);
            let eye = self.eye();
            let sc = self.scene.as_mut().unwrap();
            let f = sc.frame(&self.st, vp, eye);
            let total = sc.inst_src.len() / 8;
            check("budget counts every placement", sc.kept_total == total, format!("kept {} of {}", sc.kept_total, total));
            check("frame builds draws", f.draws > 0 && f.tris > 0, format!("{} draws, {} tris", f.draws, f.tris));
        }
        let mut found: std::collections::HashMap<&'static str, Candidate> = Default::default();
        let spots = [(cx, cy, 400.0), (cx, cy - 1500.0, 900.0), (cx + 1200.0, cy, 300.0), (cx - 1200.0, cy + 800.0, 600.0), (cx, cy, 3000.0)];
        'outer: for (sx, sy, sz) in spots {
            for yawi in 0..12 {
                for pitchi in [-0.9f32, -0.45, -0.1, 0.2] {
                    self.cam = Vec3::new(sx, sy, sz);
                    self.yaw = yawi as f32 * std::f32::consts::TAU / 12.0;
                    self.pitch = pitchi;
                    let fr = {
                        let vp = self.view_proj(vw / vh);
                        let eye = self.eye();
                        self.scene.as_mut().unwrap().frame(&self.st, vp, eye)
                    };
                    for gx in -4..=4 {
                        for gy in -3..=3 {
                            for c in self.selftest_pick(&fr, (gx as f32 * 0.22, gy as f32 * 0.28)) {
                                let kind = match (&c.highlight, c.key.chars().next().unwrap_or(' ')) {
                                    (Highlight::Instance { .. }, _) => "model",
                                    (Highlight::Surface(_), _) => "world surface",
                                    (Highlight::Collision(_), _) => "collision",
                                    (Highlight::Box { .. }, _) => "entity box",
                                    (Highlight::Point(_), 'e') => "entity point",
                                    (Highlight::Point(_), _) => "marker",
                                    (_, 'b') => "brush layer",
                                    (_, 's') => "spline",
                                    (_, 't') => "terrain",
                                    _ => "other",
                                };
                                found.entry(kind).or_insert(c);
                            }
                        }
                    }
                    if found.len() >= 9 {
                        break 'outer;
                    }
                }
            }
        }
        for k in ["model", "world surface", "collision", "entity box", "entity point", "marker", "brush layer", "spline", "terrain"] {
            match found.get(k) {
                Some(c) => check(&format!("pick {k}"), !c.rows.is_empty() && !c.actions.is_empty(), format!("{} ({} info rows, {} actions)", c.title, c.rows.len(), c.actions.len())),
                None => {
                    let absent = match k {
                        "terrain" => self.scene.as_ref().map(|s| s.terrain_rec.is_none()).unwrap_or(false),
                        "brush layer" => self.scene.as_ref().map(|s| s.brush_layers.iter().enumerate().all(|(k, l)| l.fill.is_none() || !self.st.brushes[k])).unwrap_or(false),
                        "collision" => self.scene.as_ref().map(|s| s.coll_inst.is_empty()).unwrap_or(false),
                        "entity box" => self.scene.as_ref().map(|s| s.boxes.is_empty() || s.inst_src.len() / 8 < 2000).unwrap_or(false),
                        _ => false,
                    };
                    check(&format!("pick {k}"), absent, if absent { "this map has none (skipped)".into() } else { "never found with this map's data".into() })
                }
            }
        }
        // accuracy: the picker's nearest opaque hit must equal a brute-force ray cast over everything that was drawn
        {
            let mut seed = 12345u32;
            let mut rnd = move || {
                seed = seed.wrapping_mul(1664525).wrapping_add(1013904223);
                (seed >> 8) as f32 / 16777216.0
            };
            let (mut tested, mut wrong, mut model_first, mut surf_first) = (0, 0, 0, 0);
            for (sx, sy, sz, yaw) in [(cx, cy, 300.0, 0.3f32), (cx - 800.0, cy - 600.0, 200.0, 2.0), (cx + 900.0, cy + 500.0, 450.0, 4.0), (cx, cy - 1800.0, 700.0, 1.57)] {
                self.cam = Vec3::new(sx, sy, sz);
                self.yaw = yaw;
                self.pitch = -0.15;
                let vp = self.view_proj(vw / vh);
                let eye = self.eye();
                let fr = self.scene.as_mut().unwrap().frame(&self.st, vp, eye);
                for _ in 0..60 {
                    let ndc = (rnd() * 1.8 - 0.9, rnd() * 1.8 - 0.9);
                    let truth = pick::brute_nearest(self.scene.as_ref().unwrap(), &fr, vp, ndc);
                    let cands = self.selftest_pick(&fr, ndc);
                    let got = cands.iter().filter(|c| c.prio == 0 && matches!(c.key.chars().next(), Some('m') | Some('w') | Some('s') | Some('t')) && !c.key.starts_with("mk")).map(|c| c.dist).fold(f32::MAX, f32::min);
                    if let (Some(t), true) = (truth, got < f32::MAX) {
                        tested += 1;
                        if (t - got).abs() > 0.002 * t + 0.05 {
                            wrong += 1;
                        }
                        match cands.iter().find(|c| (c.dist - got).abs() < 1e-3).map(|c| c.key.chars().next().unwrap_or(' ')) {
                            Some('m') => model_first += 1,
                            Some('w') => surf_first += 1,
                            _ => {}
                        }
                    } else if truth.is_some() != (got < f32::MAX) {
                        tested += 1;
                        wrong += 1;
                    }
                }
            }
            check("picker agrees with brute-force ray cast on what is drawn", tested > 40 && wrong == 0, format!("{tested} rays, {wrong} disagreements ({model_first} landed on models, {surf_first} on world surfaces)"));
        }
        let n0 = self.scene.as_ref().unwrap().kept_total;
        if let Some(c) = found.get("model").cloned() {
            for (_, a) in c.actions.clone() {
                self.apply_action(a);
            }
            let sc = self.scene.as_mut().unwrap();
            sc.update_mask(&self.st);
            check("hide instance / hide model / tint", sc.kept_total < n0 && self.st.tint_model.is_some() && self.st.hidden.len() == 2, format!("kept {} -> {}, {} hidden entries", n0, sc.kept_total, self.st.hidden.len()));
        }
        for k in ["world surface", "collision", "entity box", "entity point", "marker", "brush layer", "spline", "terrain"] {
            if let Some(c) = found.get(k).cloned() {
                let before = self.st.hidden.len();
                for (_, a) in c.actions.clone() {
                    self.apply_action(a);
                }
                check(&format!("hide actions for {k}"), self.st.hidden.len() > before, format!("{} -> {} hidden entries", before, self.st.hidden.len()));
            }
        }
        if let Some(c) = found.get("world surface") {
            if let Highlight::Surface(si) = c.highlight {
                check("hidden surface is recorded", self.st.hide_surf.contains(&si), format!("surface #{si}"));
            }
        }
        let hidden_n = self.st.hidden.len();
        while !self.st.hidden.is_empty() {
            let i = self.st.hidden.len() - 1;
            self.st.unhide(i);
        }
        self.st.tint_model = None;
        let sc = self.scene.as_mut().unwrap();
        sc.update_mask(&self.st);
        check(
            &format!("unhide all ({hidden_n} entries)"),
            sc.kept_total == n0 && self.st.hide_surf.is_empty() && self.st.hide_ent.is_empty() && self.st.hide_coll.is_empty() && self.st.hide_mat.is_empty() && self.st.drop.is_empty() && self.st.hide_inst.is_empty() && self.st.terrain && self.st.splines && self.st.brushes[..3] == [true; 3],
            format!("kept back to {}", sc.kept_total),
        );
        self.st.rad = 4000.0;
        self.st.touch();
        self.scene.as_mut().unwrap().update_mask(&self.st);
        let cut = self.scene.as_ref().unwrap().kept_total;
        self.st.thin = 10;
        self.st.touch();
        self.scene.as_mut().unwrap().update_mask(&self.st);
        let thin = self.scene.as_ref().unwrap().kept_total;
        let has_foliage = self.scene.as_ref().map(|s| s.models.iter().any(|m| (m.cls == 1 || m.cls == 6) && m.count > 0)).unwrap_or(false);
        check("foliage radius cut, then thinning keeps more", !has_foliage || (cut < n0 && thin > cut), format!("all {n0} -> radius 4000: {cut} -> keep 1 in 10: {thin}"));
        self.st.rad = 140000.0;
        self.st.thin = 0;
        self.st.class_vis[1] = false;
        self.st.touch();
        self.scene.as_mut().unwrap().update_mask(&self.st);
        check("class filter", !has_foliage || self.scene.as_ref().unwrap().kept_total < n0, format!("foliage off: {}", self.scene.as_ref().unwrap().kept_total));
        // export plumbing: the request reaches the mapkit server and comes back with an answer (exported, or why not)
        {
            let name = self.scene.as_ref().map(|s| s.file.models[0].name.clone()).unwrap_or_default();
            let id = self.scene.as_ref().map(|s| s.id.clone()).unwrap_or_default();
            if qol::http("GET", "/api/export_status", None).is_none() {
                check("export request reaches the server", true, "mapkit server is not running (skipped)".into());
            } else {
                qol::start_export(self.st.export_st.clone(), id, vec![name], false, true, false);
                let t0 = Instant::now();
                loop {
                    std::thread::sleep(Duration::from_millis(300));
                    let s = self.st.export_st.lock().map(|g| g.clone()).unwrap_or_default();
                    if !(s.state == "starting" || s.state == "running") || t0.elapsed() > Duration::from_secs(60) {
                        check("export request reaches the server", s.state == "done" || (s.state == "failed" && !s.message.is_empty()), format!("{}: {}", s.state, s.message));
                        break;
                    }
                }
            }
        }
        // undo / redo of a hide
        {
            let before = self.st.drop.len();
            self.st.hide(Hidden::Model(0), "test".into());
            let hid = self.st.drop.contains(&0);
            self.st.undo_step();
            let undone = self.st.drop.len() == before;
            self.st.redo_step();
            let redone = self.st.drop.contains(&0);
            self.st.undo_step();
            check("undo and redo of a hide", hid && undone && redone && self.st.drop.len() == before, format!("hide {hid}, undo {undone}, redo {redone}"));
        }
        // stand-ins: drawn from far away (their placements hidden), hidden close up (their placements shown)
        let ph = self.scene.as_ref().and_then(|s| {
            let p = s.placeholders.first()?;
            let child = (0..s.ph_role.len()).find(|&g| s.ph_role[g] == 0)?; // a placement of stand-in 0
            Some((p.center, p.g, child, p.radius))
        });
        if let Some((pc, pg, child, pr)) = ph {
            self.st.class_vis = [true; 7];
            self.st.touch();
            self.scene.as_mut().unwrap().update_mask(&self.st);
            let old = self.st.draw_dist;
            self.st.draw_dist = 1.0e7;
            let mut drawn_at = |app: &mut App, eye: Vec3, gid: usize| -> bool {
                let vp = Mat4::perspective_infinite_reverse_rh(1.0, 1.6, 1.0) * Mat4::look_at_rh(eye, pc, Vec3::Z);
                let sc = app.scene.as_mut().unwrap();
                let mut fr = None;
                for _ in 0..3 {
                    fr = Some(sc.frame(&app.st, vp, eye)); // a few frames so the hysteresis settles
                }
                fr.unwrap().src.iter().any(|d| matches!(d, DrawSrc::Model { gids, .. } if gids.contains(&(gid as u32))))
            };
            let far_eye = pc + Vec3::new(pr * 6.0 + 30000.0, 0.0, pr * 0.5);
            let near_eye = pc + Vec3::new(120.0, 0.0, 50.0);
            let (far_a, far_c) = (drawn_at(self, far_eye, pg), drawn_at(self, far_eye, child));
            let (near_a, near_c) = (drawn_at(self, near_eye, pg), drawn_at(self, near_eye, child));
            self.st.ph_mode = 1;
            let only_standin = drawn_at(self, near_eye, pg) && !drawn_at(self, near_eye, child);
            self.st.ph_mode = 2;
            let only_real = !drawn_at(self, far_eye, pg) && drawn_at(self, far_eye, child);
            self.st.ph_mode = 0;
            self.st.draw_dist = old;
            check("stand-in swap by distance", far_a && !far_c && !near_a && near_c && only_standin && only_real, format!("far: stand-in {far_a}, its placements {far_c}; near: stand-in {near_a}, its placements {near_c}; forced modes ok: {}", only_standin && only_real));
        } else {
            check("stand-in swap by distance", true, "this map has no stand-in data (skipped)".into());
        }
        self.st.class_vis[1] = true;
        self.st.src_vis = [false, true, true, true];
        self.st.touch();
        self.scene.as_mut().unwrap().update_mask(&self.st);
        check("source filter", self.scene.as_ref().unwrap().kept_total < n0, format!("static off: {}", self.scene.as_ref().unwrap().kept_total));
        self.st.src_vis = [true; 4];
        self.st.touch();
        self.export_keep();
        let p = self.scene.as_ref().unwrap().map_dir.join("keep_list.json");
        check("export keep list", p.exists() && std::fs::metadata(&p).map(|m| m.len() > 100).unwrap_or(false), self.st.message.clone());
        println!("selftest finished: {} failure(s)", fails);
        if fails > 0 {
            std::process::exit(1);
        }
    }
}

impl ApplicationHandler for App {
    fn resumed(&mut self, el: &ActiveEventLoop) {
        if self.gpu.is_none() {
            if let Err(e) = self.init_gpu(el) {
                eprintln!("error: {e:#}");
                self.err = Some(format!("{e:#}"));
                el.exit();
            } else if self.cfg.selftest {
                self.wait_loader();
                self.selftest();
                el.exit();
            }
        }
    }

    fn window_event(&mut self, el: &ActiveEventLoop, _id: WindowId, ev: WindowEvent) {
        // egui gets every event first; if it uses it (pointer over the panel, typing) we do not
        let mut consumed = false;
        if let (Some(es), Some(g)) = (self.egui_state.as_mut(), self.gpu.as_ref()) {
            if matches!(ev, WindowEvent::KeyboardInput { .. } | WindowEvent::Focused(true)) {          // what Windows has on its clipboard is what a paste gives
                let now = clip::get();
                if now.is_some() && now != self.clip_seen {
                    es.set_clipboard_text(now.clone().unwrap_or_default());
                    self.clip_seen = now;
                }
            }
            let r = es.on_window_event(&g.window, &ev);
            consumed = r.consumed;
            if r.repaint {
                self.dirty = true;
            }
        }
        match ev {
            WindowEvent::CloseRequested => {
                self.save_settings();
                el.exit()
            }
            WindowEvent::Resized(s) => {
                if let Some(g) = self.gpu.as_mut() {
                    g.config.width = s.width.max(1);
                    g.config.height = s.height.max(1);
                    g.surface.configure(&g.device, &g.config);
                    g.depth = make_depth(&g.device, g.config.width, g.config.height);
                    self.dirty = true;
                }
            }
            WindowEvent::KeyboardInput { event, .. } => {
                if consumed {
                    return;
                }
                if let PhysicalKey::Code(k) = event.physical_key {
                    if event.state == ElementState::Pressed {
                        self.keys.insert(k);
                        self.dirty = true;
                        let ctrl = self.keys.contains(&KeyCode::ControlLeft) || self.keys.contains(&KeyCode::ControlRight);
                        match k {
                            KeyCode::Backspace => self.st.nav = Some(Nav::Back),
                            KeyCode::KeyR if !ctrl => {
                                self.st.ruler = !self.st.ruler;
                                self.st.ruler_pts.clear();
                            }
                            KeyCode::F12 => self.st.shot_req = true,
                            KeyCode::KeyZ if ctrl => self.st.undo_step(),
                            KeyCode::KeyY if ctrl => self.st.redo_step(),
                            KeyCode::Escape => {
                                self.save_settings();
                                el.exit()
                            }
                            KeyCode::KeyF => self.st.follow = !self.st.follow,
                            KeyCode::KeyM => self.st.panel = !self.st.panel,
                            KeyCode::KeyX => {
                                // collision picks: the selected piece / brush on or off the removal list
                                if let Some(Highlight::Bo3 { elem, hit }) = self.st.selected.as_ref().map(|c| c.highlight.clone()) {
                                    self.apply_action(Action::PickToggle(elem, hit));
                                }
                            }
                            KeyCode::Digit1 => self.st.models = !self.st.models,
                            KeyCode::Digit2 => self.st.terrain = !self.st.terrain,
                            KeyCode::Digit3 => self.st.world = !self.st.world,
                            KeyCode::Digit4 => self.st.splines = !self.st.splines,
                            KeyCode::Digit5 => self.st.class_vis[1] = !self.st.class_vis[1],
                            KeyCode::KeyB => {
                                self.st.on_top = !self.st.on_top;
                                self.cfg.on_top = self.st.on_top;
                                if let Some(g) = &self.gpu {
                                    g.window.set_window_level(if self.st.on_top { WindowLevel::AlwaysOnTop } else { WindowLevel::Normal });
                                    #[cfg(windows)]
                                    overlay::set(&g.window, self.st.on_top);
                                }
                            }
                            KeyCode::BracketLeft => {
                                self.st.d0 *= 0.8;
                                self.st.d1 *= 0.8;
                            }
                            KeyCode::BracketRight => {
                                self.st.d0 *= 1.25;
                                self.st.d1 *= 1.25;
                            }
                            KeyCode::Minus => self.st.draw_dist *= 0.8,
                            KeyCode::Equal => self.st.draw_dist *= 1.25,
                            _ => {}
                        }
                        self.st.touch();
                    } else {
                        self.keys.remove(&k);
                    }
                }
            }
            WindowEvent::MouseInput { state, button, .. } => {
                if button == MouseButton::Right {
                    self.rmb = state == ElementState::Pressed && !consumed;
                    self.last_mouse = None;
                } else if button == MouseButton::Left {
                    if state == ElementState::Pressed && !consumed {
                        self.lmb_down = Some(self.cursor);
                    } else if state == ElementState::Released {
                        if let Some((dx, dy)) = self.lmb_down.take() {
                            if !consumed && ((self.cursor.0 - dx).powi(2) + (self.cursor.1 - dy).powi(2)).sqrt() < 4.0 {
                                self.pending_pick = Some(self.cursor);
                                self.dirty = true;
                            }
                        }
                    }
                }
            }
            WindowEvent::CursorMoved { position, .. } => {
                self.cursor = (position.x, position.y);
                if self.rmb && !self.st.follow {
                    if let Some((lx, ly)) = self.last_mouse {
                        self.yaw -= ((position.x - lx) as f32) * 0.004;
                        self.pitch = (self.pitch - ((position.y - ly) as f32) * 0.004).clamp(-1.5, 1.5);
                        self.dirty = true;
                    }
                }
                self.last_mouse = Some((position.x, position.y));
            }
            WindowEvent::MouseWheel { delta, .. } => {
                if consumed {
                    return;
                }
                let d = match delta {
                    MouseScrollDelta::LineDelta(_, y) => y,
                    MouseScrollDelta::PixelDelta(p) => p.y as f32 / 40.0,
                };
                self.speed = (self.speed * 1.25f32.powf(d)).clamp(50.0, 40000.0);
            }
            WindowEvent::RedrawRequested => {
                if self.scene.is_none() {
                    if !self.poll_loader() {
                        self.render_loading();
                        std::thread::sleep(Duration::from_millis(16));
                        if let Some(g) = &self.gpu {
                            g.window.request_redraw();
                        }
                        return;
                    }
                }
                if self.cfg.exit_after > 0.0 && self.start.elapsed().as_secs_f32() > self.cfg.exit_after {
                    el.exit();
                    return;
                }
                if self.cfg.bench {
                    self.dirty = true;
                }
                let pose_now = (self.cam, self.yaw, self.pitch);
                if let Some((eye, target)) = self.st.goto.take() {
                    self.push_nav(pose_now);
                    self.cam = eye;
                    let d = (target - eye).normalize();
                    self.set_fwd(d);
                    self.dirty = true;
                }
                if let Some(n) = self.st.nav.take() {
                    match n {
                        Nav::Back => {
                            if let Some(p) = self.st.nav_back.pop() {
                                self.st.nav_fwd.push(pose_now);
                                self.set_pose(p.0, p.1, p.2);
                            }
                        }
                        Nav::Forward => {
                            if let Some(p) = self.st.nav_fwd.pop() {
                                self.st.nav_back.push(pose_now);
                                self.set_pose(p.0, p.1, p.2);
                            }
                        }
                        Nav::Bookmark(i) => {
                            if let Some(b) = self.st.bookmarks.get(i).cloned() {
                                self.push_nav(pose_now);
                                self.set_pose(Vec3::from(b.eye), b.yaw, b.pitch);
                            }
                        }
                        Nav::GamePose => {
                            if let Some(s) = self.game.as_ref().and_then(|g| g.camera()) {
                                self.push_nav(pose_now);
                                self.set_pose(s.pos, s.fwd.y.atan2(s.fwd.x), s.fwd.z.clamp(-1.0, 1.0).asin());
                            } else {
                                self.st.message = "The game camera is not available (is Cold War running on a map?)".into();
                            }
                        }
                    }
                }
                self.st.cam_now = (self.eye(), self.yaw, self.pitch);
                let dt = self.last_frame.elapsed().as_secs_f32().min(0.1);
                self.last_frame = Instant::now();
                self.global_keys(el);
                self.update_camera(dt);
                let ver = self.st.version;
                if ver != self.last_version {
                    self.dirty = true;
                    self.last_version = ver;
                }
                let aspect = self.view_px[2].max(1.0) / self.view_px[3].max(1.0);
                let vp = self.view_proj(aspect);
                if vp != self.last_vp {
                    self.dirty = true;
                    self.last_vp = vp;
                }
                if self.dirty {
                    self.dirty = false;
                    self.render();
                }
                self.title();
                self.autosave();
                if !self.cfg.uncapped && self.st.fps_cap > 0 {
                    let target = Duration::from_secs_f32(1.0 / self.st.fps_cap as f32);
                    if let Some(rest) = target.checked_sub(self.last_frame.elapsed()) {
                        std::thread::sleep(rest);
                    }
                } else if !self.dirty {
                    std::thread::sleep(Duration::from_millis(3));
                }
                if let Some(g) = &self.gpu {
                    g.window.request_redraw();
                }
            }
            _ => {}
        }
    }

    fn about_to_wait(&mut self, el: &ActiveEventLoop) {
        el.set_control_flow(ControlFlow::Poll);
    }
}

fn main() -> anyhow::Result<()> {
    let mut cfg = parse_args();
    // The viewer runs beside the game: below-normal priority, so the game always gets the processor first (--normal-priority to keep the default).
    #[cfg(windows)]
    if !std::env::args().any(|a| a == "--normal-priority") {
        use windows::Win32::System::Threading::{GetCurrentProcess, SetPriorityClass, BELOW_NORMAL_PRIORITY_CLASS};
        unsafe {
            let _ = SetPriorityClass(GetCurrentProcess(), BELOW_NORMAL_PRIORITY_CLASS);
        }
    }
    if cfg.fps == 0 && !cfg.uncapped {
        cfg.fps = 30; // the viewer runs beside the game and should leave the GPU to it (--fps N or --uncapped to change)
    }
    let mini = cfg.mini;
    let el = EventLoop::new()?;
    let st = State {
        version: 0,
        panel: !mini,
        follow: true,
        eye_offset: 0.0,
        pad_on: true,
        pad_invert: false,
        pad_look: 2.6,
        on_top: cfg.on_top,
        fps_cap: cfg.fps,
        d0: 900.0,
        d1: 3150.0,
        draw_dist: if mini { 25000.0 } else { 70000.0 },
        models: true,
        class_vis: [true, !mini, true, true, true, true, true],
        ph_mode: 0,
        ph_scale: 1.0,
        src_vis: [true; 4],
        terrain: true,
        world: true,
        splines: true,
        world_points: false,
        unexported: true,
        markers: [!mini, !mini, !mini, !mini, !mini],
        brushes: [false; 7],
        collision: false,
        entity_classes: vec![],
        rad: 140000.0,
        thin: 0,
        apply_all: false,
        count_splines: true,
        world_color: WorldColor::Class,
        world_cls_vis: vec![],
        world_tech_vis: vec![],
        drop: Default::default(),
        hide_inst: Default::default(),
        hide_surf: Default::default(),
        hide_ent: Default::default(),
        hide_mat: Default::default(),
        hide_coll: Default::default(),
        tint_model: None,
        hidden: vec![],
        selected: None,
        cands: vec![],
        models_row: None,
        clear_armed: None,
        message: String::new(),
        bay: None,
        goto: None,
        tab: std::env::var("CW_VIEW_TAB").ok().and_then(|v| v.parse().ok()).unwrap_or(0),
        help: std::env::var("CW_VIEW_HELP").is_ok(),
        models_limit: 120,
        find: std::env::var("CW_VIEW_FIND").unwrap_or_default(),
        find_ent: String::new(),
        goto_xyz: [0.0; 3],
        export_sel: Default::default(),
        export_st: Default::default(),
        export_batch: false,
        export_reverse: true,
        export_bo3: true,
        export_kind_req: None,
        export_map_name: String::new(),
        export_dest: String::new(),
        export_resume_folder: String::new(),
        export_name_auto: true,
        export_plan: std::sync::Arc::new(std::sync::Mutex::new(None)),
        export_plan_asked: None,
        export_plan_want: false,
        export_open_req: None,
        export_pick_req: None,
        mat_on: Default::default(),
        mat_ready: Default::default(),
        mat_failed: Default::default(),
        mat_queue: Vec::new(),
        mat_loading: None,
        mat_result: std::sync::Arc::new(std::sync::Mutex::new(None)),
        mat_kept: std::sync::Arc::new(std::sync::Mutex::new(None)),
        mat_clear_req: false,
        export_picked: std::sync::Arc::new(std::sync::Mutex::new(None)),
        export_with_gallery: true,
        export_include_hidden: false,
        export_req: None,
        bookmarks: vec![],
        bm_name: String::new(),
        cam_now: (Vec3::ZERO, 0.0, 0.0),
        nav_back: vec![],
        nav_fwd: vec![],
        nav: None,
        ruler: false,
        ruler_pts: vec![],
        picks: vec![],
        isolate: None,
        color_by: 0,
        sel_style: 0,
        mat_ui: std::env::var("CW_VIEW_MATERIALS_UI").is_ok() || std::env::var("CW_VIEW_MATERIALS").is_ok(),
        undo: vec![],
        redo: vec![],
        plan_name: String::new(),
        plans: vec![],
        plan_req: None,
        shot_req: std::env::var("CW_VIEW_SHOT").is_ok(), // test hook: save a screenshot of the first frame
    };
    let mut app = App {
        cfg,
        gpu: None,
        scene: None,
        st,
        egui_ctx: egui::Context::default(),
        egui_state: None,
        clip_seen: None,
        mat_gpu: Default::default(),
        test_mat: std::env::var("CW_VIEW_MATERIALS").ok().map(|v| v.split(',').map(|x| x.trim().to_string()).filter(|x| !x.is_empty()).collect()),
        test_stage: 0,
        test_frames: 0,
        game: None,
        next_attach: Instant::now(),
        pad: pad::Pad::new(),
        pad_seen: None,
        pad_sprint: false,
        cam: Vec3::ZERO,
        yaw: 0.0,
        pitch: 0.0,
        fov_y: 60f32.to_radians(),
        speed: 1500.0,
        keys: Default::default(),
        rmb: false,
        lmb_down: None,
        cursor: (0.0, 0.0),
        last_mouse: None,
        view_px: [0.0, 0.0, 1.0, 1.0],
        last_vp: Mat4::ZERO,
        last_version: u64::MAX,
        dirty: true,
        frames: 0,
        last_title: Instant::now(),
        last_frame: Instant::now(),
        start: Instant::now(),
        last_tris: 0,
        last_draws: 0,
        cull_ms: 0.0,
        cpu_ms: 0.0,
        fps_now: 0.0,
        frame_ms: 0.0,
        err: None,
        hot_was: [false; 10],
        last_top: Instant::now(),
        follow_text: String::new(),
        pending_pick: None,
        shown: None,
        shown_vp: Mat4::IDENTITY,
        shown_eye: Vec3::ZERO,
        hover: None,
        last_hover: Instant::now(),
        last_click: None,
        apply: Vec::new(),
        cache_bytes: 0,
        buf: None,
        loader: None,
        load_msg: String::new(),
        saved_last: Default::default(),
        last_save: Instant::now(),
        pending_export: false,
    };
    el.run_app(&mut app)?;
    if let Some(e) = app.err {
        anyhow::bail!(e);
    }
    Ok(())
}
