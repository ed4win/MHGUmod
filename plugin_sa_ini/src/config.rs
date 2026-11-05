//! prowler_sa.ini —— 分节配置 + 「类型:编号 = 注释」形式的动作列表
//!
//! 只在启动时读一次；文件不存在时全部保持内置默认值，行为与加 INI 之前一致。
//! 只读不写：沿用吸血插件验证过的 nn::fs 只读接口。

use core::cell::UnsafeCell;
use core::sync::atomic::{AtomicBool, AtomicU32, Ordering};

pub const MAX_BYTES: usize = 8192;
pub const MAX_ACTS: usize = 16;
pub const MAX_TYPES: usize = 8;

// ------------------------------------------------------------------ 动作列表
struct ListInner {
    len: usize,
    ty: [u32; MAX_ACTS],
    act: [u32; MAX_ACTS],
}

pub struct ActList(UnsafeCell<ListInner>);
unsafe impl Sync for ActList {}

impl ActList {
    pub const fn new() -> Self {
        Self(UnsafeCell::new(ListInner {
            len: 0,
            ty: [0; MAX_ACTS],
            act: [0; MAX_ACTS],
        }))
    }

    pub fn clear(&self) {
        unsafe { (*self.0.get()).len = 0 };
    }

    fn push(&self, ty: u32, act: u32) {
        let inner = unsafe { &mut *self.0.get() };
        if inner.len >= MAX_ACTS {
            return;
        }
        for i in 0..inner.len {
            if inner.act[i] == act && inner.ty[i] == ty {
                return;
            }
        }
        inner.ty[inner.len] = ty;
        inner.act[inner.len] = act;
        inner.len += 1;
    }

    /// 霸体列表：type 写 0 表示"用 [claw] target_type"。
    pub fn matches_armor(&self, default_type: u32, ty: u32, act: u32) -> bool {
        let inner = unsafe { &*self.0.get() };
        let mut i = 0;
        while i < inner.len {
            let want = if inner.ty[i] == 0 { default_type } else { inner.ty[i] };
            if want == ty && inner.act[i] == act {
                return true;
            }
            i += 1;
        }
        false
    }

    /// 硬直列表：type 写 0 表示"任意类型"。
    pub fn matches_any(&self, ty: u32, act: u32) -> bool {
        let inner = unsafe { &*self.0.get() };
        let mut i = 0;
        while i < inner.len {
            if inner.act[i] == act && (inner.ty[i] == 0 || inner.ty[i] == ty) {
                return true;
            }
            i += 1;
        }
        false
    }

    pub fn len(&self) -> usize {
        unsafe { (*self.0.get()).len }
    }

    pub fn get(&self, index: usize) -> (u32, u32) {
        let inner = unsafe { &*self.0.get() };
        if index < inner.len {
            (inner.ty[index], inner.act[index])
        } else {
            (0, 0)
        }
    }
}

/// 上一次实际读进内存的 INI 字节数（0 = 没读到文件）。用于启动日志自检。
pub static CONFIG_BYTES: AtomicU32 = AtomicU32::new(0);

pub static ARMOR: ActList = ActList::new();
pub static FLINCH: ActList = ActList::new();

// ------------------------------------------------------------------ 类型列表
struct TypeInner {
    len: usize,
    v: [u32; MAX_TYPES],
}

pub struct TypeList(UnsafeCell<TypeInner>);
unsafe impl Sync for TypeList {}

impl TypeList {
    pub const fn new() -> Self {
        Self(UnsafeCell::new(TypeInner {
            len: 0,
            v: [0; MAX_TYPES],
        }))
    }

    pub fn clear(&self) {
        unsafe { (*self.0.get()).len = 0 };
    }

    fn push(&self, ty: u32) {
        let inner = unsafe { &mut *self.0.get() };
        if inner.len >= MAX_TYPES {
            return;
        }
        for i in 0..inner.len {
            if inner.v[i] == ty {
                return;
            }
        }
        inner.v[inner.len] = ty;
        inner.len += 1;
    }

    pub fn contains(&self, ty: u32) -> bool {
        let inner = unsafe { &*self.0.get() };
        let mut i = 0;
        while i < inner.len {
            if inner.v[i] == ty {
                return true;
            }
            i += 1;
        }
        false
    }

    pub fn len(&self) -> usize {
        unsafe { (*self.0.get()).len }
    }

    pub fn get(&self, index: usize) -> u32 {
        let inner = unsafe { &*self.0.get() };
        if index < inner.len { inner.v[index] } else { 0 }
    }
}

pub static REACTION: TypeList = TypeList::new();

// ------------------------------------------------------------------ 标量
pub static ENABLED: AtomicBool = AtomicBool::new(true);
pub static LOG_LIMIT: AtomicU32 = AtomicU32::new(1000);
pub static LOG_ALL_ACTS: AtomicBool = AtomicBool::new(false);
pub static MINUS_DIAG: AtomicBool = AtomicBool::new(false);
pub static MAPPING: AtomicBool = AtomicBool::new(true);

pub static TARGET_TYPE: AtomicU32 = AtomicU32::new(16);
pub static RESTORE_DELAY: AtomicU32 = AtomicU32::new(3);
pub static POS_HOLD_FRAMES: AtomicU32 = AtomicU32::new(12);

pub static EVADE_ENABLED: AtomicBool = AtomicBool::new(true);
pub static EVADE_TYPE: AtomicU32 = AtomicU32::new(1);
pub static EVADE_FRAMES: AtomicU32 = AtomicU32::new(24);
pub static BACKFLIP_FRAMES: AtomicU32 = AtomicU32::new(24);
pub static BACKFLIP_ACT: AtomicU32 = AtomicU32::new(325);
pub static BACKFLIP_TAIL_FRAMES: AtomicU32 = AtomicU32::new(24);

pub static ZL_ENABLED: AtomicBool = AtomicBool::new(true);
pub static ZR_ENABLED: AtomicBool = AtomicBool::new(true);
pub static ZL_TYPE: AtomicU32 = AtomicU32::new(16);
pub static ZL_ACT: AtomicU32 = AtomicU32::new(70);
pub static ZR_TYPE: AtomicU32 = AtomicU32::new(1);
pub static ZR_ACT: AtomicU32 = AtomicU32::new(236);

// ------------------------------------------------------------------ 分节
const SEC_GENERAL: u8 = 0;
const SEC_CLAW: u8 = 1;
const SEC_ARMOR: u8 = 2;
const SEC_FLINCH: u8 = 3;
const SEC_EVADE: u8 = 4;
const SEC_MAPPING: u8 = 5;
const SEC_UNKNOWN: u8 = 6;

fn section_of(name: &str) -> u8 {
    if name.eq_ignore_ascii_case("general") || name.eq_ignore_ascii_case("prowler_sa") {
        SEC_GENERAL
    } else if name.eq_ignore_ascii_case("claw") {
        SEC_CLAW
    } else if name.eq_ignore_ascii_case("claw.armor") || name.eq_ignore_ascii_case("armor") {
        SEC_ARMOR
    } else if name.eq_ignore_ascii_case("claw.flinch") || name.eq_ignore_ascii_case("flinch") {
        SEC_FLINCH
    } else if name.eq_ignore_ascii_case("evade") {
        SEC_EVADE
    } else if name.eq_ignore_ascii_case("mapping") {
        SEC_MAPPING
    } else {
        SEC_UNKNOWN
    }
}

fn section_name(section: u8) -> &'static str {
    match section {
        SEC_CLAW => "claw",
        SEC_ARMOR => "claw.armor",
        SEC_FLINCH => "claw.flinch",
        SEC_EVADE => "evade",
        SEC_MAPPING => "mapping",
        _ => "general",
    }
}

fn parse_bool(v: &str) -> bool {
    matches!(v, "true" | "TRUE" | "True" | "1" | "yes" | "on" | "ON")
}

fn parse_u32(v: &str, max: u32) -> Option<u32> {
    v.parse::<u32>().ok().filter(|n| *n <= max)
}

/// "16:69" -> (16, 69)；"69" -> (0, 69)
fn parse_act_key(key: &str) -> Option<(u32, u32)> {
    match key.split_once(':') {
        Some((t, a)) => Some((parse_u32(t.trim(), 0xFFFF)?, parse_u32(a.trim(), 0xFFFF)?)),
        None => Some((0, parse_u32(key.trim(), 0xFFFF)?)),
    }
}

fn set_scalar(section: u8, key: &str, value: &str) -> bool {
    match (section, key) {
        (SEC_GENERAL, "enabled") => ENABLED.store(parse_bool(value), Ordering::Relaxed),
        (SEC_GENERAL, "log_limit") => {
            if let Some(n) = parse_u32(value, 100_000) {
                LOG_LIMIT.store(n, Ordering::Relaxed);
            }
        }
        (SEC_GENERAL, "log_all_acts") => LOG_ALL_ACTS.store(parse_bool(value), Ordering::Relaxed),
        (SEC_GENERAL, "minus_diagnostic") => {
            MINUS_DIAG.store(parse_bool(value), Ordering::Relaxed)
        }
        (SEC_GENERAL, "mapping_enabled") => MAPPING.store(parse_bool(value), Ordering::Relaxed),

        (SEC_CLAW, "target_type") => {
            if let Some(n) = parse_u32(value, 0xFFFF) {
                TARGET_TYPE.store(n, Ordering::Relaxed);
            }
        }
        (SEC_CLAW, "restore_delay") => {
            if let Some(n) = parse_u32(value, 60) {
                RESTORE_DELAY.store(n, Ordering::Relaxed);
            }
        }
        (SEC_CLAW, "pos_hold_frames") => {
            if let Some(n) = parse_u32(value, 240) {
                POS_HOLD_FRAMES.store(n, Ordering::Relaxed);
            }
        }

        (SEC_EVADE, "enabled") => EVADE_ENABLED.store(parse_bool(value), Ordering::Relaxed),
        (SEC_EVADE, "type") => {
            if let Some(n) = parse_u32(value, 0xFFFF) {
                EVADE_TYPE.store(n, Ordering::Relaxed);
            }
        }
        (SEC_EVADE, "evade_frames") => {
            if let Some(n) = parse_u32(value, 600) {
                EVADE_FRAMES.store(n, Ordering::Relaxed);
            }
        }
        (SEC_EVADE, "backflip_frames") => {
            if let Some(n) = parse_u32(value, 600) {
                BACKFLIP_FRAMES.store(n, Ordering::Relaxed);
            }
        }
        (SEC_EVADE, "backflip_act") => {
            if let Some(n) = parse_u32(value, 0xFFFF) {
                BACKFLIP_ACT.store(n, Ordering::Relaxed);
            }
        }
        (SEC_EVADE, "backflip_tail_frames") => {
            if let Some(n) = parse_u32(value, 600) {
                BACKFLIP_TAIL_FRAMES.store(n, Ordering::Relaxed);
            }
        }

        (SEC_MAPPING, "zl_enabled") => ZL_ENABLED.store(parse_bool(value), Ordering::Relaxed),
        (SEC_MAPPING, "zr_enabled") => ZR_ENABLED.store(parse_bool(value), Ordering::Relaxed),
        (SEC_MAPPING, "zl_type") => {
            if let Some(n) = parse_u32(value, 0xFFFF) {
                ZL_TYPE.store(n, Ordering::Relaxed);
            }
        }
        (SEC_MAPPING, "zl_act") => {
            if let Some(n) = parse_u32(value, 0xFFFF) {
                ZL_ACT.store(n, Ordering::Relaxed);
            }
        }
        (SEC_MAPPING, "zr_type") => {
            if let Some(n) = parse_u32(value, 0xFFFF) {
                ZR_TYPE.store(n, Ordering::Relaxed);
            }
        }
        (SEC_MAPPING, "zr_act") => {
            if let Some(n) = parse_u32(value, 0xFFFF) {
                ZR_ACT.store(n, Ordering::Relaxed);
            }
        }
        _ => return false,
    }
    true
}

fn parse(text: &str) {
    let text = text.trim_start_matches('\u{FEFF}');
    let mut section = SEC_GENERAL;
    let mut armor_seen = false;
    let mut flinch_seen = false;
    let mut reaction_seen = false;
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
            if section == SEC_ARMOR && !armor_seen {
                armor_seen = true;
                ARMOR.clear();
            }
            if section == SEC_FLINCH && !flinch_seen {
                flinch_seen = true;
                FLINCH.clear();
            }
            if section == SEC_UNKNOWN && unknown < 5 {
                unknown += 1;
                log::info!("[sa] unknown section: [{}]", name);
            }
            continue;
        }
        let Some((key, value)) = line.split_once('=') else {
            continue;
        };
        let key = key.trim();
        let value = value.trim();

        if section == SEC_CLAW && key.eq_ignore_ascii_case("reaction_types") {
            if !reaction_seen {
                reaction_seen = true;
                REACTION.clear();
            }
            for part in value.split(',') {
                if let Some(n) = parse_u32(part.trim(), 0xFFFF) {
                    REACTION.push(n);
                }
            }
            continue;
        }
        if section == SEC_ARMOR || section == SEC_FLINCH {
            // 右边是给人看的注释，不参与解析
            if let Some((ty, act)) = parse_act_key(key) {
                if section == SEC_ARMOR {
                    ARMOR.push(ty, act);
                } else {
                    FLINCH.push(ty, act);
                }
            } else if unknown < 5 {
                unknown += 1;
                log::info!("[sa] bad act key: {}", key);
            }
            continue;
        }
        if section == SEC_UNKNOWN {
            continue;
        }
        if !set_scalar(section, key, value) && unknown < 5 {
            unknown += 1;
            log::info!("[sa] unknown key in [{}]: {}", section_name(section), key);
        }
    }
}

// ------------------------------------------------------------------ 读文件
struct Buf(UnsafeCell<[u8; MAX_BYTES]>);
unsafe impl Sync for Buf {}
static CFG_BUF: Buf = Buf(UnsafeCell::new([0; MAX_BYTES]));

#[repr(C)]
#[derive(Clone, Copy)]
struct FileHandle(u32);
const _: () = assert!(core::mem::size_of::<FileHandle>() == 4);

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

const CONFIG_PATH: &core::ffi::CStr = c"savedata:/prowler_sa.ini";
const CONFIG_NAME: &str = "prowler_sa.ini";

fn defaults() {
    // 霸体动作：type 写 0 表示用 [claw] target_type
    ARMOR.clear();
    ARMOR.push(0, 69);
    ARMOR.push(0, 102);
    ARMOR.push(0, 103);

    // 受击动作号白名单默认留空：判据改为看「动作类型」而不是动作号。
    // 留这个列表只是给个别动作做补充手段。
    FLINCH.clear();

    // 受击类动作类型：64 = 受击反应，256 = 大硬直
    REACTION.clear();
    REACTION.push(64);
    REACTION.push(256);
}

pub fn load() {
    defaults();
    let mut len = 0usize;
    let mounted = unsafe { forge::sys::fs::forge_fs_mountSaveData() };
    if mounted {
        unsafe {
            let mut file = FileHandle(0);
            let code = nn_open_file(&mut file, CONFIG_PATH.as_ptr(), 1);
            if code == 0 {
                let mut size: i64 = 0;
                if nn_get_file_size(&mut size, file) == 0 {
                    if size <= 0 {
                        log::info!("[sa] {} is empty, built-in defaults", CONFIG_NAME);
                    } else if (size as usize) <= MAX_BYTES {
                        let buf = &mut *CFG_BUF.0.get();
                        if nn_read_file(file, 0, buf.as_mut_ptr().cast(), size as usize) == 0 {
                            len = size as usize;
                        } else {
                            log::info!("[sa] {} read failed, built-in defaults", CONFIG_NAME);
                        }
                    } else {
                        log::info!(
                            "[sa] {} TOO BIG: {} bytes > {} limit, WHOLE FILE IGNORED, built-in defaults",
                            CONFIG_NAME,
                            size,
                            MAX_BYTES
                        );
                    }
                }
                nn_close_file(file);
            } else {
                log::info!("[sa] no {} (0x{:08X}), built-in defaults", CONFIG_NAME, code);
            }
            forge::sys::fs::forge_fs_unmountSaveData();
        }
    } else {
        log::info!("[sa] savedata mount failed, built-in defaults");
    }
    CONFIG_BYTES.store(len as u32, Ordering::Relaxed);
    if len > 0 {
        let buf = unsafe { &*CFG_BUF.0.get() };
        if let Ok(text) = core::str::from_utf8(&buf[..len]) {
            parse(text);
        } else {
            log::info!("[sa] {} is not valid UTF-8, built-in defaults", CONFIG_NAME);
        }
    }
}
