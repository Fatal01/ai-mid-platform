"""SQLite 存取层。

库文件放本机磁盘（config.db_path），绝不放共享盘：SMB 文件锁加上百度网盘
同步会同时读写同一个文件，坏库是必然而不是可能。
"""
from __future__ import annotations

import sqlite3
import threading
from pathlib import Path
from typing import Any, Iterable

from .config import CONFIG

_local = threading.local()

SCHEMA = """
CREATE TABLE IF NOT EXISTS project (
    id            TEXT PRIMARY KEY,
    code          INTEGER NOT NULL,
    year          INTEGER NOT NULL,
    name          TEXT NOT NULL,
    client        TEXT DEFAULT '',
    owner         TEXT DEFAULT '',
    template      TEXT DEFAULT '',
    stage         TEXT DEFAULT '需求确认',
    status        TEXT DEFAULT '正常',
    start_date    TEXT DEFAULT '',      -- YYYYMMDD，人手填，允许未来日期
    plan_end_date TEXT DEFAULT '',
    real_end_date TEXT DEFAULT '',
    contract_amount REAL DEFAULT 0,     -- 合同额，唯一手填金额
    current_path  TEXT DEFAULT '',
    path_ok_at    TEXT DEFAULT '',
    path_state    TEXT DEFAULT 'ok',    -- ok | missing | conflict
    archived      INTEGER DEFAULT 0,
    latest_note   TEXT DEFAULT '',      -- 日报/纪要简述回写到这里
    created_at    TEXT NOT NULL,
    UNIQUE(year, code)
);

CREATE TABLE IF NOT EXISTS payment (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id TEXT NOT NULL,
    date       TEXT NOT NULL,
    amount     REAL NOT NULL,
    direction  TEXT NOT NULL,          -- 收 | 付
    pay_type   TEXT DEFAULT '',
    note       TEXT DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_payment_project ON payment(project_id);

CREATE TABLE IF NOT EXISTS stage_log (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id TEXT NOT NULL,
    field      TEXT NOT NULL,
    from_val   TEXT DEFAULT '',
    to_val     TEXT DEFAULT '',
    who        TEXT DEFAULT '',
    at         TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_stagelog_project ON stage_log(project_id);

CREATE TABLE IF NOT EXISTS activity (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id TEXT NOT NULL,
    kind       TEXT NOT NULL,
    ref        TEXT DEFAULT '',
    at         TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_activity_project ON activity(project_id, at DESC);

CREATE TABLE IF NOT EXISTS orphan_dir (
    path       TEXT PRIMARY KEY,
    year       INTEGER,
    dir_name   TEXT,
    archived   INTEGER DEFAULT 0,
    dismissed  INTEGER DEFAULT 0,
    found_at   TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS scan_log (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    at          TEXT NOT NULL,
    ok          INTEGER DEFAULT 1,
    message     TEXT DEFAULT '',
    scanned     INTEGER DEFAULT 0,
    duration_ms INTEGER DEFAULT 0
);

-- 脚本运行记录。日志留在库里，页面上能回看「上次那份纪要是怎么生成的」。
CREATE TABLE IF NOT EXISTS script_run (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    script      TEXT NOT NULL,
    project_id  TEXT DEFAULT '',
    state       TEXT NOT NULL,        -- running | ok | error
    inputs      TEXT DEFAULT '',      -- JSON，脱掉文件内容只留文件名
    summary     TEXT DEFAULT '',      -- 回写到「最近动态」的那段简述
    outputs     TEXT DEFAULT '',      -- JSON，产物路径列表
    log         TEXT DEFAULT '',
    error       TEXT DEFAULT '',
    started_at  TEXT NOT NULL,
    ended_at    TEXT DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_scriptrun_project ON script_run(project_id, id DESC);

-- 定时任务。到点了后台线程自己把脚本跑一遍。
--
-- 故意不做 cron 表达式：五六个人的公司要的是「每天下班前出一份汇报」，
-- 一个时间点加几个星期几就够了，cron 那五个字段没人会填对，填错还很难看出来。
--
-- last_fire 存的是日期而不是时间戳，用来防同一天重复触发 —— 服务重启、
-- 时钟回拨、循环多跑一轮，都不该让今天的汇报出第二份。
CREATE TABLE IF NOT EXISTS schedule (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    script      TEXT NOT NULL,
    project_id  TEXT DEFAULT '',      -- 空 = 不挂在具体项目上的全局脚本
    at_time     TEXT NOT NULL,        -- HH:MM，部署机本地时间
    days        TEXT DEFAULT '',      -- 空 = 每天；否则 '1,2,3,4,5'（1=周一）
    inputs      TEXT DEFAULT '',      -- JSON，每次跑都用这套固定输入
    enabled     INTEGER DEFAULT 1,
    last_fire   TEXT DEFAULT '',      -- 上次触发的日期 YYYY-MM-DD
    last_run_id INTEGER,
    last_state  TEXT DEFAULT '',      -- ok | error | skipped
    last_msg    TEXT DEFAULT '',
    created_at  TEXT NOT NULL
);
"""


def get_conn() -> sqlite3.Connection:
    """每线程一个连接。FastAPI 的同步路由跑在线程池里，不能跨线程共用。"""
    conn = getattr(_local, "conn", None)
    if conn is None:
        path = Path(CONFIG.db_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(path), timeout=30, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA busy_timeout=30000")
        _local.conn = conn
    return conn


def init_db() -> None:
    conn = get_conn()
    conn.executescript(SCHEMA)
    conn.commit()


def query(sql: str, params: Iterable[Any] = ()) -> list[sqlite3.Row]:
    return get_conn().execute(sql, tuple(params)).fetchall()


def query_one(sql: str, params: Iterable[Any] = ()) -> sqlite3.Row | None:
    return get_conn().execute(sql, tuple(params)).fetchone()


def execute(sql: str, params: Iterable[Any] = ()) -> sqlite3.Cursor:
    conn = get_conn()
    cur = conn.execute(sql, tuple(params))
    conn.commit()
    return cur
