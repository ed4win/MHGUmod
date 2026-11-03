#!/usr/bin/env python3
"""Append section 13 (three-session comparison) to the R5 build record."""

import os

DOC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "docs_v7", "构建与验证记录.txt")

TEXT = """
13. 三场对照实测：原版 / 2X / 4X（2026-11-04）
------------------------------------------------
三场会话，同一只回复倾向随从、同一任务、玩家使用猎猫模式。
解析工具 tools/analyze_heal_logs2.py，只统计离散的 d>=20 治疗跳变。

  会话    时长    >=20 次数   每分钟   +20   +50   +80   +150
  原版    487s        8        0.99     0     6     2      0
  2X      441s       10        1.36     0     5     4      0
  4X      445s       12        1.62     1     6     4      1

关键读数：
  · +50 对应的技能**没有被改动**，三场是 6 / 5 / 6，基本是平的。
    这既约定了噪声水平，也说明改动没有误伤其它技能。
  · +80 对应的技能**正是这次改动的**，三场是 2 / 4 / 4。
    以会话时长归一后是 0.25 / 0.54 / 0.54 次每分钟，约翻倍。
  · 2X 与 4X 在 +80 上完全一致，与主观手感一致：再减到四分之一没有
    额外收益。

统计强度必须说清楚：+80 的 2 对 8（2X 与 4X 合并）在泊松模型下单侧
p≈0.05 量级，属于**提示性**证据，不是铁证；而且这个分组是在看到数据
之后才做的，存在挑选偏倚。真正强的证据仍然是 R3：把 relot 压到 1 时
主观上明确变密。

由此确定的策略：
  · 采用 2X 比例（mInitLotTime 与 mRelotTime 各减半），不采用 4X——
    没有额外收益，还更激进。
  · 不再继续在 ID 3 上单点调参，改为验证"推广是否成立"。

14. R5：回复三件套推广（本包）
------------------------------------------------
把 2X 比例推广到同一组判定链上的三件回复技能：

  ID 1  药草笛     InitLotTime 100 -> 50    RelotTime 20 -> 10
  ID 2  回复笛     InitLotTime 150 -> 75    RelotTime 20 -> 10
  ID 3  真·回复笛  InitLotTime 180 -> 90    RelotTime 20 -> 10

其余 55 条记录逐字节未变（构建时断言），防御 x2.00 保留。

选这三件而不是直接铺全部的原因：基准场里同时出现 +50 与 +80，
说明随从至少带着两支不同的治疗笛，所以一场就能同时验证两件事——
改动的技能是否都上升（加性），以及总量是否被封顶（只是互相挤占）。
如果两者一起上升，推广到其它支援技能才有依据。
"""


def main():
    with open(DOC, "r", encoding="utf-8") as stream:
        body = stream.read()
    if "13. 三场对照实测" in body:
        print("already present")
        return
    with open(DOC, "w", encoding="utf-8", newline="\n") as stream:
        stream.write(body.rstrip("\n") + "\n" + TEXT)
    print("appended")


if __name__ == "__main__":
    main()
