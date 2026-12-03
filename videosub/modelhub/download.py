"""下载原语：给 adapters 用（把 huggingface_hub 的细节关在这里）。

- `hf_file(meta, log)`     下单个文件到 models_dir，必要时改名成 files[0]
- `hf_snapshot(meta, log)` 下整个仓库到 models_dir/<files[0]>（NLLB / CometKiwi 那种）
- `looks_ok(path)`         粗略校验（GGUF magic / 小于 100MB 的只看文件头）
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path, PurePath

from . import resolve

GGUF_MIN_SIZE = 100_000_000


def looks_ok(path: Path) -> bool:
    if not path.is_file():
        return False
    if path.suffix == ".bin":
        return path.stat().st_size > 100_000
    if path.stat().st_size <= GGUF_MIN_SIZE:
        return True
    with open(path, "rb") as f:
        return f.read(4) == b"GGUF"


def target(meta: dict) -> Path:
    return resolve.models_dir() / meta["files"][0]


def hf_file(meta: dict, log=print) -> bool:
    """下一个文件（仓库里叫 remote，落地叫 files[0]）。

    先下到 ``models_dir/.download``，再原地挪成 ``files[0]``。直接下到 models_dir 会
    在那儿留一份同名的 GB 级副本（旧写法），那份还能被当成候选文件。
    """
    from huggingface_hub import hf_hub_download

    dest = target(meta)
    remote = meta.get("remote") or meta["files"][0]
    staging = resolve.models_dir() / ".download"
    log(f"[get ] {meta['repo']}/{remote}")
    got = Path(hf_hub_download(repo_id=meta["repo"], filename=remote,
                               local_dir=str(staging)))
    if got.resolve() != dest.resolve():
        dest.parent.mkdir(parents=True, exist_ok=True)
        os.replace(got, dest)            # 同一个盘上挪，不复制
    shutil.rmtree(staging, ignore_errors=True)
    ok = looks_ok(dest)
    if not ok and dest.exists():
        log(f"[warn] {dest.name} 头部不像 GGUF，删掉重来")
        dest.unlink(missing_ok=True)
    size = dest.stat().st_size / 1e9 if dest.exists() else 0
    log(f"[{'ok  ' if ok else 'fail'}] {dest.name} {size:.2f} GB")
    return ok


def hf_snapshot(meta: dict, log=print) -> bool:
    """下一整个目录（HF 快照）。"""
    from huggingface_hub import snapshot_download

    dest = target(meta)
    log(f"[get ] {meta['repo']} -> {dest}")
    snapshot_download(repo_id=meta["repo"], local_dir=str(dest))
    ok = dest.is_dir() and any(dest.iterdir())
    log(f"[{'ok  ' if ok else 'fail'}] {PurePath(dest).name}")
    return ok
