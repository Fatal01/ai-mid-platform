"""模型调用。兼容 OpenAI 格式的 /chat/completions 接口。

通义千问、DeepSeek、智谱、月之暗面、以及各种中转站都是这个格式，换供应商只改
.env 里的两行，不用改脚本。

配置从项目根目录的 .env 读（没有就读环境变量）：

    LLM_BASE_URL=https://dashscope.aliyuncs.com/compatible-mode/v1
    LLM_API_KEY=sk-xxxxxxxx
    LLM_MODEL=qwen-plus

**没配 key 的时候不报错**，而是返回 available()==False，让脚本走本地排版的
降级路径。这样应用装好就能跑通整条流程（建项目→拖文件→出 PDF→回写简述），
你什么时候填 key，什么时候就变成真的 AI 输出。
"""
from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

# scripts/_lib/llm.py → 项目根
ROOT = Path(__file__).resolve().parent.parent.parent
ENV_PATH = ROOT / ".env"

DEFAULT_TIMEOUT = 180


def _load_env() -> dict[str, str]:
    """读 .env。已存在的环境变量优先，方便临时覆盖。"""
    data: dict[str, str] = {}
    if ENV_PATH.is_file():
        for line in ENV_PATH.read_text(encoding="utf-8-sig").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            data[k.strip()] = v.strip().strip('"').strip("'")
    for k in ("LLM_BASE_URL", "LLM_API_KEY", "LLM_MODEL"):
        if os.environ.get(k):
            data[k] = os.environ[k]
    return data


_ENV = _load_env()

BASE_URL = (_ENV.get("LLM_BASE_URL") or "").rstrip("/")
API_KEY = _ENV.get("LLM_API_KEY") or ""
MODEL = _ENV.get("LLM_MODEL") or "qwen-plus"


def available() -> bool:
    """能不能调模型。没配就是不能，脚本该走降级路径。"""
    return bool(BASE_URL and API_KEY)


def why_unavailable() -> str:
    if not BASE_URL and not API_KEY:
        return f"未配置模型：{ENV_PATH.name} 里缺 LLM_BASE_URL 和 LLM_API_KEY"
    if not BASE_URL:
        return f"未配置模型：{ENV_PATH.name} 里缺 LLM_BASE_URL"
    return f"未配置模型：{ENV_PATH.name} 里缺 LLM_API_KEY"


def chat(system: str, user: str, temperature: float = 0.3,
         max_tokens: int = 4000, timeout: int = DEFAULT_TIMEOUT) -> str:
    """调一次模型，返回文本。调不通就抛 RuntimeError，由脚本决定怎么降级。

    用 urllib 而不是 httpx/openai：脚本要能在只装了标准库的机器上跑起来，
    少一个依赖少一个"部署时才发现没装"的坑。

    推理模型（deepseek-v4 这类）会先花掉一大截 token 想，再写正文，而想多久
    是不定的 —— 同一个 prompt 实测在 239 到 1780 推理 token 之间跳。想得太久
    就把 max_tokens 用完，正文一个字都没写出来，返回 finish_reason=length。
    所以空回复时自动加大预算重试一次，而不是直接判失败。
    """
    if not available():
        raise RuntimeError(why_unavailable())

    text, finish = _once(system, user, temperature, max_tokens, timeout)
    if text:
        return text

    # 正文空 + length：预算被推理吃光了，翻倍再来一次。
    # 只重试这一种，且只重试一次 —— 别的原因（限流、上游返回结构不对）
    # 重试也是一样的结果，白等一轮。
    if finish == "length":
        bigger = max_tokens * 3
        print(f"模型只顾着推理没写正文（max_tokens={max_tokens} 用完），"
              f"加到 {bigger} 重试一次", file=sys.stderr, flush=True)
        text, finish = _once(system, user, temperature, bigger, timeout)
        if text:
            return text

    raise RuntimeError(f"模型返回了空内容（finish_reason={finish}）")


def _once(system: str, user: str, temperature: float,
          max_tokens: int, timeout: int) -> tuple[str, str]:
    """发一次请求，返回（正文, finish_reason）。正文可能是空串。"""
    body = json.dumps({
        "model": MODEL,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        "temperature": temperature,
        "max_tokens": max_tokens,
    }, ensure_ascii=False).encode("utf-8")

    req = urllib.request.Request(
        f"{BASE_URL}/chat/completions",
        data=body,
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {API_KEY}",
        },
        method="POST",
    )

    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        detail = ""
        try:
            detail = e.read().decode("utf-8", errors="replace")[:400]
        except Exception:
            pass
        raise RuntimeError(f"模型接口返回 {e.code}：{detail}") from e
    except urllib.error.URLError as e:
        raise RuntimeError(f"连不上模型接口（{BASE_URL}）：{e.reason}") from e
    except json.JSONDecodeError as e:
        raise RuntimeError(f"模型返回的不是 JSON：{e}") from e

    try:
        text = (data["choices"][0]["message"]["content"] or "").strip()
    except (KeyError, IndexError, TypeError):
        raise RuntimeError(f"模型返回结构不对：{json.dumps(data, ensure_ascii=False)[:400]}")

    # 正文可能是空串（推理把预算吃光了），交给 chat() 决定重试还是放弃。
    # 空串照样往下走的话，出来的是一份只有表头没有正文的 PDF，而记录里写着
    # 「成功」—— 人得打开 PDF 才发现是空的。
    finish = str((data.get("choices") or [{}])[0].get("finish_reason") or "未给出")
    return text, finish


def note(msg: str) -> None:
    """写运行日志。走 stderr —— stdout 是留给结果 JSON 的。"""
    print(msg, file=sys.stderr, flush=True)
