"""FastAPI 入口。局域网内使用，无登录，金额全员可见 —— 需求确认过的。

这个服务同时干两件事：
  1. /api/*     JSON 接口
  2. /          托管 web/dist 里的 React 构建产物
一个端口一个进程，同事只要记一个地址。
"""
from __future__ import annotations

import json
import logging
import mimetypes
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, HTMLResponse, Response
from fastapi.staticfiles import StaticFiles

from .api import router as api_router
from .config import BASE_DIR, CONFIG
from .db import init_db, query_one
from .scanner import start_background_scan, stop_background_scan
from .scheduler import start_scheduler, stop_scheduler
from .scripts_engine import reap_stale_runs
from .share import ShareError, safe_join, share_available

logging.basicConfig(level=logging.INFO,
                    format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("app")

PREVIEW_IMG = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".svg"}
PREVIEW_TEXT = {".md", ".txt", ".json", ".yaml", ".yml", ".csv", ".log", ".ini"}
PREVIEW_PDF = {".pdf"}
WEB_DIST = BASE_DIR / "web" / "dist"


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    # 上次没跑完就被关掉的后台脚本，库里还写着 running。只读本机库，不碰盘。
    reap_stale_runs()
    # 这里绝不能做阻塞的盘探测：机器换网段时 SMB 调用会在系统层挂住几十秒，
    # 启动就卡死。可达性判断交给后台扫描线程，服务先起来。
    start_background_scan()
    start_scheduler()
    log.info("服务已启动，共享盘根目录：%s", CONFIG.project_root)
    yield
    stop_scheduler()
    stop_background_scan()


app = FastAPI(title="项目中台", lifespan=lifespan)
app.include_router(api_router)

# 开发期：Vite 跑在 5173，浏览器从那儿加载页面，请求打到 8000，属于跨源。
# 生产不需要 —— 构建产物由本服务自己托管，同源。
if CONFIG.dev_cors:
    from fastapi.middleware.cors import CORSMiddleware

    app.add_middleware(
        CORSMiddleware,
        allow_origin_regex=r"http://(127\.0\.0\.1|localhost|192\.168\.\d+\.\d+):\d+",
        allow_methods=["*"],
        allow_headers=["*"],
    )


# ---------------------------------------------------------------------------
# 文件预览。只读；要编辑一律回到共享盘原文件，应用绝不制造副本 ——
# 下载下来改，改的是本地副本，存不回共享盘，那是在制造混乱。
# ---------------------------------------------------------------------------

@app.get("/api/projects/{pid}/preview")
def preview(pid: str, rel: str = Query(...)):
    # 盘不通就直接回绝，别去 is_file()：换网段的时候那个调用会在系统层挂住
    # 几十秒（挂住，不是报错），点开一张图能把页面卡在转圈上，还占着工作线程。
    if not share_available():
        raise HTTPException(status_code=503, detail="共享盘现在连不上，盘上的文件看不了")

    row = query_one("SELECT current_path, path_state FROM project WHERE id=?", (pid,))
    if row is None or row["path_state"] != "ok" or not row["current_path"]:
        raise HTTPException(status_code=404, detail="项目目录不可用")
    try:
        target = safe_join(Path(row["current_path"]), rel)
    except ShareError as e:
        raise HTTPException(status_code=400, detail=str(e))
    if not target.is_file():
        raise HTTPException(status_code=404, detail="文件不存在")

    suffix = target.suffix.lower()
    if suffix in PREVIEW_TEXT:
        try:
            raw = target.read_bytes()[:400_000]
        except OSError as e:
            raise HTTPException(status_code=500, detail=f"读取失败：{e}")
        text = ""
        for enc in ("utf-8-sig", "utf-8", "gbk", "gb18030"):
            try:
                text = raw.decode(enc)
                break
            except (UnicodeDecodeError, LookupError):
                continue
        if not text:
            text = raw.decode("utf-8", errors="replace")
        return Response(content=text, media_type="text/plain; charset=utf-8")

    if suffix in PREVIEW_IMG or suffix in PREVIEW_PDF:
        mt = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        # inline：在页面里看，不触发下载
        return FileResponse(str(target), media_type=mt,
                            headers={"Content-Disposition": "inline"})

    raise HTTPException(status_code=415, detail="该类型不支持预览，请用「在资源管理器中打开」")


@app.get("/api/runs/{run_id}/output")
def run_output(run_id: int, i: int = 0):
    """看一次脚本运行的产物。

    为什么不复用上面那条项目预览：每日汇报是全局脚本（scope: global），产物落在
    「02 项目中心\\2026\\_汇报\\」，不在任何项目目录底下，那条路由的 pid 和
    相对路径都拼不出来。

    安全边界不靠路径拼接，而是靠「只允许打开这条运行记录自己报告的产物」——
    路径从库里 outputs 那个列表按下标取，请求方给不了任意路径。再加一条：
    必须落在共享盘根目录之内，防的是脚本自己往库里写了个盘外的路径。
    """
    # 先问盘通不通，再碰路径。不问的话，机器换了网段时下面那个 is_file() 会在
    # 系统层挂住几十秒 —— 不是报错，是挂住，Python 的 timeout 管不到它。表现是
    # 点「查看今日汇报」之后弹层空着转圈，而且占着一个 uvicorn 的工作线程，
    # 多点几下就开始拖别的接口。share_available() 自己带超时和缓存，问它是便宜的。
    if not share_available():
        raise HTTPException(status_code=503, detail="共享盘现在连不上，盘上的文件看不了")

    r = query_one("SELECT outputs, state FROM script_run WHERE id=?", (run_id,))
    if r is None:
        raise HTTPException(status_code=404, detail="运行记录不存在")
    try:
        outs = json.loads(r["outputs"] or "[]")
    except json.JSONDecodeError:
        outs = []
    if not outs:
        raise HTTPException(status_code=404, detail="这次运行没有产物")
    if not 0 <= i < len(outs):
        raise HTTPException(status_code=404, detail="没有这个产物")

    target = Path(str(outs[i]))
    try:
        target.relative_to(CONFIG.root)
    except ValueError:
        raise HTTPException(status_code=400, detail="产物不在共享盘里，不给看")
    if not target.is_file():
        raise HTTPException(status_code=404,
                            detail="产物在盘上找不到了，可能被移走或删掉了")

    suffix = target.suffix.lower()
    if suffix not in PREVIEW_IMG and suffix not in PREVIEW_PDF and suffix not in PREVIEW_TEXT:
        raise HTTPException(status_code=415, detail="这个类型没法在网页里看")
    mt = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
    return FileResponse(str(target), media_type=mt,
                        headers={"Content-Disposition": "inline"})


@app.get("/api/health")
def health():
    return {
        "shareOk": share_available(),
        "projectRoot": CONFIG.project_root,
        "projects": query_one("SELECT COUNT(*) AS c FROM project")["c"],
        "webBuilt": (WEB_DIST / "index.html").is_file(),
    }


# ---------------------------------------------------------------------------
# React 前端。构建产物不存在时给一句人话，而不是 404 ——
# 部署时最常见的错就是忘了 npm run build。
# ---------------------------------------------------------------------------

NO_BUILD_PAGE = """<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><title>项目中台</title>
<style>body{font:15px/1.7 "Microsoft YaHei",system-ui,sans-serif;background:#FAFBFD;
color:#101828;display:grid;place-items:center;height:100vh;margin:0}
div{max-width:520px;padding:32px 36px;background:#fff;border:1px solid #EDF0F5;
border-radius:14px}h1{font-size:17px;margin:0 0 12px}code{background:#F1F3F7;
padding:2px 7px;border-radius:5px;font-size:13px}p{color:#5A6675;margin:8px 0}
</style></head><body><div>
<h1>前端还没构建</h1>
<p>服务本身已经起来了，接口可以用（<code>/api/health</code>），但网页需要先构建：</p>
<p><code>cd web</code><br><code>npm install</code><br><code>npm run build</code></p>
<p>构建完刷新这个页面即可。</p>
</div></body></html>"""

if (WEB_DIST / "assets").is_dir():
    app.mount("/assets", StaticFiles(directory=str(WEB_DIST / "assets")), name="assets")


@app.get("/{path:path}", response_class=HTMLResponse)
def spa(path: str = ""):
    index = WEB_DIST / "index.html"
    if not index.is_file():
        return HTMLResponse(NO_BUILD_PAGE, status_code=503)
    # favicon 之类的根文件直接给，其余任何路径都回 index.html —— 前端自己管路由
    if path and "." in Path(path).name:
        f = WEB_DIST / path
        if f.is_file():
            return FileResponse(str(f))
    return HTMLResponse(index.read_text(encoding="utf-8"))
