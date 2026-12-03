"""需要转换/量化的模型（catalog 里 fetch="convert"）—— 目前只有 Hy-MT3-1.8B。

流程：HF 下 safetensors → llama.cpp 转 F16 GGUF → llama-quantize 量到 Q4_K_M。
只下载/转换，不改动其它模型；失败不影响流水线（缺模型时那个引擎跳过）。
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tarfile
import time
import zipfile
from pathlib import Path

from . import catalog, resolve

# 只给 Hy-MT3 用的常量
HF_FILES = ("config.json", "tokenizer.json", "tokenizer_config.json",
            "special_tokens_map.json", "chat_template.jinja", "model.safetensors")
LLAMA_TAG = "b6900"            # 有 llama-quantize.exe 的 Windows 发布
LLAMA_ZIP = f"llama-{LLAMA_TAG}-bin-win-cpu-x64.zip"


def _dirs(name: str) -> tuple[Path, Path, Path, Path]:
    """(输出 gguf, 转换暂存目录, 下载的 HF 目录, F16 中间件)"""
    models = resolve.models_dir()
    out = resolve.target_path(name)
    stage = models / "build" / name
    return out, stage, stage / "hf", stage / "f16.gguf"


def _curl(url: str, dst: Path, log=print) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists() and dst.stat().st_size > 0:
        log(f"  [skip] {dst.name}")
        return
    log(f"  [get ] {url}")
    r = subprocess.run(["curl", "-L", "--fail", "--retry", "5", "--retry-delay", "3",
                        "-o", str(dst), url])
    if r.returncode != 0:
        raise SystemExit(f"下载失败: {url}")


def _download_hf(repo: str, src: Path, log=print) -> None:
    from huggingface_hub import hf_hub_download

    src.mkdir(parents=True, exist_ok=True)
    for fname in HF_FILES:
        target = src / fname
        if target.exists() and target.stat().st_size > 0:
            log(f"  [skip] {fname}")
            continue
        log(f"  [get ] {repo}/{fname}")
        t0 = time.time()
        hf_hub_download(repo_id=repo, filename=fname, local_dir=str(src))
        log(f"  [ok  ] {fname} ({time.time() - t0:.0f}s)")


def _ensure_tools(stage: Path, log=print) -> Path:
    """llama.cpp 源码（转换器）+ Windows 发布包（llama-quantize）。返回 llama.cpp 目录。"""
    root = stage / "llama.cpp"
    if not (root / "convert_hf_to_gguf.py").exists():
        tarball = stage / "llama.cpp.tar.gz"
        _curl("https://codeload.github.com/ggml-org/llama.cpp/tar.gz/refs/heads/master",
              tarball, log)
        log("  [x  ] 解包 llama.cpp 源码")
        with tarfile.open(tarball) as tf:
            tf.extractall(stage)
        extracted = next(p for p in stage.glob("llama.cpp-*") if p.is_dir())
        if root.exists():
            shutil.rmtree(root)
        extracted.rename(root)
        tarball.unlink(missing_ok=True)

    exe = root / "bin" / "llama-quantize.exe"
    if not exe.exists():
        zpath = stage / LLAMA_ZIP
        _curl(f"https://github.com/ggml-org/llama.cpp/releases/download/{LLAMA_TAG}/"
              f"{LLAMA_ZIP}", zpath, log)
        log("  [x  ] 解包 llama.cpp 发布包")
        with zipfile.ZipFile(zpath) as zf:
            zf.extractall(root / "bin")
        zpath.unlink(missing_ok=True)
        for candidate in (root / "bin").rglob("llama-quantize.exe"):
            shutil.copy2(candidate, exe)
            break
    if not exe.exists():
        raise SystemExit("没拿到 llama-quantize.exe")
    return root


def _python_with_gguf(log=print) -> str:
    """转换器要 gguf 包；缺了就装（venv 是 uv 建的，可能没有 pip 模块）。"""
    import importlib.util

    if importlib.util.find_spec("gguf"):
        return sys.executable
    uv = shutil.which("uv")
    cmd = ([uv, "pip", "install", "--python", sys.executable, "-q"]
           if uv else [sys.executable, "-m", "pip", "install", "-q"])
    log(f"  [{'uv ' if uv else 'pip'}] 装 gguf / sentencepiece")
    subprocess.run(cmd + ["gguf", "sentencepiece", "protobuf"], check=True)
    return sys.executable


def convert(name: str, steps: str = "all", log=print, quant: str = "Q4_K_M") -> Path:
    """下载 → 转 F16 → 量化。返回最终 gguf 路径。steps: all / dl / tools / conv。"""
    key = catalog.canonical(name)
    if key is None:
        raise SystemExit(f"[错误] catalog 里没有这个模型: {name}")
    meta = catalog.MODELS[key]
    out, stage, src, f16 = _dirs(key)
    stage.mkdir(parents=True, exist_ok=True)

    if steps in ("all", "dl"):
        _download_hf(meta["repo"], src, log)
    root = Path()
    if steps in ("all", "tools", "conv"):
        root = _ensure_tools(stage, log)
    if steps in ("all", "conv"):
        py = _python_with_gguf(log)
        env = dict(os.environ)
        env["PYTHONPATH"] = os.pathsep.join(
            [str(root), str(root / "gguf-py"), env.get("PYTHONPATH", "")]).strip(os.pathsep)
        if not f16.exists():
            log("  [conv] safetensors -> F16 GGUF（几分钟）")
            r = subprocess.run([py, str(root / "convert_hf_to_gguf.py"), str(src),
                                "--outfile", str(f16), "--outtype", "f16"], env=env)
            if r.returncode != 0 or not f16.exists():
                raise SystemExit("转换失败（贴上面的报错给开发看）")
        exe = root / "bin" / "llama-quantize.exe"
        log(f"  [quant] F16 -> {quant}")
        out.parent.mkdir(parents=True, exist_ok=True)
        r = subprocess.run([str(exe), str(f16), str(out), quant, "8"])
        if r.returncode != 0 or not out.exists():
            raise SystemExit("量化失败")
        log(f"  [done] {out}  {out.stat().st_size / 1e9:.2f} GB")
    return out
