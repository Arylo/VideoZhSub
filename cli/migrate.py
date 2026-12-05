"""跑迁移 / 看迁移状态（库文件默认 `<ZHSUB_HOME>/cache/zhsub.db`）。

    python cli/migrate.py             # 跑掉还没跑的迁移（主流程启动时也会自动跑一遍）
    python cli/migrate.py --status    # 只读：每个迁移文件是跑过、待跑、内容变了还是文件缺失
    python cli/migrate.py --check     # 只读检查；没跑全 / 对不上就退出码 1（CI、脚本用）

`--status` / `--check` 不建表、不改库，新机器上库还没建时也不会凭空建一个。
"""

from __future__ import annotations

import sqlite3
import sys
from contextlib import closing
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import _args  # noqa: E402  （cli/_args.py）

from videosub.db import migrate  # noqa: E402
from videosub.db import sqlite as db  # noqa: E402
from videosub.services import db_file  # noqa: E402


def _report(path: Path, strict: bool) -> int:
    """只读列出状态；strict（--check）时任何非 applied 都算失败。"""
    print(f"库: {path}")
    if not path.is_file():
        print("  还没建库（第一次跑主流程或 `python cli/migrate.py` 时自动建）")
        return 1 if strict else 0
    with closing(db.connect_readonly(path)) as conn:
        states = migrate.status(conn)
    for name, state in states.items():
        print(f"  {state:8} {name}")
    ready = all(state == "applied" for state in states.values())
    return int(strict and not ready)

def main() -> int:
    opts = _args.parser_for(__file__).parse_args()
    path = Path(opts.db).expanduser() if opts.db else db_file.path()

    try:
        if opts.status or opts.check:
            return _report(path, strict=opts.check)
        db.prepare(path, log=print)
    except (OSError, sqlite3.Error, SystemExit) as exc:
        print(f"迁移命令失败：{exc}", file=sys.stderr)
        return 1
    print("迁移已全部执行，账本核对通过。")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
