"""业务层：建项目、改字段、归档、组装主表行。"""
from __future__ import annotations

import uuid
from datetime import date, datetime
from pathlib import Path
from threading import Lock
from typing import Any

from .config import CONFIG
from .constants import STAGES, STATUS_NORMAL, STATUS_NOT_STARTED, STATUSES
from .db import execute, query, query_one
from .share import (
    ShareError,
    create_project_tree,
    dir_mtime,
    format_dir_name,
    latest_delivery,
    move_from_archive,
    move_to_archive,
    next_code,
    parse_dir_name,
    rename_project_dir,
    share_available,
    write_marker,
)


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _today() -> str:
    return date.today().strftime("%Y%m%d")


def _money(v: float) -> str:
    """金额写进改动记录时的样子。整数就不带小数点，186000 而不是 186000.0。"""
    return str(int(v)) if float(v).is_integer() else f"{float(v):.2f}"


def log_change(pid: str, field: str, from_val: str, to_val: str, who: str = "") -> None:
    """记一条字段改动。值没变就不记 —— 点了一下当前阶段、编辑框里没改就回车，
    都不该在时间线上留一条「A → A」，那会把真正的改动冲掉。"""
    if (from_val or "").strip() == (to_val or "").strip():
        return
    execute(
        "INSERT INTO stage_log(project_id, field, from_val, to_val, who, at) VALUES(?,?,?,?,?,?)",
        (pid, field, from_val, to_val, who, _now()),
    )


def add_activity(pid: str, kind: str, ref: str = "") -> None:
    execute(
        "INSERT INTO activity(project_id, kind, ref, at) VALUES(?,?,?,?)",
        (pid, kind, ref, _now()),
    )


# ---------------------------------------------------------------------------
# 建项目
# ---------------------------------------------------------------------------

# 取号锁，按年份分。5-6 人公司同时建项目概率不高，但撞了就是两个项目共用一个
# 编号加一个目录名冲突，代价比一把锁大得多。
_CODE_LOCKS: dict[int, Lock] = {}


def create_project(
    name: str,
    client: str,
    owner: str,
    start_date: str,
    template_name: str = "",
    plan_end_date: str = "",
    contract_amount: float = 0.0,
) -> str:
    """建项目：取号 → 建目录树 → 写 project.json → 落库。

    取号在建目录前再查一遍盘，两个人同时建也不会撞号。
    """
    name = (name or "").strip()
    if not name:
        raise ValueError("项目名不能为空")
    if "\\" in name or "/" in name:
        # 项目名要拿去做目录名，带路径分隔符会建出意料之外的层级
        raise ValueError("项目名不能包含 \\ 或 /")
    start_date = (start_date or "").strip()
    if len(start_date) != 8 or not start_date.isdigit():
        raise ValueError("启动日期格式应为 YYYYMMDD")

    tpl = CONFIG.template(template_name)

    # 目录建在哪一年，用的是「现在」这一年。
    #
    # 需求说年份跟项目开始时间走 —— 对存量项目成立（2025 年开始的就一直在 2025）。
    # 但启动日期允许填未来（盘上有 20260901、20260902 这种还没开始的项目），
    # 拿未来日期决定目录归属会把项目建到明年的目录里去，人在盘上就找不着了。
    # 目录一旦建好，扫描认的是 UUID，跨年也不会挪动 —— 需求要的「不跟当前时间走」
    # 由此保证。
    year = date.today().year

    lock = _CODE_LOCKS.setdefault(year, Lock())
    with lock:
        code = next_code(year)
        dir_name = format_dir_name(code, start_date, name)
        project_dir = create_project_tree(year, dir_name, tpl)

    pid = str(uuid.uuid4())
    marker = {
        "id": pid,
        "name": name,
        "code": code,
        "year": year,
        "template": tpl.name,
        "created_at": _now(),
        "_note": "本文件是项目在管理系统中的身份标记，请勿删除或修改 id。",
    }
    # 标记文件写不进去，这个项目就没有身份，等于没建成 —— 让异常往上走。
    write_marker(project_dir, tpl, marker)

    status = STATUS_NOT_STARTED if start_date > _today() else STATUS_NORMAL
    execute(
        "INSERT INTO project(id, code, year, name, client, owner, template, stage, status, "
        "start_date, plan_end_date, contract_amount, current_path, path_ok_at, path_state, "
        "archived, created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,'ok',0,?)",
        (pid, code, year, name, client.strip(), owner.strip(), tpl.name, STAGES[0], status,
         start_date, plan_end_date.strip(), contract_amount, str(project_dir), _now(), _now()),
    )
    add_activity(pid, "建项目", dir_name)
    return pid


# ---------------------------------------------------------------------------
# 改字段
# ---------------------------------------------------------------------------

EDITABLE_TEXT = {"client", "owner", "plan_end_date", "real_end_date", "latest_note"}


def update_field(pid: str, field: str, value: str, who: str = "") -> None:
    """改一个字段。归档的项目照样能改 —— 需求确认过。"""
    row = query_one("SELECT * FROM project WHERE id=?", (pid,))
    if row is None:
        raise ValueError("项目不存在")

    if field == "stage":
        if value not in STAGES:
            raise ValueError("阶段取值非法")
    elif field == "status":
        if value not in STATUSES:
            raise ValueError("状态取值非法")
    elif field == "contract_amount":
        try:
            amount = float(value or 0)
        except ValueError:
            raise ValueError("金额格式错误")
        if amount < 0:
            raise ValueError("金额不能为负")
        execute("UPDATE project SET contract_amount=? WHERE id=?", (amount, pid))
        # 两边都过一遍 float 再比，否则 "186000" 和 "186000.0" 会被当成改动
        old_amount = float(row["contract_amount"] or 0)
        log_change(pid, field, _money(old_amount), _money(amount), who)
        return
    elif field == "start_date":
        value = (value or "").strip()
        if len(value) != 8 or not value.isdigit():
            raise ValueError("启动日期格式应为 YYYYMMDD")
        # 启动日期在目录名里，改了要同步改目录，否则盘上和表里就开始不一致
        if row["current_path"] and row["path_state"] == "ok":
            new_dir = format_dir_name(int(row["code"]), value, row["name"])
            new_path = rename_project_dir(Path(row["current_path"]), new_dir)
            execute("UPDATE project SET start_date=?, current_path=? WHERE id=?",
                    (value, str(new_path), pid))
        else:
            execute("UPDATE project SET start_date=? WHERE id=?", (value, pid))
        log_change(pid, field, row["start_date"] or "", value, who)
        return
    elif field == "name":
        value = (value or "").strip()
        if not value:
            raise ValueError("项目名不能为空")
        if "\\" in value or "/" in value:
            raise ValueError("项目名不能包含 \\ 或 /")
        # 项目名改了，盘上的目录名也要跟着改，否则两边就开始不一致。
        if row["current_path"] and row["path_state"] == "ok":
            new_dir = format_dir_name(int(row["code"]), row["start_date"] or "", value)
            new_path = rename_project_dir(Path(row["current_path"]), new_dir)
            execute("UPDATE project SET name=?, current_path=? WHERE id=?",
                    (value, str(new_path), pid))
        else:
            execute("UPDATE project SET name=? WHERE id=?", (value, pid))
        log_change(pid, field, row["name"], value, who)
        return
    elif field not in EDITABLE_TEXT:
        raise ValueError(f"字段不可编辑：{field}")

    execute(f"UPDATE project SET {field}=? WHERE id=?", (value, pid))
    log_change(pid, field, str(row[field] or ""), value, who)


def adopt_orphan_dir(path: str, client: str = "", owner: str = "") -> str:
    """把盘上已存在的目录纳入管理：只写 project.json 和库记录，不动目录结构。"""
    o = query_one("SELECT * FROM orphan_dir WHERE path=?", (path,))
    if o is None:
        raise ValueError("记录不存在")
    pdir = Path(path)
    if not pdir.is_dir():
        raise ValueError("目录已不存在")

    code, start_date, name = parse_dir_name(pdir.name)
    year = int(o["year"] or date.today().year)
    tpl = CONFIG.template("")
    pid = str(uuid.uuid4())
    if code is None:
        # 没有编号的历史目录（如 2027/欧杰科技20周年庆）：发一个号，但不改目录名。
        code = next_code(year)

    write_marker(pdir, tpl, {
        "id": pid, "name": name, "code": code, "year": year, "template": tpl.name,
        "created_at": _now(),
        "_note": "本文件是项目在管理系统中的身份标记，请勿删除或修改 id。",
    })

    archived = bool(o["archived"])
    execute(
        "INSERT INTO project(id, code, year, name, client, owner, template, stage, status, "
        "start_date, current_path, path_ok_at, path_state, archived, created_at) "
        "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,'ok',?,?)",
        (pid, code, year, name, client.strip(), owner.strip(), tpl.name,
         STAGES[-1] if archived else STAGES[0], STATUS_NORMAL, start_date or "",
         str(pdir), _now(), 1 if archived else 0, _now()),
    )
    execute("DELETE FROM orphan_dir WHERE path=?", (path,))
    add_activity(pid, "纳入管理", pdir.name)
    return pid


def archive_project(pid: str, who: str = "") -> Path:
    """归档：人手动点，移目录到 <建目录年> 已完成项目\\ 并打标记。

    归档只是个标记 + 挪目录，不改阶段 —— 阶段是「项目做到哪了」，
    归档是「这事收尾了」，两件事。
    """
    row = query_one("SELECT * FROM project WHERE id=?", (pid,))
    if row is None:
        raise ValueError("项目不存在")
    if int(row["archived"] or 0):
        raise ValueError("该项目已归档")
    if row["path_state"] != "ok" or not row["current_path"]:
        raise ValueError("目录状态异常，无法归档。请先处理目录问题。")

    new_path = move_to_archive(Path(row["current_path"]), int(row["year"]))
    execute(
        "UPDATE project SET archived=1, current_path=?, path_ok_at=?, real_end_date=? WHERE id=?",
        (str(new_path), _now(), row["real_end_date"] or _today(), pid),
    )
    log_change(pid, "archived", "0", "1", who)
    add_activity(pid, "归档", new_path.name)
    return new_path


def remove_project(pid: str) -> dict[str, Any]:
    """把项目从应用里移除：只删库里的索引和记录，共享盘上一个文件都不动。

    盘是唯一真相，应用只是它的索引，所以「移除」的语义就是撤掉索引 ——
    目录、文件、款项对应的合同扫描件，全都还在盘上原地。

    要处理两件容易反咬一口的事：
    1. 目录里的 project.json 还在的话，下一轮扫描会发现「有标记但库里没有」，
       把它当未登记目录重新推回提示列表（见 scanner 里的同名分支）。人刚把它
       移除掉，马上又被催着纳入，很怪 —— 所以顺手标成「不管它」。
    2. 标记文件本身不删。删了就等于改盘上的内容，而且万一是误操作，
       重新纳入时靠这个 id 才能把老记录对上。
    """
    row = query_one("SELECT * FROM project WHERE id=?", (pid,))
    if row is None:
        raise ValueError("项目不存在")

    path = row["current_path"] or ""
    counts = {
        t: int(query_one(f"SELECT COUNT(*) AS n FROM {t} WHERE project_id=?", (pid,))["n"])
        for t in ("payment", "script_run", "stage_log", "activity")
    }

    for t in ("payment", "script_run", "stage_log", "activity"):
        execute(f"DELETE FROM {t} WHERE project_id=?", (pid,))
    execute("DELETE FROM project WHERE id=?", (pid,))

    # 目录还在盘上就别再催人纳入了。dismissed 是「不管它」，人想找回来
    # 可以在未登记列表里重新纳入 —— 前提是先把它从忽略里放出来。
    if path:
        execute(
            "INSERT OR REPLACE INTO orphan_dir(path, year, dir_name, archived, dismissed, found_at) "
            "VALUES(?,?,?,?,1,?)",
            (path, int(row["year"] or 0), Path(path).name,
             1 if int(row["archived"] or 0) else 0, _now()),
        )

    return {"name": row["name"] or "", "path": path, "counts": counts}


def unarchive_project(pid: str, who: str = "") -> Path:
    """取消归档：目录挪回 <年>\\。人点错了要能退回来。"""
    row = query_one("SELECT * FROM project WHERE id=?", (pid,))
    if row is None:
        raise ValueError("项目不存在")
    if not int(row["archived"] or 0):
        raise ValueError("该项目未归档")
    if row["path_state"] != "ok" or not row["current_path"]:
        raise ValueError("目录状态异常，无法取消归档。")

    new_path = move_from_archive(Path(row["current_path"]), int(row["year"]))
    execute("UPDATE project SET archived=0, current_path=?, path_ok_at=? WHERE id=?",
            (str(new_path), _now(), pid))
    log_change(pid, "archived", "1", "0", who)
    add_activity(pid, "取消归档", new_path.name)
    return new_path


# ---------------------------------------------------------------------------
# 主表
# ---------------------------------------------------------------------------

def payment_summary(pid: str) -> dict[str, float]:
    rows = query("SELECT direction, amount FROM payment WHERE project_id=?", (pid,))
    received = sum(float(r["amount"]) for r in rows if r["direction"] == "收")
    paid = sum(float(r["amount"]) for r in rows if r["direction"] == "付")
    return {"received": received, "paid": paid}


def _stale(days: int | None, status: str, start_date: str) -> bool:
    """是否超时变黄。

    启动日期还没到的项目不参与 —— 它根本没到时候，标黄是误报。
    """
    if status == STATUS_NOT_STARTED:
        return False
    if start_date and start_date > _today():
        return False
    if days is None:
        return False
    return days >= CONFIG.stale_warn_days


def build_rows(include_archived: bool = False, keyword: str = "") -> list[dict[str, Any]]:
    sql = "SELECT * FROM project"
    where: list[str] = []
    params: list[Any] = []
    if not include_archived:
        where.append("archived=0")
    if keyword:
        where.append("(name LIKE ? OR client LIKE ? OR owner LIKE ? OR CAST(code AS TEXT) LIKE ?)")
        kw = f"%{keyword}%"
        params += [kw, kw, kw, kw]
    if where:
        sql += " WHERE " + " AND ".join(where)
    # 卡片区按启动日期倒序（需求：按日期排）。日期为空的排最后。
    sql += " ORDER BY (start_date='') ASC, start_date DESC, year DESC, code DESC"

    today = date.today()
    # 盘不可达时一次都不要碰路径：换网段的情况下每个 stat() 都会挂住，
    # 二十几个项目就能让接口彻底转圈。此时降级 —— 只出库里的数据，
    # 交付日期/最近动态留空，页面显示「共享盘不可达」。
    share_ok = share_available()
    rows: list[dict[str, Any]] = []
    for r in query(sql, params):
        d = dict(r)
        tpl = CONFIG.template(d.get("template") or "")
        pdir = (Path(d["current_path"])
                if share_ok and d["current_path"] and d["path_state"] == "ok" else None)

        delivery_date, delivery_name = (None, None)
        last_dt: datetime | None = None
        src = ""
        if pdir is not None:
            delivery_date, delivery_name = latest_delivery(pdir, tpl)
            last_dt = dir_mtime(pdir)
            if last_dt is not None:
                src = "盘"

        # 「最近动态」= 盘上目录改动时间 和 应用内动作 取最新（已确认）
        act = query_one(
            "SELECT kind, ref, at FROM activity WHERE project_id=? ORDER BY at DESC LIMIT 1",
            (d["id"],))
        if act:
            try:
                adt = datetime.fromisoformat(act["at"])
                if last_dt is None or adt > last_dt:
                    last_dt, src = adt, "应用"
            except ValueError:
                pass

        stale_days = (today - last_dt.date()).days if last_dt else None

        pay = payment_summary(d["id"])
        d["received"] = pay["received"]
        d["paid"] = pay["paid"]
        d["unreceived"] = float(d["contract_amount"] or 0) - pay["received"]
        d["delivery_date"] = delivery_date
        d["delivery_name"] = delivery_name
        d["last_active"] = last_dt
        d["last_active_src"] = src
        d["stale_days"] = stale_days
        d["stale"] = _stale(stale_days, d["status"] or "", d["start_date"] or "")
        d["last_activity_kind"] = act["kind"] if act else ""
        d["entries"] = tpl.entries
        rows.append(d)
    return rows
