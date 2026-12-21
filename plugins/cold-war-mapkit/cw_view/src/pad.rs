//! Xbox controller (XInput) for the free camera: fly and look around like noclip in the game.
//!
//!   left stick   fly (forward follows where you look, sideways stays level)
//!   right stick  look around
//!   RT / LT      up / down
//!   RB           fast (x4) while held;  LB  slow (x0.25) while held;  click the left stick = fast until you let go of it
//!   D-pad up / down   free camera speed (like the mouse wheel)
//!   A            select what is in the middle of the view (A again on the same spot = the next thing behind it)
//!   B            clear the selection
//!   Y            show or hide the menu
//!   View         follow the game camera on / off
//!
//! The controller is left alone while a game window is in front (Cold War, Black Ops 3 ...), so playing never moves the viewer.
use windows::Win32::UI::Input::XboxController::{XInputGetState, XINPUT_STATE};
use std::time::{Duration, Instant};

pub const A: u16 = 0x1000;
pub const B: u16 = 0x2000;
pub const Y: u16 = 0x8000;
pub const BACK: u16 = 0x0020;
pub const DPAD_UP: u16 = 0x0001;
pub const DPAD_DOWN: u16 = 0x0002;
pub const LB: u16 = 0x0100;
pub const RB: u16 = 0x0200;
pub const L3: u16 = 0x0040;

/// Game executables: while one of them is the window in front, the controller belongs to the game.
const GAMES: [&str; 6] = ["blackopscoldwar.exe", "blackops3.exe", "blackops4.exe", "cod.exe", "modernwarfare.exe", "vanguard.exe"];

#[derive(Clone, Copy, Default, Debug)]
pub struct PadInput {
    pub lx: f32,
    pub ly: f32,
    pub rx: f32,
    pub ry: f32,
    pub lt: f32,
    pub rt: f32,
    pub buttons: u16,
    pub pressed: u16, // went down this frame
}

impl PadInput {
    pub fn held(&self, b: u16) -> bool {
        self.buttons & b != 0
    }
    pub fn down(&self, b: u16) -> bool {
        self.pressed & b != 0
    }
    pub fn sticks_moving(&self) -> bool {
        self.lx != 0.0 || self.ly != 0.0 || self.rx != 0.0 || self.ry != 0.0 || self.lt > 0.0 || self.rt > 0.0
    }
}

pub struct Pad {
    slot: Option<u32>,
    next_scan: Instant,
    prev_buttons: u16,
    game_front: bool,
    next_front: Instant,
    pub status: String,
}

/// Stick axis to -1..1 with a round dead zone (the controller's own recommended sizes) and a curve for fine aiming.
fn stick(x: i16, y: i16, dead: f32, power: f32) -> (f32, f32) {
    let (fx, fy) = (x as f32 / 32767.0, y as f32 / 32767.0);
    let m = (fx * fx + fy * fy).sqrt();
    let d = dead / 32767.0;
    if m <= d {
        return (0.0, 0.0);
    }
    let k = ((m - d) / (1.0 - d)).min(1.0).powf(power) / m;
    (fx * k, fy * k)
}

fn trigger(v: u8) -> f32 {
    let t = 30.0; // XINPUT_GAMEPAD_TRIGGER_THRESHOLD
    if (v as f32) <= t { 0.0 } else { (v as f32 - t) / (255.0 - t) }
}

impl Pad {
    pub fn new() -> Pad {
        Pad { slot: None, next_scan: Instant::now(), prev_buttons: 0, game_front: false, next_front: Instant::now(), status: "looking for a controller".into() }
    }

    /// The controller's state this frame, or None (no controller, or a game is the window in front).
    pub fn poll(&mut self) -> Option<PadInput> {
        {
            if Instant::now() >= self.next_front {
                self.next_front = Instant::now() + Duration::from_millis(300);
                self.game_front = foreground_is_game();
            }
            if self.slot.is_none() {
                // asking an empty slot is slow (it waits on the driver), so the four slots are scanned at most every 2 seconds
                if Instant::now() < self.next_scan {
                    return None;
                }
                self.next_scan = Instant::now() + Duration::from_secs(2);
                for i in 0..4u32 {
                    let mut s = XINPUT_STATE::default();
                    if unsafe { XInputGetState(i, &mut s) } == 0 {
                        self.slot = Some(i);
                        self.prev_buttons = s.Gamepad.wButtons.0; // a button held while plugging in is not a press
                        break;
                    }
                }
                if self.slot.is_none() {
                    self.status = "no controller found (plug in or turn on an Xbox controller)".into();
                    return None;
                }
            }
            let i = self.slot.unwrap();
            let mut s = XINPUT_STATE::default();
            if unsafe { XInputGetState(i, &mut s) } != 0 {
                self.slot = None;
                self.status = "controller disconnected".into();
                return None;
            }
            let g = s.Gamepad;
            let buttons = g.wButtons.0;
            let pressed = buttons & !self.prev_buttons;
            self.prev_buttons = buttons;
            if self.game_front {
                self.status = format!("controller {} connected - paused while a game window is in front", i + 1);
                return None;
            }
            self.status = format!("controller {} connected", i + 1);
            let (lx, ly) = stick(g.sThumbLX, g.sThumbLY, 7849.0, 1.5);
            let (rx, ry) = stick(g.sThumbRX, g.sThumbRY, 8689.0, 2.0);
            Some(PadInput { lx, ly, rx, ry, lt: trigger(g.bLeftTrigger), rt: trigger(g.bRightTrigger), buttons, pressed })
        }
    }
}

fn foreground_is_game() -> bool {
    use windows::core::PWSTR;
    use windows::Win32::Foundation::CloseHandle;
    use windows::Win32::System::Threading::{OpenProcess, QueryFullProcessImageNameW, PROCESS_NAME_WIN32, PROCESS_QUERY_LIMITED_INFORMATION};
    use windows::Win32::UI::WindowsAndMessaging::{GetForegroundWindow, GetWindowThreadProcessId};
    unsafe {
        let h = GetForegroundWindow();
        if h.0.is_null() {
            return false;
        }
        let mut pid = 0u32;
        GetWindowThreadProcessId(h, Some(&mut pid));
        if pid == 0 || pid == std::process::id() {
            return false;
        }
        let Ok(p) = OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, false, pid) else { return false };
        let mut buf = [0u16; 520];
        let mut n = buf.len() as u32;
        let ok = QueryFullProcessImageNameW(p, PROCESS_NAME_WIN32, PWSTR(buf.as_mut_ptr()), &mut n).is_ok();
        let _ = CloseHandle(p);
        if !ok {
            return false;
        }
        let path = String::from_utf16_lossy(&buf[..n as usize]).to_lowercase();
        let exe = path.rsplit(['\\', '/']).next().unwrap_or("");
        GAMES.contains(&exe)
    }
}
