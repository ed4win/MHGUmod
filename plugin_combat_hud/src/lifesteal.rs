//! 吸血：与显伤共用 collision / damage 两个钩子。
//!
//! 显伤已经在 damage 回调里算出了「这一击是不是本地玩家打的」和「实际伤害」，
//! 这里直接拿来用，不再单独装钩子、也不再单独做归属判定。
//!
//! 参数来自 lifesteal.ini（[general] / [hunter] / [prowler]），和显伤自己的
//! attack_damage_display.ini 完全独立。

use core::cell::UnsafeCell;
use core::ffi::CStr;
use core::mem;
use core::ptr;
use core::sync::atomic::{AtomicBool, AtomicU32, Ordering};

use forge::input::{Button, Input};
use forge::log::prelude::info;

use crate::data::GAME_BASE;

// ------------------------------------------------------------------ 地址
const OFF_HP_DELTA: u32 = 0x002A_451C;
const OFF_LOCAL_PLAYER: u32 = 0x0027_6278;
const OFF_PROWLER_VTABLE: u32 = 0x0175_15EC;

const P_HP: u32 = 5078;
const P_HP_MAX: u32 = 5080;

const MAX_BYTES: usize = 2048;
const LOG_LIMIT: u32 = 200;

const FILTER_ANY: u32 = 0;
const FILTER_HUNTER: u32 = 1;
const FILTER_PROWLER: u32 = 2;

// ------------------------------------------------------------------ 参数
pub struct Form {
    pub name: &'static str,
    pub enabled: AtomicBool,
    pub ratio_bp: AtomicU32,
    pub min_heal: AtomicU32,
    pub max_per_hit: AtomicU32,
    pub max_per_sec: AtomicU32,
    pub budget_milli: AtomicU32,
}

impl Form {
    const fn new(
        name: &'static str,
        ratio_bp: u32,
        min_heal: u32,
        max_per_hit: u32,
        max_per_sec: u32,
    ) -> Self {
        Self {
            name,
            enabled: AtomicBool::new(true),
            ratio_bp: AtomicU32::new(ratio_bp),
            min_heal: AtomicU32::new(min_heal),
            max_per_hit: AtomicU32::new(max_per_hit),
            max_per_sec: AtomicU32::new(max_per_sec),
            budget_milli: AtomicU32::new(max_per_sec * 1000),
        }
    }

    fn refill(&self) {
        self.budget_milli.store(
            self.max_per_sec.load(Ordering::Relaxed).saturating_mul(1000),
            Ordering::Relaxed,
        );
    }
}

pub static HUNTER: Form = Form::new("hunter", 1250, 1, 40, 40);
pub static PROWLER: Form = Form::new("prowler", 1250, 1, 8, 12);

static ENABLED: AtomicBool = AtomicBool::new(true);
static HOTKEY: AtomicBool = AtomicBool::new(true);
static HOLD_MILLI: AtomicU32 = AtomicU32::new(800);
static LOG_HITS: AtomicBool = AtomicBool::new(false);
static FILTER: AtomicU32 = AtomicU32::new(FILTER_ANY);

static ARMED: AtomicBool = AtomicBool::new(false);
static TOTAL_HITS: AtomicU32 = AtomicU32::new(0);
static TOTAL_HEALS: AtomicU32 = AtomicU32::new(0);
static LOG_LINES: AtomicU32 = AtomicU32::new(0);

static CHORD_ACTIVE: AtomicBool = AtomicBool::new(false);
static CHORD_ACC_MILLI: AtomicU32 = AtomicU32::new(0);
static CHORD_FIRED: AtomicBool = AtomicBool::new(false);

// ------------------------------------------------------------------ 游戏调用
unsafe fn rd16(a: u32) -> u16 {
    unsafe { ptr::read_volatile(a as *const u16) }
}

unsafe fn rd32(a: u32) -> u32 {
    unsafe { ptr::read_volatile(a as *const u32) }
}

fn is_prowler(base: u32, player: u32) -> bool {
    if player < 0x1000_0000 || (player & 3) != 0 {
        return false;
    }
    unsafe { rd32(player) == base.wrapping_add(OFF_PROWLER_VTABLE) }
}

unsafe fn hp_delta(player: u32, delta: i32) -> i32 {
    let base = GAME_BASE.load(Ordering::Relaxed);
    if base == 0 {
        return 0;
    }
    let call: unsafe extern "C" fn(u32, i32, i32) -> i32 =
        unsafe { mem::transmute(base.wrapping_add(OFF_HP_DELTA)) };
    unsafe { call(player, delta, 0) }
}

/// 吸血当前是否要工作（钩子装好 + 总开关打开）。
pub fn active() -> bool {
    ARMED.load(Ordering::Relaxed) && ENABLED.load(Ordering::Relaxed)
}

/// 吸血需要的地址是否齐全（共用地址由 lib.rs 的 compatible 已核对）
pub fn signatures_ok(base: u32) -> bool {
    let ok = unsafe { rd32(base.wrapping_add(OFF_HP_DELTA)) } == 0xE92D_48F0
        && unsafe { rd32(base.wrapping_add(OFF_LOCAL_PLAYER)) } == 0xE92D_4010
        && unsafe { rd32(base.wrapping_add(OFF_LOCAL_PLAYER + 4)) } == 0xE1A0_4000;
    if !ok {
        info!("[lifesteal] hp/local-player signature mismatch, lifesteal off");
    }
    ok
}

// ------------------------------------------------------------------ 回血
fn filter_allows(prowler: bool) -> bool {
    match FILTER.load(Ordering::Relaxed) {
        FILTER_HUNTER => !prowler,
        FILTER_PROWLER => prowler,
        _ => true,
    }
}

fn spend_budget(form: &Form, cost: u32) -> bool {
    let mut current = form.budget_milli.load(Ordering::Relaxed);
    loop {
        if current < cost {
            return false;
        }
        match form.budget_milli.compare_exchange_weak(
            current,
            current - cost,
            Ordering::Relaxed,
            Ordering::Relaxed,
        ) {
            Ok(_) => return true,
            Err(actual) => current = actual,
        }
    }
}

fn refill_budget(form: &Form, add: u32, cap: u32) {
    let mut current = form.budget_milli.load(Ordering::Relaxed);
    loop {
        if current >= cap {
            return;
        }
        let next = if current + add > cap { cap } else { current + add };
        match form.budget_milli.compare_exchange_weak(
            current,
            next,
            Ordering::Relaxed,
            Ordering::Relaxed,
        ) {
            Ok(_) => return,
            Err(actual) => current = actual,
        }
    }
}

/// 显伤算出「本地玩家实际造成 dealt 点伤害」之后调用一次。
pub fn on_hit(player: u32, dealt: i32) {
    if player == 0 || dealt <= 0 || !ARMED.load(Ordering::Relaxed) {
        return;
    }
    if !ENABLED.load(Ordering::Relaxed) {
        return;
    }
    let base = GAME_BASE.load(Ordering::Relaxed);
    if base == 0 {
        return;
    }
    let prowler = is_prowler(base, player);
    let form = if prowler { &PROWLER } else { &HUNTER };

    if TOTAL_HITS.fetch_add(1, Ordering::Relaxed) == 0 {
        info!(
            "[lifesteal] first hit form={} player=0x{:08X}",
            form.name, player
        );
    }
    if !form.enabled.load(Ordering::Relaxed) || !filter_allows(prowler) {
        return;
    }

    let hp = unsafe { rd16(player.wrapping_add(P_HP)) } as i32;
    let hp_max = unsafe { rd16(player.wrapping_add(P_HP_MAX)) } as i32;
    if hp <= 0 || hp_max <= 0 || hp >= hp_max {
        return;
    }
    let ratio = form.ratio_bp.load(Ordering::Relaxed) as i64;
    if ratio <= 0 {
        return;
    }
    let mut heal = ((dealt as i64) * ratio / 10_000) as i32;
    let min_heal = form.min_heal.load(Ordering::Relaxed) as i32;
    if heal < min_heal {
        heal = min_heal;
    }
    let max_hit = form.max_per_hit.load(Ordering::Relaxed) as i32;
    if max_hit > 0 && heal > max_hit {
        heal = max_hit;
    }
    let max_sec = form.max_per_sec.load(Ordering::Relaxed);
    if max_sec > 0 {
        let available = (form.budget_milli.load(Ordering::Relaxed) / 1000) as i32;
        if available < 1 {
            return;
        }
        if heal > available {
            heal = available;
        }
    }
    if heal > hp_max - hp {
        heal = hp_max - hp;
    }
    if heal <= 0 {
        return;
    }
    if max_sec > 0 && !spend_budget(form, heal as u32 * 1000) {
        return;
    }

    let before = hp;
    let _ = unsafe { hp_delta(player, heal) };
    let after = unsafe { rd16(player.wrapping_add(P_HP)) } as i32;
    let gained = after - before;
    let n = TOTAL_HEALS.fetch_add(1, Ordering::Relaxed);
    let verbose =
        LOG_HITS.load(Ordering::Relaxed) && LOG_LINES.fetch_add(1, Ordering::Relaxed) < LOG_LIMIT;
    if n == 0 || verbose {
        info!(
            "[lifesteal] heal form={} dmg={} heal=+{} hp={}/{}",
            form.name, dealt, gained, after, hp_max
        );
    }
}

// ------------------------------------------------------------------ 热键
fn toggle() {
    let now = !ENABLED.load(Ordering::Relaxed);
    ENABLED.store(now, Ordering::Relaxed);
    if now {
        HUNTER.refill();
        PROWLER.refill();
    }
    if HOLD_MILLI.load(Ordering::Relaxed) == 0 {
        info!(
            "[lifesteal] toggle -> {} (instant)",
            if now { "ON" } else { "OFF" }
        );
    } else {
        info!(
            "[lifesteal] toggle -> {} (held {}ms)",
            if now { "ON" } else { "OFF" },
            CHORD_ACC_MILLI.load(Ordering::Relaxed)
        );
    }
}

fn poll_hotkey(dt: f32) {
    if !HOTKEY.load(Ordering::Relaxed) {
        return;
    }
    let chord = Input::is_button_down(Button::L)
        && Input::is_button_down(Button::R)
        && Input::is_button_down(Button::Minus);
    if !chord {
        if CHORD_ACTIVE.swap(false, Ordering::Relaxed) {
            CHORD_ACC_MILLI.store(0, Ordering::Relaxed);
            CHORD_FIRED.store(false, Ordering::Relaxed);
        }
        return;
    }
    if !CHORD_ACTIVE.swap(true, Ordering::Relaxed) {
        CHORD_ACC_MILLI.store(0, Ordering::Relaxed);
        CHORD_FIRED.store(false, Ordering::Relaxed);
    }
    let hold = HOLD_MILLI.load(Ordering::Relaxed);
    if hold == 0 {
        if !CHORD_FIRED.swap(true, Ordering::Relaxed) {
            toggle();
        }
        return;
    }
    let step = ((dt * 1000.0) as u32).clamp(16, 250);
    let acc = CHORD_ACC_MILLI.fetch_add(step, Ordering::Relaxed) + step;
    if acc >= hold && !CHORD_FIRED.swap(true, Ordering::Relaxed) {
        toggle();
    }
}

/// 每帧：补预算 + 热键
pub fn on_update(dt: f32) {
    let dt = if dt.is_finite() && dt > 0.0 {
        if dt > 0.25 { 0.25 } else { dt }
    } else {
        1.0 / 60.0
    };
    for form in [&HUNTER, &PROWLER] {
        let max_sec = form.max_per_sec.load(Ordering::Relaxed);
        if max_sec > 0 {
            let cap = max_sec.saturating_mul(1000);
            let add = (max_sec as f32 * 1000.0 * dt) as u32;
            if add > 0 {
                refill_budget(form, add, cap);
            }
        }
    }
    poll_hotkey(dt);
}

// ------------------------------------------------------------------ 配置
fn parse_bool(v: &str) -> bool {
    matches!(v, "true" | "TRUE" | "True" | "1" | "yes" | "on" | "ON")
}

fn section_of(name: &str) -> u8 {
    if name.is_empty() || name.eq_ignore_ascii_case("general") || name.eq_ignore_ascii_case("lifesteal") {
        0
    } else if name.eq_ignore_ascii_case("hunter") {
        1
    } else if name.eq_ignore_ascii_case("prowler") || name.eq_ignore_ascii_case("palico") {
        2
    } else {
        3
    }
}

fn set_general(key: &str, value: &str) -> bool {
    match key {
        "enabled" => ENABLED.store(parse_bool(value), Ordering::Relaxed),
        "toggle_hotkey" => HOTKEY.store(parse_bool(value), Ordering::Relaxed),
        "hotkey_hold_seconds" => {
            if let Ok(v) = value.parse::<f32>() {
                if v.is_finite() && (0.0..=10.0).contains(&v) {
                    HOLD_MILLI.store((v * 1000.0) as u32, Ordering::Relaxed);
                }
            }
        }
        "log" => LOG_HITS.store(parse_bool(value), Ordering::Relaxed),
        "player_filter" => FILTER.store(
            if value.eq_ignore_ascii_case("hunter") {
                FILTER_HUNTER
            } else if value.eq_ignore_ascii_case("prowler") || value.eq_ignore_ascii_case("palico") {
                FILTER_PROWLER
            } else {
                FILTER_ANY
            },
            Ordering::Relaxed,
        ),
        _ => return false,
    }
    true
}

fn set_form(form: &Form, key: &str, value: &str) -> bool {
    match key {
        "enabled" => form.enabled.store(parse_bool(value), Ordering::Relaxed),
        "ratio_percent" => {
            if let Ok(v) = value.parse::<f32>() {
                if v.is_finite() && (0.0..=100.0).contains(&v) {
                    form.ratio_bp.store((v * 100.0) as u32, Ordering::Relaxed);
                }
            }
        }
        "min_heal" => {
            if let Ok(v) = value.parse::<u32>() {
                form.min_heal.store(v.min(999), Ordering::Relaxed);
            }
        }
        "max_per_hit" => {
            if let Ok(v) = value.parse::<u32>() {
                form.max_per_hit.store(v.min(9999), Ordering::Relaxed);
            }
        }
        "max_per_second" => {
            if let Ok(v) = value.parse::<u32>() {
                form.max_per_sec.store(v.min(9999), Ordering::Relaxed);
            }
        }
        _ => return false,
    }
    true
}

fn parse(text: &str) {
    let text = text.trim_start_matches('\u{FEFF}');
    let mut section = 0u8;
    let mut unknown = 0u32;
    for raw in text.lines() {
        let line = raw.split(';').next().unwrap_or("").trim();
        let line = line.split('#').next().unwrap_or("").trim();
        if line.is_empty() {
            continue;
        }
        if line.starts_with('[') {
            let name = line.trim_start_matches('[').trim_end_matches(']').trim();
            section = section_of(name);
            if section == 3 && unknown < 5 {
                unknown += 1;
                info!("[lifesteal] unknown section: [{}]", name);
            }
            continue;
        }
        let Some((key, value)) = line.split_once('=') else {
            continue;
        };
        let key = key.trim();
        let value = value.trim();
        let known = match section {
            1 => set_form(&HUNTER, key, value),
            2 => set_form(&PROWLER, key, value),
            3 => true,
            _ => set_general(key, value),
        };
        if !known && unknown < 5 {
            unknown += 1;
            info!("[lifesteal] unknown key: {}", key);
        }
    }
}

struct Buf(UnsafeCell<[u8; MAX_BYTES]>);
unsafe impl Sync for Buf {}
static CFG_BUF: Buf = Buf(UnsafeCell::new([0; MAX_BYTES]));

#[repr(C)]
#[derive(Clone, Copy)]
struct FileHandle(u32);
const _: () = assert!(mem::size_of::<FileHandle>() == 4);

unsafe extern "C" {
    #[link_name = "_ZN2nn2fs8OpenFileEPNS0_10FileHandleEPKci"]
    fn nn_open_file(handle: *mut FileHandle, path: *const core::ffi::c_char, mode: i32) -> u32;
    #[link_name = "_ZN2nn2fs11GetFileSizeEPxNS0_10FileHandleE"]
    fn nn_get_file_size(size: *mut i64, handle: FileHandle) -> u32;
    #[link_name = "_ZN2nn2fs8ReadFileENS0_10FileHandleExPvj"]
    fn nn_read_file(
        handle: FileHandle,
        offset: i64,
        bytes: *mut core::ffi::c_void,
        size: usize,
    ) -> u32;
    #[link_name = "_ZN2nn2fs9CloseFileENS0_10FileHandleE"]
    fn nn_close_file(handle: FileHandle);
}

const CONFIG_PATH: &CStr = c"savedata:/lifesteal.ini";
const CONFIG_NAME: &str = "lifesteal.ini";

pub fn load(base: u32) {
    if !signatures_ok(base) {
        return;
    }
    ARMED.store(true, Ordering::Release);

    let mut len = 0usize;
    let mounted = unsafe { forge::sys::fs::forge_fs_mountSaveData() };
    if mounted {
        unsafe {
            let mut file = FileHandle(0);
            let code = nn_open_file(&mut file, CONFIG_PATH.as_ptr(), 1);
            if code == 0 {
                let mut size: i64 = 0;
                if nn_get_file_size(&mut size, file) == 0 {
                    if size > 0 && (size as usize) <= MAX_BYTES {
                        let buf = &mut *CFG_BUF.0.get();
                        if nn_read_file(file, 0, buf.as_mut_ptr().cast(), size as usize) != 0 {
                            info!("[lifesteal] {} read failed, built-in defaults", CONFIG_NAME);
                        } else {
                            len = size as usize;
                        }
                    } else {
                        info!(
                            "[lifesteal] {} size {} out of range (max {}), built-in defaults",
                            CONFIG_NAME, size, MAX_BYTES
                        );
                    }
                }
                nn_close_file(file);
            } else {
                info!(
                    "[lifesteal] no {} (0x{:08X}), built-in defaults",
                    CONFIG_NAME, code
                );
            }
            forge::sys::fs::forge_fs_unmountSaveData();
        }
    } else {
        info!("[lifesteal] savedata mount failed, built-in defaults");
    }

    if len > 0 {
        let buf = unsafe { &*CFG_BUF.0.get() };
        if let Ok(text) = core::str::from_utf8(&buf[..len]) {
            parse(text);
        }
    }

    HUNTER.refill();
    PROWLER.refill();
    info!(
        "[lifesteal] ready enabled={} filter={} hold={}ms log={}",
        ENABLED.load(Ordering::Relaxed),
        FILTER.load(Ordering::Relaxed),
        HOLD_MILLI.load(Ordering::Relaxed),
        LOG_HITS.load(Ordering::Relaxed)
    );
    for form in [&HUNTER, &PROWLER] {
        info!(
            "[lifesteal] {} enabled={} ratio={}bp min={} cap_hit={} cap_sec={}",
            form.name,
            form.enabled.load(Ordering::Relaxed),
            form.ratio_bp.load(Ordering::Relaxed),
            form.min_heal.load(Ordering::Relaxed),
            form.max_per_hit.load(Ordering::Relaxed),
            form.max_per_sec.load(Ordering::Relaxed)
        );
    }
}
