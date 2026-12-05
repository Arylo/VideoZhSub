"""下载原语：给 adapters 用（把 huggingface_hub 的细节关在这里）。

- `hf_file(meta, log)`     下单个文件到 models_dir，必要时改名成 files[0]
- `hf_snapshot(meta, log)` 下整个仓库到 models_dir/<files[0]>（NLLB / CometKiwi 那种）
- `looks_ok(path)`         粗略校验（GGUF magic / 小于 100MB 的只看文件头）
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path, PurePath

from . import resolve

GGUF_MIN_SIZE = 100_000_000

def _hub():
    """导入 huggingface_hub 之前关掉 Xet。

    Xet 走的是另一套 CDN（镜像不代理）；默认关掉，直连时想开就在 .env 里设
    HF_HUB_ENABLE_XET=1。
    """
    if os.environ.get("HF_HUB_ENABLE_XET", "").strip().lower() not in ("1", "true", "yes"):
        os.environ.setdefault("HF_HUB_DISABLE_XET", "1")
    import huggingface_hub

    return huggingface_hub


def _is_mirror() -> bool:
    endpoint = os.environ.get("HF_ENDPOINT", "").strip()
    return bool(endpoint) and "huggingface.co" not in endpoint

def _fallback(kind: str, repo: str, remote: str, local_dir: str) -> Path:
    """镜像下不动时换官方源，在干净的子进程里再下一遍。

    hf-mirror 对小文件没问题，但上 GB 的文件它 308 到 huggingface.co，
    分片请求拿不到内容（LocalEntryNotFoundError）。子进程是为了让新的
    HF_ENDPOINT 真正生效：huggingface_hub 在 import 时就把地址读走了。
    """
    code = ("import sys\n"
            "from huggingface_hub import hf_hub_download, snapshot_download\n"
            "kind, repo, remote, dest = sys.argv[1:5]\n"
            "kw = {'repo_id': repo, 'local_dir': dest}\n"
            "if kind == 'file':\n"
            "    kw['filename'] = remote\n"
            "    print(hf_hub_download(**kw))\n"
            "else:\n"
            "    print(snapshot_download(**kw))\n")
    env = dict(os.environ, HF_ENDPOINT="https://huggingface.co",
               HF_HUB_DISABLE_XET="1", HF_HUB_ENABLE_HF_TRANSFER="0")
    done = subprocess.run([sys.executable, "-c", code, kind, repo, remote, local_dir],
                          env=env, capture_output=True, text=True)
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


def hf_file(meta: dict, log=print) -> bool:
    """下一个文件（仓库里叫 remote，落地叫 files[0]）。

    先下到 ``models_dir/.download``，再原地挪成 ``files[0]``。直接下到 models_dir 会
    在那儿留一份同名的 GB 级副本（旧写法），那份还能被当成候选文件。
    """
    hf_hub_download = _hub().hf_hub_download

    dest = target(meta)
    remote = meta.get("remote") or meta["files"][0]
    staging = resolve.models_dir() / ".download"
    log(f"[get ] {meta['repo']}/{remote}")
    try:
        got = Path(hf_hub_download(repo_id=meta["repo"], filename=remote,
                                   local_dir=str(staging)))
    except Exception:                      # 镜像拿不到大文件是常态，换官方源
        if not _is_mirror():
            raise
        log("[warn] 镜像没下来，改从 huggingface.co 重试")
        got = _fallback("file", meta["repo"], remote, str(staging))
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
        log(f"[warn] {dest.name} 头部不像 GGUF，删掉重来")
        try:
            dest.unlink(missing_ok=True)
        except OSError:
            log(f"[warn] 删不掉 {dest.name}，下次自己覆盖")
    try:
        size = dest.stat().st_size / 1e9
    except OSError:
        size = 0
    log(f"[{'ok  ' if ok else 'fail'}] {dest.name} {size:.2f} GB")
    return ok


def hf_snapshot(meta: dict, log=print) -> bool:
    """下一整个目录（HF 快照）。"""
    snapshot_download = _hub().snapshot_download

    dest = target(meta)
    log(f"[get ] {meta['repo']} -> {dest}")
    try:
        snapshot_download(repo_id=meta["repo"], local_dir=str(dest))
    except Exception:
        if not _is_mirror():
            raise
        log("[warn] 镜像没下来，改从 huggingface.co 重试")
        _fallback("dir", meta["repo"], "", str(dest))
    ok = dest.is_dir() and any(dest.iterdir())
    log(f"[{'ok  ' if ok else 'fail'}] {PurePath(dest).name}")
    return ok
