"""配置加载。所有路径一律 UNC，不依赖映射盘。

设置页要能改配置且不重启服务，所以这里的 CONFIG 是个可替换的全局：
reload_config() 重新读盘并原地替换 CONFIG 的字段，其他模块拿到的还是同一个
对象引用，不用到处传参数、也不会有半新半旧的状态。
"""
from __future__ import annotations

import threading
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

import yaml

BASE_DIR = Path(__file__).resolve().parent.parent
CONFIG_PATH = BASE_DIR / "config.yaml"
TEMPLATE_DEF_DIR = BASE_DIR / "templates_def"
SCRIPTS_DIR = BASE_DIR / "scripts"

_reload_lock = threading.Lock()

# 设置页保存模板时写在文件开头的说明。YAML 库不保留注释，所以由我们自己带上 ——
# 没有这段，人第一次直接打开文件会不知道 04 是哪来的。
TEMPLATE_HEADER = """\
# 目录模板。本文件可以在应用的设置页里改，也可以直接编辑（改完在设置页点一下
# 「重新加载」，或重启服务）。
#
# dirs 里用 / 分隔层级，会在共享盘上建成对应的子目录。
# entries 是卡片和详情页上的快捷入口：label 是显示的名字，path 必须是 dirs
# 里存在的目录（设置页会校验）。
"""


@dataclass
class TemplateDef:
    """目录模板定义（来自 templates_def/*.yaml）。"""

    name: str
    dirs: list[str] = field(default_factory=list)
    marker_dir: str = ""
    entries: list[dict[str, str]] = field(default_factory=list)
    delivery_dir: str = ""
    daily_report_dir: str = ""
    meeting_minutes_dir: str = ""
    source: str = ""          # 来源文件名，设置页保存时要用

    @classmethod
    def load(cls, path: Path) -> "TemplateDef":
        data: dict[str, Any] = yaml.safe_load(path.read_text(encoding="utf-8-sig")) or {}
        return cls(
            name=data.get("name") or path.stem,
            dirs=[str(d) for d in (data.get("dirs") or [])],
            marker_dir=data.get("marker_dir") or "",
            entries=[
                {"label": str(e.get("label", "")), "path": str(e.get("path", ""))}
                for e in (data.get("entries") or [])
                if isinstance(e, dict)
            ],
            delivery_dir=data.get("delivery_dir") or "",
            daily_report_dir=data.get("daily_report_dir") or "",
            meeting_minutes_dir=data.get("meeting_minutes_dir") or "",
            source=path.name,
        )

    def to_yaml(self) -> str:
        body = {
            "name": self.name,
            "dirs": self.dirs,
            "marker_dir": self.marker_dir,
            "entries": [{"label": e["label"], "path": e["path"]} for e in self.entries],
            "delivery_dir": self.delivery_dir,
            "daily_report_dir": self.daily_report_dir,
            "meeting_minutes_dir": self.meeting_minutes_dir,
        }
        return TEMPLATE_HEADER + "\n" + yaml.safe_dump(
            body, allow_unicode=True, sort_keys=False, default_flow_style=False, width=200)

    def save(self) -> Path:
        TEMPLATE_DEF_DIR.mkdir(parents=True, exist_ok=True)
        path = TEMPLATE_DEF_DIR / (self.source or f"{self.name}.yaml")
        # 先写临时文件再替换：写一半断电不会留下一个坏模板，
        # 而坏模板会让「新建项目」整个功能失效。
        tmp = path.with_suffix(".yaml.tmp")
        tmp.write_text(self.to_yaml(), encoding="utf-8")
        tmp.replace(path)
        return path


@dataclass
class Config:
    project_root: str
    archive_dir_format: str
    ignore_top_dirs: list[str]
    host: str
    port: int
    db_path: str
    scan_interval: int
    code_width: int
    stale_warn_days: int
    orphan_min_year: int
    dev_cors: bool = False
    templates: dict[str, TemplateDef] = field(default_factory=dict)

    @property
    def root(self) -> Path:
        return Path(self.project_root)

    def archive_dir_name(self, year: int) -> str:
        return self.archive_dir_format.format(year=year)

    def template(self, name: str) -> TemplateDef:
        if name in self.templates:
            return self.templates[name]
        # V1 只有一套模板；名字对不上时回退到第一套，避免建项目直接失败。
        if self.templates:
            return next(iter(self.templates.values()))
        raise RuntimeError("templates_def/ 下没有任何模板定义")


def _resolve_db_path(raw: str) -> str:
    """算出库文件的绝对路径。

    留空或写相对路径时，都按「项目目录下」解释 —— 换机器部署时 config.yaml
    里就不用改任何绝对路径，整个文件夹拷过去直接能跑。
    """
    raw = (raw or "").strip().strip('"')
    if not raw:
        return str(BASE_DIR / "data" / "app.db")
    if raw.startswith("\\\\") or raw.startswith("//"):
        # 库放共享盘上必坏：SMB 文件锁 + 百度网盘同步会同时读写同一个文件。
        # 与其悄悄改掉，不如直接不让服务起来。
        raise RuntimeError(
            f"db_path 不能是共享盘路径（{raw}）。库必须放部署机本地磁盘，"
            "多人同时写共享盘上的 SQLite 会锁库、坏库。")
    p = Path(raw)
    return str(p if p.is_absolute() else BASE_DIR / p)


def _read(data: dict[str, Any]) -> Config:
    return Config(
        project_root=data["project_root"],
        archive_dir_format=data.get("archive_dir_format", "{year} 已完成项目"),
        ignore_top_dirs=[str(x) for x in (data.get("ignore_top_dirs") or [])],
        host=data.get("host", "0.0.0.0"),
        port=int(data.get("port", 8000)),
        db_path=_resolve_db_path(data.get("db_path") or ""),
        scan_interval=int(data.get("scan_interval", 300)),
        code_width=int(data.get("code_width", 2)),
        stale_warn_days=int(data.get("stale_warn_days", 7)),
        orphan_min_year=int(data.get("orphan_min_year") or date.today().year),
        dev_cors=bool(data.get("dev_cors", False)),
    )


def _load_templates(cfg: Config) -> None:
    cfg.templates.clear()
    for p in sorted(TEMPLATE_DEF_DIR.glob("*.yaml")):
        try:
            tpl = TemplateDef.load(p)
        except (OSError, yaml.YAMLError):
            # 一个模板文件坏了不该让整个服务起不来 —— 跳过它，其余照常。
            continue
        cfg.templates[tpl.name] = tpl


def load_config() -> Config:
    data: dict[str, Any] = yaml.safe_load(CONFIG_PATH.read_text(encoding="utf-8-sig")) or {}
    cfg = _read(data)
    _load_templates(cfg)
    return cfg


CONFIG = load_config()


def reload_config() -> Config:
    """重新读 config.yaml 和 templates_def/，原地更新 CONFIG。

    host/port/db_path 这几个是启动参数，改了也不会生效（服务已经在监听、
    库连接已经建好），设置页里不暴露它们。
    """
    with _reload_lock:
        fresh = load_config()
        for f in ("archive_dir_format", "ignore_top_dirs", "scan_interval",
                  "code_width", "stale_warn_days", "orphan_min_year", "project_root"):
            setattr(CONFIG, f, getattr(fresh, f))
        CONFIG.templates.clear()
        CONFIG.templates.update(fresh.templates)
        return CONFIG


# ---------------------------------------------------------------------------
# 写回 config.yaml。
#
# 只改设置页暴露的那几个键，逐行替换，其余行（包括所有注释）原样保留。
# 用 yaml.safe_dump 整体重写会把文件里的注释全部抹掉，那些注释是给以后
# 接手的人看的，比省几行代码值钱。
# ---------------------------------------------------------------------------

_SCALAR_KEYS = {"scan_interval", "stale_warn_days", "orphan_min_year", "code_width"}


def save_settings(changes: dict[str, Any]) -> None:
    text = CONFIG_PATH.read_text(encoding="utf-8-sig")
    lines = text.splitlines()
    todo = {k: v for k, v in changes.items() if k in _SCALAR_KEYS}
    if not todo:
        return

    for i, line in enumerate(lines):
        stripped = line.lstrip()
        if not stripped or stripped.startswith("#"):
            continue
        key = stripped.split(":", 1)[0].strip()
        if key in todo:
            lines[i] = f"{key}: {todo.pop(key)}"

    # 文件里原本没有的键，追加到末尾
    for k, v in todo.items():
        lines.append(f"{k}: {v}")

    tmp = CONFIG_PATH.with_suffix(".yaml.tmp")
    tmp.write_text("\n".join(lines) + "\n", encoding="utf-8")
    tmp.replace(CONFIG_PATH)
