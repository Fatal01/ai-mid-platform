"""脚本自测：不启服务、不碰共享盘，直接喂 payload 给两个脚本，看 PDF 出不出来。

    python tools\\test_scripts.py

产物写到 data\\_test_out\\，跑完自己看一眼 PDF。
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
OUT = ROOT / "data" / "_test_out"

MEETING_TEXT = """\
张工：那个咱们先说霞客这个项目吧，巡游演艺这块甲方那边又提了新要求。
李经理：对，他们希望把巡游路线从西广场改到中轴线，说人流量大一些。
张工：改路线牵扯到灯具位置，得重新排一遍。工期上会紧一点。
李经理：紧多少？
张工：大概三四天，主要是灯具重新布点要时间。
王：那报价要不要动？原来报的是二十万一个月。
李经理：路线长了，灯具数量要加，报价得重新算一下，我这周五之前给你。
张工：还有个事，甲方问能不能加一段水上的表演。
李经理：这个我们没做过水上的，得先问一下供应商。我先了解一下再回他们。
王：行，那我这边先把中轴线的路线图改出来，周四给你们看。
"""

DAILY_TEXT = """\
今天主要在做西广场那个舞台的钢架，上了三个人。钢架搭了差不多七成，
明天上午应该能收尾。灯具到货了但是少了两台摇头灯，我已经跟厂家说了让他们补发，
说是后天到。地面还有点不平，找平这块可能得让土建那边过来看一下。
"""


def make_photo(path: Path, color: tuple[int, int, int], label: str) -> None:
    from PIL import Image, ImageDraw
    im = Image.new("RGB", (1200, 800), color)
    d = ImageDraw.Draw(im)
    d.rectangle([40, 40, 1160, 760], outline=(255, 255, 255), width=6)
    d.text((80, 80), label, fill=(255, 255, 255))
    path.parent.mkdir(parents=True, exist_ok=True)
    im.save(path)


def run(slug: str, payload: dict) -> dict:
    env = os.environ.copy()
    env["PYTHONPATH"] = str(SCRIPTS) + os.pathsep + env.get("PYTHONPATH", "")
    env["PYTHONIOENCODING"] = "utf-8"
    sd = SCRIPTS / slug
    proc = subprocess.run(
        [sys.executable, "-X", "utf8", str(sd / "run.py")],
        input=json.dumps(payload, ensure_ascii=False),
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        cwd=str(sd), env=env, timeout=300,
    )
    print(f"\n{'=' * 70}\n{slug}  退出码 {proc.returncode}\n{'=' * 70}")
    if proc.stderr.strip():
        print("--- 运行日志 ---")
        print(proc.stderr.strip())
    if proc.returncode != 0:
        print("!!! 失败")
        return {}
    last = [l for l in proc.stdout.splitlines() if l.strip()][-1]
    result = json.loads(last)
    print("--- 结果 ---")
    print("简述：", result.get("summary"))
    for o in result.get("outputs", []):
        p = Path(o)
        print(f"产物：{o}  ({p.stat().st_size:,} B)" if p.is_file() else f"产物缺失：{o}")
    return result


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    up = OUT / "_uploads"
    up.mkdir(exist_ok=True)

    # 会议纪要：文本文件 + 粘贴
    tf = up / "会议转录.txt"
    tf.write_text(MEETING_TEXT, encoding="utf-8")

    project = {
        "id": "test-0001", "name": "霞客国际文旅中心 巡游演艺",
        "client": "江阴霞客文旅", "owner": "李工", "code": 33, "year": 2026,
        "stage": "方案设计", "dir": str(OUT),
    }
    paths = {"project_dir": str(OUT), "output_dir": "03 会议纪要",
             "upload_dir": str(up), "script_dir": str(SCRIPTS / "meeting-minutes")}

    r1 = run("meeting-minutes", {
        "inputs": {
            "transcript_files": [str(tf)],
            "transcript_text": "补充：甲方联系人电话 138xxxx，后续对接找他。",
            "meeting_date": "20260814",
            "attendees": "张工、李经理、王",
            "topic": "巡游路线调整",
        },
        "project": project, "paths": paths, "today": "20260814",
    })

    # 施工日报：一段话 + 3 张照片
    photos = []
    for i, (c, lab) in enumerate([((70, 100, 150), "steel frame"),
                                  ((120, 130, 90), "site ground"),
                                  ((150, 110, 80), "lights")], 1):
        p = up / f"photo{i}.jpg"
        make_photo(p, c, lab)
        photos.append(str(p))

    paths2 = dict(paths)
    paths2["output_dir"] = "07 工作过程稿（团队内部挥洒创意的混乱地带）/日报"
    paths2["script_dir"] = str(SCRIPTS / "daily-report")

    r2 = run("daily-report", {
        "inputs": {
            "report_date": "20260814",
            "content": DAILY_TEXT,
            "photos": photos,
            "weather": "晴 32℃",
            "crew": "3 人",
        },
        "project": project, "paths": paths2, "today": "20260814",
    })

    print(f"\n{'=' * 70}")
    ok = bool(r1.get("outputs")) and bool(r2.get("outputs"))
    print("两个脚本都跑通了。" if ok else "有脚本失败，看上面的日志。")
    print(f"产物在：{OUT}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
