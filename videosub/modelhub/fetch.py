"""按 adapters/*.json + 适配器下载模型（下载细节在 download.py / convert.py）。

真正「怎么下、下什么」由每个模型的适配器决定（adapters/<slug>.py 的 fetch()），
这里只负责：跳过已存在的、批量跑、记失败数。
"""

from __future__ import annotations

from . import catalog, resolve
from . import adapters


def fetch_one(name: str, log=print, dry_run: bool = False, step: str = "all") -> bool:
    """下载一个模型。已经存在的跳过。返回是否最终可用。"""
    key = catalog.canonical(name)
    if key is None:
        log(f"[skip] {name}: catalog 里没有")
        return False
    meta = catalog.MODELS[key]
    label = meta["label"]
    if meta.get("status", "ok") != "ok":
        log(f"[skip] {label}: catalog 标了 disabled（{meta.get('note', '')}）")
        return False

    target = resolve.target_path(key)
    if resolve.resolve(key) is not None:
        log(f"[skip] {label}: 已存在 {target}")
        return True

    ok = adapters.get(key).fetch(log=log, dry_run=dry_run, step=step)
    return bool(ok)


def fetch(names: list[str], log=print, dry_run: bool = False, step: str = "all") -> int:
    """下载一批。返回失败的个数。"""
    if not names:
        names = catalog.translate_engines()
    bad = 0
    for name in names:
        try:
            if not fetch_one(name, log=log, dry_run=dry_run, step=step):
                bad += 1
        except Exception as exc:  # noqa: BLE001
            log(f"[fail] {name}: {exc}")
            bad += 1
    log(f"ALL DONE  (失败 {bad} 个)")
    return bad
