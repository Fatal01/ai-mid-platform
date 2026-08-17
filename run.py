"""启动服务。

    python run.py

局域网内访问 http://<部署机IP>:8000。无登录、无 HTTPS，只在办公室内网用 ——
不要做端口映射或者往公网放，金额、合同这些东西全员可见是设计如此，前提是内网。
"""
from __future__ import annotations

import socket
from pathlib import Path

import uvicorn

from app.config import BASE_DIR, CONFIG
from app.share import share_host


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


if __name__ == "__main__":
    built = (BASE_DIR / "web" / "dist" / "index.html").is_file()
    print("项目中台启动中 ...")
    print(f"  共享盘：{CONFIG.project_root}")
    print(f"  数据库：{CONFIG.db_path}")
    print(f"  前端构建：{'已就绪' if built else '缺失（先在 web/ 下 npm run build）'}")
    print(f"  局域网访问：http://{lan_ip()}:{CONFIG.port}")
    uvicorn.run("app.main:app", host=CONFIG.host, port=CONFIG.port, log_level="info")
