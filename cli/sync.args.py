"""sync.py 的命令行参数。"""

from __future__ import annotations

import argparse


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        description="跑一次完整同步：先按 model→line→best→tr 拉到最新，再推待推送的 line / tr")
    ap.add_argument("--db", help="记忆库文件（默认取 ZHSUB_HOME 下的库）")
    selection = ap.add_mutually_exclusive_group()
    selection.add_argument("--model", action="append", dest="models", default=[],
                           help="只同步这个翻译模型（名称或 model id，可重复）")
    selection.add_argument("--all-models", action="store_true",
                           help="同步所有已启用的翻译模型（默认只同步本机已有模型）")
    return ap
