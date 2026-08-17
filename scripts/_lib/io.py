"""脚本的输入输出约定。所有脚本都从这儿拿输入、往这儿吐结果。

    payload = read_payload()          # 从 stdin 读应用传来的 JSON
    ...
    emit(summary="…", outputs=[...])  # 往 stdout 吐结果 JSON，只能调一次

stdout 是结果通道，**绝不能拿去 print 调试**。要打日志用 llm.note() 或
print(..., file=sys.stderr)，那些会被收进运行日志给人看。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any


def read_payload() -> dict[str, Any]:
    raw = sys.stdin.read()
    if not raw.strip():
        raise SystemExit("没有收到输入（stdin 为空）")
    try:
        return json.loads(raw)
    except json.JSONDecodeError as e:
        raise SystemExit(f"输入不是合法 JSON：{e}")


def emit(summary: str = "", outputs: list[str] | None = None, log: str = "") -> None:
    """把结果写到 stdout。应用只认最后一行 JSON。"""
    print(json.dumps({
        "summary": summary,
        "outputs": [str(o) for o in (outputs or [])],
        "log": log,
    }, ensure_ascii=False), flush=True)


def output_dir(payload: dict[str, Any]) -> Path:
    """产物目录（绝对路径），不存在就建。

    manifest 里 output_dir_key 指的是模板里的相对目录，比如
    「07 工作过程稿（…）/日报」。应用把它算好放在 paths.output_dir。
    """
    paths = payload.get("paths") or {}
    # 全局脚本（scope: global，比如每日汇报）不挂项目，应用直接给绝对路径。
    base = paths.get("output_base") or ""
    if base:
        target = Path(base)
        target.mkdir(parents=True, exist_ok=True)
        return target
    pdir = paths.get("project_dir") or ""
    if not pdir:
        raise SystemExit("没有项目目录，无法写产物")
    rel = (paths.get("output_dir") or "").replace("/", "\\")
    target = Path(pdir) / rel if rel else Path(pdir)
    target.mkdir(parents=True, exist_ok=True)
    return target


def upload_files(payload: dict[str, Any], key: str) -> list[Path]:
    """取某个 files 字段对应的已上传文件（应用已经落到临时目录）。"""
    vals = (payload.get("inputs") or {}).get(key) or []
    if isinstance(vals, str):
        vals = [vals]
    out: list[Path] = []
    for v in vals:
        p = Path(str(v))
        if p.is_file():
            out.append(p)
    return out


def read_text_files(paths: list[Path], limit: int = 200_000) -> str:
    """把多个文本文件拼起来。编码不确定，按常见的几种试。"""
    chunks: list[str] = []
    for p in paths:
        text = ""
        for enc in ("utf-8-sig", "utf-8", "gbk", "gb18030"):
            try:
                text = p.read_text(encoding=enc)
                break
            except (UnicodeDecodeError, LookupError):
                continue
            except OSError as e:
                print(f"读不了 {p.name}：{e}", file=sys.stderr)
                break
        if text:
            chunks.append(f"【{p.name}】\n{text.strip()}")
    return ("\n\n".join(chunks))[:limit]


def safe_name(s: str, limit: int = 60) -> str:
    """把任意文本弄成能当文件名的样子。"""
    bad = '<>:"/\\|?*\n\r\t'
    out = "".join(("_" if c in bad else c) for c in str(s or "")).strip(" .")
    return (out[:limit] or "未命名")


def unique_path(target: Path) -> Path:
    """同名文件已存在时改成「xxx 2.pdf」，绝不覆盖。

    共享盘是单向同步到云端的，覆盖掉的东西找不回来 —— 同一天补交第二份、
    或者重跑一次脚本，都应该并排放着让人自己判断留哪份。
    """
    if not target.exists():
        return target
    stem, suffix = target.stem, target.suffix
    n = 2
    while (cand := target.with_name(f"{stem} {n}{suffix}")).exists():
        n += 1
    return cand
