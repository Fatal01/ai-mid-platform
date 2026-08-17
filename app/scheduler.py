"""定时任务。到点了后台线程自己把脚本跑一遍。

刻意不用 cron 表达式，也不引 APScheduler：五六个人的公司要的是「工作日下班前
出一份汇报」，一个时间点 + 几个星期几就够了。cron 那五个字段没人会填对，填错
了还很难看出来 —— 界面上摆一个时间选择器和七个复选框，谁都不会错。

怎么保证不重不漏：
  - 每 30 秒醒一次，看有没有任务「今天该跑但还没跑」。
  - 判据是 last_fire（上次触发的日期）≠ 今天 且 现在已过设定时间。
    所以服务半夜重启、机器睡过去、循环多跑一轮，都只会跑一次。
  - 错过了也补：设的 18:10，机器 19:00 才开机，开机后照样出这份汇报 ——
    宁可晚一小时拿到，也不要今天整个没有。超过 catch-up 窗口就不补了，
    否则请假一周回来会被补出七份汇报。
"""
from __future__ import annotations

import json
import logging
import threading
from datetime import date, datetime, timedelta
from typing import Any

from .db import execute, query, query_one
from .scripts_engine import ScriptError, get_script, load_scripts, run_script

log = logging.getLogger("scheduler")

class ScheduleMissing(ValueError):
    """任务 id 不存在。单独一个类型，好让接口层回 404 而不是 400 ——
    「配置写错了」和「这条任务没了」对前端是两回事。"""


TICK = 30                # 醒一次的间隔（秒）
CATCH_UP_MINUTES = 240   # 错过多久之内还补跑。4 小时：晚上配的白天开机还能拿到

_stop = threading.Event()
_run_lock = threading.Lock()   # 同一时刻只跑一个定时任务，别让几个脚本抢盘

# 给首页健康度用的。都是进程内状态，重启就归零 —— 本来就是要看「这次起来之后」。
_thread: threading.Thread | None = None
_started_at: datetime | None = None
_last_tick: datetime | None = None


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def parse_time(s: str) -> tuple[int, int]:
    """'18:10' → (18, 10)。格式不对就抛 ValueError，由调用方转成人话。"""
    parts = str(s or "").strip().split(":")
    if len(parts) != 2:
        raise ValueError("时间格式应为 HH:MM，例如 18:10")
    h, m = int(parts[0]), int(parts[1])
    if not (0 <= h <= 23 and 0 <= m <= 59):
        raise ValueError("时间超出范围")
    return h, m


def parse_days(s: str) -> list[int]:
    """'1,2,3,4,5' → [1,2,3,4,5]（1=周一，7=周日）。空 = 每天。"""
    out: list[int] = []
    for part in str(s or "").split(","):
        part = part.strip()
        if not part:
            continue
        n = int(part)
        if not 1 <= n <= 7:
            raise ValueError("星期取值应在 1–7 之间（1 = 周一）")
        if n not in out:
            out.append(n)
    return sorted(out)


def _row_out(r: Any) -> dict[str, Any]:
    """一条定时任务的对外形态。camelCase 在这儿转一次，跟 api 层的约定一致。"""
    try:
        inputs = json.loads(r["inputs"] or "{}")
    except json.JSONDecodeError:
        inputs = {}
    names = {s.slug: s.name for s in load_scripts().values()}
    pname = ""
    if r["project_id"]:
        p = query_one("SELECT name, code FROM project WHERE id=?", (r["project_id"],))
        # 项目被移除了，任务还留着 —— 说清楚，而不是显示一个空名字
        pname = (f"{int(p['code'] or 0):02d} {p['name']}" if p else "（项目已从应用移除）")
    return {
        "id": int(r["id"]),
        "script": r["script"],
        "scriptName": names.get(r["script"], r["script"]),
        "scriptMissing": r["script"] not in names,
        "projectId": r["project_id"] or "",
        "projectName": pname,
        "atTime": r["at_time"],
        "days": parse_days(r["days"] or ""),
        "inputs": inputs,
        "enabled": bool(r["enabled"]),
        "lastFire": r["last_fire"] or "",
        "lastRunId": r["last_run_id"],
        "lastState": r["last_state"] or "",
        "lastMsg": r["last_msg"] or "",
        "nextFire": _next_fire_text(r),
        "createdAt": r["created_at"],
    }


def _next_fire_text(r: Any) -> str:
    """下次什么时候跑，说人话。界面上光看「18:10」不知道是今天还是明天。"""
    if not int(r["enabled"] or 0):
        return "已停用"
    try:
        h, m = parse_time(r["at_time"])
        days = parse_days(r["days"] or "")
    except ValueError:
        return "配置有误"
    now = datetime.now()
    for i in range(0, 8):
        d = (now + timedelta(days=i)).date()
        if days and d.isoweekday() not in days:
            continue
        when = datetime.combine(d, datetime.min.time()).replace(hour=h, minute=m)
        if when <= now:
            continue
        if (r["last_fire"] or "") == d.isoformat():
            continue
        label = "今天" if i == 0 else ("明天" if i == 1 else f"{d.month}月{d.day}日")
        return f"{label} {h:02d}:{m:02d}"
    return "—"


# ---------------------------------------------------------------------------
# 增删改查
# ---------------------------------------------------------------------------

def list_schedules() -> list[dict[str, Any]]:
    return [_row_out(r) for r in query(
        "SELECT * FROM schedule ORDER BY at_time, id")]


def _check_inputs(sd: Any, inputs: dict[str, Any]) -> None:
    """存之前先看这套输入够不够跑。

    定时任务是没人看着的：缺字段的话，脚本每天到点失败一次，人只有翻设置页
    才发现。所以宁可在「保存」的时候就说清楚，别留到半夜。

    日期类不算缺 —— 跑的时候由 _date_keys 自动填当天（见 fire）。
    文件类也不算，定时任务本来就没法上传附件；真需要附件的脚本会自己报错。
    """
    missing = [f.label or f.key for f in sd.fields
               if f.required and f.type not in ("date", "files")
               and not str(inputs.get(f.key) or "").strip()]
    if missing:
        raise ValueError(
            f"「{sd.name}」还缺这些内容，定时任务跑不起来：{'、'.join(missing)}。"
            "这类要人写的脚本不适合做定时任务。")


def create_schedule(script: str, at_time: str, days: list[int],
                    project_id: str = "", inputs: dict[str, Any] | None = None,
                    enabled: bool = True) -> int:
    sd = get_script(script)              # 脚本不存在直接抛 ScriptError
    h, m = parse_time(at_time)
    ds = parse_days(",".join(str(d) for d in (days or [])))

    if sd.is_global:
        # 全局脚本不该绑项目，绑了产物会跑到那个项目里去
        project_id = ""
    elif not project_id:
        raise ValueError(f"「{sd.name}」是项目脚本，定时任务必须指定项目")
    elif query_one("SELECT id FROM project WHERE id=?", (project_id,)) is None:
        raise ValueError("项目不存在")

    _check_inputs(sd, inputs or {})

    cur = execute(
        "INSERT INTO schedule(script, project_id, at_time, days, inputs, enabled, created_at) "
        "VALUES(?,?,?,?,?,?,?)",
        (script, project_id, f"{h:02d}:{m:02d}", ",".join(str(d) for d in ds),
         json.dumps(inputs or {}, ensure_ascii=False), 1 if enabled else 0, _now()))
    return int(cur.lastrowid or 0)


def update_schedule(sid: int, at_time: str | None = None, days: list[int] | None = None,
                    inputs: dict[str, Any] | None = None,
                    enabled: bool | None = None) -> dict[str, Any]:
    row = query_one("SELECT * FROM schedule WHERE id=?", (sid,))
    if row is None:
        raise ScheduleMissing("定时任务不存在")

    sets: list[str] = []
    params: list[Any] = []
    if at_time is not None:
        h, m = parse_time(at_time)
        hhmm = f"{h:02d}:{m:02d}"
        sets.append("at_time=?")
        params.append(hhmm)
        # 时间真的变了才把今天的触发标记清掉 —— 本来设 09:00 已经跑过，改成 18:00
        # 是想今天下班前再来一份，不清掉的话要等到明天。
        #
        # 「真的变了」这个判断是必要的：界面上改星期、改输入项也会把 at_time 一起
        # 提交回来（表单是整份提交的）。无条件清的话，18:30 去把周六勾上，今天
        # 18:10 那份汇报的触发标记就没了，循环下一轮看见「今天该跑还没跑」，
        # 又出一份一模一样的。
        if hhmm != (row["at_time"] or ""):
            sets.append("last_fire=''")
    if days is not None:
        sets.append("days=?")
        params.append(",".join(str(d) for d in parse_days(",".join(str(d) for d in days))))
    if inputs is not None:
        # 改输入也要过一遍必填检查，否则能把一条好任务改成每天失败。
        # 脚本文件夹被删掉的老任务就跳过检查 —— 界面上已经标了「脚本已删除」，
        # 这时候还拦着人改时间或停用它，反而没法收拾。
        sd = load_scripts().get(row["script"])
        if sd is not None:
            _check_inputs(sd, inputs)
        sets.append("inputs=?")
        params.append(json.dumps(inputs, ensure_ascii=False))
    if enabled is not None:
        sets.append("enabled=?")
        params.append(1 if enabled else 0)

    if sets:
        params.append(sid)
        execute(f"UPDATE schedule SET {', '.join(sets)} WHERE id=?", params)
    return _row_out(query_one("SELECT * FROM schedule WHERE id=?", (sid,)))


def delete_schedule(sid: int) -> None:
    if query_one("SELECT id FROM schedule WHERE id=?", (sid,)) is None:
        raise ScheduleMissing("定时任务不存在")
    execute("DELETE FROM schedule WHERE id=?", (sid,))


# ---------------------------------------------------------------------------
# 触发
# ---------------------------------------------------------------------------

def _due(row: Any, now: datetime) -> bool:
    """这条任务现在该不该跑。"""
    if not int(row["enabled"] or 0):
        return False
    try:
        h, m = parse_time(row["at_time"])
        days = parse_days(row["days"] or "")
    except ValueError:
        return False

    today = now.date()
    if days and today.isoweekday() not in days:
        return False
    if (row["last_fire"] or "") == today.isoformat():
        return False        # 今天已经跑过了

    when = datetime.combine(today, datetime.min.time()).replace(hour=h, minute=m)
    if now < when:
        return False        # 还没到点
    # 错过太久就不补了。否则请假一周回来，开机瞬间被补出七份汇报。
    return (now - when) <= timedelta(minutes=CATCH_UP_MINUTES)


def _mark(sid: int, fire_date: str, state: str, msg: str, run_id: int | None) -> None:
    execute(
        "UPDATE schedule SET last_fire=?, last_state=?, last_msg=?, last_run_id=? WHERE id=?",
        (fire_date, state, msg[:400], run_id, sid))


def _date_keys(slug: str) -> list[str]:
    """这个脚本里哪些输入项是日期。脚本不存在就当没有，交给 run_script 去报错。"""
    sd = load_scripts().get(slug)
    if sd is None:
        return []
    return [f.key for f in sd.fields if f.type == "date"]


def fire(row: Any) -> dict[str, Any]:
    """跑一条定时任务。异常一律吞掉记进库 —— 一条任务失败不该让循环停掉，
    人在设置页上能看到「上次：失败，原因…」。"""
    sid = int(row["id"])
    today = date.today().isoformat()
    try:
        inputs = json.loads(row["inputs"] or "{}")
    except json.JSONDecodeError:
        inputs = {}
    if not isinstance(inputs, dict):
        inputs = {}

    # 日期类输入一律填成今天。
    #
    # 定时任务存的是「每天跑」，存死一个日期会天天出同一天的汇报，所以设置页
    # 干脆不让人填日期。也就是说这里既要补空值，也要补「键根本不存在」的情况 ——
    # 早先只补空值，结果必填的「汇报日期」直接卡在校验上。
    #
    # 哪些键是日期由 manifest 说，不由这里猜：脚本加个日期字段不该回来改引擎。
    for key in _date_keys(row["script"]):
        if not str(inputs.get(key) or "").strip():
            inputs[key] = today

    log.info("定时任务 #%s 触发：%s", sid, row["script"])
    try:
        res = run_script(row["script"], row["project_id"] or "", inputs)
    except ScriptError as e:
        _mark(sid, today, "error", str(e), None)
        log.warning("定时任务 #%s 失败：%s", sid, e)
        return {"ok": False, "error": str(e)}
    except Exception as e:                      # noqa: BLE001
        _mark(sid, today, "error", f"{type(e).__name__}: {e}", None)
        log.exception("定时任务 #%s 异常", sid)
        return {"ok": False, "error": str(e)}

    _mark(sid, today, "ok", res.get("summary") or "已完成", res.get("runId"))
    return {"ok": True, "runId": res.get("runId"), "summary": res.get("summary") or ""}


def run_now(sid: int) -> dict[str, Any]:
    """手动立刻跑一次（设置页上的「立刻试跑」）。

    不动 last_fire —— 试跑是为了看配置对不对，不该把今天的正式那次顶掉。
    """
    row = query_one("SELECT * FROM schedule WHERE id=?", (sid,))
    if row is None:
        raise ScheduleMissing("定时任务不存在")
    keep = row["last_fire"] or ""
    with _run_lock:
        res = fire(row)
    execute("UPDATE schedule SET last_fire=? WHERE id=?", (keep, sid))
    return res


def tick() -> int:
    """扫一遍到点的任务，返回跑了几条。"""
    now = datetime.now()
    fired = 0
    for row in query("SELECT * FROM schedule WHERE enabled=1 ORDER BY at_time, id"):
        if not _due(row, now):
            continue
        with _run_lock:
            # 拿到锁之后再确认一次：上一条任务可能跑了十分钟，期间状态变了
            fresh = query_one("SELECT * FROM schedule WHERE id=?", (row["id"],))
            if fresh is None or not _due(fresh, datetime.now()):
                continue
            fire(fresh)
        fired += 1
    return fired


def _loop() -> None:
    global _last_tick
    while not _stop.wait(TICK):
        try:
            tick()
            _last_tick = datetime.now()
        except Exception:                       # noqa: BLE001
            log.exception("定时任务检查失败")


def start_scheduler() -> threading.Thread:
    global _thread, _started_at, _last_tick
    _started_at = datetime.now()
    # 起来时就当刚扫过一轮。否则前 30 秒 lastTick 是空的，健康度看起来像
    # 「循环没在转」—— 而这恰好是重启后最有人盯着的 30 秒。
    _last_tick = _started_at
    _thread = threading.Thread(target=_loop, name="scheduler", daemon=True)
    _thread.start()
    return _thread


def health() -> dict[str, Any]:
    """给首页看的：服务活了多久、循环还在不在转、今天该出的东西出了没。

    没配开机自启的话，最容易出的岔子是「部署机重启了，没人把服务开起来」——
    那时候网页整个打不开，一眼就知道。第二容易出的是「服务在跑，但某条任务
    天天失败」，这个不看就发现不了，所以这里把它单独拎出来。
    """
    now = datetime.now()
    rows = list(query("SELECT * FROM schedule ORDER BY at_time, id"))
    today = date.today().isoformat()

    enabled = [r for r in rows if int(r["enabled"] or 0)]
    failed = [_row_out(r) for r in enabled if r["last_state"] == "error"]
    # 今天该跑而且时间已经过了、却还没跑成的 —— 正常情况下 tick 会在 30 秒内
    # 补上，所以这个数长期不为 0 才说明有问题。
    pending = []
    for r in enabled:
        try:
            h, m = parse_time(r["at_time"])
            days = parse_days(r["days"] or "")
        except ValueError:
            continue
        if days and now.date().isoweekday() not in days:
            continue
        when = datetime.combine(now.date(), datetime.min.time()).replace(hour=h, minute=m)
        if now >= when and (r["last_fire"] or "") != today:
            pending.append(_row_out(r))

    alive = _thread is not None and _thread.is_alive()
    return {
        "alive": alive,
        # 服务连续跑了多久。手动开服务的话，这个数字就是「上次开机之后」。
        "startedAt": _started_at.isoformat(timespec="seconds") if _started_at else "",
        "uptimeSec": int((now - _started_at).total_seconds()) if _started_at else 0,
        "lastTick": _last_tick.isoformat(timespec="seconds") if _last_tick else "",
        "total": len(rows),
        "enabled": len(enabled),
        "failed": failed,
        "pending": pending,
        # 今天已经跑成的条数，让人确认「今天的汇报出了」
        "firedToday": sum(1 for r in enabled
                          if (r["last_fire"] or "") == today and r["last_state"] == "ok"),
    }


def stop_scheduler() -> None:
    _stop.set()
