#!/usr/bin/env node
// MHGU 猎猫动作普查：从 forge-loader.log 整理出「动作类型 / 动作编号」对照表。
//
// 用法：
//   node act_census.mjs <forge-loader.log> [更多日志...]
//
// 前提：prowler_sa.ini 里 log_all_acts 至少打开过一次，否则只能看到零星的
//       [minus] / [sa] / [evade] 行，覆盖率很低。

import { readFile } from "node:fs/promises";

const files = process.argv.slice(2);
if (files.length === 0) {
  console.error("用法: node act_census.mjs <forge-loader.log> [...]");
  process.exit(1);
}

const acts = new Map(); // "ty:act"（ty 为 ? 表示类型未知）
function rec(ty, act, source) {
  if (act === undefined || act === null || Number.isNaN(act)) return null;
  const key = (ty === null || ty === undefined ? "?" : String(ty)) + ":" + act;
  let r = acts.get(key);
  if (!r) {
    r = { ty: ty ?? null, act, count: 0, sources: new Set(), before: new Set(), after: new Set() };
    acts.set(key, r);
  }
  r.count++;
  if (source) r.sources.add(source);
  return r;
}

const N = "(-?\\d+)";
const rules = [
  // 新版 [act] #12 105 -> 107 ty=16（ty 是到达动作的类型）
  { re: new RegExp("\\[act\\]\\s+#\\d+\\s+" + N + "\\s+->\\s+" + N + "\\s+ty=" + N), kind: "act" },
  { re: new RegExp("\\[act\\]\\s+" + N + "\\s+->\\s+" + N + "\\s+ty=" + N), kind: "act" },
  // [minus] pressed at 16/85
  { re: new RegExp("\\[minus\\]\\s+pressed\\s+at\\s+" + N + "/" + N), kind: "here" },
  // [minus] +18 56 -> 70 ty=16
  { re: new RegExp("\\[minus\\]\\s+\\+\\d+\\s+" + N + "\\s+->\\s+" + N + "\\s+ty=" + N), kind: "act" },
  // 新版 [sa] claw 69 (ty=16) hit -> flinch 25 (ty=16)
  { re: new RegExp("\\[sa\\]\\s+claw\\s+" + N + "\\s+\\(ty=" + N + "\\)\\s+hit\\s+->\\s+flinch\\s+" + N + "\\s+\\(ty=" + N + "\\)"), kind: "claw2" },
  // 旧版 [sa] claw 102 hit -> flinch 25
  { re: new RegExp("\\[sa\\]\\s+claw\\s+" + N + "\\s+hit\\s+->\\s+flinch\\s+" + N), kind: "claw1" },
  // [sa] claw 69 -> 12 (normal transition)
  { re: new RegExp("\\[sa\\]\\s+claw\\s+" + N + "\\s+->\\s+" + N + "\\s+\\(normal"), kind: "trans" },
  // [evade] act=266 hit_at=16/24 ty=1
  { re: new RegExp("\\[evade\\]\\s+act=" + N + "\\s+hit_at=\\d+/\\d+\\s+ty=" + N), kind: "evade" },
];

let totalLines = 0;
for (const file of files) {
  const text = (await readFile(file, "utf8")).replace(/\r\n/g, "\n");
  const lines = text.split("\n");
  totalLines += lines.length;
  for (const line of lines) {
    for (const rule of rules) {
      const m = rule.re.exec(line);
      if (!m) continue;
      const n = m.slice(1).map(Number);
      switch (rule.kind) {
        case "act": {                       // prev -> act, ty 属于 act
          const r = rec(n[2], n[1], "act");
          if (r) r.before.add(n[0]);
          break;
        }
        case "here":                        // 当前就在 ty/act
          rec(n[0], n[1], "minus");
          break;
        case "claw2": {                     // claw(ty) -> flinch(ty)
          const a = rec(n[1], n[0], "claw");
          const f = rec(n[3], n[2], "flinch");
          if (a) a.after.add(n[2]);
          if (f) f.before.add(n[0]);
          break;
        }
        case "claw1": {                     // 旧格式，两边都没类型
          rec(null, n[0], "claw");
          rec(null, n[1], "flinch");
          break;
        }
        case "trans": {
          // 正常派生，两边都不是「霸体动作」，只记账不推荐抄进 armor
          rec(null, n[0], "trans");
          rec(null, n[1], "trans");
          break;
        }
        case "evade":
          rec(n[1], n[0], "evade");
          break;
      }
      break;
    }
  }
}

if (acts.size === 0) {
  console.log("没找到任何动作记录。");
  console.log("确认日志里有 [act] / [minus] / [sa] / [evade] 行，并且 log_all_acts 打开过。");
  process.exit(0);
}

const TAG = (s) => (s.has("claw") ? "霸体/终结爪" : s.has("flinch") ? "受击硬直" : s.has("evade") ? "回避" : s.has("minus") ? "按键时" : "动作切换");
const rows = [...acts.values()].sort((a, b) => ((a.ty ?? 9999) - (b.ty ?? 9999)) || (a.act - b.act));

console.log("=== 猎猫动作普查 ===");
console.log("日志行数 " + totalLines + " · 日志文件 " + files.length + " · 不同动作 " + rows.length);
console.log("");
console.log("类型  编号   次数  说明        线索");
console.log("----  ----   ----  ----------  --------------------------------");
for (const r of rows) {
  const clues = [];
  if (r.before.size) clues.push("前:" + [...r.before].slice(0, 6).join("/"));
  if (r.after.size) clues.push("后:" + [...r.after].slice(0, 6).join("/"));
  console.log(
    String(r.ty ?? "?").padStart(4) + "  " + String(r.act).padStart(4) + "   " +
    String(r.count).padStart(4) + "  " + TAG(r.sources).padEnd(10) + "  " + clues.join("  ")
  );
}

console.log("");
console.log("=== 可直接粘贴的片段 ===");
const armor = rows.filter((r) => r.sources.has("claw"));
if (armor.length) {
  console.log("[claw.armor]");
  for (const r of armor) console.log((r.ty === null ? String(r.act) : r.ty + ":" + r.act).padEnd(8) + " = 出现 " + r.count + " 次");
  console.log("");
}
const flinch = rows.filter((r) => r.sources.has("flinch"));
if (flinch.length) {
  console.log("[claw.flinch]");
  for (const r of flinch) console.log((r.ty === null ? String(r.act) : r.ty + ":" + r.act).padEnd(8) + " = 出现 " + r.count + " 次");
  console.log("");
}
const evade = rows.filter((r) => r.sources.has("evade"));
if (evade.length) {
  console.log("[evade] 里出现过的动作：");
  for (const r of evade) console.log("  " + (r.ty ?? "?") + ":" + r.act + "（" + r.count + " 次）");
  console.log("");
}

const unknown = rows.filter((r) => r.ty === null);
if (unknown.length) {
  console.log("=== 注意 ===");
  console.log("有 " + unknown.length + " 个动作没记到类型（来自旧版日志的 [sa] / normal transition 行）。");
  console.log("这些编号只能确认存在，不能确认属于哪个类型；抄进 INI 时别硬编类型。");
}
