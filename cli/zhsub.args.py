"""zhsub.py（主入口）的命令行参数。"""

from __future__ import annotations

import argparse


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(add_help=True)
    ap.add_argument("files", nargs="*")
    ap.add_argument("--srt-only", action="store_true", help="只生成 .zh.srt")
    ap.add_argument("--video-only", action="store_true", help="只生成烧字幕成片")
    ap.add_argument("--both", action="store_true", help="字幕 + 成片都要")
    ap.add_argument("--no-translate", action="store_true")
    ap.add_argument("--redo", action="store_true", help="忽略缓存与已生成标记，重算")
    ap.add_argument("--recursive", action="store_true", help="文件夹向下递归扫描")
    ap.add_argument("--no-memory", action="store_true",
                    help="不用 SQLite 翻译记忆库（所有行重新翻）")
    ap.add_argument("--memory-report", action="store_true",
                    help="只打印翻译记忆库统计（各引擎条数 / 平均分）后退出")
    ap.add_argument("--fix-scores", action="store_true",
                    help="给记忆库里缺分的译文补 CometKiwi 分后退出")
    ap.add_argument("--polish", default="",
                    help="再用一个引擎复译质量最差的那批行（比例见 --polish-pct，如 --polish cat_translate）")
    ap.add_argument("--polish-pct", type=float, default=10,
                    help="--polish 复译的比例（默认 10 = 质量最差那 10%%）")
    ap.add_argument("--fast", action="store_true",
                    help="快速模式：模型表主力 + 等权随机补位，再抽 1 路复译质量最差那 10%% 的行")
    ap.add_argument("--engines", default="",
                    help="本次只用这几个引擎，逗号分隔（如 galtransl,hy_mt,qwen3,nllb）")
    ap.add_argument("--clean-work", action="store_true",
                    help="删掉 work 目录里残留的 audio.wav（字幕缓存不动）后退出")
    ap.add_argument("--skip-done", action="store_true",
                    help="已有 .zh.srt 就跳过（默认不跳，总是重算并用新结果覆盖）")
    ap.add_argument("--no-isolate", action="store_true",
                    help="整批共用一个进程（默认每个视频单独起进程，显存/状态不互相污染）")
    ap.add_argument("--print-models", action="store_true",
                    help="打印每个模型解析到的文件后退出")
    ap.add_argument("--child", action="store_true", help=argparse.SUPPRESS)
    return ap
