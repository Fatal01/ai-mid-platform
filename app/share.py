"""共享盘操作。

两件事贯穿本模块：

1. 部署机走 WLAN，无线连 SMB 会偶发超时、睡眠唤醒后会话可能断，所以所有盘操作
   都带重试，而不是直接抛错给人看。
2. 项目身份是 project.json 里的 UUID，不是路径。人随时会在资源管理器里改目录名、
   把目录挪进「已完成项目」—— 需求明确要求应用不能锁住目录。认 UUID 才跟得上。
"""
from __future__ import annotations

import json
import os
import re
import shutil
import socket
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, TypeVar

from .config import CONFIG, TemplateDef
from .constants import DIR_CODE_ONLY_RE, DIR_NAME_RE, extract_date_prefix, is_garbage

MARKER_FILENAME = "project.json"
T = TypeVar("T")


class ShareError(RuntimeError):
    """共享盘不可用或操作失败。"""


def retry(fn: Callable[[], T], attempts: int = 3, delay: float = 0.6,
          what: str = "共享盘操作") -> T:
    """无线网络下 SMB 会偶发抖动，重试比报错有用。"""
    last: Exception | None = None
    for i in range(attempts):
        try:
            return fn()
        except OSError as e:
            last = e
            if i < attempts - 1:
                time.sleep(delay * (i + 1))
    raise ShareError(f"{what}失败（已重试 {attempts} 次）：{last}") from last


# ---------------------------------------------------------------------------
# 可达性探测。
#
# 为什么不能直接 Path(UNC).is_dir()：机器换了网段时，这个调用不是报错而是
# **挂住** —— SMB 客户端在系统层面重试，一次能堵几十秒到几分钟，Python 层的
# timeout 和 retry 都管不到它。会造成启动卡死、页面一直转圈。
#
# 所以先用带超时的 TCP 探测把「网络到底通不通」问清楚，不通就立刻返回 False，
# 绝不去碰路径。结果按 TTL 缓存，避免每行数据都探一次。
# ---------------------------------------------------------------------------

SMB_PORT = 445
PROBE_TIMEOUT = 1.2      # 局域网内 1.2s 足够；再长就是在等一个不存在的主机
DIR_PROBE_TIMEOUT = 2.5  # is_dir() 的墙钟上限，超了就当不可达
PROBE_TTL_OK = 30.0      # 通的时候缓存久一点，省探测
PROBE_TTL_BAD = 8.0      # 不通的时候短一点，网络恢复能较快感知

_UNC_HOST_RE = re.compile(r"^\\\\([^\\/]+)")
_probe_lock = threading.Lock()
_probe_cache: tuple[float, bool] = (0.0, False)
_probe_running = threading.Event()


def share_host() -> str:
    """从 UNC 路径里取主机名/IP。不是 UNC（比如本地目录）时返回空串。"""
    m = _UNC_HOST_RE.match(CONFIG.project_root)
    return m.group(1) if m else ""


def _tcp_open(host: str) -> bool:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(PROBE_TIMEOUT)
    try:
        s.connect((host, SMB_PORT))
        return True
    except OSError:
        return False
    finally:
        s.close()


def _bounded_is_dir() -> bool:
    """给 CONFIG.root.is_dir() 加墙钟上限。

    为什么要这么绕：TCP 445 通不代表 SMB 会话能建起来 —— VPN 适配器会把 445 的
    连接接下来，探测「通」了，紧接着 is_dir() 照样挂住。而 OS 层的文件调用没法
    从 Python 里中断，signal 在 Windows 的工作线程上也用不了。唯一可靠的办法：
    丢给守护线程去挂，主线程等够时间就走人，把那个线程连同它的系统调用一起放弃
    （进程退出时守护线程不阻塞退出）。同时只允许一个探测线程在飞，否则网络断着
    的时候会攒出一堆僵住的线程。
    """
    if _probe_running.is_set():
        return False

    box: list[bool] = []

    def _run() -> None:
        try:
            box.append(CONFIG.root.is_dir())
        except OSError:
            box.append(False)
        finally:
            _probe_running.clear()

    _probe_running.set()
    t = threading.Thread(target=_run, name="share-probe", daemon=True)
    t.start()
    t.join(DIR_PROBE_TIMEOUT)
    return box[0] if box else False


def share_available(force: bool = False) -> bool:
    """共享盘是否可用。先探网络，再探目录；两步都有超时，结果按 TTL 缓存。"""
    global _probe_cache
    host = share_host()

    now = time.monotonic()
    with _probe_lock:
        ts, val = _probe_cache
        ttl = PROBE_TTL_OK if val else PROBE_TTL_BAD
        if not force and ts and now - ts < ttl:
            return val

    ok = _tcp_open(host) if host else True
    if ok:
        ok = _bounded_is_dir()

    with _probe_lock:
        _probe_cache = (time.monotonic(), ok)
    return ok


# ---------------------------------------------------------------------------
# 目录名：<编号> <启动日期> <项目名>
# ---------------------------------------------------------------------------

def format_dir_name(code: int, start_date: str, name: str) -> str:
    return f"{code:0{CONFIG.code_width}d} {start_date} {name}".strip()


def parse_dir_name(dir_name: str) -> tuple[int | None, str | None, str]:
    """返回 (编号, 启动日期, 项目名)。解析不出来不报错 —— 盘上有历史遗留目录，
    比如 2027/欧杰科技20周年庆 连编号都没有。"""
    m = DIR_NAME_RE.match(dir_name)
    if m:
        return int(m.group(1)), m.group(2), m.group(3).strip()
    m = DIR_CODE_ONLY_RE.match(dir_name)
    if m:
        return int(m.group(1)), None, m.group(2).strip()
    return None, None, dir_name


# ---------------------------------------------------------------------------
# 限深扫描：只看 <年>\* 和 <年> 已完成项目\* 两层，不碰 4T 里面的内容
# ---------------------------------------------------------------------------

def _year_dirs() -> list[tuple[int, Path, bool]]:
    """返回 [(年份, 目录, 是否归档目录)]。"""
    out: list[tuple[int, Path, bool]] = []

    def _list() -> list[Path]:
        return [p for p in CONFIG.root.iterdir() if p.is_dir()]

    for p in retry(_list, what="列出项目中心根目录"):
        name = p.name
        if name in CONFIG.ignore_top_dirs or is_garbage(name):
            continue
        archived = "已完成项目" in name
        head = name.split()[0]
        if head.isdigit() and len(head) == 4:
            out.append((int(head), p, archived))
    return out


def iter_project_dirs() -> list[tuple[int, Path, bool]]:
    """所有候选项目目录：[(年份, 目录, 是否已归档)]。"""
    out: list[tuple[int, Path, bool]] = []
    for year, ydir, archived in _year_dirs():
        try:
            children = retry(lambda d=ydir: [p for p in d.iterdir() if p.is_dir()],
                             what=f"列出 {ydir.name}")
        except ShareError:
            continue
        for child in children:
            if is_garbage(child.name):
                continue
            # 下划线开头的不是项目目录，是应用自己放东西的地方（每日汇报写到
            # 「2026\_汇报」）。不跳过的话每轮扫描都会去里面找 project.json，
            # 然后在「未登记目录」里冒出来问你要不要纳入管理 —— 每天问一次。
            # 跟 scripts/ 下 _lib 的约定一致：下划线开头 = 不是那一类东西。
            if child.name.startswith("_"):
                continue
            out.append((year, child, archived))
    return out


def read_marker(project_dir: Path, template: TemplateDef | None = None) -> dict[str, Any] | None:
    """读 project.json。先按模板指定位置找，找不到再在顶层和一级子目录里找一遍
    （有人可能把它挪了位置）。"""
    candidates: list[Path] = []
    if template and template.marker_dir:
        candidates.append(project_dir / template.marker_dir / MARKER_FILENAME)
    candidates.append(project_dir / MARKER_FILENAME)

    for c in candidates:
        try:
            if c.is_file():
                return json.loads(c.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue

    try:
        for sub in project_dir.iterdir():
            if not sub.is_dir() or is_garbage(sub.name):
                continue
            f = sub / MARKER_FILENAME
            if f.is_file():
                try:
                    return json.loads(f.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError):
                    continue
    except OSError:
        return None
    return None


def write_marker(project_dir: Path, template: TemplateDef, payload: dict[str, Any]) -> Path:
    target_dir = project_dir / template.marker_dir if template.marker_dir else project_dir
    retry(lambda: target_dir.mkdir(parents=True, exist_ok=True), what="创建标记文件目录")
    f = target_dir / MARKER_FILENAME
    body = json.dumps(payload, ensure_ascii=False, indent=2)
    retry(lambda: f.write_text(body, encoding="utf-8"), what="写入 project.json")
    return f


# ---------------------------------------------------------------------------
# 取号：必须同时扫 <年> 和 <年> 已完成项目 —— 只扫一个必然撞号。
# 实测 2026 年的 04 号就在已完成目录里，在建目录里是缺号的。
# 编号按年重排（盘上 2025 从 01 起，2026 也从 01 起），不跨年累加。
# ---------------------------------------------------------------------------

def used_codes(year: int) -> set[int]:
    used: set[int] = set()
    for y, pdir, _archived in iter_project_dirs():
        if y != year:
            continue
        code, _d, _n = parse_dir_name(pdir.name)
        if code is not None:
            used.add(code)
    return used


def next_code(year: int) -> int:
    """当年最大号 +1。不回填空号 —— 空号往往是人挪走了目录，
    回填会让两个项目在历史记录里共用一个编号。"""
    used = used_codes(year)
    return (max(used) + 1) if used else 1


# ---------------------------------------------------------------------------
# 建目录树
# ---------------------------------------------------------------------------

def create_project_tree(year: int, dir_name: str, template: TemplateDef,
                        archived: bool = False) -> Path:
    base = CONFIG.root / (CONFIG.archive_dir_name(year) if archived else str(year))
    retry(lambda: base.mkdir(parents=True, exist_ok=True), what="创建年份目录")
    target = base / dir_name
    if target.exists():
        raise ShareError(f"目录已存在：{target}")
    retry(lambda: target.mkdir(), what="创建项目目录")
    for rel in template.dirs:
        sub = target / rel.replace("/", os.sep)
        retry(lambda s=sub: s.mkdir(parents=True, exist_ok=True), what=f"创建子目录 {rel}")
    return target


def ensure_subdir(project_dir: Path, rel: str) -> Path:
    """确保项目下的某个子目录存在（脚本输出目录用）。

    日报目录「07 工作过程稿/日报」不在模板 dirs 里 —— 是脚本第一次跑的时候才建，
    没跑过日报的项目不该有个空的日报文件夹。
    """
    target = project_dir / rel.replace("/", os.sep)
    retry(lambda: target.mkdir(parents=True, exist_ok=True), what=f"创建目录 {rel}")
    return target


def move_to_archive(project_dir: Path, year: int) -> Path:
    """归档：移到 <年> 已完成项目\\。年份用建目录那一年，不用当前年。"""
    base = CONFIG.root / CONFIG.archive_dir_name(year)
    retry(lambda: base.mkdir(parents=True, exist_ok=True), what="创建已完成项目目录")
    target = base / project_dir.name
    if target.exists():
        raise ShareError(f"归档目标已存在：{target}")
    retry(lambda: shutil.move(str(project_dir), str(target)), what="移动项目目录")
    return target


def move_from_archive(project_dir: Path, year: int) -> Path:
    """取消归档：从「已完成项目」挪回 <年>\\。"""
    base = CONFIG.root / str(year)
    retry(lambda: base.mkdir(parents=True, exist_ok=True), what="创建年份目录")
    target = base / project_dir.name
    if target.exists():
        raise ShareError(f"目标已存在：{target}")
    retry(lambda: shutil.move(str(project_dir), str(target)), what="移动项目目录")
    return target


def rename_project_dir(project_dir: Path, new_name: str) -> Path:
    target = project_dir.parent / new_name
    if target.exists() and target != project_dir:
        raise ShareError(f"目标名称已存在：{new_name}")
    retry(lambda: project_dir.rename(target), what="重命名项目目录")
    return target


# ---------------------------------------------------------------------------
# 读取派生信息
# ---------------------------------------------------------------------------

def latest_delivery(project_dir: Path, template: TemplateDef) -> tuple[str | None, str | None]:
    """(最新交付日期 YYYYMMDD, 目录名)。取 10 对外交付物/ 下形如 YYYYMMDD 的
    子目录名最大值。全自动零维护，直接反映项目死活。"""
    if not template.delivery_dir:
        return None, None
    d = project_dir / template.delivery_dir.replace("/", os.sep)
    try:
        if not d.is_dir():
            return None, None
        best: tuple[str, str] | None = None
        for sub in d.iterdir():
            if not sub.is_dir() or is_garbage(sub.name):
                continue
            ds = extract_date_prefix(sub.name)
            if ds and (best is None or ds > best[0]):
                best = (ds, sub.name)
        return best if best else (None, None)
    except OSError:
        return None, None


def dir_mtime(project_dir: Path) -> datetime | None:
    """项目目录顶层的最近修改时间。只看顶层，避免遍历整个 4T。

    这是「最近动态」的盘侧来源。垃圾文件已被 is_garbage 挡掉，否则百度网盘
    的同步动作会把每个项目都刷成「刚刚更新」。
    """
    try:
        newest = project_dir.stat().st_mtime
        for sub in project_dir.iterdir():
            if is_garbage(sub.name):
                continue
            try:
                newest = max(newest, sub.stat().st_mtime)
            except OSError:
                continue
        return datetime.fromtimestamp(newest)
    except OSError:
        return None


def list_dir(target: Path) -> list[dict[str, Any]]:
    """浏览目录内容，过滤同步垃圾。目录在前，各自按名字排。"""
    items: list[dict[str, Any]] = []

    def _scan() -> list[Path]:
        return list(target.iterdir())

    for p in sorted(retry(_scan, what="列出目录"), key=lambda x: (not x.is_dir(), x.name)):
        if is_garbage(p.name):
            continue
        try:
            st = p.stat()
            items.append({
                "name": p.name,
                "is_dir": p.is_dir(),
                "size": st.st_size if not p.is_dir() else 0,
                "mtime": datetime.fromtimestamp(st.st_mtime),
                "suffix": p.suffix.lower(),
            })
        except OSError:
            continue
    return items


def clean_upload_name(raw: str) -> str:
    """把浏览器给的文件名收拾干净。收拾不出东西就抛。

    只留最后一段名字：拖一整个目录进来时 Chrome 会给
    「现场照片/20260814/IMG_001.jpg」这种带路径的名字，直接拿去拼路径
    就等于让浏览器决定往盘上哪儿写。
    """
    name = Path((raw or "").replace("\\", "/")).name.strip().strip(".")
    if not name:
        raise ShareError("文件名是空的")
    # Windows 不收这些字符，SMB 也不收。留着的话 open() 会在写到一半时才炸。
    if any(c in name for c in '<>:"|?*') or any(ord(c) < 32 for c in name):
        raise ShareError(f"文件名里有盘上不允许的字符：{name}")
    if len(name.encode("utf-8")) > 200:
        raise ShareError(f"文件名太长：{name}")
    return name


def upload_slot(target_dir: Path, name: str) -> Path:
    """给一次上传挑个临时落点，返回还没人用的 .part 路径。

    为什么先写 .part 再改名，而不是直接往最终名字上写：
    - 共享盘是单向同步到云的，同步客户端看见一个正在长大的文件就会开始传，
      传的是半个文件。写完再改名的话它看到的一直是完整的那个。
    - .part 在 is_garbage 里被当垃圾过滤掉，所以传的过程中文件区和「最近动态」
      都看不见它 —— 别人刷新页面不会看到一堆莫名其妙的半成品。
    - 传一半断了（无线抖、人关了页面）只留下一个 .part，不会留下一个看着
      正常其实打不开的 pdf。
    """
    stem = f".{name}.midplat"
    for n in range(200):
        cand = target_dir / (f"{stem}.part" if n == 0 else f"{stem}.{n}.part")
        if not cand.exists():
            return cand
    raise ShareError("同名文件的上传太多了，先去盘上清一下")


def commit_upload(tmp: Path, name: str) -> Path:
    """把写完的 .part 改成正式名字，返回最终路径。

    重名不覆盖，改叫「xxx 2.pdf」—— 盘是单向同步到云的，覆盖掉的找不回来，
    同一天补交第二版应该并排放着让人自己判断留哪份。
    """
    final = tmp.parent / name
    if final.exists():
        stem, suffix = final.stem, final.suffix
        n = 2
        while (final := tmp.parent / f"{stem} {n}{suffix}").exists():
            n += 1
    retry(lambda: tmp.rename(final), what="重命名上传文件")
    return final


def safe_join(root: Path, rel: str) -> Path:
    """防目录穿越：结果必须仍在 root 下。

    浏览器传进来的 rel 是不可信输入，没有这道检查，一个 ..\\..\\ 就能读到
    共享盘上任何文件。

    纯字符串运算，一次都不碰盘。原来这里用的是 resolve()，那是个陷阱：它在
    Windows 上要向文件系统问「这个路径的真身是什么」，对 UNC 路径就是一次
    网络往返。盘断着的时候（部署机走无线，换网段就断）这个调用不报错，是
    **挂住** —— 实测超过两分钟还没回来，而它只是想拼个字符串出来。挂住的
    后果比慢更糟：「复制路径」这种本来完全不需要盘的操作也一起卡死，人连
    「把路径抄下来自己去资源管理器打开」这条退路都没了。

    换成 normpath：纯词法处理，`a\\..\\b` 照样会被折成 `b`，`..` 想爬到 root
    以上会被下面那道包含检查挡掉。跟 resolve() 的差别只有一处 —— 不解析
    符号链接/junction，所以理论上盘上有个指向外面的 junction 就能绕过。这在
    这套东西里不构成边界：共享盘本来就是全员可写的（无登录、无权限，人直接
    在资源管理器里改文件），能在盘上建 junction 的人早就能直接打开任何文件了。
    """
    rel = (rel or "").replace("/", os.sep).lstrip(os.sep)
    if not rel:
        return Path(os.path.normpath(str(root)))

    # rel 带盘符或者本身就是绝对路径时，pathlib 的 / 会**丢掉左边**：
    # Path(r"\\host\share") / r"C:\Windows" 直接得到 C:\Windows。下面的包含
    # 检查能挡住，但先在这儿拒掉更清楚 —— 这种输入没有正当来源。
    if os.path.isabs(rel) or os.path.splitdrive(rel)[0]:
        raise ShareError("非法路径")

    # 每一段末尾不许有空格或点。
    #
    # 这条是补 normpath 和 Windows 之间的缝：normpath 是纯词法的，看见 ".. "
    # 当成一个叫「.. 」的普通目录名，照常放行；而 Windows 在真正打开路径时会把
    # 段末的空格和点吃掉，于是 ".. " 到了系统层面就是 ".."，爬上去一级。
    # 实测读文件和列目录这两条路都没真被绕过（系统给 FileNotFoundError），
    # 但写那条路上 root\\.. 确实解析到了上一级 —— 也就是说这个歧义是真实存在的，
    # 只是眼下恰好没被利用成。不留着它等哪天多一条新路由踩上去：这类名字在
    # Windows 上本来也建不出来（资源管理器不让），拒掉不影响任何正常文件。
    # 只拦「被空格/点填出来的」段。'.' 和 '..' 本身要放过 —— 它们是正常的相对
    # 路径写法（a\\b\\..\\c 这种），normpath 会照规矩折掉，折完还有下面那道
    # 包含检查兜着。所以先把纯 . / .. 排除，再看剩下的有没有末尾填充。
    for part in rel.split(os.sep):
        if part in ("", ".", ".."):
            continue
        if part != part.rstrip(" ."):
            raise ShareError("非法路径")

    target = Path(os.path.normpath(str(root / rel)))
    root_n = Path(os.path.normpath(str(root)))
    # Windows 上 Path 的比较本身不区分大小写，这里不用自己 lower()
    if target != root_n and root_n not in target.parents:
        raise ShareError("非法路径")
    return target
