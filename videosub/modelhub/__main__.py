"""命令行：python -m videosub.modelhub <list|resolve|verify|fetch>"""

from __future__ import annotations

import argparse
import json
import sys

from videosub.services import models_db

from .. import modelhub
from . import adapters, catalog, fetch, resolve


def cmd_list(args) -> int:
    rows = []
    for name in (args.engines or list(catalog.MODELS)):
        key = catalog.canonical(name)
        if key is None:
            print(f"  未知模型: {name}", file=sys.stderr)
            continue
        meta = catalog.MODELS[key]
        path = resolve.resolve(key)
        rows.append({"engine": key, "label": meta["label"],
                     "role": ",".join(meta.get("roles", [])),
                     "status": meta.get("status", "ok"), "file": meta["files"][0],
                     "path": str(path) if path else None})
    if args.role:
        rows = [r for r in rows if args.role in r["role"].split(",")]
    if args.missing:
        rows = [r for r in rows if not r["path"]]
    if args.json:
        print(json.dumps(rows, ensure_ascii=False, indent=2))
        return 0
    print(f"{'eng':16} {'role':9} {'状态':5} {'文件 / 路径'}")
    for r in rows:
        state = "OK" if r["path"] else ("禁用" if r["status"] != "ok" else "缺失")
        print(f"{r['engine']:16} {r['role']:9} {state:5} {r['path'] or r['file']}")
    return 0


def cmd_resolve(args) -> int:
    for name in args.engines or ["asr", "aligner", "vad", "gemma3_4b"]:
        key = catalog.canonical(name)
        if key is None:
            print(f"{name}: catalog 里没有", file=sys.stderr)
            return 2
        path = resolve.resolve(key)
        if not path:
            print(f"{key}: 缺失（期望 {catalog.MODELS[key]['files'][0]}，"
                  f"放在 {resolve.models_dir()}）", file=sys.stderr)
            return 1
        print(f"{key}: {path}")
    return 0


def cmd_verify(args) -> int:
    """自检：adapters/*.json ↔ 同名 .py ↔ 磁盘 三方是否一致。"""
    import fnmatch

    problems = []
    for name, meta in catalog.MODELS.items():
        fname = meta["files"][0]
        if not any(fnmatch.fnmatch(fname.lower(), p.lower()) for p in meta["pattern"]):
            problems.append(f"{name}: files[0]={fname} 不匹配自己的 pattern={meta['pattern']}")
        if meta.get("status") == "disabled" and not meta.get("note"):
            problems.append(f"{name}: disabled 但没写 note")
        if not meta.get("roles"):
            problems.append(f"{name}: 没有 roles")
        try:
            adapters.get(name)
        except Exception as exc:  # noqa: BLE001
            problems.append(f"{name}: 适配器实例化失败（{exc}）")
    if not catalog.clean_engines():
        problems.append("没有任何模型带 clean 角色（清洗会跑不起来）")
    for item in adapters.missing_files():
        problems.append(f"缺适配器文件: adapters/{item.split(' → ')[-1]}")

    root = resolve.models_dir()
    known = [p.lower() for meta in catalog.MODELS.values() for p in meta["pattern"]]
    orphans = []
    if root.is_dir():
        for entry in sorted(root.iterdir()):
            if entry.is_dir():
                continue
            low = entry.name.lower()
            if entry.suffix.lower() in (".gguf", ".bin") and \
                    not any(fnmatch.fnmatch(low, p) for p in known):
                orphans.append(entry.name)

    gone = [f"{n}: 期望 {catalog.MODELS[n]['files'][0]}"
            for n in catalog.MODELS
            if catalog.MODELS[n].get("status", "ok") == "ok" and resolve.resolve(n) is None]

    print(f"模型定义   : {len(catalog.MODELS)} 个 adapters/*.json（启用 {len(catalog.enabled())}，"
          f"禁用 {len(catalog.MODELS) - len(catalog.enabled())}）")
    print("角色       : " + " / ".join(f"{r}×{len(v)}" for r, v in sorted(catalog.roles().items())))
    print(f"适配器     : {len(catalog.MODELS) - len(adapters.missing_files())} 个 .py"
          f"（文件名 = label 转 slug，与 .json 同名）")
    print(f"模型目录: {root}")
    if problems:
        print("\n[配置问题]")
        for p in problems:
            print("  -", p)
    if gone:
        print("\n[缺失]")
        for g in gone:
            print("  -", g)
    if orphans:
        print("\n[孤儿文件（catalog 不认识，可能是旧版或手动放的）]")
        for o in orphans:
            print("  -", o)
    print("\n角色覆盖   :")
    states = modelhub.role_status()
    for role, label in modelhub.REQUIRED_ROLES:
        got = states[role]
        print(f"  {label:6}({role:9}) "
              + (" + ".join(got) if got else "✗ 一个都没有"))
    gone_roles = [label for role, label in modelhub.REQUIRED_ROLES if not states[role]]
    ok = not problems and not gone and not gone_roles
    print("\n" + ("OK：catalog 自洽且启用的模型都在" if ok else "有需要处理的项目（见上）"))
    return 0 if ok else 1


def cmd_db_sync(args) -> int:
    stats = models_db.sync(log=print)
    return 0 if stats["missing"] == 0 else 1


def cmd_db_list(args) -> int:
    rows = models_db.missing() if getattr(args, "missing", False) else models_db.rows()
    role = getattr(args, "role", "")
    if role:
        rows = [r for r in rows if role in (r["role"] or "")]
    if not rows:
        empty = not models_db.rows()
        print("(库里没有记录，先跑 python -m videosub.modelhub db sync)" if empty
              else "(没有符合条件的记录)")
        return 1 if empty else 0
    print(f"{'name':16} {'role':20} {'状态':6} {'model id':10} {'大小GB':>8}  路径")
    for r in rows:
        state = {"ok": "OK", "pending": "待体检", "error": "体检失败",
                 "disabled": "禁用", "missing": "缺失"}.get(r["status"], r["status"])
        gb = f"{r['bytes'] / 1e9:8.2f}" if r["bytes"] else "       -"
        print(f"{r['name']:16} {r['role']:20} {state:6} {(r['id'] or '-')[:8]:10} {gb}  "
              f"{r['path'] or '-'}")
    print()
    print(f"共 {len(rows)} 条；库: {models_db.db_path()}")
    return 0


def cmd_db_fast(args) -> int:
    if args.set:
        final = models_db.set_fast(args.set)
        print("快速模式固定主力:", " + ".join(final) or "(空)")
        return 0
    picked = models_db.fast_engines()
    print(f"模型表: {models_db.db_path()}")
    print("快速模式固定主力（is_fast=1 且 role 含 translate）:",
          " + ".join(picked) or "(未设置)")
    print()
    print("可选：python -m videosub.modelhub db fast --set hy_mt galtransl")
    return 0


def cmd_fetch(args) -> int:
    names = list(args.engines)
    if args.all or not names:
        names = catalog.translate_engines()
    bad = fetch.fetch(names, dry_run=args.dry_run, force=args.force)
    return 1 if bad else 0


def cmd_db(args) -> int:
    if args.action == "sync":
        return cmd_db_sync(args)
    if args.action == "fast":
        return cmd_db_fast(args)
    if args.action == "missing":
        args.missing = True
    return cmd_db_list(args)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m videosub.modelhub",
                                 description="模型清单 / 解析 / 下载 / 自检")
    sub = ap.add_subparsers(dest="cmd")

    p = sub.add_parser("list", help="列出支持哪些模型、现在解析到哪个文件")
    p.add_argument("engines", nargs="*")
    p.add_argument("--json", action="store_true")
    p.add_argument("--missing", action="store_true", help="只列缺失的")
    p.add_argument("--role", default="", help="translate / clean / asr / score …")
    p.set_defaults(func=cmd_list)

    p = sub.add_parser("resolve", help="打印某个模型解析到的路径")
    p.add_argument("engines", nargs="*")
    p.set_defaults(func=cmd_resolve)

    p = sub.add_parser("verify", help="自检 catalog 与磁盘是否一致")
    p.set_defaults(func=cmd_verify)

    p = sub.add_parser("db", help="模型表（SQLite 快照）：sync / list / fast")
    p.add_argument("action", choices=["sync", "list", "missing", "fast"])
    p.add_argument("--missing", action="store_true", help="只看缺失的")
    p.add_argument("--role", default="", help="translate / clean / asr / score …")
    p.add_argument("--set", nargs="*", metavar="ENGINE",
                   help="（fast）重设快速模式固定主力，其余清零")
    p.set_defaults(func=cmd_db)

    p = sub.add_parser("fetch", help="下载模型（默认所有启用的翻译引擎）")
    p.add_argument("engines", nargs="*")
    p.add_argument("--all", action="store_true", help="所有启用的翻译引擎")
    p.add_argument("--dry-run", action="store_true", help="只打印计划")
    p.add_argument("--force", action="store_true", help="重新下载并覆盖已有模型")
    p.set_defaults(func=cmd_fetch)

    args = ap.parse_args(argv)
    if not getattr(args, "func", None):
        ap.print_help()
        return 2
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
