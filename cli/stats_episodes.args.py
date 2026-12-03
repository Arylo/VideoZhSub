"""stats_episodes.py 的命令行参数。"""

from __future__ import annotations

import argparse


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description="跨集统计（成功率 / 均分 / 标准差）")
    ap.add_argument("--glob", default="*25-sai*", help="work 目录名的通配（默认 25-sai 系列）")
    ap.add_argument("--db", default="", help="记忆库路径（默认在 ZHSUB_HOME/cache 下）")
    ap.add_argument("--csv", default="", help="把明细导到 CSV")
    ap.add_argument("--no-db-table", action="store_true", help="不打印「全库」那张表")
    return ap
