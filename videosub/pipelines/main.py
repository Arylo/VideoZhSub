"""命令行主流程：解析参数 → 选管线 → 队列 → 每个视频跑五个阶段 → 汇总报告。"""

from __future__ import annotations

import argparse
import re
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

from videosub import modelhub, pipelines
from videosub.modelhub import catalog
from videosub.modelhub.params import (
    clean_engines,
    engine_label,
    engine_model,
    engine_name,
    translate_cfg,
)
from videosub.pipelines import process
from videosub.pipelines.scoring import fix_scores
from videosub.services import db_file
from videosub.services.subtitles import output_paths
from videosub.utils import env
from videosub.utils.env import ROOT as REPO_ROOT
from videosub.utils.util import (
    VIDEO_EXTS,
    _lock_is_stale,
    _release_all_locks,
    find_ffprobe,
    find_tool,
    fmt_dur,
    hr,
    log,
    output_mode,
    prepare_hf_env,
)


def already_done(src: Path, cfg: dict, mode: str) -> bool:
    """默认总是重做：旧的 .zh.srt 会拿新结果覆盖（内容一样则不动）。

    想回到「有就跳过」的旧行为：加 --skip-done（或代码里把 queue.skip_done 设成 True）。
    """
    if not (cfg.get("queue", {}) or {}).get("skip_done", False):
        return False
    srt, video = output_paths(src, cfg)
    need = []
    if mode in ("srt", "both"):
        need.append(srt)
    if mode in ("video", "both"):
        need.append(video)
    return all(p.is_file() and p.stat().st_size > 0 for p in need)


def _natural_key(path: Path):
    return [int(part) if part.isdigit() else part.lower()
            for part in re.split(r"(\d+)", path.name)]


def collect_targets(raw: list[str], cfg: dict | None = None,
                    mode: str = "srt", recursive: bool = False,
                    force: bool = False) -> tuple[list[Path], int]:
    """把拖进来的文件/文件夹展开成一个有序队列（去重、跳过已生成的）。"""
    cfg = cfg or {}
    suffix = (cfg.get("video", {}) or {}).get("suffix_same_ext", "_中文字幕")
    found: list[Path] = []
    for item in raw:
        path = Path(item.strip('"')).expanduser()
        if path.is_dir():
            walker = path.rglob("*") if recursive else path.iterdir()
            in_folder = [p for p in walker if p.is_file() and p.suffix.lower() in VIDEO_EXTS]
            found.extend(sorted(in_folder, key=_natural_key))
        elif path.is_file():
            if path.suffix.lower() not in VIDEO_EXTS:
                log(f"  [跳过] 不是视频文件: {path.name}")
                continue
            found.append(path)
        else:
            log(f"  [跳过] 路径不存在: {path}")

    seen: set[str] = set()
    queue: list[Path] = []
    skipped = 0
    for path in found:
        key = str(path.resolve()).lower()
        if key in seen:
            continue
        seen.add(key)
        # 自己是自己的产物，别再处理一遍
        if suffix and path.stem.endswith(suffix):
            skipped += 1
            continue
        if (not force) and already_done(path, cfg, mode):
            log(f"  [跳过] 已生成: {path.name}")
            skipped += 1
            continue
        queue.append(path)
    return queue, skipped








def _child_flags(opts: argparse.Namespace) -> list[str]:
    flags: list[str] = []
    if opts.both:
        flags.append("--both")
    elif opts.video_only:
        flags.append("--video-only")
    elif opts.srt_only:
        flags.append("--srt-only")
    for name in ("no_translate", "redo", "recursive", "no_memory", "skip_done"):
        if getattr(opts, name, False):
            flags.append("--" + name.replace("_", "-"))
    if getattr(opts, "engines", ""):
        flags += ["--engines", opts.engines]
    if getattr(opts, "fast", False):
        flags.append("--fast")
    if getattr(opts, "polish", ""):
        flags += ["--polish", opts.polish, "--polish-pct", str(opts.polish_pct)]
    return flags


def _run_child(src: Path, opts: argparse.Namespace, index: int, total: int) -> int:
    """在一个全新进程里处理一个视频：模型、显存、Vulkan 状态全部重新开始。"""
    root = str(REPO_ROOT)
    entry = str(Path(root) / "cli" / "zhsub.py")
    cmd = [sys.executable, entry, str(src), "--child"] + _child_flags(opts)
    log(f"  -> 子进程 [{index}/{total}] {src.name}")
    try:
        return subprocess.call(cmd, cwd=root)
    except KeyboardInterrupt:
        log("  已中断。")
        return 130
    except Exception as exc:  # noqa: BLE001
        log(f"[失败] 起子进程出错: {exc}")
        return 1


def _optional_model(name: str) -> str | None:
    """可选模型（ASR / 对齐器）：这里只解析，缺了等真正要用的时候再报错。

    有现成原语言字幕的视频根本不需要 ASR，一启动就 SystemExit 会把纯翻译挡掉。
    """
    found = modelhub.resolve.resolve(name)
    return str(found) if found else None


def run(opts) -> int:
    """跑一批视频；opts 来自 `cli/zhsub.args.py` 解析出来的命令行参数。"""
    import atexit
    import warnings

    atexit.register(_release_all_locks)
    warnings.filterwarnings("ignore", message="pkg_resources is deprecated.*")
    warnings.filterwarnings("ignore", message=".*not in the model state dict.*")

    if opts.memory_report:
        from videosub.services import memory as tmmem

        cfg = {}
        mem = tmmem.open_memory(cfg)
        if mem is None:
            log("翻译记忆库未启用（translate.memory）。")
            return 1
        stats = mem.stats()
        log(f"记忆库: {mem.path}")
        log(f"  原文行数: {stats['lines']}")
        for engine, info in stats.get("engines", {}).items():
            avg = info.get("avg_score")
            avg_txt = "-" if avg is None else f"{avg:.2f}"
            sec_txt = f"{info['avg_sec']:.2f}s/行" if info.get("avg_sec") else "-"
            log(f"  {engine_label(engine):16} {info['count']:6} 条   均分 {avg_txt:>6}   {sec_txt}")
        best = stats.get("best_by_engine") or {}
        if best:
            log("  被选为最优: " + "、".join(f"{engine_label(k)}={v}" for k, v in best.items()))
        if stats.get("unscored"):
            log(f"  ⚠ 还有 {stats['unscored']} 条没分数，跑一次 --fix-scores 补上")
        mem.close()
        return 0

    if opts.fix_scores:
        return fix_scores({})

    if opts.clean_work:
        root = env.data_dir("work")
        freed = 0
        n = 0
        for wav in root.glob("*/audio.wav"):
            try:
                freed += wav.stat().st_size
                wav.unlink()
                n += 1
            except OSError:
                pass
        stale = 0
        for lock in root.glob("*/.run.lock"):
            if _lock_is_stale(lock):
                try:
                    lock.unlink()
                    stale += 1
                except OSError:
                    pass
        log(f"删掉 {n} 个 audio.wav，释放 {freed / 1e9:.2f} GB；清掉 {stale} 个僵死锁")
        return 0

    if getattr(opts, "print_models", False):
        cfg = modelhub.apply({})
        for row in modelhub.table():
            state = "OK  " if row["path"] else "缺失"
            log(f"  {state} {row['label']:26} {row['path'] or row['file']}")
        return 0

    if not opts.files:
        log("把视频文件（或包含视频的文件夹）作为参数传给它，可一次给多个。")
        log("命令行: python cli/zhsub.py <视频/文件夹...> "
            "[--both|--video-only|--no-translate|--redo|--recursive]")
        return 1

    try:
        db_file.prepare(log=log)
    except (OSError, sqlite3.Error, SystemExit) as exc:
        log(f"[错误] 数据库启动检查失败：{exc}")
        log("可用 python cli/migrate.py --status 查看迁移状态。")
        return 1

    try:                       # VAD / ASR / 对齐 / 清洗 / 翻译 / 评分 各至少要有一个
        modelhub.require_roles()
    except SystemExit as exc:
        log(str(exc))
        return 1

    opts.output = "both" if opts.both else ("video" if opts.video_only else
                                           ("srt" if opts.srt_only else None))
    # cfg 只是**运行时上下文**，不是配置：下游一律只读。真正会被写进来的只有
    #   --engines / --skip-done / modelhub.apply() 解析出的模型路径
    # （asr_model、asr_aligner、asr.vad_model、nllb_model、llm.model、llm.clean_models、
    #   hf_home、translate.engines|models|cometkiwi.ckpt、queue.skip_done）。
    # 其余 `cfg.get("...")` 读的都是代码里的默认值 —— 想改就改默认值，没有配置文件可改。
    cfg = {}
    if getattr(opts, "skip_done", False):
        cfg.setdefault("queue", {})["skip_done"] = True
    if opts.engines:
        picked = [engine_name(x) for x in re.split(r"[,+\s]+", opts.engines) if x.strip()]
        unknown = [p for p in picked if not catalog.can_translate(p)]
        if unknown:
            log("[错误] 不认识的引擎: " + ", ".join(unknown))
            return 1
        picked = list(dict.fromkeys(picked))
        # translate.engines 是**运行时内存键**（不是配置项）：--engines → plan → 下游都用它
        cfg.setdefault("translate", {})["engines"] = picked
        log("翻译引擎: " + " + ".join(engine_label(p) for p in picked))
        if "nllb" in picked:
            cfg.setdefault("translate", {}).setdefault("nllb", {})["enabled"] = True
    _mod, picked, polish = pipelines.plan_for(opts, cfg)
    cfg.setdefault("translate", {})["engines"] = picked      # 运行时内存键（来源：模型表 / --engines）
    if opts.polish:
        pname = engine_name(opts.polish)
        if not catalog.can_translate(pname):
            log(f"[错误] 不认识的引擎: {opts.polish}")
            return 1
        polish = {"engine": pname, "pct": float(opts.polish_pct or 10)}
    # 模型路径全部由 videosub/modelhub 解析（代码里不写死 gguf 路径）
    modelhub.apply(cfg)
    try:                       # 顺手把本机状态写进模型表（失败不影响主流程）
        from videosub.services import models_db as model_db

        model_db.sync()
    except Exception as exc:  # noqa: BLE001
        log(f"  [模型表] 本机状态同步失败，继续使用已有记录：{exc}")
    mode = output_mode(cfg, opts)
    recursive = bool(opts.recursive or (cfg.get("queue", {}) or {}).get("scan_subfolders"))
    ffmpeg = find_tool("ffmpeg")
    ctx = {
        "cfg": cfg,
        "ffmpeg": ffmpeg,
        "ffprobe": find_ffprobe(ffmpeg),
        "asr_model": _optional_model("asr"),
        "no_memory": bool(getattr(opts, "no_memory", False)),
        "polish": polish,
    }
    prepare_hf_env(cfg)

    from videosub.services import asr as asr_crisp
    acfg = cfg.get("asr", {}) or {}
    if acfg.get("align", True):
        cfg["asr_aligner"] = _optional_model("aligner")
    else:
        cfg["asr_aligner"] = None
    wanted = str(acfg.get("gpu_backend") or asr_crisp.default_backend())
    gpu = asr_crisp.gpu_backend(wanted)
    log(f"ffmpeg : {ctx['ffmpeg']}")
    log(f"ffprobe: {ctx['ffprobe']}")
    log(f"asr    : {ctx['asr_model'] or '(未找到：只有带原语言字幕的视频能跑)'}")
    log(f"aligner: {cfg.get('asr_aligner') or '(未找到/关闭)'}")
    _v = (cfg.get("asr", {}) or {})
    log(f"vad    : {env.expand(_v['vad_model']) if _v.get('vad_model') else '(关闭)'}"
        + ("" if _v.get("vad", True) else "  [vad=false]"))
    log(f"gpu    : 首选 {gpu}（实际设备见 ASR 的 native 日志）")
    log(f"nllb   : {modelhub.resolve.resolve('nllb') or '(未启用)'}")
    from videosub.services import llm as llm_local
    _cleaners = clean_engines(cfg)
    _cpath = engine_model(cfg, _cleaners[0]) if _cleaners else ""
    log("清洗   : " + (" + ".join(_cleaners) if _cleaners else "(未启用)")
        + (f"  [{_cpath}]" if _cpath else ""))
    tcfg = translate_cfg(cfg)
    engines = [str(e).lower() for e in (tcfg.get("engines") or ["nllb"])]
    log(f"翻译   : {' + '.join(engines)}  -> 择优={tcfg.get('select', 'cometkiwi')}")
    log(f"输出   : {mode}   (--both / --video-only / --srt-only 可改)")

    targets, skipped = collect_targets(opts.files, cfg, mode, recursive, opts.redo)
    if not targets:
        log(f"没有需要处理的视频（已跳过 {skipped} 个）。")
        return 0

    log(f"队列   : {len(targets)} 个视频待处理，已跳过 {skipped} 个")
    log("提示   : 识别走 ASR 模型（GPU 后端见上），长视频会自动切块；校对走 ForcedAligner。")

    ok = fail = 0
    started = time.time()
    isolated = len(targets) > 1 and not opts.no_isolate and not opts.child
    if isolated:
        log("        每个视频单独起一个进程（--no-isolate 可关掉）："
            "显存全部归还，一个文件撑爆显存也不会连累后面的文件。")
    for index, src in enumerate(targets, 1):
        hr(f"[{index}/{len(targets)}] {src.parent}")
        if isolated:
            code = _run_child(src, opts, index, len(targets))
            if code == 0:
                ok += 1
            else:
                fail += 1
            continue
        try:
            if process(src, ctx, opts):
                ok += 1
        except SystemExit as exc:
            log(str(exc))
            fail += 1
        except Exception as exc:  # noqa: BLE001
            import traceback
            traceback.print_exc()
            log(f"[失败] {src.name}: {exc}")
            fail += 1
        finally:
            # 4B 文本模型一路就 3GB 上下，核显/统一内存的显存总池有限，
            # 攒着不放到第 3 个文件就会 ErrorOutOfDeviceMemory。
            llm_local.release_llm()

    hr(f"完成: 成功 {ok} 个 / 失败 {fail} 个, 总用时 {fmt_dur(time.time() - started)}")
    from videosub.services import llm as llm_local
    llm_local.release_llm()
    return 0 if fail == 0 else 2

