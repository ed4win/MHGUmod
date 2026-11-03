//! 猎猫插件：终结爪霸体 + 单次后空翻无敌
//!
//! 1) 终结爪 16/69：掉血但不断招。只把「被击硬直」动作（4/25/100/101）拉回 69，
//!    正常打完切动作（如 102）一律放行，避免反复重播。
//! 2) 后空翻 type1/325：单次动作；动作期与结束尾部共享最多 36 帧保护预算。
//!    不续翻、不锁坐标、不播放 MHFX。
//!
//! 受击入口 main+0x2EE508 是每帧调用的，所以这里同时充当帧驱动。

#![no_std]

use core::sync::atomic::{AtomicU32, Ordering};

static BASE: AtomicU32 = AtomicU32::new(0);
static CUR: AtomicU32 = AtomicU32::new(0);
static GUARD: AtomicU32 = AtomicU32::new(0);
static HITS: AtomicU32 = AtomicU32::new(0);
static SA_LOGS: AtomicU32 = AtomicU32::new(0);   // 受击日志配额
static WIN_LOGS: AtomicU32 = AtomicU32::new(0);  // 69 window 日志配额
static RST_LOGS: AtomicU32 = AtomicU32::new(0);  // restore 日志配额
static BF_LOGS: AtomicU32 = AtomicU32::new(0);   // 翻滚相关日志配额
static IN69: AtomicU32 = AtomicU32::new(0);      // 当前是否在 16/69 里
static HP69: AtomicU32 = AtomicU32::new(0);      // 进入 69 时的 HP
static PENDING: AtomicU32 = AtomicU32::new(0);   // 受击后延迟拉回 69 的剩余帧
static HIT_X: AtomicU32 = AtomicU32::new(0);
static HIT_Y: AtomicU32 = AtomicU32::new(0);
static HIT_Z: AtomicU32 = AtomicU32::new(0);
static SEQ_LAST: AtomicU32 = AtomicU32::new(0xFFFF);  // 上一次记录过的 act
static SEQ_LOGS: AtomicU32 = AtomicU32::new(0);       // 动作变化日志配额
static LAST_SAFE_ACT: AtomicU32 = AtomicU32::new(0);  // 最近的终结爪链 act
static LAST_SAFE_FRAME: AtomicU32 = AtomicU32::new(0);
static POS_HOLD: AtomicU32 = AtomicU32::new(0);

// 后空翻相关
static BF_FRAMES: AtomicU32 = AtomicU32::new(0);
static BF_ACTIVE: AtomicU32 = AtomicU32::new(0);
static FRAME: AtomicU32 = AtomicU32::new(0); // 每帧自增

/// 日志级别：0 = 只打启动一行；1 = 关键事件（受击/拉回）；2 = 全部（含动作切换）
const LOG_LEVEL: u32 = 0;

macro_rules! dbg_log {
    ($($arg:tt)*) => {
        if LOG_LEVEL != 0 {
            ::log::info!($($arg)*);
        }
    };
}

const ACT_TYPE: u32 = 0x2506;
const ACT_NO: u32 = 0x250A;
const POS_OFF: u32 = 0x40;
const HIT_PENDING: u32 = 12768;
const HP_OFF: u32 = 5078; // u16 当前 HP
const SITE_OFF: u32 = 0x002E_E508;
const CHANGE_ACTION: u32 = 0x002A_B670;
const PR_VTABLE: u32 = 0x0175_15EC;

const TARGET_TYPE: u32 = 16;
const TARGET_ACT: u32 = 69;
const GUARD_FRAMES: u32 = 12;
/// 受击后等几帧再把动作拉回 69（让扣血先结算）
const RESTORE_DELAY: u32 = 3;
/// 69 终结爪：实际承受 70%（减伤 30%）
const DMG_TAKE_69: u32 = 70;
/// 102 起飞：实际承受 60%（减伤 40%）
const DMG_TAKE_102: u32 = 60;
/// 猎猫在终结爪链外的实际承伤比例（减伤 15%）
const DMG_TAKE_GENERAL: u32 = 85;
/// 保护 69（终结爪）与 102（起飞）；74 磨爪 不保护
const SAFE_ACTS: [u32; 2] = [69, 102];
/// 离开 69 后不再额外保护（0 = 关闭）
const SAFE_WINDOW: u32 = 0;
/// 拉回后锁定坐标的帧数（抵消击退惯性）
const POS_HOLD_FRAMES: u32 = 12;
const FLINCH_ACTS: [u32; 6] = [4, 5, 25, 36, 100, 101];

const BACKFLIP_TYPE: u32 = 1;
const BACKFLIP_ACT: u32 = 325;
/// 后空翻总无敌窗口上限（60fps，36 ≈ 0.6 秒）
const BACKFLIP_TOTAL_FRAMES: u32 = 36;

unsafe fn rd16(a: u32) -> u16 {
    unsafe { core::ptr::read_volatile(a as *const u16) }
}
unsafe fn rd32(a: u32) -> u32 {
    unsafe { core::ptr::read_volatile(a as *const u32) }
}
unsafe fn wr8(a: u32, v: u8) {
    unsafe { core::ptr::write_volatile(a as *mut u8, v) }
}
unsafe fn wr16(a: u32, v: u16) {
    unsafe { core::ptr::write_volatile(a as *mut u16, v) }
}
unsafe fn wr32(a: u32, v: u32) {
    unsafe { core::ptr::write_volatile(a as *mut u32, v) }
}

fn is_ptr(p: u32) -> bool {
    p >= 0x1000_0000 && p < 0xF000_0000 && (p & 3) == 0
}

// ---- MHGU AnyWeapon FX SDK ----
#[repr(C)]
struct MhfxContext {
    w: [u32; 20],
}

#[repr(C)]
struct MhfxPlacement {
    position: [f32; 3],
    scale: [f32; 3],
    euler: [f32; 3],
    area: u32,
}

static mut MHFX: MhfxContext = MhfxContext { w: [0; 20] };
static MHFX_OPEN: AtomicU32 = AtomicU32::new(0);

unsafe extern "C" {
    fn mhfx_open(ctx: *mut MhfxContext, main_base: u32) -> i32;
    fn mhfx_tick(ctx: *mut MhfxContext) -> u32;
    fn mhfx_emit_actor(ctx: *mut MhfxContext, effect: u32, hunter: *mut core::ffi::c_void) -> i32;
    fn mhfx_gp_sound(
        ctx: *mut MhfxContext,
        hunter: *mut core::ffi::c_void,
        world_position: *const f32,
    ) -> i32;
    fn mhfx_placement_from_actor(
        p: *mut MhfxPlacement,
        hunter: *const core::ffi::c_void,
        scale: f32,
    ) -> i32;
}

const MHFX_VALOR_GP: u32 = 3;
/// 实机排查用开关：false = 完全不碰 mhfx（不初始化、不 tick、不播特效）
const ENABLE_MHFX: bool = false;
/// 加载探针：true 时初始化会忙等约 3 秒（用来确认插件是否被加载）
const LOAD_PROBE_SPIN: bool = false;

unsafe fn mhfx_play_gp(player: u32) {
    if !ENABLE_MHFX {
        return;
    }
    if MHFX_OPEN.load(Ordering::Relaxed) == 0 {
        return;
    }
    // 只播光效：mhfx_gp_sound 需要武器的 GP 上下文，猎猫身上没有，调用会静默失败，
    // 所以这里不再尝试音效（实机验证：有光效、无音效）。
    let ctx = core::ptr::addr_of_mut!(MHFX);
    let hunter = player as *mut core::ffi::c_void;
    let _ = unsafe { mhfx_emit_actor(ctx, MHFX_VALOR_GP, hunter) };
}
unsafe fn change_action(player: u32, ty: i32, act: i32, flags: i32) -> i32 {
    let base = BASE.load(Ordering::Relaxed);
    if base == 0 {
        return -1;
    }
    let f: unsafe extern "C" fn(u32, i32, i32, i32) -> i32 =
        unsafe { core::mem::transmute(base.wrapping_add(CHANGE_ACTION)) };
    unsafe { f(player, ty, act, flags) }
}

fn act_of(player: u32) -> (u32, u32) {
    unsafe {
        (
            rd16(player.wrapping_add(ACT_TYPE)) as u32,
            rd16(player.wrapping_add(ACT_NO)) as u32,
        )
    }
}

fn is_prowler(player: u32) -> bool {
    if !is_ptr(player) {
        return false;
    }
    let vt = unsafe { rd32(player) };
    vt == BASE.load(Ordering::Relaxed).wrapping_add(PR_VTABLE)
}

fn is_safe_act(a: u32) -> bool {
    let mut i = 0;
    while i < SAFE_ACTS.len() {
        if SAFE_ACTS[i] == a {
            return true;
        }
        i += 1;
    }
    false
}

fn is_flinch(a: u32) -> bool {
    let mut i = 0;
    while i < FLINCH_ACTS.len() {
        if FLINCH_ACTS[i] == a {
            return true;
        }
        i += 1;
    }
    false
}

fn log_once(msg: &str, act: u32) {
    let n = BF_LOGS.fetch_add(1, Ordering::Relaxed);
    if n < 80 {
        dbg_log!("[sa] {}: act {}", msg, act);
    }
}

#[forge::hook(offset = 0x002E_E508)]
fn on_receive_attack(player: u32) -> i32 {
    unsafe {
        if !is_prowler(player) {
            return original!(player);
        }
        let (ty, act) = act_of(player);

        // ---------- 69 期间的动作变化记录（看磨爪/飞出去是不是不同 act） ----------
        if ty == TARGET_TYPE {
            let last = SEQ_LAST.load(Ordering::Relaxed);
            if last != act {
                SEQ_LAST.store(act, Ordering::Relaxed);
                let n = SEQ_LOGS.fetch_add(1, Ordering::Relaxed);
                if n < 1500 {
                    dbg_log!("[sa] act: {} -> {} (ty {})", last, act, ty);
                }
            }
        } else {
            SEQ_LAST.store(0xFFFF, Ordering::Relaxed);
        }

        // ---------- 69 窗口 HP 记录：进入时存 HP，离开时打印差额 ----------
        if ty == TARGET_TYPE && act == TARGET_ACT {
            if IN69.swap(1, Ordering::Relaxed) == 0 {
                HP69.store(rd16(player.wrapping_add(HP_OFF)) as u32, Ordering::Relaxed);
            }
        } else if IN69.swap(0, Ordering::Relaxed) == 1 {
            let hp_now = rd16(player.wrapping_add(HP_OFF)) as u32;
            let hp_in = HP69.load(Ordering::Relaxed);
            let n = WIN_LOGS.fetch_add(1, Ordering::Relaxed);
            if n < 500 {
                dbg_log!(
                    "[sa] 69 window: act {} | hp {} -> {} (delta {})",
                    act, hp_in, hp_now, hp_in as i64 - hp_now as i64
                );
            }
        }

        // ---------- 帧计数（每次进入都是新的一帧） ----------
        FRAME.fetch_add(1, Ordering::Relaxed);

        // ---------- 后空翻状态机：动作内与结束尾巴共用 36 帧 ----------
        let rolling = ty == BACKFLIP_TYPE && act == BACKFLIP_ACT;
        if rolling && BF_ACTIVE.swap(1, Ordering::Relaxed) == 0 {
            BF_FRAMES.store(BACKFLIP_TOTAL_FRAMES, Ordering::Relaxed);
        } else if !rolling {
            BF_ACTIVE.store(0, Ordering::Relaxed);
        }
        let remaining = BF_FRAMES.load(Ordering::Relaxed);
        if remaining > 0 {
            BF_FRAMES.store(remaining - 1, Ordering::Relaxed);
            wr8(player.wrapping_add(HIT_PENDING), 0);
            return 1;
        }

        // ---------- 终结爪霸体 ----------
        // 记录终结爪链的位置（74 -> 69 -> 102），用于被打断后恢复到链上的动作
        if is_safe_act(act) {
            LAST_SAFE_ACT.store(act, Ordering::Relaxed);
            LAST_SAFE_FRAME.store(FRAME.load(Ordering::Relaxed), Ordering::Relaxed);
        }

        // 只有处在终结爪链上、或刚离开链的一小段时间内，才做保护
        let on_chain = is_safe_act(act)
                || FRAME
                    .load(Ordering::Relaxed)
                    .wrapping_sub(LAST_SAFE_FRAME.load(Ordering::Relaxed))
                    < SAFE_WINDOW;
        if !on_chain {
            let hp0 = rd16(player.wrapping_add(HP_OFF));
            let result = original!(player);
            let hp1 = rd16(player.wrapping_add(HP_OFF));
            if hp1 < hp0 {
                let damage = (hp0 - hp1) as u32;
                let taken = damage * DMG_TAKE_GENERAL / 100;
                wr16(player.wrapping_add(HP_OFF), (hp0 as u32 - taken) as u16);
            }
            return result;
        }

        let px = rd32(player.wrapping_add(POS_OFF));
        let py = rd32(player.wrapping_add(POS_OFF + 4));
        let pz = rd32(player.wrapping_add(POS_OFF + 8));

        CUR.store(player, Ordering::Relaxed);
        GUARD.store(GUARD_FRAMES, Ordering::Relaxed);

        let hp0 = rd16(player.wrapping_add(HP_OFF));
        let r = original!(player);
        let hp1 = rd16(player.wrapping_add(HP_OFF));

        let (ty2, act2) = act_of(player);
        // 链上减伤：把超过 DMG_PERCENT 的那部分伤害退回
        let mut hp_final = hp1;
        let mut raw_dmg = 0u32;
        if is_safe_act(act) && hp1 < hp0 {
            let pct = if act == 102 { DMG_TAKE_102 } else { DMG_TAKE_69 };
            let dmg = (hp0 - hp1) as u32;
            let keep = dmg * pct / 100;
            let refund = dmg - keep;
            raw_dmg = dmg;
            if refund > 0 {
                let new_hp = hp1 as u32 + refund;
                wr16(player.wrapping_add(HP_OFF), new_hp as u16);
                hp_final = new_hp as u16;
            }
        }

        // 只有动作真的变了才记录（否则每帧都会刷一条）
        if act2 != act {
            let n = SA_LOGS.fetch_add(1, Ordering::Relaxed);
            if n < 300 {
                if raw_dmg > 0 {
                    dbg_log!(
                        "[sa] chain-hit: {} -> {}(ty {}) hp {} -> {} (raw dmg {}, took {})",
                        act, act2, ty2, hp0, hp_final, raw_dmg, (hp0 - hp_final) as u32
                    );
                } else {
                    dbg_log!(
                        "[sa] chain-hit: {} -> {}(ty {}) hp {} -> {}",
                        act, act2, ty2, hp0, hp_final
                    );
                }
            }
        }
        if is_flinch(act2) {
            // 先让受击动作播几帧（伤害在这一步结算），之后再把动作拉回 69
            HIT_X.store(px, Ordering::Relaxed);
            HIT_Y.store(py, Ordering::Relaxed);
            HIT_Z.store(pz, Ordering::Relaxed);
            PENDING.store(RESTORE_DELAY, Ordering::Relaxed);
            // 从受击当帧就锁位置，覆盖「延迟拉回」的那几帧，避免被击退
            POS_HOLD.store(RESTORE_DELAY + POS_HOLD_FRAMES, Ordering::Relaxed);
            let n = SA_LOGS.fetch_add(1, Ordering::Relaxed);
            if n < 300 {
                dbg_log!(
                    "[sa] hit: act {}(ty {}) -> will restore in {}f, hp {} -> {}",
                    act2, ty2, RESTORE_DELAY, hp0, hp1
                );
            }
        }
        r
    }
}

/// 每帧守护：终结爪只在「被打成硬直」时拉回
#[unsafe(no_mangle)]
pub extern "C" fn forge_onUpdate(_dt: f32) {
    if ENABLE_MHFX {
        unsafe {
            if MHFX_OPEN.load(Ordering::Relaxed) == 1 {
                let _ = mhfx_tick(core::ptr::addr_of_mut!(MHFX));
            }
        }
    }

    // 拉回后锁住坐标，抵消击退惯性
    let ph = POS_HOLD.load(Ordering::Relaxed);
    if ph > 0 {
        POS_HOLD.store(ph - 1, Ordering::Relaxed);
        let p = CUR.load(Ordering::Relaxed);
        if is_prowler(p) {
            unsafe {
                wr32(p.wrapping_add(POS_OFF), HIT_X.load(Ordering::Relaxed));
                wr32(p.wrapping_add(POS_OFF + 4), HIT_Y.load(Ordering::Relaxed));
                wr32(p.wrapping_add(POS_OFF + 8), HIT_Z.load(Ordering::Relaxed));
            }
        }
    }

    // 受击后延迟拉回
    let pd = PENDING.load(Ordering::Relaxed);
    if pd > 0 {
        PENDING.store(pd - 1, Ordering::Relaxed);
        if pd == 1 {
            let p = CUR.load(Ordering::Relaxed);
            if is_prowler(p) {
                let (_ty, act) = act_of(p);
                if is_flinch(act) {
                    unsafe {
                        wr32(p.wrapping_add(POS_OFF), HIT_X.load(Ordering::Relaxed));
                        wr32(p.wrapping_add(POS_OFF + 4), HIT_Y.load(Ordering::Relaxed));
                        wr32(p.wrapping_add(POS_OFF + 8), HIT_Z.load(Ordering::Relaxed));
                    }
                    POS_HOLD.store(POS_HOLD_FRAMES, Ordering::Relaxed);
                    let target = LAST_SAFE_ACT.load(Ordering::Relaxed);
                    let ok = unsafe { change_action(p, TARGET_TYPE as i32, target as i32, 0) };
                    let n = RST_LOGS.fetch_add(1, Ordering::Relaxed);
                    if n < 300 {
                        dbg_log!("[sa] restore: act {} -> {} (pos held {}f), change={}", act, target, POS_HOLD_FRAMES, ok);
                    }
                }
            }
        }
    }

    let g = GUARD.load(Ordering::Relaxed);
    if g == 0 {
        return;
    }
    GUARD.store(g - 1, Ordering::Relaxed);

    let p = CUR.load(Ordering::Relaxed);
    if !is_prowler(p) {
        GUARD.store(0, Ordering::Relaxed);
        return;
    }
    let (ty, act) = act_of(p);
    if ty != TARGET_TYPE {
        GUARD.store(0, Ordering::Relaxed);
        return;
    }
    if act == TARGET_ACT {
        return;
    }
    if is_flinch(act) {
        let ok = unsafe { change_action(p, TARGET_TYPE as i32, TARGET_ACT as i32, 0) };
        let n = SA_LOGS.fetch_add(1, Ordering::Relaxed);
        if n < 300 {
            dbg_log!("[sa] guard: act {} -> 69, change={}", act, ok);
        }
    } else {
        GUARD.store(0, Ordering::Relaxed);
    }
}

#[forge::entry]
fn main() {
    let base = forge::mem::text_addr();
    BASE.store(base, Ordering::Relaxed);
    let site = base.wrapping_add(SITE_OFF);
    let w0 = unsafe { rd32(site) };
    let ok = w0 == 0xE92D_4FF0;
    if ok {
        forge::install_hook!(base, on_receive_attack);
        if ENABLE_MHFX {
            unsafe {
                let r = mhfx_open(core::ptr::addr_of_mut!(MHFX), base);
                MHFX_OPEN.store(1, Ordering::Relaxed);
                let _ = r;
            }
        }
        // 启动只留这一行
        log::info!("[sa] prowler_sa ready base={:#010x} hook=ok mhfx={}", base, ENABLE_MHFX);
    } else {
        log::info!("[sa] prowler_sa base={:#010x} sig={:08x} NOT MATCHED", base, w0);
    }

    // 加载探针：忙等约 3 秒，卡顿可见 = 插件确实被加载了
    if LOAD_PROBE_SPIN {
        let mut i: u32 = 0;
        while i < 600_000_000 {
            unsafe { core::ptr::read_volatile(&mut i); }
            i += 1;
        }
        log::info!("[sa] load probe done");
    }
}
