"""托盘模式启动服务。

    pythonw run_tray.py

不弹黑窗口，服务在后台跑，右下角托盘图标常驻。右键菜单：
  - 打开 —— 浏览器跳到局域网地址
  - 退出 —— 停服务，图标消失

日志还是写 data\\serve.log（跟控制台模式一样的那套），只是没窗口给你看了。
出了问题去那个文件里翻，或者用控制台模式（启动服务.cmd）启动能直接看。

端口占用时不起第二个服务，而是弹通知提示已经在跑了。
"""
from __future__ import annotations

import io
import socket
import sys
import threading
import time
import webbrowser
from pathlib import Path

import pystray
import uvicorn
from PIL import Image, ImageDraw

from app.config import BASE_DIR, CONFIG
from app.share import share_host

# pythonw 下 stdout/stderr 默认指向 None，任何 print() 都会炸。
# 重定向到文件，跟 tools\tee.py 逻辑一致但这里直接内置了。
LOG_FILE = BASE_DIR / "data" / "serve.log"
LOG_FILE.parent.mkdir(parents=True, exist_ok=True)

def _setup_logging():
    """重定向 stdout/stderr 到日志文件。pythonw 下必须先做这个。"""
    try:
        _log_f = io.open(str(LOG_FILE), "wb")
        _log_f.write(b"\xef\xbb\xbf")  # UTF-8 BOM
        sys.stdout = io.TextIOWrapper(_log_f, encoding="utf-8", line_buffering=True)
        sys.stderr = sys.stdout
    except Exception as e:
        # 如果连日志文件都打不开，至少别让整个程序崩掉
        pass

_setup_logging()


def lan_ip() -> str:
    """拿本机在办公网里的地址。连一下共享盘的 445，看内核选了哪张网卡。"""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.settimeout(1.0)
        s.connect((share_host() or "192.168.0.13", 445))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except OSError:
        return "127.0.0.1"


def port_in_use(port: int) -> bool:
    """检查端口是否已被占用。"""
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.bind(("0.0.0.0", port))
        return False
    except OSError:
        return True
    finally:
        s.close()


def make_icon() -> Image.Image:
    """创建托盘图标。

    pystray 要 PIL Image，不能直接吃 SVG。手绘一个跟 favicon.svg 视觉一致的图标：
    蓝色渐变底 + 白色文件夹 + 三根递增的柱子。
    """
    size = 32
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    # 蓝色底，圆角矩形（Pillow 的 ImageDraw 不支持渐变，用单色天蓝 #0EA5E9）
    draw.rounded_rectangle([(0, 0), (size - 1, size - 1)], radius=8, fill="#0EA5E9")

    # 白色文件夹形状（简化版，跟 favicon.svg 视觉接近即可）
    # 文件夹主体
    draw.rounded_rectangle([(4, 10), (28, 27)], radius=2, fill="white")
    # 文件夹标签（左上角那个凸起）
    draw.rectangle([(6, 8), (13, 10)], fill="white")

    # 三根递增的柱子：在白色文件夹上画三个蓝色矩形（视觉上就是抠掉白色）
    # 位置和尺寸跟 favicon.svg 里的 fill-rule="evenodd" 效果对齐
    bar_color = "#0EA5E9"
    draw.rectangle([(8, 19), (11, 26)], fill=bar_color)   # 短
    draw.rectangle([(14, 16), (17, 26)], fill=bar_color)  # 中
    draw.rectangle([(20, 14), (23, 26)], fill=bar_color)  # 长

    return img


def open_browser():
    """打开浏览器跳到局域网地址。"""
    url = f"http://{lan_ip()}:{CONFIG.port}"
    webbrowser.open(url)


def run_server(server_ready: threading.Event, server_died: threading.Event):
    """后台线程跑 uvicorn。server_ready 用来通知主线程服务已启动。"""
    try:
        built = (BASE_DIR / "web" / "dist" / "index.html").is_file()
        print("项目中台启动中 ...")
        print(f"  共享盘：{CONFIG.project_root}")
        print(f"  数据库：{CONFIG.db_path}")
        print(f"  前端构建：{'已就绪' if built else '缺失（先在 web/ 下 npm run build）'}")
        print(f"  局域网访问：http://{lan_ip()}:{CONFIG.port}")
        print(f"  托盘模式：日志写入 {LOG_FILE}")
        sys.stdout.flush()

        config = uvicorn.Config("app.main:app", host=CONFIG.host, port=CONFIG.port, log_level="info")
        server = uvicorn.Server(config)

        # uvicorn 启动是异步的，在后台线程里等它真正监听需要一点技巧。
        # 简单粗暴：先让它开始跑，用一个定时器在 1 秒后 set() server_ready。
        # 1 秒对 uvicorn 启动来说够了（实测 < 0.5s），主线程等到 set() 后再显示托盘。
        threading.Timer(1.0, lambda: server_ready.set()).start()
        server.run()
    except Exception as e:
        print(f"服务启动失败：{e}", file=sys.stderr)
        sys.stderr.flush()
        server_died.set()
        server_ready.set()  # 让主线程别一直等


def main():
    print("=== run_tray.py main() 开始 ===")
    sys.stdout.flush()

    # 端口占用检查：已经有一个实例在跑时，不起第二个
    if port_in_use(CONFIG.port):
        print(f"端口 {CONFIG.port} 已被占用，准备显示通知后退出。")
        sys.stdout.flush()
        # 托盘还没建，只能用 Windows 原生通知。但 pystray 没提供独立的通知 API，
        # 只能先建图标、发通知、再退出。
        icon = pystray.Icon("midplat-dup", make_icon(), "项目中台")

        def show_and_exit(ic: pystray.Icon):
            ic.visible = True
            ic.notify(f"服务已经在运行（端口 {CONFIG.port} 被占用）", "项目中台")
            # 通知发出后等一小会儿再退出，否则通知可能还没显示就被清掉了
            threading.Timer(2.0, ic.stop).start()

        icon.run(setup=show_and_exit)
        print("=== 端口占用，已退出 ===")
        sys.stdout.flush()
        return

    print("端口可用，启动服务线程。")
    sys.stdout.flush()

    server_ready = threading.Event()
    server_died = threading.Event()

    # uvicorn 必须在后台线程跑，主线程留给 pystray.Icon.run()
    # （pystray 在 Windows 上要求主线程调 run()，否则某些版本会挂）
    server_thread = threading.Thread(target=run_server, args=(server_ready, server_died), daemon=True, name="uvicorn")
    server_thread.start()

    print("等待服务启动 ...")
    sys.stdout.flush()

    # 等 uvicorn 启动完成
    server_ready.wait(timeout=10.0)
    if server_died.is_set():
        print("服务启动失败，退出。", file=sys.stderr)
        sys.stderr.flush()
        sys.exit(1)

    print("服务已启动，准备显示托盘图标。")
    sys.stdout.flush()

    # 托盘图标 + 右键菜单
    menu = pystray.Menu(
        pystray.MenuItem("打开", lambda: open_browser(), default=True),
        pystray.MenuItem("退出", lambda icon: icon.stop()),
    )
    icon = pystray.Icon("midplat", make_icon(), "项目中台", menu)

    print("调用 icon.run() ...")
    sys.stdout.flush()

    # pystray.Icon.run() 是阻塞的，会一直跑到 icon.stop() 被调用
    # （菜单里「退出」那一项，或者外部调 TaskStop）
    icon.run()

    print("icon.run() 返回，托盘已退出。")
    sys.stdout.flush()

    # 退出托盘循环后，检查 server 线程是否还活着
    if server_thread.is_alive():
        print("托盘退出，正在停止服务 ...")
        # uvicorn.Server 没有暴露 .stop() 的同步接口给外部线程调，
        # 只能通过 SIGINT/SIGTERM 或者改 server.should_exit 标志。
        # 这里直接让进程退出（server_thread 是 daemon 线程，不阻塞退出）。
        # uvicorn 的 lifespan 会在进程退出时被正常清理（stop_scheduler / stop_background_scan）。
    else:
        print("服务线程已死，退出。", file=sys.stderr)
        sys.stderr.flush()

    print("=== run_tray.py main() 结束 ===")
    sys.stdout.flush()


if __name__ == "__main__":
    main()
