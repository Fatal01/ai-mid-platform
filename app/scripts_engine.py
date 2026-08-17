"""脚本引擎。

一个脚本 = 一个文件夹：

    scripts/daily-report/
        manifest.yaml    声明名字、要什么输入、产物放哪
        run.py           逻辑，模型和提示词都写在里面
        prompt.md        提示词（可选，run.py 自己读）

应用读 manifest 自动生成表单，子进程调用 run.py，JSON 进出。加新能力就是加一个
文件夹，不用改应用代码 —— 需求反复强调的那一条。

为什么走子进程而不是 import：
  - 脚本里写死了模型调用，一次跑几十秒，import 进来会占着 FastAPI 的线程；
  - 脚本是要人自己改的，语法错误、死循环、装了个奇怪的库，都不该把服务带崩；
  - 子进程能设超时，能杀掉。

约定：
  stdin  ← 一个 JSON（inputs / project / paths）
  stdout → 一个 JSON（summary / outputs / log），只认最后一行
  stderr → 运行日志，原样收进库里给人看
"""
from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
import sys
import threading
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import yaml

from .config import CONFIG, SCRIPTS_DIR
from .db import execute, query, query_one
from .service import add_activity
from .share import share_available

log = logging.getLogger("scripts")

RUN_TIMEOUT = 600          # 10 分钟。调模型 + 出 PDF，正常十几秒到一分钟。
MAX_LOG_CHARS = 60_000     # 日志落库的上限，防止一个死循环脚本把库撑爆
FIELD_TYPES = {"text", "textarea", "date", "files", "select"}

# 同时最多跑几个后台脚本。五六个人的公司同时点三下已经很夸张了，超出的排队 ——
# 库里那条记录还是 running，页面上照样在转，人看到的就是「在排」。
# 不设上限的话，谁按住按钮连点二十下就是二十个 python 子进程一起调模型。
MAX_BACKGROUND = 3
_bg_slots = threading.BoundedSemaphore(MAX_BACKGROUND)


class ScriptError(RuntimeError):
    """脚本定义有问题，或运行失败。"""


@dataclass
class Field:
    """manifest 里声明的一个输入项。应用照它生成表单。"""

    key: str
    label: str
    type: str = "text"
    required: bool = False
    placeholder: str = ""
    accept: str = ""                                  # type=files 时的文件类型
    multiple: bool = True                             # type=files 是否可多选
    options: list[str] = field(default_factory=list)  # type=select 的选项
    default: str = ""

    def to_json(self) -> dict[str, Any]:
        return {
            "key": self.key, "label": self.label, "type": self.type,
            "required": self.required, "placeholder": self.placeholder,
            "accept": self.accept, "multiple": self.multiple,
            "options": self.options, "default": self.default,
        }


@dataclass
class ScriptDef:
    slug: str                       # 文件夹名，脚本的唯一标识
    name: str                       # 显示名
    description: str = ""
    entry: str = "run.py"
    fields: list[Field] = field(default_factory=list)
    output_dir_key: str = ""        # 产物写到模板的哪个目录：daily_report_dir 等
    writes_note: bool = False       # 是否把 summary 回写到「最近动态」
    order: int = 100
    enabled: bool = True
    # background: true → 点了就把弹窗关掉，脚本丢到后台线程去跑，页面上出一条
    # 「正在跑」的记录。调模型那几十秒不该让人对着弹窗等 —— 会议纪要就是这样。
    background: bool = False
    # scope=global：不挂具体项目（每日汇报这种看全公司的）。产物写到
    # output_root_dir，不进任何项目文件夹。
    #
    # output_root_dir 里可以写 {year}，跑的时候换成当年 —— 汇报按年份归到
    # 「2026\_汇报」，跟项目目录一样按年分开，翻起来跟找项目是同一个习惯。
    # 平铺在根目录下的话，几年下来就是上千个 PDF 堆在一个文件夹里。
    scope: str = "project"
    output_root_dir: str = ""
    # 要不要把库里的数据（在办项目 + 时间线）一起塞进 stdin。脚本自己不连库。
    needs_snapshot: bool = False

    @property
    def is_global(self) -> bool:
        return self.scope == "global"

    @property
    def dir(self) -> Path:
        return SCRIPTS_DIR / self.slug

    @property
    def entry_path(self) -> Path:
        return self.dir / self.entry

    def to_json(self) -> dict[str, Any]:
        return {
            "slug": self.slug, "name": self.name, "description": self.description,
            "fields": [f.to_json() for f in self.fields],
            "writesNote": self.writes_note, "order": self.order,
            "scope": self.scope, "background": self.background,
        }

    @classmethod
    def load(cls, folder: Path) -> "ScriptDef":
        mf = folder / "manifest.yaml"
        data: dict[str, Any] = yaml.safe_load(mf.read_text(encoding="utf-8-sig")) or {}
        fields: list[Field] = []
        for raw in data.get("fields") or []:
            if not isinstance(raw, dict) or not raw.get("key"):
                continue
            ftype = str(raw.get("type") or "text")
            if ftype not in FIELD_TYPES:
                ftype = "text"
            fields.append(Field(
                key=str(raw["key"]),
                label=str(raw.get("label") or raw["key"]),
                type=ftype,
                required=bool(raw.get("required")),
                placeholder=str(raw.get("placeholder") or ""),
                accept=str(raw.get("accept") or ""),
                multiple=bool(raw.get("multiple", True)),
                options=[str(o) for o in (raw.get("options") or [])],
                default=str(raw.get("default") or ""),
            ))
        return cls(
            slug=folder.name,
            name=str(data.get("name") or folder.name),
            description=str(data.get("description") or ""),
            entry=str(data.get("entry") or "run.py"),
            fields=fields,
            output_dir_key=str(data.get("output_dir_key") or ""),
            writes_note=bool(data.get("writes_note")),
            order=int(data.get("order") or 100),
            enabled=bool(data.get("enabled", True)),
            scope="global" if str(data.get("scope") or "") == "global" else "project",
            output_root_dir=str(data.get("output_root_dir") or ""),
            needs_snapshot=bool(data.get("needs_snapshot")),
            background=bool(data.get("background")),
        )


_cache: dict[str, ScriptDef] = {}
_cache_lock = threading.Lock()


def load_scripts(force: bool = False) -> dict[str, ScriptDef]:
    """扫 scripts/ 下所有带 manifest.yaml 的文件夹。

    以 _ 开头的目录跳过（_lib 是脚本共用的库，不是脚本本身）。
    """
    with _cache_lock:
        if _cache and not force:
            return dict(_cache)
        _cache.clear()
        if SCRIPTS_DIR.is_dir():
            for folder in sorted(SCRIPTS_DIR.iterdir()):
                if not folder.is_dir() or folder.name.startswith(("_", ".")):
                    continue
                if not (folder / "manifest.yaml").is_file():
                    continue
                try:
                    sd = ScriptDef.load(folder)
                except (OSError, yaml.YAMLError, ValueError) as e:
                    # 一个脚本的 manifest 写坏了，不该让其他脚本也用不了
                    log.warning("脚本 %s 的 manifest 读不了：%s", folder.name, e)
                    continue
                if sd.enabled:
                    _cache[sd.slug] = sd
        return dict(_cache)


def get_script(slug: str) -> ScriptDef:
    sd = load_scripts().get(slug)
    if sd is None:
        raise ScriptError(f"脚本不存在：{slug}")
    if not sd.entry_path.is_file():
        raise ScriptError(f"脚本入口文件缺失：{sd.entry}")
    return sd


def list_scripts(scope: str = "") -> list[dict[str, Any]]:
    """脚本清单。scope 传 'project'/'global' 时只出那一类。

    项目详情页要的是项目脚本 —— 每日汇报出现在某个项目的按钮栏里会让人以为
    它只汇报这个项目。
    """
    items = sorted(load_scripts().values(), key=lambda x: (x.order, x.name))
    if scope:
        items = [s for s in items if s.scope == scope]
    return [s.to_json() for s in items]


# ---------------------------------------------------------------------------
# 运行
# ---------------------------------------------------------------------------

def _truncate(s: str, limit: int = MAX_LOG_CHARS) -> str:
    if len(s) <= limit:
        return s
    return s[:limit] + f"\n…（日志过长，已截断，原长 {len(s)} 字）"


def _resolve_output_dir(sd: ScriptDef, project: dict[str, Any]) -> str:
    """脚本产物写到项目下哪个目录（相对路径，由脚本自己 mkdir）。"""
    if not sd.output_dir_key:
        return ""
    tpl = CONFIG.template(project.get("template") or "")
    return getattr(tpl, sd.output_dir_key, "") or ""


# 时间线上字段名要说人话。跟 api.py 那份对齐 —— 放在这儿是因为脚本也要用，
# 而 api 层不该被脚本引擎反向依赖。
_FIELD_CN = {
    "name": "项目名", "client": "客户", "owner": "负责人", "stage": "阶段",
    "status": "状态", "start_date": "开始日期", "plan_end_date": "计划完成",
    "real_end_date": "实际完成", "contract_amount": "合同额", "archived": "归档",
    "latest_note": "最近动态",
}


def build_snapshot(days: int = 1) -> dict[str, Any]:
    """给脚本用的库快照：在办项目 + 最近 days 天的时间线。

    脚本不连库（库在部署机本地，脚本只认 stdin），所以由应用查好塞进 payload。
    days=1 表示今天 —— 按日期比而不是按「24 小时内」，因为汇报是按天出的，
    早上 9 点跑的时候不该把昨天下午的记录算进来。
    """
    from .service import build_rows          # 循环依赖：service 也 import 本模块

    cutoff = (date.today() - timedelta(days=max(1, days) - 1)).isoformat()

    rows = build_rows(include_archived=False)
    projects = [
        {
            "id": r["id"], "code": int(r["code"] or 0), "name": r["name"] or "",
            "client": r.get("client") or "", "owner": r.get("owner") or "",
            "stage": r.get("stage") or "", "status": r.get("status") or "",
            "contractAmount": float(r.get("contract_amount") or 0),
            "received": float(r.get("received") or 0),
            "unreceived": float(r.get("unreceived") or 0),
            "staleDays": r.get("stale_days"),
            "latestNote": r.get("latest_note") or "",
        }
        for r in rows
    ]

    feed: list[dict[str, Any]] = []
    for a in query(
        "SELECT a.at, a.kind, a.ref, a.project_id, p.name, p.code "
        "FROM activity a JOIN project p ON p.id=a.project_id "
        "WHERE a.at >= ? ORDER BY a.at DESC, a.id DESC LIMIT 300", (cutoff,)
    ):
        feed.append({
            "at": a["at"], "projectId": a["project_id"], "projectName": a["name"] or "",
            "code": int(a["code"] or 0), "kind": a["kind"] or "",
            "text": a["ref"] or "", "who": "",
        })

    for c in query(
        "SELECT s.at, s.field, s.from_val, s.to_val, s.who, s.project_id, p.name, p.code "
        "FROM stage_log s JOIN project p ON p.id=s.project_id "
        "WHERE s.at >= ? ORDER BY s.at DESC, s.id DESC LIMIT 300", (cutoff,)
    ):
        fname = _FIELD_CN.get(c["field"] or "", c["field"] or "")
        old, new = (c["from_val"] or ""), (c["to_val"] or "")
        if c["field"] == "archived":
            text = "归档" if new == "1" else "取消归档"
        elif old and new:
            text = f"{fname}：{old} → {new}"
        elif new:
            text = f"{fname}：{new}"
        else:
            text = f"清空{fname}"
        feed.append({
            "at": c["at"], "projectId": c["project_id"], "projectName": c["name"] or "",
            "code": int(c["code"] or 0), "kind": "改动", "text": text, "who": c["who"] or "",
        })

    feed.sort(key=lambda x: x["at"], reverse=True)
    return {"projects": projects, "feed": feed, "since": cutoff, "days": days}


def _span_days(raw: Any) -> int:
    """把「最近 3 天」这类文案里的数字抠出来当天数。抠不到就算 1 天（当天）。"""
    m = re.search(r"\d+", str(raw or ""))
    return max(1, min(90, int(m.group()))) if m else 1


def _output_year(sd: ScriptDef, inputs: dict[str, Any]) -> str:
    """output_root_dir 里 {year} 换成哪一年。

    优先取脚本自己的日期输入（汇报日期），没有才用今天。差别只在跨年那一
    晚上：12 月 31 日的汇报如果定时到 00:05 才跑，按「今天」算会归到新的
    一年里去，那份汇报讲的却是去年的事。
    """
    for f in sd.fields:
        if f.type != "date":
            continue
        digits = re.sub(r"\D", "", str(inputs.get(f.key) or ""))
        if len(digits) >= 4 and digits[:4].isdigit():
            y = int(digits[:4])
            # 手填的日期什么都可能，年份离谱就不认，退回今天
            if 2000 <= y <= 2100:
                return str(y)
    return str(date.today().year)


def _prepare(slug: str, project_id: str, inputs: dict[str, Any],
             upload_dir: Path | None = None) -> tuple[ScriptDef, int, dict[str, Any]]:
    """校验输入、建好 payload、往库里插一条 running 记录。

    从 run_script 里拆出来的前半段：同步跑和后台跑共用这一段。
    校验失败要在这里就抛出去 —— 后台跑的时候人已经看不到弹窗了，
    「必填项没填」这种错必须在请求还没返回的时候当场报。
    """
    sd = get_script(slug)

    # 全局脚本不该挂在项目上：万一前端传了 pid 过来，就地丢掉，否则产物会
    # 莫名跑到某个项目的动态里去。
    if sd.is_global:
        project_id = ""

    project: dict[str, Any] = {}
    if project_id:
        row = query_one("SELECT * FROM project WHERE id=?", (project_id,))
        if row is None:
            raise ScriptError("项目不存在")
        project = dict(row)
        if project.get("path_state") != "ok" or not project.get("current_path"):
            raise ScriptError("项目目录不可用，无法写入产物")
    elif not sd.is_global:
        raise ScriptError("这个脚本要先选项目")

    output_base = ""
    if sd.is_global:
        # 产物落到共享盘上。盘不可达时立刻说清楚，别让脚本跑到一半
        # 在 mkdir 上挂住 —— 定时任务半夜跑，没人看着。
        if not share_available():
            raise ScriptError(f"共享盘不可达：{CONFIG.project_root}")
        rel = (sd.output_root_dir or "_汇报").replace("{year}", _output_year(sd, inputs))
        output_base = str(CONFIG.root / rel.replace("/", os.sep))

    # 必填校验放在这儿而不是前端 —— 前端能绕过，脚本里再写一遍是重复。
    for f in sd.fields:
        if f.required and not inputs.get(f.key):
            raise ScriptError(f"「{f.label}」不能为空")

    payload = {
        "inputs": inputs,
        "project": {
            "id": project.get("id", ""),
            "name": project.get("name", ""),
            "client": project.get("client", ""),
            "owner": project.get("owner", ""),
            "code": project.get("code"),
            "year": project.get("year"),
            "stage": project.get("stage", ""),
            "dir": project.get("current_path", ""),
        },
        "paths": {
            "project_dir": project.get("current_path", ""),
            "output_dir": _resolve_output_dir(sd, project),
            "output_base": output_base,
            "upload_dir": str(upload_dir) if upload_dir else "",
            "script_dir": str(sd.dir),
        },
        "today": datetime.now().strftime("%Y%m%d"),
    }

    if sd.needs_snapshot:
        # 统计范围由脚本的 span 字段决定。这是脚本自己的输入，引擎只认天数，
        # 不认「最近 3 天」这种文案 —— 文案改了不该动引擎。
        payload["snapshot"] = build_snapshot(_span_days(inputs.get("span")))

    # 入库的 inputs 去掉文件正文，只留文件名 —— 库里不该存附件内容
    logged_inputs = {
        k: (v if not isinstance(v, list) else [Path(str(x)).name for x in v])
        for k, v in inputs.items()
    }
    started = datetime.now().isoformat(timespec="seconds")
    cur = execute(
        "INSERT INTO script_run(script, project_id, state, inputs, started_at) VALUES(?,?,?,?,?)",
        (slug, project_id, "running", json.dumps(logged_inputs, ensure_ascii=False), started))
    run_id = int(cur.lastrowid or 0)
    return sd, run_id, payload


def _execute(sd: ScriptDef, run_id: int, project_id: str,
             payload: dict[str, Any]) -> dict[str, Any]:
    """真正起子进程跑，收结果落库。失败一律抛 ScriptError（库里已经记成 error）。"""
    env = os.environ.copy()
    # 脚本 import 得到 scripts/_lib 下的共用工具（llm、pdf）
    env["PYTHONPATH"] = str(SCRIPTS_DIR) + os.pathsep + env.get("PYTHONPATH", "")
    env["PYTHONIOENCODING"] = "utf-8"   # 不设的话中文在 Windows 控制台编码上会炸

    try:
        proc = subprocess.run(
            [sys.executable, "-X", "utf8", str(sd.entry_path)],
            input=json.dumps(payload, ensure_ascii=False),
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=RUN_TIMEOUT, cwd=str(sd.dir), env=env,
        )
    except subprocess.TimeoutExpired:
        msg = f"脚本运行超过 {RUN_TIMEOUT} 秒，已中止"
        _finish(run_id, "error", error=msg)
        raise ScriptError(msg)
    except OSError as e:
        msg = f"脚本启动失败：{e}"
        _finish(run_id, "error", error=msg)
        raise ScriptError(msg)

    stderr = _truncate(proc.stderr or "")

    if proc.returncode != 0:
        # 脚本自己抛的异常，最后一行通常最能说明问题，放到 error 里让人一眼看到
        tail = (stderr.strip().splitlines() or ["未知错误"])[-1]
        _finish(run_id, "error", log=stderr, error=f"脚本退出码 {proc.returncode}：{tail}")
        raise ScriptError(f"脚本运行失败：{tail}")

    result = _parse_stdout(proc.stdout or "")
    if result is None:
        _finish(run_id, "error", log=stderr,
                error="脚本没有输出合法的 JSON 结果（stdout 最后一行应是 JSON）")
        raise ScriptError("脚本没有返回结果")

    summary = str(result.get("summary") or "").strip()
    outputs = [str(o) for o in (result.get("outputs") or [])]
    script_log = str(result.get("log") or "")
    full_log = (stderr + ("\n" + script_log if script_log else "")).strip()

    _finish(run_id, "ok", log=full_log, summary=summary, outputs=outputs)

    # 回写「最近动态」—— 需求里施工日报明确要求把简述反馈回应用
    if project_id and sd.writes_note and summary:
        execute("UPDATE project SET latest_note=? WHERE id=?", (summary, project_id))
    if project_id:
        add_activity(project_id, sd.name, Path(outputs[0]).name if outputs else "")

    return {
        "runId": run_id, "state": "ok", "summary": summary,
        "outputs": outputs, "log": _truncate(full_log, 8000),
    }


def run_script(slug: str, project_id: str, inputs: dict[str, Any],
               upload_dir: Path | None = None) -> dict[str, Any]:
    """同步跑一个脚本，返回结果并落库。

    调用方（API 层）已经把上传的文件落到临时目录，这里只把路径传进去。
    """
    sd, run_id, payload = _prepare(slug, project_id, inputs, upload_dir)
    return _execute(sd, run_id, project_id, payload)


def start_script(slug: str, project_id: str, inputs: dict[str, Any],
                 upload_dir: Path | None = None,
                 cleanup: Path | None = None) -> dict[str, Any]:
    """丢到后台线程跑，立刻返回 runId 和 state=running。

    校验（脚本存在、项目目录可用、必填项）在返回之前就做完了 —— 这些错人得
    当场看到。之后的失败（模型超时、盘写不进去）记进这条 run 的 error 里，
    页面轮询到 state=error 时显示出来。

    线程而不是进程池：真正干活的是子进程，这个线程只是等它。守护线程 ——
    服务重启时不该被一个跑了五分钟的脚本拖住，那条记录会一直停在 running，
    页面上照它的 startedAt 显示「已经跑了很久」，比卡住关不掉的服务好。

    cleanup 是要在跑完之后删掉的临时上传目录。同步那条路径由 API 层的
    finally 删，这里不行 —— 请求早返回了，删了脚本就读不到文件。
    """
    sd, run_id, payload = _prepare(slug, project_id, inputs, upload_dir)

    def worker() -> None:
        try:
            with _bg_slots:
                _execute(sd, run_id, project_id, payload)
        except ScriptError as e:
            # _execute 里已经把 error 落库了，这儿只记一行日志
            log.warning("后台脚本 %s（run #%s）失败：%s", sd.slug, run_id, e)
        except Exception as e:                                  # noqa: BLE001
            # 引擎自己出的意外。库里那条还是 running，不改就永远转圈。
            log.exception("后台脚本 %s（run #%s）异常", sd.slug, run_id)
            _finish(run_id, "error", error=f"{type(e).__name__}: {e}")
        finally:
            if cleanup is not None:
                shutil.rmtree(cleanup, ignore_errors=True)

    threading.Thread(target=worker, name=f"script-{sd.slug}-{run_id}",
                     daemon=True).start()
    return {"runId": run_id, "state": "running", "summary": "", "outputs": [], "log": ""}


def reap_stale_runs() -> int:
    """启动时把上次留下的 running 记录判成失败，返回条数。

    后台跑的线程是守护线程，服务一停就没了，但库里那条还写着 running。
    不收拾的话页面会对着一条永远转圈的记录等下去 —— 而它的子进程早随着
    服务一起死了。启动时收，因为这一刻可以断定「没有任何脚本在跑」。
    """
    rows = query("SELECT id FROM script_run WHERE state='running'")
    for r in rows:
        _finish(int(r["id"]), "error", error="服务重启，这次运行被中断（产物可能没写出来）")
    if rows:
        log.info("清理了 %s 条中断的运行记录", len(rows))
    return len(rows)


def _parse_stdout(text: str) -> dict[str, Any] | None:
    """从 stdout 里取结果 JSON。

    从最后一行往前找 —— 脚本里难免有 print 调试，只认最后一个能解析成对象的行。
    """
    for line in reversed([l for l in text.splitlines() if l.strip()]):
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict):
            return obj
    return None


def _finish(run_id: int, state: str, log: str = "", summary: str = "",
            outputs: list[str] | None = None, error: str = "") -> None:
    execute(
        "UPDATE script_run SET state=?, log=?, summary=?, outputs=?, error=?, ended_at=? "
        "WHERE id=?",
        (state, _truncate(log), summary,
         json.dumps(outputs or [], ensure_ascii=False), error,
         datetime.now().isoformat(timespec="seconds"), run_id))


def _open_rel(outputs: list[str], project_dir: str) -> str:
    """产物在项目目录下的相对路径，给「点开看」用。

    库里存的是绝对路径，预览接口要的是相对项目目录的路径。算不出来就返回空串，
    界面上那个入口就不显示 —— 目录被人挪过、或者产物压根不在项目里（全局脚本
    写到 _汇报），都属于这一类，不该硬凑一个点开是 404 的链接。

    纯字符串比较，不碰盘：这个函数在列表里每条记录都要走一遍，一次 exists()
    就是一次网络往返，盘抖的时候整个详情页会卡住。
    """
    if not outputs or not project_dir:
        return ""
    try:
        rel = Path(outputs[0]).relative_to(Path(project_dir))
    except ValueError:
        return ""
    return str(rel).replace(os.sep, "/")


def runs_for_project(project_id: str, limit: int = 20) -> list[dict[str, Any]]:
    rows = query(
        "SELECT id, script, state, summary, outputs, error, started_at, ended_at "
        "FROM script_run WHERE project_id=? ORDER BY id DESC LIMIT ?", (project_id, limit))
    names = {s.slug: s.name for s in load_scripts().values()}
    prow = query_one("SELECT current_path, path_state FROM project WHERE id=?", (project_id,))
    pdir = (prow["current_path"] or "") if prow and prow["path_state"] == "ok" else ""
    out: list[dict[str, Any]] = []
    for r in rows:
        try:
            outputs = json.loads(r["outputs"] or "[]")
        except json.JSONDecodeError:
            outputs = []
        out.append({
            "id": r["id"], "script": r["script"],
            "scriptName": names.get(r["script"], r["script"]),
            "state": r["state"], "summary": r["summary"] or "",
            "outputs": outputs, "openRel": _open_rel(outputs, pdir),
            "error": r["error"] or "",
            "startedAt": r["started_at"], "endedAt": r["ended_at"] or "",
        })
    return out


def output_index(project_id: str, limit: int = 120) -> dict[str, str]:
    """{产物文件名: 项目目录下的相对路径}，给「记录」里的动态行配可点开的链接。

    动态表里只存了文件名（'20260814 会议纪要 xxx.pdf'），完整路径在 script_run
    的 outputs 里。用文件名对上就行 —— 同一个项目里 unique_path 保证过不重名。

    做成一次查询建索引，而不是每行去查一次：动态最多 30 行，一行一次
    query 就是 30 次库往返，白等。
    """
    prow = query_one("SELECT current_path, path_state FROM project WHERE id=?", (project_id,))
    if prow is None or prow["path_state"] != "ok" or not prow["current_path"]:
        return {}
    pdir = prow["current_path"]
    idx: dict[str, str] = {}
    for r in query(
        "SELECT outputs FROM script_run WHERE project_id=? AND state='ok' "
        "ORDER BY id DESC LIMIT ?", (project_id, limit)
    ):
        try:
            outs = json.loads(r["outputs"] or "[]")
        except json.JSONDecodeError:
            continue
        for o in outs:
            rel = _open_rel([str(o)], pdir)
            if rel:
                # 先来的（id 更大 = 更新）优先，重名时指向最近那份
                idx.setdefault(Path(str(o)).name, rel)
    return idx


def run_detail(run_id: int) -> dict[str, Any]:
    r = query_one("SELECT * FROM script_run WHERE id=?", (run_id,))
    if r is None:
        raise ScriptError("运行记录不存在")
    try:
        outputs = json.loads(r["outputs"] or "[]")
    except json.JSONDecodeError:
        outputs = []
    pid = r["project_id"] or ""
    pdir = ""
    if pid:
        prow = query_one("SELECT current_path, path_state FROM project WHERE id=?", (pid,))
        if prow and prow["path_state"] == "ok":
            pdir = prow["current_path"] or ""
    names = {s.slug: s.name for s in load_scripts().values()}
    return {
        "id": r["id"], "script": r["script"],
        "scriptName": names.get(r["script"], r["script"]),
        "projectId": pid, "state": r["state"],
        "summary": r["summary"] or "", "outputs": outputs,
        "openRel": _open_rel(outputs, pdir),
        "log": r["log"] or "", "error": r["error"] or "",
        "startedAt": r["started_at"], "endedAt": r["ended_at"] or "",
    }
