"""doctor.py 的命令行参数。"""

from __future__ import annotations

import argparse


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        description="本机体检：数据目录 / 迁移 / 六类模型 / ffmpeg（缺东西退出码 1）",
        epilog="数据库只读；目录权限检查会创建缺失的数据目录，并写入自动清理的临时文件。")
    ap.add_argument("--db", help="迁移那一节查这个库文件（默认 <ZHSUB_HOME>/cache/zhsub.db）")
    return ap
