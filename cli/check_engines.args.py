"""check_engines.py 的命令行参数。"""

from __future__ import annotations

import argparse


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description="逐个引擎体检：加载 + 翻 3 句 + 测速")
    ap.add_argument("--engines", default="", help="只测这几个（逗号分隔）")
    ap.add_argument("--disable-bad", action="store_true",
                    help="跑不起/不可用的在 adapters/*.json 里标 status: disabled")
    return ap
