"""扫描对账。

这是整个系统的地基：文件在共享盘，元数据在本机库，人随时会在资源管理器里
改目录名、挪走、删掉 —— 需求明确要求应用不能锁住目录。应用不认路径只认
project.json 里的 UUID，靠这轮扫描把两边对上。
"""
from __future__ import annotations

import logging
import threading
import time
from datetime import datetime
from pathlib import Path

from .config import CONFIG
from .db import execute, query, query_one
from .share import ShareError, iter_project_dirs, parse_dir_name, read_marker, share_available

log = logging.getLogger("scanner")
_scan_lock = threading.Lock()
_stop = threading.Event()


def _log_scan(at: str, ok: int, message: str, scanned: int, t0: float) -> None:
    execute(
        "INSERT INTO scan_log(at, ok, message, scanned, duration_ms) VALUES(?,?,?,?,?)",
        (at, ok, message, scanned, int((time.time() - t0) * 1000)),
    )


def scan_once() -> dict[str, int | str]:
    """扫一轮，回填 current_path，标记丢失/冲突，登记未登记目录。"""
    if not _scan_lock.acquire(blocking=False):
        return {"skipped": 1, "message": "上一轮扫描仍在进行"}

    t0 = time.time()
    now = datetime.now().isoformat(timespec="seconds")
    stats = {"scanned": 0, "matched": 0, "orphan": 0, "conflict": 0, "missing": 0}

    try:
        if not share_available():
            msg = f"共享盘不可达：{CONFIG.project_root}"
            _log_scan(now, 0, msg, 0, t0)
            return {"error": msg}

        try:
            dirs = iter_project_dirs()
        except ShareError as e:
            _log_scan(now, 0, str(e), 0, t0)
            return {"error": str(e)}

        # id -> [(路径, 年份, 是否归档)]，用来检出 ID 重复
        found: dict[str, list[tuple[Path, int, bool]]] = {}
        orphans: list[tuple[Path, int, bool]] = []

        tpl = next(iter(CONFIG.templates.values()), None)
        for year, pdir, archived in dirs:
            # 盘上 2023–2025 有 100 多个历史项目目录，V1 不纳管。直接跳过，
            # 既不读标记文件也不报未登记，省掉每轮上百次网络读。
            if year < CONFIG.orphan_min_year:
                continue
            stats["scanned"] += 1
            marker = read_marker(pdir, tpl)
            pid = (marker or {}).get("id")
            if pid:
                found.setdefault(pid, []).append((pdir, year, archived))
            else:
                orphans.append((pdir, year, archived))

        known_ids = {r["id"] for r in query("SELECT id FROM project")}

        for pid, hits in found.items():
            if pid not in known_ids:
                # 盘上有标记文件但库里没有：库被重建过，或目录是从别处拷来的。
                # 登记成未登记目录让人决定，不自动认领。
                for pdir, year, archived in hits:
                    orphans.append((pdir, year, archived))
                continue

            if len(hits) > 1:
                # 有人整个复制了项目目录去改 —— 报冲突，不猜哪个是真的。
                paths = " | ".join(str(p) for p, _y, _a in hits)
                execute(
                    "UPDATE project SET path_state='conflict', current_path=?, path_ok_at=? "
                    "WHERE id=?", (paths, now, pid))
                stats["conflict"] += 1
                continue

            pdir, year, archived = hits[0]
            code, start_date, name = parse_dir_name(pdir.name)
            row = query_one("SELECT * FROM project WHERE id=?", (pid,))
            if row is None:
                continue

            sets = ["current_path=?", "path_ok_at=?", "path_state='ok'"]
            params: list[object] = [str(pdir), now]

            # 目录被人手动挪进/挪出「已完成项目」时，跟着改归档标记。
            # 不动 stage —— 归档和阶段是两件事。
            if int(row["archived"] or 0) != int(archived):
                sets.append("archived=?")
                params.append(1 if archived else 0)

            # 目录名被人改过 —— 以盘上为准，盘才是文件的真相源。
            if name and name != row["name"]:
                sets.append("name=?")
                params.append(name)
            if code is not None and code != int(row["code"] or 0):
                sets.append("code=?")
                params.append(code)
            if start_date and start_date != (row["start_date"] or ""):
                sets.append("start_date=?")
                params.append(start_date)

            params.append(pid)
            execute(f"UPDATE project SET {', '.join(sets)} WHERE id=?", params)
            stats["matched"] += 1

        # 库里有、盘上没找到 —— 只标记，不自动删记录。可能是人临时挪走了，
        # 也可能是盘抖了一下；删掉就找不回来了。
        for pid in known_ids - set(found.keys()):
            execute("UPDATE project SET path_state='missing', path_ok_at=? WHERE id=?", (now, pid))
            stats["missing"] += 1

        # 未登记目录：有目录没标记文件，提示「是否纳入管理」。
        # 保留人点过「忽略」的记录，否则每轮扫描都会重新冒出来。
        execute("DELETE FROM orphan_dir WHERE dismissed=0")
        for pdir, year, archived in orphans:
            execute(
                "INSERT OR REPLACE INTO orphan_dir(path, year, dir_name, archived, dismissed, "
                "found_at) VALUES(?,?,?,?,COALESCE((SELECT dismissed FROM orphan_dir "
                "WHERE path=?),0),?)",
                (str(pdir), year, pdir.name, 1 if archived else 0, str(pdir), now))
            stats["orphan"] += 1

        msg = (f"匹配 {stats['matched']}，未登记 {stats['orphan']}，"
               f"冲突 {stats['conflict']}，丢失 {stats['missing']}")
        _log_scan(now, 1, msg, stats["scanned"], t0)
        execute("DELETE FROM scan_log WHERE id NOT IN "
                "(SELECT id FROM scan_log ORDER BY id DESC LIMIT 200)")
        return {**stats, "duration_ms": int((time.time() - t0) * 1000)}
    finally:
        _scan_lock.release()


def _loop() -> None:
    # 启动时先扫一轮，页面第一次打开就有对账结果。跑在后台线程里，
    # 盘不可达时只是这一轮失败，不影响服务启动。
    try:
        scan_once()
    except Exception:
        log.exception("首轮扫描失败")
    while not _stop.wait(CONFIG.scan_interval):
        try:
            scan_once()
        except Exception:
            log.exception("扫描失败")


def start_background_scan() -> threading.Thread:
    t = threading.Thread(target=_loop, name="scanner", daemon=True)
    t.start()
    return t


def stop_background_scan() -> None:
    _stop.set()
