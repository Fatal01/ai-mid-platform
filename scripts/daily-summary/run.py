"""每日汇报：应用里的动态和记录 → AI 导读 → 汇报 PDF。

跟会议纪要/施工日报不同，这个脚本不挂在某个项目上，看的是全公司在办的项目。
数据由应用从库里查好放在 payload["snapshot"] 里 —— 脚本不连库，库在部署机
本地，这条边界不破（换机器部署时脚本也就不需要知道库在哪）。

一般由定时任务触发（设置页里配），手点也能跑。
"""
from __future__ import annotations

import re
import sys
from collections import defaultdict
from datetime import datetime
from pathlib import Path

from _lib import io, llm, md, pdf

SPAN_DAYS = {"当天": 1, "最近 3 天": 3, "最近 7 天": 7}


def fmt_date(s: str) -> str:
    """20260814 或 2026-08-14 → 2026-08-14。"""
    d = re.sub(r"\D", "", s or "")
    if len(d) == 8:
        return f"{d[:4]}-{d[4:6]}-{d[6:8]}"
    return s or datetime.now().strftime("%Y-%m-%d")


def wan(v: float) -> str:
    """金额写成「18.6 万」。汇报是给人扫一眼的，不是给会计对账的。"""
    n = float(v or 0)
    if n == 0:
        return "—"
    if abs(n) < 10000:
        return f"{n:,.0f} 元"
    s = f"{n / 10000:.1f}".rstrip("0").rstrip(".")
    return f"{s} 万"


def group_by_project(feed: list[dict]) -> dict[str, list[dict]]:
    """时间线按项目分组，组内保持时间倒序（应用给过来就是倒序的）。"""
    out: dict[str, list[dict]] = defaultdict(list)
    for it in feed:
        key = f"{int(it.get('code') or 0):02d} {it.get('projectName') or '（未知项目）'}"
        out[key].append(it)
    return dict(out)


def build_facts(snap: dict, span_label: str) -> str:
    """把库里的快照整理成给模型看的纯文本。

    刻意不给模型 JSON：字段名和引号会占掉不少 token，而且模型对「项目 31，
    阶段方案设计，停了 12 天」这种人话的判断比对 JSON 准。
    """
    projects = snap.get("projects") or []
    feed = snap.get("feed") or []

    lines = [f"统计范围：{span_label}", ""]

    lines.append(f"【在办项目 {len(projects)} 个】")
    if not projects:
        lines.append("（没有在办项目）")
    for p in projects:
        bits = [
            f"{int(p.get('code') or 0):02d} {p.get('name') or ''}",
            f"阶段 {p.get('stage') or '—'}",
            f"状态 {p.get('status') or '—'}",
        ]
        if p.get("client"):
            bits.append(f"客户 {p['client']}")
        if p.get("owner"):
            bits.append(f"负责人 {p['owner']}")
        amount = float(p.get("contractAmount") or 0)
        if amount:
            bits.append(f"合同额 {wan(amount)}")
            bits.append(f"已收 {wan(p.get('received') or 0)}")
            bits.append(f"未收 {wan(p.get('unreceived') or 0)}")
        days = p.get("staleDays")
        if isinstance(days, int):
            bits.append("今天有动静" if days <= 0 else f"已 {days} 天没动静")
        if p.get("latestNote"):
            bits.append(f"最近动态「{p['latestNote']}」")
        lines.append("- " + "，".join(bits))

    lines.append("")
    lines.append(f"【这段时间的记录 {len(feed)} 条】")
    if not feed:
        lines.append("（这段时间应用里没有任何操作记录）")
    for name, items in group_by_project(feed).items():
        lines.append(f"* {name}")
        for it in items:
            when = (it.get("at") or "")[5:16].replace("T", " ")
            who = f"（{it['who']}）" if it.get("who") else ""
            lines.append(f"  - {when} [{it.get('kind') or ''}] {it.get('text') or ''}{who}")

    return "\n".join(lines)


def local_fallback(snap: dict, span_label: str) -> str:
    """没配模型时的降级：把记录按项目列出来，不假装是 AI 写的导读。

    这条路径不是摆设 —— 定时任务半夜跑，模型接口挂了、key 过期了都会走到这儿。
    宁可出一份朴素的清单，也不要让定时任务静悄悄什么都不产出。
    """
    projects = snap.get("projects") or []
    feed = snap.get("feed") or []
    moved = group_by_project(feed)

    out = ["## 今日概览", "",
           "> 未配置 AI 模型（或本次调用失败），以下是原始记录的分组整理。"
           "在 .env 里填好 LLM_API_KEY 后重新生成即可得到带导读的汇报。", "",
           f"统计范围 {span_label}，在办项目 {len(projects)} 个，"
           f"其中 {len(moved)} 个有记录，共 {len(feed)} 条。", ""]

    if moved:
        out += ["## 有动静的项目", ""]
        for name, items in moved.items():
            out.append(f"**{name}**")
            for it in items:
                when = (it.get("at") or "")[5:16].replace("T", " ")
                who = f"（{it['who']}）" if it.get("who") else ""
                out.append(f"- {when} [{it.get('kind') or ''}] {it.get('text') or ''}{who}")
            out.append("")

    quiet = [p for p in projects if isinstance(p.get("staleDays"), int) and p["staleDays"] >= 7]
    if quiet:
        out += ["## 超过 7 天没动静", ""]
        for p in sorted(quiet, key=lambda x: -int(x["staleDays"])):
            out.append(f"- {int(p.get('code') or 0):02d} {p.get('name') or ''}："
                       f"{p['staleDays']} 天，阶段 {p.get('stage') or '—'}")
        out.append("")

    return "\n".join(out)


def overview_table(projects: list[dict], st: dict) -> list:
    """在办项目一览表。放在导读后面 —— 导读是判断，表是依据。"""
    if not projects:
        return []
    rows = [["项目", "阶段", "合同额", "已收", "多久没动"]]
    for p in projects:
        days = p.get("staleDays")
        rows.append([
            f"{int(p.get('code') or 0):02d} {p.get('name') or ''}",
            p.get("stage") or "—",
            wan(p.get("contractAmount") or 0),
            wan(p.get("received") or 0),
            "今天" if isinstance(days, int) and days <= 0
            else (f"{days} 天" if isinstance(days, int) else "—"),
        ])
    return [pdf.Paragraph("在办项目一览", st["h2"]), md.table(rows, st), pdf.Spacer(1, 6)]


def main() -> None:
    p = io.read_payload()
    inputs = p.get("inputs") or {}
    snap = p.get("snapshot") or {}

    date_s = fmt_date(str(inputs.get("report_date") or ""))
    span_label = str(inputs.get("span") or "当天")
    if span_label not in SPAN_DAYS:
        span_label = "当天"
    note = str(inputs.get("note") or "").strip()

    projects = snap.get("projects") or []
    feed = snap.get("feed") or []
    llm.note(f"在办项目 {len(projects)} 个，{span_label}内记录 {len(feed)} 条")

    facts = build_facts(snap, span_label)

    if llm.available():
        system = (Path(p["paths"]["script_dir"]) / "prompt.md").read_text(encoding="utf-8")
        user = f"汇报日期：{date_s}\n\n{facts}"
        if note:
            user += f"\n\n【补充说明（来自填表的人）】\n{note}"
        llm.note(f"调用模型 {llm.MODEL} …")
        try:
            # 6000：汇报导读本身几百字，但推理模型要先花一两千 token 想，
            # 给少了会「想完没预算写正文」。见 _lib/llm.py 里的说明。
            body_md = llm.chat(system, user, temperature=0.3, max_tokens=6000)
            llm.note(f"模型返回 {len(body_md)} 字")
        except RuntimeError as e:
            # 定时任务里模型挂了不该让今天的汇报整个没有 —— 降级出清单版
            llm.note(f"模型调用失败，改走本地整理：{e}")
            body_md = local_fallback(snap, span_label)
    else:
        llm.note(llm.why_unavailable() + "，本次走本地整理")
        body_md = local_fallback(snap, span_label)

    st = pdf.styles()
    meta = [("汇报日期", date_s),
            ("统计范围", span_label),
            ("在办项目", f"{len(projects)} 个"),
            ("记录条数", f"{len(feed)} 条")]
    flow = [pdf.info_table(meta, st), pdf.Spacer(1, 8)]
    flow += md.to_flow(body_md, st)
    flow += overview_table(projects, st)
    if note:
        flow += [pdf.Paragraph("补充说明", st["h2"]),
                 pdf.Paragraph(md.inline(note), st["body"])]

    out_dir = io.output_dir(p)
    fname = f"{date_s.replace('-', '')} 每日汇报.pdf"
    out = pdf.build(io.unique_path(out_dir / fname), "每日汇报",
                    f"{date_s} · {span_label}", flow)
    llm.note(f"已写出 {out}")

    moved = len(group_by_project(feed))
    summary = (f"每日汇报（{date_s}）：在办 {len(projects)} 个，"
               f"{moved} 个有动静，共 {len(feed)} 条记录")
    io.emit(summary=summary[:200], outputs=[str(out)])


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception as e:  # noqa: BLE001
        print(f"运行失败：{type(e).__name__}: {e}", file=sys.stderr)
        raise SystemExit(1)
