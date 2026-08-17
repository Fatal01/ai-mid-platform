"""JSON API。前端是独立的 React 应用（web/），这里只出数据，不出 HTML。

约定：
- 出参入参一律 camelCase。Python 侧的 snake_case 在本模块边界上显式转换，
  不用自动改名 —— 自动改名一旦有例外就很难查。
- 校验和落库全部复用 app.service，本模块不写业务规则。
- datetime 一律转 ISO 字符串。
"""
from __future__ import annotations

import json
import shutil
import tempfile
from datetime import date, datetime
from pathlib import Path
from typing import Any

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from pydantic import BaseModel

from .config import CONFIG, TemplateDef, reload_config, save_settings
from .constants import PAY_DIRECTIONS, PAY_TYPES, STAGES, STATUSES
from .db import execute, query, query_one
from .scanner import scan_once
from .scheduler import (
    ScheduleMissing,
    create_schedule,
    delete_schedule,
)
from .scheduler import health as scheduler_health
from .scheduler import (
    list_schedules,
    run_now,
    update_schedule,
)
from .scripts_engine import (
    ScriptError,
    get_script,
    list_scripts,
    load_scripts,
    output_index,
    run_detail,
    run_script,
    runs_for_project,
    start_script,
)
from .service import (
    add_activity,
    adopt_orphan_dir,
    archive_project,
    build_rows,
    create_project,
    payment_summary,
    remove_project,
    unarchive_project,
    update_field,
)
from .share import (
    ShareError,
    clean_upload_name,
    commit_upload,
    list_dir,
    safe_join,
    share_available,
    upload_slot,
)

router = APIRouter(prefix="/api")

# 上传文件总量上限。日报几张手机照片，20 张 8MB 的图也就 160MB；
# 没有上限的话一次误拖整个素材目录就把内存吃穿了。
MAX_UPLOAD_BYTES = 200 * 1024 * 1024
MAX_UPLOAD_FILES = 40


def _iso(v: Any) -> str:
    if isinstance(v, datetime):
        return v.isoformat(timespec="seconds")
    return str(v or "")


def _row_out(d: dict[str, Any]) -> dict[str, Any]:
    """主表一行。字段名对齐前端 types.ts 里的 Project。"""
    return {
        "id": d["id"],
        "code": int(d["code"]),
        "year": int(d["year"]),
        "name": d["name"],
        "client": d.get("client") or "",
        "owner": d.get("owner") or "",
        "template": d.get("template") or "",
        "stage": d.get("stage") or "",
        "status": d.get("status") or "",
        "startDate": d.get("start_date") or "",
        "planEndDate": d.get("plan_end_date") or "",
        "realEndDate": d.get("real_end_date") or "",
        "contractAmount": float(d.get("contract_amount") or 0),
        "received": float(d.get("received") or 0),
        "paid": float(d.get("paid") or 0),
        "unreceived": float(d.get("unreceived") or 0),
        "deliveryDate": d.get("delivery_date") or "",
        "deliveryName": d.get("delivery_name") or "",
        "staleDays": d.get("stale_days"),
        "stale": bool(d.get("stale")),
        "lastActive": _iso(d.get("last_active")),
        "lastActiveSrc": d.get("last_active_src") or "",
        "lastActivityKind": d.get("last_activity_kind") or "",
        "latestNote": d.get("latest_note") or "",
        "archived": bool(d.get("archived")),
        "pathState": d.get("path_state") or "ok",
        "currentPath": d.get("current_path") or "",
        "entries": [{"label": e["label"], "path": e["path"]} for e in (d.get("entries") or [])],
    }


def _meta() -> dict[str, Any]:
    """全局常量。每次 /api/state 都带上，前端不再单独请求一次配置。"""
    return {
        "stages": STAGES,
        "statuses": STATUSES,
        "payTypes": PAY_TYPES,
        "payDirections": PAY_DIRECTIONS,
        "today": date.today().strftime("%Y%m%d"),
        "shareOk": share_available(),
        "projectRoot": CONFIG.project_root,
        "staleWarnDays": CONFIG.stale_warn_days,
        "scanIntervalSec": CONFIG.scan_interval,
        "templates": [
            {"name": name,
             "entries": [{"label": e["label"], "path": e["path"]} for e in tpl.entries]}
            for name, tpl in CONFIG.templates.items()
        ],
        "scripts": list_scripts(),
    }


# 字段改动在首页时间线上要说人话。跟前端详情页那份对齐。
_FIELD_CN = {
    "name": "项目名", "client": "客户", "owner": "负责人", "stage": "阶段",
    "status": "状态", "start_date": "开始日期", "plan_end_date": "计划完成",
    "real_end_date": "实际完成", "contract_amount": "合同额", "archived": "归档",
    "latest_note": "最近动态",
}


def _build_feed(acts: list[Any], changes: list[Any], limit: int = 30) -> list[dict[str, Any]]:
    """把「动作」和「字段改动」两张表合成一条跨项目时间线。

    首页要回答的是「最近大家在这些项目上干了什么」，所以两种都要 —— 只看动作
    会漏掉改阶段、改合同额这种关键动静。
    """
    items: list[dict[str, Any]] = []

    for a in acts:
        items.append({
            "at": _iso(a["at"]), "projectId": a["project_id"],
            "projectName": a["name"] or "", "code": int(a["code"] or 0),
            "kind": a["kind"] or "", "text": a["ref"] or "", "who": "",
            # 动作没有「改了哪个字段」这回事，给空串占位，前端不用判 undefined
            "field": "",
        })

    for c in changes:
        field = _FIELD_CN.get(c["field"] or "", c["field"] or "")
        old, new = (c["from_val"] or ""), (c["to_val"] or "")
        if c["field"] == "archived":
            text = "归档" if new == "1" else "取消归档"
        elif old and new:
            text = f"{field}：{old} → {new}"
        elif new:
            text = f"{field}：{new}"
        else:
            text = f"清空{field}"
        items.append({
            "at": _iso(c["at"]), "projectId": c["project_id"],
            "projectName": c["name"] or "", "code": int(c["code"] or 0),
            # field 原样带出去（stage / contract_amount 这类）。文案已经拼在 text 里，
            # 但「今天」那块要把进阶段单独挑出来突出显示 —— 让前端去中文文案里
            # 匹配「阶段：」太脆，改一个字就断。
            "kind": "改动", "text": text, "who": c["who"] or "", "field": c["field"] or "",
        })

    items.sort(key=lambda x: x["at"], reverse=True)
    return items[:limit]


def _today_block() -> dict[str, Any]:
    """首页「今天」那一块：今天哪几个项目动了、各自动了什么。

    按项目聚成一行，不是又一条流水 —— 一个项目一天发九份施工日报是常事，
    平铺出来九行就把别的项目挤没了，而人想知道的是「今天这三个项目有动静」。
    所以每个项目一行，里面按类型计数（施工日报 ×9）。

    「最近动态」那一栏还是完整的流水（跨天、逐条），两块回答的不是一个问题：
    这块是今天的汇总，那块是时间线。

    按日期比而不是「24 小时内」：早上九点看的时候，昨天下午的事不该算进今天。
    这跟每日汇报的取数口径是同一个（见 scripts_engine.build_snapshot）。
    """
    today = date.today().isoformat()

    acts = query(
        "SELECT a.at, a.kind, a.ref, a.project_id, p.name, p.code "
        "FROM activity a JOIN project p ON p.id=a.project_id "
        "WHERE a.at >= ? ORDER BY a.at DESC, a.id DESC LIMIT 400", (today,))
    changes = query(
        "SELECT s.at, s.field, s.from_val, s.to_val, s.who, s.project_id, p.name, p.code "
        "FROM stage_log s JOIN project p ON p.id=s.project_id "
        "WHERE s.at >= ? ORDER BY s.at DESC, s.id DESC LIMIT 400", (today,))

    # 复用 _build_feed 的文案拼装，别在这儿再写一遍「阶段：A → B」——
    # 两处各写一份，改了一处另一处就跟着不一样。
    items = _build_feed(acts, changes, limit=10_000)

    groups: dict[str, dict[str, Any]] = {}
    for it in items:
        g = groups.setdefault(it["projectId"], {
            "projectId": it["projectId"], "name": it["projectName"],
            "code": it["code"], "lastAt": it["at"], "total": 0,
            "kinds": {}, "stageTo": "", "head": "", "who": "",
        })
        g["total"] += 1
        g["kinds"][it["kind"]] = g["kinds"].get(it["kind"], 0) + 1
        # items 已按时间倒排，所以第一次见到的就是最新那条
        if not g["head"]:
            g["head"] = it["text"]
            g["who"] = it["who"]
        # 进阶段单独拎出来 —— 这是「进展」，跟「今天动过」不是一回事，
        # 一个项目一天可能改好几次，取今天最后落到的那个阶段。
        if it["field"] == "stage" and not g["stageTo"]:
            g["stageTo"] = (it["text"].split("→")[-1] or "").strip()

    out = sorted(groups.values(), key=lambda g: g["lastAt"], reverse=True)
    for g in out:
        # dict 转成数组，顺序固定（多的在前），前端不用自己排
        g["kinds"] = [{"kind": k, "n": n} for k, n in
                      sorted(g["kinds"].items(), key=lambda kv: (-kv[1], kv[0]))]

    # 今天登记的钱。金额全员可见是定下来的，那今天进出多少就该摆在这块最显眼处。
    money_in = money_out = 0.0
    for r in query(
        "SELECT direction, amount FROM payment WHERE created_at >= ?", (today,)
    ):
        amt = float(r["amount"] or 0)
        if r["direction"] == "收":
            money_in += amt
        else:
            money_out += amt

    # 今天啥都没有的时候，说清「上次有动静是什么时候」比只说「今天还没有动静」强 ——
    # 后者看不出是周末刚过还是这摊子搁了半个月。
    last_at = ""
    if not items:
        rows = [
            r["at"] for r in query("SELECT MAX(at) AS at FROM activity") if r["at"]
        ] + [
            r["at"] for r in query("SELECT MAX(at) AS at FROM stage_log") if r["at"]
        ]
        last_at = _iso(max(rows)) if rows else ""

    return {
        "date": today,
        "count": len(items),
        "projects": out,
        "moneyIn": money_in,
        "moneyOut": money_out,
        "lastAt": last_at,
        "summary": _today_summary(today),
    }


def _today_summary(today: str) -> dict[str, Any]:
    """今天这份汇报出了没、几点自动出、出的那份在哪。

    首页那块要按这个决定摆什么按钮：还没出就是「出一份汇报」，出了就变成
    「查看今日汇报」+「重新生成」。判断依据是今天真的有一次成功的运行，
    而不是「定时任务配了没」—— 配了但服务当时没开着，那份汇报并不存在。

    找的是全局脚本（scope: global）今天成功跑出来的最后一次。取最后一次而不是
    第一次：重新生成之后要看的是新那份。
    """
    empty: dict[str, Any] = {
        "scripts": [], "has": False, "runId": 0, "name": "", "path": "",
        "at": "", "text": "", "runningId": 0, "schedules": [],
    }

    # scripts/ 底下没有 scope: global 的脚本 —— 首页那条整个不显示。
    # 键还是给全：前端 TodaySummary 里这些字段都不是可选的，少给几个虽然
    # 现在不会崩（那边先看 scripts 空不空就 return 了），但类型是在说谎，
    # 下次有人在那个判断之前读一下 name 就报 undefined。
    globals_ = [s.slug for s in load_scripts().values() if s.is_global]
    if not globals_:
        return empty

    qs = ",".join("?" * len(globals_))
    run = query_one(
        f"SELECT id, script, summary, outputs, started_at, ended_at FROM script_run "
        f"WHERE script IN ({qs}) AND state='ok' AND started_at >= ? "
        f"ORDER BY id DESC LIMIT 1", (*globals_, today))

    out_name = ""
    out_path = ""
    if run is not None:
        try:
            outs = json.loads(run["outputs"] or "[]")
        except json.JSONDecodeError:
            outs = []
        if outs:
            out_path = str(outs[0])
            out_name = Path(out_path).name

    # 现在是不是正在跑。跑的时候按钮要禁掉、显示「正在生成」，不然人会以为
    # 没点上，连点好几次出好几份 —— 每日汇报要调模型，一次几十秒。
    #
    # 限今天，是为了让这个状态一定能自己消掉：running 是脚本开跑前先落的库，
    # 正常由 _finish 改掉，服务重启时由 reap_stale_runs 兜。万一两条都没走到
    # （比如服务连着跑了几天，中间有一次卡死），不限日期的话首页会永远转圈，
    # 而且「重新生成」一直是禁的 —— 人连手动出一份的路都没了。
    running = query_one(
        f"SELECT id FROM script_run WHERE script IN ({qs}) AND state='running' "
        f"AND started_at >= ? ORDER BY id DESC LIMIT 1", (*globals_, today))

    # 配在这些脚本上的定时任务。摆在首页是为了让人知道「不用管，到点自己会出」，
    # 以及「今天这份是几点那次出的」。
    scheds = [
        {
            "id": int(r["id"]), "atTime": r["at_time"],
            "days": [int(x) for x in (r["days"] or "").split(",") if x.strip()],
            "enabled": bool(r["enabled"]),
            "firedToday": (r["last_fire"] or "") == today,
            "lastState": r["last_state"] or "",
        }
        for r in query(
            f"SELECT id, at_time, days, enabled, last_fire, last_state FROM schedule "
            f"WHERE script IN ({qs}) ORDER BY at_time, id", tuple(globals_))
    ]

    return {
        # 首页手动那个按钮要跑哪个脚本。一般就一个（每日汇报）。
        "scripts": globals_,
        "has": run is not None and bool(out_name),
        "runId": int(run["id"]) if run is not None else 0,
        "name": out_name,
        "path": out_path,
        "at": _iso(run["ended_at"] or run["started_at"]) if run is not None else "",
        "text": (run["summary"] or "") if run is not None else "",
        "runningId": int(running["id"]) if running is not None else 0,
        "schedules": scheds,
    }


@router.get("/state")
def api_state(q: str = "", archived: int = 0) -> dict[str, Any]:
    rows = build_rows(include_archived=bool(archived), keyword=q.strip())
    last = query_one("SELECT * FROM scan_log ORDER BY id DESC LIMIT 1")
    orphans = query("SELECT * FROM orphan_dir WHERE dismissed=0 ORDER BY year DESC, dir_name")

    # 首页要的「最近动态」：跨项目的一条时间线。动作（跑脚本、归档、登记款项）
    # 和字段改动是两张表，合起来按时间倒排，前端不用自己拼。
    feed = query(
        "SELECT a.at, a.kind, a.ref, a.project_id, p.name, p.code "
        "FROM activity a JOIN project p ON p.id=a.project_id "
        "ORDER BY a.at DESC, a.id DESC LIMIT 40")
    changes = query(
        "SELECT s.at, s.field, s.from_val, s.to_val, s.who, s.project_id, p.name, p.code "
        "FROM stage_log s JOIN project p ON p.id=s.project_id "
        "ORDER BY s.at DESC, s.id DESC LIMIT 40")

    return {
        "projects": [_row_out(r) for r in rows],
        "feed": _build_feed(feed, changes),
        # 首页顶上「今天」那一块。跟 feed 分开算：feed 是跨天的流水，
        # 这个是今天按项目聚好的汇总，两块回答的不是一个问题。
        "today": _today_block(),
        "orphans": [
            {"path": o["path"], "year": o["year"], "dirName": o["dir_name"],
             "archived": bool(o["archived"])}
            for o in orphans
        ],
        "lastScan": None if last is None else {
            "at": last["at"], "ok": bool(last["ok"]), "message": last["message"] or "",
            "scanned": int(last["scanned"] or 0), "durationMs": int(last["duration_ms"] or 0),
        },
        "meta": _meta(),
        # 定时任务健康度。跟着首页数据一起给，前端不用多发一个请求 ——
        # 没配开机自启，「服务是不是活着、今天的汇报出了没」得摆在明面上。
        "sched": scheduler_health(),
    }


# ---------------------------------------------------------------------------
# 建项目 / 改字段 / 归档
# ---------------------------------------------------------------------------

class CreateIn(BaseModel):
    name: str
    client: str = ""
    owner: str = ""
    startDate: str = ""
    planEndDate: str = ""
    contractAmount: float = 0.0
    template: str = ""


@router.post("/projects")
def api_create(body: CreateIn) -> dict[str, str]:
    try:
        pid = create_project(body.name, body.client, body.owner, body.startDate,
                             body.template, body.planEndDate, body.contractAmount)
    except (ValueError, ShareError) as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"id": pid}


class FieldIn(BaseModel):
    field: str
    value: str = ""
    who: str = ""


# 前端一律 camelCase，业务层用的是库字段名。只在这里转一次。
_FIELD_ALIASES = {
    "latestNote": "latest_note",
    "planEndDate": "plan_end_date",
    "realEndDate": "real_end_date",
    "contractAmount": "contract_amount",
    "startDate": "start_date",
}


def _one_row(pid: str) -> dict[str, Any]:
    rows = [r for r in build_rows(include_archived=True) if r["id"] == pid]
    if not rows:
        raise HTTPException(status_code=404, detail="项目不存在")
    return _row_out(rows[0])


@router.post("/projects/{pid}/field")
def api_field(pid: str, body: FieldIn) -> dict[str, Any]:
    field = _FIELD_ALIASES.get(body.field, body.field)
    try:
        update_field(pid, field, body.value, body.who)
    except (ValueError, ShareError) as e:
        raise HTTPException(status_code=400, detail=str(e))
    # 回整行：改项目名会连带改目录，currentPath 也变了，前端要能拿到真实值。
    return _one_row(pid)


@router.post("/projects/{pid}/archive")
def api_archive(pid: str, who: str = "") -> dict[str, Any]:
    try:
        archive_project(pid, who)
    except (ValueError, ShareError) as e:
        raise HTTPException(status_code=400, detail=str(e))
    return _one_row(pid)


class RemoveIn(BaseModel):
    # 让前端把项目名回传一遍，跟库里的对上才执行。纯粹是防误点：
    # 没有登录也没有权限，谁都能点，多一道手打确认便宜。
    confirmName: str = ""


@router.post("/projects/{pid}/remove")
def api_remove(pid: str, body: RemoveIn) -> dict[str, Any]:
    """从应用里移除项目。只删库里的索引，共享盘上的目录和文件一个都不动。"""
    row = query_one("SELECT name FROM project WHERE id=?", (pid,))
    if row is None:
        raise HTTPException(status_code=404, detail="项目不存在")
    if body.confirmName.strip() != (row["name"] or "").strip():
        raise HTTPException(status_code=400, detail="项目名不匹配，没有执行移除。")
    try:
        info = remove_project(pid)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"removed": True, "name": info["name"], "path": info["path"],
            "counts": info["counts"]}


@router.post("/projects/{pid}/unarchive")
def api_unarchive(pid: str, who: str = "") -> dict[str, Any]:
    try:
        unarchive_project(pid, who)
    except (ValueError, ShareError) as e:
        raise HTTPException(status_code=400, detail=str(e))
    return _one_row(pid)


# ---------------------------------------------------------------------------
# 项目详情
# ---------------------------------------------------------------------------

@router.get("/projects/{pid}")
def api_detail(pid: str, sub: str = "") -> dict[str, Any]:
    row = query_one("SELECT * FROM project WHERE id=?", (pid,))
    if row is None:
        raise HTTPException(status_code=404, detail="项目不存在")

    rows = [r for r in build_rows(include_archived=True) if r["id"] == pid]
    d = rows[0] if rows else dict(row)
    tpl = CONFIG.template(d.get("template") or "")

    listing: list[dict[str, Any]] = []
    err = ""
    if not share_available():
        err = "共享盘不可达。部署机走无线网络会偶发断开；服务会自动重试，不用重启。"
    elif d.get("current_path") and d.get("path_state") == "ok":
        try:
            listing = list_dir(safe_join(Path(d["current_path"]), sub))
        except ShareError as e:
            err = str(e)
    else:
        err = {
            "missing": "目录未找到，可能被移动或删除。下一轮扫描会重试。",
            "conflict": "发现多个相同 ID 的目录（可能有人复制了整个项目目录），请先在盘上处理。",
        }.get(d.get("path_state") or "", "目录状态异常")

    pay = payment_summary(pid)
    payments = query(
        "SELECT * FROM payment WHERE project_id=? ORDER BY date DESC, id DESC", (pid,))
    logs = query("SELECT * FROM stage_log WHERE project_id=? ORDER BY id DESC LIMIT 50", (pid,))
    acts = query("SELECT * FROM activity WHERE project_id=? ORDER BY id DESC LIMIT 30", (pid,))
    out_idx = output_index(pid)

    return {
        "project": _row_out(d),
        "entries": [{"label": e["label"], "path": e["path"]} for e in tpl.entries],
        "stages": STAGES,
        "statuses": STATUSES,
        "payTypes": PAY_TYPES,
        "payDirections": PAY_DIRECTIONS,
        "today": date.today().strftime("%Y%m%d"),
        "sub": sub,
        "error": err,
        "listing": [
            {"name": f["name"], "isDir": f["is_dir"], "size": f["size"],
             "mtime": _iso(f["mtime"]), "suffix": f["suffix"]}
            for f in listing
        ],
        "paid": pay["paid"],
        "payments": [
            {"id": p["id"], "date": p["date"], "amount": float(p["amount"]),
             "direction": p["direction"], "payType": p["pay_type"] or "", "note": p["note"] or ""}
            for p in payments
        ],
        "logs": [
            {"at": l["at"], "field": l["field"], "fromVal": l["from_val"] or "",
             "toVal": l["to_val"] or "", "who": l["who"] or ""}
            for l in logs
        ],
        # openRel：这条动态提到的文件在项目目录下的相对路径，有的话「记录」里
        # 那一行就能直接点开看。对不上（建项目、改字段这类）就是空串。
        "activities": [
            {"at": a["at"], "kind": a["kind"], "ref": a["ref"] or "",
             "openRel": out_idx.get(a["ref"] or "", "")}
            for a in acts
        ],
        # 只出项目脚本。每日汇报看的是全公司，摆在某个项目的按钮栏里会误导人。
        "scripts": list_scripts("project"),
        "runs": runs_for_project(pid),
    }


@router.post("/projects/{pid}/upload")
async def api_upload(
    pid: str,
    sub: str = Form(""),
    files: list[UploadFile] = File(default=[]),
) -> dict[str, Any]:
    """把拖进「文件」标签页的文件写到共享盘上当前浏览的那个目录里。

    这是应用唯一一处往盘上写普通文件的地方（脚本产物走另一条路）。人在工地上
    用手机或者笔记本开着页面，把照片拖进来比先映射网络驱动器再复制粘贴省事得多。

    只写不删、不覆盖、不建目录：
    - 目录得先在盘上存在。要新目录就在资源管理器里建 —— 应用替人建目录的话，
      盘上的结构就有两个来源了，而盘是唯一真相。
    - 重名不覆盖，改成「xxx 2.pdf」并排放（见 share.commit_upload）。
    - 写完就 close，不留句柄 —— 需求里明确要求应用不能把目录锁住。
    """
    row = query_one("SELECT current_path, path_state, name FROM project WHERE id=?", (pid,))
    if row is None:
        raise HTTPException(status_code=404, detail="项目不存在")
    if not share_available():
        raise HTTPException(status_code=503, detail="共享盘现在不可达，等一下再拖一次")
    if row["path_state"] != "ok" or not row["current_path"]:
        raise HTTPException(status_code=400, detail="项目目录状态异常，先在盘上处理一下")
    if not files:
        raise HTTPException(status_code=400, detail="没收到文件")
    if len(files) > MAX_UPLOAD_FILES:
        raise HTTPException(status_code=400, detail=f"一次最多 {MAX_UPLOAD_FILES} 个文件")

    try:
        target = safe_join(Path(row["current_path"]), sub)
    except ShareError as e:
        raise HTTPException(status_code=400, detail=str(e))
    if not target.is_dir():
        raise HTTPException(status_code=400, detail="这个目录在盘上找不到了，刷新一下看看")

    saved: list[str] = []
    total = 0
    for uf in files:
        try:
            name = clean_upload_name(uf.filename or "")
            tmp = upload_slot(target, name)
        except ShareError as e:
            raise HTTPException(status_code=400, detail=str(e))
        try:
            with tmp.open("wb") as fh:
                while chunk := await uf.read(1024 * 1024):
                    total += len(chunk)
                    if total > MAX_UPLOAD_BYTES:
                        raise HTTPException(
                            status_code=400,
                            detail=f"这一批总大小超过 {MAX_UPLOAD_BYTES // 1024 // 1024}MB，分几次拖")
                    fh.write(chunk)
            final = commit_upload(tmp, name)
        except HTTPException:
            # 超限：把这个半成品收掉。留着就是盘上一个隐形的 .part，
            # 人在资源管理器里看得见，但页面上看不见（被 is_garbage 滤掉了）。
            tmp.unlink(missing_ok=True)
            raise
        except (OSError, ShareError) as e:
            tmp.unlink(missing_ok=True)
            raise HTTPException(status_code=500, detail=f"写盘失败（{name}）：{e}")
        saved.append(final.name)

    # 记一条动态。传文件是「这个项目今天有人动过」的信号，跟改字段一样该出现在
    # 时间线上 —— 每日汇报读的就是这张表。一次拖 12 张照片记 12 条会把时间线冲垮，
    # 所以一批只记一条。
    ref = saved[0] if len(saved) == 1 else f"{saved[0]} 等 {len(saved)} 个文件"
    add_activity(pid, "传文件", f"{ref} → {sub or '项目根目录'}")
    return {"saved": saved, "count": len(saved)}


@router.get("/projects/{pid}/uncpath")
def api_uncpath(pid: str, rel: str = "") -> dict[str, str]:
    row = query_one("SELECT current_path FROM project WHERE id=?", (pid,))
    if row is None or not row["current_path"]:
        raise HTTPException(status_code=404, detail="项目目录不可用")
    try:
        return {"path": str(safe_join(Path(row["current_path"]), rel))}
    except ShareError as e:
        raise HTTPException(status_code=400, detail=str(e))


# ---------------------------------------------------------------------------
# 收付款
# ---------------------------------------------------------------------------

class PaymentIn(BaseModel):
    date: str
    amount: float
    direction: str
    payType: str = ""
    note: str = ""


@router.post("/projects/{pid}/payments")
def api_add_payment(pid: str, body: PaymentIn) -> dict[str, Any]:
    if body.direction not in PAY_DIRECTIONS:
        raise HTTPException(status_code=400, detail="方向非法")
    if body.amount <= 0:
        raise HTTPException(status_code=400, detail="金额应大于 0")
    d = body.date.replace("-", "").strip()
    if len(d) != 8 or not d.isdigit():
        raise HTTPException(status_code=400, detail="日期格式应为 YYYYMMDD")
    if query_one("SELECT id FROM project WHERE id=?", (pid,)) is None:
        raise HTTPException(status_code=404, detail="项目不存在")
    execute(
        "INSERT INTO payment(project_id, date, amount, direction, pay_type, note, created_at) "
        "VALUES(?,?,?,?,?,?,?)",
        (pid, d, body.amount, body.direction, body.payType, body.note,
         datetime.now().isoformat(timespec="seconds")))
    add_activity(pid, "收付款", f"{body.direction}{body.amount:,.0f}")
    return _one_row(pid)


@router.delete("/projects/{pid}/payments/{payment_id}")
def api_del_payment(pid: str, payment_id: int) -> dict[str, Any]:
    execute("DELETE FROM payment WHERE id=? AND project_id=?", (payment_id, pid))
    return _one_row(pid)


# ---------------------------------------------------------------------------
# 脚本
# ---------------------------------------------------------------------------

@router.get("/scripts")
def api_scripts() -> dict[str, Any]:
    return {"scripts": list_scripts()}


@router.post("/scripts/reload")
def api_scripts_reload() -> dict[str, Any]:
    load_scripts(force=True)
    return {"scripts": list_scripts()}


@router.post("/run/{slug}")
async def api_run_global(
    slug: str,
    payload: str = Form("{}"),
    files: list[UploadFile] = File(default=[]),
) -> dict[str, Any]:
    """跑不挂项目的脚本（scope: global，比如每日汇报）。

    单独一条路由而不是让 pid 传空串：空 pid 会先匹配到
    /projects/{pid}/run/{slug} 然后在业务层报「项目不存在」，
    错得莫名其妙。路径本身就说清楚这次没有项目。
    """
    return await api_run_script("", slug, payload, files)


@router.post("/projects/{pid}/run/{slug}")
async def api_run_script(
    pid: str,
    slug: str,
    payload: str = Form("{}"),
    files: list[UploadFile] = File(default=[]),
) -> dict[str, Any]:
    """跑脚本。表单字段走 payload（JSON 字符串），文件走 files。

    文件名带上字段名前缀（前端负责），这样一个脚本有多个 files 字段也分得开：
        transcript_files::会议转录.txt
    """
    try:
        inputs = json.loads(payload or "{}")
    except json.JSONDecodeError:
        raise HTTPException(status_code=400, detail="payload 不是合法 JSON")
    if not isinstance(inputs, dict):
        raise HTTPException(status_code=400, detail="payload 应为对象")

    if len(files) > MAX_UPLOAD_FILES:
        raise HTTPException(status_code=400, detail=f"一次最多 {MAX_UPLOAD_FILES} 个文件")

    # manifest 里 background: true 的脚本点了就返回，跑在后台线程里。
    # 在收文件之前先问一次 —— 下面的 finally 要据此决定临时目录归谁删。
    try:
        bg = get_script(slug).background
    except ScriptError as e:
        raise HTTPException(status_code=400, detail=str(e))

    tmp = Path(tempfile.mkdtemp(prefix="midplat_"))
    handed_off = False
    total = 0
    try:
        for uf in files:
            raw = uf.filename or "file"
            key, _, name = raw.partition("::")
            if not name:
                key, name = "files", raw
            # 只取文件名，扔掉任何路径成分 —— 浏览器一般不带，但不能指望
            name = Path(name.replace("\\", "/")).name or "file"
            dest_dir = tmp / key
            dest_dir.mkdir(parents=True, exist_ok=True)
            dest = dest_dir / name
            n = 0
            with dest.open("wb") as fh:
                while chunk := await uf.read(1024 * 1024):
                    n += len(chunk)
                    total += len(chunk)
                    if total > MAX_UPLOAD_BYTES:
                        raise HTTPException(
                            status_code=400,
                            detail=f"上传总大小超过 {MAX_UPLOAD_BYTES // 1024 // 1024}MB")
                    fh.write(chunk)
            inputs.setdefault(key, [])
            if isinstance(inputs[key], list):
                inputs[key].append(str(dest))

        try:
            if bg:
                # 临时目录交给后台线程，它跑完自己删 —— 这儿删了脚本就读不到
                # 拖进来的文件。
                res = start_script(slug, pid, inputs, upload_dir=tmp, cleanup=tmp)
                handed_off = True
                return res
            return run_script(slug, pid, inputs, upload_dir=tmp)
        except ScriptError as e:
            raise HTTPException(status_code=400, detail=str(e))
    finally:
        # 临时文件用完就删。要留下来的东西脚本自己拷到共享盘了。
        if not handed_off:
            shutil.rmtree(tmp, ignore_errors=True)


@router.get("/runs/{run_id}")
def api_run_detail(run_id: int) -> dict[str, Any]:
    try:
        return run_detail(run_id)
    except ScriptError as e:
        raise HTTPException(status_code=404, detail=str(e))


# ---------------------------------------------------------------------------
# 定时任务
# ---------------------------------------------------------------------------

class ScheduleIn(BaseModel):
    script: str
    atTime: str                      # HH:MM，部署机本地时间
    days: list[int] = []             # 空 = 每天；1=周一 … 7=周日
    projectId: str = ""              # 全局脚本留空
    inputs: dict[str, Any] = {}
    enabled: bool = True


class SchedulePatchIn(BaseModel):
    atTime: str | None = None
    days: list[int] | None = None
    inputs: dict[str, Any] | None = None
    enabled: bool | None = None


@router.get("/schedules")
def api_schedules() -> dict[str, Any]:
    return {"schedules": list_schedules()}


@router.post("/schedules")
def api_schedule_create(body: ScheduleIn) -> dict[str, Any]:
    try:
        sid = create_schedule(body.script, body.atTime, body.days,
                              body.projectId, body.inputs, body.enabled)
    except (ValueError, ScriptError) as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"id": sid, "schedules": list_schedules()}


@router.patch("/schedules/{sid}")
def api_schedule_update(sid: int, body: SchedulePatchIn) -> dict[str, Any]:
    try:
        update_schedule(sid, body.atTime, body.days, body.inputs, body.enabled)
    except ScheduleMissing as e:
        raise HTTPException(status_code=404, detail=str(e))
    except (ValueError, ScriptError) as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"schedules": list_schedules()}


@router.delete("/schedules/{sid}")
def api_schedule_delete(sid: int) -> dict[str, Any]:
    try:
        delete_schedule(sid)
    except ScheduleMissing as e:
        raise HTTPException(status_code=404, detail=str(e))
    return {"schedules": list_schedules()}


@router.post("/schedules/{sid}/run")
def api_schedule_run(sid: int) -> dict[str, Any]:
    """立刻试跑一次。同步等结果 —— 人点了就是想看这次到底成不成。"""
    try:
        res = run_now(sid)
    except ScheduleMissing as e:
        raise HTTPException(status_code=404, detail=str(e))
    if not res.get("ok"):
        raise HTTPException(status_code=400, detail=res.get("error") or "试跑失败")
    return {**res, "schedules": list_schedules()}


# ---------------------------------------------------------------------------
# 设置
# ---------------------------------------------------------------------------

@router.get("/settings")
def api_settings() -> dict[str, Any]:
    return {
        "projectRoot": CONFIG.project_root,
        "archiveDirFormat": CONFIG.archive_dir_format,
        "ignoreTopDirs": CONFIG.ignore_top_dirs,
        "scanIntervalSec": CONFIG.scan_interval,
        "staleWarnDays": CONFIG.stale_warn_days,
        "orphanMinYear": CONFIG.orphan_min_year,
        "codeWidth": CONFIG.code_width,
        "dbPath": CONFIG.db_path,
        "shareOk": share_available(),
        "templates": [
            {
                "name": t.name,
                "source": t.source,
                "dirs": t.dirs,
                "markerDir": t.marker_dir,
                "entries": [{"label": e["label"], "path": e["path"]} for e in t.entries],
                "deliveryDir": t.delivery_dir,
                "dailyReportDir": t.daily_report_dir,
                "meetingMinutesDir": t.meeting_minutes_dir,
                # 用了这套模板的项目数：改模板前让人知道影响面
                "usedBy": int(query_one(
                    "SELECT COUNT(*) c FROM project WHERE template=?", (t.name,))["c"]),
            }
            for t in CONFIG.templates.values()
        ],
        "scripts": [
            {"slug": s.slug, "name": s.name, "description": s.description,
             "dir": str(s.dir), "fields": len(s.fields),
             "outputDirKey": s.output_root_dir if s.is_global else s.output_dir_key,
             "writesNote": s.writes_note, "scope": s.scope,
             # 配定时任务时要按 manifest 生成表单，所以字段定义也带上
             "fieldDefs": [f.to_json() for f in s.fields]}
            for s in sorted(load_scripts().values(), key=lambda x: (x.order, x.name))
        ],
        "schedules": list_schedules(),
    }


class SettingsIn(BaseModel):
    scanIntervalSec: int | None = None
    staleWarnDays: int | None = None
    orphanMinYear: int | None = None


@router.post("/settings")
def api_save_settings(body: SettingsIn) -> dict[str, Any]:
    changes: dict[str, Any] = {}
    if body.scanIntervalSec is not None:
        if not 30 <= body.scanIntervalSec <= 86400:
            raise HTTPException(status_code=400, detail="扫描间隔应在 30–86400 秒之间")
        changes["scan_interval"] = body.scanIntervalSec
    if body.staleWarnDays is not None:
        if not 1 <= body.staleWarnDays <= 365:
            raise HTTPException(status_code=400, detail="超时天数应在 1–365 之间")
        changes["stale_warn_days"] = body.staleWarnDays
    if body.orphanMinYear is not None:
        if not 2000 <= body.orphanMinYear <= 2999:
            raise HTTPException(status_code=400, detail="年份不合法")
        changes["orphan_min_year"] = body.orphanMinYear

    if changes:
        save_settings(changes)
        reload_config()
    return api_settings()


class EntryIn(BaseModel):
    label: str
    path: str


class TemplateIn(BaseModel):
    name: str
    dirs: list[str]
    markerDir: str = ""
    entries: list[EntryIn] = []
    deliveryDir: str = ""
    dailyReportDir: str = ""
    meetingMinutesDir: str = ""


@router.put("/settings/templates/{name}")
def api_save_template(name: str, body: TemplateIn) -> dict[str, Any]:
    """保存目录模板。

    只影响以后新建的项目 —— 已经建好的目录一个都不动。改坏了也不会伤到盘上现有内容。
    """
    old = CONFIG.templates.get(name)
    if old is None:
        raise HTTPException(status_code=404, detail="模板不存在")

    dirs = [d.strip().strip("/").replace("\\", "/") for d in body.dirs]
    dirs = [d for d in dirs if d]
    if not dirs:
        raise HTTPException(status_code=400, detail="目录模板不能为空")
    for d in dirs:
        if ".." in d.split("/"):
            raise HTTPException(status_code=400, detail=f"目录名不合法：{d}")
    if len(set(dirs)) != len(dirs):
        raise HTTPException(status_code=400, detail="有重复的目录")

    # 入口指向的目录必须真在模板里，否则点进去是个空路径 —— 这是最容易配错的地方
    known = set(dirs)
    for e in body.entries:
        p = e.path.strip().strip("/").replace("\\", "/")
        if p and p not in known and not any(k.startswith(p + "/") for k in known):
            raise HTTPException(status_code=400, detail=f"入口「{e.label}」指向的目录不在模板里：{p}")

    marker = body.markerDir.strip().strip("/").replace("\\", "/")
    if marker and marker not in known:
        raise HTTPException(status_code=400, detail="标记文件目录不在模板里")

    tpl = TemplateDef(
        name=body.name.strip() or name,
        dirs=dirs,
        marker_dir=marker,
        entries=[{"label": e.label.strip(), "path": e.path.strip().strip("/").replace("\\", "/")}
                 for e in body.entries if e.label.strip()],
        delivery_dir=body.deliveryDir.strip().strip("/").replace("\\", "/"),
        daily_report_dir=body.dailyReportDir.strip().strip("/").replace("\\", "/"),
        meeting_minutes_dir=body.meetingMinutesDir.strip().strip("/").replace("\\", "/"),
        source=old.source,
    )
    try:
        tpl.save()
    except OSError as e:
        raise HTTPException(status_code=500, detail=f"写入模板文件失败：{e}")
    reload_config()
    return api_settings()


@router.post("/settings/reload")
def api_reload() -> dict[str, Any]:
    """重新读配置和模板。人直接改了 YAML 文件时用这个，不必重启服务。"""
    reload_config()
    load_scripts(force=True)
    return api_settings()


# ---------------------------------------------------------------------------
# 扫描 / 未登记目录
# ---------------------------------------------------------------------------

@router.post("/scan")
def api_scan() -> dict[str, Any]:
    return scan_once()


class OrphanIn(BaseModel):
    path: str
    client: str = ""
    owner: str = ""


@router.post("/orphans/adopt")
def api_adopt(body: OrphanIn) -> dict[str, str]:
    try:
        pid = adopt_orphan_dir(body.path, body.client, body.owner)
    except (ValueError, ShareError) as e:
        raise HTTPException(status_code=400, detail=str(e))
    return {"id": pid}


@router.post("/orphans/dismiss")
def api_dismiss(body: OrphanIn) -> dict[str, int]:
    cur = execute("UPDATE orphan_dir SET dismissed=1 WHERE path=?", (body.path,))
    return {"updated": cur.rowcount}
