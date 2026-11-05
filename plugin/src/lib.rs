//! 猎猫插件：终结爪抗打断 + 单次后空翻无敌 + 受击结算前减伤
//!
//! 设计要点（对应交接说明 6.1 / 6.2 / 6.3）：
//!
//! 1. **单一恢复状态机**。只有「受击当帧仍处在 69 / 102」才武装恢复，
//!    恢复目标就是受击前的那个动作本身。不存在第二套 GUARD 窗口，
//!    因此不会再出现 102 被恢复成 69 的路径。
//! 2. **74 磨爪完全排除**。74 既不会被记录成安全动作，也不会被拉回，
//!    也不会被锁位。
//! 3. **回避类（type 1）**。每次回避动作开始后保护 24 次（后空翻、B 跳跃回避、
//!    翻滚等都在内）；后空翻结束后再额外保护 24 次尾窗。只在确实有待处理受击时
//!    拦截，避免吞输入；只有真正拦下一击的那一帧才用 MHFX 播一次闪光。
//! 4. **受击结算前减伤**。挂在玩家 HP 增减核心函数上，把负数 delta
//!    （=承伤）在写进 HP 之前缩放，因此致死判定与橡子回复看到的是同一个
//!    缩放后的数值，不存在「先结算后返血」的不同步问题。
//! 5. 没有任何 HP 回写逻辑。
//!
//! 验证层级：本文件只做到「编译 + 文件级签名核对」（见 _work/check_nso_hook.py）。
//! 两个 hook 点都在入口处校验原始指令字，签名不符时跳过安装并打日志，
//! 不会盲目改写。

#![no_std]

use core::sync::atomic::{AtomicU32, Ordering};
use forge::input::{Button, Input};

static BASE: AtomicU32 = AtomicU32::new(0);
static CUR: AtomicU32 = AtomicU32::new(0); // 最近一次看到的猎猫指针
static LAST_PLAYER: AtomicU32 = AtomicU32::new(0); // 用于跨任务检测指针变化
static FRAME: AtomicU32 = AtomicU32::new(0); // 受击处理入口调用计数（=帧驱动）

// 终结爪恢复
static PENDING: AtomicU32 = AtomicU32::new(0); // 还有几帧执行恢复
static RESTORE_ACT: AtomicU32 = AtomicU32::new(0); // 恢复到哪个动作
static POS_HOLD: AtomicU32 = AtomicU32::new(0); // 剩余锁位帧
static HIT_X: AtomicU32 = AtomicU32::new(0);
static HIT_Y: AtomicU32 = AtomicU32::new(0);
static HIT_Z: AtomicU32 = AtomicU32::new(0);

// 动作切换记录（用于确认 105 之后实际切到哪个 act）
static PREV_ACT: AtomicU32 = AtomicU32::new(0xFFFF);

// ZL/ZR 动作请求，在受击钩子里执行
static ZL_REQ: AtomicU32 = AtomicU32::new(0);
static ZR_REQ: AtomicU32 = AtomicU32::new(0);
// 诊断：记录 "-" 按下时的动作与随后 90 次调用内的动作切换
static MINUS_TICK: AtomicU32 = AtomicU32::new(0);

// 回避类（type 1）：每次动作开始保护 24 次；后空翻额外带 24 次尾窗
static EV_ACT: AtomicU32 = AtomicU32::new(0xFFFF); // 当前回避动作号，用于识别新动作
static EV_FRAMES: AtomicU32 = AtomicU32::new(0); // 本次动作已保护的次数
static BF_ACTIVE: AtomicU32 = AtomicU32::new(0);
static BF_TAIL: AtomicU32 = AtomicU32::new(0); // 后空翻动作结束后的尾窗剩余次数

// ---- MHFX：后空翻无敌触发闪光（跨武器特效 SDK） ----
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
/// 拦截受击时是否同时播放 GP 音效。
const MHFX_FLASH_SOUND: bool = true;

/// 只有真正拦截掉一次受击时才调用，不再是动作结束固定播。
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
            mhfx_placement_from_actor(core::ptr::addr_of_mut!(p), player as *const core::ffi::c_void, 1.0)
        };
        let _ = unsafe {
            mhfx_gp_sound(
                core::ptr::addr_of_mut!(MHFX),
                hunter,
                p.position.as_ptr(),
            )
        };
    }
}

// 减伤用的动作锁存
static LATCH_ACT: AtomicU32 = AtomicU32::new(0xFFFF);
static LATCH_FRAME: AtomicU32 = AtomicU32::new(0);

static LOGS: AtomicU32 = AtomicU32::new(0);

// 治疗记录（诊断用）
static TICK: AtomicU32 = AtomicU32::new(0); // forge_onUpdate 每帧自增，比受击钩子可靠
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

const TARGET_TYPE: u32 = 16;
const ACT_CLAW: u32 = 69;
const ACT_CLAW_AIR: u32 = 102;
const ACT_SHARPEN: u32 = 74;

/// 受击后等几帧再拉回（让当帧的受击结算先跑完）
const RESTORE_DELAY: u32 = 3;
/// 拉回后锁坐标的帧数，抵消击退惯性
const POS_HOLD_FRAMES: u32 = 12;
/// 未超出这个帧数时，减伤仍采用受击当帧锁存的动作
const LATCH_FRESH: u32 = 3;

const FLINCH_ACTS: [u32; 6] = [4, 5, 25, 36, 100, 101];

const BACKFLIP_TYPE: u32 = 1;
const BACKFLIP_ACT: u32 = 325;
const EVADE_FRAMES: u32 = 24;
const BACKFLIP_TAIL_FRAMES: u32 = 24;
/// 终结爪 105，以及怀疑是“烈·爪终结”的 107
const ACT_CLAW_FINISH: u32 = 105;
const ACT_CLAW_FINISH_EX: u32 = 107;
/// 诊断开关：为true时记录所有动作切换（用来抓 "-" 特殊攻击触发的 act）。
/// 抓完就改回 false，避免日志刷满。
const LOG_ALL_ACTS: bool = false;
/// ZL -> 野兽猫 70a 空翻双爪（type 16 / act 70）
const ZL_ACT: u32 = 70;
/// ZR -> 236 “j回一下”（type 1 假设，待实机确认）
const ZR_ACT: u32 = 236;
const ZR_TYPE: u32 = 1;

/// 承伤百分比：普通状态 / 69 / 102
const PCT_NORMAL: i32 = 85;
const PCT_CLAW: i32 = 70;
const PCT_CLAW_AIR: i32 = 60;

/// 受击结算前减伤总开关。关掉时插件只剩抗打断与后空翻。
const ENABLE_DAMAGE_SCALE: bool = false;
/// 治疗记录：把玩家每一次被治疗写进 sdmc:/forge-loader.log。
/// 这是诊断功能，成品发布前应关掉。
const ENABLE_HEAL_LOG: bool = false;
/// 单场最多记录多少条，避免日志无限增长
const HEAL_LOG_LIMIT: u32 = 3000;
/// 实机排查用：true 时启动忙等约 3 秒，卡顿可见说明插件已加载
const LOAD_PROBE_SPIN: bool = false;

macro_rules! dbg_log {
    ($($arg:tt)*) => {
        if LOGS.fetch_add(1, Ordering::Relaxed) < 120 {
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

fn is_flinch(act: u32) -> bool {
    let mut i = 0;
    while i < FLINCH_ACTS.len() {
        if FLINCH_ACTS[i] == act {
            return true;
        }
        i += 1;
    }
    false
}

fn is_claw_chain(act: u32) -> bool {
    act == ACT_CLAW || act == ACT_CLAW_AIR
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

/// 清空所有瞬时状态。换人 / 离开任务 / 指针失效时调用，避免跨任务残留。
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
}

fn damage_percent(player: u32) -> i32 {
    let (_, act) = act_of(player);
    if act == ACT_CLAW {
        return PCT_CLAW;
    }
    if act == ACT_CLAW_AIR {
        return PCT_CLAW_AIR;
    }
    if is_flinch(act) {
        let frame = FRAME.load(Ordering::Relaxed);
        if frame.wrapping_sub(LATCH_FRAME.load(Ordering::Relaxed)) <= LATCH_FRESH {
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
/// 每帧的受击处理入口。同时充当帧驱动、后空翻状态机、终结爪恢复状态机。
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
            // 换了玩家对象（重开任务 / 换角色）：丢掉上一局的残留状态
            reset_transient();
        }
        CUR.store(player, Ordering::Relaxed);

        let (ty, act) = act_of(player);
        // 记录 105/107 附近的动作切换，用来确认“烈·爪终结”的实际 act
        let prev_act = PREV_ACT.swap(act, Ordering::Relaxed);
        if prev_act != act
            && (LOG_ALL_ACTS
                || prev_act == ACT_CLAW_FINISH
                || prev_act == ACT_CLAW_FINISH_EX
                || act == ACT_CLAW_FINISH
                || act == ACT_CLAW_FINISH_EX)
        {
            dbg_log!("[act] {} -> {} ty={}", prev_act, act, ty);
        }

        // 诊断："-" 按下后 90 次调用内的动作变化
        let tick = TICK.load(Ordering::Relaxed);
        let since_minus = tick.wrapping_sub(MINUS_TICK.load(Ordering::Relaxed));
        if since_minus <= 90 && prev_act != act {
            dbg_log!("[minus] +{} {} -> {} ty={}", since_minus, prev_act, act, ty);
        }

        // ---- ZL：野兽猫 70a 空翻双爪（type 16 / act 70） ----
        if ZL_REQ.swap(0, Ordering::Relaxed) == 1 {
            let _ = change_action(player, TARGET_TYPE as i32, ZL_ACT as i32, 0);
            return original!(player);
        }
        // ---- ZR：236 “j回一下”（type 1） ----
        if ZR_REQ.swap(0, Ordering::Relaxed) == 1 {
            let _ = change_action(player, ZR_TYPE as i32, ZR_ACT as i32, 0);
            return original!(player);
        }

        // 记录受击前所在动作，供减伤在结算后仍能取到正确档位
        LATCH_ACT.store(act, Ordering::Relaxed);
        LATCH_FRAME.store(FRAME.load(Ordering::Relaxed), Ordering::Relaxed);

        // ---- 回避类（type 1）：每次动作开始保护 24 次；后空翻额外带尾窗 ----
        if ty == BACKFLIP_TYPE {
            let last = EV_ACT.load(Ordering::Relaxed);
            if last != act {
                EV_ACT.store(act, Ordering::Relaxed);
                EV_FRAMES.store(0, Ordering::Relaxed);
                if act == BACKFLIP_ACT {
                    BF_ACTIVE.store(1, Ordering::Relaxed);
                    BF_TAIL.store(0, Ordering::Relaxed);
                } else {
                    // 切到别的回避动作（如 B 跳跃回避）：后空翻不再补尾窗
                    BF_ACTIVE.store(0, Ordering::Relaxed);
                    BF_TAIL.store(0, Ordering::Relaxed);
                }
            }
            let used = EV_FRAMES.load(Ordering::Relaxed);
            if used < EVADE_FRAMES {
                EV_FRAMES.store(used + 1, Ordering::Relaxed);
                // 只在确实有攻击的帧拦截；没有攻击就放行，避免吞输入
                if unsafe { rd8(player.wrapping_add(HIT_PENDING)) } != 0 {
                    dbg_log!(
                        "[evade] act={} hit_at={}/{} ty={}",
                        act, used + 1, EVADE_FRAMES, ty
                    );
                    wr8(player.wrapping_add(HIT_PENDING), 0);
                    unsafe { mhfx_flash(player) };
                    return 1;
                }
            }
            return original!(player);
        }
        // 离开回避类动作：清状态；如果是后空翻结束，开 24 次尾窗
        EV_ACT.store(0xFFFF, Ordering::Relaxed);
        EV_FRAMES.store(0, Ordering::Relaxed);
        if BF_ACTIVE.swap(0, Ordering::Relaxed) == 1 {
            BF_TAIL.store(BACKFLIP_TAIL_FRAMES, Ordering::Relaxed);
        }
        let tail = BF_TAIL.load(Ordering::Relaxed);
        if tail > 0 {
            BF_TAIL.store(tail - 1, Ordering::Relaxed);
            // 只有这一帧确实有待处理受击才拦截；否则放行，避免吞掉 R 输入
            if unsafe { rd8(player.wrapping_add(HIT_PENDING)) } != 0 {
                dbg_log!(
                    "[evade] tail hit_left={}/{} act={}",
                    tail, BACKFLIP_TAIL_FRAMES, act
                );
                wr8(player.wrapping_add(HIT_PENDING), 0);
                unsafe { mhfx_flash(player) };
                return 1;
            }
            return original!(player);
        }

        // ---- 74 磨爪：明确不进入终结爪恢复状态机 ----
        if act == ACT_SHARPEN {
            return original!(player);
        }

        // ---- 终结爪：只有受击当帧确实在 69 / 102 才武装恢复 ----
        if ty != TARGET_TYPE || !is_claw_chain(act) {
            // 74 磨爪、其它动作：原样放行，不锁位、不恢复
            return original!(player);
        }

        let px = rd32(player.wrapping_add(POS_OFF));
        let py = rd32(player.wrapping_add(POS_OFF + 4));
        let pz = rd32(player.wrapping_add(POS_OFF + 8));

        let r = original!(player);

        let (_, act_after) = act_of(player);
        if act_after != act && is_flinch(act_after) {
            HIT_X.store(px, Ordering::Relaxed);
            HIT_Y.store(py, Ordering::Relaxed);
            HIT_Z.store(pz, Ordering::Relaxed);
            RESTORE_ACT.store(act, Ordering::Relaxed);
            PENDING.store(RESTORE_DELAY, Ordering::Relaxed);
            POS_HOLD.store(RESTORE_DELAY + POS_HOLD_FRAMES, Ordering::Relaxed);
            dbg_log!("[sa] claw {} hit -> flinch {}, restore in {}f", act, act_after, RESTORE_DELAY);
        } else if act_after != act {
            // 正常打完（例如 69 -> 102）：放行，不重播、不拉回
            dbg_log!("[sa] claw {} -> {} (normal transition)", act, act_after);
        }
        r
    }
}

// ---------------------------------------------------------------- hook 2
/// 记录一次玩家被治疗。只写日志，不改任何内存。
///
/// 输出格式（一行一条，便于后续统计间隔与回复量分布）：
///   [heal] n=序号 t=帧 dt=距上次的帧数 d=+回复量 hp=治疗后/上限 vt=vtable偏移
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

/// 玩家 HP 增减核心。负数 delta = 承伤；在这里缩放属于「结算前」，
/// 致死判定与橡子回复随后看到的就是缩放后的同一个数。
/// 正数 delta = 回复，只做记录，不改数值。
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
    let percent = damage_percent(player);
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

    // ZL / ZR 按下：记请求，等下一次受击钩子（游戏上下文）里执行
    if Input::is_button_pressed(Button::ZL) {
        ZL_REQ.store(1, Ordering::Relaxed);
    }
    if Input::is_button_pressed(Button::ZR) {
        ZR_REQ.store(1, Ordering::Relaxed);
    }

    // 诊断："-" 按下时的动作，以及随后 90 次调用内的动作变化
    if Input::is_button_pressed(Button::Minus) {
        MINUS_TICK.store(TICK.load(Ordering::Relaxed), Ordering::Relaxed);
        let p = CUR.load(Ordering::Relaxed);
        if is_prowler(p) {
            let (ty, act) = act_of(p);
            dbg_log!("[minus] pressed at {}/{}", ty, act);
        } else {
            dbg_log!("[minus] pressed (no prowler)");
        }
    }

    // MHFX 每帧驱动；即使后面提前 return 也要先跑
    if MHFX_OPEN.load(Ordering::Relaxed) == 1 {
        unsafe {
            mhfx_tick(core::ptr::addr_of_mut!(MHFX));
        }
    }

    // 锁位：只在「恢复待执行 / 刚恢复完」的窗口内生效，且当前动作必须是
    // 受击硬直或终结爪本身，避免锁住正常动作。
    let hold = POS_HOLD.load(Ordering::Relaxed);
    if hold > 0 {
        let p = CUR.load(Ordering::Relaxed);
        if is_prowler(p) {
            let (_, act) = act_of(p);
            if is_flinch(act) || is_claw_chain(act) {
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

    // 延迟恢复：只拉回受击前那一个动作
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
    if ty != TARGET_TYPE || !is_flinch(act) || !is_claw_chain(target) {
        // 已经自然离开发硬直，或目标非法：什么也不做
        PENDING.store(0, Ordering::Relaxed);
        return;
    }
    unsafe {
        let ok = change_action(p, TARGET_TYPE as i32, target as i32, 0);
        dbg_log!("[sa] restore {} -> {} (change={})", act, target, ok);
    }
}

#[forge::entry]
fn main() {
    let base = forge::mem::text_addr();
    BASE.store(base, Ordering::Relaxed);

    // MHFX 初始化：跨武器特效 SDK，用于后空翻结束闪光
    let mhfx_r = unsafe { mhfx_open(core::ptr::addr_of_mut!(MHFX), base) };
    MHFX_OPEN.store(1, Ordering::Relaxed);
    log::info!("[sa] mhfx_open r={}", mhfx_r);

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
            log::info!("[sa] hp site {:#010x} sig={:#010x} NOT MATCHED, damage scale off", hp_site, hp_sig);
        }
    }

    log::info!(
        "[sa] prowler_sa ready base={:#010x} attack_hook=ok hp_hook={} scale={} heal_log={}",
        base, hp_ok, ENABLE_DAMAGE_SCALE, ENABLE_HEAL_LOG
    );

    if LOAD_PROBE_SPIN {
        let mut i: u32 = 0;
        while i < 600_000_000 {
            unsafe { core::ptr::read_volatile(&mut i); }
            i += 1;
        }
        log::info!("[sa] load probe done");
    }
}
