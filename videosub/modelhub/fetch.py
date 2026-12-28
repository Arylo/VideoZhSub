"""按 adapters/*.json + 适配器下载模型（下载细节在 download.py）。

真正「怎么下、下什么」由每个模型的适配器决定（adapters/<slug>.py 的 fetch()），
这里只负责：默认跳过已存在的（force 时重新下载覆盖）、批量跑、记失败数。
"""

from __future__ import annotations

from ..utils.log import get_logger
from . import catalog, resolve
from . import adapters


def fetch_one(name: str, log=None, dry_run: bool = False, force: bool = False) -> bool:
    """下载一个模型。已经存在的默认跳过，force 时重新下载覆盖。返回是否最终可用。"""
    if log is None:
        log = get_logger("下载")
    key = catalog.canonical(name)
    if key is None:
        log.warn(f"跳过：{name}，catalog 里没有")
        return False
    meta = catalog.MODELS[key]
    label = meta["label"]
    if meta.get("status", "ok") != "ok":
        log.warn(f"跳过：{label}，catalog 标了 disabled（{meta.get('note', '')}）")
        return False

    target = resolve.target_path(key)
    if resolve.resolve(key) is not None and not force:
        log.info(f"已存在，跳过：{label} {target}")
        return True

    ok = adapters.get(key).fetch(log=log, dry_run=dry_run, force=force)
    return bool(ok)


def fetch(names: list[str], log=None, dry_run: bool = False, force: bool = False) -> int:
    """下载这一批模型。默认跳过已存在，force 重新下载覆盖。返回失败的个数。"""
    if log is None:
        log = get_logger("下载")
    bad = 0
    for name in names:
        try:
            if not fetch_one(name, log=log, dry_run=dry_run, force=force):
                bad += 1
        except Exception as exc:  # noqa: BLE001
            log.error(f"下载失败：{name}：{exc}")
            bad += 1
    if bad:
        log.error(f"下载结束：失败 {bad} 个")
    else:
        log.info("下载完成：失败 0 个")
    return bad
