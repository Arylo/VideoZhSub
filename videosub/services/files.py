"""通用落盘：原子写、JSON 读写、work 目录。

业务代码不要再自己 ``open(..., "w")`` 写文件；字幕文件走 ``services/subtitles.py``。
"""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

from ..utils import env


def work_dir(base: Path, name: str) -> Path:
    """``<work>/<name>``，不存在就建。"""
    path = Path(base) / name
    path.mkdir(parents=True, exist_ok=True)
    return path


def atomic_write(path: Path | str, text: str, encoding: str = "utf-8") -> Path:
    """先写同目录临时文件再 replace：中途被打断也不会留下半个文件。"""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=path.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding=encoding, newline="\n") as fh:
            fh.write(text)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return path


def read_json(path: Path | str, default=None):
    """读 JSON；文件不存在/坏了就返回 default（不给主流程添麻烦）。"""
    path = Path(path)
    if not path.is_file():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def write_json(path: Path | str, data) -> Path:
    """写 JSON（原子写、缩进 2、中文不转义）。"""
    return atomic_write(path, json.dumps(data, ensure_ascii=False, indent=2) + "\n")


def data_path(kind: str, name: str) -> Path:
    """``<ZHSUB_HOME>/<kind>/<name>``（models / cache / work）。"""
    return env.data_dir(kind) / name
