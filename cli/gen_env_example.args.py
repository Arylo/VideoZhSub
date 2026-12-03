"""gen_env_example.py 的命令行参数。"""

from __future__ import annotations

import argparse


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description="按 videosub/utils/env.py 的 SPEC 生成 .env.example")
    ap.add_argument("--check", action="store_true", help="只检查是否与 SPEC 一致，不写文件")
    return ap
