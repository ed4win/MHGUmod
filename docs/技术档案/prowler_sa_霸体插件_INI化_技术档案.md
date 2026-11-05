# 猎猫霸体插件（prowler_sa）INI 化改造 · 技术档案

> 记录时间：2026-11-06
> 对应插件版本：v2.2.4（NRO 57344 字节）
> 适用游戏：MHGU 1.4.0 / Switch / Title ID 0100770008DD8000
> 本文只写「怎么做的、为什么这么做、踩过哪些坑」，不含任何游戏解包数据。

## 0. 一句话

把 prowler_sa 里所有写死的常量搬进 prowler_sa.ini，并把「霸体」的判定依据从「动作号白名单」改成「动作类型」，顺带把回切失败的原因全部变成日志。

## 1. 背景

改造前所有参数都是 Rust 常量：

    const TARGET_TYPE: u32 = 16;
    const ACT_CLAW: u32 = 69;  const ACT_CLAW_AIR: u32 = 102;
    const FLINCH_ACTS: [u32; 6] = [4, 5, 25, 36, 100, 101];
    const RESTORE_DELAY: u32 = 3;   const POS_HOLD_FRAMES: u32 = 12;
    const EVADE_FRAMES: u32 = 24;   const BACKFLIP_TAIL_FRAMES: u32 = 24;
    const ZL_ACT: u32 = 70;         const ZR_ACT: u32 = 236;

改一个数就要重编 + 重装 NRO。本次目标：
1. 全部搬进 INI，改数值不用重编；
2. 霸体动作、硬直动作、按键映射都变成可选列表；
3. 日志上限可调、诊断可关；
4. 顺便把已知的 bug 修掉。

## 2. 整体架构

    main+0x2EE508  每帧受击处理入口（参数是 player 指针）
          │
          ├─ player+0x2506 = 动作类型 ty
          ├─ player+0x250A = 动作编号 act
          ├─ player+12768  = 待处理受击（非 0 表示这一帧有攻击判定）
          │
          ├─ 回避分支：ty == evade.type 时，前 N 次调用里拦下 HIT_PENDING
          ├─ ZL/ZR 请求：change_action(player, type, act, 0)
          └─ 霸体分支：当前 act 在 armor 列表 → 记坐标与 act → 调原函数
                        → 若被打断（进入受击类型）→ 武装延迟回切

    main+0x002AB670  change_action(player, type, act, flags)
    main+0x017515EC  猎猫 vtable（确认 player 是不是猎猫）

恢复状态机（forge_onUpdate，每帧一次）：

    武装（PENDING=restore_delay，POS_HOLD=delay+pos_hold，记 RESTORE_ACT）
      → 每帧 PENDING--，到点后检查：仍在受击状态？目标仍在 armor 列表？
      → 通过则 change_action 切回，并进入回读校验窗口
      → 不通过则打一行 abort 日志（写明 ty/act/target 与原因）
## 3. 已确认的猎猫动作数据

**前提：动作号是按「动作类型」分域的。同一个编号在不同类型下是两个完全不同的动作。**

证据：act 25 在 ty=4 和 ty=64 下都出现过，且都出现在 103 之后，行为不同。

### 3.1 type 16（猎猫主动作容器）

| 编号 | 含义 | 置信度 | 依据 |
|---|---|---|---|
| 65 | 连段起手 A | 高 | 33→65→67 反复出现 |
| 66 | 连段起手 B | 高 | 33→66→67 |
| 67 | 连段第 2 段 | 高 | 65/66→67，9 次 |
| 68 | 连段第 3 段 | 高 | 67→68，9 次 |
| 69 | 地面终结爪 | 高 | 68→69→102；霸体实测 |
| 70 | 野兽猫 70a 空翻双爪 | 高 | ZL 映射实测（17 次触发） |
| 75 | 叠加一层兽化 | 高 | 用户确认；102 的自然分支，与 ZL 无关 |
| 78 | 102 的常规收尾 | 高 | 102→78，爆弹猫主力收尾 |
| 102 | 空中终结爪（起飞） | 高 | 69→102；ZR 直出实测 |
| 103 | 完整终结段 | 高（野兽猫） | 102→103，野兽猫 70 次；爆弹猫 0 次 |
| 105 | 旧文档称「终结爪终结段」 | 低 | 本次全部实测中从未出现 |
| 107 | 旧文档称「烈·爪终结」 | 极低 | 从未出现，判定为不存在的假设 |
| 74 | 磨爪 | 中 | 项目旧文档 |
| 85 | 回家玉（收刀特殊键） | 中 | 旧文档 + 日志 |
| 92 / 95 / 52 | 未知 | 低 | 偶发 |

### 3.2 type 1（回避 / 移动容器）

| 编号 | 含义 | 备注 |
|---|---|---|
| 0 | 待机 / 空闲 | 高频 |
| 236 | 「j 回一下」 | ZR 默认映射；自带无敌 |
| 266 | 某个回避动作 | 236 的自然后继 |
| 269 | 未知（起身 / 跑动？） | 高频 |
| 316 / 317 / 318 | 回避动作（含 103 之后的落地动作） | 出现最多的是 316 |
| 325 | 后空翻 | backflip_act 默认值 |
| 2 / 175 / 313 | 未知 | 偶发 |
| 102 | type 1 下也有 102，与 16:102 无关 | 易踩坑 |

### 3.3 其它类型

| 类型 | 含义 | 证据 |
|---|---|---|
| 2 | 站位 / 枢纽层（33 是回流点） | 33 进出 15 次以上 |
| 4 | 倒地 / 起身 / 收身 | 1、3、13、25、33、34 等 |
| 64 | **受击反应** | 25、36、20、22、45、42、39、26… |
| 256 | **大硬直** | 只观测到 act 5 |
| 32 / 512 | 未知（512 疑似任务结束） | 偶发 |

### 3.4 形态差异（重要）

同一套操作，野兽猫与爆弹猫的派生不同：

| 切换 | 野兽猫 | 爆弹猫 |
|---|---|---|
| 102 → 103 | 70 次 | 0 次 |
| 102 → 78 | 19 次 | 10 次 |
| 102 → 75 | 14 次 | 3 次 |

**结论：103（完整终结段）是野兽形态专属派生，爆弹猫打不出来。**
把 16:103 写进爆弹猫的霸体列表没有意义。
## 4. 霸体（抗打断）实现

### 4.1 判据

改造后判据只有两条：

    被击中的那一帧，当前 act 在 [claw.armor] 里
    打完这一下之后，动作类型落进了 reaction_types（默认 64 / 256）

两条都满足才武装回切。

### 4.2 为什么不用动作号白名单

旧实现是 FLINCH_ACTS = [4,5,25,36,100,101]，靠动作号判断被打断。
实测失败率约 45%：20、45、22、13、1 这些受击动作不在表里，全被当成「正常切换」漏掉。

而动作类型是游戏自己分的域：受击反应永远落在 64 / 256（以及倒地类的 4），
正常动作落在 16 / 1 / 2。按类型判断不需要枚举动作号，也不会因为动作号分域而误判。

### 4.3 回切的五步

1. **武装**：记录受击前坐标 (x,y,z)、受击前 act、PENDING=restore_delay、POS_HOLD=delay+pos_hold
2. **等待**：每帧 PENDING--，到点后做检查
3. **检查**：仍在受击状态（ty 命中 reaction_types，或 act 命中 [claw.flinch]）且目标 act 仍在 armor 列表 → 否则打 abort 日志并放弃
4. **回切**：change_action(player, target_type, target, 0)
5. **回读**：之后连续 4 拍观察 act，中途只要等于目标就记 OK，4 拍都没回到目标才记 FAILED

第 5 步很关键：切过去之后立刻又被第二下打走的情况，不该记成失败。
（v2.1.0 用「隔 2 拍采一次」，把两次真成功误报成了 FAILED。）

### 4.4 锁坐标

POS_HOLD 期间，若当前动作是受击 / 霸体动作，每帧把 player+0x40/0x44/0x48 写回受击前的位置，抵消击退。
不满足条件立刻清零，避免锁住正常移动。

## 5. ZL / ZR 映射

### 5.1 语义

- change_action 是**重播**不是续播：切回 69/102 是从该动作第 0 帧重新开始。
- **返回值没有意义**：反编译里 sub_602AB670 正常路径固定 result = 0，日志里的 change=0 永远成立，不能当成功判据。
- 传错类型 = 静默失败：change_action(player, 6, 102, 0) 什么都不会发生，也没有日志。

### 5.2 配置

    [mapping]
    zl_enabled = true      ; 单独开关
    zl_type = 16           ; 动作类型（必须写对！）
    zl_act = 70            ; 野兽猫 70a 空翻双爪
    zr_enabled = true
    zr_type = 1
    zr_act = 236           ; j 回一下（自带无敌）

常见错误：把 zr_type 写成 6 却配 236 —— 该类型里没有这个动作，按了毫无反应。
## 6. 回避保护与「无敌帧」

### 6.1 这些数其实是调用次数

evade_frames / backflip_frames / backflip_tail_frames 数的是「每帧受击处理入口被调用了多少次」，
不是严格意义的帧。若入口每帧调用一次，二者等价——但这一点尚未严格证明。

实测参考：一次回避动作里计数能到 24（出现过 hit_at=24/24），即窗口正好被用满，第 25 次就没保护了。

### 6.2 三层窗口

| 键 | 管什么 |
|---|---|
| evade_frames | 所有 type 1 且不是 backflip_act 的动作（B 跳跃回避、翻滚、316/317/318…） |
| backflip_frames | 后空翻本体（backflip_act，默认 325） |
| backflip_tail_frames | 后空翻结束后的尾窗 |

拦截时只在 HIT_PENDING 非 0 的那一帧动手，其余帧原样放行，避免吞掉 R/B 输入。

### 6.3 关掉的方式

- 想整体关：v2.2.3 起有 [evade] enabled = false，整段跳过（不拦截、不播闪光、无尾窗）。
- 想单独关：把对应的数设成 0。注意「留空」不等于 0，留空会保持默认值。

### 6.4 游戏自带无敌无法用插件关掉

J 回（236）本身自带无敌帧，那是动作数据层面的东西：

- 插件拦的是「游戏已经判定命中、正要写 HIT_PENDING」这一刻；
- 自带无敌期间游戏根本不产生这个状态，钩子看不到；
- 所以 [evade] 怎么设都改不了它。

真要取消，只能改动作数据里的无敌窗口字段（目前没有定位，属于待办）。

## 7. 配置系统

### 7.1 格式

    [general]   enabled / log_limit / log_all_acts / minus_diagnostic / mapping_enabled
    [claw]      target_type / reaction_types / restore_delay / pos_hold_frames
    [claw.armor]  霸体动作列表
    [claw.flinch] 受击动作号补充列表（默认留空）
    [evade]     enabled / type / evade_frames / backflip_act / backflip_frames / backflip_tail_frames
    [mapping]   zl_enabled / zl_type / zl_act / zr_enabled / zr_type / zr_act

列表语法：类型:编号 = 注释

    16:69  = 地面终结爪
    69     = 省略类型时用 [claw] target_type

等号右边只是注释，解析器只读左边。每个列表最多 16 项。

### 7.2 两个必须记住的语义

1. **写了分节就整段替换默认值**，不是追加。写空分节 = 该列表为空。
2. **动作号按类型分域**，抄的时候别丢类型。
### 7.3 实现约束

- no_std、无堆：配置读进一块编译期定长的静态缓冲（当前 8192 字节）。
- **超过上限 = 整份忽略，静默退回默认值**（v2.2.4 起日志会明确写 TOO BIG）。
- 只读不写：不会在存档目录生成任何文件。
- 启动日志会打印实际加载的列表与 ini 字节数：

      [sa] ready v2.2.4 ... armor=3 flinch=0 reaction=2 evade=true ini=4247B
      [sa] armor[0] = 16:69
      [sa] armor[2] = 16:103
      [sa] reaction[0] = ty 64

  ini=0B 表示没读到文件；非 0 表示读到了，数值就是字节数。

## 8. 踩坑清单

| # | 现象 | 根因 | 修法 |
|---|---|---|---|
| 1 | 霸体从不生效，日志 4 次 restore in 3f 后面什么都没有 | 回切前有 ty != target_type 检查，而受击后 ty 会变成 64/256 | v2.1.0 删掉这条检查 |
| 2 | 切完又被第二下打走，被记成 FAILED | 回读只隔 2 拍采一次 | v2.2.0 改 4 拍观测 |
| 3 | 改 INI 完全没反应（ZL/ZR 都是默认值） | 配置文件 4247 字节 > 4096 上限，整份被忽略且日志太隐蔽 | v2.2.4 上限提到 8192 + TOO BIG 日志 + ini=xxxxB |
| 4 | ZR 按了没反应 | zr_type 写成 6（非法类型），change_action 静默失败 | 配置写错；v2.2.2 曾加 [map] 日志辅助定位 |
| 5 | 长会话后半段日志突然没了 | dbg_log 上限写死 120 | log_limit 可配，默认 1000 |
| 6 | 构建脚本 PowerShell 解析报错 | ps1 用 UTF-8 无 BOM 保存，PS 5.1 按 ANSI 解码，中文注释吞掉换行 | 脚本存成 UTF-8 with BOM + CRLF |
| 7 | zl_enabled=false 时按键请求仍被记录 | 改代码时缩进不匹配，onUpdate 那处替换静默失败 | v2.2.2 修正 |
| 8 | 把 102→75 误判成「ZL 按出来的」 | 当时 ZL 确实映射 70，但 75 其实是 102 的自然分支 | ZL 关掉后 75 仍出现，据此更正 |
| 9 | 认为 105/107 是终结段 | 旧文档的假设 | 全量动作日志实测：从未出现；第三段是 103 |
| 10 | 认为 flinch 列表够用 | 漏掉 20/45/22/13/1 | 改成按类型判断 |

## 9. 验证与排查

日志关键字：

    [sa] ready ...                 启动、配置摘要
    [sa] armor[i] / reaction[i]    实际加载的列表
    [act] #n prev -> act ty=t      每次动作切换（需要 log_all_acts=true）
    [sa] claw A (ty=t) hit -> flinch B (ty=t2)   武装
    [sa] restore A -> B sent       已发出回切
    [sa] restore verify OK/FAILED  回读结果
    [sa] restore abort: act/target 放弃原因
    [evade] act=A hit_at=n/N ty=t  拦截了一击
    [evade] tail hit_left=n        尾窗拦截

排查顺序：
1. ini=0B？→ 文件没读到（路径 / 文件名 / 存档挂载）
2. ini 有值但配置没生效？→ 看 armor= / reaction= 是否与 INI 一致；检查分节是否写对
3. 有 claw hit 但没有 restore sent？→ 看 abort 原因
4. 有 sent 但 FAILED？→ 切过去被覆盖，或游戏不接受该状态下的切换

## 10. 当前状态与待办

已验证（实机）：
- 霸体：野兽猫 11 次武装 → 11 次切回目标（动作日志逐条核对）；v2.2.4 爆弹猫 2/2
- 回避：hit_at 最大到 24/24；尾窗在 act=33 上触发过 4 次
- 配置：4247 字节的 INI 正常解析，ZL 关闭 / ZR 直出 102 均按配置生效

未验证 / 待办：
- 103 的霸体只加进了列表，还没在野兽猫身上实测过
- reaction_types 里没加 4（倒地 / 起身），是否要加由使用者决定
- 游戏自带无敌（J 回 236）无法用插件取消，需数据侧定位
- 爆弹猫排除（按支援倾向区分）仍未实现：缺少玩家对象的倾向字段偏移
- 恢复状态机仍在 forge_onUpdate 推进，与游戏逻辑帧不同步；可考虑挪进受击钩子

## 11. 文件与复现

    源码        plugin_sa_ini/（Cargo.toml + src/lib.rs + src/config.rs + conf/）
    构建        plugin_sa_ini/build_sa_ini.ps1
    普查工具    tools/act_census.mjs
    实测配置    docs/实测配置/prowler_sa_爆弹猫_20261106.ini
    实测日志    docs/测试日志/08_sa_bomber_cat_v224.log

复现：

    powershell -ExecutionPolicy Bypass -File plugin_sa_ini/build_sa_ini.ps1
    node tools/act_census.mjs <forge-loader.log>

依赖：Rust nightly（rust-src）+ cargo-forge + mhgu-forge 1.5.0 + libmhfx.a（不随仓库分发）。
