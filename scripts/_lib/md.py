"""Markdown → reportlab 元素。

只认模型输出里会用到的那几种语法：## 标题、### 小标题、- 列表、1. 列表、
| 表格 |、> 引用、普通段落。完整 Markdown 解析器在这里是过度设计 ——
提示词里已经限定了输出格式。
"""
from __future__ import annotations

import re
from typing import Any

from reportlab.lib import colors
from reportlab.lib.units import mm
from reportlab.platypus import Table, TableStyle

from . import pdf


def inline(s: str) -> str:
    """**粗体** 和 `代码` 转成 reportlab 标签。先转义再处理，顺序不能反 ——
    反了的话 esc 会把刚生成的 <b> 标签也转义掉。"""
    s = pdf.esc(s)
    s = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", s)
    s = re.sub(r"\*(.+?)\*", r"<i>\1</i>", s)
    s = re.sub(r"`(.+?)`", r"<font face='Courier'>\1</font>", s)
    return s


def table(rows: list[list[str]], st: dict[str, Any], width: float = 165 * mm) -> Table:
    ncol = max(len(r) for r in rows)
    for r in rows:
        while len(r) < ncol:
            r.append("")

    # 第一列通常是「事项」这类长文本，给它多一点宽度
    if ncol >= 3:
        widths = [width * 0.52] + [width * 0.48 / (ncol - 1)] * (ncol - 1)
    else:
        widths = [width / ncol] * ncol

    data = [[pdf.Paragraph(inline(c), st["cell"]) for c in r] for r in rows]
    t = Table(data, colWidths=widths, repeatRows=1)
    t.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("BACKGROUND", (0, 0), (-1, 0), pdf.SOFT),
        ("TEXTCOLOR", (0, 0), (-1, 0), pdf.ACCENT),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ("LEFTPADDING", (0, 0), (-1, -1), 8),
        ("RIGHTPADDING", (0, 0), (-1, -1), 8),
        ("GRID", (0, 0), (-1, -1), 0.4, pdf.LINE),
        ("BOX", (0, 0), (-1, -1), 0.6, colors.HexColor("#D5DDEA")),
    ]))
    return t


def to_flow(md: str, st: dict[str, Any]) -> list:
    flow: list = []
    lines = md.splitlines()
    i = 0
    while i < len(lines):
        line = lines[i].strip()

        if not line:
            i += 1
            continue

        # 代码围栏：模型有时会把整段输出包在 ``` 里，跳过围栏本身保留内容
        if line.startswith("```"):
            i += 1
            continue

        m = re.match(r"^(#{1,4})\s+(.*)$", line)
        if m:
            flow.append(pdf.Paragraph(pdf.esc(m.group(2).strip()), st["h2"]))
            i += 1
            continue

        # 表格：| a | b | 后面跟一行 |---|---|
        if line.startswith("|") and i + 1 < len(lines) and set(
                lines[i + 1].strip()) <= set("|-: ") and lines[i + 1].strip():
            rows: list[list[str]] = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                cells = [c.strip() for c in lines[i].strip().strip("|").split("|")]
                if not (set("".join(cells)) <= set("-: ")):
                    rows.append(cells)
                i += 1
            if rows:
                flow.append(table(rows, st))
                flow.append(pdf.Spacer(1, 6))
            continue

        if line.startswith(("- ", "* ", "+ ")):
            while i < len(lines) and lines[i].strip().startswith(("- ", "* ", "+ ")):
                flow.append(pdf.Paragraph(
                    inline(lines[i].strip()[2:].strip()), st["bullet"], bulletText="•"))
                i += 1
            flow.append(pdf.Spacer(1, 4))
            continue

        if re.match(r"^\d+[.、]\s+", line):
            while i < len(lines):
                mm_ = re.match(r"^(\d+)[.、]\s+(.*)$", lines[i].strip())
                if not mm_:
                    break
                flow.append(pdf.Paragraph(
                    inline(mm_.group(2).strip()), st["bullet"], bulletText=f"{mm_.group(1)}."))
                i += 1
            flow.append(pdf.Spacer(1, 4))
            continue

        if line.startswith(">"):
            buf = []
            while i < len(lines) and lines[i].strip().startswith(">"):
                buf.append(lines[i].strip().lstrip(">").strip())
                i += 1
            flow.append(pdf.Paragraph(f"<i>{inline(' '.join(buf))}</i>", st["body"]))
            continue

        # 普通段落：连续的非空行合成一段
        buf = []
        while i < len(lines) and lines[i].strip() and not re.match(
                r"^(#{1,4}\s|[-*+]\s|\d+[.、]\s|\||>|```)", lines[i].strip()):
            buf.append(lines[i].strip())
            i += 1
        if buf:
            flow.append(pdf.Paragraph(inline(" ".join(buf)), st["body"]))
    return flow
