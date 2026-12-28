"""管流程：什么时候拉、什么时候推、失败后怎么降级。

每个流都先用 ``/sync/stat`` 问“本地已确认的位置之后的下一条 rev 是什么”，
只有本地账本里没有这条 rev 才分页拉完整条并一次性应用。
所有会改本地库的同步动作都拿同一把同步锁，避免多个线程或进程交错推进。
"""

from __future__ import annotations

import os
import threading
import time
from contextlib import contextmanager

from filelock import FileLock

from .push_remote_reject import RejectRun
from ..services import remote
from ..services.memory import Memory
from ..utils.log import get_logger

log = get_logger("同步")

_HELD = threading.local()
_THREAD_LOCKS: dict[str, threading.Lock] = {}
_THREAD_LOCKS_GUARD = threading.Lock()


def _thread_lock(path: str) -> threading.Lock:
    """同一个锁文件在进程内共享一把线程锁；首次用到才创建。"""
    with _THREAD_LOCKS_GUARD:
        lock = _THREAD_LOCKS.get(path)
        if lock is None:
            lock = threading.Lock()
            _THREAD_LOCKS[path] = lock
        return lock


@contextmanager
def sync_lock(mem: Memory):
    """同一个本地库的同步动作串行；同线程可重入，跨线程与跨进程都互斥。"""
    path = os.path.normcase(os.path.realpath(
        f"{getattr(mem, 'path', 'zhsub.db')}.sync.lock"))
    held = getattr(_HELD, "paths", None)
    if held is None:
        held = set()
        _HELD.paths = held
    if path in held:
        yield
        return
    with _thread_lock(path), FileLock(path):
        held.add(path)
        try:
            yield
        finally:
            held.discard(path)


# 只保护配额提示的“检查条件→置位→输出”以及 _reset 清零，不包裹网络或 sync_lock。
_NOTICE_LOCK = threading.Lock()


def _reset(mem: Memory) -> None:
    mem.transport_ok = False
    mem.tr_written = False
    mem.push_failed = False
    mem.sync_conflicts = {}
    mem.sync_deferred = set()
    with _NOTICE_LOCK:
        mem.quota_exceeded = False
        mem.quota_notice_shown = False


def quota_notice() -> str:
    """配额耗尽时唯一的人读提示；纯字符串，不读写状态。"""
    return (
        "D1 每日免费配额已用尽（写入或读取配额）。\n"
        "本轮同步已停止；已有本地翻译不受影响，未同步的数据保留在本机，已成功写回、且本轮未再被本地改动的行不重传；之后本地新版本会按既有规则再次同步。\n"
        "免费配额在 UTC 00:00（北京时间 08:00）重置。重置后请运行 python cli/sync.py 续传；默认同步本机已安装的翻译引擎；若原次使用了 --fast、--engines 等非默认模型范围，请用 --model 指定对应模型（或用 --all-models 同步全部翻译模型）；若原次通过 --db 指定数据库，请带上相同的 --db；若原次通过 ZHSUB_HOME 切换了数据库，请在相同的 ZHSUB_HOME 下运行。仅重跑主程序在视频全部已完成或被跳过（如 --skip-done）时不会补推待推译文。程序不会自动等待或重试。"
    )


def quota_notice_once(mem: Memory | None) -> None:
    """幂等兜底：本轮首次真正需要输出时才打印完整提示；同进程多线程最多一次。"""
    if mem is None:
        return
    with _NOTICE_LOCK:
        if not mem.quota_exceeded or mem.quota_notice_shown:
            return
        mem.quota_notice_shown = True
        log.warn(quota_notice())


def _mark_stopped(mem: Memory, exc: Exception) -> None:
    """只置停手状态，不打印；只由 _sync_guard 在持有 sync_lock 时调用一次。"""
    mem.transport_ok = False
    mem.push_failed = True
    if isinstance(exc, remote.QuotaExceededError):
        mem.quota_exceeded = True


class _SyncLockError(RuntimeError):
    """同步锁本身出错（不是临界段里的失败）：不置停手状态，只影响当前这一步。"""


@contextmanager
def _sync_guard(mem: Memory):
    """临界段的异常先在 sync_lock 内定下停手状态，再释放锁并向外传播。"""
    failed = False
    try:
        with sync_lock(mem):
            try:
                yield
            except Exception as exc:  # noqa: BLE001 - 置位后原样抛出给入口
                failed = True
                _mark_stopped(mem, exc)
                raise
    except Exception as exc:  # noqa: BLE001 - 区分锁自身的错误，供入口写日志
        if failed:
            raise
        raise _SyncLockError(f"{type(exc).__name__}: {exc}") from exc


def _log_stop(mem: Memory, what: str, exc: Exception) -> None:
    """入口外层唯一动作：记短日志并幂等兜底提示；不重设停手状态。"""
    if isinstance(exc, remote.QuotaExceededError):
        log.warn(f"{what}：{exc}；本轮不再推送")
    elif isinstance(exc, _SyncLockError):
        after = ("后续同步步骤仍会尝试" if mem.transport_ok and not mem.push_failed
                 else "本轮不再推送")
        log.warn(f"{what}未完成，同步锁不可用（{exc}）；{after}")
    else:
        log.error(f"{what}失败，本轮不再推送：{type(exc).__name__}: {exc}")
    quota_notice_once(mem)


def _fetch_rev(mem: Memory, table: str, model_id: str | None, rev: str) -> tuple[list[dict], str | None]:
    """把一整条 rev 的所有页收进内存；中途失败由调用方丢弃整条。"""
    rows: list[dict] = []
    cursor: str | None = None
    seen: set[str] = set()
    while True:
        page = remote.pull(table, model_id, rev, cursor)
        part = page["rows"]
        rows.extend(part)
        nxt = page["cursor"]
        if nxt is None:
            return rows, page["nextRev"]
        if not part:
            raise remote.RemoteError("pull 返回了空页却仍给 cursor")
        if nxt in seen:
            raise remote.RemoteError("pull.cursor 原地打转")
        seen.add(nxt)
        cursor = nxt


def _walk(mem: Memory, table: str, model_id: str | None = None) -> int:
    """从本地 origin=pull 游标追到该流当前尾部，返回应用的行数。"""
    source = Memory.stream_source(table, model_id)
    local = mem.local_rev(source)
    nxt = remote.stat(table, model_id, local)
    seen: set[str] = set()
    applied = 0
    while nxt is not None:
        if nxt in seen:
            raise remote.RemoteError("stat 的下一条 rev 回到了已处理的编号")
        seen.add(nxt)
        if mem.has_rev(source, nxt):
            # 自己 push 过（或已完整拉过）的编号：账本里已有就确认跳过。
            local = nxt
            nxt = remote.stat(table, model_id, local)
            continue
        rows, after = _fetch_rev(mem, table, model_id, nxt)
        applied += mem.apply_pull(table, model_id, nxt, rows, record=True)
        local = nxt
        nxt = after
    return applied


def startup(mem: Memory | None, models) -> bool:
    """启动同步：model → line → best → 本次实际用到的每个模型 tr。

    所有流都成功才允许本轮推送。失败不抛异常，交给主流程继续翻译。
    """
    if mem is None or mem.conn is None:
        return False
    try:
        with _sync_guard(mem):
            _reset(mem)
            if not remote.enabled():
                return False
            _walk(mem, "model")
            _walk(mem, "line")
            _walk(mem, "best")
            seen: set[str] = set()
            for model_id in models:
                if not isinstance(model_id, str) or not model_id or model_id in seen:
                    continue
                seen.add(model_id)
                _walk(mem, "tr", model_id)
            mem.transport_ok = True
            return True
    except Exception as exc:  # noqa: BLE001 - 同步失败不能挡出字幕
        _log_stop(mem, "启动同步", exc)
        return False


def attach(mem: Memory | None) -> None:
    """子进程不接远端传输：只读写本地库，父进程在子进程退出后统一同步。"""
    if mem is None or mem.conn is None:
        return
    _reset(mem)


def _push_pending(mem: Memory, table: str, model_id: str | None,
                  rejects: RejectRun | None = None) -> int:
    if mem is None or mem.conn is None or not remote.enabled():
        return 0
    if not mem.transport_ok or mem.push_failed:
        return 0
    with _sync_guard(mem):
        if not mem.transport_ok or mem.push_failed:
            return 0
        written = 0
        after = ""
        pushed = False
        while True:
            if table == "line":
                rows = mem.pending_lines(after, remote.PUSH_CHUNK)
            else:
                rows = mem.pending_trs(str(model_id), after, remote.PUSH_CHUNK)
            if not rows:
                return written
            last_id = str(rows[-1]["id" if table == "line" else "line_id"])
            full_page = len(rows) == remote.PUSH_CHUNK
            if table == "tr":
                rows = [row for row in rows
                        if (str(model_id), row["line_id"]) not in mem.sync_deferred
                        and ("line", row["line_id"]) not in mem.sync_deferred]
            else:
                rows = [row for row in rows if ("line", str(row["id"])) not in mem.sync_deferred]
            if not rows:
                if not full_page:
                    return written
                after = last_id
                continue
            if pushed:
                time.sleep(remote.PUSH_GAP)
            pushed = True
            result = remote.push(table, model_id, rows)
            key = "id" if table == "line" else "line_id"
            ids = [str(row[key]) for row in rows]
            got = [str(item["id"]) for item in result["results"]]
            if got != ids:
                raise remote.RemoteError("push.results 的 id 与提交行不一致或顺序不同")
            handled = mem.writeback_push(table, model_id, rows, result["results"])
            for row, item in zip(rows, result["results"], strict=True):
                if item["status"] == "rejected":
                    if rejects is None:
                        raise ValueError("收到 rejected 回执但未提供 RejectRun")
                    if table == "line":
                        mem.sync_deferred.add(("line", item["id"]))
                        rejects.record_line(row, item["reason"])
                        log.info(f"line 行 {item['id']} 被拒绝：{item['reason']}（拉 best 后复核清理，本轮不再推）")
                        continue
                    key = (str(model_id), item["id"])
                    mem.sync_deferred.add(key)
                    rejects.record_tr(str(model_id), row, item["reason"])
                    if item["reason"] == "invalid_score":
                        log.info(f"tr:{model_id} 行 {item['id']} 被拒绝：invalid_score（拉 best 后补分，下轮再推）")
                    else:
                        log.info(f"tr:{model_id} 行 {item['id']} 被拒绝：invalid_translation（拉 best 后清理，不补分，本轮不再推）")
            written += int(handled["written"])
            if not full_page:
                return written
            after = last_id


def push_lines(mem: Memory | None, rejects: RejectRun | None = None) -> int:
    """推所有 rev 为空的待传 line；拒收回执写入 rejects，失败不再让后面任何推送。"""
    if mem is None or mem.conn is None or not remote.enabled():
        return 0
    if not mem.transport_ok or mem.push_failed:
        return 0
    try:
        return _push_pending(mem, "line", None, rejects)
    except Exception as exc:  # noqa: BLE001
        _log_stop(mem, "推送 line", exc)
        return 0


def push_trs(mem: Memory | None, model_id: str,
             rejects: RejectRun | None = None) -> int:
    """推某个最终模型的待传译文；拒收回执写入 rejects。"""
    if not isinstance(model_id, str) or not model_id:
        return 0
    if mem is None or mem.conn is None or not remote.enabled():
        return 0
    if not mem.transport_ok or mem.push_failed:
        return 0
    try:
        return _push_pending(mem, "tr", model_id, rejects)
    except Exception as exc:  # noqa: BLE001
        _log_stop(mem, f"推送 tr:{model_id}", exc)
        return 0


def _row_key(table: str, row: dict) -> str:
    return str(row["id"] if table == "line" else row["line_id"])


def _repair(mem: Memory) -> int:
    """按 /push 的冲突线索定点拉当前胜出行，不写 rev 账本、不动 localRev。"""
    snapshot = {source: dict(entries) for source, entries in mem.sync_conflicts.items() if entries}
    if not snapshot:
        return 0
    repaired = 0
    for source, targets in snapshot.items():
        if source.startswith("tr:"):
            table, model_id = "tr", source[3:]
        else:
            table, model_id = source, None
        for row_id, start_rev in targets.items():
            rev: str | None = start_rev
            seen: set[str] = set()
            found = False
            while rev is not None:
                if rev in seen:
                    raise remote.RemoteError("冲突修订链原地打转")
                seen.add(rev)
                rows, after = _fetch_rev(mem, table, model_id, rev)
                matched = [row for row in rows if _row_key(table, row) == row_id]
                if matched:
                    mem.apply_pull(table, model_id, rev, matched, record=False)
                    repaired += 1
                    found = True
                    break
                rev = after
            if not found:
                log.info(f"{source} 的冲突行 {row_id} 还没找到当前胜出版本，本行保持待推")
    return repaired


def repair_conflicts(mem: Memory | None) -> int:
    """子进程退出后的可选冲突修复；失败不让翻译失败，但本轮不再做最终 best。"""
    if mem is None or mem.conn is None or not remote.enabled():
        return 0
    if not mem.transport_ok or mem.push_failed:
        return 0
    try:
        with _sync_guard(mem):
            if not mem.transport_ok or mem.push_failed:
                return 0
            return _repair(mem)
    except Exception as exc:  # noqa: BLE001
        _log_stop(mem, "合并冲突", exc)
        return 0


def finish(mem: Memory | None, since: float, cfg: dict | None = None,
           rejects: RejectRun | None = None) -> int:
    """拉取 best 后结算 rejects（清理、补分、重算 best）；不传则用新的空运行态。"""
    if mem is None or mem.conn is None or not remote.enabled():
        return 0
    if not mem.transport_ok or mem.push_failed:
        return 0
    if rejects is None:
        rejects = RejectRun(mem, cfg)
    try:
        with _sync_guard(mem):
            if not mem.transport_ok or mem.push_failed:
                return 0
            _repair(mem)
            if not (rejects.has_work() or mem.tr_written
                    or mem.has_pushed_tr_since(since)):
                return 0
            pulled = _walk(mem, "best")
            rejects.settle()
            return pulled
    except Exception as exc:  # noqa: BLE001
        _log_stop(mem, "收尾同步", exc)
        return 0
