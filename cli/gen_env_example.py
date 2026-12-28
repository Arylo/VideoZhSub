"""按 videosub/utils/env.py 的 SPEC 生成 .env.example（改模板 = 改 SPEC，别手改生成物）。

用法：
    python cli/gen_env_example.py            # 覆盖 .env.example
    python cli/gen_env_example.py --check    # 只比对，不一致就退出码 1（给 CI / pre-commit 用）
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import _args  # noqa: E402  （cli/_args.py）

from videosub.utils import env  # noqa: E402
from videosub.utils.log import get_logger, run_cli  # noqa: E402

TARGET = ROOT / ".env.example"
log = get_logger("环境")


def main() -> int:
    args = _args.parser_for(__file__).parse_args()

    text = env.render_env_example()
    old = TARGET.read_text(encoding="utf-8") if TARGET.is_file() else ""
    if args.check:
        if old == text:
            log.info(f"{TARGET.name} 与 videosub/utils/env.py 的 SPEC 一致")
            return 0
        log.error(f"{TARGET.name} 和 SPEC 不同，跑 python cli/gen_env_example.py 重新生成")
        return 1
    if old == text:
        log.info(f"{TARGET.name} 已经是最新的")
        return 0
    TARGET.write_text(text, encoding="utf-8")
    log.info(f"写入 {TARGET.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(run_cli(main))
