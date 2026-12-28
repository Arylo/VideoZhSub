"""统一命令行日志：每条记录一行 ``HH:MM:SS [标签] 消息``。

- 普通信息写 stdout，标签是绑定的阶段；警告与错误写 stderr，标签是级别。
- 消息按行归一化：逐行成记录、去行尾空白、跳过空行、各取当前时间。
- 输出流在写出时动态取自 ``sys.stdout`` / ``sys.stderr``，每条写后 flush。
"""

from __future__ import annotations

import re
import sys
import threading
import traceback
from datetime import datetime
from typing import Callable

STAGES: tuple[str, ...] = (
    "启动", "视频", "识别", "清洗", "翻译", "打分", "择优", "字幕", "烧字幕",
    "报告", "模型", "下载", "数据库", "迁移", "记忆", "同步", "体检", "环境", "清理",
)

_WARN_LABEL = "警告"
_ERROR_LABEL = "错误"

_LOCK = threading.RLock()
_MIGRATION_PREFIX = re.compile(r"^\s*\[迁移\][ \t]*")
_ERROR_PREFIX = re.compile(r"^\s*\[错误\][ \t]*")


def _message_lines(message: object) -> list[str]:
    """把一条消息拆成待写出的记录正文（整条为空则不返回任何行）。"""
    text = str(message)
    if not text.strip():
        return []
    lines: list[str] = []
    for raw in text.strip().splitlines():
        line = raw.rstrip()
        if not line.strip():
            continue
        lines.append(line)
    return lines


def format_line(level: str, stage: str, message: str, when: datetime | None = None) -> str:
    """拼一条日志记录（纯函数；不做旧标签猜测或前缀归一化）。"""
    if level == "info":
        label = str(stage)
    elif level == "warn":
        label = _WARN_LABEL
    elif level == "error":
        label = _ERROR_LABEL
    else:
        raise ValueError(f"未知日志级别: {level!r}")
    stamp = (datetime.now() if when is None else when).strftime("%H:%M:%S")
    return f"{stamp} [{label}] {message}"


def replace_unencodable(text: str, encoding: str | None = None) -> str:
    """按流编码把不可编码字符替换为 ``?``；编码未知或不支持时退回 ASCII。"""
    for enc in (encoding, "ascii"):
        if not enc:
            continue
        try:
            return text.encode(enc, "replace").decode(enc, "replace")
        except (LookupError, UnicodeError):
            continue
    return text.encode("ascii", "replace").decode("ascii", "replace")


def _write_record(stream, record: str) -> None:
    """串行化单条记录的写出与刷新，编码不支持的字符按流编码替换降级。"""
    text = record + "\n"
    with _LOCK:
        try:
            stream.write(text)
            stream.flush()
            return
        except UnicodeEncodeError:
            safe = replace_unencodable(text, getattr(stream, "encoding", None))
            try:
                stream.write(safe)
                stream.flush()
                return
            except Exception:  # noqa: BLE001
                pass
        stream.write(replace_unencodable(text))
        stream.flush()


class Logger:
    """绑定一个阶段的日志入口。"""

    def __init__(self, stage: str, *, _discard: bool = False) -> None:
        if stage not in STAGES:
            raise ValueError(f"未知日志阶段: {stage!r}")
        self.stage = stage
        self._discard = _discard

    def _emit(self, level: str, msg: object) -> None:
        if self._discard:
            return
        for line in _message_lines(msg):
            record = format_line(level, self.stage, line, datetime.now())
            stream = sys.stdout if level == "info" else sys.stderr
            _write_record(stream, record)

    def info(self, msg: object) -> None:
        self._emit("info", msg)

    def warn(self, msg: object) -> None:
        self._emit("warn", msg)

    def error(self, msg: object) -> None:
        self._emit("error", msg)

    def __call__(self, msg: object = "") -> None:
        """兼容旧 ``log(msg)`` 回调：转 info，并去掉冻结文案的旧 ``[迁移]`` 前缀。"""
        if self._discard:
            return
        self.info(_MIGRATION_PREFIX.sub("", str(msg), count=1))


def get_logger(stage: str) -> Logger:
    """取绑定阶段的 Logger；阶段不在词表内抛 ValueError。"""
    if stage not in STAGES:
        raise ValueError(f"未知日志阶段: {stage!r}")
    return Logger(stage)


def silent() -> Logger:
    """返回丢弃全部输出的 Logger。"""
    return Logger(STAGES[0], _discard=True)


def run_cli(main: Callable[[], object]) -> object:
    """命令行入口的顶层边界：统一输出错误/中断行并返回退出码。"""
    log = get_logger("启动")
    try:
        result = main()
    except SystemExit as exc:
        code = exc.code
        if code is None:
            return 0
        if isinstance(code, int):
            return code
        log.error(_ERROR_PREFIX.sub("", str(code), count=1))
        return 1
    except KeyboardInterrupt:
        log.warn("已中断")
        return 130
    except Exception as exc:  # noqa: BLE001
        message = str(exc)
        header = f"{type(exc).__name__}: {message}" if message else type(exc).__name__
        log.error(header)
        log.error(traceback.format_exc())
        return 1
    return 0 if result is None else result
