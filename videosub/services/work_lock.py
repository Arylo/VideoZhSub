"""视频处理与临时音频清理共用的跨进程独占锁。"""

from __future__ import annotations

import os
import time
from pathlib import Path

from filelock import FileLock, Timeout

from videosub.utils.log import get_logger

log = get_logger("清理")

_HELD: dict[Path, FileLock] = {}


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if os.name == "nt":
        import ctypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.OpenProcess.restype = ctypes.c_void_p
        kernel32.GetExitCodeProcess.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_ulong)]
        kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
        handle = kernel32.OpenProcess(0x1000, False, pid)
        if not handle:
            return ctypes.get_last_error() != 87  # 无此 PID；权限不足等未知情况不回收
        try:
            code = ctypes.c_ulong()
            if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
                return True
            return code.value == 259
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except OSError:
        return True


def _lock_is_stale(lock: Path) -> bool:
    raw = lock.read_text(encoding="utf-8", errors="replace").strip()
    # PID 标记是 ASCII 正整数；限制长度，避免畸形文件触发 int/系统调用溢出。
    pid = int(raw) if raw.isascii() and raw.isdecimal() and len(raw) <= 10 else 0
    if not 0 < pid <= 0x7fffffff:
        pid = 0
    if pid:
        return not _pid_alive(pid)
    return time.time() - lock.stat().st_mtime > 300


def acquire(work: Path) -> bool:
    """不等待；操作系统锁及旧 PID 标记都确认可用才放行，错误一律拒绝。"""
    work = work.resolve()
    # 放在工作目录旁，keep_work=False 删除目录也不能换掉锁文件的 inode。
    marker = work / ".run.lock"
    try:
        guard = FileLock(str(work.with_name(f".{work.name}.run.guard")))
        guard.acquire(timeout=0)
    except Timeout:
        return False
    except OSError as exc:
        log.warn(f"无法锁定 {work.name}: {exc}")
        return False
    try:
        if marker.exists() and not _lock_is_stale(marker):
            return False
        marker.write_text(str(os.getpid()), encoding="utf-8")
        _HELD[work] = guard
        return True
    except OSError as exc:
        log.warn(f"无法写入 {marker}: {exc}")
        return False
    finally:
        if _HELD.get(work) is not guard:
            guard.release()


def release(work: Path) -> None:
    work = work.resolve()
    guard = _HELD.pop(work, None)
    if guard is None:
        return
    try:
        marker = work / ".run.lock"
        if marker.read_text(encoding="utf-8").strip() == str(os.getpid()):
            marker.unlink()
    except FileNotFoundError:
        pass
    except OSError as exc:
        log.warn(f"无法移除 {work.name} 的标记: {exc}")
    finally:
        guard.release()


def release_all() -> None:
    for work in list(_HELD):
        release(work)
