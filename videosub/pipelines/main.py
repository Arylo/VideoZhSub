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
    translate_model,
)
from videosub.pipelines import process
from videosub.pipelines.scoring import fix_scores
from videosub.services import db_file
from videosub.services import work_lock
from videosub.services.subtitles import output_paths
from videosub.utils import env
from videosub.utils.env import ROOT as REPO_ROOT
from videosub.utils.log import get_logger
from videosub.utils.util import (
    VIDEO_EXTS,
    find_ffprobe,
    find_tool,
    fmt_dur,
    output_mode,
    prepare_hf_env,
)

log = get_logger("启动")


def already_done(src: Path, cfg: dict, mode: str) -> bool:
    """默认总是重做：旧的 .zh.srt 会拿新结果覆盖（内容一样则不动）。

    启用 --skip-done（queue.skip_done=True）时，跳过已生成目标产物的视频。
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
                    mode: str = "srt", recursive: bool = False) -> tuple[list[Path], int]:
    """把拖进来的文件/文件夹展开成一个有序队列（去重、跳过已生成的）。"""
    cfg = cfg or {}
    video = get_logger("视频")
    suffix = (cfg.get("video", {}) or {}).get("suffix_same_ext", "_中文字幕")
    found: list[Path] = []
    for item in raw:
        path = Path(item.strip('"')).expanduser().resolve()
        if path.is_dir():
            walker = path.rglob("*") if recursive else path.iterdir()
            in_folder = [p for p in walker if p.is_file() and p.suffix.lower() in VIDEO_EXTS]
            found.extend(sorted(in_folder, key=_natural_key))
        elif path.is_file():
            if path.suffix.lower() not in VIDEO_EXTS:
                video.warn(f"跳过：不是视频文件 {path.name}")
                continue
            found.append(path)
        else:
            video.warn(f"跳过：路径不存在 {path}")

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
        if already_done(path, cfg, mode):
            video.warn(f"跳过：已生成 {path.name}")
            skipped += 1
            continue
        queue.append(path)
    return queue, skipped


def _child_flags(opts: argparse.Namespace, engines: list[str],
                 polish: dict | None) -> list[str]:
    flags: list[str] = []
    if opts.both:
        flags.append("--both")
    elif opts.video_only:
        flags.append("--video-only")
    elif opts.srt_only:
        flags.append("--srt-only")
    for name in ("no_translate", "recursive", "no_memory", "skip_done"):
        if getattr(opts, name, False):
            flags.append("--" + name.replace("_", "-"))
    # 父进程已经选定的引擎与复译必须原样传给子进程；不让快速模式在子进程重抽。
    flags += ["--engines", ",".join(engines)]
    if getattr(opts, "fast", False):
        flags.append("--fast")
    if polish and polish.get("engine"):
        flags += ["--polish", str(polish["engine"]),
                  "--polish-pct", str(polish.get("pct", 10))]
    return flags


def _run_child(src: Path, opts: argparse.Namespace, index: int, total: int, *,
               engines: list[str], polish: dict | None) -> int:
    """在一个全新进程里处理一个视频：模型、显存、Vulkan 状态全部重新开始。"""
    video = get_logger("视频")
    root = str(REPO_ROOT)
    entry = str(Path(root) / "cli" / "zhsub.py")
    cmd = [sys.executable, entry, str(src), "--child"] + _child_flags(
        opts, engines, polish)
    video.info(f"子进程 {index}/{total} {src.name}")
    try:
        return subprocess.call(cmd, cwd=root)
    except KeyboardInterrupt:
        video.warn("已中断")
        return 130
    except Exception as exc:  # noqa: BLE001
        video.error(f"起子进程出错: {exc}")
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

    atexit.register(work_lock.release_all)
    warnings.filterwarnings("ignore", message="pkg_resources is deprecated.*")
    warnings.filterwarnings("ignore", message=".*not in the model state dict.*")
    model_log = get_logger("模型")
    report_log = get_logger("报告")

    if opts.memory_report:
        from videosub.services import memory as tmmem

        mem_log = get_logger("记忆")
        cfg = {}
        mem = tmmem.open_memory(cfg)
        if mem is None:
            mem_log.error("翻译记忆库未启用（translate.memory）。")
            return 1
        stats = mem.stats()
        mem_log.info(f"记忆库: {mem.path}")
        mem_log.info(f"原文行数: {stats['lines']}")
        for engine, info in stats.get("engines", {}).items():
            avg = info.get("avg_score")
            avg_txt = "-" if avg is None else f"{avg:.2f}"
            sec_txt = f"{info['avg_sec']:.2f}s/行" if info.get("avg_sec") else "-"
            mem_log.info(f"{engine_label(engine):16} {info['count']:6} 条   均分 {avg_txt:>6}   {sec_txt}")
        best = stats.get("best_by_engine") or {}
        if best:
            mem_log.info("被选为最优: " + "、".join(f"{engine_label(k)}={v}" for k, v in best.items()))
        if stats.get("unscored"):
            mem_log.warn(f"还有 {stats['unscored']} 条没分数，跑一次 --fix-scores 补上")
        mem.close()
        return 0

    if opts.fix_scores:
        return fix_scores({})

    if opts.clean_work:
        clean_log = get_logger("清理")
        root = env.data_dir("work")
        freed = 0
        n = 0
        stale = 0
        skipped = 0
        work_dirs = {p.parent for pattern in ("*/audio.wav", "*/.run.lock")
                     for p in root.glob(pattern)}
        for work in sorted(work_dirs):
            had_marker = (work / ".run.lock").exists()
            if not work_lock.acquire(work):
                skipped += 1
                continue
            try:
                wav = work / "audio.wav"
                if wav.is_file():
                    size = wav.stat().st_size
                    wav.unlink()
                    freed += size
                    n += 1
                stale += int(had_marker)
            except OSError as exc:
                clean_log.warn(f"跳过 {work.name}: {exc}")
            finally:
                work_lock.release(work)
        clean_log.info(f"删掉 {n} 个 audio.wav，释放 {freed / 1e9:.2f} GB；清掉 {stale} 个僵死锁；跳过 {skipped} 个使用中或无法锁定的目录")
        return 0

    if getattr(opts, "print_models", False):
        cfg = modelhub.apply({})
        for row in modelhub.table():
            state = "OK  " if row["path"] else "缺失"
            model_log.info(f"{state} {row['label']:26} {row['path'] or row['file']}")
        return 0

    if not opts.files:
        log.info("把视频文件（或包含视频的文件夹）作为参数传给它，可一次给多个。")
        log.info("命令行: python cli/zhsub.py <视频/文件夹...> "
                 "[--both|--video-only|--no-translate|--recursive]")
        return 1

    try:
        db_file.prepare(log=get_logger("数据库"))
    except (OSError, sqlite3.Error, SystemExit) as exc:
        log.error(f"数据库启动检查失败：{exc}")
        log.error("可用 python cli/migrate.py --status 查看迁移状态。")
        return 1

    try:                       # VAD / ASR / 对齐 / 清洗 / 翻译 / 评分 各至少要有一个
        modelhub.require_roles()
    except SystemExit as exc:
        log.error(str(exc))
        return 1

    try:                       # 选引擎前先刷新本机模型表；失败不影响主流程
        from videosub.services import models_db as model_db

        model_db.sync()
    except Exception as exc:  # noqa: BLE001
        model_log.warn(f"本机模型表同步失败，继续使用已有记录：{exc}")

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
            model_log.error("不认识的引擎: " + ", ".join(unknown))
            return 1
        disabled = [p for p in picked if catalog.meta(p).get("status", "ok") != "ok"]
        if disabled:
            for name in dict.fromkeys(disabled):
                model_log.error(f"--engines 指定的模型已停用：{engine_label(name)}（{name}）；"
                                f"原因：{catalog.meta(name).get('note') or '未提供停用原因'}")
            return 1
        picked = list(dict.fromkeys(picked))
        # translate.engines 是**运行时内存键**（不是配置项）：--engines → plan → 下游都用它
        cfg.setdefault("translate", {})["engines"] = picked
        log.info("翻译引擎: " + " + ".join(engine_label(p) for p in picked))
        if "nllb" in picked:
            cfg.setdefault("translate", {}).setdefault("nllb", {})["enabled"] = True
    _mod, picked, polish = pipelines.plan_for(opts, cfg)
    cfg.setdefault("translate", {})["engines"] = picked      # 运行时内存键（来源：模型表 / --engines）
    if opts.polish:
        pname = engine_name(opts.polish)
        if not catalog.can_translate(pname):
            model_log.error(f"不认识的引擎: {opts.polish}")
            return 1
        meta = catalog.meta(pname)
        if meta.get("status", "ok") != "ok":
            model_log.error(f"--polish 指定的模型已停用：{engine_label(pname)}（{pname}）；"
                            f"原因：{meta.get('note') or '未提供停用原因'}")
            return 1
        polish = {"engine": pname, "pct": float(opts.polish_pct or 10)}
    # 模型路径全部由 videosub/modelhub 解析（代码里不写死 gguf 路径）。
    # 复译引擎只额外解析路径，不混进主翻译引擎列表。
    polish_engine = str((polish or {}).get("engine") or "")
    modelhub.apply(cfg, extra_engines=[polish_engine] if polish_engine else None)
    if opts.engines:
        missing = [p for p in picked if not translate_model(cfg, p)]
        if missing:
            names = "、".join(
                f"{engine_label(p)}（{((catalog.MODELS.get(p) or {}).get('files') or ['?'])[0]}）"
                for p in missing)
            model_log.error(f"--engines 指定的模型文件不存在：{names}")
            return 1
    else:
        available = [p for p in picked if translate_model(cfg, p)]
        dropped = [p for p in picked if p not in available]
        if dropped:
            model_log.warn("模型文件不存在，跳过：" + "、".join(engine_label(p) for p in dropped))
        picked = available
    if polish_engine and not translate_model(cfg, polish_engine):
        if opts.polish:
            expected = ((catalog.MODELS.get(polish_engine) or {}).get("files") or ["?"])[0]
            model_log.error(f"--polish 指定的模型文件不存在：{engine_label(polish_engine)}（{expected}）")
            return 1
        model_log.warn(f"复译 {engine_label(polish_engine)} 的文件不存在，本次跳过")
        polish = None
    if not picked:
        model_log.error("模型表里没有可用的翻译模型（先跑 python -m videosub.modelhub db sync）")
        return 1
    cfg["translate"]["engines"] = picked
    mode = output_mode(cfg, opts)
    recursive = bool(opts.recursive or (cfg.get("queue", {}) or {}).get("scan_subfolders"))
    ffmpeg = find_tool("ffmpeg")
    from videosub.services import memory as tmmem

    from . import best as best_pipeline
    from . import sync_remote
    from .push_remote_reject import RejectRun

    no_memory = bool(getattr(opts, "no_memory", False))
    is_child = bool(getattr(opts, "child", False))
    _mem = None if no_memory else tmmem.open_memory(cfg)
    sync_since = time.time()
    model_ids: list[str] = []
    rejects: RejectRun | None = None
    if _mem is not None:
        if is_child:
            # 子进程只读写本地库；父进程唯一负责拉取与推送。
            sync_remote.attach(_mem)
        else:
            used = list((cfg.get("translate", {}) or {}).get("engines") or [])
            if polish:
                used.append(str(polish.get("engine") or ""))
            model_ids = list(dict.fromkeys(
                mid for name in used if (mid := catalog.model_id(name))))
            started = sync_remote.startup(_mem, model_ids)
            # 启动拉取后先收拾本机无效评分（无论同步是否启用/成功）；子进程不重复。
            best_pipeline.repair_local(_mem)
            rejects = RejectRun(_mem, cfg)
            if started:
                # 启动同步成功后先推积压 line；各模型的 tr 等子进程落库后由父进程逐模型推。
                sync_remote.push_lines(_mem, rejects)
                sync_since = time.time()
    ctx = {
        "cfg": cfg,
        "ffmpeg": ffmpeg,
        "ffprobe": find_ffprobe(ffmpeg),
        "asr_model": _optional_model("asr"),
        "no_memory": no_memory,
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
    log.info(f"ffmpeg : {ctx['ffmpeg']}")
    log.info(f"ffprobe: {ctx['ffprobe']}")
    log.info(f"asr    : {ctx['asr_model'] or '(未找到：只有带原语言字幕的视频能跑)'}")
    log.info(f"aligner: {cfg.get('asr_aligner') or '(未找到/关闭)'}")
    _v = (cfg.get("asr", {}) or {})
    log.info(f"vad    : {env.expand(_v['vad_model']) if _v.get('vad_model') else '(关闭)'}"
             + ("" if _v.get("vad", True) else "（vad=false）"))
    log.info(f"gpu    : 首选 {gpu}（实际设备见 ASR 的 native 日志）")
    log.info(f"nllb   : {modelhub.resolve.resolve('nllb') or '(未启用)'}")
    from videosub.services import llm as llm_local
    _cleaners = clean_engines(cfg)
    _cpath = engine_model(cfg, _cleaners[0]) if _cleaners else ""
    log.info("清洗   : " + (" + ".join(_cleaners) if _cleaners else "(未启用)")
             + (f"  模型 {_cpath}" if _cpath else ""))
    tcfg = translate_cfg(cfg)
    engines = [str(e).lower() for e in (tcfg.get("engines") or ["nllb"])]
    log.info(f"翻译   : {' + '.join(engines)}  -> 择优={tcfg.get('select', 'cometkiwi')}")
    log.info(f"输出   : {mode}   (--both / --video-only / --srt-only 可改)")

    targets, skipped = collect_targets(opts.files, cfg, mode, recursive)
    if not targets:
        if _mem is not None and not is_child:
            sync_remote.finish(_mem, sync_since, cfg, rejects=rejects)
        report_log.info(f"没有需要处理的视频（已跳过 {skipped} 个）。")
        if _mem is not None:
            sync_remote.quota_notice_once(_mem)
        return 0

    log.info(f"队列   : {len(targets)} 个视频待处理，已跳过 {skipped} 个")
    log.info("提示   : 识别走 ASR 模型（GPU 后端见上），长视频会自动切块；校对走 ForcedAligner。")

    ok = fail = 0
    started = time.time()
    video = get_logger("视频")
    if not is_child:
        log.info("每个视频单独起一个进程："
                 "显存全部归还，一个文件撑爆显存也不会连累后面的文件。")
    for index, src in enumerate(targets, 1):
        video.info(f"{index}/{len(targets)} {src.parent}")
        if not is_child:
            code = _run_child(src, opts, index, len(targets),
                              engines=picked, polish=polish)
            if code == 0:
                ok += 1
            else:
                fail += 1
            if _mem is not None:
                # 子进程不碰云端：由父进程把它落库的 line 和所有已选模型的 tr 依次推走。
                sync_remote.push_lines(_mem, rejects)
                for model_id in model_ids:
                    if not _mem.transport_ok or _mem.push_failed:
                        break
                    sync_remote.push_trs(_mem, model_id, rejects)
                sync_remote.repair_conflicts(_mem)
                sync_remote.finish(_mem, sync_since, cfg, rejects=rejects)
            continue
        try:
            if process(src, ctx, opts):
                ok += 1
        except SystemExit as exc:
            video.error(str(exc))
            fail += 1
        except Exception as exc:  # noqa: BLE001
            import traceback
            video.error(traceback.format_exc())
            video.error(f"{src.name}: {exc}")
            fail += 1
        finally:
            # 4B 文本模型一路就 3GB 上下，核显/统一内存的显存总池有限，
            # 攒着不放到第 3 个文件就会 ErrorOutOfDeviceMemory。
            llm_local.release_llm()

    report_log.info(f"完成: 成功 {ok} 个 / 失败 {fail} 个, 总用时 {fmt_dur(time.time() - started)}")
    from videosub.services import llm as llm_local
    llm_local.release_llm()
    if _mem is not None:
        sync_remote.quota_notice_once(_mem)
    return 0 if fail == 0 else 2
