"""本机体检：数据目录 / 数据库迁移 / 六类模型 / ffmpeg —— 一次看清缺什么。

    python cli/doctor.py            # 体检；有缺的退出码 1
    python cli/doctor.py --db x.db  # 迁移那一节查指定库

数据库检查使用只读连接，角色检查只解析模型文件。
目录权限检查会创建缺失的数据目录，并写入自动清理的临时文件。
主管线启动时只硬性检查「迁移 + 六类模型」，这个命令把 ffmpeg / 目录权限也一起看了，
出问题先跑它，比看主流程的报错快。
"""

from __future__ import annotations

import sys
import tempfile
from contextlib import closing
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import _args  # noqa: E402  （cli/_args.py）

from videosub import modelhub  # noqa: E402
from videosub.db import migrate  # noqa: E402
from videosub.db import sqlite as db  # noqa: E402
from videosub.services import db_file  # noqa: E402
from videosub.utils import env, util  # noqa: E402

MIN_PY = (3, 10)

def _mark(ok: bool) -> str:
    return "OK  " if ok else "缺失"

def check_python() -> bool:
    need = f"{MIN_PY[0]}.{MIN_PY[1]}"
    ok = sys.version_info >= MIN_PY
    print(f"  {_mark(ok)} Python {sys.version.split()[0]}（需要 >= {need}）")
    return ok

def check_home() -> bool:
    home = env.data_dir()
    try:
        home.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryFile(dir=home, prefix=".doctor-") as probe:
            probe.write(b"ok")
            probe.flush()
    except OSError as exc:
        print(f"  {_mark(False)} 数据目录 {home}（{exc.strerror or exc}）")
        return False
    print(f"  {_mark(True)} 数据目录 {home}")
    print(f"       模型目录 {env.data_dir('models')}")
    return True

def check_migrations(path: Path) -> bool:
    """库还没建不算失败（新机器第一次跑主流程才建）。"""
    if not path.is_file():
        print(f"  {_mark(True)} 迁移：库还没建（{path}），第一次跑主流程会建")
        return True
    with closing(db.connect_readonly(path)) as conn:
        states = migrate.status(conn)
    bad = {name: state for name, state in states.items() if state != "applied"}
    print(f"  {_mark(not bad)} 迁移 {len(states) - len(bad)}/{len(states)} 已执行（{path}）")
    for name, state in bad.items():
        print(f"       {state:8} {name}")
    if bad:
        print("       跑一遍：python cli/migrate.py")
    return not bad

def check_roles() -> bool:
    states = modelhub.role_status()
    bad = [label for role, label in modelhub.REQUIRED_ROLES if not states[role]]
    print(f"  {_mark(not bad)} 六类模型各至少一个（{modelhub.resolve.models_dir()}）")
    for role, label in modelhub.REQUIRED_ROLES:
        got = " + ".join(states[role]) or "✗ 一个都没有"
        print(f"       {label:4}（{role:9}）{got}")
    if bad:
        print(f"       缺：{'、'.join(bad)}；文件名按 videosub/modelhub/adapters/*.json 的 pattern")
    return not bad

def check_tools() -> bool:
    try:
        ffmpeg = util.find_tool("ffmpeg")
        ffprobe = util.find_ffprobe(ffmpeg)
    except SystemExit as exc:      # find_tool 用 SystemExit 报「找不到」
        print(f"  {_mark(False)} {exc}")
        return False
    print(f"  {_mark(True)} ffmpeg  {ffmpeg}")
    print(f"       ffprobe {ffprobe}")
    return True

def main() -> int:
    opts = _args.parser_for(__file__).parse_args()
    path = Path(opts.db).expanduser() if opts.db else db_file.path()

    results = {}
    print("[运行环境]")
    results["Python"] = check_python()
    results["数据目录"] = check_home()
    results["ffmpeg"] = check_tools()

    print("\n[数据库]")
    try:
        results["迁移"] = check_migrations(path)
    except Exception as exc:       # 库文件坏了 / 权限不足：别让体检本身崩
        print(f"  {_mark(False)} 迁移：读不了库（{exc}）")
        results["迁移"] = False

    print("\n[模型]")
    results["六类模型"] = check_roles()

    bad = [name for name, ok in results.items() if not ok]
    print("\n" + ("体检通过：可以跑主管线。" if not bad
                  else "有需要处理的项目：" + "、".join(bad)))
    return 0 if not bad else 1

if __name__ == "__main__":
    raise SystemExit(main())
