"""施工日报：一段话 + 几张照片 → 日报 PDF + 一段简述回写到应用。

PDF 存到「07 工作过程稿（团队内部挥洒创意的混乱地带）/日报/」，
简述写进 project.latest_note，主表卡片的「最近动态」就能看到。
"""
from __future__ import annotations

import re
import shutil
import sys
from datetime import datetime
from pathlib import Path

from _lib import io, llm, md, pdf


def fmt_date(s: str) -> str:
    d = re.sub(r"\D", "", s or "")
    if len(d) == 8:
        return f"{d[:4]}-{d[4:6]}-{d[6:8]}"
    return s or datetime.now().strftime("%Y-%m-%d")


def split_summary(md: str) -> tuple[str, str]:
    """把模型输出里的「摘要：…」那行摘出来，剩下的当正文。"""
    body: list[str] = []
    summary = ""
    for line in md.splitlines():
        m = re.match(r"^\s*(?:摘要|简述)\s*[:：]\s*(.+)$", line)
        if m:
            summary = m.group(1).strip()
            continue
        body.append(line)
    # 模型偶尔会用 ``` 把摘要包起来，去掉残留的空代码块
    text = re.sub(r"```\s*```", "", "\n".join(body)).strip()
    return text, summary


def local_fallback(content: str, why: str = "") -> tuple[str, str]:
    """没有模型时：原话照排，摘要取前 40 字。不假装整理过。

    why 说明为什么走到这条路上。分两种情况，因为对人来说要做的事不一样：
    没配 key 是「去填 .env」，调用失败是「等一下再点一次生成」。
    """
    hint = (f"> {why}以下是原始记录，未经整理。\n\n" if why else
            "> 未配置 AI 模型，以下是原始记录。在 .env 里填好 LLM_API_KEY "
            "后重新生成即可得到整理后的日报。\n\n")
    md = "## 今日施工内容\n\n" + hint + content.strip()
    flat = re.sub(r"\s+", " ", content.strip())
    return md, flat[:40]


def copy_photos(photos: list[Path], out_dir: Path, date_s: str) -> list[Path]:
    """照片存到日报目录下的子目录里。

    上传的文件在临时目录，一会儿就被清掉；PDF 里嵌了图，但人往往还想看原图。
    """
    if not photos:
        return []
    sub = out_dir / f"{date_s.replace('-', '')} 照片"
    sub.mkdir(parents=True, exist_ok=True)
    saved: list[Path] = []
    for i, src in enumerate(photos, 1):
        dst = sub / f"{i:02d}{src.suffix.lower()}"
        try:
            shutil.copy2(src, dst)
            saved.append(dst)
        except OSError as e:
            print(f"照片 {src.name} 复制失败：{e}", file=sys.stderr)
    return saved


def main() -> None:
    p = io.read_payload()
    inputs = p.get("inputs") or {}
    project = p.get("project") or {}

    content = str(inputs.get("content") or "").strip()
    if not content:
        raise SystemExit("「今天干了什么」不能为空")

    date_s = fmt_date(str(inputs.get("report_date") or ""))
    weather = str(inputs.get("weather") or "").strip()
    crew = str(inputs.get("crew") or "").strip()
    photos = io.upload_files(p, "photos")

    llm.note(f"输入 {len(content)} 字，照片 {len(photos)} 张")

    if llm.available():
        system = (Path(p["paths"]["script_dir"]) / "prompt.md").read_text(encoding="utf-8")
        user = (
            f"项目：{project.get('name', '')}\n"
            f"客户：{project.get('client', '')}\n"
            f"日期：{date_s}\n"
            + (f"天气：{weather}\n" if weather else "")
            + (f"施工人数：{crew}\n" if crew else "")
            + f"现场照片：{len(photos)} 张\n\n"
            f"以下是现场口述的工作记录：\n\n{content}"
        )
        llm.note(f"调用模型 {llm.MODEL} …")
        raw, fail_why = "", ""
        try:
            # 6000 不是因为日报有那么长（正文两百字上下），是因为推理模型要先
            # 花掉一两千 token 想。给少了就会出现「想完了没预算写正文」，
            # llm.chat 里会加大重试，但那要多等一轮，不如一次给够。
            raw = llm.chat(system, user, temperature=0.25, max_tokens=6000)
        except RuntimeError as e:
            # 模型这一次没成（限流、超时、返回空）。现场那段话已经交上来了，
            # 不该因为模型不给力就整份日报作废 —— 照原话排版出 PDF，
            # 日志里写清是哪一步没成，人看了可以再点一次生成。
            llm.note(f"模型这次没成：{e}")
            llm.note("改走本地排版，原话照排")
            fail_why = "这次 AI 整理没成（模型没返回内容），"
        if raw:
            body_md, summary = split_summary(raw)
            if not summary:
                # 模型没按格式给摘要，退回取正文第一条要点
                for line in body_md.splitlines():
                    if line.strip().startswith(("- ", "* ")):
                        summary = line.strip()[2:].strip()
                        break
            llm.note(f"模型返回 {len(raw)} 字")
        else:
            body_md, summary = local_fallback(content, fail_why)
    else:
        llm.note(llm.why_unavailable() + "，本次走本地排版")
        body_md, summary = local_fallback(content)

    out_dir = io.output_dir(p)
    saved_photos = copy_photos(photos, out_dir, date_s)

    st = pdf.styles()
    meta = [("项目", project.get("name") or "—"),
            ("客户", project.get("client") or "—"),
            ("日期", date_s)]
    if weather:
        meta.append(("天气", weather))
    if crew:
        meta.append(("施工人数", crew))
    if project.get("owner"):
        meta.append(("负责人", project["owner"]))

    flow = [pdf.info_table(meta, st), pdf.Spacer(1, 6)]
    flow += md.to_flow(body_md, st)

    if saved_photos:
        flow.append(pdf.Paragraph("现场照片", st["h2"]))
        flow += pdf.photo_grid(saved_photos, st)

    # 同一天补交第二份不该覆盖前一份
    target = io.unique_path(out_dir / f"{date_s.replace('-', '')} 施工日报.pdf")
    out = pdf.build(target, "施工日报", f"{project.get('name', '')} · {date_s}", flow)
    llm.note(f"已写出 {out}")

    note = f"{date_s.replace('-', '/')[5:]} 日报：{summary}" if summary else f"提交施工日报（{date_s}）"
    io.emit(summary=note[:200], outputs=[str(out)] + [str(x) for x in saved_photos[:1]])


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception as e:  # noqa: BLE001
        print(f"运行失败：{type(e).__name__}: {e}", file=sys.stderr)
        raise SystemExit(1)
