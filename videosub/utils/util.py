"""小工具：日志、时间格式、表格、进程锁、找 ffmpeg。"""

from __future__ import annotations

import argparse
import glob as globmod
import hashlib
import math
import os
import re
import shutil
import sys
import time
from pathlib import Path

from . import env

_WS_ID = re.compile(r"\s+")

VIDEO_EXTS = {
    ".mp4", ".mkv", ".mov", ".avi", ".wmv", ".flv", ".webm", ".m4v",
    ".ts", ".mts", ".m2ts", ".mpg", ".mpeg", ".rmvb", ".rm", ".3gp", ".vob", ".ogv",
}


def _init_console() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            reconfigure = getattr(stream, "reconfigure", None)
            if reconfigure is not None:
                reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


def log(msg: str = "") -> None:
    """打印一行。控制台是 GBK（没设 PYTHONUTF8/chcp 65001）时,
    “✔”这类字符会抛 UnicodeEncodeError——一条横幅不该弄挂一个小时的活。"""
    try:
        print(msg, flush=True)
    except UnicodeEncodeError:
        enc = getattr(sys.stdout, "encoding", None) or "ascii"
        try:
            print((msg or "").encode(enc, "replace").decode(enc, "replace"), flush=True)
        except Exception:  # noqa: BLE001
            print((msg or "").encode("ascii", "replace").decode("ascii"), flush=True)


def hr(title: str) -> None:
    log("")
    log("=" * 66)
    log(title)
    log("=" * 66)


def fmt_ts(seconds: float) -> str:
    seconds = max(0.0, float(seconds))
    h = int(seconds // 3600)
    m = int(seconds % 3600 // 60)
    s = seconds % 60
    return f"{h:d}:{m:02d}:{s:05.2f}"


def fmt_dur(seconds: float) -> str:
    seconds = max(0, int(seconds))
    return f"{seconds // 60:d}:{seconds % 60:02d}"


def norm_text(text: str) -> str:
    """把连续空白压成一个并去掉首尾空白（行 id 与「等于没翻」判定共用）。"""
    return _WS_ID.sub(" ", (text or "").strip())


def line_id(src_text: str, src_lang: str, tgt_lang: str) -> str:
    """一行原文的 id = md5(源语种|目标语种|规范化原文)。

    同一句话翻成不同目标语言算两行；连续空白先压成一个，老库迁移也用这套算法。
    """
    raw = f"{src_lang}|{tgt_lang}|{norm_text(src_text)}"
    return hashlib.new("md5", raw.encode("utf-8"), usedforsecurity=False).hexdigest()


def _first_existing(*candidates: str | None) -> str | None:
    for cand in candidates:
        if not cand:
            continue
        try:
            p = Path(env.expand(cand))
            if p.is_file() and (env.IS_WINDOWS or os.access(p, os.X_OK)):
                return str(p)
        except (OSError, ValueError, RuntimeError) as exc:
            log(f"[提示] 跳过无效工具路径 {cand!r}: {exc}")
    return None


def find_tool(name: str, configured: str | None = None,
              env_keys: list[str] | tuple[str, ...] | None = None) -> str:
    """找可执行文件：显式给的 > 环境变量（默认名见 env.aliases）> 常见目录 > PATH。"""
    keys = env_keys or env.aliases(name)
    found = _first_existing(configured, *(env.get(k) for k in keys))
    if found:
        return found
    patterns = [p for p in env.tool_dir_patterns() if p] + [str(env.ROOT / "bin")]
    for pattern in patterns:
        for directory in sorted(globmod.glob(pattern), reverse=True):
            cand = _first_existing(str(Path(directory) / (name + (".exe" if env.IS_WINDOWS else ""))))
            if cand:
                return cand
    which = shutil.which(name)
    if which:
        return which
    raise SystemExit(f"[错误] 找不到 {name}，请在 .env 里设 {keys[0]}，或写进 PATH。")


def find_ffprobe(ffmpeg: str) -> str:
    """ffprobe 路径：先看环境变量（env.FFPROBE_ALIASES），再按 ffmpeg 同目录找，最后 PATH。

    这个值不写进代码常量：机器相关的东西统一放 .env。
    """
    found = _first_existing(*(env.get(k) for k in env.FFPROBE_ALIASES))
    if found:
        return found
    near = Path(ffmpeg).with_name("ffprobe" + Path(ffmpeg).suffix)
    found = _first_existing(str(near))
    if found:
        return found
    return find_tool("ffprobe")


def _percentile(values: list[float], pct: float) -> float:
    """最近秩法百分位（P90/P95）。"""
    data = sorted(values)
    if not data:
        return 0.0
    k = max(0, min(len(data) - 1, math.ceil(pct / 100.0 * len(data)) - 1))
    return data[k]


def _disp_width(text: str) -> int:
    """中文算 2 格，方便对齐表格。"""
    import unicodedata

    return sum(2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1
               for ch in str(text))


def _cut(text: str, width: int) -> str:
    """按显示宽度截断（中文算 2 格）。"""
    if _disp_width(text) <= width:
        return str(text)
    out = ""
    used = 0
    for ch in str(text):
        w = 2 if _disp_width(ch) == 2 else 1
        if used + w > width - 1:
            return out + "…"
        out += ch
        used += w
    return out


def _render_table(headers: list[str], rows: list[list[str]],
                  aligns: list[str] | None = None,
                  maxw: list[int] | None = None) -> list[str]:
    """画一张带边框的表（中文对齐）。"""
    cols = len(headers)
    aligns = aligns or ["<"] * cols
    maxw = maxw or [10 ** 6] * cols
    cells = [[_cut(str(c), maxw[i]) for i, c in enumerate(r)] for r in rows]
    widths = [max(_disp_width(headers[i]), *[_disp_width(r[i]) for r in cells] if cells else [0])
              for i in range(cols)]

    def line(left: str, mid: str, right: str) -> str:
        return left + mid.join("─" * (w + 2) for w in widths) + right

    def render_row(values: list[str]) -> str:
        parts = []
        for i, val in enumerate(values):
            gap = widths[i] - _disp_width(val)
            pad = " " * gap
            parts.append(" " + (val + pad if aligns[i] == "<" else pad + val) + " ")
        return "│" + "│".join(parts) + "│"

    out = [line("┌", "┬", "┐"), render_row(headers), line("├", "┼", "┤")]
    out += [render_row(r) for r in cells]
    out.append(line("└", "┴", "┘"))
    return out


_HELD_LOCKS: set[Path] = set()


def _pid_alive(pid: int) -> bool:
    """锁里记的 PID 还在不在（崩掉的进程不能一直占着锁）。"""
    if pid <= 0:
        return False
    if os.name == "nt":
        import ctypes

        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        STILL_ACTIVE = 259
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
        if not handle:
            return False
        try:
            code = ctypes.c_ulong()
            if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
                return True
            return code.value == STILL_ACTIVE
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(int(pid), 0)
        return True
    except ProcessLookupError:
        return False
    except OSError:
        return True


def _lock_is_stale(lock: Path) -> bool:
    """锁要不要回收：进程已死 / 文件写不出来 / 超过 6 小时。"""
    try:
        raw = lock.read_text(encoding="utf-8", errors="replace").strip()
        pid = int(raw) if raw.isdigit() else 0
        age = time.time() - lock.stat().st_mtime
    except OSError:
        return False
    if pid and not _pid_alive(pid):
        return True
    if not pid and age > 300:                   # 没写进 PID 且放了一会儿，当作死锁
        return True
    return age > 6 * 3600


def _acquire_work_lock(work: Path) -> bool:
    """同一个视频别被两个进程同时处理（会把缓存/字幕写乱）。"""
    lock = work / ".run.lock"
    for _ in range(3):
        try:
            fd = os.open(str(lock), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            with os.fdopen(fd, "w") as fh:
                fh.write(str(os.getpid()))
            _HELD_LOCKS.add(work)
            return True
        except FileExistsError:
            if not _lock_is_stale(lock):
                return False
            try:
                lock.unlink()
            except OSError:
                return False
        except OSError:
            return True
    return False


def _release_work_lock(work: Path) -> None:
    _HELD_LOCKS.discard(work)
    try:
        (work / ".run.lock").unlink()
    except OSError:
        pass


def _release_all_locks() -> None:
    for path in list(_HELD_LOCKS):
        _release_work_lock(path)


def prepare_hf_env(cfg: dict) -> None:
    """断网也不去问 HuggingFace（CometKiwi/NLLB 都靠这个缓存目录）。"""
    for key in (env.HF_HUB_OFFLINE, env.TRANSFORMERS_OFFLINE):
        env.set_default(key, "1")
    env.set_default(env.TRANSFORMERS_VERBOSITY, "critical")
    hf_home = env.expand(cfg.get("hf_home") or str(env.data_dir("models") / "hf"))
    env.set_default(env.HF_HOME, hf_home)


def output_mode(cfg: dict, opts: argparse.Namespace | None = None) -> str:
    """srt / video / both。只认命令行（--both / --video-only / --srt-only），默认只出 srt。"""
    mode = str(getattr(opts, "output", None) or "srt").lower()
    if mode in ("srt-only", "subtitle"):
        mode = "srt"
    elif mode in ("video-only", "mp4"):
        mode = "video"
    return mode if mode in ("srt", "video", "both") else "srt"
