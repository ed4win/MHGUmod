# MHGUmod — 猎猫 / 随从猫 Mod 源码仓库

Nintendo Switch 版 Monster Hunter Generations Ultimate 1.4（Title ID
`0100770008DD8000`）的猎猫与随从猫 Mod：源码、构建配置与文档。

本仓库**不包含**任何游戏解包数据、ARC、NSP、NRO、静态库或其他编译产物。

## 猎猫霸体插件 INI 化版（2026-11-06，v2.2.4）

`plugin_sa_ini/` 是 prowler_sa 的可配置版本：霸体动作、受击类型、回避保护次数、
ZL/ZR 映射、日志上限全部搬进 `prowler_sa.ini`，改数值不用重编。

- 技术档案（动作数据、实现方式、踩坑清单）：`docs/技术档案/prowler_sa_霸体插件_INI化_技术档案.md`
- 构建：`powershell -ExecutionPolicy Bypass -File plugin_sa_ini/build_sa_ini.ps1`
- 动作普查工具：`node tools/act_census.mjs <forge-loader.log>`
- 实测配置样例：`docs/实测配置/prowler_sa_爆弹猫_20261106.ini`

`plugin/` 是改造前的原版源码，保留作为对照。两者共用同一套 `link/switch32.ld`；
`lib/libmhfx.a` 不随仓库分发，缺它无法链接。

## 显伤 + 吸血 合并插件（2026-11-06，v1.0）

`plugin_combat_hud/` 把攻击伤害数字与按伤害比例吸血合成一个 NRO：只装一次钩子，
两个功能共用同一次命中上下文，各自的 INI 完全独立。

- 技术档案：`docs/技术档案/mhgu_damage_hud_显伤吸血合并_技术档案.md`
- 构建：`powershell -ExecutionPolicy Bypass -File plugin_combat_hud/build_hud.ps1`
- 两个配置：`attack_damage_display.ini`（显伤，格式与上游一致）与 `lifesteal.ini`（吸血，只读）

本插件与 `attack_damage_display.nro`、`lifesteal_*.nro` 不能同时安装——它们钩同一批地址。

## 目录

- `plugin/` — 猎猫插件 Rust 源码（`plugin/src/lib.rs`）与 Forge 构建配置。
- `tools/` — ARC 读写、数值构建、独立校验、整包组装脚本。
- `docs/` — 交付说明、构建验证记录、交接说明。
- `docs/技术档案/` — 每个插件的技术档案（动作数据、实现方式、踩坑清单、待办）。

## 当前状态（2026-11-03，第二轮）

当前仓库对应 `猎猫与随从_极值实验_20261103` 这一版**诊断包**，目的是判定
AI 随从是否读取 `spt_act_base` 的时间字段。上一版
`猎猫与随从综合测试版_20261103` 的实机结论已经记进
`docs/构建与验证记录.txt` 第 4 节。

已确认的事实（实机）：
- `resident.arc` 确实被加载（随从防御 ×2 在能力值界面可见）；
- 把真·回复笛的 `mReuseTime` 240 改到 40，**吹笛间隔没有明显变化**，
  即该字段不是 AI 随从吹笛频率的闸门，更可能是玩家猎猫的支援技冷却。

仍未解出的问题：AI 侧真正的再使用限制在哪里。已排除的定位手法和
线索记在 `docs/构建与验证记录.txt` 第 5 节，避免重复劳动。

验证层级只到 L1（文件级）+ L2（编译级）加少量实机数值反馈，插件部分
未做实机验证。

关键结论：支援冷却字段位于 `spt_act_base` 记录的 **+0x0F**
（u16 `mReuseTime`，24 字节紧凑序列化布局），此前使用的 +0x10 是把
`mReuseTime` 高字节与 `mMissLotAdd` 拼在一起的错误读数。推导过程与
逐条互证见 `tools/verify_spt_act_base_layout.py` 和
`docs/构建与验证记录.txt` 第 3 节。

## 构建需要的外部输入

仓库有意不包含这些：

- MHGU 1.4 的合法可访问解包，默认放在 `../MHGU1.4解包`
  （可用 `MHGU_SRC_ROOT` 覆盖）。
- MHGU Forge 工具链（`cargo forge`）、nightly gnu 工具链、
  本地 `plugin/lib/libmhfx.a` 与 `plugin/link/switch32.ld`。
  `libmhfx.a` 不随仓库分发，缺失时插件无法链接。
- Forge 前置文件（`subsdk9`、`forge/` 资源），仅用于组装整包，
  同样不随仓库分发。

## 构建流程

```powershell
# 1) 猎猫 ROM 数据（输出 _work/prowler_build）
python tools/build_prowler_comprehensive.py

# 2) 随从数据：防御 x2.00 + 真·回复笛冷却单技能实验（输出 _work/palico_build）
python tools/build_palico_defense_support.py

# 3) 插件 NRO（输出到 %LOCALAPPDATA%\mhgu-prowler-sa-build\sa_gp.nro）
pwsh tools/build_prowler_sa.ps1

# 4) 独立复核：逐字节比对产物与原版 ARC
python tools/arc_diff.py <原版.arc> <产物.arc>
python tools/verify_spt_act_base_layout.py

# 5) 组装交付目录（必须给一个全新的输出目录，脚本拒绝覆盖已有目录）
python tools/assemble_package.py --out <新目录> --staging <NRO 目录>
```

脚本里的路径都可以用环境变量覆盖，不再写死本机绝对路径，见
`tools/build_prowler_sa.ps1` 与 `tools/assemble_package.py` 的注释。

## 回滚

- 源码：`git log` 中的 `a2494dc`（Add source snapshot for MHGU mod
  rollback）是本轮修改前的基线。
- 数据：所有 ARC 都由原版解包重建，原版文件不会被改动，
  重跑构建脚本即可回到上一状态。
- 插件：从交付包删除 `romfs/nativeNX/plugins/prowler_sa.nro` 即可。

## 许可

见 `LICENSE`。游戏资源不在许可范围内。
