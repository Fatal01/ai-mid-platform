# scripts/_lib —— 脚本共用的工具。
#
# 以 _ 开头，所以引擎扫描时会跳过它，不会把它当成一个脚本。
# 脚本里这样用（PYTHONPATH 已由引擎指到 scripts/）：
#
#     from _lib import io, llm, pdf
