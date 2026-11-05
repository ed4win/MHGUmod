# 显伤 + 吸血 合并插件（mhgu_damage_hud）技术档案

> 记录时间：2026-11-06
> 对应版本：v1.0（NRO 102400 字节）
> 适用游戏：MHGU 1.4.0 / Switch / Title ID 0100770008DD8000
> 本文不含任何游戏解包数据。

## 0. 一句话

把「攻击伤害数字」和「按伤害比例吸血」合成一个 NRO：只装一次钩子，两个功能共用同一次命中上下文，各自的 INI 完全独立。

## 1. 为什么要合

两个插件钩的是同一对函数：

    0x00170968  攻击 × 怪物部位 命中判定
    0x0009D6F8  对怪物的伤害入账

分开装必然互相顶掉。forge 的 inline hook 会改写目标函数开头的指令字，
第二个插件装钩子时读到的已经不是原始指令，签名核对失败 → 自动停用（不闪退，但等于没装）。

所以「显伤 + 吸血」只有三种可能：二选一、合并、或者忍受其中一个失效。选了合并。

## 2. 两个上游

| 上游 | 来源 | 提供什么 |
|---|---|---|
| 显伤 v0.5 | 社区插件 mhgu-attack-damage-display | 命中归属、伤害数字的绘制与投影、Forge 菜单、INI 读写 |
| 吸血 v1.0 | 本项目 lifesteal_unified | 按比例回血、双形态参数、每秒预算、长按热键 |

合并以显伤为底（它体量大、有 ImGui 与字体处理），吸血作为新模块挂上去。

## 3. 架构

    命中判定(0x170968)
        └─ 组装 Contact（谁打的、打的谁、部位、世界坐标、房间号）
                    │ 按线程暂存，嵌套命中结束后还原
    伤害入账(0x9D6F8)
        ├─ original() → dealt（本次实际伤害）
        ├─ 显伤：mine && mode!=2 && dealt>0 → 算颜色 → 投影队列（原逻辑未改）
        └─ 吸血：同样的条件 → 按形态取参数 → hp_delta(player, +heal, 0)

Contact 里已经带了「这一击是不是本地玩家打的」（`enabled` 字段），吸血直接复用，不再做第二次归属判定、也不再装第二套钩子。

回血的实现：

    main+0x002A451C 玩家 HP 增减核心(player, delta, mode)
    传正数 delta = 走游戏自己的回复路径，上限裁剪、UI、任务状态判断都交给游戏
    插件不直接写 player+0x13D6 的 HP 字段
## 4. 合并的三个关键技术点

### 4.1 ImGui API 版本对齐

显伤原版用的是 forge 的 git rev f2af062（features = imgui, mt），
本项目其它插件用的是 crates.io 的 mhgu-forge 1.5.0。两者不是同一版。

动手前逐个核对了显伤用到的接口在 1.5.0 里是否存在：

| 显伤里用的 | 1.5.0 对应位置 | 结论 |
|---|---|---|
| forge::entry / imgui_render / imgui_free_render | macros | 有 |
| imgui::get_io().DeltaTime | context.rs | 有 |
| ImFont::load / current / current_size | font.rs | 有 |
| push_font(&font, Some(size)) / pop_font | font.rs | 有 |
| DrawList::foreground | draw.rs | 有 |
| DrawList::add_text_with_font | draw.rs | 有，签名一致 |
| calc_text_size / color / push_id / pop_id / tree_node / tree_pop | 各自模块 | 有 |
| checkbox / text / input_text / same_line | widgets / input / layout | 有 |
| color_edit4 / input_float / button(label, ImVec2) | color / input / widgets | 有 |
| sys::imgui::ImVec2::new | sys/imgui.rs | 有 |
| forge::sys::fs::forge_fs_fileExists | sys/fs.rs | 有 |

**结论：可以统一到 1.5.0 编，不需要切 rev。** 结果确实一次编过。

### 4.2 两个开关解耦（一个真实的坑）

显伤原版把「自己的总开关」写在了伤害回调的最外层条件里：

    if raw > 0 && result > 0 && mode != 2 && slot < 8 && ENABLED.load() {
        // 取 Contact、算颜色、进队列
    }

照搬的话，**把显伤关掉，吸血也一起没了**——因为吸血的数据源也在这段里。

改法是拆成两层：

    if raw > 0 && result > 0 && mode != 2 && slot < 8 {
        if contact 有效 {
            if DISPLAY_ACTIVE && ENABLED { 显伤那一套 }
            lifesteal::on_hit(player, result);   // 自己判断自己的开关
        }
    }

同理，命中判定里的归属计算原本也被显伤的 ENABLED 挡着，改成「任一功能需要就做」：

    let display_on = DISPLAY_ACTIVE && ENABLED;
    if (display_on || lifesteal::active()) && attack[0x6D] == 1 { ... }

这样两个功能互不牵连：显伤关掉不影响吸血，热键关掉吸血不影响数字。

### 4.3 优雅降级

显伤原本的 compatible() 是「12 个地址全中才启动」。合并后拆成两级：

| 级别 | 检查什么 | 失败后 |
|---|---|---|
| 共用 | 0x170968 / 0x9D6F8 / 0x276278 | 什么都不装，整个插件停用 |
| 显伤专有 | 0xBAB60 肉质表 / 0x18A48 投影 / 0x86A24C 画面尺寸 | 只关显伤，保留吸血 |
| 吸血专有 | 0x2A451C HP 核 | 只关吸血，保留显伤 |

真正落到「显伤地址不符」时，日志会写：

    mhgu_damage_hud: display addresses mismatch, lifesteal-only mode

菜单里显示 Display disabled (address mismatch). Lifesteal still runs.
## 5. 吸血算法

### 5.1 判定链

每次命中依次过：

1. 这一击确实是本地玩家打的（Contact 的 enabled）
2. dealt > 0、raw > 0、mode != 2、slot < 8
3. 总开关 enabled
4. 当前形态那一节的 enabled
5. player_filter 允许当前形态
6. HP > 0（没猫车）且 HP < 上限
7. 比例 > 0

任一步不过就不回血。

### 5.2 回血量

    heal = min( max(dealt × ratio% , min_heal) , max_per_hit , 剩余每秒预算 , 距离满血的差值 )

含义：
- 不会溢出、不会超过单次上限；
- 满血时白扣预算的情况被最后一项挡住；
- 多段攻击靠每秒预算兜底。

### 5.3 双形态参数

按 player 的 vtable 判形态（base + 0x17515EC 是猎猫 vtable）：

| | hunter | prowler |
|---|---|---|
| ratio | 12.5% | 12.5% |
| min_heal | 1 | 1 |
| max_per_hit | 40 | 8 |
| max_per_second | 40 | 12 |

两个形态各有独立的每秒预算桶（毫单位为千分之一 HP），切形态不会串。

## 6. 两个 INI（完全独立）

| 文件 | 管什么 | 谁写 |
|---|---|---|
| attack_damage_display.ini | 字号、颜色、描边、显示时长、显伤开关 | 插件会写（首次生成默认值、菜单 Save INI） |
| lifesteal.ini | 吸血开关、比例、上下限、过滤、热键 | **只读**，插件不会改它 |

显伤的 INI 名字与格式和上游**完全一致**，老配置直接继续用。
吸血沿用本项目 lifesteal_unified 的分节格式（general / hunter / prowler）。

两个文件互不读取，缺哪个就用哪边的内置默认值。

## 7. 长按热键

按住 L + R + Minus 达到 hotkey_hold_seconds（默认 0.8 秒）才切换吸血开关。

    松开 → 计时清零、fired 清零
    按住 → acc += clamp(dt × 1000, 16, 250) 毫秒
           !fired && acc >= hold → toggle(); fired = true

三个细节：
1. **单帧步进下限 16ms**：万一打开任务情报界面后帧时间变成 0，计时仍按 60fps 推进，不会卡死。
2. **上限 250ms**：读盘后的一帧不会一次性跳过整个阈值。
3. **fired 锁存**：一次按住只切一次，松手才能再切。

实测观察：日志里 toggle 的耗时稳定显示 held 1000ms，即 4 × 250ms——说明按 Minus 打开菜单后游戏帧时间确实被顶到上限。功能正常，但「0.8 秒」实际是 0.8~1.5 秒的粗计时。

## 8. 日志

    [lifesteal] ready enabled=true filter=0 hold=800ms log=false
    [lifesteal] hunter enabled=true ratio=1250bp min=1 cap_hit=40 cap_sec=40
    [lifesteal] prowler enabled=true ratio=1250bp min=1 cap_hit=8 cap_sec=12
    mhgu_damage_hud v1.0: display + lifesteal, main=0x........
    [lifesteal] first hit form=prowler player=0x........
    [lifesteal] heal form=prowler dmg=62 heal=+7 hp=97/150
    [lifesteal] toggle -> OFF (held 813ms)

显伤部分不额外打日志（与上游一致）。
## 9. 验证记录

### 9.1 文件级（已做）

- 编译：cargo forge build --release 通过，无 error、无 warning
- NRO 102400 字节，sha256 362e27156b736d15c871229d69d0c4098df6b72bc139616cad243795945b7145
- 机器码里 7 个地址常量全部能定位：
    0x170968 命中判定 / 0x9D6F8 伤害入账 / 0x276278 本地玩家 /
    0xBAB60 肉质表 / 0x18A48 投影 / 0x86A24C 画面尺寸 / 0x2A451C HP 核
- 导出表：forge_onLoad / onInit / onUpdate / onImGuiInit / onImGuiRender / onImGuiFreeRender
- 导入表 37 个：19 个 cimgui（由 Forge 运行时解析）+ 8 个 forge_* + 8 个 nn::fs + 2 个 ImGui 原生
- nn::fs 写接口（CreateFile / SetFileSize / WriteFile / CommitSaveData）确实在导入表里，
  但那是**显伤原本的 INI 写入功能**，吸血模块只调 OpenFile / GetFileSize / ReadFile / CloseFile

### 9.2 实机（部分）

已由日志证实：
- 插件加载与初始化正常（forge 报 3~4 个 active，0 failed）
- 两个 INI 都被读到（attack_damage_display.ini: loaded / lifesteal ready ...）
- 吸血链路工作：多场日志里持续出现 heal 行，数值符合比例与上下限
  例：dmg=22 heal=+2、dmg=33 heal=+4、dmg=1 heal=+1（min_heal 兜底）、dmg=36 heal=+1（满血裁剪）
- 与 prowler_sa / target_health_display / continuous_lock_on 共存无冲突

**未由日志证实**：
- 数字显示的实际效果（位置、颜色、字号）只在加载层确认，需要目视
- 两个功能同帧运行时的相互干扰（日志看不出）

## 10. 踩坑清单

| # | 现象 | 根因 | 修法 |
|---|---|---|---|
| 1 | 关掉显伤后吸血也不回血 | 显伤的 ENABLED 挡在伤害回调最外层 | 拆成两层判断，吸血走自己的开关 |
| 2 | 显伤地址不符时整个插件罢工 | compatible() 是「12 个全中才启动」 | 拆成共用/显伤/吸血三级，支持 lifesteal-only 降级 |
| 3 | 担心 imgui API 不兼容 | 上游用 git rev，本项目用 1.5.0 | 动手前逐项核对，确认后统一到 1.5.0 |
| 4 | 吸血 INI 上限只有 2048 | 早期按模板体积定的 | 目前配置未超；**加注释时注意别超过** |
| 5 | 长按切换耗时显示 1000ms 而非 800ms | 菜单打开后帧时间被顶到 250ms 上限 | 不改，属可接受的粗计时 |

## 11. 待办

- 显伤的数字显示需要目视确认（与上游原版对照）
- lifesteal.ini 的 2048 上限建议同步提到 8192（需要重编）
- 吸血目前没有 Forge 菜单面板，只能改 INI（按约定如此，若要加属于二期）
- 两个功能同帧的相互影响仍缺实机对照测试

## 12. 文件与复现

    源码        plugin_combat_hud/（src/lib.rs、data.rs、lifesteal.rs、plugin_config.rs、config_storage.rs）
    构建        plugin_combat_hud/build_hud.ps1
    配置模板    plugin_combat_hud/conf/attack_damage_display.ini
                plugin_combat_hud/conf/lifesteal.ini

复现：

    powershell -ExecutionPolicy Bypass -File plugin_combat_hud/build_hud.ps1

产物：%LOCALAPPDATA%\mhgu-damage-hud-build\mhgu_damage_hud.nro

依赖：mhgu-forge 1.5.0（features = imgui）+ Rust nightly。

注意：本插件与 attack_damage_display.nro、lifesteal_hunter/prowler/unified.nro 都不能同时安装——
它们钩同一批地址；装上合并版之后，前几个必须从 plugins 目录删掉。
