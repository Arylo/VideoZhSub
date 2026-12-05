"""migrate.py 的命令行参数。"""

from __future__ import annotations

import argparse


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description="执行或只读检查 SQLite 迁移（默认执行未完成的迁移）")
    ap.add_argument("--db", help="指定库文件（默认 <ZHSUB_HOME>/cache/zhsub.db）")
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--status", action="store_true", help="只读列出 applied/pending/changed/missing 状态")
    mode.add_argument("--check", action="store_true", help="只读检查全部迁移；未完成或不一致时退出码为 1")
    return ap
