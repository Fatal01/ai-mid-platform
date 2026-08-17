"""把标准输入同时打到屏幕和文件。给 启动服务.cmd 用。

Windows 上没有 tee，PowerShell 的 Tee-Object 会缓冲（窗口里要等一会儿才见字，
看着像服务卡住了），所以自己写一个 —— 十几行，比让人装工具或者忍受缓冲都划算。

    python run.py 2>&1 | python tools\\tee.py data\\serve.log

逐行 flush 两边。服务是长跑进程，缓冲住的话「已启动」这行可能几分钟后才出现在
文件里，而人恰恰是在那几分钟里想知道它到底起来没有。
"""
from __future__ import annotations

import io
import sys
from pathlib import Path


def main() -> int:
    if len(sys.argv) < 2:
        print("用法: python tools/tee.py <日志文件>", file=sys.stderr)
        return 2

    path = Path(sys.argv[1])
    path.parent.mkdir(parents=True, exist_ok=True)

    # 二进制读写，不解码。
    #
    # 服务的输出里混着中文路径，而这个进程是被 cmd 用管道拉起来的 —— 管道两头的
    # 编码不一定一致（GBK 控制台 + UTF-8 输出是常态）。解码就有解错的风险，
    # 解错一次这一行就永远坏在日志里了。原样搬字节，谁也不动。
    src = sys.stdin.buffer
    out = sys.stdout.buffer

    # "wb" 而不是 "ab"：每次启动重写。这台机器一开就是几个月，追加会长到几百兆。
    with io.open(path, "wb") as f:
        # 写 UTF-8 BOM。日志里有中文，而 Windows 记事本默认按 GBK 猜 ——
        # 双击打开会是一片乱码，人会以为日志本身坏了。加了 BOM 记事本就认得。
        f.write(b"\xef\xbb\xbf")
        f.flush()
        while True:
            line = src.readline()
            if not line:
                break
            out.write(line)
            out.flush()
            f.write(line)
            f.flush()
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        # Ctrl+C 停服务是正常操作，不该在窗口里再吐一段 traceback 出来吓人
        sys.exit(0)
