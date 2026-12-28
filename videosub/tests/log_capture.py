"""测试辅助：同时捕获 stdout / stderr 两流，并按写入顺序解析日志记录。

不是测试模块（文件名不以 test 开头），只给既有测试迁移用：
- ``Streams`` 把两路写入按发生顺序记进 ``events``；``merged`` 是两流合并后的原文，
  可用来断言跨流的先后顺序。
- ``records(text)`` 把日志文本解析成 ``(标签, 正文)`` 列表；非日志行标签为 ``None``。
"""

from __future__ import annotations

import io
import re
from contextlib import redirect_stderr, redirect_stdout

RECORD = re.compile(r"^(\d{2}):(\d{2}):(\d{2}) \[([^\]]+)\] (.*)$")


class _Stream(io.TextIOBase):
    def __init__(self, name: str, events: list) -> None:
        self._name = name
        self._events = events

    def write(self, text: str) -> int:
        if text:
            self._events.append((self._name, text))
        return len(text)

    def flush(self) -> None:
        return None

    def isatty(self) -> bool:
        return False


class Streams:
    """进入 with 时同时替换 sys.stdout 与 sys.stderr，退出时还原。"""

    def __init__(self) -> None:
        self.events: list[tuple[str, str]] = []

    def __enter__(self) -> "Streams":
        self._out = redirect_stdout(_Stream("stdout", self.events))
        self._err = redirect_stderr(_Stream("stderr", self.events))
        self._out.__enter__()
        self._err.__enter__()
        return self

    def __exit__(self, *exc) -> None:
        try:
            self._err.__exit__(*exc)
        finally:
            self._out.__exit__(*exc)

    def text(self, name: str) -> str:
        return "".join(t for n, t in self.events if n == name)

    @property
    def stdout(self) -> str:
        return self.text("stdout")

    @property
    def stderr(self) -> str:
        return self.text("stderr")

    @property
    def merged(self) -> str:
        return "".join(t for _, t in self.events)

    @property
    def out(self) -> list[tuple[str | None, str]]:
        return records(self.stdout)

    @property
    def err(self) -> list[tuple[str | None, str]]:
        return records(self.stderr)

    @property
    def all(self) -> list[tuple[str | None, str]]:
        return records(self.merged)


def records(text: str) -> list[tuple[str | None, str]]:
    """逐行解析 ``HH:MM:SS [标签] 正文``；空行跳过，非日志行标签为 None。"""
    result: list[tuple[str | None, str]] = []
    for raw in text.splitlines():
        if not raw.strip():
            continue
        match = RECORD.match(raw)
        if match:
            result.append((match.group(4), match.group(5)))
        else:
            result.append((None, raw))
    return result


def count_block(records: list[tuple[str | None, str]], block: str) -> int:
    """数 block 的连续各行在 records 正文里作为相邻记录恰好出现的次数。"""
    target = block.splitlines()
    lines = [msg for _label, msg in records]
    return sum(1 for i in range(len(lines) - len(target) + 1)
               if lines[i:i + len(target)] == target)


def out_lines(events) -> str:
    """调试用：把 events 还原成带流名的可读文本。"""
    return "".join(f"{name}: {text}" for name, text in events)


__all__ = ["Streams", "records", "count_block", "out_lines"]
