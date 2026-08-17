"""会议纪要：文本 → AI 整理 → PDF 存到「03 会议纪要」。

模型和提示词都在这个文件夹里（prompt.md），应用不管这些 —— 需求里定的。
没配 LLM key 的时候走本地排版，流程照样跑通。
"""
from __future__ import annotations

import re
import sys
from datetime import datetime
from pathlib import Path

from _lib import io, llm, md, pdf


def fmt_date(s: str) -> str:
    """20260814 或 2026-08-14 → 2026-08-14。"""
    d = re.sub(r"\D", "", s or "")
    if len(d) == 8:
        return f"{d[:4]}-{d[4:6]}-{d[6:8]}"
    return s or datetime.now().strftime("%Y-%m-%d")


def split_topic_line(body: str) -> tuple[str, str]:
    """把模型加在最前面的「主题：xxx」那行摘出来，返回（去掉这行的正文，主题）。

    模型不一定老实照做 —— 可能写成「**主题**：xxx」、加代码块、或者干脆忘了。
    所以只在最前面几行里找，找不到就当没这回事，正文原样返回。
    """
    lines = body.splitlines()
    for i, raw in enumerate(lines[:6]):
        line = raw.strip().lstrip("#").strip()
        # 把 markdown 强调符号整行去掉，`**主题**：xxx` 才认得出来
        line = re.sub(r"[*_`]+", "", line).strip()
        m = re.match(r"^主题[:：]\s*(.+)$", line)
        if not m:
            continue
        topic = m.group(1).strip().strip("《》\"'“”「」").strip()
        rest = "\n".join(lines[:i] + lines[i + 1:]).strip("\n")
        # 太长的话说明模型把一整句话塞进来了，截一下免得文件名爆掉
        return rest, topic[:40]
    return body, ""


def local_fallback(text: str, why: str = "") -> str:
    """没有模型时的降级：按段落原样列出，不假装是 AI 整理的。

    why 说明为什么走到这条路上：没配 key 是「去填 .env」，
    调用失败是「等一下再点一次生成」，要做的事不一样。
    """
    paras = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    hint = (f"> {why}以下是原始记录的分段整理。" if why else
            "> 未配置 AI 模型，以下是原始记录的分段整理。"
            "在 .env 里填好 LLM_API_KEY 后重新生成即可得到正式纪要。")
    lines = ["## 会议记录原文", "", hint, ""]
    for p in paras:
        lines.append(p.replace("\n", " "))
        lines.append("")
    return "\n".join(lines)


def main() -> None:
    p = io.read_payload()
    inputs = p.get("inputs") or {}
    project = p.get("project") or {}

    files = io.upload_files(p, "transcript_files")
    text = io.read_text_files(files)
    pasted = str(inputs.get("transcript_text") or "").strip()
    if pasted:
        text = (text + "\n\n【粘贴的内容】\n" + pasted).strip() if text else pasted

    if not text.strip():
        raise SystemExit("没有可整理的内容：请拖入文本文件或粘贴文字")

    date_s = fmt_date(str(inputs.get("meeting_date") or ""))
    typed_topic = str(inputs.get("topic") or "").strip()
    topic = typed_topic
    attendees = str(inputs.get("attendees") or "").strip()

    llm.note(f"输入 {len(text)} 字（文件 {len(files)} 个）")

    if llm.available():
        system = (Path(p["paths"]["script_dir"]) / "prompt.md").read_text(encoding="utf-8")
        # 主题没填就让模型顺手起一个。跟正文同一次调用出，不额外花一次请求，
        # 也保证标题跟正文说的是同一件事。
        ask_topic = not typed_topic
        user = (
            f"项目：{project.get('name', '')}\n"
            f"客户：{project.get('client', '')}\n"
            f"会议主题：{typed_topic or '（没填，你根据记录内容起一个）'}\n"
            f"会议日期：{date_s}\n"
            f"参会人：{attendees or '（记录里自行提取）'}\n\n"
            f"以下是会议记录：\n\n{text}"
        )
        if ask_topic:
            user += (
                "\n\n---\n"
                "另外：这次没填会议主题。请在正文最前面单独加一行 `主题：<会议主题>`，"
                "8 到 16 个字，说清这次会议在谈什么（例如「主舞台钢架方案与工期对接」），"
                "不要带书名号引号，不要写成「关于…的会议」。这一行之后空一行再开始正文。"
            )
        llm.note(f"调用模型 {llm.MODEL} …")
        try:
            # 纪要正文本身可以到两三千字，加上推理模型先要想一两千 token，
            # 4000 会不够（想完就没预算写了）。见 _lib/llm.py 里的说明。
            body_md = llm.chat(system, user, temperature=0.2, max_tokens=8000)
        except RuntimeError as e:
            # 模型这次没成（限流、超时、返回空内容）。转录文本已经交上来了，
            # 原话分段排出来至少留下一份能看的记录 —— 比记一条「失败」、
            # 让人重新去找那个转录文件强。
            llm.note(f"模型这次没成：{e}")
            llm.note("改走本地排版，原文分段照排")
            body_md = local_fallback(text, "这次 AI 整理没成（模型没返回内容），")
        else:
            llm.note(f"模型返回 {len(body_md)} 字")
            if ask_topic:
                body_md, ai_topic = split_topic_line(body_md)
                if ai_topic:
                    llm.note(f"AI 起的主题：{ai_topic}")
                    topic = ai_topic
    else:
        llm.note(llm.why_unavailable() + "，本次走本地排版")
        body_md = local_fallback(text)
        if not typed_topic:
            # 没有模型就没法起名，退回项目名 —— 至少文件名不会是空的。
            llm.note("没有模型，主题退回项目名")

    if not topic:
        topic = typed_topic or project.get("name") or "项目会议"

    st = pdf.styles()
    meta = [("项目", project.get("name") or "—"),
            ("客户", project.get("client") or "—"),
            ("会议日期", date_s)]
    if attendees:
        meta.append(("参会人", attendees))

    flow = [pdf.info_table(meta, st), pdf.Spacer(1, 6)]
    flow += md.to_flow(body_md, st)

    out_dir = io.output_dir(p)
    fname = f"{date_s.replace('-', '')} 会议纪要 {io.safe_name(topic, 40)}.pdf"
    out = pdf.build(io.unique_path(out_dir / fname), "会议纪要", f"{topic} · {date_s}", flow)
    llm.note(f"已写出 {out}")

    # 第一条要点当摘要，让人在运行记录里一眼看到这份纪要讲了什么
    first = ""
    for line in body_md.splitlines():
        line = line.strip()
        if line.startswith(("- ", "* ")):
            first = line[2:].strip()
            break
    summary = f"会议纪要（{date_s}）：{first}" if first else f"生成会议纪要（{date_s}）"

    io.emit(summary=summary[:200], outputs=[str(out)])


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception as e:  # noqa: BLE001
        print(f"运行失败：{type(e).__name__}: {e}", file=sys.stderr)
        raise SystemExit(1)
