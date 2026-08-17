"""生成中文 PDF。reportlab，不依赖浏览器或 LaTeX。

字体这块必须小心：reportlab 默认的 Helvetica 画中文出来全是黑方块，而且**不报错**，
等人打开 PDF 才发现。所以这里按顺序找字体，最后一道保险是 reportlab 内置的
STSong-Light（CID 字体，不需要字体文件，任何机器上都在）。
"""
from __future__ import annotations

import sys
from datetime import datetime
from pathlib import Path

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.cidfonts import UnicodeCIDFont
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    Image,
    KeepTogether,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

# 和界面一致的靛蓝
ACCENT = colors.HexColor("#2563EB")
INK = colors.HexColor("#101828")
INK2 = colors.HexColor("#5A6675")
LINE = colors.HexColor("#E3E8F0")
SOFT = colors.HexColor("#EFF6FF")

_FONT_CANDIDATES = [
    # (注册名, 文件, 子字体序号)。ttc 是字体集合，要指定 subfontIndex。
    ("MSYH", r"C:\Windows\Fonts\msyh.ttc", 0),
    ("SimHei", r"C:\Windows\Fonts\simhei.ttf", None),
    ("SimSun", r"C:\Windows\Fonts\simsun.ttc", 0),
]
_BOLD_CANDIDATES = [
    ("MSYHBD", r"C:\Windows\Fonts\msyhbd.ttc", 0),
]

_font = ""
_font_bold = ""


def _register() -> tuple[str, str]:
    """注册中文字体，返回 (正文字体名, 粗体字体名)。"""
    global _font, _font_bold
    if _font:
        return _font, _font_bold

    for name, path, idx in _FONT_CANDIDATES:
        if not Path(path).is_file():
            continue
        try:
            if idx is None:
                pdfmetrics.registerFont(TTFont(name, path))
            else:
                pdfmetrics.registerFont(TTFont(name, path, subfontIndex=idx))
            _font = name
            break
        except Exception as e:      # noqa: BLE001 - 字体千奇百怪，坏了就换下一个
            print(f"字体 {name} 注册失败：{e}", file=sys.stderr)

    if not _font:
        # 内置 CID 字体，不需要字体文件。样子朴素但中文一定不会变方块。
        pdfmetrics.registerFont(UnicodeCIDFont("STSong-Light"))
        _font = "STSong-Light"
        print("未找到系统中文字体，回退到内置 STSong-Light", file=sys.stderr)

    _font_bold = _font
    for name, path, idx in _BOLD_CANDIDATES:
        if not Path(path).is_file():
            continue
        try:
            pdfmetrics.registerFont(TTFont(name, path, subfontIndex=idx))
            _font_bold = name
            break
        except Exception:  # noqa: BLE001
            continue
    return _font, _font_bold


def styles() -> dict[str, ParagraphStyle]:
    f, fb = _register()
    return {
        "title": ParagraphStyle("title", fontName=fb, fontSize=19, leading=27,
                                textColor=INK, spaceAfter=2),
        "sub": ParagraphStyle("sub", fontName=f, fontSize=9.5, leading=14,
                              textColor=INK2, spaceAfter=14),
        "h2": ParagraphStyle("h2", fontName=fb, fontSize=12.5, leading=19,
                             textColor=INK, spaceBefore=15, spaceAfter=6),
        "body": ParagraphStyle("body", fontName=f, fontSize=10.5, leading=18,
                               textColor=INK, spaceAfter=6, alignment=TA_LEFT),
        "bullet": ParagraphStyle("bullet", fontName=f, fontSize=10.5, leading=18,
                                 textColor=INK, leftIndent=13, bulletIndent=3,
                                 spaceAfter=3),
        "cell": ParagraphStyle("cell", fontName=f, fontSize=9.5, leading=15, textColor=INK),
        "cellk": ParagraphStyle("cellk", fontName=f, fontSize=9.5, leading=15, textColor=INK2),
        "cap": ParagraphStyle("cap", fontName=f, fontSize=8.5, leading=12,
                              textColor=INK2, alignment=TA_CENTER, spaceBefore=3),
        "foot": ParagraphStyle("foot", fontName=f, fontSize=8, leading=11, textColor=INK2),
    }


def esc(s: str) -> str:
    """Paragraph 吃的是简易 XML，& < > 必须转义，否则内容里一个 & 就让整页画不出来。"""
    return (str(s or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))


def info_table(pairs: list[tuple[str, str]], st: dict[str, ParagraphStyle],
               width: float = 165 * mm) -> Table:
    """两列信息表：左边标签右边值。用 Paragraph 装内容，长文本会自动折行。"""
    rows = [[Paragraph(esc(k), st["cellk"]), Paragraph(esc(v), st["cell"])] for k, v in pairs]
    t = Table(rows, colWidths=[26 * mm, width - 26 * mm])
    t.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ("LEFTPADDING", (0, 0), (-1, -1), 8),
        ("RIGHTPADDING", (0, 0), (-1, -1), 8),
        ("BACKGROUND", (0, 0), (0, -1), SOFT),
        ("LINEBELOW", (0, 0), (-1, -2), 0.4, LINE),
        ("BOX", (0, 0), (-1, -1), 0.5, LINE),
    ]))
    return t


def photo_grid(paths: list[Path], st: dict[str, ParagraphStyle],
               cols: int = 2, width: float = 165 * mm) -> list:
    """照片网格。等比缩放，保持宽高比，画不出来的图跳过而不是让整份 PDF 失败。"""
    if not paths:
        return []
    gap = 6 * mm
    cell_w = (width - gap * (cols - 1)) / cols
    cell_h = cell_w * 0.72

    cells: list = []
    for i, p in enumerate(paths, 1):
        try:
            from reportlab.lib.utils import ImageReader
            ir = ImageReader(str(p))
            iw, ih = ir.getSize()
            if not iw or not ih:
                raise ValueError("图片尺寸为 0")
            # 这里必须真解码一次。getSize() 只读文件头，半个文件也能报出
            # 正确的宽高 —— 坏图就这么混过校验，等到 doc.build() 里才炸，
            # 那时候异常在这个 try 之外，整份日报连模型写好的正文一起丢掉。
            # 现场照片是有可能不完整的：还在往共享盘拷就点了提交、手机传一半断了。
            # 一张坏图不该让一整天的日报白跑，尤其现在是后台跑，没人盯着弹窗。
            #
            # 代价：4000×3000 的照片解一次 60ms，十几张也就一秒，比调模型便宜得多。
            # 但解出来的位图是 34MB，所以校验完就把这个 reader 扔掉 —— 下面的
            # Image() 自己会在 build 时重新读文件。留着十几个 reader 就是几百兆。
            ir.getRGBData()
            del ir
            scale = min(cell_w / iw, cell_h / ih)
            img = Image(str(p), width=iw * scale, height=ih * scale)
            img.hAlign = "CENTER"
            cells.append([img, Paragraph(f"图 {i}", st["cap"])])
        except Exception as e:  # noqa: BLE001
            print(f"照片 {p.name} 处理失败，已跳过：{e}", file=sys.stderr)

    if not cells:
        return []

    # 每个格子是一个小表（图 + 图注），再拼成大表，这样图注跟着图不会分家
    inner = []
    for c in cells:
        t = Table([[c[0]], [c[1]]], colWidths=[cell_w])
        t.setStyle(TableStyle([
            ("ALIGN", (0, 0), (-1, -1), "CENTER"),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("TOPPADDING", (0, 0), (-1, -1), 0),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
            ("LEFTPADDING", (0, 0), (-1, -1), 0),
            ("RIGHTPADDING", (0, 0), (-1, -1), 0),
        ]))
        inner.append(t)

    rows = [inner[i:i + cols] for i in range(0, len(inner), cols)]
    for r in rows:
        while len(r) < cols:
            r.append("")

    grid = Table(rows, colWidths=[cell_w] * cols, hAlign="LEFT")
    grid.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 10),
        ("LEFTPADDING", (0, 0), (-1, -1), 0),
        ("RIGHTPADDING", (0, 0), (-1, -1), gap / 2),
    ]))
    return [grid]


def _footer(canvas, doc) -> None:
    """页脚：页码 + 生成时间。让人一眼看出这是系统生成的。"""
    canvas.saveState()
    f, _ = _register()
    canvas.setFont(f, 8)
    canvas.setFillColor(INK2)
    w, _h = A4
    canvas.drawString(20 * mm, 12 * mm,
                      datetime.now().strftime("由项目中台生成 · %Y-%m-%d %H:%M"))
    canvas.drawRightString(w - 20 * mm, 12 * mm, f"第 {doc.page} 页")
    canvas.setStrokeColor(LINE)
    canvas.setLineWidth(0.5)
    canvas.line(20 * mm, 17 * mm, w - 20 * mm, 17 * mm)
    canvas.restoreState()


def build(path: Path, title: str, subtitle: str, flow: list) -> Path:
    """把 flowable 列表画成 PDF。父目录不存在会自动建。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    st = styles()
    doc = SimpleDocTemplate(
        str(path), pagesize=A4,
        leftMargin=20 * mm, rightMargin=20 * mm,
        topMargin=18 * mm, bottomMargin=22 * mm,
        title=title, author="项目中台",
    )
    head: list = [Paragraph(esc(title), st["title"])]
    if subtitle:
        head.append(Paragraph(esc(subtitle), st["sub"]))
    else:
        head.append(Spacer(1, 10))
    # 标题下一道靛蓝细线，和界面呼应
    rule = Table([[""]], colWidths=[165 * mm], rowHeights=[1.6])
    rule.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), ACCENT)]))
    head.append(rule)
    head.append(Spacer(1, 12))

    doc.build(head + flow, onFirstPage=_footer, onLaterPages=_footer)
    return path


__all__ = ["build", "styles", "esc", "info_table", "photo_grid",
           "PageBreak", "Paragraph", "Spacer", "KeepTogether"]
