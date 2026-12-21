//! Reads the Cold War camera straight from the game's memory (read-only), the same block the Python server reads:
//! frame pointer at module+0x17c43698, camera block at frame+0x120 (position, forward, projection scales).
use glam::Vec3;
use windows::Win32::Foundation::{CloseHandle, HANDLE};
use windows::Win32::System::Diagnostics::Debug::ReadProcessMemory;
use windows::Win32::System::Diagnostics::ToolHelp::*;
use windows::Win32::System::Threading::{OpenProcess, PROCESS_QUERY_INFORMATION, PROCESS_VM_READ};

/// The renderer frame pointer, newest Cold War build first (2026-12-04: the update of 12-03 moved it +0x1C00, like the loaded-map pointer and the
/// terrain bake's globals). camera() takes the first one that holds a valid camera, so either build works.
const FRAME_ROOTS: [u64; 2] = [0x17c45298, 0x17c43698];
const CAMERA: u64 = 0x120;

#[derive(Clone, Copy, Debug, PartialEq)]
pub struct CamSample {
    pub pos: Vec3,
    pub fwd: Vec3,
    pub fov_y: f32, // radians
}

pub struct Game {
    handle: HANDLE,
    base: u64,
}

fn cstr(a: &[i8]) -> String {
    a.iter().take_while(|c| **c != 0).map(|c| *c as u8 as char).collect()
}

impl Game {
    pub fn attach() -> Option<Game> {
        unsafe {
            let snap = CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0).ok()?;
            let mut pe = PROCESSENTRY32 { dwSize: std::mem::size_of::<PROCESSENTRY32>() as u32, ..Default::default() };
            let mut pid = 0;
            if Process32First(snap, &mut pe).is_ok() {
                loop {
                    if cstr(&pe.szExeFile.iter().map(|c| *c as i8).collect::<Vec<_>>()).eq_ignore_ascii_case("BlackOpsColdWar.exe") {
                        pid = pe.th32ProcessID;
                        break;
                    }
                    if Process32Next(snap, &mut pe).is_err() {
                        break;
                    }
                }
            }
            let _ = CloseHandle(snap);
            if pid == 0 {
                return None;
            }
            let msnap = CreateToolhelp32Snapshot(TH32CS_SNAPMODULE | TH32CS_SNAPMODULE32, pid).ok()?;
            let mut me = MODULEENTRY32 { dwSize: std::mem::size_of::<MODULEENTRY32>() as u32, ..Default::default() };
            let mut base = 0u64;
            if Module32First(msnap, &mut me).is_ok() {
                base = me.modBaseAddr as u64; // the first module is the exe itself
            }
            let _ = CloseHandle(msnap);
            if base == 0 {
                return None;
            }
            let handle = OpenProcess(PROCESS_VM_READ | PROCESS_QUERY_INFORMATION, false, pid).ok()?;
            Some(Game { handle, base })
        }
    }

    fn read(&self, addr: u64, out: &mut [u8]) -> bool {
        let mut got = 0usize;
        unsafe { ReadProcessMemory(self.handle, addr as *const _, out.as_mut_ptr() as *mut _, out.len(), Some(&mut got)).is_ok() && got == out.len() }
    }

    /// None when the game is gone or the block is not a valid camera (loading screen, menu).
    pub fn camera(&self) -> Option<CamSample> {
        FRAME_ROOTS.iter().find_map(|&root| self.camera_at(root))
    }

    fn camera_at(&self, frame_root: u64) -> Option<CamSample> {
        let mut p = [0u8; 8];
        if !self.read(self.base + frame_root, &mut p) {
            return None;
        }
        let frame = u64::from_le_bytes(p);
        if frame == 0 {
            return None;
        }
        let mut raw = [0u8; 0x40];
        if !self.read(frame + CAMERA, &mut raw) {
            return None;
        }
        let f: Vec<f32> = raw.chunks_exact(4).map(|c| f32::from_le_bytes([c[0], c[1], c[2], c[3]])).collect();
        let (pos, fwd, _sx, sy) = (Vec3::new(f[0], f[1], f[2]), Vec3::new(f[4], f[5], f[6]), f[8], f[13]);
        if ![pos.x, pos.y, pos.z, fwd.x, fwd.y, fwd.z, sy].iter().all(|v| v.is_finite()) || (fwd.length() - 1.0).abs() > 0.05 {
            return None;
        }
        let fov_y = if sy > 0.1 { 2.0 * (1.0 / sy).atan() } else { 50f32.to_radians() };
        Some(CamSample { pos, fwd: fwd.normalize(), fov_y })
    }
}

impl Drop for Game {
    fn drop(&mut self) {
        unsafe {
            let _ = CloseHandle(self.handle);
        }
    }
}
