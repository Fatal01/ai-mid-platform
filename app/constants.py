"""阶段、状态、以及共享盘垃圾文件过滤规则。"""
from __future__ import annotations

import re

# 主线阶段。不做状态机 —— 施工阶段照样会回头改方案，硬性流转只会逼人乱填。
#
# 需求文档正文写的是 6 段，但报价和签合同在流程里是两道实打实的关口
# （盘上 05 报价单 和 01 项目输入（含合同）是两个独立目录），拆开才看得出
# 「方案给了但还没报价」和「报了但合同没签」的区别。已确认按 7 段做。
STAGES: list[str] = [
    "需求确认",
    "方案设计",
    "报价投标",
    "合同签订",
    "进场施工",
    "验收竣工",
    "项目结算",
]

# 归档不占阶段格子：归档后项目照样能改（需求确认过），
# 如果归档是一个阶段值，人改一下阶段就把归档状态顶掉了。
# 归档是 project.archived 这个独立标记。

# 并行状态。「未启动」用于启动日期还没到的项目（盘上有 20260901、20260902
# 这种未来启动日），不参与超时变黄。
STATUS_NOT_STARTED = "未启动"
STATUS_NORMAL = "正常"
STATUS_PAUSED = "暂停搁置"
STATUS_LOST = "已流失"
STATUSES: list[str] = [STATUS_NOT_STARTED, STATUS_NORMAL, STATUS_PAUSED, STATUS_LOST]

# 收付款方向与类型
PAY_DIRECTIONS = ["收", "付"]
PAY_TYPES = ["预付款", "进度款", "尾款", "其他"]

# 目录名格式：<编号> <启动日期YYYYMMDD> <项目名>
DIR_NAME_RE = re.compile(r"^(\d{2,4})\s+(\d{8})\s+(.+)$")
# 只有编号没有日期的目录（历史遗留，如 2027/欧杰科技20周年庆 连编号都没有）
DIR_CODE_ONLY_RE = re.compile(r"^(\d{2,4})\s+(.+)$")

# ---------------------------------------------------------------------------
# 共享盘垃圾过滤。
#
# 这块盘在被百度网盘单向同步上云，盘上已经存在 .tmp$$ 残留和「副本 2(1).pdf」
# 这类冲突产物。不过滤会让「最近动态」被同步动作污染 —— 同步客户端摸一下文件，
# 应用就以为项目有进展，整张表全刷成「刚刚更新」，这一列就废了。
# ---------------------------------------------------------------------------
IGNORE_NAMES: set[str] = {
    "desktop.ini",
    "thumbs.db",
    ".ds_store",
    "project.json",   # 应用自己写的标记文件，不算人的动作
}

IGNORE_DIR_NAMES: set[str] = {
    ".cache",
    ".baidu",
    "__pycache__",
}

_GARBAGE_PATTERNS = [
    re.compile(r"\.tmp\$\$$", re.I),           # 同步写一半的残留
    re.compile(r"\(\d+\)\.[^.]+$"),            # 文件(1).pdf —— 冲突产物
    re.compile(r"\s副本(\s\d+)?(\.[^.]+)?$"),   # xxx 副本 / xxx 副本 2
    re.compile(r"^~\$"),                       # Office 锁文件
    re.compile(r"\.crdownload$", re.I),
    re.compile(r"\.part$", re.I),
]


def is_garbage(name: str) -> bool:
    """是否为同步/系统垃圾，应在扫描与「最近动态」计算中忽略。"""
    low = name.lower()
    if low in IGNORE_NAMES or low in IGNORE_DIR_NAMES:
        return True
    return any(p.search(name) for p in _GARBAGE_PATTERNS)


DATE_DIR_RE = re.compile(r"(\d{8})")


def extract_date_prefix(name: str) -> str | None:
    """从「20260807 初版提案」提取「20260807」。"""
    m = DATE_DIR_RE.search(name)
    if not m:
        return None
    s = m.group(1)
    # 粗校验，挡掉明显不是日期的 8 位数字
    if not ("1900" <= s[:4] <= "2999" and "01" <= s[4:6] <= "12" and "01" <= s[6:8] <= "31"):
        return None
    return s
