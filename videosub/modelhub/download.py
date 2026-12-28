"""下载原语：给 adapters 用（把 huggingface_hub 的细节关在这里）。

- `hf_file(meta, log, force=False)`     下单个文件到 models_dir，必要时改名成 files[0]
- `hf_snapshot(meta, log, force=False)` 下整个仓库到 models_dir/<files[0]>（NLLB / CometKiwi 那种）
- `looks_ok(path)`         粗略校验（GGUF magic / 小于 100MB 的只看文件头）

`force=True` 时传 `force_download=True`，重新下载并覆盖已有文件。
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path, PurePath

from ..utils import env
from ..utils.log import get_logger
from . import resolve

GGUF_MIN_SIZE = 100_000_000

def _hub():
    """按下载环境设置初始化 HuggingFace Hub。"""
    if env.get(env.HF_HUB_ENABLE_XET, "").strip().lower() not in ("1", "true", "yes"):
        env.set_default(env.HF_HUB_DISABLE_XET, "1")
    import huggingface_hub

    return huggingface_hub


def _is_mirror() -> bool:
    endpoint = env.get(env.HF_ENDPOINT, "").strip()
    return bool(endpoint) and "huggingface.co" not in endpoint

def _fallback(kind: str, repo: str, remote: str, local_dir: str, force: bool = False) -> Path:
    """镜像下不动时换官方源，在干净的子进程里再下一遍。

    hf-mirror 对小文件没问题，但上 GB 的文件它 308 到 huggingface.co，
    分片请求拿不到内容（LocalEntryNotFoundError）。子进程是为了让新的
    HF_ENDPOINT 真正生效：huggingface_hub 在 import 时就把地址读走了。
    """
    code = ("import sys\n"
            "sys.stdout.reconfigure(encoding='utf-8', errors='replace')\n"
            "sys.stderr.reconfigure(encoding='utf-8', errors='replace')\n"
            "from huggingface_hub import hf_hub_download, snapshot_download\n"
            "kind, repo, remote, dest, force = sys.argv[1:6]\n"
            "kw = {'repo_id': repo, 'local_dir': dest, 'force_download': force == '1'}\n"
            "if kind == 'file':\n"
            "    kw['filename'] = remote\n"
            "    print(hf_hub_download(**kw))\n"
            "else:\n"
            "    print(snapshot_download(**kw))\n")
    child_env = env.snapshot()
    child_env.update({env.HF_ENDPOINT: "https://huggingface.co",
                      env.HF_HUB_DISABLE_XET: "1", env.HF_HUB_ENABLE_HF_TRANSFER: "0"})
    done = subprocess.run([sys.executable, "-c", code, kind, repo, remote, local_dir,
                           "1" if force else "0"],
                           env=child_env, capture_output=True, text=True,
                           encoding="utf-8", errors="replace")
    if done.returncode != 0:
        lines = (done.stderr or done.stdout or "").strip().splitlines()
        raise RuntimeError(lines[-1] if lines else "下载失败")
    return Path(done.stdout.strip().splitlines()[-1])

def looks_ok(path: Path) -> bool:
    try:
        if not path.is_file():
            return False
        if path.suffix == ".bin":
            return path.stat().st_size > 100_000
        if path.stat().st_size <= GGUF_MIN_SIZE:
            return True
        with open(path, "rb") as f:
            return f.read(4) == b"GGUF"
    except OSError:          # 没权限 / 刚被删：当作不可用，别让下载流程炸在这
        return False


def target(meta: dict) -> Path:
    return resolve.models_dir() / meta["files"][0]


def hf_file(meta: dict, log=None, force: bool = False) -> bool:
    """下一个文件（仓库里叫 remote，落地叫 files[0]）。

    先下载到 ``models_dir/.download``，再移动为 ``files[0]``，避免模型目录残留重复候选文件。
    """
    if log is None:
        log = get_logger("下载")
    hf_hub_download = _hub().hf_hub_download

    dest = target(meta)
    remote = meta.get("remote") or meta["files"][0]
    staging = resolve.models_dir() / ".download"
    log.info(f"下载 {meta['repo']}/{remote}")
    try:
        got = Path(hf_hub_download(repo_id=meta["repo"], filename=remote,
                                   local_dir=str(staging), force_download=force))
    except Exception:                      # 镜像拿不到大文件是常态，换官方源
        if not _is_mirror():
            raise
        log.warn("镜像没下来，改从 huggingface.co 重试")
        got = _fallback("file", meta["repo"], remote, str(staging), force=force)
    if got.resolve() != dest.resolve():
        dest.parent.mkdir(parents=True, exist_ok=True)
        try:
            os.replace(got, dest)        # 同一个盘上挪，不复制
        except OSError:                  # 跨盘就退回复制
            shutil.copy2(got, dest)
            got.unlink(missing_ok=True)
    shutil.rmtree(staging, ignore_errors=True)  # pi-lens-ignore: unchecked-throwing-call-python
    ok = looks_ok(dest)
    if not ok and dest.exists():
        log.warn(f"{dest.name} 头部不像 GGUF，删掉重来")
        try:
            dest.unlink(missing_ok=True)
        except OSError:
            log.warn(f"删不掉 {dest.name}，下次自己覆盖")
    try:
        size = dest.stat().st_size / 1e9
    except OSError:
        size = 0
    if ok:
        log.info(f"下载完成：{dest.name} {size:.2f} GB")
    else:
        log.error(f"下载失败：{dest.name} {size:.2f} GB")
    return ok


def hf_snapshot(meta: dict, log=None, force: bool = False) -> bool:
    """下一整个目录（HF 快照）。"""
    if log is None:
        log = get_logger("下载")
    snapshot_download = _hub().snapshot_download

    dest = target(meta)
    log.info(f"下载 {meta['repo']} -> {dest}")
    try:
        snapshot_download(repo_id=meta["repo"], local_dir=str(dest), force_download=force)
    except Exception:
        if not _is_mirror():
            raise
        log.warn("镜像没下来，改从 huggingface.co 重试")
        _fallback("dir", meta["repo"], "", str(dest), force=force)
    ok = resolve.check_dir(dest, tuple(meta.get("markers", ())))
    if ok:
        log.info(f"下载完成：{PurePath(dest).name}")
    else:
        log.error(f"下载失败：{PurePath(dest).name}")
    return ok
