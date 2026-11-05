//! 猎猫插件（INI 可配版）：终结爪抗打断 + 回避保护 + ZL/ZR 映射
//!
//! 与旧版 _plugin_sa 的区别只是把所有硬编码常量搬进 prowler_sa.ini。
//! INI 不存在时，行为与旧版逐条一致。
//!
//! 恢复状态机仍在 forge_onUpdate 里推进（保守方案，只加了日志）：
//!   · 武装时记下受击前的动作；
//!   · N 拍后若还在硬直就切回去，并把坐标锁回受击位置；
//!   · 每一步失败都写一行 abort，写明是 type / act / target 哪一条挡住的；
//!   · 切回去之后下一拍回读实际动作，用 OK / FAILED 判定，不再用 change_action 的返回值。

#![no_std]

mod config;

use core::sync::atomic::{AtomicU32, Ordering};
use forge::input::{Button, Input};

static BASE: AtomicU32 = AtomicU32::new(0);
static CUR: AtomicU32 = AtomicU32::new(0); // 最近一次看到的猎猫指针
static LAST_PLAYER: AtomicU32 = AtomicU32::new(0); // 用于跨任务检测指针变化
static FRAME: AtomicU32 = AtomicU32::new(0); // 受击处理入口调用计数（=帧驱动）

// 终结爪恢复
static PENDING: AtomicU32 = AtomicU32::new(0); // 还有几拍执行恢复
static RESTORE_ACT: AtomicU32 = AtomicU32::new(0); // 恢复到哪个动作
static POS_HOLD: AtomicU32 = AtomicU32::new(0); // 剩余锁位拍数
static HIT_X: AtomicU32 = AtomicU32::new(0);
static HIT_Y: AtomicU32 = AtomicU32::new(0);
static HIT_Z: AtomicU32 = AtomicU32::new(0);

// 恢复后的回读校验
static VERIFY_TICKS: AtomicU32 = AtomicU32::new(0);
static VERIFY_TARGET: AtomicU32 = AtomicU32::new(0);

// 动作切换记录
static PREV_ACT: AtomicU32 = AtomicU32::new(0xFFFF);
static ACT_SEQ: AtomicU32 = AtomicU32::new(0);

// ZL/ZR 动作请求，在受击钩子里执行
static ZL_REQ: AtomicU32 = AtomicU32::new(0);
static ZR_REQ: AtomicU32 = AtomicU32::new(0);
// 诊断：记录 "-" 按下时的动作与随后 90 次调用内的动作切换
static MINUS_TICK: AtomicU32 = AtomicU32::new(0);

// 回避：每个动作开始后保护 N 次；后空翻额外带尾窗
static EV_ACT: AtomicU32 = AtomicU32::new(0xFFFF);
static EV_FRAMES: AtomicU32 = AtomicU32::new(0);
static BF_ACTIVE: AtomicU32 = AtomicU32::new(0);
static BF_TAIL: AtomicU32 = AtomicU32::new(0);

// ---- MHFX：拦截受击时的闪光（跨武器特效 SDK） ----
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
    fn mhfx_placement_from_actor(
        p: *mut MhfxPlacement,
        hunter: *const core::ffi::c_void,
        scale: f32,
    ) -> i32;
    fn mhfx_gp_sound(
        ctx: *mut MhfxContext,
        hunter: *mut core::ffi::c_void,
        world_position: *const f32,
    ) -> i32;
}

/// 效果 2 = 斩裂火花（w04_005，最小、点状）。
const MHFX_FLASH: u32 = 2;
const MHFX_FLASH_SOUND: bool = true;

unsafe fn mhfx_flash(player: u32) {
    if MHFX_OPEN.load(Ordering::Relaxed) == 0 {
        return;
    }
    let hunter = player as *mut core::ffi::c_void;
    let _ = unsafe { mhfx_emit_actor(core::ptr::addr_of_mut!(MHFX), MHFX_FLASH, hunter) };
    if MHFX_FLASH_SOUND {
        let mut p = MhfxPlacement {
            position: [0.0; 3],
            scale: [1.0; 3],
            euler: [0.0; 3],
            area: 0,
        };
        let _ = unsafe {
            mhfx_placement_from_actor(
                core::ptr::addr_of_mut!(p),
                player as *const core::ffi::c_void,
                1.0,
            )
        };
        let _ = unsafe {
            mhfx_gp_sound(core::ptr::addr_of_mut!(MHFX), hunter, p.position.as_ptr())
        };
    }
}

// 减伤用的动作锁存（ENABLE_DAMAGE_SCALE=false 时不参与任何逻辑）
static LATCH_ACT: AtomicU32 = AtomicU32::new(0xFFFF);
static LATCH_FRAME: AtomicU32 = AtomicU32::new(0);

static LOGS: AtomicU32 = AtomicU32::new(0);

// 治疗记录（诊断用）
static TICK: AtomicU32 = AtomicU32::new(0);
static HEALS: AtomicU32 = AtomicU32::new(0);
static LAST_HEAL_TICK: AtomicU32 = AtomicU32::new(0);

const ACT_TYPE: u32 = 0x2506;
const ACT_NO: u32 = 0x250A;
const POS_OFF: u32 = 0x40;
const HIT_PENDING: u32 = 12768;
const HP_OFF: u32 = 5078;
const HP_MAX_OFF: u32 = 5080;

/// 每帧的受击处理入口（文件级已核对 main+0x2EE508 == push {r4-r11,lr}）
const SITE_ATTACK: u32 = 0x002E_E508;
/// 动作切换
const CHANGE_ACTION: u32 = 0x002A_B670;
/// 玩家 HP 增减核心（文件级已核对 main+0x2A451C == push {r4-r7,r11,lr}）
const SITE_HP_DELTA: u32 = 0x002A_451C;
/// 猎猫 vtable
const PR_VTABLE: u32 = 0x0175_15EC;

const ARM_PUSH_R4_R11_LR: u32 = 0xE92D_4FF0;
const ARM_PUSH_R4_R7_R11_LR: u32 = 0xE92D_48F0;

/// 只给下面这条已关闭的减伤路径参考，和 [claw.armor] 列表无关。
const ACT_CLAW: u32 = 69;
const ACT_CLAW_AIR: u32 = 102;

/// 终结爪 105，以及怀疑是「烈·爪终结」的 107
const ACT_CLAW_FINISH: u32 = 105;
const ACT_CLAW_FINISH_EX: u32 = 107;

/// 承伤百分比：普通状态 / 69 / 102
const PCT_NORMAL: i32 = 85;
const PCT_CLAW: i32 = 70;
const PCT_CLAW_AIR: i32 = 60;

/// 受击结算前减伤总开关。关掉时插件只剩抗打断与回避。
const ENABLE_DAMAGE_SCALE: bool = false;
/// 治疗记录开关（诊断用）。
const ENABLE_HEAL_LOG: bool = false;
const HEAL_LOG_LIMIT: u32 = 3000;
/// 实机排查用：true 时启动忙等约 3 秒，卡顿可见说明插件已加载
const LOAD_PROBE_SPIN: bool = false;

macro_rules! dbg_log {
    ($($arg:tt)*) => {
        if LOGS.fetch_add(1, Ordering::Relaxed) < config::LOG_LIMIT.load(Ordering::Relaxed) {
            ::log::info!($($arg)*);
        }
    };
}

unsafe fn rd16(a: u32) -> u16 {
    unsafe { core::ptr::read_volatile(a as *const u16) }
}
unsafe fn rd8(a: u32) -> u8 {
    unsafe { core::ptr::read_volatile(a as *const u8) }
}
unsafe fn rd32(a: u32) -> u32 {
    unsafe { core::ptr::read_volatile(a as *const u32) }
}
unsafe fn wr8(a: u32, v: u8) {
    unsafe { core::ptr::write_volatile(a as *mut u8, v) }
}
unsafe fn wr32(a: u32, v: u32) {
    unsafe { core::ptr::write_volatile(a as *mut u32, v) }
}

fn is_ptr(p: u32) -> bool {
    p >= 0x1000_0000 && p < 0xF000_0000 && (p & 3) == 0
}

fn is_prowler(player: u32) -> bool {
    if !is_ptr(player) {
        return false;
    }
    let vt = unsafe { rd32(player) };
    vt == BASE.load(Ordering::Relaxed).wrapping_add(PR_VTABLE)
}

fn act_of(player: u32) -> (u32, u32) {
    unsafe {
        (
            rd16(player.wrapping_add(ACT_TYPE)) as u32,
            rd16(player.wrapping_add(ACT_NO)) as u32,
        )
    }
}

fn is_flinch(ty: u32, act: u32) -> bool {
    config::FLINCH.matches_any(ty, act)
}

/// 受击类动作类型（默认 64 / 256）。出现这些类型 = 被打断，不看具体动作号。
fn is_reaction(ty: u32) -> bool {
    config::REACTION.contains(ty)
}

/// 「这一下把动作打掉了」的统一判据：类型命中受击类型，或动作号命中补充列表。
fn interrupted(ty: u32, act: u32) -> bool {
    is_reaction(ty) || is_flinch(ty, act)
}

fn is_armor(target_type: u32, ty: u32, act: u32) -> bool {
    config::ARMOR.matches_armor(target_type, ty, act)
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

/// 清空所有瞬时状态。换人 / 离开任务 / 指针失效时调用。
fn reset_transient() {
    PENDING.store(0, Ordering::Relaxed);
    POS_HOLD.store(0, Ordering::Relaxed);
    EV_ACT.store(0xFFFF, Ordering::Relaxed);
    EV_FRAMES.store(0, Ordering::Relaxed);
    PREV_ACT.store(0xFFFF, Ordering::Relaxed);
    BF_ACTIVE.store(0, Ordering::Relaxed);
    BF_TAIL.store(0, Ordering::Relaxed);
    LATCH_ACT.store(0xFFFF, Ordering::Relaxed);
    LATCH_FRAME.store(0, Ordering::Relaxed);
    RESTORE_ACT.store(0, Ordering::Relaxed);
    VERIFY_TICKS.store(0, Ordering::Relaxed);
}

fn damage_percent(ty: u32, act: u32) -> i32 {
    if act == ACT_CLAW {
        return PCT_CLAW;
    }
    if act == ACT_CLAW_AIR {
        return PCT_CLAW_AIR;
    }
    if is_flinch(ty, act) {
        let frame = FRAME.load(Ordering::Relaxed);
        if frame.wrapping_sub(LATCH_FRAME.load(Ordering::Relaxed)) <= 3 {
            let latched = LATCH_ACT.load(Ordering::Relaxed);
            if latched == ACT_CLAW {
                return PCT_CLAW;
            }
            if latched == ACT_CLAW_AIR {
                return PCT_CLAW_AIR;
            }
        }
    }
    PCT_NORMAL
}

fn scale_damage(delta: i32, percent: i32) -> i32 {
    let scaled = (delta as i64 * percent as i64) / 100;
    let scaled = if scaled > -1 { -1 } else { scaled };
    scaled as i32
}

// ---------------------------------------------------------------- hook 1
#[forge::hook(offset = 0x002E_E508)]
fn on_attack_tick(player: u32) -> i32 {
    unsafe {
        if !is_prowler(player) {
            ZL_REQ.store(0, Ordering::Relaxed);
            ZR_REQ.store(0, Ordering::Relaxed);
            return original!(player);
        }
        FRAME.fetch_add(1, Ordering::Relaxed);

        let previous = LAST_PLAYER.swap(player, Ordering::Relaxed);
        if previous != player {
            reset_transient();
        }
        CUR.store(player, Ordering::Relaxed);

        let (ty, act) = act_of(player);
        let prev_act = PREV_ACT.swap(act, Ordering::Relaxed);
        if prev_act != act {
            let seq = ACT_SEQ.fetch_add(1, Ordering::Relaxed);
            let interesting = config::LOG_ALL_ACTS.load(Ordering::Relaxed)
                || prev_act == ACT_CLAW_FINISH
                || prev_act == ACT_CLAW_FINISH_EX
                || act == ACT_CLAW_FINISH
                || act == ACT_CLAW_FINISH_EX;
            if interesting {
                dbg_log!("[act] #{} {} -> {} ty={}", seq, prev_act, act, ty);
            }
            if act == ACT_CLAW_FINISH_EX {
                dbg_log!("[act] *** 107 seen: prev={} ty={} ***", prev_act, ty);
            }
        }

        // 诊断："-" 按下后 90 次调用内的动作变化（默认关）
        if config::MINUS_DIAG.load(Ordering::Relaxed) {
            let tick = TICK.load(Ordering::Relaxed);
            let since_minus = tick.wrapping_sub(MINUS_TICK.load(Ordering::Relaxed));
            if since_minus <= 90 && prev_act != act {
                dbg_log!("[minus] +{} {} -> {} ty={}", since_minus, prev_act, act, ty);
            }
        }

        // ---- ZL / ZR 映射 ----
        if ZL_REQ.swap(0, Ordering::Relaxed) == 1 {
            if config::MAPPING.load(Ordering::Relaxed) && config::ZL_ENABLED.load(Ordering::Relaxed) {
                let _ = change_action(
                    player,
                    config::ZL_TYPE.load(Ordering::Relaxed) as i32,
                    config::ZL_ACT.load(Ordering::Relaxed) as i32,
                    0,
                );
            }
            return original!(player);
        }
        if ZR_REQ.swap(0, Ordering::Relaxed) == 1 {
            if config::MAPPING.load(Ordering::Relaxed) && config::ZR_ENABLED.load(Ordering::Relaxed) {
                let _ = change_action(
                    player,
                    config::ZR_TYPE.load(Ordering::Relaxed) as i32,
                    config::ZR_ACT.load(Ordering::Relaxed) as i32,
                    0,
                );
            }
            return original!(player);
        }

        LATCH_ACT.store(act, Ordering::Relaxed);
        LATCH_FRAME.store(FRAME.load(Ordering::Relaxed), Ordering::Relaxed);

        // ---- 回避类 ----
        let evade_type = config::EVADE_TYPE.load(Ordering::Relaxed);
        if config::EVADE_ENABLED.load(Ordering::Relaxed) && ty == evade_type {
            let backflip_act = config::BACKFLIP_ACT.load(Ordering::Relaxed);
            let last = EV_ACT.load(Ordering::Relaxed);
            if last != act {
                EV_ACT.store(act, Ordering::Relaxed);
                EV_FRAMES.store(0, Ordering::Relaxed);
                if act == backflip_act {
                    BF_ACTIVE.store(1, Ordering::Relaxed);
                    BF_TAIL.store(0, Ordering::Relaxed);
                } else {
                    BF_ACTIVE.store(0, Ordering::Relaxed);
                    BF_TAIL.store(0, Ordering::Relaxed);
                }
            }
            let used = EV_FRAMES.load(Ordering::Relaxed);
            let limit = if act == backflip_act {
                config::BACKFLIP_FRAMES.load(Ordering::Relaxed)
            } else {
                config::EVADE_FRAMES.load(Ordering::Relaxed)
            };
            if used < limit {
                EV_FRAMES.store(used + 1, Ordering::Relaxed);
                if rd8(player.wrapping_add(HIT_PENDING)) != 0 {
                    dbg_log!("[evade] act={} hit_at={}/{} ty={}", act, used + 1, limit, ty);
                    wr8(player.wrapping_add(HIT_PENDING), 0);
                    mhfx_flash(player);
                    return 1;
                }
            }
            return original!(player);
        }
        // 离开回避类：清状态；后空翻结束就开尾窗
        EV_ACT.store(0xFFFF, Ordering::Relaxed);
        EV_FRAMES.store(0, Ordering::Relaxed);
        if BF_ACTIVE.swap(0, Ordering::Relaxed) == 1
            && config::EVADE_ENABLED.load(Ordering::Relaxed)
        {
            BF_TAIL.store(
                config::BACKFLIP_TAIL_FRAMES.load(Ordering::Relaxed),
                Ordering::Relaxed,
            );
        }
        let tail = BF_TAIL.load(Ordering::Relaxed);
        if config::EVADE_ENABLED.load(Ordering::Relaxed) && tail > 0 {
            BF_TAIL.store(tail - 1, Ordering::Relaxed);
            if rd8(player.wrapping_add(HIT_PENDING)) != 0 {
                dbg_log!("[evade] tail hit_left={} act={}", tail, act);
                wr8(player.wrapping_add(HIT_PENDING), 0);
                mhfx_flash(player);
                return 1;
            }
            return original!(player);
        }

        // ---- 霸体动作：只有受击当帧确实在列表里才武装恢复 ----
        let target_type = config::TARGET_TYPE.load(Ordering::Relaxed);
        if ty != target_type || !is_armor(target_type, ty, act) {
            // 74 磨爪之类不在列表里：原样放行，不锁位、不恢复
            return original!(player);
        }

        let px = rd32(player.wrapping_add(POS_OFF));
        let py = rd32(player.wrapping_add(POS_OFF + 4));
        let pz = rd32(player.wrapping_add(POS_OFF + 8));

        let r = original!(player);

        let (ty_after, act_after) = act_of(player);
        if act_after != act && interrupted(ty_after, act_after) {
            HIT_X.store(px, Ordering::Relaxed);
            HIT_Y.store(py, Ordering::Relaxed);
            HIT_Z.store(pz, Ordering::Relaxed);
            RESTORE_ACT.store(act, Ordering::Relaxed);
            let delay = config::RESTORE_DELAY.load(Ordering::Relaxed);
            PENDING.store(delay, Ordering::Relaxed);
            POS_HOLD.store(
                delay + config::POS_HOLD_FRAMES.load(Ordering::Relaxed),
                Ordering::Relaxed,
            );
            dbg_log!(
                "[sa] claw {} (ty={}) hit -> flinch {} (ty={}), restore in {}f",
                act,
                ty,
                act_after,
                ty_after,
                delay
            );
        } else if act_after != act {
            dbg_log!("[sa] claw {} -> {} (normal transition)", act, act_after);
        }
        r
    }
}

// ---------------------------------------------------------------- hook 2
fn log_heal(player: u32, delta: i32) {
    let n = HEALS.fetch_add(1, Ordering::Relaxed);
    if n >= HEAL_LOG_LIMIT {
        return;
    }
    let tick = TICK.load(Ordering::Relaxed);
    let last = LAST_HEAL_TICK.swap(tick, Ordering::Relaxed);
    let dt = tick.wrapping_sub(last);
    unsafe {
        let hp = rd16(player.wrapping_add(HP_OFF)) as u32;
        let hp_max = rd16(player.wrapping_add(HP_MAX_OFF)) as u32;
        let vt = rd32(player).wrapping_sub(BASE.load(Ordering::Relaxed));
        log::info!(
            "[heal] n={} t={} dt={} d=+{} hp={}/{} vt={:#x}",
            n, tick, dt, delta, hp, hp_max, vt
        );
    }
}

#[forge::hook(offset = 0x002A_451C)]
fn on_hp_delta(player: u32, delta: i32, mode: i32) -> i32 {
    if delta > 0 {
        if !ENABLE_HEAL_LOG {
            return original!(player, delta, mode);
        }
        let r = original!(player, delta, mode);
        log_heal(player, delta);
        return r;
    }
    if !ENABLE_DAMAGE_SCALE || delta >= 0 || !is_prowler(player) {
        return original!(player, delta, mode);
    }
    let (ty, act) = act_of(player);
    let percent = damage_percent(ty, act);
    let scaled = scale_damage(delta, percent);
    if percent != PCT_NORMAL {
        dbg_log!("[sa] damage {} -> {} ({}%)", delta, scaled, percent);
    }
    original!(player, scaled, mode)
}

// ---------------------------------------------------------------- per frame
#[unsafe(no_mangle)]
pub extern "C" fn forge_onUpdate(_dt: f32) {
    TICK.fetch_add(1, Ordering::Relaxed);

    if config::MAPPING.load(Ordering::Relaxed) {
        if config::ZL_ENABLED.load(Ordering::Relaxed) && Input::is_button_pressed(Button::ZL) {
            ZL_REQ.store(1, Ordering::Relaxed);
        }
        if config::ZR_ENABLED.load(Ordering::Relaxed) && Input::is_button_pressed(Button::ZR) {
            ZR_REQ.store(1, Ordering::Relaxed);
        }
    }

    if config::MINUS_DIAG.load(Ordering::Relaxed) && Input::is_button_pressed(Button::Minus) {
        MINUS_TICK.store(TICK.load(Ordering::Relaxed), Ordering::Relaxed);
        let p = CUR.load(Ordering::Relaxed);
        if is_prowler(p) {
            let (ty, act) = act_of(p);
            dbg_log!("[minus] pressed at {}/{}", ty, act);
        } else {
            dbg_log!("[minus] pressed (no prowler)");
        }
    }

    if MHFX_OPEN.load(Ordering::Relaxed) == 1 {
        unsafe {
            mhfx_tick(core::ptr::addr_of_mut!(MHFX));
        }
    }

    // 回切后的回读校验：连续看几拍，中途只要落到目标动作就算成功。
    // （切过去之后又马上被第二下打走的情况，不该记成失败。）
    let verify = VERIFY_TICKS.load(Ordering::Relaxed);
    if verify > 0 {
        let p = CUR.load(Ordering::Relaxed);
        if !is_prowler(p) {
            VERIFY_TICKS.store(0, Ordering::Relaxed);
            dbg_log!("[sa] restore verify skipped: not prowler");
        } else {
            let (ty, act) = act_of(p);
            let target = VERIFY_TARGET.load(Ordering::Relaxed);
            if act == target {
                VERIFY_TICKS.store(0, Ordering::Relaxed);
                dbg_log!("[sa] restore verify OK: ty={} act={}", ty, act);
            } else if verify == 1 {
                VERIFY_TICKS.store(0, Ordering::Relaxed);
                dbg_log!(
                    "[sa] restore verify FAILED: ty={} act={} want={}",
                    ty,
                    act,
                    target
                );
            } else {
                VERIFY_TICKS.store(verify - 1, Ordering::Relaxed);
            }
        }
    }

    let target_type = config::TARGET_TYPE.load(Ordering::Relaxed);

    // 锁位：只在「恢复待执行 / 刚恢复完」的窗口内生效
    let hold = POS_HOLD.load(Ordering::Relaxed);
    if hold > 0 {
        let p = CUR.load(Ordering::Relaxed);
        if is_prowler(p) {
            let (ty, act) = act_of(p);
            if interrupted(ty, act) || is_armor(target_type, ty, act) {
                POS_HOLD.store(hold - 1, Ordering::Relaxed);
                unsafe {
                    wr32(p.wrapping_add(POS_OFF), HIT_X.load(Ordering::Relaxed));
                    wr32(p.wrapping_add(POS_OFF + 4), HIT_Y.load(Ordering::Relaxed));
                    wr32(p.wrapping_add(POS_OFF + 8), HIT_Z.load(Ordering::Relaxed));
                }
            } else {
                POS_HOLD.store(0, Ordering::Relaxed);
            }
        } else {
            POS_HOLD.store(0, Ordering::Relaxed);
        }
    }

    // 延迟恢复
    let pending = PENDING.load(Ordering::Relaxed);
    if pending == 0 {
        return;
    }
    PENDING.store(pending - 1, Ordering::Relaxed);
    if pending != 1 {
        return;
    }

    let p = CUR.load(Ordering::Relaxed);
    if !is_prowler(p) {
        PENDING.store(0, Ordering::Relaxed);
        return;
    }
    let (ty, act) = act_of(p);
    let target = RESTORE_ACT.load(Ordering::Relaxed);

    // 不再按类型判断：实测受击后 type 会变成 64（25/36）或 256（5），
    // 目标动作的 type（16）在这时早已不成立。判据只剩「当前仍在硬直」+「目标在霸体列表」。
    if !interrupted(ty, act) {
        PENDING.store(0, Ordering::Relaxed);
        dbg_log!("[sa] restore abort: act ty={} act={} target={}", ty, act, target);
        return;
    }
    if !is_armor(target_type, target_type, target) {
        PENDING.store(0, Ordering::Relaxed);
        dbg_log!(
            "[sa] restore abort: target ty={} act={} target={}",
            ty,
            act,
            target
        );
        return;
    }

    unsafe {
        let _ = change_action(p, target_type as i32, target as i32, 0);
    }
    dbg_log!(
        "[sa] restore {} -> {} sent (next tick verifies)",
        act,
        target
    );
    VERIFY_TARGET.store(target, Ordering::Relaxed);
    VERIFY_TICKS.store(4, Ordering::Relaxed);
}

#[forge::entry]
fn main() {
    let base = forge::mem::text_addr();
    BASE.store(base, Ordering::Relaxed);

    config::load();
    if !config::ENABLED.load(Ordering::Relaxed) {
        log::info!("[sa] disabled by INI, no hook installed");
        return;
    }

    let mhfx_r = unsafe { mhfx_open(core::ptr::addr_of_mut!(MHFX), base) };
    MHFX_OPEN.store(1, Ordering::Relaxed);

    let site = base.wrapping_add(SITE_ATTACK);
    let sig = unsafe { rd32(site) };
    if sig != ARM_PUSH_R4_R11_LR {
        log::info!("[sa] attack site {:#010x} sig={:#010x} NOT MATCHED, abort", site, sig);
        return;
    }
    forge::install_hook!(base, on_attack_tick);

    let mut hp_ok = false;
    if ENABLE_DAMAGE_SCALE || ENABLE_HEAL_LOG {
        let hp_site = base.wrapping_add(SITE_HP_DELTA);
        let hp_sig = unsafe { rd32(hp_site) };
        if hp_sig == ARM_PUSH_R4_R7_R11_LR {
            forge::install_hook!(base, on_hp_delta);
            hp_ok = true;
        } else {
            log::info!("[sa] hp site {:#010x} sig={:#010x} NOT MATCHED", hp_site, hp_sig);
        }
    }

    log::info!(
        "[sa] ready v{} base={:#010x} mhfx={} attack_hook=ok hp_hook={} log_limit={} armor={} flinch={} reaction={} evade={} ini={}B",
        env!("CARGO_PKG_VERSION"),
        base,
        mhfx_r,
        hp_ok,
        config::LOG_LIMIT.load(Ordering::Relaxed),
        config::ARMOR.len(),
        config::FLINCH.len(),
        config::REACTION.len(),
        config::EVADE_ENABLED.load(Ordering::Relaxed),
        config::CONFIG_BYTES.load(Ordering::Relaxed)
    );

    // 把实际加载到的配置打出来，INI 有没有被正确解析一眼可见
    let default_type = config::TARGET_TYPE.load(Ordering::Relaxed);
    for i in 0..config::ARMOR.len() {
        let (ty, act) = config::ARMOR.get(i);
        log::info!(
            "[sa] armor[{}] = {}:{}",
            i,
            if ty == 0 { default_type } else { ty },
            act
        );
    }
    for i in 0..config::REACTION.len() {
        log::info!("[sa] reaction[{}] = ty {}", i, config::REACTION.get(i));
    }

    if LOAD_PROBE_SPIN {
        let mut i: u32 = 0;
        while i < 600_000_000 {
            unsafe { core::ptr::read_volatile(&mut i) };
            i += 1;
        }
        log::info!("[sa] load probe done");
    }
}
