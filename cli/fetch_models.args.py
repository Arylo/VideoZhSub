"""fetch_models.py 的命令行参数。"""

from __future__ import annotations

import argparse


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description="下载模型（清单在 videosub/modelhub/catalog.py）")
    ap.add_argument("engines", nargs="*", help="catalog 里的模型名（不写 = 所有启用的翻译引擎）")
    ap.add_argument("--all", action="store_true", help="所有启用的翻译引擎")
    ap.add_argument("--dry-run", action="store_true", help="只打印计划，不下载")
    return ap
